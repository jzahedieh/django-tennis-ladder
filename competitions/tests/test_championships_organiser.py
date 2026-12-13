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
from competitions.permissions import (
    BROOKSIDE_ORGANISER_GROUP,
    CHAMPIONSHIP_ORGANISER_GROUP,
)
from competitions.services.draw_builder import generate_knockout_bracket


def _auth_headers(user: User) -> dict:
    token, _ = create_access_token(user)
    return {"HTTP_AUTHORIZATION": f"Bearer {token}"}


class ChampionshipsOrganiserAndSeedingTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        call_command("seed_brookside_rulesets")
        cls.ruleset = HandicapRuleSet.objects.get(year=2026)

        cls.champ_group, _ = Group.objects.get_or_create(
            name=CHAMPIONSHIP_ORGANISER_GROUP
        )
        cls.brookside_group, _ = Group.objects.get_or_create(
            name=BROOKSIDE_ORGANISER_GROUP
        )

        cls.champ_org = User.objects.create_user(
            username="champ_org",
            email="champ.org@example.com",
            password="Password123!",
        )
        cls.champ_org.groups.add(cls.champ_group)

        cls.brookside_org = User.objects.create_user(
            username="brook_org",
            email="brook.org@example.com",
            password="Password123!",
        )
        cls.brookside_org.groups.add(cls.brookside_group)

        cls.staff_user = User.objects.create_user(
            username="staff_user",
            email="staff@example.com",
            password="Password123!",
            is_staff=True,
        )
        cls.regular_user = User.objects.create_user(
            username="regular_user",
            email="regular@example.com",
            password="Password123!",
        )

        cls.brookside = Competition.objects.create(
            name="Brookside",
            slug="brookside",
            competition_type=Competition.CompetitionType.HANDICAP,
        )
        cls.championships = Competition.objects.create(
            name="Club Championships",
            slug="championships",
            competition_type=Competition.CompetitionType.CHAMPIONSHIP,
        )

        cls.brookside_draft = CompetitionEdition.objects.create(
            competition=cls.brookside,
            year=2027,
            slug="2027",
            name="Brookside 2027",
            status=CompetitionEdition.Status.UPCOMING,
            is_public=False,
            handicap_ruleset=cls.ruleset,
        )
        cls.champs_2026 = CompetitionEdition.objects.create(
            competition=cls.championships,
            year=2026,
            slug="2026",
            name="Club Championships 2026",
            status=CompetitionEdition.Status.ACTIVE,
            is_public=False,
            rules_config={
                "third_set_format": "match_tb10",
                "late_round_from": "qf",
                "deuce_rule": "advantage",
                "default_surface": "Hard courts default",
                "balls_policy": "Players bring own balls",
                "match_guidance": "Full 3rd set from QFs onwards.",
            },
        )

        cls.comp_a = Competitor.objects.create(
            first_name="Alice", last_name="Smith", gender="women"
        )
        cls.comp_b = Competitor.objects.create(
            first_name="Bob", last_name="Jones", gender="men"
        )
        cls.comp_c = Competitor.objects.create(
            first_name="Carol", last_name="White", gender="women"
        )
        cls.comp_d = Competitor.objects.create(
            first_name="Dave", last_name="Green", gender="men"
        )

    def _create_unplayed_match(
        self, edition: CompetitionEdition, draw_slug: str = "mens-singles"
    ) -> tuple[Draw, DrawEntrant, TournamentMatch]:
        draw = Draw.objects.create(
            edition=edition,
            name="Men's Singles",
            slug=draw_slug,
            gender_category=Draw.GenderCategory.MEN,
            is_doubles=False,
            draw_format=Draw.DrawFormat.KNOCKOUT,
            draw_size=2,
        )
        e1 = DrawEntrant.objects.create(draw=draw, raw_label="Alice Smith")
        DrawEntrantMember.objects.create(
            entrant=e1, competitor=self.comp_a, slot=1, raw_name="Alice Smith"
        )
        e2 = DrawEntrant.objects.create(draw=draw, raw_label="Bob Jones")
        DrawEntrantMember.objects.create(
            entrant=e2, competitor=self.comp_b, slot=1, raw_name="Bob Jones"
        )
        rnd = Round.objects.create(draw=draw, round_number=1, name="Final")
        match = TournamentMatch.objects.create(
            draw=draw,
            round=rnd,
            position_in_round=1,
            source_key="r1-m1",
            entrant_a=e1,
            entrant_b=e2,
        )
        return draw, e1, match

    def test_championship_organiser_group_exists_from_migration(self):
        self.assertTrue(Group.objects.filter(name=CHAMPIONSHIP_ORGANISER_GROUP).exists())

    def test_role_isolation_between_championships_and_brookside(self):
        # 1. /organiser/competitions/ lists only permitted competitions
        resp_c = self.client.get(
            "/v1/competitions/organiser/competitions/",
            **_auth_headers(self.champ_org),
        )
        self.assertEqual(resp_c.status_code, 200)
        self.assertEqual(
            [c["slug"] for c in resp_c.json()["competitions"]], ["championships"]
        )

        resp_b = self.client.get(
            "/v1/competitions/organiser/competitions/",
            **_auth_headers(self.brookside_org),
        )
        self.assertEqual(resp_b.status_code, 200)
        self.assertEqual(
            [c["slug"] for c in resp_b.json()["competitions"]], ["brookside"]
        )

        resp_staff = self.client.get(
            "/v1/competitions/organiser/competitions/",
            **_auth_headers(self.staff_user),
        )
        self.assertEqual(resp_staff.status_code, 200)
        self.assertEqual(
            {c["slug"] for c in resp_staff.json()["competitions"]},
            {"brookside", "championships"},
        )

        self.assertEqual(
            self.client.get(
                "/v1/competitions/organiser/competitions/",
                **_auth_headers(self.regular_user),
            ).status_code,
            403,
        )

        # 2. Draft visibility isolation on public edition detail endpoint
        self.assertEqual(
            self.client.get(
                "/v1/competitions/championships/2026/",
                **_auth_headers(self.champ_org),
            ).status_code,
            200,
        )
        self.assertEqual(
            self.client.get(
                "/v1/competitions/brookside/2027/",
                **_auth_headers(self.champ_org),
            ).status_code,
            404,
        )
        self.assertEqual(
            self.client.get(
                "/v1/competitions/championships/2026/",
                **_auth_headers(self.brookside_org),
            ).status_code,
            404,
        )
        self.assertEqual(
            self.client.get(
                "/v1/competitions/brookside/2027/",
                **_auth_headers(self.brookside_org),
            ).status_code,
            200,
        )

        # 3. Cross-competition organiser workspace & shared entity endpoint isolation
        self.assertEqual(
            self.client.get(
                "/v1/competitions/organiser/competitions/championships/2026/workspace/",
                **_auth_headers(self.champ_org),
            ).status_code,
            200,
        )
        self.assertEqual(
            self.client.get(
                "/v1/competitions/organiser/competitions/brookside/2027/workspace/",
                **_auth_headers(self.champ_org),
            ).status_code,
            403,
        )
        self.assertEqual(
            self.client.get(
                "/v1/competitions/organiser/brookside/editions/",
                **_auth_headers(self.champ_org),
            ).status_code,
            403,
        )
        self.assertEqual(
            self.client.get(
                "/v1/competitions/organiser/competitions/championships/2026/workspace/",
                **_auth_headers(self.brookside_org),
            ).status_code,
            403,
        )

        _, champ_ent, champ_match = self._create_unplayed_match(self.champs_2026)
        _, brook_ent, brook_match = self._create_unplayed_match(self.brookside_draft)

        # championship_organiser can edit Championships match & entrant, but gets 403 on Brookside
        ok_match = self.client.patch(
            f"/v1/competitions/organiser/matches/{champ_match.id}/",
            data=json.dumps(
                {
                    "winner_id": champ_ent.id,
                    "outcome_type": "completed",
                    "raw_score": "6-4 3-6 10-7",
                }
            ),
            content_type="application/json",
            **_auth_headers(self.champ_org),
        )
        self.assertEqual(ok_match.status_code, 200)
        self.assertEqual(ok_match.json()["match"]["sets"][2]["a"], 10)

        self.assertEqual(
            self.client.patch(
                f"/v1/competitions/organiser/matches/{brook_match.id}/",
                data=json.dumps({"winner_id": brook_ent.id, "outcome_type": "completed"}),
                content_type="application/json",
                **_auth_headers(self.champ_org),
            ).status_code,
            403,
        )
        self.assertEqual(
            self.client.patch(
                f"/v1/competitions/organiser/entrants/{brook_ent.id}/",
                data=json.dumps({"seed": 1}),
                content_type="application/json",
                **_auth_headers(self.champ_org),
            ).status_code,
            403,
        )

        # brookside_organiser gets 403 on Championships match & entrant
        self.assertEqual(
            self.client.patch(
                f"/v1/competitions/organiser/matches/{champ_match.id}/",
                data=json.dumps({"winner_id": champ_ent.id, "outcome_type": "completed"}),
                content_type="application/json",
                **_auth_headers(self.brookside_org),
            ).status_code,
            403,
        )
        self.assertEqual(
            self.client.patch(
                f"/v1/competitions/organiser/entrants/{champ_ent.id}/",
                data=json.dumps({"seed": 1}),
                content_type="application/json",
                **_auth_headers(self.brookside_org),
            ).status_code,
            403,
        )

    def test_edition_creation_copies_rules_and_rejects_rules_config_on_brookside(self):
        # Creating 2027 Club Championships edition copies 2026 rules_config and leaves handicap_ruleset=None
        resp = self.client.post(
            "/v1/competitions/organiser/competitions/championships/editions/",
            data=json.dumps({"year": 2027}),
            content_type="application/json",
            **_auth_headers(self.champ_org),
        )
        self.assertEqual(resp.status_code, 201)
        body = resp.json()
        self.assertFalse(body["has_handicap_ruleset"])
        self.assertIsNone(body["handicap_ruleset_id"])
        self.assertEqual(body["rules_config"]["third_set_format"], "match_tb10")
        self.assertEqual(body["rules_config"]["late_round_from"], "qf")
        self.assertEqual(body["rules_config"]["default_surface"], "Hard courts default")

        # copy_rules_from_previous=False starts from normalized defaults
        resp_clean = self.client.post(
            "/v1/competitions/organiser/competitions/championships/editions/",
            data=json.dumps({"year": 2028, "copy_rules_from_previous": False}),
            content_type="application/json",
            **_auth_headers(self.champ_org),
        )
        self.assertEqual(resp_clean.status_code, 201)
        self.assertEqual(
            resp_clean.json()["rules_config"]["third_set_format"], "full_set_tb7"
        )
        self.assertIsNone(resp_clean.json()["rules_config"]["late_round_from"])

        # PATCH rules_config validates and persists
        patch_ok = self.client.patch(
            "/v1/competitions/organiser/competitions/championships/2027/",
            data=json.dumps(
                {
                    "rules_config": {
                        "third_set_format": "match_tb10_optional",
                        "late_round_from": "sf",
                        "deuce_rule": "sudden_death",
                        "default_surface": "Hard or astro",
                        "balls_policy": "Finals only",
                        "match_guidance": "5 min warm-up",
                    }
                }
            ),
            content_type="application/json",
            **_auth_headers(self.champ_org),
        )
        self.assertEqual(patch_ok.status_code, 200)
        rc = patch_ok.json()["rules_config"]
        self.assertEqual(rc["third_set_format"], "match_tb10_optional")
        self.assertEqual(rc["late_round_from"], "sf")
        self.assertEqual(rc["deuce_rule"], "sudden_death")

        # PATCH rules_config on Brookside -> 400
        patch_hc_bad = self.client.patch(
            "/v1/competitions/organiser/competitions/brookside/2027/",
            data=json.dumps({"rules_config": {"third_set_format": "match_tb10"}}),
            content_type="application/json",
            **_auth_headers(self.brookside_org),
        )
        self.assertEqual(patch_hc_bad.status_code, 400)

    def test_non_handicap_chosen_doubles_import_creates_pairs_without_ratings_or_tbc(self):
        csv_text = (
            '"Titel","Name","Email"\n'
            '"Club Championships: Mixed Doubles","Alice Smith & Bob Jones","alice@example.com"\n'
            '"Club Championships: Mixed Doubles","Carol White & Dave Green","carol@example.com"\n'
        )
        prev_resp = self.client.post(
            "/v1/competitions/organiser/competitions/championships/2026/entries/csv-preview/",
            data=json.dumps({"event_key": "auto", "csv_text": csv_text}),
            content_type="application/json",
            **_auth_headers(self.champ_org),
        )
        self.assertEqual(prev_resp.status_code, 200)
        pv = prev_resp.json()
        self.assertEqual(pv["total_rows"], 2)
        self.assertTrue(all(len(r["members"]) == 2 for r in pv["rows"]))
        self.assertTrue(all(r["auto_grade"] == "" for r in pv["rows"]))

        commit_rows = []
        for r in pv["rows"]:
            commit_rows.append(
                {
                    "event_key": r["event_key"],
                    "members": [
                        {
                            "competitor_id": m["competitor_id"],
                            "ladder_player_id": m["ladder_player_id"],
                            "raw_name": m["raw_name"],
                            "gender": "",
                        }
                        for m in r["members"]
                    ],
                    "parsed_team": None,
                    "grade": "",
                    "notes": "",
                    "skip": False,
                }
            )

        commit_resp = self.client.post(
            "/v1/competitions/organiser/competitions/championships/2026/entries/csv-commit/",
            data=json.dumps(
                {
                    "event_key": "auto",
                    "rows": commit_rows,
                    "create_draw_if_missing": True,
                    "auto_assign_ratings": True,
                }
            ),
            content_type="application/json",
            **_auth_headers(self.champ_org),
        )
        self.assertEqual(commit_resp.status_code, 200)
        c_body = commit_resp.json()
        self.assertEqual(c_body["entrants_created"], 2)
        self.assertEqual(c_body["ratings_created"], 0)
        self.assertEqual(
            EditionRating.objects.filter(edition=self.champs_2026).count(), 0
        )

        # Manual entry of a 3rd chosen doubles pair also creates 0 ratings & empty effective_grade
        comp_e = Competitor.objects.create(first_name="Evan", last_name="Young", gender="men")
        comp_f = Competitor.objects.create(first_name="Fay", last_name="King", gender="women")
        manual_resp = self.client.post(
            "/v1/competitions/organiser/competitions/championships/2026/entries/",
            data=json.dumps(
                {
                    "category": "mixed",
                    "is_doubles": True,
                    "add_to_draw": True,
                    "competitor_ids": [comp_e.id, comp_f.id],
                    "grade": "B",
                }
            ),
            content_type="application/json",
            **_auth_headers(self.champ_org),
        )
        self.assertEqual(manual_resp.status_code, 201)
        self.assertEqual(manual_resp.json()["grade"], "")
        self.assertIsNone(manual_resp.json()["rating_id"])
        self.assertEqual(
            EditionRating.objects.filter(edition=self.champs_2026).count(), 0
        )

        draw = Draw.objects.get(edition=self.champs_2026, slug="mixed-doubles")
        self.assertEqual(draw.entrants.count(), 3)
        for ent in draw.entrants.all():
            self.assertEqual(ent.members.count(), 2)
            self.assertEqual(ent.effective_grade, "")

    def _create_draw_with_entrants(
        self, count: int, seed_count: int = 0
    ) -> tuple[Draw, list[DrawEntrant]]:
        draw = Draw.objects.create(
            edition=self.champs_2026,
            name=f"Draw {count}-{seed_count}",
            slug=f"draw-{count}-{seed_count}-{Draw.objects.count()}",
            gender_category=Draw.GenderCategory.MEN,
            is_doubles=False,
        )
        entrants = []
        for idx in range(1, count + 1):
            comp = Competitor.objects.create(
                first_name=f"Player{idx}", last_name=f"Seed{idx if idx <= seed_count else 0}"
            )
            ent = DrawEntrant.objects.create(
                draw=draw,
                raw_label=comp.full_display_name,
                seed=idx if idx <= seed_count else None,
            )
            DrawEntrantMember.objects.create(
                entrant=ent,
                competitor=comp,
                slot=1,
                raw_name=comp.full_display_name,
            )
            entrants.append(ent)
        return draw, entrants

    def _extract_r1_lines(self, draw: Draw) -> list[DrawEntrant]:
        r1 = draw.rounds.get(round_number=1)
        lines: list[DrawEntrant] = []
        for m in r1.matches.select_related("entrant_a", "entrant_b").order_by(
            "position_in_round"
        ):
            lines.append(m.entrant_a)
            lines.append(m.entrant_b)
        return lines

    def test_seeded_knockout_placement_sizes_4_8_16_32_and_bye_priority(self):
        # Sizes 4, 8, 16, 32 with full seeds
        for size in (4, 8, 16, 32):
            seed_cap = min(size // 2, 16)
            draw, _ = self._create_draw_with_entrants(size, seed_count=seed_cap)
            res = generate_knockout_bracket(draw, seed=42)
            self.assertEqual(res["draw_size"], size)
            self.assertEqual(res["byes_count"], 0)
            lines = self._extract_r1_lines(draw)
            seed_pos = {
                ent.seed: idx for idx, ent in enumerate(lines) if ent.seed is not None
            }
            # Seed 1 top line, Seed 2 bottom line
            self.assertEqual(seed_pos[1], 0)
            self.assertEqual(seed_pos[2], size - 1)
            if size >= 8:
                # Seeds 3-4 in opposite halves
                self.assertEqual(
                    {seed_pos[3] // (size // 2), seed_pos[4] // (size // 2)},
                    {0, 1},
                )
            if size >= 16:
                # Seeds 5-8 one per quarter
                q_buckets = {seed_pos[s] // (size // 4) for s in (5, 6, 7, 8)}
                self.assertEqual(len(q_buckets), 4)
                # Seeds 1-4 also occupy all 4 quarters
                top_q_buckets = {seed_pos[s] // (size // 4) for s in (1, 2, 3, 4)}
                self.assertEqual(top_q_buckets, {0, 1, 2, 3})
            if size >= 32:
                # Seeds 9-16 one per eighth
                e_buckets = {seed_pos[s] // (size // 8) for s in range(9, 17)}
                self.assertEqual(len(e_buckets), 8)

        # BYE priority Case A: 13 entrants + 4 seeds -> 16-draw, 3 BYEs -> Seeds 1, 2, 3 get BYEs, Seed 4 plays R1
        draw13, ents13 = self._create_draw_with_entrants(13, seed_count=4)
        res13 = generate_knockout_bracket(draw13, seed=99)
        self.assertEqual(res13["draw_size"], 16)
        self.assertEqual(res13["byes_count"], 3)
        r1_matches13 = list(
            draw13.rounds.get(round_number=1).matches.order_by("position_in_round")
        )
        bye_winner_seeds13 = {
            m.winner.seed
            for m in r1_matches13
            if m.outcome_type == TournamentMatch.OutcomeType.BYE
        }
        self.assertEqual(bye_winner_seeds13, {1, 2, 3})
        # Verify Seed 4 plays a real opponent in R1 (not BYE)
        m_seed4 = next(
            m
            for m in r1_matches13
            if ents13[3].id in {m.entrant_a_id, m.entrant_b_id}
        )
        self.assertEqual(m_seed4.outcome_type, TournamentMatch.OutcomeType.UNPLAYED)
        self.assertFalse(m_seed4.entrant_a.is_bye)
        self.assertFalse(m_seed4.entrant_b.is_bye)

        # Verify Seeds 1, 2, 3 were propagated to Round 2
        r2_matches13 = list(draw13.rounds.get(round_number=2).matches.all())
        r2_entrant_seeds = {
            e.seed
            for m in r2_matches13
            for e in (m.entrant_a, m.entrant_b)
            if e is not None and e.seed is not None
        }
        self.assertEqual(r2_entrant_seeds, {1, 2, 3})

        # BYE priority Case B: 10 entrants + 4 seeds -> 16-draw, 6 BYEs -> Seeds 1-4 + 2 balanced unseeded BYEs
        draw10, _ = self._create_draw_with_entrants(10, seed_count=4)
        res10 = generate_knockout_bracket(draw10, seed=11)
        self.assertEqual(res10["draw_size"], 16)
        self.assertEqual(res10["byes_count"], 6)
        r1_matches10 = list(
            draw10.rounds.get(round_number=1).matches.order_by("position_in_round")
        )
        bye_matches10 = [
            m for m in r1_matches10 if m.outcome_type == TournamentMatch.OutcomeType.BYE
        ]
        self.assertEqual(len(bye_matches10), 6)
        self.assertTrue({1, 2, 3, 4}.issubset({m.winner.seed for m in bye_matches10}))
        top_half_byes = sum(1 for m in bye_matches10 if m.position_in_round <= 4)
        bot_half_byes = sum(1 for m in bye_matches10 if m.position_in_round > 4)
        self.assertEqual(top_half_byes, 3)
        self.assertEqual(bot_half_byes, 3)

        # Unseeded draw still works cleanly with balanced BYEs
        draw_unseeded, _ = self._create_draw_with_entrants(6, seed_count=0)
        res_u = generate_knockout_bracket(draw_unseeded, seed=5)
        self.assertEqual(res_u["draw_size"], 8)
        self.assertEqual(res_u["byes_count"], 2)

    def test_seed_patch_validation_duplicate_rejection_and_clear(self):
        draw, ents = self._create_draw_with_entrants(4, seed_count=0)

        r1 = self.client.patch(
            f"/v1/competitions/organiser/entrants/{ents[0].id}/",
            data=json.dumps({"seed": 1}),
            content_type="application/json",
            **_auth_headers(self.champ_org),
        )
        self.assertEqual(r1.status_code, 200)
        self.assertEqual(r1.json()["seed"], 1)

        # Duplicate seed in same draw -> 400
        r_dup = self.client.patch(
            f"/v1/competitions/organiser/entrants/{ents[1].id}/",
            data=json.dumps({"seed": 1}),
            content_type="application/json",
            **_auth_headers(self.champ_org),
        )
        self.assertEqual(r_dup.status_code, 400)

        # Negative / zero seed -> 400
        r_zero = self.client.patch(
            f"/v1/competitions/organiser/entrants/{ents[1].id}/",
            data=json.dumps({"seed": 0}),
            content_type="application/json",
            **_auth_headers(self.champ_org),
        )
        self.assertEqual(r_zero.status_code, 400)

        # clear_seed clears existing seed
        r_clr = self.client.patch(
            f"/v1/competitions/organiser/entrants/{ents[0].id}/",
            data=json.dumps({"clear_seed": True}),
            content_type="application/json",
            **_auth_headers(self.champ_org),
        )
        self.assertEqual(r_clr.status_code, 200)
        self.assertIsNone(r_clr.json()["seed"])
