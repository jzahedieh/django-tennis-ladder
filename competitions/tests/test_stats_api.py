from django.contrib.auth.models import User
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
    Round,
    TournamentMatch,
)


class CompetitionStatsApiTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.member_user = User.objects.create_user(
            username="statsmember@example.com",
            email="statsmember@example.com",
            password="Password123!",
        )
        cls.staff_user = User.objects.create_user(
            username="statsstaff@example.com",
            email="statsstaff@example.com",
            password="Password123!",
            is_staff=True,
        )

        # Competitors
        cls.alice = Competitor.objects.create(first_name="Alice", last_name="Ace")
        cls.bob = Competitor.objects.create(first_name="Bob", last_name="Baseline")
        cls.clara = Competitor.objects.create(first_name="Clara", last_name="Cross")
        cls.dan = Competitor.objects.create(first_name="Dan", last_name="Drop")
        cls.eva = Competitor.objects.create(first_name="Eva", last_name="Edge")

        # 1. Brookside-style Handicap Competition (multiple editions, main+plate, grades, Roh-only draw)
        cls.brookside = Competition.objects.create(
            name="Brookside Handicap",
            slug="brookside",
            competition_type=Competition.CompetitionType.HANDICAP,
        )
        # Years: 2018 (old), 2022 (within 5y of 2026), 2024 (within 3y of 2026), 2026 (current), 2027 (non-public draft)
        cls.ed_2018 = CompetitionEdition.objects.create(
            competition=cls.brookside,
            year=2018,
            slug="2018",
            name="Brookside 2018",
            status=CompetitionEdition.Status.COMPLETED,
            is_public=True,
        )
        cls.ed_2022 = CompetitionEdition.objects.create(
            competition=cls.brookside,
            year=2022,
            slug="2022",
            name="Brookside 2022",
            status=CompetitionEdition.Status.COMPLETED,
            is_public=True,
        )
        cls.ed_2024 = CompetitionEdition.objects.create(
            competition=cls.brookside,
            year=2024,
            slug="2024",
            name="Brookside 2024",
            status=CompetitionEdition.Status.COMPLETED,
            is_public=True,
        )
        cls.ed_2026 = CompetitionEdition.objects.create(
            competition=cls.brookside,
            year=2026,
            slug="2026",
            name="Brookside 2026",
            status=CompetitionEdition.Status.COMPLETED,
            is_public=True,
        )
        cls.ed_2027_draft = CompetitionEdition.objects.create(
            competition=cls.brookside,
            year=2027,
            slug="2027",
            name="Brookside 2027 Draft",
            status=CompetitionEdition.Status.UPCOMING,
            is_public=False,
        )

        # 2018: Roll-of-honour-only Men's Singles (no matches recorded)
        d18_ms = Draw.objects.create(
            edition=cls.ed_2018,
            name="Men's Singles",
            slug="mens-singles",
            gender_category=Draw.GenderCategory.MEN,
            is_doubles=False,
            is_plate=False,
        )
        e18_bob = cls._make_single_entrant(d18_ms, "b", cls.bob, grade="B")
        e18_dan = cls._make_single_entrant(d18_ms, "d", cls.dan, grade="F")
        d18_ms.champion_entrant = e18_bob
        d18_ms.runner_up_entrant = e18_dan
        d18_ms.save(update_fields=["champion_entrant", "runner_up_entrant"])

        # 2022: Men's Singles (Bob beats Dan in 3-setter with tiebreak in Final; Dan is lower grade -> no upset, Bob B vs Dan F)
        d22_ms = Draw.objects.create(
            edition=cls.ed_2022,
            name="Men's Singles",
            slug="mens-singles",
            gender_category=Draw.GenderCategory.MEN,
            is_doubles=False,
            is_plate=False,
        )
        e22_bob = cls._make_single_entrant(d22_ms, "b", cls.bob, grade="C")
        e22_dan = cls._make_single_entrant(d22_ms, "d", cls.dan, grade="H")
        e22_alice = cls._make_single_entrant(d22_ms, "a", cls.alice, grade="A")
        d22_r1 = Round.objects.create(draw=d22_ms, round_number=1, name="Semi-Finals")
        d22_r2 = Round.objects.create(draw=d22_ms, round_number=2, name="Final")
        # Semi: Dan (H) upsets Alice (A) in straight sets!
        TournamentMatch.objects.create(
            draw=d22_ms,
            round=d22_r1,
            position_in_round=1,
            source_key="sf-1",
            entrant_a=e22_alice,
            entrant_b=e22_dan,
            winner=e22_dan,
            outcome_type=TournamentMatch.OutcomeType.COMPLETED,
            sets_json=[{"a": 4, "b": 6, "tb": None}, {"a": 3, "b": 6, "tb": None}],
        )
        # Final: Bob (C) beats Dan (H) in 3 sets with tiebreak
        TournamentMatch.objects.create(
            draw=d22_ms,
            round=d22_r2,
            position_in_round=1,
            source_key="f-1",
            entrant_a=e22_bob,
            entrant_b=e22_dan,
            winner=e22_bob,
            outcome_type=TournamentMatch.OutcomeType.COMPLETED,
            sets_json=[
                {"a": 7, "b": 6, "tb": 4},
                {"a": 4, "b": 6, "tb": None},
                {"a": 6, "b": 3, "tb": None},
            ],
        )
        d22_ms.champion_entrant = e22_bob
        d22_ms.runner_up_entrant = e22_dan
        d22_ms.save(update_fields=["champion_entrant", "runner_up_entrant"])

        # 2024: Men's Singles Plate (Dan wins walkover over Bob) + Mixed Doubles (Alice & Bob win)
        d24_msp = Draw.objects.create(
            edition=cls.ed_2024,
            name="Men's Singles Plate",
            slug="mens-singles-plate",
            gender_category=Draw.GenderCategory.MEN,
            is_doubles=False,
            is_plate=True,
        )
        e24_bob = cls._make_single_entrant(d24_msp, "b", cls.bob, grade="C")
        e24_dan = cls._make_single_entrant(d24_msp, "d", cls.dan, grade="G")
        d24_msp_r1 = Round.objects.create(draw=d24_msp, round_number=1, name="Final")
        TournamentMatch.objects.create(
            draw=d24_msp,
            round=d24_msp_r1,
            position_in_round=1,
            source_key="f-1",
            entrant_a=e24_bob,
            entrant_b=e24_dan,
            winner=e24_dan,
            outcome_type=TournamentMatch.OutcomeType.WALKOVER,
            sets_json=[],
        )
        d24_msp.champion_entrant = e24_dan
        d24_msp.runner_up_entrant = e24_bob
        d24_msp.save(update_fields=["champion_entrant", "runner_up_entrant"])

        d24_xd = Draw.objects.create(
            edition=cls.ed_2024,
            name="Mixed Doubles",
            slug="mixed-doubles",
            gender_category=Draw.GenderCategory.MIXED,
            is_doubles=True,
            is_plate=False,
        )
        e24_ab = cls._make_doubles_entrant(d24_xd, "ab", cls.alice, cls.bob, grade="B")
        e24_cd = cls._make_doubles_entrant(d24_xd, "cd", cls.clara, cls.dan, grade="F")
        d24_xd_r1 = Round.objects.create(draw=d24_xd, round_number=1, name="Final")
        TournamentMatch.objects.create(
            draw=d24_xd,
            round=d24_xd_r1,
            position_in_round=1,
            source_key="f-1",
            entrant_a=e24_ab,
            entrant_b=e24_cd,
            winner=e24_ab,
            outcome_type=TournamentMatch.OutcomeType.COMPLETED,
            sets_json=[{"a": 6, "b": 2, "tb": None}, {"a": 6, "b": 4, "tb": None}],
        )
        d24_xd.champion_entrant = e24_ab
        d24_xd.runner_up_entrant = e24_cd
        d24_xd.save(update_fields=["champion_entrant", "runner_up_entrant"])

        # 2026: Women's Singles (Alice beats Clara by retirement with 6-7 tiebreak set) + Mixed Doubles (Alice & Bob beat Clara & Dan)
        d26_ws = Draw.objects.create(
            edition=cls.ed_2026,
            name="Women's Singles",
            slug="womens-singles",
            gender_category=Draw.GenderCategory.WOMEN,
            is_doubles=False,
            is_plate=False,
        )
        e26_alice = cls._make_single_entrant(d26_ws, "a", cls.alice, grade="A")
        e26_clara = cls._make_single_entrant(d26_ws, "c", cls.clara, grade="E")
        d26_ws_r1 = Round.objects.create(draw=d26_ws, round_number=1, name="Final")
        TournamentMatch.objects.create(
            draw=d26_ws,
            round=d26_ws_r1,
            position_in_round=1,
            source_key="f-1",
            entrant_a=e26_alice,
            entrant_b=e26_clara,
            winner=e26_alice,
            outcome_type=TournamentMatch.OutcomeType.RETIRED,
            sets_json=[{"a": 6, "b": 7, "tb": None}, {"a": 6, "b": 1, "tb": None}],
        )
        d26_ws.champion_entrant = e26_alice
        d26_ws.runner_up_entrant = e26_clara
        d26_ws.save(update_fields=["champion_entrant", "runner_up_entrant"])

        d26_xd = Draw.objects.create(
            edition=cls.ed_2026,
            name="Mixed Doubles",
            slug="mixed-doubles",
            gender_category=Draw.GenderCategory.MIXED,
            is_doubles=True,
            is_plate=False,
        )
        e26_ab = cls._make_doubles_entrant(d26_xd, "ab", cls.alice, cls.bob, grade="B")
        e26_cd = cls._make_doubles_entrant(d26_xd, "cd", cls.clara, cls.dan, grade="E")
        d26_xd_r1 = Round.objects.create(draw=d26_xd, round_number=1, name="Final")
        TournamentMatch.objects.create(
            draw=d26_xd,
            round=d26_xd_r1,
            position_in_round=1,
            source_key="f-1",
            entrant_a=e26_ab,
            entrant_b=e26_cd,
            winner=e26_ab,
            outcome_type=TournamentMatch.OutcomeType.COMPLETED,
            sets_json=[{"a": 6, "b": 1, "tb": None}, {"a": 6, "b": 2, "tb": None}],
        )
        d26_xd.champion_entrant = e26_ab
        d26_xd.runner_up_entrant = e26_cd
        d26_xd.save(update_fields=["champion_entrant", "runner_up_entrant"])

        # 2027 Draft (non-public): Eva wins Men's Singles
        d27_ws = Draw.objects.create(
            edition=cls.ed_2027_draft,
            name="Women's Singles",
            slug="womens-singles",
            gender_category=Draw.GenderCategory.WOMEN,
            is_doubles=False,
            is_plate=False,
        )
        e27_eva = cls._make_single_entrant(d27_ws, "e", cls.eva, grade="M")
        d27_ws.champion_entrant = e27_eva
        d27_ws.save(update_fields=["champion_entrant"])

        # 2. Club Championships-style competition with seeded and unseeded years
        cls.champs = Competition.objects.create(
            name="Club Championships",
            slug="championships",
            competition_type=Competition.CompetitionType.CHAMPIONSHIP,
        )
        cls.c_2023_unseeded = CompetitionEdition.objects.create(
            competition=cls.champs,
            year=2023,
            slug="2023",
            name="Club Championships 2023",
            status=CompetitionEdition.Status.COMPLETED,
            is_public=True,
        )
        d23_ms = Draw.objects.create(
            edition=cls.c_2023_unseeded,
            name="Men's Singles",
            slug="mens-singles",
            gender_category=Draw.GenderCategory.MEN,
            is_doubles=False,
            is_plate=False,
        )
        e23_bob = cls._make_single_entrant(d23_ms, "b", cls.bob, seed=None)
        e23_dan = cls._make_single_entrant(d23_ms, "d", cls.dan, seed=None)
        d23_r1 = Round.objects.create(draw=d23_ms, round_number=1, name="Final")
        TournamentMatch.objects.create(
            draw=d23_ms,
            round=d23_r1,
            position_in_round=1,
            source_key="f-1",
            entrant_a=e23_bob,
            entrant_b=e23_dan,
            winner=e23_bob,
            outcome_type=TournamentMatch.OutcomeType.COMPLETED,
            sets_json=[{"a": 6, "b": 3, "tb": None}, {"a": 6, "b": 4, "tb": None}],
        )
        d23_ms.champion_entrant = e23_bob
        d23_ms.runner_up_entrant = e23_dan
        d23_ms.save(update_fields=["champion_entrant", "runner_up_entrant"])

        cls.c_2026_seeded = CompetitionEdition.objects.create(
            competition=cls.champs,
            year=2026,
            slug="2026",
            name="Club Championships 2026",
            status=CompetitionEdition.Status.COMPLETED,
            is_public=True,
        )
        d26_ms = Draw.objects.create(
            edition=cls.c_2026_seeded,
            name="Men's Singles",
            slug="mens-singles",
            gender_category=Draw.GenderCategory.MEN,
            is_doubles=False,
            is_plate=False,
        )
        e26_s1 = cls._make_single_entrant(d26_ms, "b", cls.bob, seed=1)
        e26_s2 = cls._make_single_entrant(d26_ms, "d", cls.dan, seed=2)
        e26_un = cls._make_single_entrant(d26_ms, "a", cls.alice, seed=None)
        d26_r1 = Round.objects.create(draw=d26_ms, round_number=1, name="Semi-Finals")
        d26_r2 = Round.objects.create(draw=d26_ms, round_number=2, name="Final")
        # Seed 1 Bob beats Unseeded Alice; Final: Seed 2 Dan upsets Seed 1 Bob
        TournamentMatch.objects.create(
            draw=d26_ms,
            round=d26_r1,
            position_in_round=1,
            source_key="sf-1",
            entrant_a=e26_s1,
            entrant_b=e26_un,
            winner=e26_s1,
            outcome_type=TournamentMatch.OutcomeType.COMPLETED,
            sets_json=[{"a": 6, "b": 2, "tb": None}, {"a": 6, "b": 1, "tb": None}],
        )
        TournamentMatch.objects.create(
            draw=d26_ms,
            round=d26_r2,
            position_in_round=1,
            source_key="f-1",
            entrant_a=e26_s1,
            entrant_b=e26_s2,
            winner=e26_s2,
            outcome_type=TournamentMatch.OutcomeType.COMPLETED,
            sets_json=[{"a": 4, "b": 6, "tb": None}, {"a": 5, "b": 7, "tb": None}],
        )
        d26_ms.champion_entrant = e26_s2
        d26_ms.runner_up_entrant = e26_s1
        d26_ms.save(update_fields=["champion_entrant", "runner_up_entrant"])

        # 3. Empty competition
        cls.empty_comp = Competition.objects.create(
            name="Winter Cup",
            slug="winter-cup",
            competition_type=Competition.CompetitionType.OTHER,
        )

    @staticmethod
    def _make_single_entrant(draw, key, comp, *, grade="", seed=None):
        ent = DrawEntrant.objects.create(
            draw=draw,
            source_key=key,
            effective_grade=grade,
            seed=seed,
            raw_label=f"{comp.first_name} {comp.last_name}",
        )
        DrawEntrantMember.objects.create(
            entrant=ent,
            competitor=comp,
            slot=1,
            raw_name=f"{comp.first_name} {comp.last_name}",
        )
        return ent

    @staticmethod
    def _make_doubles_entrant(draw, key, comp_a, comp_b, *, grade="", seed=None):
        ent = DrawEntrant.objects.create(
            draw=draw,
            source_key=key,
            effective_grade=grade,
            seed=seed,
            raw_label=f"{comp_a.first_name} & {comp_b.first_name}",
        )
        DrawEntrantMember.objects.create(
            entrant=ent,
            competitor=comp_a,
            slot=1,
            raw_name=f"{comp_a.first_name} {comp_a.last_name}",
        )
        DrawEntrantMember.objects.create(
            entrant=ent,
            competitor=comp_b,
            slot=2,
            raw_name=f"{comp_b.first_name} {comp_b.last_name}",
        )
        ent.recompute_pair_key(save=True)
        return ent

    def _auth_header(self, user: User) -> dict:
        token, _ = create_access_token(user)
        return {"HTTP_AUTHORIZATION": f"Bearer {token}"}

    def test_brookside_all_time_stats_kpis_leaderboards_and_grades(self):
        with CaptureQueriesContext(connection) as ctx:
            resp = self.client.get(
                "/v1/competitions/brookside/stats/",
                **self._auth_header(self.member_user),
            )
        self.assertEqual(resp.status_code, 200)
        self.assertLessEqual(len(ctx), 10)

        data = resp.json()
        self.assertTrue(data["is_authenticated_view"])
        self.assertEqual(data["competition"]["slug"], "brookside")
        self.assertEqual(data["available_years"], [2026, 2024, 2022, 2018])
        self.assertTrue(data["has_plate_draws"])
        self.assertTrue(data["has_handicap_grades"])
        self.assertFalse(data["has_seeds"])

        # Summary: 4 public editions, 6 draws, 6 decided matches, 4 competitors (Eva is only in draft 2027)
        self.assertEqual(
            data["summary"],
            {
                "editions_count": 4,
                "draws_count": 6,
                "matches_played": 6,
                "active_players": 4,
            },
        )

        # Match insights:
        # Completed = 4 (d22 sf, d22 f, d24 xd f, d26 xd f)
        # Walkover = 1 (d24 msp)
        # Retired = 1 (d26 ws)
        # 3-setters = 1 (d22 f), Straight sets = 3 -> 25.0% / 75.0%
        # Tiebreaks = 2 (d22 f set 1 tb=4, d26 ws retired match set 1 6-7)
        mi = data["match_insights"]
        self.assertEqual(mi["completed_matches"], 4)
        self.assertEqual(mi["scored_matches"], 4)
        self.assertEqual(mi["walkovers_count"], 1)
        self.assertEqual(mi["retirements_count"], 1)
        self.assertEqual(mi["three_setters_count"], 1)
        self.assertEqual(mi["three_setters_pct"], 25.0)
        self.assertEqual(mi["straight_sets_count"], 3)
        self.assertEqual(mi["straight_sets_pct"], 75.0)
        self.assertEqual(mi["tiebreaks_count"], 2)

        # Editions history sorted ascending by year (including RoH-only 2018)
        self.assertEqual(
            [pt["year"] for pt in data["editions_history"]],
            [2018, 2022, 2024, 2026],
        )
        self.assertEqual(data["editions_history"][0]["matches_played"], 0)
        self.assertEqual(data["editions_history"][0]["players_count"], 2)

        # Most titles:
        # Bob: 2018 MS (1), 2022 MS (1), 2024 XD (1), 2026 XD (1) => 4 main titles, 1 plate RU
        # Alice: 2024 XD (1), 2026 WS (1), 2026 XD (1) => 3 main titles
        # Dan: 2024 MSP (1) => 1 plate title
        most_titles = data["leaderboards"]["most_titles"]
        self.assertEqual(most_titles[0]["competitor_name"], "Bob Baseline")
        self.assertEqual(most_titles[0]["titles"], 4)
        self.assertEqual(most_titles[0]["main_titles"], 4)
        self.assertEqual(most_titles[0]["plate_titles"], 0)
        self.assertEqual(most_titles[0]["finals"], 5)
        self.assertEqual(most_titles[1]["competitor_name"], "Alice Ace")
        self.assertEqual(most_titles[1]["titles"], 3)
        self.assertEqual(most_titles[2]["competitor_name"], "Dan Drop")
        self.assertEqual(most_titles[2]["plate_titles"], 1)

        # Top partnerships: Alice & Bob won 2 matches & 2 titles over Clara & Dan
        pairs = data["leaderboards"]["top_partnerships"]
        self.assertEqual(len(pairs), 2)
        self.assertEqual(pairs[0]["partner_a_name"], "Alice Ace")
        self.assertEqual(pairs[0]["partner_b_name"], "Bob Baseline")
        self.assertEqual(pairs[0]["titles"], 2)
        self.assertEqual(pairs[0]["won"], 2)

        # Singles rivalries: Bob vs Dan met twice (2022 MS Final, 2024 MS Plate Final), 1-1, finals_met=2
        rivals = data["leaderboards"]["top_rivalries"]
        self.assertEqual(len(rivals), 1)
        self.assertEqual(rivals[0]["matches_played"], 2)
        self.assertEqual(rivals[0]["finals_met"], 2)
        self.assertEqual(rivals[0]["last_year"], 2024)

        # Handicap grade breakdown & upsets:
        # Completed matches with diff grades:
        # 1) d22 sf: Alice(A) vs Dan(H) -> Dan wins (UPSET!)
        # 2) d22 f: Bob(C) vs Dan(H) -> Bob wins
        # 3) d24 xd: AB(B) vs CD(F) -> AB wins
        # 4) d26 xd: AB(B) vs CD(E) -> AB wins
        # Total = 4, upsets = 1 -> 25.0%
        self.assertEqual(data["handicap_upsets"], 1)
        self.assertEqual(data["handicap_upsets_total"], 4)
        self.assertEqual(data["handicap_upsets_pct"], 25.0)
        grades = {g["grade"]: g for g in data["grade_breakdown"]}
        self.assertEqual(grades["B"]["titles"], 3)
        self.assertEqual(grades["H"]["won"], 1)
        self.assertEqual(grades["H"]["lost"], 1)

    def test_period_year_draw_scope_event_and_invalid_filters(self):
        # Past 3 years from max year 2026 => 2024, 2026
        r_3y = self.client.get("/v1/competitions/brookside/stats/?period=3y").json()
        self.assertEqual(
            [pt["year"] for pt in r_3y["editions_history"]], [2024, 2026]
        )
        self.assertEqual(r_3y["filter"]["filter_label"], "Past 3 Years")

        # Past 5 years from 2026 => 2022, 2024, 2026
        r_5y = self.client.get("/v1/competitions/brookside/stats/?period=5y").json()
        self.assertEqual(
            [pt["year"] for pt in r_5y["editions_history"]], [2022, 2024, 2026]
        )

        # Specific year filter (2024)
        r_2024 = self.client.get("/v1/competitions/brookside/stats/?year=2024").json()
        self.assertEqual(r_2024["filter"]["filter_type"], "year")
        self.assertEqual(r_2024["filter"]["selected_year"], 2024)
        self.assertEqual(r_2024["summary"]["draws_count"], 2)

        # draw_scope=main excludes 2024 plate
        r_main = self.client.get(
            "/v1/competitions/brookside/stats/?year=2024&draw_scope=main"
        ).json()
        self.assertEqual(r_main["filter"]["filter_label"], "2024 · Main Draws")
        self.assertEqual(r_main["summary"]["draws_count"], 1)

        # draw_scope=plate only includes 2024 plate
        r_plate = self.client.get(
            "/v1/competitions/brookside/stats/?draw_scope=plate"
        ).json()
        self.assertEqual(r_plate["summary"]["draws_count"], 1)
        self.assertEqual(r_plate["leaderboards"]["most_titles"][0]["plate_titles"], 1)

        # event=mixed_doubles filters out singles draws
        r_xd = self.client.get(
            "/v1/competitions/brookside/stats/?event=mixed_doubles"
        ).json()
        self.assertEqual(r_xd["summary"]["draws_count"], 2)
        self.assertEqual(r_xd["leaderboards"]["top_rivalries"], [])

        # Invalid query params fall back gracefully to "all"
        r_bad = self.client.get(
            "/v1/competitions/brookside/stats/?period=bogus&draw_scope=bogus&event=bogus"
        ).json()
        self.assertEqual(r_bad["filter"]["period"], "all")
        self.assertEqual(r_bad["filter"]["draw_scope"], "all")
        self.assertEqual(r_bad["filter"]["event"], "all")

    def test_championships_seed_breakdown_excludes_unseeded_editions(self):
        resp = self.client.get("/v1/competitions/championships/stats/")
        self.assertEqual(resp.status_code, 200)
        data = resp.json()
        self.assertTrue(data["has_seeds"])
        self.assertFalse(data["has_handicap_grades"])

        # Summary includes both 2023 and 2026 (3 matches total)
        self.assertEqual(data["summary"]["editions_count"], 2)
        self.assertEqual(data["summary"]["matches_played"], 3)

        # Seed breakdown only reflects 2026 seeded draw (3 entrants, 2 matches, 1 upset out of 2)
        buckets = {b["bucket"]: b for b in data["seed_breakdown"]}
        self.assertEqual(set(buckets.keys()), {"Seed 1", "Seed 2", "Unseeded"})
        self.assertEqual(buckets["Seed 1"]["entries"], 1)
        self.assertEqual(buckets["Seed 1"]["played"], 2)
        self.assertEqual(buckets["Seed 1"]["won"], 1)
        self.assertEqual(buckets["Seed 1"]["lost"], 1)
        self.assertEqual(buckets["Seed 2"]["titles"], 1)
        self.assertEqual(buckets["Unseeded"]["entries"], 1)  # 2023 entrants excluded!
        self.assertEqual(data["seed_upsets"], 1)
        self.assertEqual(data["seed_upsets_total"], 2)
        self.assertEqual(data["seed_upsets_pct"], 50.0)

    def test_draft_edition_visibility_for_anon_member_and_staff(self):
        anon = self.client.get("/v1/competitions/brookside/stats/").json()
        self.assertEqual(anon["available_years"], [2026, 2024, 2022, 2018])

        member = self.client.get(
            "/v1/competitions/brookside/stats/",
            **self._auth_header(self.member_user),
        ).json()
        self.assertEqual(member["available_years"], [2026, 2024, 2022, 2018])

        staff = self.client.get(
            "/v1/competitions/brookside/stats/",
            **self._auth_header(self.staff_user),
        ).json()
        self.assertEqual(staff["available_years"], [2027, 2026, 2024, 2022, 2018])
        self.assertEqual(staff["summary"]["editions_count"], 5)

    def test_empty_competition_and_unknown_slug(self):
        empty = self.client.get("/v1/competitions/winter-cup/stats/")
        self.assertEqual(empty.status_code, 200)
        empty_data = empty.json()
        self.assertEqual(empty_data["summary"]["draws_count"], 0)
        self.assertEqual(empty_data["leaderboards"]["most_titles"], [])

        missing = self.client.get("/v1/competitions/nonexistent/stats/")
        self.assertEqual(missing.status_code, 404)
