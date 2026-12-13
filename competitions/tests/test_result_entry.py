import datetime
import json
from unittest.mock import patch

from django.contrib.auth.models import User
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
from competitions.services.draw_builder import generate_knockout_bracket
from competitions.services.plate_builder import (
    generate_plate_draw,
    preview_plate_candidates,
)
from ladder.models import Player


def _auth_headers(user: User) -> dict:
    token, _ = create_access_token(user)
    return {"HTTP_AUTHORIZATION": f"Bearer {token}"}


class CompetitionResultEntryTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        call_command("seed_brookside_rulesets")
        cls.ruleset = HandicapRuleSet.objects.get(year=2026)

        cls.user_a = User.objects.create_user(
            username="player_a",
            email="a@example.com",
            password="Password123!",
        )
        cls.user_b = User.objects.create_user(
            username="player_b",
            email="b@example.com",
            password="Password123!",
        )
        cls.user_c = User.objects.create_user(
            username="player_c",
            email="c@example.com",
            password="Password123!",
        )
        cls.user_d = User.objects.create_user(
            username="player_d",
            email="d@example.com",
            password="Password123!",
        )
        cls.outsider = User.objects.create_user(
            username="outsider",
            email="outsider@example.com",
            password="Password123!",
        )

        # User A links via ladder_player.user; User B links via Competitor.user directly
        cls.lp_a = Player.objects.create(
            first_name="Alice", last_name="Adams", user=cls.user_a
        )
        cls.comp_a = Competitor.objects.create(
            first_name="Alice",
            last_name="Adams",
            gender="women",
            ladder_player=cls.lp_a,
        )
        cls.comp_b = Competitor.objects.create(
            first_name="Bob",
            last_name="Brown",
            gender="men",
            user=cls.user_b,
        )
        cls.comp_c = Competitor.objects.create(
            first_name="Charlie",
            last_name="Clark",
            gender="men",
            user=cls.user_c,
        )
        cls.comp_d = Competitor.objects.create(
            first_name="Dana",
            last_name="Davis",
            gender="women",
            user=cls.user_d,
        )

        cls.brookside = Competition.objects.create(
            name="Brookside Tournament",
            slug="brookside",
            competition_type=Competition.CompetitionType.HANDICAP,
        )
        cls.championships = Competition.objects.create(
            name="Club Championships",
            slug="championships",
            competition_type=Competition.CompetitionType.CHAMPIONSHIP,
        )

    def _make_edition(
        self,
        comp: Competition,
        year: int,
        *,
        status: str = CompetitionEdition.Status.ACTIVE,
        is_public: bool = True,
        ruleset: HandicapRuleSet | None = None,
    ) -> CompetitionEdition:
        return CompetitionEdition.objects.create(
            competition=comp,
            year=year,
            slug=str(year),
            name=f"{comp.name} {year}",
            start_date=datetime.date(year, 5, 1),
            end_date=datetime.date(year, 5, 21),
            finals_date=datetime.date(year, 5, 21),
            status=status,
            is_public=is_public,
            handicap_ruleset=ruleset,
        )

    def _add_entrant(
        self, draw: Draw, comps: list[Competitor], *, grade: str = ""
    ) -> DrawEntrant:
        label = " & ".join(c.full_display_name for c in comps)
        ent = DrawEntrant.objects.create(
            draw=draw,
            raw_label=label,
            effective_grade=grade,
        )
        for idx, comp in enumerate(comps, start=1):
            DrawEntrantMember.objects.create(
                entrant=ent,
                competitor=comp,
                slot=idx,
                raw_name=comp.full_display_name,
            )
        if grade and draw.edition.handicap_ruleset_id is not None:
            if draw.gender_category == Draw.GenderCategory.MIXED and len(comps) == 2:
                c1, c2 = sorted(comps, key=lambda c: c.id)
                EditionRating.objects.get_or_create(
                    edition=draw.edition,
                    category=EditionRating.Category.MIXED,
                    competitor_a=c1,
                    competitor_b=c2,
                    defaults={"grade": grade},
                )
            elif draw.gender_category in {
                Draw.GenderCategory.MEN,
                Draw.GenderCategory.WOMEN,
            }:
                for comp in comps:
                    EditionRating.objects.get_or_create(
                        edition=draw.edition,
                        category=draw.gender_category,
                        competitor=comp,
                        defaults={"grade": grade},
                    )
        ent.recompute_pair_key(save=True)
        return ent

    def _build_4_entrant_bracket(
        self,
        edition: CompetitionEdition,
        *,
        slug: str = "mens-singles",
        name: str = "Men's Singles",
        is_doubles: bool = False,
        gender_category: str = Draw.GenderCategory.MEN,
    ) -> tuple[Draw, list[DrawEntrant], list[TournamentMatch]]:
        draw = Draw.objects.create(
            edition=edition,
            name=name,
            slug=slug,
            gender_category=gender_category,
            is_doubles=is_doubles,
            draw_format=Draw.DrawFormat.KNOCKOUT,
            draw_size=4,
        )
        if is_doubles:
            e1 = self._add_entrant(draw, [self.comp_a, self.comp_d], grade="D")
            e2 = self._add_entrant(draw, [self.comp_b, self.comp_c], grade="F")
            c5 = Competitor.objects.create(first_name="Evan", last_name="Evans", gender="men")
            c6 = Competitor.objects.create(first_name="Fay", last_name="Fox", gender="women")
            c7 = Competitor.objects.create(first_name="Gus", last_name="Gray", gender="men")
            c8 = Competitor.objects.create(first_name="Hana", last_name="Hill", gender="women")
            e3 = self._add_entrant(draw, [c5, c6], grade="G")
            e4 = self._add_entrant(draw, [c7, c8], grade="H")
        else:
            e1 = self._add_entrant(draw, [self.comp_a], grade="C")
            e2 = self._add_entrant(draw, [self.comp_b], grade="F")
            e3 = self._add_entrant(draw, [self.comp_c], grade="E")
            e4 = self._add_entrant(draw, [self.comp_d], grade="G")

        r1 = Round.objects.create(draw=draw, round_number=1, name="Semi-Finals")
        r2 = Round.objects.create(draw=draw, round_number=2, name="Final")
        m1 = TournamentMatch.objects.create(
            draw=draw,
            round=r1,
            position_in_round=1,
            source_key="r1-1",
            entrant_a=e1,
            entrant_b=e2,
        )
        m2 = TournamentMatch.objects.create(
            draw=draw,
            round=r1,
            position_in_round=2,
            source_key="r1-2",
            entrant_a=e3,
            entrant_b=e4,
        )
        mf = TournamentMatch.objects.create(
            draw=draw,
            round=r2,
            position_in_round=1,
            source_key="r2-1",
            source_match_a=m1,
            source_match_b=m2,
        )
        return draw, [e1, e2, e3, e4], [m1, m2, mf]

    def test_live_tournament_gate_blocks_upcoming_completed_and_draft(self):
        # 1. Upcoming edition -> closed
        ed_up = self._make_edition(
            self.brookside,
            2027,
            status=CompetitionEdition.Status.UPCOMING,
            is_public=True,
            ruleset=self.ruleset,
        )
        _, _, matches_up = self._build_4_entrant_bracket(ed_up)

        resp = self.client.get(
            "/v1/competitions/brookside/results/entry/",
            **_auth_headers(self.user_a),
        )
        self.assertEqual(resp.status_code, 200)
        body = resp.json()
        self.assertFalse(body["is_open"])
        self.assertFalse(body["has_active_edition"])
        self.assertIn("not started", body["closed_reason"].lower())

        post_resp = self.client.post(
            f"/v1/competitions/brookside/results/entry/{matches_up[0].id}/",
            data=json.dumps(
                {
                    "outcome": "won",
                    "sets": [
                        {"my_games": 6, "opp_games": 4},
                        {"my_games": 6, "opp_games": 3},
                    ],
                }
            ),
            content_type="application/json",
            **_auth_headers(self.user_a),
        )
        self.assertEqual(post_resp.status_code, 400)

        # 2. Completed edition -> closed
        ed_up.status = CompetitionEdition.Status.COMPLETED
        ed_up.save(update_fields=["status"])
        resp_done = self.client.get(
            "/v1/competitions/brookside/results/entry/",
            **_auth_headers(self.user_a),
        )
        self.assertEqual(resp_done.status_code, 200)
        self.assertFalse(resp_done.json()["is_open"])
        self.assertIn("completed", resp_done.json()["closed_reason"].lower())

        # 3. Non-public active draft edition -> closed
        ed_up.status = CompetitionEdition.Status.ACTIVE
        ed_up.is_public = False
        ed_up.save(update_fields=["status", "is_public"])
        resp_draft = self.client.get(
            "/v1/competitions/brookside/results/entry/",
            **_auth_headers(self.user_a),
        )
        self.assertEqual(resp_draft.status_code, 200)
        self.assertFalse(resp_draft.json()["is_open"])

    def test_identity_matching_doubles_partners_and_outsider_403(self):
        ed = self._make_edition(
            self.brookside, 2028, status=CompetitionEdition.Status.ACTIVE, ruleset=self.ruleset
        )
        _, _, [m1, _, _] = self._build_4_entrant_bracket(
            ed,
            slug="mixed-doubles",
            name="Mixed Doubles",
            is_doubles=True,
            gender_category=Draw.GenderCategory.MIXED,
        )

        # Anonymous -> 401
        self.assertEqual(
            self.client.get("/v1/competitions/brookside/results/entry/").status_code,
            401,
        )

        # Alice (via ladder_player.user) sees her match + partner Dana + handicap
        resp_a = self.client.get(
            "/v1/competitions/brookside/results/entry/",
            **_auth_headers(self.user_a),
        )
        self.assertEqual(resp_a.status_code, 200)
        data_a = resp_a.json()
        self.assertTrue(data_a["is_open"])
        self.assertEqual(data_a["scoring_format"], "handicap_win_by_two")
        self.assertEqual(len(data_a["playable_matches"]), 1)
        pm = data_a["playable_matches"][0]
        self.assertEqual(pm["match_id"], m1.id)
        self.assertEqual(pm["partner_name"], "Dana Davis")
        self.assertEqual(pm["my_grade"], "D")
        self.assertEqual(pm["opponent_grade"], "F")
        self.assertIsNotNone(pm["handicap"])
        self.assertEqual(pm["handicap"]["status"], "ok")

        # Outsider cannot submit someone else's match
        bad = self.client.post(
            f"/v1/competitions/brookside/results/entry/{m1.id}/",
            data=json.dumps(
                {
                    "outcome": "won",
                    "sets": [
                        {"my_games": 6, "opp_games": 4},
                        {"my_games": 6, "opp_games": 3},
                    ],
                }
            ),
            content_type="application/json",
            **_auth_headers(self.outsider),
        )
        self.assertEqual(bad.status_code, 403)

        # Partner Dana (user_d) or Opponent Bob (user_b) can submit on behalf of their pair
        ok_b = self.client.post(
            f"/v1/competitions/brookside/results/entry/{m1.id}/",
            data=json.dumps(
                {
                    "outcome": "lost",
                    "sets": [
                        {"my_games": 4, "opp_games": 6},
                        {"my_games": 3, "opp_games": 6},
                    ],
                }
            ),
            content_type="application/json",
            **_auth_headers(self.user_b),
        )
        self.assertEqual(ok_b.status_code, 200)
        m1.refresh_from_db()
        # Alice & Dana (entrant_a) won; sets_json is in entrant_a's perspective
        self.assertEqual(m1.winner_id, m1.entrant_a_id)
        self.assertEqual(
            m1.sets_json,
            [{"a": 6, "b": 4, "tb": None}, {"a": 6, "b": 3, "tb": None}],
        )
        self.assertEqual(m1.raw_score, "6-4 6-3")
        self.assertEqual(m1.entered_by_id, self.user_b.id)
        self.assertIsNotNone(m1.handicap_snapshot_json)

    def test_brookside_win_by_two_and_standard_set_validation(self):
        ed = self._make_edition(
            self.brookside, 2028, status=CompetitionEdition.Status.ACTIVE, ruleset=self.ruleset
        )
        _, [e1, e2, _, _], [m1, m2, mf] = self._build_4_entrant_bracket(ed)

        # Invalid 3rd set for Brookside (standard 6-3 instead of win-by-2) -> 400
        bad_3rd = self.client.post(
            f"/v1/competitions/brookside/results/entry/{m1.id}/",
            data=json.dumps(
                {
                    "outcome": "won",
                    "sets": [
                        {"my_games": 6, "opp_games": 4},
                        {"my_games": 3, "opp_games": 6},
                        {"my_games": 6, "opp_games": 3},
                    ],
                }
            ),
            content_type="application/json",
            **_auth_headers(self.user_a),
        )
        self.assertEqual(bad_3rd.status_code, 400)

        # Invalid 3rd set with 1-0 or tiebreak -> 400
        bad_tb = self.client.post(
            f"/v1/competitions/brookside/results/entry/{m1.id}/",
            data=json.dumps(
                {
                    "outcome": "won",
                    "sets": [
                        {"my_games": 6, "opp_games": 4},
                        {"my_games": 3, "opp_games": 6},
                        {"my_games": 7, "opp_games": 6, "tb": 4},
                    ],
                }
            ),
            content_type="application/json",
            **_auth_headers(self.user_a),
        )
        self.assertEqual(bad_tb.status_code, 400)

        # Extra 3rd set when straight-sets 2-0 -> 400
        bad_extra = self.client.post(
            f"/v1/competitions/brookside/results/entry/{m1.id}/",
            data=json.dumps(
                {
                    "outcome": "won",
                    "sets": [
                        {"my_games": 6, "opp_games": 4},
                        {"my_games": 6, "opp_games": 4},
                        {"my_games": 2, "opp_games": 0},
                    ],
                }
            ),
            content_type="application/json",
            **_auth_headers(self.user_a),
        )
        self.assertEqual(bad_extra.status_code, 400)

        # Valid split + win-by-2 10-8 (from Bob's perspective, who won) -> 200
        ok = self.client.post(
            f"/v1/competitions/brookside/results/entry/{m1.id}/",
            data=json.dumps(
                {
                    "outcome": "won",
                    "sets": [
                        {"my_games": 4, "opp_games": 6},
                        {"my_games": 7, "opp_games": 6, "tb": 5},
                        {"my_games": 10, "opp_games": 8},
                    ],
                }
            ),
            content_type="application/json",
            **_auth_headers(self.user_b),
        )
        self.assertEqual(ok.status_code, 200)
        m1.refresh_from_db()
        mf.refresh_from_db()
        self.assertEqual(m1.winner_id, e2.id)
        self.assertEqual(m1.raw_score, "4-6 7-6(5) 10-8")
        # Stored in entrant_a (Alice) perspective:
        self.assertEqual(
            m1.sets_json,
            [
                {"a": 6, "b": 4, "tb": None},
                {"a": 6, "b": 7, "tb": 5},
                {"a": 8, "b": 10, "tb": None},
            ],
        )
        self.assertEqual(mf.entrant_a_id, e2.id)

        # Alice's context shows her entered match oriented from her perspective
        ctx_a = self.client.get(
            "/v1/competitions/brookside/results/entry/",
            **_auth_headers(self.user_a),
        ).json()
        self.assertEqual(len(ctx_a["entered_matches"]), 1)
        em = ctx_a["entered_matches"][0]
        self.assertFalse(em["did_win"])
        self.assertEqual(em["score_display"], "6-4, 6-7(5), 8-10")
        self.assertTrue(em["can_edit"])

    def test_club_championships_best_of_3_tb7_scoring(self):
        ed = self._make_edition(
            self.championships, 2028, status=CompetitionEdition.Status.ACTIVE
        )
        _, [e1, _, _, _], [m1, _, _] = self._build_4_entrant_bracket(ed)

        ctx = self.client.get(
            "/v1/competitions/championships/results/entry/",
            **_auth_headers(self.user_a),
        ).json()
        self.assertEqual(ctx["scoring_format"], "best_of_3_tb7")
        self.assertIsNone(ctx["playable_matches"][0]["handicap"])

        # Win-by-2 2-0 is rejected for Club Championships
        bad_wo2 = self.client.post(
            f"/v1/competitions/championships/results/entry/{m1.id}/",
            data=json.dumps(
                {
                    "outcome": "won",
                    "sets": [
                        {"my_games": 6, "opp_games": 4},
                        {"my_games": 4, "opp_games": 6},
                        {"my_games": 2, "opp_games": 0},
                    ],
                }
            ),
            content_type="application/json",
            **_auth_headers(self.user_a),
        )
        self.assertEqual(bad_wo2.status_code, 400)

        # Standard 3rd set 7-6(4) succeeds
        ok = self.client.post(
            f"/v1/competitions/championships/results/entry/{m1.id}/",
            data=json.dumps(
                {
                    "outcome": "won",
                    "sets": [
                        {"my_games": 6, "opp_games": 4},
                        {"my_games": 4, "opp_games": 6},
                        {"my_games": 7, "opp_games": 6, "tb": 4},
                    ],
                }
            ),
            content_type="application/json",
            **_auth_headers(self.user_a),
        )
        self.assertEqual(ok.status_code, 200)
        m1.refresh_from_db()
        self.assertEqual(m1.winner_id, e1.id)
        self.assertEqual(m1.raw_score, "6-4 4-6 7-6(4)")

    def test_retirements_and_walkovers(self):
        ed = self._make_edition(
            self.brookside, 2028, status=CompetitionEdition.Status.ACTIVE, ruleset=self.ruleset
        )
        _, [e1, e2, e3, e4], [m1, m2, _] = self._build_4_entrant_bracket(ed)

        # Retirement with partial score where opponent wins (Alice retired at 6-4 1-3)
        ret_resp = self.client.post(
            f"/v1/competitions/brookside/results/entry/{m1.id}/",
            data=json.dumps(
                {
                    "outcome": "retired",
                    "winner_side": "opponent",
                    "sets": [
                        {"my_games": 6, "opp_games": 4},
                        {"my_games": 1, "opp_games": 3},
                    ],
                }
            ),
            content_type="application/json",
            **_auth_headers(self.user_a),
        )
        self.assertEqual(ret_resp.status_code, 200)
        m1.refresh_from_db()
        self.assertEqual(m1.outcome_type, TournamentMatch.OutcomeType.RETIRED)
        self.assertEqual(m1.winner_id, e2.id)
        self.assertEqual(m1.raw_score, "4-6 3-1 ret.")

        # Walkover where Charlie wins
        wo_resp = self.client.post(
            f"/v1/competitions/brookside/results/entry/{m2.id}/",
            data=json.dumps(
                {
                    "outcome": "walkover",
                    "winner_side": "me",
                    "sets": [],
                }
            ),
            content_type="application/json",
            **_auth_headers(self.user_c),
        )
        self.assertEqual(wo_resp.status_code, 200)
        m2.refresh_from_db()
        self.assertEqual(m2.outcome_type, TournamentMatch.OutcomeType.WALKOVER)
        self.assertEqual(m2.winner_id, e3.id)
        self.assertEqual(m2.raw_score, "W/O")

    @patch("competitions.services.result_entry.notify_tournament_match_decided")
    def test_edit_delete_lock_and_first_submission_only_notifications(self, mock_notify):
        mock_notify.return_value = 1
        ed = self._make_edition(
            self.brookside, 2028, status=CompetitionEdition.Status.ACTIVE, ruleset=self.ruleset
        )
        _, [e1, e2, e3, _], [m1, m2, mf] = self._build_4_entrant_bracket(ed)

        # 1. First submission triggers notification once and sets result_notified_at
        r1 = self.client.post(
            f"/v1/competitions/brookside/results/entry/{m1.id}/",
            data=json.dumps(
                {
                    "outcome": "won",
                    "sets": [
                        {"my_games": 6, "opp_games": 4},
                        {"my_games": 6, "opp_games": 3},
                    ],
                }
            ),
            content_type="application/json",
            **_auth_headers(self.user_a),
        )
        self.assertEqual(r1.status_code, 200)
        self.assertEqual(mock_notify.call_count, 1)
        m1.refresh_from_db()
        self.assertIsNotNone(m1.result_notified_at)
        mf.refresh_from_db()
        self.assertEqual(mf.entrant_a_id, e1.id)

        # 2. Editing result (even flipping winner) does NOT re-notify and updates Final slot
        r_edit = self.client.put(
            f"/v1/competitions/brookside/results/entry/{m1.id}/",
            data=json.dumps(
                {
                    "outcome": "lost",
                    "sets": [
                        {"my_games": 3, "opp_games": 6},
                        {"my_games": 4, "opp_games": 6},
                    ],
                }
            ),
            content_type="application/json",
            **_auth_headers(self.user_a),
        )
        self.assertEqual(r_edit.status_code, 200)
        self.assertEqual(mock_notify.call_count, 1)
        mf.refresh_from_db()
        self.assertEqual(mf.entrant_a_id, e2.id)

        # 3. Deleting clears Final slot, preserves result_notified_at, and re-submit does NOT re-notify
        r_del = self.client.delete(
            f"/v1/competitions/brookside/results/entry/{m1.id}/",
            **_auth_headers(self.user_a),
        )
        self.assertEqual(r_del.status_code, 200)
        m1.refresh_from_db()
        mf.refresh_from_db()
        self.assertIsNone(m1.winner_id)
        self.assertEqual(m1.outcome_type, TournamentMatch.OutcomeType.UNPLAYED)
        self.assertIsNotNone(m1.result_notified_at)
        self.assertIsNone(mf.entrant_a_id)

        r_resubmit = self.client.post(
            f"/v1/competitions/brookside/results/entry/{m1.id}/",
            data=json.dumps(
                {
                    "outcome": "won",
                    "sets": [
                        {"my_games": 6, "opp_games": 2},
                        {"my_games": 6, "opp_games": 2},
                    ],
                }
            ),
            content_type="application/json",
            **_auth_headers(self.user_a),
        )
        self.assertEqual(r_resubmit.status_code, 200)
        self.assertEqual(mock_notify.call_count, 1)

        # 4. Once Final (downstream match) is played, m1 becomes locked for edit & delete
        self.client.post(
            f"/v1/competitions/brookside/results/entry/{m2.id}/",
            data=json.dumps(
                {
                    "outcome": "won",
                    "sets": [
                        {"my_games": 6, "opp_games": 1},
                        {"my_games": 6, "opp_games": 1},
                    ],
                }
            ),
            content_type="application/json",
            **_auth_headers(self.user_c),
        )
        self.client.post(
            f"/v1/competitions/brookside/results/entry/{mf.id}/",
            data=json.dumps(
                {
                    "outcome": "won",
                    "sets": [
                        {"my_games": 6, "opp_games": 4},
                        {"my_games": 6, "opp_games": 4},
                    ],
                }
            ),
            content_type="application/json",
            **_auth_headers(self.user_a),
        )

        ctx_a = self.client.get(
            "/v1/competitions/brookside/results/entry/",
            **_auth_headers(self.user_a),
        ).json()
        m1_row = next(r for r in ctx_a["entered_matches"] if r["match_id"] == m1.id)
        self.assertFalse(m1_row["can_edit"])
        self.assertFalse(m1_row["can_delete"])
        self.assertIn("next-round", m1_row["lock_reason"].lower())

        self.assertEqual(
            self.client.put(
                f"/v1/competitions/brookside/results/entry/{m1.id}/",
                data=json.dumps(
                    {
                        "outcome": "won",
                        "sets": [
                            {"my_games": 6, "opp_games": 0},
                            {"my_games": 6, "opp_games": 0},
                        ],
                    }
                ),
                content_type="application/json",
                **_auth_headers(self.user_a),
            ).status_code,
            400,
        )
        self.assertEqual(
            self.client.delete(
                f"/v1/competitions/brookside/results/entry/{m1.id}/",
                **_auth_headers(self.user_a),
            ).status_code,
            400,
        )

    def test_plate_eligibility_opt_out_and_plate_lock(self):
        ed = self._make_edition(
            self.brookside, 2028, status=CompetitionEdition.Status.ACTIVE, ruleset=self.ruleset
        )
        draw = Draw.objects.create(
            edition=ed,
            name="Men's Singles",
            slug="mens-singles",
            gender_category=Draw.GenderCategory.MEN,
            is_doubles=False,
            draw_format=Draw.DrawFormat.KNOCKOUT,
        )
        ent_a = self._add_entrant(draw, [self.comp_a], grade="C")
        ent_b = self._add_entrant(draw, [self.comp_b], grade="D")
        ent_c = self._add_entrant(draw, [self.comp_c], grade="E")
        ent_d = self._add_entrant(draw, [self.comp_d], grade="F")
        c5 = Competitor.objects.create(first_name="Evan", last_name="Evans", gender="men")
        c6 = Competitor.objects.create(first_name="Fay", last_name="Fox", gender="women")
        self._add_entrant(draw, [c5], grade="G")
        self._add_entrant(draw, [c6], grade="H")
        generate_knockout_bracket(draw, seed=42)

        r1_matches = list(draw.matches.filter(round__round_number=1).order_by("position_in_round"))
        # Find two playable R1 matches and play them so we have >=2 confirmed Plate candidates
        open_r1 = [
            m
            for m in r1_matches
            if m.outcome_type == TournamentMatch.OutcomeType.UNPLAYED
        ]
        self.assertEqual(len(open_r1), 2)

        # Ensure comp_b loses one R1 match and comp_c loses or wins the other
        for idx, m in enumerate(open_r1):
            # Force comp_b or comp_d to lose if present, otherwise entrant_b loses
            loser = m.entrant_b
            winner = m.entrant_a
            if m.entrant_a_id == ent_b.id:
                loser = m.entrant_a
                winner = m.entrant_b
            m.winner = winner
            m.outcome_type = TournamentMatch.OutcomeType.COMPLETED
            m.raw_score = "6-4 6-3"
            m.sets_json = [{"a": 6, "b": 4, "tb": None}, {"a": 6, "b": 3, "tb": None}]
            m.save()
            from competitions.services.entries import propagate_match_winner
            propagate_match_winner(m)

        # Find whoever actually lost in R1 (must include ent_b if ent_b was in R1; if ent_b got R1 BYE, make ent_b lose R2)
        if not any(m.winner_id != ent_b.id and (m.entrant_a_id == ent_b.id or m.entrant_b_id == ent_b.id) for m in open_r1):
            # ent_b got an R1 BYE -> let ent_b lose R2!
            r2_b = draw.matches.filter(round__round_number=2).filter(
                entrant_a=ent_b
            ).first() or draw.matches.filter(round__round_number=2).filter(entrant_b=ent_b).first()
            opp_id = r2_b.entrant_b_id if r2_b.entrant_a_id == ent_b.id else r2_b.entrant_a_id
            r2_b.winner_id = opp_id
            r2_b.outcome_type = TournamentMatch.OutcomeType.COMPLETED
            r2_b.raw_score = "6-2 6-2"
            r2_b.save()

        # Alice won R1 and then loses R2 -> knocked_out (not eligible for Plate)
        r2_matches = list(
            draw.matches.filter(round__round_number=2).order_by("position_in_round")
        )
        r2_a = next(
            (m for m in r2_matches if m.entrant_a_id == ent_a.id or m.entrant_b_id == ent_a.id),
            None,
        )
        if r2_a is None:
            # Make sure ent_a wins an R1 match if ent_a played R1
            m_a = next(
                m
                for m in open_r1
                if m.entrant_a_id == ent_a.id or m.entrant_b_id == ent_a.id
            )
            opp_a = m_a.entrant_b_id if m_a.entrant_a_id == ent_a.id else m_a.entrant_a_id
            m_a.winner_id = ent_a.id
            m_a.outcome_type = TournamentMatch.OutcomeType.COMPLETED
            m_a.raw_score = "6-2 6-2"
            m_a.sets_json = [{"a": 6, "b": 2, "tb": None}, {"a": 6, "b": 2, "tb": None}]
            m_a.save()
            from competitions.services.entries import propagate_match_winner
            propagate_match_winner(m_a)
            r2_a = draw.matches.filter(round__round_number=2).filter(
                entrant_a=ent_a
            ).first() or draw.matches.filter(round__round_number=2).filter(
                entrant_b=ent_a
            ).first()

        # Verify Alice won R1 (not R1 BYE) so losing R2 makes her knocked_out
        if not any(m.outcome_type == TournamentMatch.OutcomeType.BYE and m.winner_id == ent_a.id for m in r1_matches):
            other_r2 = r2_a.entrant_b_id if r2_a.entrant_a_id == ent_a.id else r2_a.entrant_a_id
            if other_r2 is not None:
                r2_a.winner_id = other_r2
                r2_a.outcome_type = TournamentMatch.OutcomeType.COMPLETED
                r2_a.raw_score = "6-3 6-4"
                r2_a.sets_json = [{"a": 6, "b": 3, "tb": None}, {"a": 6, "b": 4, "tb": None}]
                r2_a.save()
                ctx_a = self.client.get(
                    "/v1/competitions/brookside/results/entry/",
                    **_auth_headers(self.user_a),
                ).json()
                self.assertEqual(ctx_a["draw_statuses"][0]["status"], "knocked_out")
                self.assertEqual(ctx_a["draw_statuses"][0]["reached_round_name"], "Semi-Finals")

        # Bob is confirmed eligible for Plate, waiting for draw
        ctx_b = self.client.get(
            "/v1/competitions/brookside/results/entry/",
            **_auth_headers(self.user_b),
        ).json()
        st_b = ctx_b["draw_statuses"][0]
        self.assertEqual(st_b["status"], "awaiting_plate_draw")
        self.assertTrue(st_b["can_toggle_plate_opt_out"])
        self.assertFalse(st_b["plate_opt_out"])

        # Bob opts out of Plate
        opt_resp = self.client.post(
            f"/v1/competitions/brookside/results/plate-opt-out/{ent_b.id}/",
            data=json.dumps({"opt_out": True}),
            content_type="application/json",
            **_auth_headers(self.user_b),
        )
        self.assertEqual(opt_resp.status_code, 200)
        self.assertTrue(opt_resp.json()["plate_opt_out"])

        # Organiser Plate preview shows Bob with plate_opt_out=True & default_included=False
        pv = preview_plate_candidates(draw)
        bob_cand = next(
            c for c in pv["candidates"] if c.get("main_entrant_id") == ent_b.id
        )
        self.assertTrue(bob_cand["plate_opt_out"])
        self.assertFalse(bob_cand["default_included"])

        # Bob opts back in and organiser generates Plate draw
        self.client.post(
            f"/v1/competitions/brookside/results/plate-opt-out/{ent_b.id}/",
            data=json.dumps({"opt_out": False}),
            content_type="application/json",
            **_auth_headers(self.user_b),
        )
        gen = generate_plate_draw(draw, seed=7)
        plate_draw = Draw.objects.get(edition=ed, slug=gen["plate_draw_slug"])

        # After Plate draw exists, plate-opt-out endpoint rejects with 400
        late_opt = self.client.post(
            f"/v1/competitions/brookside/results/plate-opt-out/{ent_b.id}/",
            data=json.dumps({"opt_out": True}),
            content_type="application/json",
            **_auth_headers(self.user_b),
        )
        self.assertEqual(late_opt.status_code, 400)

        # If Bob's Plate match gets decided, Bob's Main match becomes locked!
        plate_m = plate_draw.matches.filter(
            outcome_type=TournamentMatch.OutcomeType.UNPLAYED
        ).filter(
            entrant_a__members__competitor=self.comp_b
        ).first() or plate_draw.matches.filter(
            outcome_type=TournamentMatch.OutcomeType.UNPLAYED
        ).filter(
            entrant_b__members__competitor=self.comp_b
        ).first()
        if plate_m is not None:
            plate_m.winner_id = plate_m.entrant_a_id
            plate_m.outcome_type = TournamentMatch.OutcomeType.COMPLETED
            plate_m.raw_score = "6-3 6-4"
            plate_m.save()

            ctx_b2 = self.client.get(
                "/v1/competitions/brookside/results/entry/",
                **_auth_headers(self.user_b),
            ).json()
            main_entered = next(
                r for r in ctx_b2["entered_matches"] if not r["is_plate"]
            )
            self.assertFalse(main_entered["can_edit"])
            self.assertIn("plate", main_entered["lock_reason"].lower())

    def test_championship_match_tb10_and_late_round_full_set_rules(self):
        ed = CompetitionEdition.objects.create(
            competition=self.championships,
            year=2026,
            slug="2026",
            name="Club Championships 2026",
            status=CompetitionEdition.Status.ACTIVE,
            is_public=True,
            rules_config={
                "third_set_format": "match_tb10",
                "late_round_from": "qf",
                "deuce_rule": "advantage",
            },
        )
        draw = Draw.objects.create(
            edition=ed,
            name="Men's Singles",
            slug="mens-singles",
            gender_category=Draw.GenderCategory.MEN,
            is_doubles=False,
            draw_format=Draw.DrawFormat.KNOCKOUT,
            draw_size=16,
        )
        e_a = self._add_entrant(draw, [self.comp_a])
        e_b = self._add_entrant(draw, [self.comp_b])
        e_c = self._add_entrant(draw, [self.comp_c])
        e_d = self._add_entrant(draw, [self.comp_d])

        r1 = Round.objects.create(draw=draw, round_number=1, name="Round 1")
        r3 = Round.objects.create(draw=draw, round_number=3, name="Quarter-Finals")
        r4 = Round.objects.create(draw=draw, round_number=4, name="Semi-Finals")
        r5 = Round.objects.create(draw=draw, round_number=5, name="Final")

        m_early = TournamentMatch.objects.create(
            draw=draw,
            round=r1,
            position_in_round=1,
            source_key="r1-1",
            entrant_a=e_a,
            entrant_b=e_b,
        )
        m_qf = TournamentMatch.objects.create(
            draw=draw,
            round=r3,
            position_in_round=1,
            source_key="r3-1",
            entrant_a=e_a,
            entrant_b=e_c,
        )
        m_sf = TournamentMatch.objects.create(
            draw=draw,
            round=r4,
            position_in_round=1,
            source_key="r4-1",
            entrant_a=e_c,
            entrant_b=e_d,
        )
        m_final = TournamentMatch.objects.create(
            draw=draw,
            round=r5,
            position_in_round=1,
            source_key="r5-1",
            entrant_a=e_b,
            entrant_b=e_d,
        )

        ctx = self.client.get(
            "/v1/competitions/championships/results/entry/",
            **_auth_headers(self.user_a),
        )
        self.assertEqual(ctx.status_code, 200)
        by_id = {m["match_id"]: m for m in ctx.json()["playable_matches"]}
        self.assertEqual(by_id[m_early.id]["third_set_format"], "match_tb10")
        self.assertEqual(by_id[m_qf.id]["third_set_format"], "full_set_tb7")

        # Early round rejects full 3rd set (6-4) and non-win-by-2 TB (10-9)
        for bad_set3 in [{"my_games": 6, "opp_games": 4}, {"my_games": 10, "opp_games": 9}]:
            r_bad = self.client.post(
                f"/v1/competitions/championships/results/entry/{m_early.id}/",
                data=json.dumps(
                    {
                        "outcome": "won",
                        "sets": [
                            {"my_games": 6, "opp_games": 4},
                            {"my_games": 3, "opp_games": 6},
                            bad_set3,
                        ],
                    }
                ),
                content_type="application/json",
                **_auth_headers(self.user_a),
            )
            self.assertEqual(r_bad.status_code, 400)

        # Early round accepts 10-7 and extended 12-10 championship TB
        r_ok = self.client.post(
            f"/v1/competitions/championships/results/entry/{m_early.id}/",
            data=json.dumps(
                {
                    "outcome": "won",
                    "sets": [
                        {"my_games": 6, "opp_games": 4},
                        {"my_games": 3, "opp_games": 6},
                        {"my_games": 12, "opp_games": 10},
                    ],
                }
            ),
            content_type="application/json",
            **_auth_headers(self.user_a),
        )
        self.assertEqual(r_ok.status_code, 200)

        # Entered match retains its per-match third_set_format
        ctx_after = self.client.get(
            "/v1/competitions/championships/results/entry/",
            **_auth_headers(self.user_a),
        ).json()
        entered_early = next(
            m for m in ctx_after["entered_matches"] if m["match_id"] == m_early.id
        )
        self.assertEqual(entered_early["third_set_format"], "match_tb10")

        # QF rejects 10-7 and accepts 7-6(5)
        r_qf_bad = self.client.post(
            f"/v1/competitions/championships/results/entry/{m_qf.id}/",
            data=json.dumps(
                {
                    "outcome": "won",
                    "sets": [
                        {"my_games": 6, "opp_games": 4},
                        {"my_games": 3, "opp_games": 6},
                        {"my_games": 10, "opp_games": 7},
                    ],
                }
            ),
            content_type="application/json",
            **_auth_headers(self.user_a),
        )
        self.assertEqual(r_qf_bad.status_code, 400)

        r_qf_ok = self.client.post(
            f"/v1/competitions/championships/results/entry/{m_qf.id}/",
            data=json.dumps(
                {
                    "outcome": "won",
                    "sets": [
                        {"my_games": 6, "opp_games": 4},
                        {"my_games": 3, "opp_games": 6},
                        {"my_games": 7, "opp_games": 6, "tb": 5},
                    ],
                }
            ),
            content_type="application/json",
            **_auth_headers(self.user_a),
        )
        self.assertEqual(r_qf_ok.status_code, 200)

        # SF and Final also require full_set_tb7
        ctx_c = self.client.get(
            "/v1/competitions/championships/results/entry/",
            **_auth_headers(self.user_c),
        ).json()
        self.assertEqual(ctx_c["playable_matches"][0]["match_id"], m_sf.id)
        self.assertEqual(ctx_c["playable_matches"][0]["third_set_format"], "full_set_tb7")

        r_fin_bad = self.client.post(
            f"/v1/competitions/championships/results/entry/{m_final.id}/",
            data=json.dumps(
                {
                    "outcome": "won",
                    "sets": [
                        {"my_games": 6, "opp_games": 2},
                        {"my_games": 4, "opp_games": 6},
                        {"my_games": 10, "opp_games": 5},
                    ],
                }
            ),
            content_type="application/json",
            **_auth_headers(self.user_b),
        )
        self.assertEqual(r_fin_bad.status_code, 400)

    def test_championship_match_tb10_optional_early_and_mandatory_qf_full_set(self):
        ed = CompetitionEdition.objects.create(
            competition=self.championships,
            year=2025,
            slug="2025",
            name="Club Championships 2025",
            status=CompetitionEdition.Status.ACTIVE,
            is_public=True,
            rules_config={
                "third_set_format": "match_tb10_optional",
                "late_round_from": "qf",
            },
        )
        draw = Draw.objects.create(
            edition=ed,
            name="Women's Singles",
            slug="womens-singles",
            gender_category=Draw.GenderCategory.WOMEN,
            is_doubles=False,
            draw_format=Draw.DrawFormat.KNOCKOUT,
            draw_size=16,
        )
        e_a = self._add_entrant(draw, [self.comp_a])
        e_b = self._add_entrant(draw, [self.comp_b])
        e_c = self._add_entrant(draw, [self.comp_c])
        e_d = self._add_entrant(draw, [self.comp_d])

        r1 = Round.objects.create(draw=draw, round_number=1, name="Round 1")
        r2 = Round.objects.create(draw=draw, round_number=2, name="Quarter-Finals")
        Round.objects.create(draw=draw, round_number=3, name="Semi-Finals")
        Round.objects.create(draw=draw, round_number=4, name="Final")

        m_tb = TournamentMatch.objects.create(
            draw=draw,
            round=r1,
            position_in_round=1,
            source_key="r1-1",
            entrant_a=e_a,
            entrant_b=e_b,
        )
        m_full = TournamentMatch.objects.create(
            draw=draw,
            round=r1,
            position_in_round=2,
            source_key="r1-2",
            entrant_a=e_c,
            entrant_b=e_d,
        )
        m_qf = TournamentMatch.objects.create(
            draw=draw,
            round=r2,
            position_in_round=1,
            source_key="r2-1",
            entrant_a=e_a,
            entrant_b=e_d,
        )

        ctx = self.client.get(
            "/v1/competitions/championships/results/entry/",
            **_auth_headers(self.user_a),
        ).json()
        by_id = {m["match_id"]: m for m in ctx["playable_matches"]}
        self.assertEqual(by_id[m_tb.id]["third_set_format"], "match_tb10_optional")
        self.assertEqual(by_id[m_qf.id]["third_set_format"], "full_set_tb7")

        # Early round optional accepts 10-point TB (10-7)
        r1_ok = self.client.post(
            f"/v1/competitions/championships/results/entry/{m_tb.id}/",
            data=json.dumps(
                {
                    "outcome": "won",
                    "sets": [
                        {"my_games": 6, "opp_games": 4},
                        {"my_games": 4, "opp_games": 6},
                        {"my_games": 10, "opp_games": 7},
                    ],
                }
            ),
            content_type="application/json",
            **_auth_headers(self.user_a),
        )
        self.assertEqual(r1_ok.status_code, 200)

        # Early round optional also accepts full 3rd set (6-4)
        r2_ok = self.client.post(
            f"/v1/competitions/championships/results/entry/{m_full.id}/",
            data=json.dumps(
                {
                    "outcome": "won",
                    "sets": [
                        {"my_games": 6, "opp_games": 4},
                        {"my_games": 4, "opp_games": 6},
                        {"my_games": 6, "opp_games": 4},
                    ],
                }
            ),
            content_type="application/json",
            **_auth_headers(self.user_c),
        )
        self.assertEqual(r2_ok.status_code, 200)

        # QF forces full set and rejects 10-7
        rqf_bad = self.client.post(
            f"/v1/competitions/championships/results/entry/{m_qf.id}/",
            data=json.dumps(
                {
                    "outcome": "won",
                    "sets": [
                        {"my_games": 6, "opp_games": 4},
                        {"my_games": 4, "opp_games": 6},
                        {"my_games": 10, "opp_games": 7},
                    ],
                }
            ),
            content_type="application/json",
            **_auth_headers(self.user_a),
        )
        self.assertEqual(rqf_bad.status_code, 400)
