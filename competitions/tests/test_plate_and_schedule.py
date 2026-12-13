import datetime
import json

from django.contrib.auth.models import Group, User
from django.core.management import call_command
from django.test import TestCase

from api.auth import create_access_token
from competitions.models import (
    Competition,
    CompetitionEdition,
    Competitor,
    Draw,
    DrawEntrant,
    DrawEntrantMember,
    EditionRating,
    HandicapRuleSet,
    Round,
    TournamentMatch,
)
from competitions.permissions import BROOKSIDE_ORGANISER_GROUP
from competitions.services.draw_builder import generate_knockout_bracket
from competitions.services.handicap_engine import build_edition_organiser_workspace
from competitions.services.plate_builder import (
    generate_plate_draw,
    preview_plate_candidates,
)


def _auth_headers(user: User) -> dict:
    token, _ = create_access_token(user)
    return {"HTTP_AUTHORIZATION": f"Bearer {token}"}


class PlateAndScheduleTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        call_command("seed_brookside_rulesets")
        cls.ruleset = HandicapRuleSet.objects.get(year=2026)

        grp, _ = Group.objects.get_or_create(name=BROOKSIDE_ORGANISER_GROUP)
        cls.organiser = User.objects.create_user(
            username="plate_org",
            email="plate_org@example.com",
            password="Password123!",
        )
        cls.organiser.groups.add(grp)

        cls.player_user = User.objects.create_user(
            username="regular_player",
            email="regular_player@example.com",
            password="Password123!",
        )

        cls.comp = Competition.objects.create(
            name="Brookside Tournament",
            slug="brookside",
            competition_type=Competition.CompetitionType.HANDICAP,
        )
        cls.edition = CompetitionEdition.objects.create(
            competition=cls.comp,
            year=2028,
            slug="2028",
            name="Brookside 2028",
            start_date=datetime.date(2028, 5, 1),
            end_date=datetime.date(2028, 5, 21),
            finals_date=datetime.date(2028, 5, 21),
            status=CompetitionEdition.Status.ACTIVE,
            is_public=True,
            handicap_ruleset=cls.ruleset,
        )

    def _make_singles_draw(self, slug: str, name: str, count: int, *, grades=None):
        draw = Draw.objects.create(
            edition=self.edition,
            name=name,
            slug=slug,
            gender_category=Draw.GenderCategory.MEN,
            is_doubles=False,
            draw_format=Draw.DrawFormat.KNOCKOUT,
        )
        grades = grades or ["B", "D", "C", "E", "F", "G", "H", "J", "K", "L", "M", "A"]
        names = [
            ("Alice", "Smith"),
            ("Bob", "Jones"),
            ("Charlie", "Brown"),
            ("David", "Clark"),
            ("Evan", "Davis"),
            ("Frank", "Evans"),
            ("George", "Ford"),
            ("Henry", "Green"),
            ("Ian", "Harris"),
            ("Jack", "Irwin"),
            ("Kevin", "James"),
            ("Liam", "King"),
        ]
        entrants = []
        for i in range(count):
            fn, ln = names[i % len(names)]
            if i >= len(names):
                ln = f"{ln}{i}"
            comp = Competitor.objects.create(
                first_name=fn,
                last_name=ln,
                gender=Competitor.Gender.MEN,
            )
            g = grades[i % len(grades)]
            EditionRating.objects.create(
                edition=self.edition,
                category=EditionRating.Category.MEN,
                competitor=comp,
                grade=g,
            )
            ent = DrawEntrant.objects.create(
                draw=draw,
                raw_label=comp.full_display_name,
                effective_grade=g,
            )
            DrawEntrantMember.objects.create(
                entrant=ent,
                competitor=comp,
                slot=1,
                raw_name=comp.full_display_name,
            )
            entrants.append(ent)
        return draw, entrants

    def test_edition_dates_create_update_and_validation(self):
        # Create valid draft edition with start/end/finals dates
        resp = self.client.post(
            "/v1/competitions/organiser/brookside/editions/",
            data=json.dumps(
                {
                    "year": 2029,
                    "name": "Brookside 2029",
                    "start_date": "2029-05-05",
                    "end_date": "2029-05-26",
                    "finals_date": "2029-05-26",
                    "is_public": False,
                }
            ),
            content_type="application/json",
            **_auth_headers(self.organiser),
        )
        self.assertEqual(resp.status_code, 201)
        data = resp.json()
        self.assertEqual(data["start_date"], "2029-05-05")
        self.assertEqual(data["end_date"], "2029-05-26")
        self.assertEqual(data["finals_date"], "2029-05-26")

        # Invalid end_date < start_date -> 400
        bad_create = self.client.post(
            "/v1/competitions/organiser/brookside/editions/",
            data=json.dumps(
                {
                    "year": 2030,
                    "start_date": "2030-05-20",
                    "end_date": "2030-05-10",
                }
            ),
            content_type="application/json",
            **_auth_headers(self.organiser),
        )
        self.assertEqual(bad_create.status_code, 400)

        # Update dates & clear finals_date via PATCH
        patch_resp = self.client.patch(
            "/v1/competitions/organiser/brookside/2029/",
            data=json.dumps(
                {
                    "start_date": "2029-05-06",
                    "end_date": "2029-05-27",
                    "finals_date": None,
                }
            ),
            content_type="application/json",
            **_auth_headers(self.organiser),
        )
        self.assertEqual(patch_resp.status_code, 200)
        patched = patch_resp.json()
        self.assertEqual(patched["start_date"], "2029-05-06")
        self.assertEqual(patched["end_date"], "2029-05-27")
        self.assertIsNone(patched["finals_date"])

        # Invalid patch end_date < start_date -> 400
        bad_patch = self.client.patch(
            "/v1/competitions/organiser/brookside/2029/",
            data=json.dumps({"end_date": "2029-05-01"}),
            content_type="application/json",
            **_auth_headers(self.organiser),
        )
        self.assertEqual(bad_patch.status_code, 400)

    def test_round_deadlines_endpoint_preserves_and_scopes_by_plate(self):
        draw_main_1, _ = self._make_singles_draw("mens-singles-t1", "Men's Singles T1", 4)
        draw_main_2, _ = self._make_singles_draw("mens-singles-t2", "Men's Singles T2", 4)
        draw_plate = Draw.objects.create(
            edition=self.edition,
            name="Men's Singles T1 Plate",
            slug="mens-singles-t1-plate",
            gender_category=Draw.GenderCategory.MEN,
            is_doubles=False,
            is_plate=True,
            parent_draw=draw_main_1,
        )
        plate_sf = Round.objects.create(draw=draw_plate, round_number=1, name="Semi-Finals")

        generate_knockout_bracket(draw_main_1, seed=1)
        generate_knockout_bracket(draw_main_2, seed=2)

        # Final round defaults to edition.finals_date on generation
        final_rnd = draw_main_1.rounds.get(name="Final")
        self.assertEqual(final_rnd.deadline_date, datetime.date(2028, 5, 21))

        sf_1 = draw_main_1.rounds.get(name="Semi-Finals")
        sf_2 = draw_main_2.rounds.get(name="Semi-Finals")

        # Non-organiser receives 403
        forbid = self.client.patch(
            f"/v1/competitions/organiser/rounds/{sf_1.id}/",
            data=json.dumps({"deadline_date": "2028-05-14"}),
            content_type="application/json",
            **_auth_headers(self.player_user),
        )
        self.assertEqual(forbid.status_code, 403)

        # Organiser sets SF deadline and applies to all Main draws only (NOT Plate!)
        ok_resp = self.client.patch(
            f"/v1/competitions/organiser/rounds/{sf_1.id}/",
            data=json.dumps(
                {
                    "deadline_date": "2028-05-14",
                    "apply_to_same_round_name": True,
                }
            ),
            content_type="application/json",
            **_auth_headers(self.organiser),
        )
        self.assertEqual(ok_resp.status_code, 200)
        body = ok_resp.json()
        self.assertEqual(body["round"]["deadline_date"], "2028-05-14")
        self.assertCountEqual(body["updated_round_ids"], [sf_1.id, sf_2.id])

        sf_2.refresh_from_db()
        plate_sf.refresh_from_db()
        self.assertEqual(sf_2.deadline_date, datetime.date(2028, 5, 14))
        self.assertIsNone(plate_sf.deadline_date)

        # Regenerating unplayed main bracket preserves Round deadline dates
        generate_knockout_bracket(draw_main_1, seed=9, force_reset=True)
        sf_rebuilt = draw_main_1.rounds.get(name="Semi-Finals")
        self.assertEqual(sf_rebuilt.deadline_date, datetime.date(2028, 5, 14))

        # Clearing deadline works
        clr_resp = self.client.patch(
            f"/v1/competitions/organiser/rounds/{sf_rebuilt.id}/",
            data=json.dumps({"clear_deadline_date": True}),
            content_type="application/json",
            **_auth_headers(self.organiser),
        )
        self.assertEqual(clr_resp.status_code, 200)
        self.assertIsNone(clr_resp.json()["round"]["deadline_date"])

    def _build_main_6_draw(self):
        """
        Build a deterministic 8-slot (6-entrant) Main Draw:
          R1-m1: A1 vs BYE (BYE -> A1 advances to R2-m1 side A)
          R1-m2: A2 vs A3  (real R1 match -> feeds R2-m1 side B)
          R1-m3: A4 vs BYE (BYE -> A4 advances to R2-m2 side A)
          R1-m4: A5 vs BYE? Wait - with 6 entrants in 8-draw there are 2 BYEs & 2 active R1 matches:
          Let's inspect the exact positions produced by _bye_match_slot_order(4) = [0, 3, 1, 2]:
          - pos 0 & pos 3 are BYE matches
          - pos 1 & pos 2 are active R1 matches
          So R2-m1 pairs (BYE winner 0 vs active match 1 winner) -> single R1 BYE!
          And R2-m2 pairs (active match 2 winner vs BYE winner 3) -> single R1 BYE!
        """
        draw, entrants = self._make_singles_draw("mens-singles-6", "Men's Singles 6", 6)
        generate_knockout_bracket(draw, seed=42)
        return draw, entrants

    def test_plate_preview_and_conditional_r1_placement_plus_live_resolution(self):
        draw, _ = self._build_main_6_draw()
        r1_matches = list(
            draw.matches.filter(round__round_number=1).order_by("position_in_round")
        )
        active_r1 = [m for m in r1_matches if m.outcome_type != TournamentMatch.OutcomeType.BYE]
        bye_r1 = [m for m in r1_matches if m.outcome_type == TournamentMatch.OutcomeType.BYE]
        self.assertEqual(len(active_r1), 2)
        self.assertEqual(len(bye_r1), 2)

        # Decide active_r1[0] as a walkover; leave active_r1[1] unplayed.
        m1_done = active_r1[0]
        m1_open = active_r1[1]
        m1_done_winner = m1_done.entrant_a
        m1_done_loser = m1_done.entrant_b
        resp_m1 = self.client.patch(
            f"/v1/competitions/organiser/matches/{m1_done.id}/",
            data=json.dumps({"winner_id": m1_done_winner.id, "outcome_type": "walkover"}),
            content_type="application/json",
            **_auth_headers(self.organiser),
        )
        self.assertEqual(resp_m1.status_code, 200)

        # Preview Plate via API
        pv_resp = self.client.get(
            "/v1/competitions/organiser/brookside/2028/draws/mens-singles-6/plate-preview/",
            **_auth_headers(self.organiser),
        )
        self.assertEqual(pv_resp.status_code, 200)
        pv = pv_resp.json()
        # Candidates: 1 confirmed (m1_done_loser WO), 1 conditional_either (m1_open),
        # and 2 conditional_single (the 2 R1 BYE recipients in R2)
        self.assertEqual(pv["confirmed_count"], 1)
        self.assertEqual(pv["conditional_either_count"], 1)
        self.assertEqual(pv["conditional_single_count"], 2)
        self.assertEqual(pv["projected_draw_size"], 4)
        self.assertEqual(pv["projected_byes_count"], 0)

        kinds_by_key = {c["slot_key"]: c for c in pv["candidates"]}
        wo_cand = kinds_by_key[f"m:{m1_done.id}:loser"]
        self.assertEqual(wo_cand["main_outcome_type"], "walkover")
        self.assertIn("(walkover)", wo_cand["detail"])
        either_cand = kinds_by_key[f"m:{m1_open.id}:either"]
        self.assertEqual(either_cand["kind"], "conditional_either")
        self.assertIn(" or ", either_cand["display_label"])
        r2_singles = [c for c in pv["candidates"] if c["kind"] == "conditional_single"]
        self.assertEqual(len(r2_singles), 2)
        self.assertIn("(if loses SF)", r2_singles[0]["display_label"])

        # Generate Plate via API
        gen_resp = self.client.post(
            "/v1/competitions/organiser/brookside/2028/draws/mens-singles-6/generate-plate/",
            data=json.dumps({"seed": 7}),
            content_type="application/json",
            **_auth_headers(self.organiser),
        )
        self.assertEqual(gen_resp.status_code, 200)
        gen = gen_resp.json()
        self.assertEqual(gen["draw_size"], 4)
        self.assertEqual(gen["conditional_in_r1_count"], 3)

        plate_draw = Draw.objects.get(edition=self.edition, slug=gen["plate_draw_slug"])
        self.assertTrue(plate_draw.is_plate)
        self.assertEqual(plate_draw.parent_draw_id, draw.id)

        # Privacy check on public draw_graph while conditional feeders are pending
        anon_resp = self.client.get(
            f"/v1/competitions/brookside/2028/draws/{plate_draw.slug}/"
        )
        self.assertEqual(anon_resp.status_code, 200)
        anon_entrants = anon_resp.json()["entrants"]
        anon_labels = [e["display_label"] for e in anon_entrants]
        pending_feeders = [e for e in anon_entrants if e["is_pending_feeder"]]
        self.assertEqual(len(pending_feeders), 3)
        confirmed_entrants = [
            e for e in anon_entrants if not e["is_pending_feeder"]
        ]
        self.assertTrue(all(not e["is_pending_feeder"] for e in confirmed_entrants))
        for raw_c in Competitor.objects.all():
            for lbl in anon_labels:
                if raw_c.last_name and len(raw_c.last_name) > 2:
                    self.assertNotIn(raw_c.last_name, lbl)

        # Hygiene check: pending conditional feeder entrants are NOT in TBC queue or count
        ws = build_edition_organiser_workspace(self.edition)
        tbc_draws = {item["draw_slug"] for item in ws["tbc_entrants"]}
        self.assertNotIn(plate_draw.slug, tbc_draws)
        ed_list = self.client.get(
            "/v1/competitions/organiser/brookside/editions/",
            **_auth_headers(self.organiser),
        ).json()
        ed_2028 = next(e for e in ed_list["editions"] if e["year"] == 2028)
        self.assertEqual(ed_2028["tbc_entrants_count"], 0)

        # Cannot pick an unresolved pending feeder entrant as Plate match winner
        pending_plate_match = (
            plate_draw.matches.filter(round__round_number=1)
            .filter(entrant_a__feeder_match__isnull=False)
            .first()
        )
        pending_side = (
            pending_plate_match.entrant_a
            if not pending_plate_match.entrant_a.members.exists()
            else pending_plate_match.entrant_b
        )
        bad_pick = self.client.patch(
            f"/v1/competitions/organiser/matches/{pending_plate_match.id}/",
            data=json.dumps({"winner_id": pending_side.id}),
            content_type="application/json",
            **_auth_headers(self.organiser),
        )
        self.assertEqual(bad_pick.status_code, 400)

        # 1) Live resolution: Main R1 open match finishes -> conditional_either resolves to loser + snapshot
        r1_open_winner = m1_open.entrant_a
        r1_open_loser = m1_open.entrant_b
        self.client.patch(
            f"/v1/competitions/organiser/matches/{m1_open.id}/",
            data=json.dumps({"winner_id": r1_open_winner.id, "raw_score": "6-4 6-3"}),
            content_type="application/json",
            **_auth_headers(self.organiser),
        )
        resolved_either = DrawEntrant.objects.get(
            draw=plate_draw, feeder_match=m1_open
        )
        self.assertFalse(resolved_either.is_bye)
        self.assertEqual(resolved_either.raw_label, r1_open_loser.raw_label)
        self.assertEqual(resolved_either.effective_grade, r1_open_loser.effective_grade)
        self.assertEqual(resolved_either.members.count(), 1)

        # 2) Live resolution: Main R2 match where R1-BYE player LOSES -> conditional_single resolves to BYE entrant
        r2_matches = list(
            draw.matches.filter(round__round_number=2).order_by("position_in_round")
        )
        m2_bye_loses = r2_matches[0]
        m2_bye_ent_0 = DrawEntrant.objects.get(
            draw=plate_draw, feeder_match=m2_bye_loses
        ).feeder_eligible_entrant
        other_side_0 = (
            m2_bye_loses.entrant_b
            if m2_bye_loses.entrant_a_id == m2_bye_ent_0.id
            else m2_bye_loses.entrant_a
        )
        self.client.patch(
            f"/v1/competitions/organiser/matches/{m2_bye_loses.id}/",
            data=json.dumps({"winner_id": other_side_0.id, "raw_score": "6-2 6-1"}),
            content_type="application/json",
            **_auth_headers(self.organiser),
        )
        plate_ent_bye_lost = DrawEntrant.objects.get(
            draw=plate_draw, feeder_match=m2_bye_loses
        )
        self.assertFalse(plate_ent_bye_lost.is_bye)
        self.assertEqual(
            plate_ent_bye_lost.members.first().competitor_id,
            m2_bye_ent_0.members.first().competitor_id,
        )

        # 3) Live resolution: Main R2 match where R1-BYE player WINS -> Plate slot becomes BYE & opponent advances to Plate Final!
        m2_bye_wins = r2_matches[1]
        m2_bye_ent_1 = DrawEntrant.objects.get(
            draw=plate_draw, feeder_match=m2_bye_wins
        ).feeder_eligible_entrant
        # Ensure we check who m2_bye_wins's Plate opponent is beforehand
        plate_slot_win = DrawEntrant.objects.get(
            draw=plate_draw, feeder_match=m2_bye_wins
        )
        plate_r1_match_win = TournamentMatch.objects.get(
            draw=plate_draw, round__round_number=1, entrant_a=plate_slot_win
        ) if TournamentMatch.objects.filter(
            draw=plate_draw, round__round_number=1, entrant_a=plate_slot_win
        ).exists() else TournamentMatch.objects.get(
            draw=plate_draw, round__round_number=1, entrant_b=plate_slot_win
        )
        opp_in_plate = (
            plate_r1_match_win.entrant_b
            if plate_r1_match_win.entrant_a_id == plate_slot_win.id
            else plate_r1_match_win.entrant_a
        )

        self.client.patch(
            f"/v1/competitions/organiser/matches/{m2_bye_wins.id}/",
            data=json.dumps({"winner_id": m2_bye_ent_1.id, "raw_score": "6-3 6-4"}),
            content_type="application/json",
            **_auth_headers(self.organiser),
        )
        plate_slot_win.refresh_from_db()
        plate_r1_match_win.refresh_from_db()
        self.assertTrue(plate_slot_win.is_bye)
        self.assertEqual(plate_r1_match_win.outcome_type, TournamentMatch.OutcomeType.BYE)
        self.assertEqual(plate_r1_match_win.winner_id, opp_in_plate.id)

        plate_final = plate_draw.matches.get(round__round_number=2, position_in_round=1)
        self.assertIn(opp_in_plate.id, {plate_final.entrant_a_id, plate_final.entrant_b_id})

        # 4) Reversing / clearing Main R2 winner reverts Plate slot & Plate Final slot cleanly
        self.client.patch(
            f"/v1/competitions/organiser/matches/{m2_bye_wins.id}/",
            data=json.dumps({"clear_winner": True}),
            content_type="application/json",
            **_auth_headers(self.organiser),
        )
        plate_slot_win.refresh_from_db()
        plate_r1_match_win.refresh_from_db()
        plate_final.refresh_from_db()
        self.assertFalse(plate_slot_win.is_bye)
        self.assertEqual(plate_r1_match_win.outcome_type, TournamentMatch.OutcomeType.UNPLAYED)
        self.assertIsNone(plate_r1_match_win.winner_id)
        self.assertNotIn(opp_in_plate.id, {plate_final.entrant_a_id, plate_final.entrant_b_id})

    def test_confirmed_entrants_take_plate_r1_byes_before_conditional_slots(self):
        # 10-entrant Main Draw (16-draw: 6 BYEs + 2 active R1 matches):
        # In R2, 2 matches are (BYE vs BYE) and 2 matches are (BYE vs R1 winner)
        # -> 6 total Plate candidates -> 8-slot Plate draw (2 BYEs + 2 active R1 matches = 4 R1 slots).
        # Deciding both active R1 matches + 1 R2 BYE-vs-BYE match gives 3 confirmed >= 2 BYEs
        # and 3 conditional slots, so ALL 2 BYEs must go to confirmed entrants!
        draw, _ = self._make_singles_draw("mens-singles-10", "Men's Singles 10", 10)
        generate_knockout_bracket(draw, seed=5)
        r1_active = list(
            draw.matches.filter(round__round_number=1)
            .exclude(outcome_type=TournamentMatch.OutcomeType.BYE)
            .order_by("position_in_round")
        )
        self.assertEqual(len(r1_active), 2)
        for m in r1_active:
            m.winner = m.entrant_a
            m.outcome_type = TournamentMatch.OutcomeType.COMPLETED
            m.raw_score = "6-4 6-4"
            m.save()

        # Also decide one R2 BYE-vs-BYE match so we have 3 confirmed entrants
        r2_both_bye = [
            m
            for m in draw.matches.filter(round__round_number=2).order_by("position_in_round")
            if m.entrant_a_id and m.entrant_b_id
        ]
        self.assertGreaterEqual(len(r2_both_bye), 1)
        m2 = r2_both_bye[0]
        m2.winner = m2.entrant_a
        m2.outcome_type = TournamentMatch.OutcomeType.COMPLETED
        m2.raw_score = "6-3 6-2"
        m2.save()

        pv = preview_plate_candidates(draw)
        self.assertEqual(pv["confirmed_count"], 3)
        self.assertEqual(pv["projected_draw_size"], 8)
        self.assertEqual(pv["projected_byes_count"], 2)
        self.assertFalse(pv["conditional_exceeds_r1_slots"])

        res = generate_plate_draw(draw, seed=11)
        self.assertEqual(res["draw_size"], 8)
        self.assertEqual(res["byes_count"], 2)
        plate_draw = Draw.objects.get(edition=self.edition, slug=res["plate_draw_slug"])
        for m in plate_draw.matches.filter(round__round_number=1):
            if m.outcome_type == TournamentMatch.OutcomeType.BYE or (
                (m.entrant_a and m.entrant_a.is_bye) or (m.entrant_b and m.entrant_b.is_bye)
            ):
                real_side = m.entrant_b if m.entrant_a.is_bye else m.entrant_a
                self.assertTrue(
                    real_side.members.exists(),
                    "Pending conditional slot must not take a R1 BYE when confirmed entrants are available.",
                )

        # Play one Plate R1 match and verify regenerating Plate is blocked
        played_pm = (
            plate_draw.matches.filter(round__round_number=1)
            .exclude(outcome_type=TournamentMatch.OutcomeType.BYE)
            .filter(entrant_a__members__isnull=False, entrant_b__members__isnull=False)
            .distinct()
            .first()
        )
        if played_pm is None:
            # Make one active match decided cleanly
            played_pm = (
                plate_draw.matches.filter(round__round_number=1)
                .exclude(outcome_type=TournamentMatch.OutcomeType.BYE)
                .first()
            )
            played_pm.outcome_type = TournamentMatch.OutcomeType.COMPLETED
            played_pm.winner = played_pm.entrant_a
            played_pm.save()
        else:
            played_pm.outcome_type = TournamentMatch.OutcomeType.COMPLETED
            played_pm.winner = played_pm.entrant_a
            played_pm.save()

        with self.assertRaises(ValueError):
            generate_plate_draw(draw, force_reset=True)

    def test_r2_both_bye_and_played_plate_protection(self):
        # 5-entrant Main draw (8-draw: 3 BYEs, 1 active R1 match) -> R2 has a BYE vs BYE match!
        draw, _ = self._make_singles_draw("mens-singles-5", "Men's Singles 5", 5)
        generate_knockout_bracket(draw, seed=1)
        pv = preview_plate_candidates(draw)
        # 1 active R1 match (conditional_either), R2-m1 (single BYE -> conditional_single), R2-m2 (BYE vs BYE -> conditional_either)
        self.assertEqual(pv["conditional_either_count"], 2)
        self.assertEqual(pv["conditional_single_count"], 1)

        # Exclude 1 conditional candidate so total == 2 (can test excluded_slot_keys)
        first_key = pv["candidates"][0]["slot_key"]
        res = generate_plate_draw(draw, excluded_slot_keys=[first_key], seed=3)
        self.assertEqual(res["entrants_placed"], 2)

        # Verify an already-decided Plate match is NEVER overwritten when its Main feeder changes
        plate_draw = Draw.objects.get(edition=self.edition, slug=res["plate_draw_slug"])
        pm = plate_draw.matches.get(round__round_number=1)
        pm.winner = pm.entrant_a
        pm.outcome_type = TournamentMatch.OutcomeType.COMPLETED
        pm.raw_score = "6-1 6-2"
        pm.save()

        # Now decide the Main match feeding pm.entrant_a -> pm must stay COMPLETED with winner=pm.entrant_a
        main_m = pm.entrant_a.feeder_match
        self.client.patch(
            f"/v1/competitions/organiser/matches/{main_m.id}/",
            data=json.dumps({"winner_id": main_m.entrant_a_id, "raw_score": "6-0 6-0"}),
            content_type="application/json",
            **_auth_headers(self.organiser),
        )
        pm.refresh_from_db()
        self.assertEqual(pm.outcome_type, TournamentMatch.OutcomeType.COMPLETED)
        self.assertEqual(pm.raw_score, "6-1 6-2")
