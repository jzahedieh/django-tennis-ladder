import datetime
import json

from django.contrib.auth.models import Group, User
from django.core.management import call_command
from django.db import connection
from django.test import TestCase
from django.test.utils import CaptureQueriesContext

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
from competitions.services.brookside_2026_tables import GRADE_RANK, GRADE_SCALE
from competitions.services.handicap_engine import (
    compute_individual_baseline,
    index_to_grade,
    normalize_historical_grade,
    suggest_doubles_grade,
    suggest_individual_rating,
    suggest_mixed_rating,
)
from ladder.models import Ladder, League, Player as LadderPlayer, Result, Season


class HandicapEngineUnitTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        call_command("seed_brookside_rulesets")
        cls.ruleset = HandicapRuleSet.objects.get(year=2026)

    def test_grade_scale_and_historical_a_star_normalization(self):
        self.assertEqual(len(GRADE_SCALE), 13)
        self.assertEqual(GRADE_RANK["A*"], 0)
        self.assertEqual(GRADE_RANK["A"], 1)
        self.assertEqual(GRADE_RANK["M"], 12)
        self.assertNotIn("I", GRADE_RANK)

        self.assertEqual(normalize_historical_grade("A*"), "A*")
        self.assertEqual(normalize_historical_grade(" a * "), "A*")
        self.assertEqual(normalize_historical_grade("A+"), "A")
        self.assertEqual(normalize_historical_grade("I"), "TBC")
        self.assertEqual(normalize_historical_grade(""), "TBC")
        self.assertEqual(index_to_grade(-1.0), "A")
        self.assertEqual(index_to_grade(-1.0, allow_a_star=True), "A*")
        self.assertEqual(index_to_grade(0.4), "A")
        self.assertEqual(index_to_grade(0.5), "B")
        self.assertEqual(index_to_grade(14.0), "M")

        # Returning A* preserves A* (unless nudged weaker); A + champion nudge caps at A with review hint
        s_keep_astar = suggest_individual_rating(
            category="men",
            team_tier=1,
            ladder_div=1,
            ladder_matches_recent=5,
            prior_brookside_grade="A*",
            prior_brookside_year=2025,
            target_year=2026,
        )
        self.assertEqual(s_keep_astar.suggested_grade, "A*")
        s_drop_astar = suggest_individual_rating(
            category="men",
            team_tier=1,
            ladder_div=3,
            ladder_matches_recent=5,
            ladder_div_delta=2,
            prior_brookside_grade="A*",
            prior_brookside_year=2025,
            target_year=2026,
        )
        self.assertEqual(s_drop_astar.suggested_grade, "A")
        s_cap_a = suggest_individual_rating(
            category="men",
            team_tier=1,
            ladder_div=1,
            ladder_matches_recent=5,
            prior_brookside_grade="A",
            prior_brookside_year=2025,
            target_year=2026,
            prior_brookside_finish={"level": "main_champion", "label": "2025 Men's Singles Winner"},
        )
        self.assertEqual(s_cap_a.suggested_grade, "A")
        self.assertTrue(any("A* review" in h for h in s_cap_a.adjustment_hints))

    def test_mens_and_womens_baseline_formulas_and_fallbacks(self):
        # Men two-signal: 0.50 * team + 0.75 * ladder_div - 0.5
        m_idx, m_desc = compute_individual_baseline("men", team_tier=2, ladder_div=4)
        self.assertAlmostEqual(m_idx, 0.50 * 2 + 0.75 * 4 - 0.5)
        self.assertIn("0.50×T2 + 0.75×Div4 - 0.5", m_desc)

        # Men single-signal fallbacks
        m_lad, _ = compute_individual_baseline("men", team_tier=None, ladder_div=1)
        self.assertEqual(index_to_grade(m_lad), "A")
        m_team, _ = compute_individual_baseline("men", team_tier=1, ladder_div=None)
        self.assertEqual(index_to_grade(m_team), "B")

        # Social / non-team tier=0 does NOT contribute team tier
        m_soc, _ = compute_individual_baseline("men", team_tier=0, ladder_div=5)
        m_none, _ = compute_individual_baseline("men", team_tier=None, ladder_div=5)
        self.assertEqual(m_soc, m_none)

        # Women two-signal: 1.50 * team + 0.25 * ladder_div - 2.0
        w_idx, w_desc = compute_individual_baseline("women", team_tier=2, ladder_div=10)
        self.assertAlmostEqual(w_idx, 1.50 * 2 + 0.25 * 10 - 2.0)
        self.assertIn("1.50×T2 + 0.25×Div10 - 2.0", w_desc)

        # Women single-signal fallbacks
        w_team, _ = compute_individual_baseline("women", team_tier=1, ladder_div=None)
        self.assertEqual(index_to_grade(w_team), "B")
        w_lad, _ = compute_individual_baseline("women", team_tier=None, ladder_div=12)
        self.assertEqual(index_to_grade(w_lad), "E")

    def test_yoy_finish_and_ladder_delta_nudges_and_confidence(self):
        # High confidence: prior rating + solid ladder + Brookside Main Champion (-1.0) + up 2 divs (-1.0)
        s_high = suggest_individual_rating(
            category="men",
            team_tier=2,
            ladder_div=2,
            ladder_matches_recent=5,
            ladder_win_rate=80.0,
            ladder_div_delta=-2,
            prior_brookside_grade="E",
            prior_brookside_year=2025,
            target_year=2026,
            prior_brookside_finish={"level": "main_champion", "label": "2025 Men's Singles Winner"},
        )
        self.assertEqual(s_high.confidence, "high")
        self.assertFalse(s_high.is_new_player)
        # E(4) - 1.0 - 1.0 = 2.0 -> C
        self.assertEqual(s_high.suggested_grade, "C")
        self.assertTrue(any("Winner" in h for h in s_high.adjustment_hints))
        self.assertTrue(any("Moved up 2" in h for h in s_high.adjustment_hints))

        # Club Champs SF + Brookside Plate Winner capped at -1.5 finish nudge, plus drop 3 divs (+1.0)
        s_cap = suggest_individual_rating(
            category="women",
            team_tier=3,
            ladder_div=13,
            ladder_matches_recent=4,
            ladder_div_delta=3,
            prior_brookside_grade="E",
            prior_brookside_year=2025,
            target_year=2026,
            prior_brookside_finish={"level": "plate_champion", "label": "2025 Plate Winner"},
            prior_champs_finish={"level": "sf", "label": "2025 Women's Singles SF"},
        )
        # E(4) - 0.5 - 0.5 + 1.0 = 4.0 -> E
        self.assertEqual(s_cap.suggested_grade, "E")

        # Medium confidence: newcomer with solid ladder history (>= 3 matches)
        s_med = suggest_individual_rating(
            category="men",
            team_tier=None,
            ladder_div=4,
            ladder_matches_recent=4,
        )
        self.assertEqual(s_med.confidence, "medium")
        self.assertTrue(s_med.is_new_player)
        self.assertNotEqual(s_med.suggested_grade, "TBC")

        # Low / New Player: newcomer with < 3 recent ladder matches and no club team
        s_low_few = suggest_individual_rating(
            category="men",
            team_tier=None,
            ladder_div=8,
            ladder_matches_recent=2,
        )
        self.assertEqual(s_low_few.confidence, "low")
        self.assertTrue(s_low_few.is_new_player)
        self.assertTrue(any("Only 2 recent ladder match" in h for h in s_low_few.adjustment_hints))

        # Low / New Player: no team, no ladder, no prior
        s_low_empty = suggest_individual_rating(category="women")
        self.assertEqual(s_low_empty.confidence, "low")
        self.assertEqual(s_low_empty.suggested_grade, "TBC")

    def test_table_3_doubles_and_mixed_formula_with_woman_a_override(self):
        self.assertEqual(suggest_doubles_grade("B", "B", self.ruleset), "A")
        self.assertEqual(suggest_doubles_grade("D", "D", self.ruleset), "C")
        self.assertEqual(suggest_doubles_grade("F", "F", self.ruleset), "E")
        self.assertEqual(suggest_doubles_grade("L", "L", self.ruleset), "M")
        self.assertEqual(suggest_doubles_grade("A*", "B", self.ruleset), "A*")
        self.assertEqual(suggest_doubles_grade("A*", "C", self.ruleset), "A")
        self.assertEqual(suggest_doubles_grade("G", "K", None), "H")

        # Mixed formula: 0.65 * man_idx + 0.35 * woman_idx + 0.75
        # Man D(3), Woman G(6) -> 0.65*3 + 0.35*6 + 0.75 = 1.95 + 2.10 + 0.75 = 4.80 -> round 5 (F)
        mix_normal = suggest_mixed_rating(
            man_grade="D",
            woman_grade="G",
            man_confidence="high",
            woman_confidence="high",
        )
        self.assertAlmostEqual(mix_normal.suggested_index, 4.8)
        self.assertEqual(mix_normal.suggested_grade, "F")
        self.assertEqual(mix_normal.confidence, "high")
        self.assertFalse(mix_normal.woman_a_override_indicator)

        # Woman = A sets override indicator & lowers confidence to medium
        mix_wa = suggest_mixed_rating(
            man_grade="E",
            woman_grade="A",
            man_confidence="high",
            woman_confidence="high",
        )
        self.assertTrue(mix_wa.woman_a_override_indicator)
        self.assertEqual(mix_wa.confidence, "medium")
        self.assertTrue(any("Woman is Grade A" in h for h in mix_wa.adjustment_hints))

        # Woman = A* also sets override indicator & never auto-awards A*
        mix_w_astar = suggest_mixed_rating(
            man_grade="A*",
            woman_grade="A*",
            man_confidence="high",
            woman_confidence="high",
        )
        self.assertTrue(mix_w_astar.woman_a_override_indicator)
        self.assertEqual(mix_w_astar.suggested_grade, "A")
        self.assertTrue(any("Woman is Grade A*" in h for h in mix_w_astar.adjustment_hints))


class BrooksideOrganiserApiAndWorkflowTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        call_command("seed_brookside_rulesets")
        cls.ruleset = HandicapRuleSet.objects.get(year=2026)

        cls.regular_user = User.objects.create_user(
            username="regular@example.com",
            email="regular@example.com",
            password="Password123!",
        )
        cls.organiser_user = User.objects.create_user(
            username="organiser@example.com",
            email="organiser@example.com",
            password="Password123!",
            first_name="Richard",
            last_name="Organiser",
        )
        grp, _ = Group.objects.get_or_create(name=BROOKSIDE_ORGANISER_GROUP)
        cls.organiser_user.groups.add(grp)

        cls.staff_user = User.objects.create_user(
            username="staff@example.com",
            email="staff@example.com",
            password="Password123!",
            is_staff=True,
        )

        # Ladder seasons & players for signals + CSV matching
        cls.season_old = Season.objects.create(
            name="2025 Round 1",
            start_date=datetime.date(2025, 1, 10),
            end_date=datetime.date(2025, 4, 1),
            season_round=1,
            is_draft=False,
        )
        cls.season_cur = Season.objects.create(
            name="2026 Round 1",
            start_date=datetime.date(2026, 1, 10),
            end_date=datetime.date(2026, 4, 1),
            season_round=1,
            is_draft=False,
        )
        cls.lad_old_d5 = Ladder.objects.create(
            season=cls.season_old, division=5, ladder_type="First to 9"
        )
        cls.lad_cur_d2 = Ladder.objects.create(
            season=cls.season_cur, division=2, ladder_type="First to 9"
        )
        cls.lad_cur_d10 = Ladder.objects.create(
            season=cls.season_cur, division=10, ladder_type="First to 9"
        )

        cls.lp_tom = LadderPlayer.objects.create(
            first_name="Tom", last_name="Smith", user=cls.organiser_user
        )
        cls.lp_opp = LadderPlayer.objects.create(
            first_name="Sparring", last_name="Partner"
        )
        cls.lp_sarah = LadderPlayer.objects.create(
            first_name="Sarah", last_name="Jones"
        )
        cls.lp_unlinked = LadderPlayer.objects.create(
            first_name="Unlinked", last_name="Newjoiner", user=cls.regular_user
        )

        League.objects.create(ladder=cls.lad_old_d5, player=cls.lp_tom)
        League.objects.create(ladder=cls.lad_cur_d2, player=cls.lp_tom)
        League.objects.create(ladder=cls.lad_cur_d10, player=cls.lp_sarah)

        # Give Tom 4 wins in 2026 Round 1 so he qualifies as solid ladder (>= 3 matches)
        for day_offset in range(4):
            Result.objects.create(
                ladder=cls.lad_cur_d2,
                player=cls.lp_tom,
                opponent=cls.lp_opp,
                result=9,
                date_added=datetime.date(2026, 2, 1 + day_offset),
            )

        # Competitors
        cls.tom = Competitor.objects.create(
            first_name="Tom",
            last_name="Smith",
            ladder_player=cls.lp_tom,
            club_team_tier=2,
            gender="men",
            coach_notes="Internal coach note for Tom",
        )
        cls.alex = Competitor.objects.create(
            first_name="Alex", last_name="Mercer", gender="men"
        )
        cls.sarah = Competitor.objects.create(
            first_name="Sarah",
            last_name="Jones",
            ladder_player=cls.lp_sarah,
            gender="women",
        )
        cls.claire = Competitor.objects.create(
            first_name="Claire", last_name="White", gender="women", club_team_tier=1
        )
        cls.tbc_comp = Competitor.objects.create(first_name="TBC", last_name="")
        cls.anon_comp = Competitor.objects.create(
            first_name="Secret",
            last_name="AnonRealName",
            is_anonymized=True,
            anonymized_label="Former Member",
        )

        # Brookside + Club Championships
        cls.brookside = Competition.objects.create(
            name="Brookside",
            slug="brookside",
            competition_type=Competition.CompetitionType.HANDICAP,
        )
        cls.ed_2025 = CompetitionEdition.objects.create(
            competition=cls.brookside,
            year=2025,
            slug="2025",
            name="Brookside 2025",
            status=CompetitionEdition.Status.COMPLETED,
            is_public=True,
            handicap_ruleset=cls.ruleset,
        )
        EditionRating.objects.create(
            edition=cls.ed_2025, category="men", grade="E", competitor=cls.tom
        )
        EditionRating.objects.create(
            edition=cls.ed_2025, category="women", grade="A", competitor=cls.claire
        )

        cls.ed_2026 = CompetitionEdition.objects.create(
            competition=cls.brookside,
            year=2026,
            slug="2026",
            name="Brookside 2026",
            start_date=datetime.date(2026, 4, 26),
            status=CompetitionEdition.Status.ACTIVE,
            is_public=True,
            handicap_ruleset=cls.ruleset,
        )
        cls.ed_2027_draft = CompetitionEdition.objects.create(
            competition=cls.brookside,
            year=2027,
            slug="2027",
            name="Brookside 2027 Draft",
            status=CompetitionEdition.Status.UPCOMING,
            is_public=False,
            handicap_ruleset=cls.ruleset,
        )

        # 2026 ratings (Tom starts TBC so apply-suggestions / edit tests can act cleanly)
        cls.rat_tom = EditionRating.objects.create(
            edition=cls.ed_2026, category="men", grade="TBC", competitor=cls.tom
        )
        cls.rat_alex = EditionRating.objects.create(
            edition=cls.ed_2026, category="men", grade="D", competitor=cls.alex
        )
        cls.rat_claire = EditionRating.objects.create(
            edition=cls.ed_2026, category="women", grade="A", competitor=cls.claire
        )
        cls.rat_anon = EditionRating.objects.create(
            edition=cls.ed_2026, category="men", grade="F", competitor=cls.anon_comp
        )

        # 2026 Men's Singles (4-draw SF -> Final for match edit + propagation)
        cls.draw_ms = Draw.objects.create(
            edition=cls.ed_2026,
            name="Men's Singles",
            slug="mens-singles",
            gender_category=Draw.GenderCategory.MEN,
            is_doubles=False,
        )
        cls.ent_ms_tom = cls._single_entrant(cls.draw_ms, "ms-tom", cls.tom, grade="TBC")
        cls.ent_ms_alex = cls._single_entrant(cls.draw_ms, "ms-alex", cls.alex, grade="D")
        cls.ent_ms_tbc = cls._single_entrant(cls.draw_ms, "ms-tbc", cls.tbc_comp, grade="TBC")
        cls.ent_ms_anon = cls._single_entrant(cls.draw_ms, "ms-anon", cls.anon_comp, grade="F")

        cls.ms_r1 = Round.objects.create(draw=cls.draw_ms, round_number=1, name="Semi-Finals")
        cls.ms_r2 = Round.objects.create(draw=cls.draw_ms, round_number=2, name="Final")
        cls.ms_sf1 = TournamentMatch.objects.create(
            draw=cls.draw_ms,
            round=cls.ms_r1,
            position_in_round=1,
            source_key="sf-1",
            entrant_a=cls.ent_ms_tom,
            entrant_b=cls.ent_ms_alex,
            outcome_type=TournamentMatch.OutcomeType.UNPLAYED,
        )
        cls.ms_sf2 = TournamentMatch.objects.create(
            draw=cls.draw_ms,
            round=cls.ms_r1,
            position_in_round=2,
            source_key="sf-2",
            entrant_a=cls.ent_ms_tbc,
            entrant_b=cls.ent_ms_anon,
            winner=cls.ent_ms_anon,
            outcome_type=TournamentMatch.OutcomeType.COMPLETED,
            raw_score="",
            sets_json=[],
        )
        cls.ms_final = TournamentMatch.objects.create(
            draw=cls.draw_ms,
            round=cls.ms_r2,
            position_in_round=1,
            source_key="f-1",
            entrant_a=None,
            entrant_b=cls.ent_ms_anon,
            source_match_a=cls.ms_sf1,
            source_match_b=cls.ms_sf2,
            outcome_type=TournamentMatch.OutcomeType.UNPLAYED,
        )

        # 2026 Men's Doubles & Mixed Doubles for Table 3 and Mixed sync checks
        cls.draw_md = Draw.objects.create(
            edition=cls.ed_2026,
            name="Men's Doubles",
            slug="mens-doubles",
            gender_category=Draw.GenderCategory.MEN,
            is_doubles=True,
        )
        cls.ent_md = DrawEntrant.objects.create(
            draw=cls.draw_md,
            source_key="md-1",
            raw_label="Tom Smith & Alex Mercer",
            effective_grade="TBC",
        )
        DrawEntrantMember.objects.create(entrant=cls.ent_md, competitor=cls.tom, slot=1, raw_name="Tom Smith")
        DrawEntrantMember.objects.create(entrant=cls.ent_md, competitor=cls.alex, slot=2, raw_name="Alex Mercer")
        cls.ent_md.recompute_pair_key(save=True)

        cls.draw_xd = Draw.objects.create(
            edition=cls.ed_2026,
            name="Mixed Doubles",
            slug="mixed-doubles",
            gender_category=Draw.GenderCategory.MIXED,
            is_doubles=True,
        )
        cls.ent_xd = DrawEntrant.objects.create(
            draw=cls.draw_xd,
            source_key="xd-1",
            raw_label="Tom Smith & Claire White",
            effective_grade="TBC",
        )
        DrawEntrantMember.objects.create(entrant=cls.ent_xd, competitor=cls.tom, slot=1, raw_name="Tom Smith")
        DrawEntrantMember.objects.create(entrant=cls.ent_xd, competitor=cls.claire, slot=2, raw_name="Claire White")
        cls.ent_xd.recompute_pair_key(save=True)

        # Championship draft & entrant/match to confirm non-staff organiser isolation
        cls.champs = Competition.objects.create(
            name="Summer Championships",
            slug="championships",
            competition_type=Competition.CompetitionType.CHAMPIONSHIP,
        )
        cls.champs_draft = CompetitionEdition.objects.create(
            competition=cls.champs,
            year=2027,
            slug="2027",
            name="Summer Championships 2027 Draft",
            status=CompetitionEdition.Status.UPCOMING,
            is_public=False,
        )
        cls.champs_draw = Draw.objects.create(
            edition=cls.champs_draft,
            name="Men's Singles",
            slug="mens-singles",
            gender_category=Draw.GenderCategory.MEN,
            is_doubles=False,
        )
        cls.champs_ent = cls._single_entrant(cls.champs_draw, "c-e1", cls.tom)
        cls.champs_rnd = Round.objects.create(draw=cls.champs_draw, round_number=1, name="Final")
        cls.champs_match = TournamentMatch.objects.create(
            draw=cls.champs_draw,
            round=cls.champs_rnd,
            position_in_round=1,
            source_key="c-f1",
            entrant_a=cls.champs_ent,
        )

    @staticmethod
    def _single_entrant(draw, key, comp, *, grade="TBC"):
        ent = DrawEntrant.objects.create(
            draw=draw,
            source_key=key,
            effective_grade=grade,
            raw_label=comp.full_display_name,
        )
        DrawEntrantMember.objects.create(
            entrant=ent,
            competitor=comp,
            slot=1,
            raw_name=comp.full_display_name,
        )
        return ent

    def _auth_header(self, user: User) -> dict:
        token, _ = create_access_token(user)
        return {"HTTP_AUTHORIZATION": f"Bearer {token}"}

    def test_group_exists_permissions_draft_visibility_and_privacy(self):
        self.assertTrue(
            Group.objects.filter(name=BROOKSIDE_ORGANISER_GROUP).exists()
        )

        # 1. Anonymous -> 401
        self.assertEqual(
            self.client.get("/v1/competitions/organiser/brookside/editions/").status_code,
            401,
        )
        self.assertEqual(
            self.client.get("/v1/competitions/organiser/brookside/2026/workspace/").status_code,
            401,
        )

        # 2. Regular authenticated member -> 403 on organiser endpoints, 404 on drafts
        reg_headers = self._auth_header(self.regular_user)
        self.assertEqual(
            self.client.get(
                "/v1/competitions/organiser/brookside/editions/", **reg_headers
            ).status_code,
            403,
        )
        self.assertEqual(
            self.client.get(
                "/v1/competitions/brookside/2027/", **reg_headers
            ).status_code,
            404,
        )

        # 3. brookside_organiser group member -> 200 on Brookside organiser & draft Brookside preview
        org_headers = self._auth_header(self.organiser_user)
        ed_res = self.client.get(
            "/v1/competitions/organiser/brookside/editions/", **org_headers
        )
        self.assertEqual(ed_res.status_code, 200)
        self.assertEqual(
            [e["year"] for e in ed_res.json()["editions"]], [2027, 2026, 2025]
        )

        # Can preview draft Brookside edition on public competition routes, but NOT draft Summer Champs
        self.assertEqual(
            self.client.get("/v1/competitions/brookside/2027/", **org_headers).status_code,
            200,
        )
        self.assertEqual(
            self.client.get("/v1/competitions/championships/2027/", **org_headers).status_code,
            404,
        )

        # Non-staff brookside_organiser CANNOT mutate Championship entrants/matches
        self.assertEqual(
            self.client.patch(
                f"/v1/competitions/organiser/entrants/{self.champs_ent.id}/",
                data=json.dumps({"effective_grade": "A"}),
                content_type="application/json",
                **org_headers,
            ).status_code,
            403,
        )
        self.assertEqual(
            self.client.patch(
                f"/v1/competitions/organiser/matches/{self.champs_match.id}/",
                data=json.dumps({"raw_score": "6-4 6-4"}),
                content_type="application/json",
                **org_headers,
            ).status_code,
            403,
        )

        # Staff user -> 200 everywhere
        staff_headers = self._auth_header(self.staff_user)
        self.assertEqual(
            self.client.get(
                "/v1/competitions/organiser/brookside/2026/workspace/", **staff_headers
            ).status_code,
            200,
        )

        # Privacy: internal fields never leak on public endpoints, and anonymized real name never leaks anywhere
        ws_resp = self.client.get(
            "/v1/competitions/organiser/brookside/2026/workspace/", **org_headers
        )
        self.assertEqual(ws_resp.status_code, 200)
        ws_dump = json.dumps(ws_resp.json())
        self.assertNotIn("AnonRealName", ws_dump)
        self.assertNotIn("Secret", ws_dump)

        pub_ratings = self.client.get(
            "/v1/competitions/brookside/2026/ratings/", **reg_headers
        )
        pub_dump = json.dumps(pub_ratings.json())
        self.assertNotIn("Internal coach note", pub_dump)
        self.assertNotIn("override_reason", pub_dump)
        self.assertNotIn("club_team_tier", pub_dump)
        self.assertNotIn("AnonRealName", pub_dump)

    def test_workspace_suggestions_rating_upsert_sync_and_bulk_apply(self):
        org_headers = self._auth_header(self.organiser_user)

        with CaptureQueriesContext(connection) as ctx:
            ws_resp = self.client.get(
                "/v1/competitions/organiser/brookside/2026/workspace/", **org_headers
            )
        self.assertEqual(ws_resp.status_code, 200)
        self.assertLessEqual(len(ctx), 30)

        ws = ws_resp.json()
        rows_by_key = {r["row_key"]: r for r in ws["ratings_review"]}

        # Tom: prior E(4) in 2025 + ladder move up 3 divs (5->2 => -1.0) => D(3), confidence high
        tom_row = rows_by_key[f"men:{self.tom.id}"]
        self.assertEqual(tom_row["suggested_grade"], "D")
        self.assertEqual(tom_row["confidence"], "high")
        self.assertEqual(tom_row["signals"]["ladder_division"], 2)
        self.assertEqual(tom_row["signals"]["ladder_div_delta"], -3)
        self.assertEqual(tom_row["signals"]["ladder_matches_recent"], 4)

        # Mixed Tom (suggested D=3) & Claire (A=0) => 0.65*3 + 0.35*0 + 0.75 = 2.70 -> D(3), woman_a_override_indicator=True
        xd_row = rows_by_key[
            f"mixed:{min(self.tom.id, self.claire.id)}:{max(self.tom.id, self.claire.id)}"
        ]
        self.assertEqual(xd_row["suggested_grade"], "D")
        self.assertTrue(xd_row["woman_a_override_indicator"])
        self.assertEqual(xd_row["confidence"], "medium")

        # Missing Club Team queue includes Alex & Sarah (both have club_team_tier=None), Women sorted first
        missing_team_names = [
            item["competitor"]["display_name"]
            for item in ws["missing_team_competitors"]
        ]
        self.assertIn("Alex Mercer", missing_team_names)
        self.assertNotIn("Tom Smith", missing_team_names)

        # Bulk-apply high-confidence suggestions -> applies Tom's D, leaves Alex's manual D untouched
        bulk_resp = self.client.post(
            "/v1/competitions/organiser/brookside/2026/ratings/apply-suggestions/",
            data=json.dumps({"confidence_levels": ["high"], "overwrite_existing": False}),
            content_type="application/json",
            **org_headers,
        )
        self.assertEqual(bulk_resp.status_code, 200)
        self.assertGreaterEqual(bulk_resp.json()["applied_count"], 1)

        self.ent_ms_tom.refresh_from_db()
        self.ent_md.refresh_from_db()
        self.assertEqual(self.ent_ms_tom.effective_grade, "D")
        # Table 3: Tom(D) + Alex(D) -> C!
        self.assertEqual(self.ent_md.effective_grade, "C")

        # Upsert rating with A* preserved + override reason + syncs Men's Singles, Men's Doubles, Mixed
        put_tom = self.client.put(
            "/v1/competitions/organiser/brookside/2026/ratings/",
            data=json.dumps(
                {
                    "category": "men",
                    "competitor_id": self.tom.id,
                    "grade": "A*",
                    "suggested_grade": "D",
                    "override_reason": "Dominated winter matches",
                    "sync_draw_entrants": True,
                }
            ),
            content_type="application/json",
            **org_headers,
        )
        self.assertEqual(put_tom.status_code, 200)
        self.assertEqual(put_tom.json()["final_grade"], "A*")
        self.assertEqual(put_tom.json()["overridden_by"], "Richard Organiser")
        self.ent_ms_tom.refresh_from_db()
        self.ent_md.refresh_from_db()
        self.assertEqual(self.ent_ms_tom.effective_grade, "A*")
        # Table 3: Tom(A*) + Alex(D) -> A
        self.assertEqual(self.ent_md.effective_grade, "A")

        # Upsert Mixed rating (passing IDs in reverse order verifies canonicalization)
        put_xd = self.client.put(
            "/v1/competitions/organiser/brookside/2026/ratings/",
            data=json.dumps(
                {
                    "category": "mixed",
                    "competitor_a_id": self.claire.id,
                    "competitor_b_id": self.tom.id,
                    "grade": "B",
                    "suggested_grade": "C",
                    "override_reason": "Claire is Grade A",
                    "sync_draw_entrants": True,
                }
            ),
            content_type="application/json",
            **org_headers,
        )
        self.assertEqual(put_xd.status_code, 200)
        self.ent_xd.refresh_from_db()
        self.assertEqual(self.ent_xd.effective_grade, "B")

    def test_competitor_team_tbc_replacement_and_match_score_propagation(self):
        org_headers = self._auth_header(self.organiser_user)

        # 1. Update Alex's club_team_tier -> clears from missing_club_team
        comp_patch = self.client.patch(
            f"/v1/competitions/organiser/competitors/{self.alex.id}/",
            data=json.dumps({"club_team_tier": 3, "gender": "men"}),
            content_type="application/json",
            **org_headers,
        )
        self.assertEqual(comp_patch.status_code, 200)
        self.assertEqual(comp_patch.json()["club_team_tier"], 3)

        # 2. Replace TBC placeholder in ent_ms_tbc with Sarah (or new competitor)
        ent_patch = self.client.patch(
            f"/v1/competitions/organiser/entrants/{self.ent_ms_tbc.id}/",
            data=json.dumps(
                {
                    "members": [{"slot": 1, "raw_name": "Marcus Replacement"}],
                    "effective_grade": "E",
                    "also_save_edition_rating": True,
                }
            ),
            content_type="application/json",
            **org_headers,
        )
        self.assertEqual(ent_patch.status_code, 200)
        self.assertEqual(ent_patch.json()["display_label"], "Marcus Replacement")
        self.assertEqual(ent_patch.json()["effective_grade"], "E")
        self.assertTrue(
            Competitor.objects.filter(
                first_name="Marcus", last_name="Replacement"
            ).exists()
        )

        # 3. Record SF1 result (entrant_b = Alex wins, written winner-first '6-3 6-4' -> flips to entrant_a perspective 3-6, 4-6!)
        m_sf1 = self.client.patch(
            f"/v1/competitions/organiser/matches/{self.ms_sf1.id}/",
            data=json.dumps(
                {
                    "winner_id": self.ent_ms_alex.id,
                    "raw_score": "6-3 6-4",
                    "propagate_to_next_round": True,
                }
            ),
            content_type="application/json",
            **org_headers,
        )
        self.assertEqual(m_sf1.status_code, 200)
        m_sf1_data = m_sf1.json()
        self.assertEqual(
            m_sf1_data["match"]["sets"],
            [{"a": 3, "b": 6, "tb": None}, {"a": 4, "b": 6, "tb": None}],
        )
        self.assertIn(self.ms_final.id, m_sf1_data["propagated_match_ids"])
        self.ms_final.refresh_from_db()
        self.assertEqual(self.ms_final.entrant_a_id, self.ent_ms_alex.id)

        # 4. Record Final result -> updates Draw champion & runner-up
        m_fin = self.client.patch(
            f"/v1/competitions/organiser/matches/{self.ms_final.id}/",
            data=json.dumps(
                {
                    "winner_id": self.ent_ms_alex.id,
                    "raw_score": "6-2 7-5",
                    "propagate_to_next_round": True,
                }
            ),
            content_type="application/json",
            **org_headers,
        )
        self.assertEqual(m_fin.status_code, 200)
        self.draw_ms.refresh_from_db()
        self.assertEqual(self.draw_ms.champion_entrant_id, self.ent_ms_alex.id)
        self.assertEqual(self.draw_ms.runner_up_entrant_id, self.ent_ms_anon.id)

    def test_edition_crud_csv_import_late_entry_and_dropout_flows(self):
        org_headers = self._auth_header(self.organiser_user)

        # 1. Create new 2028 draft edition; duplicate year -> 409; patch to active & public
        create_ed = self.client.post(
            "/v1/competitions/organiser/brookside/editions/",
            data=json.dumps({"year": 2028, "is_public": False, "status": "upcoming"}),
            content_type="application/json",
            **org_headers,
        )
        self.assertEqual(create_ed.status_code, 201)
        self.assertEqual(
            self.client.post(
                "/v1/competitions/organiser/brookside/editions/",
                data=json.dumps({"year": 2028}),
                content_type="application/json",
                **org_headers,
            ).status_code,
            409,
        )
        patch_ed = self.client.patch(
            "/v1/competitions/organiser/brookside/2028/",
            data=json.dumps({"is_public": True, "status": "active", "notes": "2028 Live"}),
            content_type="application/json",
            **org_headers,
        )
        self.assertEqual(patch_ed.status_code, 200)
        self.assertTrue(patch_ed.json()["is_public"])

        # 2. ClubSolution CSV Preview & Commit on Women's Singles (Last, First + Email + Unmatched fuzzy)
        csv_payload = (
            "Player,Email,Team,Grade\n"
            '"Jones, Sarah",,Team 2,E\n'
            '"Newjoiner, Unlinked",regular@example.com,Team 4,\n'
            "Brand Newentrant,,Team 5,H\n"
        )
        prev_res = self.client.post(
            "/v1/competitions/organiser/brookside/2028/entries/csv-preview/",
            data=json.dumps({"event_key": "womens_singles", "csv_text": csv_payload}),
            content_type="application/json",
            **org_headers,
        )
        self.assertEqual(prev_res.status_code, 200)
        prev = prev_res.json()
        self.assertEqual(prev["total_rows"], 3)
        self.assertEqual(prev["matched_ready"], 2)  # Sarah exact + regular@example.com email ladder match
        self.assertEqual(prev["needs_review"], 1)  # Brand Newentrant

        commit_rows = [
            {
                "members": [
                    {
                        "competitor_id": prev["rows"][0]["members"][0]["competitor_id"],
                        "ladder_player_id": prev["rows"][0]["members"][0]["ladder_player_id"],
                        "raw_name": prev["rows"][0]["members"][0]["raw_name"],
                    }
                ],
                "parsed_team": prev["rows"][0]["parsed_team"],
                "grade": prev["rows"][0]["parsed_grade"],
                "notes": "",
                "skip": False,
            },
            {
                "members": [
                    {
                        "competitor_id": prev["rows"][1]["members"][0]["competitor_id"],
                        "ladder_player_id": prev["rows"][1]["members"][0]["ladder_player_id"],
                        "raw_name": prev["rows"][1]["members"][0]["raw_name"],
                    }
                ],
                "parsed_team": prev["rows"][1]["parsed_team"],
                "grade": prev["rows"][1]["parsed_grade"],
                "notes": "",
                "skip": False,
            },
            {
                "members": [
                    {
                        "competitor_id": None,
                        "ladder_player_id": None,
                        "raw_name": "Brand Newentrant",
                    }
                ],
                "parsed_team": 5,
                "grade": "H",
                "notes": "",
                "skip": False,
            },
        ]
        comm_res = self.client.post(
            "/v1/competitions/organiser/brookside/2028/entries/csv-commit/",
            data=json.dumps({"event_key": "womens_singles", "rows": commit_rows}),
            content_type="application/json",
            **org_headers,
        )
        self.assertEqual(comm_res.status_code, 200)
        self.assertEqual(comm_res.json()["entrants_created"], 3)
        self.assertEqual(comm_res.json()["competitors_created"], 2)

        # Re-previewing the same CSV flags all 3 as duplicates!
        prev_again = self.client.post(
            "/v1/competitions/organiser/brookside/2028/entries/csv-preview/",
            data=json.dumps({"event_key": "womens_singles", "csv_text": csv_payload}),
            content_type="application/json",
            **org_headers,
        )
        self.assertEqual(prev_again.json()["duplicates"], 3)

        # 3. People search + manual late entry + pre-draw dropout deletion
        search_res = self.client.get(
            "/v1/competitions/organiser/people/search/?q=Tom", **org_headers
        )
        self.assertEqual(search_res.status_code, 200)
        self.assertTrue(any(o["competitor_id"] == self.tom.id for o in search_res.json()["options"]))

        late_res = self.client.post(
            "/v1/competitions/organiser/brookside/2028/entries/",
            data=json.dumps(
                {
                    "category": "men",
                    "is_doubles": False,
                    "add_to_draw": True,
                    "competitor_ids": [self.tom.id],
                    "grade": "B",
                    "override_reason": "Late phone entry",
                }
            ),
            content_type="application/json",
            **org_headers,
        )
        self.assertEqual(late_res.status_code, 201)
        late_ent_id = late_res.json()["entrant_id"]
        self.assertIsNotNone(late_ent_id)

        # Pre-draw dropout removal deletes cleanly
        del_res = self.client.delete(
            f"/v1/competitions/organiser/entrants/{late_ent_id}/", **org_headers
        )
        self.assertEqual(del_res.status_code, 200)
        self.assertFalse(DrawEntrant.objects.filter(pk=late_ent_id).exists())

        # Mid-tournament walkover withdrawal awards W/O on unplayed match & advances opponent
        wo_res = self.client.patch(
            f"/v1/competitions/organiser/entrants/{self.ent_ms_tom.id}/",
            data=json.dumps({"withdraw_mode": "bye_walkover"}),
            content_type="application/json",
            **org_headers,
        )
        self.assertEqual(wo_res.status_code, 200)
        self.assertEqual(wo_res.json()["walkovers_awarded"], 1)
        self.ms_sf1.refresh_from_db()
        self.assertEqual(self.ms_sf1.winner_id, self.ent_ms_alex.id)
        self.assertEqual(self.ms_sf1.outcome_type, TournamentMatch.OutcomeType.WALKOVER)

    def test_raw_clubsolution_auto_event_individual_doubles_and_auto_rating(self):
        org_headers = self._auth_header(self.organiser_user)

        raw_csv = (
            '"Titel","Member ID","Name","Email","Mobile","Comment","Outstanding",\r\n'
            '"Brookside Tournament: Men\'s Singles","101","Tom Smith","tom@example.com","07700 900001","","0.00",\r\n'
            '"Brookside Tournament: Men\'s Singles","199","Brand Newcomer","newcomer@example.com","07700 900099","New club member","0.00",\r\n'
            '"Brookside Tournament: Women\'s Singles","102","Claire White","claire@example.com","07700 900002","","0.00",\r\n'
            '"Brookside Tournament: Women\'s Singles","103","Sarah Jones","sarah@example.com","07700 900003","","0.00",\r\n'
            '"Brookside Tournament: Men\'s Doubles","104","Alex Mercer","alex@example.com","07700 900004","","0.00",\r\n'
            '"Brookside Tournament: Women\'s Doubles","102","Claire White","claire@example.com","07700 900002","","0.00",\r\n'
            '"Brookside Tournament: Mixed Doubles","104","Alex Mercer","alex@example.com","07700 900004","","0.00",\r\n'
            '"Brookside Tournament: Mixed Doubles","103","Sarah Jones","sarah@example.com","07700 900003","","0.00",\r\n'
            '"","","","","","","0.00**",\r\n'
        )

        prev_res = self.client.post(
            "/v1/competitions/organiser/brookside/2027/entries/csv-preview/",
            data=json.dumps({"event_key": "auto", "csv_text": raw_csv}),
            content_type="application/json",
            **org_headers,
        )
        self.assertEqual(prev_res.status_code, 200)
        prev = prev_res.json()
        self.assertEqual(prev["detected_mapping"]["event_col"], "Titel")
        self.assertEqual(prev["detected_mapping"]["name_col"], "Name")
        self.assertEqual(prev["total_rows"], 8)
        self.assertEqual(prev["matched_ready"], 7)
        self.assertEqual(prev["needs_review"], 1)
        self.assertEqual(
            prev["events_detected"],
            {
                "mens_singles": 2,
                "womens_singles": 2,
                "mens_doubles": 1,
                "womens_doubles": 1,
                "mixed_doubles": 2,
            },
        )

        by_idx = {r["row_index"]: r for r in prev["rows"]}
        self.assertEqual(by_idx[1]["auto_grade"], "D")  # Tom: prior E + ladder delta
        self.assertEqual(by_idx[2]["auto_grade"], "TBC")  # Brand Newcomer gap
        self.assertEqual(by_idx[3]["auto_grade"], "A")  # Claire: prior A
        self.assertEqual(by_idx[4]["auto_grade"], "TBC")  # Sarah: 0 ladder matches -> gap
        self.assertTrue(by_idx[5]["awaiting_partner"])
        self.assertEqual(by_idx[5]["warnings"], [])
        self.assertEqual(by_idx[5]["auto_grade"], "D")  # Alex: 2026 Grade D
        self.assertTrue(by_idx[7]["awaiting_partner"])
        self.assertEqual(by_idx[7]["auto_grade"], "D")  # Alex Mixed solo infers men's D

        commit_payload = {
            "event_key": "auto",
            "auto_assign_ratings": True,
            "create_draw_if_missing": True,
            "rows": [
                {
                    "event_key": r["event_key"],
                    "members": [
                        {
                            "competitor_id": m["competitor_id"],
                            "ladder_player_id": m["ladder_player_id"],
                            "raw_name": m["raw_name"],
                        }
                        for m in r["members"]
                    ],
                    "parsed_team": r["parsed_team"],
                    "grade": r["parsed_grade"],
                    "notes": r["notes"],
                    "skip": False,
                }
                for r in prev["rows"]
            ],
        }
        comm_res = self.client.post(
            "/v1/competitions/organiser/brookside/2027/entries/csv-commit/",
            data=json.dumps(commit_payload),
            content_type="application/json",
            **org_headers,
        )
        self.assertEqual(comm_res.status_code, 200)
        comm = comm_res.json()
        self.assertEqual(comm["entrants_created"], 8)
        self.assertEqual(
            set(comm["draws_touched"]),
            {
                "mens-singles",
                "womens-singles",
                "mens-doubles",
                "womens-doubles",
                "mixed-doubles",
            },
        )
        self.assertGreaterEqual(comm["ratings_auto_assigned"], 3)

        # Auto-assigned ratings are saved (unoverridden) and synced to singles entrants
        r_tom_27 = EditionRating.objects.get(
            edition=self.ed_2027_draft, category="men", competitor=self.tom
        )
        self.assertEqual(r_tom_27.grade, "D")
        self.assertIsNone(r_tom_27.overridden_by)

        r_alex_27 = EditionRating.objects.get(
            edition=self.ed_2027_draft, category="men", competitor=self.alex
        )
        self.assertEqual(r_alex_27.grade, "D")

        newcomer = Competitor.objects.get(first_name="Brand", last_name="Newcomer")
        r_new_27 = EditionRating.objects.get(
            edition=self.ed_2027_draft, category="men", competitor=newcomer
        )
        self.assertEqual(r_new_27.grade, "TBC")

        ent_tom_27 = DrawEntrant.objects.get(
            draw__edition=self.ed_2027_draft,
            draw__slug="mens-singles",
            members__competitor=self.tom,
        )
        self.assertEqual(ent_tom_27.effective_grade, "D")

        # Workspace surfaces awaiting_partner doubles rows in TBC queue
        ws_res = self.client.get("/v1/competitions/organiser/brookside/2027/workspace/", **org_headers)
        self.assertEqual(ws_res.status_code, 200)
        awaiting_items = [
            e
            for e in ws_res.json()["tbc_entrants"]
            if "awaiting_partner" in e["issue_reasons"]
        ]
        self.assertEqual(len(awaiting_items), 4)

        # Re-preview flags all 8 rows as already in draws (including solo doubles)
        reprev = self.client.post(
            "/v1/competitions/organiser/brookside/2027/entries/csv-preview/",
            data=json.dumps({"event_key": "auto", "csv_text": raw_csv}),
            content_type="application/json",
            **org_headers,
        )
        self.assertEqual(reprev.status_code, 200)
        self.assertEqual(reprev.json()["duplicates"], 8)

        # Selecting an explicit event filters out the other 4 events cleanly
        ms_prev = self.client.post(
            "/v1/competitions/organiser/brookside/2027/entries/csv-preview/",
            data=json.dumps({"event_key": "mens_singles", "csv_text": raw_csv}),
            content_type="application/json",
            **org_headers,
        )
        self.assertEqual(ms_prev.status_code, 200)
        self.assertEqual(ms_prev.json()["total_rows"], 2)
        self.assertEqual(ms_prev.json()["filtered_out_rows"], 6)

        # Manual 1-player individual late entry for Doubles
        late_md = self.client.post(
            "/v1/competitions/organiser/brookside/2027/entries/",
            data=json.dumps(
                {
                    "category": "men",
                    "is_doubles": True,
                    "add_to_draw": True,
                    "competitor_ids": [self.tom.id],
                    "grade": "D",
                    "override_reason": "Late individual doubles signup",
                }
            ),
            content_type="application/json",
            **org_headers,
        )
        self.assertEqual(late_md.status_code, 201)
        self.assertEqual(late_md.json()["display_label"], "Tom Smith")
        self.assertEqual(late_md.json()["grade"], "TBC")

    def test_csv_person_dedupe_gender_propagation_and_draw_builder_flows(self):
        org_headers = self._auth_header(self.organiser_user)

        # 1. Create draft 2029 edition
        ed_res = self.client.post(
            "/v1/competitions/organiser/brookside/editions/",
            data=json.dumps({"year": 2029, "is_public": False, "status": "upcoming"}),
            content_type="application/json",
            **org_headers,
        )
        self.assertEqual(ed_res.status_code, 201)

        # 2. CSV with new person entering 3 events + Mixed-only new person without known gender
        csv_text = (
            '"Titel","Member ID","Name","Email","Mobile","Comment","Outstanding",\r\n'
            '"Brookside: Men\'s Singles","801","Jamie Dual","jamie@example.com","07700 900801","","0.00",\r\n'
            '"Brookside: Men\'s Doubles","801","Jamie Dual","jamie@example.com","07700 900801","","0.00",\r\n'
            '"Brookside: Mixed Doubles","801","Jamie Dual","jamie@example.com","07700 900801","","0.00",\r\n'
            '"Brookside: Mixed Doubles","802","Sam Solo","sam@example.com","07700 900802","","0.00",\r\n'
            '"","","","","","","0.00**",\r\n'
        )
        prev = self.client.post(
            "/v1/competitions/organiser/brookside/2029/entries/csv-preview/",
            data=json.dumps({"event_key": "auto", "csv_text": csv_text}),
            content_type="application/json",
            **org_headers,
        ).json()
        self.assertEqual(prev["total_rows"], 4)
        pkeys = [r["person_key"] for r in prev["rows"]]
        # Same person_key shared across all 3 events for Jamie Dual!
        self.assertEqual(len({pkeys[0], pkeys[1], pkeys[2]}), 1)
        self.assertNotEqual(pkeys[0], pkeys[3])
        # Gender inferred onto Mixed row from Men's Singles/Doubles
        self.assertEqual(prev["rows"][2]["inferred_gender"], "men")
        self.assertEqual(prev["rows"][3]["inferred_gender"], "")

        # Commit supplying explicit gender="women" for Mixed-only Sam Solo
        comm_rows = []
        for idx, r in enumerate(prev["rows"]):
            m_g = "women" if idx == 3 else (r["inferred_gender"] or "")
            comm_rows.append(
                {
                    "event_key": r["event_key"],
                    "members": [
                        {
                            "competitor_id": None,
                            "ladder_player_id": None,
                            "raw_name": r["members"][0]["raw_name"],
                            "gender": m_g,
                        }
                    ],
                    "parsed_team": None,
                    "grade": "",
                    "notes": "",
                    "skip": False,
                }
            )
        comm = self.client.post(
            "/v1/competitions/organiser/brookside/2029/entries/csv-commit/",
            data=json.dumps({"event_key": "auto", "rows": comm_rows}),
            content_type="application/json",
            **org_headers,
        )
        self.assertEqual(comm.status_code, 200)
        # Exactly 2 Competitor records created (1 Jamie Dual, 1 Sam Solo) — zero duplicates!
        self.assertEqual(comm.json()["competitors_created"], 2)
        self.assertEqual(
            Competitor.objects.filter(first_name="Jamie", last_name="Dual").count(), 1
        )
        sam = Competitor.objects.get(first_name="Sam", last_name="Solo")
        self.assertEqual(sam.gender, "women")

        # 3. Build Men's Doubles & Mixed Doubles draws for pairing + bracket generation tests
        ed_2029 = CompetitionEdition.objects.get(competition=self.brookside, year=2029)
        m2 = Competitor.objects.create(first_name="Ben", last_name="Man2", gender="men")
        m3 = Competitor.objects.create(first_name="Carl", last_name="Man3", gender="men")
        m4 = Competitor.objects.create(first_name="Dan", last_name="Man4", gender="men")
        w2 = Competitor.objects.create(first_name="Eva", last_name="Woman2", gender="women")
        u_nopick = Competitor.objects.create(first_name="Pat", last_name="Unknown")

        # Give Men individual ratings so Table 3 & Mixed suggestions calculate cleanly
        jamie = Competitor.objects.get(first_name="Jamie", last_name="Dual")
        EditionRating.objects.filter(edition=ed_2029, category="men", competitor=jamie).update(grade="B")
        EditionRating.objects.create(edition=ed_2029, category="men", competitor=m2, grade="B")
        EditionRating.objects.create(edition=ed_2029, category="men", competitor=m3, grade="D")
        EditionRating.objects.create(edition=ed_2029, category="men", competitor=m4, grade="D")
        EditionRating.objects.filter(edition=ed_2029, category="women", competitor=sam).update(grade="D")
        EditionRating.objects.create(edition=ed_2029, category="women", competitor=w2, grade="A")

        draw_md_29 = Draw.objects.get(edition=ed_2029, slug="mens-doubles")
        for c in (m2, m3, m4):
            self._single_entrant(draw_md_29, None, c, grade="TBC")

        draw_xd_29 = Draw.objects.get(edition=ed_2029, slug="mixed-doubles")
        for c in (m2, m3, w2, u_nopick):
            self._single_entrant(draw_xd_29, None, c, grade="TBC")

        # Random pair Men's Doubles -> 2 pairs, 0 unpaired
        rp_md = self.client.post(
            "/v1/competitions/organiser/brookside/2029/draws/mens-doubles/pair-random/",
            data=json.dumps({"seed": 42}),
            content_type="application/json",
            **org_headers,
        )
        self.assertEqual(rp_md.status_code, 200)
        self.assertEqual(rp_md.json()["pairs_created"], 2)
        self.assertEqual(rp_md.json()["unpaired_remaining"], 0)
        # All paired Men's Doubles entrants receive a non-TBC Table 3 grade!
        md_ents = list(draw_md_29.entrants.filter(is_bye=False))
        self.assertEqual(len(md_ents), 2)
        self.assertTrue(all(e.effective_grade in GRADE_SCALE for e in md_ents))

        # Random pair Mixed Doubles -> 2 Man+Woman pairs (m/w), 2 leftover (1 extra man + 1 unknown gender)
        rp_xd = self.client.post(
            "/v1/competitions/organiser/brookside/2029/draws/mixed-doubles/pair-random/",
            data=json.dumps({"seed": 7}),
            content_type="application/json",
            **org_headers,
        )
        self.assertEqual(rp_xd.status_code, 200)
        self.assertEqual(rp_xd.json()["pairs_created"], 2)
        self.assertEqual(rp_xd.json()["mixed_ratings_created"], 2)
        self.assertEqual(rp_xd.json()["unresolved_gender_count"], 1)
        self.assertEqual(rp_xd.json()["unpaired_remaining"], 2)
        self.assertEqual(
            EditionRating.objects.filter(edition=ed_2029, category="mixed").count(), 2
        )

        # Unpair one Mixed pair -> deletes un-overridden TBC Mixed rating & restores 2 solo entrants
        xd_pair_ent = (
            draw_xd_29.entrants.filter(is_bye=False)
            .exclude(pair_key="")
            .first()
        )
        unpair_res = self.client.post(
            f"/v1/competitions/organiser/brookside/2029/draws/mixed-doubles/entrants/{xd_pair_ent.id}/unpair/",
            **org_headers,
        )
        self.assertEqual(unpair_res.status_code, 200)
        ids_back = unpair_res.json()["unpaired_entrant_ids"]
        self.assertEqual(len(ids_back), 2)
        self.assertEqual(
            EditionRating.objects.filter(edition=ed_2029, category="mixed").count(), 1
        )

        # Manual pair those two solo entrants back together
        man_pair = self.client.post(
            "/v1/competitions/organiser/brookside/2029/draws/mixed-doubles/pair-manual/",
            data=json.dumps({"entrant_a_id": ids_back[0], "entrant_b_id": ids_back[1]}),
            content_type="application/json",
            **org_headers,
        )
        self.assertEqual(man_pair.status_code, 200)
        self.assertEqual(
            EditionRating.objects.filter(edition=ed_2029, category="mixed").count(), 2
        )

        # 4. Generate Knockout Bracket on 5-player Men's Singles -> size=8, 3 BYEs auto-advanced to SF
        draw_ms_29 = Draw.objects.get(edition=ed_2029, slug="mens-singles")
        for extra in (m2, m3, m4, sam):
            self._single_entrant(draw_ms_29, None, extra, grade="D")

        gen_res = self.client.post(
            "/v1/competitions/organiser/brookside/2029/draws/mens-singles/generate-bracket/",
            data=json.dumps({"seed": 11}),
            content_type="application/json",
            **org_headers,
        )
        self.assertEqual(gen_res.status_code, 200)
        gen = gen_res.json()
        self.assertEqual(gen["draw_size"], 8)
        self.assertEqual(gen["entrants_placed"], 5)
        self.assertEqual(gen["byes_count"], 3)
        self.assertEqual(gen["rounds_created"], 3)
        self.assertEqual(gen["matches_created"], 7)

        # All 3 BYE matches in Round 1 should have propagated into Round 2 (Semi-Finals)
        r1_byes = TournamentMatch.objects.filter(
            draw=draw_ms_29, outcome_type=TournamentMatch.OutcomeType.BYE
        )
        self.assertEqual(r1_byes.count(), 3)
        r2_matches = list(
            TournamentMatch.objects.filter(draw=draw_ms_29, round__round_number=2)
        )
        populated_r2_slots = sum(
            (1 if m.entrant_a_id else 0) + (1 if m.entrant_b_id else 0)
            for m in r2_matches
        )
        self.assertEqual(populated_r2_slots, 3)

        # Regenerating unplayed bracket with force_reset=True works; recording a result locks it
        regen_res = self.client.post(
            "/v1/competitions/organiser/brookside/2029/draws/mens-singles/generate-bracket/",
            data=json.dumps({"seed": 99, "force_reset": True}),
            content_type="application/json",
            **org_headers,
        )
        self.assertEqual(regen_res.status_code, 200)
        playable = TournamentMatch.objects.filter(
            draw=draw_ms_29,
            round__round_number=1,
            outcome_type=TournamentMatch.OutcomeType.UNPLAYED,
        ).first()
        self.assertIsNotNone(playable)
        self.client.patch(
            f"/v1/competitions/organiser/matches/{playable.id}/",
            data=json.dumps({"winner_id": playable.entrant_a_id, "raw_score": "6-4 6-4"}),
            content_type="application/json",
            **org_headers,
        )
        locked_res = self.client.post(
            "/v1/competitions/organiser/brookside/2029/draws/mens-singles/generate-bracket/",
            data=json.dumps({"force_reset": True}),
            content_type="application/json",
            **org_headers,
        )
        self.assertEqual(locked_res.status_code, 400)
