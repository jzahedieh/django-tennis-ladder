import datetime
import io
from pathlib import Path

from django.conf import settings
from django.contrib.auth.models import Group, User
from django.test import TestCase
from openpyxl import load_workbook

from api.auth import create_access_token
from competitions.importers.pipeline import run_import
from competitions.importers.providers import CanonicalJSONProvider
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
from competitions.services.brookside_2026_tables import get_brookside_2026_tables


class TournamentExcelExportTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.player_user = User.objects.create_user(
            username="t_player@example.com",
            email="t_player@example.com",
            password="Password123!",
        )
        cls.staff_user = User.objects.create_user(
            username="t_staff@example.com",
            email="t_staff@example.com",
            password="Password123!",
            is_staff=True,
        )
        brookside_grp, _ = Group.objects.get_or_create(name=BROOKSIDE_ORGANISER_GROUP)
        champ_grp, _ = Group.objects.get_or_create(name=CHAMPIONSHIP_ORGANISER_GROUP)

        cls.brookside_org = User.objects.create_user(
            username="t_brookside_org@example.com",
            email="t_brookside_org@example.com",
            password="Password123!",
        )
        cls.brookside_org.groups.add(brookside_grp)

        cls.champ_org = User.objects.create_user(
            username="t_champ_org@example.com",
            email="t_champ_org@example.com",
            password="Password123!",
        )
        cls.champ_org.groups.add(champ_grp)

        cls.ruleset = HandicapRuleSet.objects.create(**get_brookside_2026_tables())

        cls.brookside_comp = Competition.objects.create(
            name="Brookside",
            slug="brookside-handicap",
            competition_type=Competition.CompetitionType.HANDICAP,
            accent_color="#8f3a24",
        )
        cls.brookside_ed = CompetitionEdition.objects.create(
            competition=cls.brookside_comp,
            year=2026,
            slug="2026",
            name="Brookside 2026",
            start_date=datetime.date(2026, 4, 26),
            end_date=datetime.date(2026, 5, 17),
            finals_day_notes="Bar open from 12:30. Trophy presentation at 17:30.",
            status=CompetitionEdition.Status.ACTIVE,
            is_public=False,  # Draft should still export for organisers
            handicap_ruleset=cls.ruleset,
            notes="=1+1 safe note check",
        )

        # Competitors including anonymized former member
        cls.m1 = Competitor.objects.create(
            first_name="Adam", last_name="Alpha", gender="men", club_team_tier=1
        )
        cls.m2 = Competitor.objects.create(
            first_name="Ben", last_name="Beta", gender="men", club_team_tier=3
        )
        cls.m3 = Competitor.objects.create(
            first_name="Secret",
            last_name="Former",
            gender="men",
            is_anonymized=True,
            anonymized_label="Former Member",
        )
        cls.w1 = Competitor.objects.create(
            first_name="Cara", last_name="Gamma", gender="women", club_team_tier=2
        )
        cls.w2 = Competitor.objects.create(
            first_name="Dana", last_name="Delta", gender="women", club_team_tier=4
        )

        EditionRating.objects.create(
            edition=cls.brookside_ed, category="men", competitor=cls.m1, grade="C"
        )
        EditionRating.objects.create(
            edition=cls.brookside_ed, category="men", competitor=cls.m2, grade="G"
        )
        EditionRating.objects.create(
            edition=cls.brookside_ed, category="men", competitor=cls.m3, grade="E"
        )
        EditionRating.objects.create(
            edition=cls.brookside_ed, category="women", competitor=cls.w1, grade="B"
        )
        EditionRating.objects.create(
            edition=cls.brookside_ed, category="women", competitor=cls.w2, grade="F"
        )
        # Standalone Mixed rating (must NOT go through Table 3)
        EditionRating.objects.create(
            edition=cls.brookside_ed,
            category="mixed",
            competitor_a=cls.m1,
            competitor_b=cls.w1,
            grade="D",
            notes="=HYPERLINK(\"bad\")",
        )
        EditionRating.objects.create(
            edition=cls.brookside_ed,
            category="mixed",
            competitor_a=cls.m2,
            competitor_b=cls.w2,
            grade="H",
        )

        # Men's Singles draw with SF/Final, BYE, Retired, Final scheduled
        ms_draw = Draw.objects.create(
            edition=cls.brookside_ed,
            name="Men's Singles",
            slug="mens-singles",
            gender_category="men",
            is_doubles=False,
            draw_size=4,
        )
        e_m1 = DrawEntrant.objects.create(
            draw=ms_draw, effective_grade="C", raw_label="Adam Alpha"
        )
        DrawEntrantMember.objects.create(entrant=e_m1, competitor=cls.m1, slot=1)
        e_m2 = DrawEntrant.objects.create(
            draw=ms_draw, effective_grade="G", raw_label="Ben Beta"
        )
        DrawEntrantMember.objects.create(entrant=e_m2, competitor=cls.m2, slot=1)
        e_m3 = DrawEntrant.objects.create(
            draw=ms_draw, effective_grade="E", raw_label="Secret Former"
        )
        DrawEntrantMember.objects.create(entrant=e_m3, competitor=cls.m3, slot=1)
        e_bye = DrawEntrant.objects.create(draw=ms_draw, is_bye=True, raw_label="BYE")

        sf_rnd = Round.objects.create(
            draw=ms_draw, round_number=1, name="Semi-Finals", deadline_date=datetime.date(2026, 5, 10)
        )
        f_rnd = Round.objects.create(
            draw=ms_draw, round_number=2, name="Final", deadline_date=datetime.date(2026, 5, 17)
        )
        sf1 = TournamentMatch.objects.create(
            draw=ms_draw,
            round=sf_rnd,
            position_in_round=1,
            source_key="r1-m1",
            entrant_a=e_m1,
            entrant_b=e_bye,
            winner=e_m1,
            outcome_type=TournamentMatch.OutcomeType.BYE,
        )
        sf2 = TournamentMatch.objects.create(
            draw=ms_draw,
            round=sf_rnd,
            position_in_round=2,
            source_key="r1-m2",
            entrant_a=e_m2,
            entrant_b=e_m3,
            winner=e_m2,
            outcome_type=TournamentMatch.OutcomeType.RETIRED,
            sets_json=[{"a": 6, "b": 2}],
            raw_score="6-2 ret",
        )
        final_m = TournamentMatch.objects.create(
            draw=ms_draw,
            round=f_rnd,
            position_in_round=1,
            source_key="r2-m1",
            entrant_a=e_m1,
            entrant_b=e_m2,
            winner=e_m1,
            source_match_a=sf1,
            source_match_b=sf2,
            outcome_type=TournamentMatch.OutcomeType.COMPLETED,
            sets_json=[{"a": 6, "b": 4}, {"a": 6, "b": 3}],
            raw_score="6-4 6-3",
            scheduled_court="Main 1",
            scheduled_start_time=datetime.time(14, 0),
            schedule_slot_order=1,
            schedule_note="Umpired Final",
            notes="=SUM(1,2)",
        )
        ms_draw.champion_entrant = e_m1
        ms_draw.runner_up_entrant = e_m2
        ms_draw.save(update_fields=["champion_entrant", "runner_up_entrant"])

        # Plate draw with pending feeder slot referencing sf2
        ms_plate = Draw.objects.create(
            edition=cls.brookside_ed,
            name="Men's Singles Plate",
            slug="mens-singles-plate",
            gender_category="men",
            is_doubles=False,
            draw_size=2,
            is_plate=True,
            parent_draw=ms_draw,
        )
        p_e1 = DrawEntrant.objects.create(
            draw=ms_plate, effective_grade="E", raw_label="Secret Former"
        )
        DrawEntrantMember.objects.create(entrant=p_e1, competitor=cls.m3, slot=1)
        p_feeder = DrawEntrant.objects.create(
            draw=ms_plate, feeder_match=sf2, raw_label=""
        )
        p_rnd = Round.objects.create(draw=ms_plate, round_number=1, name="Final")
        TournamentMatch.objects.create(
            draw=ms_plate,
            round=p_rnd,
            position_in_round=1,
            source_key="r1-m1",
            entrant_a=p_e1,
            entrant_b=p_feeder,
            outcome_type=TournamentMatch.OutcomeType.UNPLAYED,
        )

        # Mixed Doubles draw to verify Mixed Doubles Exemption (D vs H in Table 1)
        mx_draw = Draw.objects.create(
            edition=cls.brookside_ed,
            name="Mixed Doubles",
            slug="mixed-doubles",
            gender_category="mixed",
            is_doubles=True,
            draw_size=2,
        )
        mx_e1 = DrawEntrant.objects.create(
            draw=mx_draw, effective_grade="D", raw_label="Adam Alpha & Cara Gamma"
        )
        DrawEntrantMember.objects.create(entrant=mx_e1, competitor=cls.m1, slot=1)
        DrawEntrantMember.objects.create(entrant=mx_e1, competitor=cls.w1, slot=2)
        mx_e2 = DrawEntrant.objects.create(
            draw=mx_draw, effective_grade="H", raw_label="Ben Beta & Dana Delta"
        )
        DrawEntrantMember.objects.create(entrant=mx_e2, competitor=cls.m2, slot=1)
        DrawEntrantMember.objects.create(entrant=mx_e2, competitor=cls.w2, slot=2)
        mx_rnd = Round.objects.create(draw=mx_draw, round_number=1, name="Final")
        TournamentMatch.objects.create(
            draw=mx_draw,
            round=mx_rnd,
            position_in_round=1,
            source_key="r1-m1",
            entrant_a=mx_e1,
            entrant_b=mx_e2,
            winner=mx_e1,
            outcome_type=TournamentMatch.OutcomeType.WALKOVER,
        )
        mx_draw.champion_entrant = mx_e1
        mx_draw.runner_up_entrant = mx_e2
        mx_draw.save(update_fields=["champion_entrant", "runner_up_entrant"])

        # Women's Singles draw (verifies Table 2)
        ws_draw = Draw.objects.create(
            edition=cls.brookside_ed,
            name="Women's Singles",
            slug="womens-singles",
            gender_category="women",
            is_doubles=False,
            draw_size=2,
        )
        ws_e1 = DrawEntrant.objects.create(
            draw=ws_draw, effective_grade="B", raw_label="Cara Gamma"
        )
        DrawEntrantMember.objects.create(entrant=ws_e1, competitor=cls.w1, slot=1)
        ws_e2 = DrawEntrant.objects.create(
            draw=ws_draw, effective_grade="F", raw_label="Dana Delta"
        )
        DrawEntrantMember.objects.create(entrant=ws_e2, competitor=cls.w2, slot=1)
        ws_rnd = Round.objects.create(draw=ws_draw, round_number=1, name="Final")
        TournamentMatch.objects.create(
            draw=ws_draw,
            round=ws_rnd,
            position_in_round=1,
            source_key="r1-m1",
            entrant_a=ws_e1,
            entrant_b=ws_e2,
            winner=ws_e1,
            outcome_type=TournamentMatch.OutcomeType.COMPLETED,
            sets_json=[{"a": 6, "b": 4}, {"a": 7, "b": 6, "tb": 4}],
        )

        # Championship edition with seeds, rules_config, Roll-of-Honour-only plate, and pre-draw draw
        cls.champ_comp = Competition.objects.create(
            name="Summer Championships",
            slug="summer-club-champs",
            competition_type=Competition.CompetitionType.CHAMPIONSHIP,
            accent_color="#47704c",
        )
        cls.champ_ed = CompetitionEdition.objects.create(
            competition=cls.champ_comp,
            year=2026,
            slug="2026",
            name="Summer Championships 2026",
            start_date=datetime.date(2026, 7, 19),
            end_date=datetime.date(2026, 9, 5),
            status=CompetitionEdition.Status.COMPLETED,
            is_public=True,
            rules_config={
                "third_set_format": "match_tb10",
                "late_round_from": "sf",
                "deuce_rule": "advantage",
                "default_surface": "Artificial clay",
                "balls_policy": "New balls for all finals",
                "match_guidance": "Play by deadlines apply strictly.",
            },
        )
        c_ms = Draw.objects.create(
            edition=cls.champ_ed,
            name="Men's Singles",
            slug="mens-singles",
            gender_category="men",
            is_doubles=False,
            draw_size=2,
        )
        ce1 = DrawEntrant.objects.create(
            draw=c_ms, seed=1, raw_label="Adam Alpha"
        )
        DrawEntrantMember.objects.create(entrant=ce1, competitor=cls.m1, slot=1)
        ce2 = DrawEntrant.objects.create(
            draw=c_ms, seed=2, raw_label="Ben Beta"
        )
        DrawEntrantMember.objects.create(entrant=ce2, competitor=cls.m2, slot=1)
        c_rnd = Round.objects.create(draw=c_ms, round_number=1, name="Final")
        TournamentMatch.objects.create(
            draw=c_ms,
            round=c_rnd,
            position_in_round=1,
            source_key="r1-m1",
            entrant_a=ce1,
            entrant_b=ce2,
            winner=ce1,
            outcome_type=TournamentMatch.OutcomeType.COMPLETED,
            sets_json=[{"a": 6, "b": 3}, {"a": 6, "b": 4}],
        )
        c_ms.champion_entrant = ce1
        c_ms.runner_up_entrant = ce2
        c_ms.save(update_fields=["champion_entrant", "runner_up_entrant"])

        # 0-match Roll of Honour Plate
        c_plate = Draw.objects.create(
            edition=cls.champ_ed,
            name="Men's Singles Plate",
            slug="mens-singles-plate",
            gender_category="men",
            is_doubles=False,
            is_plate=True,
            parent_draw=c_ms,
        )
        cp1 = DrawEntrant.objects.create(draw=c_plate, raw_label="Ben Beta")
        DrawEntrantMember.objects.create(entrant=cp1, competitor=cls.m2, slot=1)
        c_plate.champion_entrant = cp1
        c_plate.save(update_fields=["champion_entrant"])

        # 0-match Pre-draw entrants-only draw
        c_ws = Draw.objects.create(
            edition=cls.champ_ed,
            name="Women's Singles",
            slug="womens-singles",
            gender_category="women",
            is_doubles=False,
        )
        cw1 = DrawEntrant.objects.create(draw=c_ws, raw_label="Cara Gamma")
        DrawEntrantMember.objects.create(entrant=cw1, competitor=cls.w1, slot=1)

        cls.final_m_id = final_m.id

    def _auth(self, user):
        token, _ = create_access_token(user)
        return {"HTTP_AUTHORIZATION": f"Bearer {token}"}

    def test_permissions_and_cross_competition_isolation(self):
        b_url = "/v1/competitions/organiser/competitions/brookside-handicap/2026/export/"
        c_url = "/v1/competitions/organiser/competitions/summer-club-champs/2026/export/"

        self.assertEqual(self.client.get(b_url).status_code, 401)
        self.assertEqual(
            self.client.get(b_url, **self._auth(self.player_user)).status_code, 403
        )
        # Cross-competition organiser isolation
        self.assertEqual(
            self.client.get(b_url, **self._auth(self.champ_org)).status_code, 403
        )
        self.assertEqual(
            self.client.get(c_url, **self._auth(self.brookside_org)).status_code, 403
        )
        # Authorized organisers & staff allowed (even on draft Brookside)
        self.assertEqual(
            self.client.get(b_url, **self._auth(self.brookside_org)).status_code, 200
        )
        self.assertEqual(
            self.client.get(c_url, **self._auth(self.champ_org)).status_code, 200
        )
        self.assertEqual(
            self.client.get(b_url, **self._auth(self.staff_user)).status_code, 200
        )
        self.assertEqual(
            self.client.get(c_url, **self._auth(self.staff_user)).status_code, 200
        )

    def test_brookside_workbook_tabs_handicaps_formulas_and_safety(self):
        url = "/v1/competitions/organiser/competitions/brookside-handicap/2026/export/"
        resp = self.client.get(url, **self._auth(self.brookside_org))
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(
            resp["Content-Disposition"],
            'attachment; filename="Brookside-2026.xlsx"',
        )
        wb = load_workbook(io.BytesIO(resp.content), data_only=False)

        self.assertEqual(
            wb.sheetnames,
            [
                "Overview",
                "Finals Day",
                "Men's Singles",
                "Women's Singles",
                "Mixed Doubles",
                "Men's Singles Plate",
                "Brookside Ratings",
                "Handicap Rules",
            ],
        )

        # Overview links and formula-injection safety
        ov = wb["Overview"]
        self.assertEqual(ov["A2"].value, "HIGHGATE CLTC  ·  Brookside 2026")
        self.assertEqual(ov["A5"].data_type, "s")
        self.assertEqual(ov["A5"].value, "=1+1 safe note check")

        hyperlinks = [
            ov.cell(row=r, column=1).hyperlink.target
            for r in range(1, ov.max_row + 1)
            if ov.cell(row=r, column=1).hyperlink
        ]
        self.assertIn("#'Men''s Singles'!A1", hyperlinks)
        self.assertIn("#'Mixed Doubles'!A1", hyperlinks)

        # Finals Day tab has scheduled Final
        fd = wb["Finals Day"]
        fd_values = [
            cell.value
            for row in fd.iter_rows()
            for cell in row
            if cell.value is not None
        ]
        self.assertIn("Main 1", fd_values)
        self.assertIn("14:00", fd_values)

        # Men's Singles tab: anonymization, Table 1 handicap (C vs G -> diff 4: -15/+15), winner fill, formula-safe note
        ms = wb["Men's Singles"]
        ms_cells = [cell for row in ms.iter_rows() for cell in row if cell.value is not None]
        ms_vals = [str(c.value) for c in ms_cells]
        self.assertTrue(any("Former Member" in v for v in ms_vals))
        self.assertFalse(any("Secret Former" in v for v in ms_vals))
        self.assertTrue(any("C srv -15/+15" in v for v in ms_vals))
        self.assertTrue(any("6-4, 6-3" in v for v in ms_vals))
        self.assertTrue(any("6-2 (Ret.)" in v for v in ms_vals))
        sum_note_cells = [c for c in ms_cells if "=SUM(1,2)" in str(c.value)]
        self.assertTrue(sum_note_cells)
        self.assertEqual(sum_note_cells[0].data_type, "s")

        # Plate tab renders pending feeder label without leaking anonymized surname
        mp = wb["Men's Singles Plate"]
        mp_vals = [str(c.value) for row in mp.iter_rows() for c in row if c.value is not None]
        self.assertTrue(any("Ben Beta or Former Member" in v for v in mp_vals))

        # Women's Singles uses Table 2 (B vs F -> -15/+15, -15/+15)
        ws_sheet = wb["Women's Singles"]
        ws_vals = [str(c.value) for row in ws_sheet.iter_rows() for c in row if c.value is not None]
        self.assertTrue(any("Table 2 (W)" in v for v in ws_vals))

        # Mixed Doubles uses standalone D vs H directly in Table 1 (never Table 3!)
        mx_sheet = wb["Mixed Doubles"]
        mx_vals = [str(c.value) for row in mx_sheet.iter_rows() for c in row if c.value is not None]
        self.assertTrue(any("Table 1 (M/X)" in v for v in mx_vals))
        self.assertTrue(any("D srv -15/+15" in v for v in mx_vals))
        self.assertTrue(any("W/O" in v for v in mx_vals))

        # Brookside Ratings has live COUNTIF (escaping A~*) / SUM formulas & safe notes
        rt = wb["Brookside Ratings"]
        rt_formulas = [str(c.value) for row in rt.iter_rows() for c in row if isinstance(c.value, str) and c.value.startswith("=")]
        self.assertTrue(any("COUNTIF(" in f for f in rt_formulas))
        self.assertTrue(any('"A~*"' in f for f in rt_formulas))
        self.assertTrue(any("SUM(" in f for f in rt_formulas))
        bad_note_cells = [
            c for row in rt.iter_rows() for c in row
            if c.value == '=HYPERLINK("bad")'
        ]
        self.assertTrue(bad_note_cells)
        self.assertEqual(bad_note_cells[0].data_type, "s")

        # Handicap Rules has interactive INDEX/MATCH formulas escaping * + 13x13 matrices with A* & -40
        hr = wb["Handicap Rules"]
        hr_formulas = [
            str(c.value)
            for row in hr.iter_rows()
            for c in row
            if isinstance(c.value, str) and c.value.startswith("=IFERROR(INDEX(")
        ]
        self.assertEqual(len(hr_formulas), 3)
        self.assertTrue(all('SUBSTITUTE(' in f and '"*","~*"' in f for f in hr_formulas))
        hr_vals = [str(c.value) for row in hr.iter_rows() for c in row if c.value is not None]
        self.assertTrue(any("DO NOT USE FOR MIXED DOUBLES" in v for v in hr_vals))
        self.assertIn("A*", hr_vals)
        self.assertTrue(any("-40/+30" in v for v in hr_vals))

    def test_championship_workbook_seedings_rules_and_zero_match_draws(self):
        url = "/v1/competitions/organiser/competitions/summer-club-champs/2026/export/"
        resp = self.client.get(url, **self._auth(self.champ_org))
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(
            resp["Content-Disposition"],
            'attachment; filename="Summer-Championships-2026.xlsx"',
        )
        wb = load_workbook(io.BytesIO(resp.content), data_only=False)
        self.assertEqual(
            wb.sheetnames,
            [
                "Overview",
                "Men's Singles",
                "Women's Singles",
                "Men's Singles Plate",
                "Seedings",
                "Rules & Format",
            ],
        )

        # Seeded bracket shows [#1] badge
        ms = wb["Men's Singles"]
        ms_vals = [str(c.value) for row in ms.iter_rows() for c in row if c.value is not None]
        self.assertTrue(any("[#1] Adam Alpha" in v for v in ms_vals))

        # Seedings tab shows Champion & Runner-Up stage
        sd = wb["Seedings"]
        sd_vals = [str(c.value) for row in sd.iter_rows() for c in row if c.value is not None]
        self.assertIn("Champion", sd_vals)
        self.assertIn("Runner-Up", sd_vals)

        # 0-match Roll of Honour & pre-draw tabs render cleanly
        mp = wb["Men's Singles Plate"]
        mp_vals = [str(c.value) for row in mp.iter_rows() for c in row if c.value is not None]
        self.assertTrue(any("Roll of Honour Archive" in v for v in mp_vals))

        ws_sheet = wb["Women's Singles"]
        ws_vals = [str(c.value) for row in ws_sheet.iter_rows() for c in row if c.value is not None]
        self.assertTrue(any("Registered Entrants" in v for v in ws_vals))

        # Rules & Format tab renders edition rules_config
        rf = wb["Rules & Format"]
        rf_vals = [str(c.value) for row in rf.iter_rows() for c in row if c.value is not None]
        self.assertTrue(any("10-point Championship Match Tie-Break" in v for v in rf_vals))
        self.assertTrue(any("Artificial clay" in v for v in rf_vals))

    def test_real_historical_import_bundles_export_cleanly(self):
        base = Path(settings.BASE_DIR) if hasattr(settings, "BASE_DIR") else Path(__file__).resolve().parents[2]
        bundle_paths = [
            base / "data/imports/competitions/brookside-2026.json",
            base / "data/imports/competitions/summer-2026.json",
            base / "data/imports/competitions/championships-2019.json",
            base / "data/imports/competitions_summer_2022/championships-2022.json",
        ]
        provider = CanonicalJSONProvider()
        for path in bundle_paths:
            if not path.exists():
                continue
            payload = provider.load(path)
            result = run_import(payload, provider_name="json", source_ref=path.name)
            edition = CompetitionEdition.objects.get(pk=result.edition_id)
            # Ensure export works cleanly through the HTTP endpoint
            url = (
                f"/v1/competitions/organiser/competitions/"
                f"{edition.competition.slug}/{edition.year}/export/"
            )
            resp = self.client.get(url, **self._auth(self.staff_user))
            self.assertEqual(resp.status_code, 200, msg=f"Failed exporting {path.name}")
            wb = load_workbook(io.BytesIO(resp.content), data_only=False)
            self.assertIn("Overview", wb.sheetnames, msg=f"Missing Overview in {path.name}")
