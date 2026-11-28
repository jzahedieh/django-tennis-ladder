from io import StringIO
import json
from pathlib import Path
import tempfile

from django.core.management import call_command
from django.test import TestCase
import openpyxl

from competitions.importers.pipeline import run_import
from competitions.importers.providers import (
    CanonicalJSONProvider,
    GoogleSheetsGridProvider,
    LTATournamentSoftwareProvider,
    get_provider,
)
from competitions.importers.scores import parse_tennis_score
from competitions.models import (
    Competition,
    CompetitionEdition,
    Competitor,
    CompetitorAlias,
    Draw,
    DrawEntrant,
    DrawEntrantMember,
    EditionRating,
    ImportRun,
    Round,
    TournamentMatch,
    UnresolvedIdentity,
)
from ladder.models import Player as LadderPlayer


class ScoreParserTests(TestCase):
    def test_real_club_score_formats(self):
        cases = [
            ("6-0/6-1", "a", "completed", [(6, 0, None), (6, 1, None)]),
            ("6/3 6/1", "a", "completed", [(6, 3, None), (6, 1, None)]),
            ("Score:6:2, 7:5", "a", "completed", [(6, 2, None), (7, 5, None)]),
            ("Score:3-6;7-5;2-0", "a", "completed", [(3, 6, None), (7, 5, None), (2, 0, None)]),
            ("Score 6-3/6-3", "a", "completed", [(6, 3, None), (6, 3, None)]),
            ("Score: 6-4 /7-6", "a", "completed", [(6, 4, None), (7, 6, None)]),
            ("Score: 6-4 2-6 2-0", "a", "completed", [(6, 4, None), (2, 6, None), (2, 0, None)]),
            ("Score: 6-2 6-7 4-2", "a", "completed", [(6, 2, None), (6, 7, None), (4, 2, None)]),
            ("Score:7-6 4-6 5-7", "b", "completed", [(7, 6, None), (4, 6, None), (5, 7, None)]),
            ("2-6/7-5/9-7", "a", "completed", [(2, 6, None), (7, 5, None), (9, 7, None)]),
            ("7-6(4) 6-3", "a", "completed", [(7, 6, 4), (6, 3, None)]),
            ("Score: 6-0 Rt", "a", "retired", [(6, 0, None)]),
            ("Score: 6-2/ret", "b", "retired", [(6, 2, None)]),
            ("Walkover", "a", "walkover", []),
            ("Score: walkover", "b", "walkover", []),
            ("W/O", "a", "walkover", []),
            ("Default", "a", "default", []),
        ]
        for raw, winner_side, expected_outcome, expected_sets in cases:
            res = parse_tennis_score(raw, winner_side=winner_side)
            self.assertEqual(res.outcome_type, expected_outcome, f"Failed outcome for {raw!r}")
            actual_tuples = [(s["a"], s["b"], s["tb"]) for s in res.sets]
            self.assertEqual(actual_tuples, expected_sets, f"Failed sets for {raw!r}")
            self.assertEqual(res.warnings, [], f"Unexpected warnings for {raw!r}: {res.warnings}")

    def test_perspective_normalization_and_contradiction_warnings(self):
        # Winner is side B, score given winner-first ('6-3 6-4') -> flips to entrant_a perspective
        flipped = parse_tennis_score("Score: 6-3 6-4", winner_side="b")
        self.assertEqual(flipped.sets, [{"a": 3, "b": 6, "tb": None}, {"a": 4, "b": 6, "tb": None}])
        self.assertEqual(flipped.warnings, [])

        # Winner is side B, score already entrant_a perspective ('6-4,1-6,1-6') -> preserved
        kept = parse_tennis_score("6-4,1-6,1-6", winner_side="b")
        self.assertEqual(
            kept.sets,
            [
                {"a": 6, "b": 4, "tb": None},
                {"a": 1, "b": 6, "tb": None},
                {"a": 1, "b": 6, "tb": None},
            ],
        )
        self.assertEqual(kept.warnings, [])

        # Contradictory: winner_side == 'a' but score has B winning 2 sets to 0 -> warning
        contra = parse_tennis_score("2-6 3-6", winner_side="a")
        self.assertEqual(len(contra.warnings), 1)
        self.assertIn("contradicting", contra.warnings[0].lower())

        # Ambiguous tied sets -> warning
        ambig = parse_tennis_score("6-4 4-6", winner_side="a")
        self.assertEqual(len(ambig.warnings), 1)
        self.assertIn("ambiguous", ambig.warnings[0].lower())

        # Empty 'Score:' with winner -> warning
        empty_w = parse_tennis_score("Score:", winner_side="a")
        self.assertEqual(empty_w.outcome_type, "completed")
        self.assertEqual(len(empty_w.warnings), 1)


class ImporterPipelineAndProvidersTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        call_command("seed_brookside_rulesets")
        cls.ladder_paul = LadderPlayer.objects.create(
            first_name="Paul", last_name="Guenault"
        )
        cls.ladder_robert = LadderPlayer.objects.create(
            first_name="Robert", last_name="Morton"
        )
        cls.comp_james = Competitor.objects.create(
            first_name="James", last_name="Mallinder"
        )
        CompetitorAlias.objects.create(
            competitor=cls.comp_james,
            raw_name="James Mallinder",
            source=CompetitorAlias.Source.MANUAL,
            external_id="LTA-999",
        )

    def _sample_canonical_dict(self) -> dict:
        return {
            "competition": {
                "slug": "brookside-handicap",
                "name": "Brookside Handicap",
                "competition_type": "handicap",
            },
            "edition": {
                "year": 2026,
                "name": "Brookside Handicap 2026",
                "status": "completed",
                "is_public": True,
                "handicap_ruleset_year": 2026,
            },
            "draw": {
                "slug": "mens-singles",
                "name": "Men's Singles",
                "gender_category": "men",
                "is_doubles": False,
                "draw_format": "knockout",
                "draw_size": 4,
                "entrants": [
                    {"key": "p1", "members": ["Paul Guénault"], "seed": 1},
                    {"key": "p2", "members": ["Rob Morton"]},
                    {"key": "p3", "members": ["Jim Mallinder"]},
                    {"key": "p4", "members": ["Ext Alias Match"], "external_ids": ["LTA-999"]},
                ],
                "rounds": [
                    {"round_number": 1, "name": "Semifinals", "deadline_date": "2026-05-16"},
                    {"round_number": 2, "name": "Final", "deadline_date": "2026-05-17"},
                ],
                "matches": [
                    {
                        "source_key": "r1-m1",
                        "round_number": 1,
                        "position_in_round": 1,
                        "entrant_a_key": "p1",
                        "entrant_b_key": "p2",
                        "winner_key": "p1",
                        "raw_score": "6-4 2-6 2-0",
                    },
                    {
                        "source_key": "r1-m2",
                        "round_number": 1,
                        "position_in_round": 2,
                        "entrant_a_key": "p3",
                        "entrant_b_key": "p4",
                        "winner_key": "p3",
                        "raw_score": "6-0/6-1",
                    },
                    # Deliberate bracket anomaly: R1-m2 winner is p3, but p4 plays in the Final!
                    {
                        "source_key": "r2-m1",
                        "round_number": 2,
                        "position_in_round": 1,
                        "entrant_a_key": "p1",
                        "entrant_b_key": "p4",
                        "winner_key": "p4",
                        "source_match_a_key": "r1-m1",
                        "source_match_b_key": "r1-m2",
                        "raw_score": "6-3 6-4",
                    },
                ],
            },
        }

    def test_dry_run_rolls_back_db_completely(self):
        provider = CanonicalJSONProvider()
        canonical = provider.load(self._sample_canonical_dict())

        before_counts = {
            "comp": Competition.objects.count(),
            "ed": CompetitionEdition.objects.count(),
            "draw": Draw.objects.count(),
            "ent": DrawEntrant.objects.count(),
            "match": TournamentMatch.objects.count(),
            "run": ImportRun.objects.count(),
            "unres": UnresolvedIdentity.objects.count(),
            "competitors": Competitor.objects.count(),
        }

        res = run_import(
            canonical, provider_name="json", source_ref="mem://sample", dry_run=True
        )
        self.assertTrue(res.dry_run)
        self.assertIsNone(res.import_run_id)
        self.assertEqual(res.stats["draws_created"], 1)
        self.assertEqual(res.stats["matches_created"], 3)
        self.assertTrue(any("Bracket anomaly" in w for w in res.warnings))
        self.assertEqual(len(res.unresolved_identities), 2)

        # DB is 100% untouched after rollback
        self.assertEqual(Competition.objects.count(), before_counts["comp"])
        self.assertEqual(CompetitionEdition.objects.count(), before_counts["ed"])
        self.assertEqual(Draw.objects.count(), before_counts["draw"])
        self.assertEqual(DrawEntrant.objects.count(), before_counts["ent"])
        self.assertEqual(TournamentMatch.objects.count(), before_counts["match"])
        self.assertEqual(ImportRun.objects.count(), before_counts["run"])
        self.assertEqual(UnresolvedIdentity.objects.count(), before_counts["unres"])
        self.assertEqual(Competitor.objects.count(), before_counts["competitors"])

    def test_live_import_idempotency_identity_resolution_and_bracket_anomaly(self):
        provider = CanonicalJSONProvider()
        canonical = provider.load(self._sample_canonical_dict())

        res1 = run_import(
            canonical, provider_name="json", source_ref="mem://sample", dry_run=False
        )
        self.assertIsNotNone(res1.import_run_id)
        self.assertEqual(res1.stats["draws_created"], 1)
        self.assertEqual(res1.stats["entrants_created"], 4)
        self.assertEqual(res1.stats["matches_created"], 3)
        self.assertEqual(res1.stats["auto_linked_from_ladder"], 1)
        self.assertEqual(res1.stats["resolved_by_external_id"], 1)
        self.assertEqual(res1.stats["unresolved_identities"], 2)

        # Diacritic normalization auto-linked 'Paul Guénault' -> ladder 'Paul Guenault'
        paul_comp = Competitor.objects.get(ladder_player=self.ladder_paul)
        p1_member = DrawEntrantMember.objects.get(entrant__source_key="p1")
        self.assertEqual(p1_member.competitor_id, paul_comp.id)

        # external_id LTA-999 resolved directly to James Mallinder
        p4_member = DrawEntrantMember.objects.get(entrant__source_key="p4")
        self.assertEqual(p4_member.competitor_id, self.comp_james.id)

        # Near-matches ('Rob Morton', 'Jim Mallinder') NEVER silently merged -> UnresolvedIdentity
        p2_member = DrawEntrantMember.objects.get(entrant__source_key="p2")
        p3_member = DrawEntrantMember.objects.get(entrant__source_key="p3")
        self.assertIsNone(p2_member.competitor_id)
        self.assertIsNone(p3_member.competitor_id)

        unres_rob = UnresolvedIdentity.objects.get(raw_name="Rob Morton")
        self.assertEqual(unres_rob.suggested_candidates_json[0]["name"], "Robert Morton")
        self.assertIn("nickname_match", unres_rob.suggested_candidates_json[0]["reasons"])

        unres_jim = UnresolvedIdentity.objects.get(raw_name="Jim Mallinder")
        self.assertEqual(unres_jim.suggested_candidates_json[0]["name"], "James Mallinder")
        self.assertIn("nickname_match", unres_jim.suggested_candidates_json[0]["reasons"])

        # Bracket anomaly logged in ImportRun.warnings_json
        run_obj = ImportRun.objects.get(pk=res1.import_run_id)
        self.assertTrue(any("Bracket anomaly" in w for w in run_obj.warnings_json))

        # Final match score flipped from winner-first ('6-3 6-4' for entrant_b) -> entrant_a perspective
        final_m = TournamentMatch.objects.get(source_key="r2-m1")
        self.assertEqual(
            final_m.sets_json,
            [{"a": 3, "b": 6, "tb": None}, {"a": 4, "b": 6, "tb": None}],
        )

        # Re-running the exact same import is 100% idempotent (no duplicate draws/entrants/rounds/matches)
        res2 = run_import(
            canonical, provider_name="json", source_ref="mem://sample", dry_run=False
        )
        self.assertEqual(res2.stats["draws_created"], 0)
        self.assertEqual(res2.stats["draws_updated"], 1)
        self.assertEqual(res2.stats["entrants_created"], 0)
        self.assertEqual(res2.stats["entrants_updated"], 4)
        self.assertEqual(res2.stats["rounds_created"], 0)
        self.assertEqual(res2.stats["matches_created"], 0)
        self.assertEqual(res2.stats["matches_updated"], 3)
        self.assertEqual(Draw.objects.count(), 1)
        self.assertEqual(DrawEntrant.objects.count(), 4)
        self.assertEqual(Round.objects.count(), 2)
        self.assertEqual(TournamentMatch.objects.count(), 3)

    def test_roll_of_honour_only_draw_imports_and_renders_with_zero_matches(self):
        payload = {
            "competition": {
                "slug": "summer-club-champs",
                "name": "Summer Club Championships",
                "competition_type": "championship",
            },
            "edition": {
                "year": 2019,
                "name": "Summer Club Championships 2019",
                "status": "archived",
                "is_public": True,
            },
            "draw": {
                "slug": "mens-singles",
                "name": "Men's Singles",
                "gender_category": "men",
                "is_doubles": False,
                "champion_key": "champ",
                "runner_up_key": "ru",
                "entrants": [
                    {"key": "champ", "members": ["Paul Guénault"]},
                    {"key": "ru", "members": ["James Mallinder"]},
                ],
                "rounds": [],
                "matches": [],
            },
        }
        canonical = CanonicalJSONProvider().load(payload)
        run_import(canonical, provider_name="json", source_ref="mem://roh")

        draw = Draw.objects.get(edition__year=2019, slug="mens-singles")
        self.assertEqual(draw.matches.count(), 0)
        self.assertIsNotNone(draw.champion_entrant)
        self.assertIsNotNone(draw.runner_up_entrant)

        resp = self.client.get("/v1/competitions/summer-club-champs/2019/")
        self.assertEqual(resp.status_code, 200)
        data = resp.json()
        self.assertEqual(len(data["roll_of_honour"]), 1)
        self.assertEqual(
            data["roll_of_honour"][0]["champion"]["display_label"], "Paul G."
        )
        self.assertEqual(
            data["roll_of_honour"][0]["runner_up"]["display_label"], "James M."
        )

        graph_resp = self.client.get(
            "/v1/competitions/summer-club-champs/2019/draws/mens-singles/"
        )
        self.assertEqual(graph_resp.status_code, 200)
        self.assertEqual(graph_resp.json()["matches"], [])
        self.assertEqual(graph_resp.json()["rounds"], [])

    def test_gsheets_provider_parses_realistic_brookside_xlsx_and_rankings(self):
        with tempfile.TemporaryDirectory() as tmp:
            bracket_path = Path(tmp) / "5. Mixed Doubles.xlsx"
            wb = openpyxl.Workbook()
            ws_teams = wb.active
            ws_teams.title = "Teams"
            ws_teams["A1"] = "Rank"

            ws = wb.create_sheet("Bracket - 4")
            # Row 1 headers (including Brookside's 'Quaterfinals' typo style + dates)
            ws["A1"] = "Semifinals\n16th May"
            ws["D1"] = "Finals \n17th May"
            ws["F1"] = "Semifinals\n16th May"

            # Left SF: checkbox col A, name col B, split two-row 'Score:'
            ws["A2"] = True
            ws["B2"] = " Paul Guénault &  Alice Smith "
            ws["A3"] = False
            ws["B3"] = " bye"
            ws["B4"] = "Score:"
            ws["B5"] = ""  # blank after bye

            # Stray club note in empty cell that MUST be ignored
            ws["B8"] = "Playing 5 May"
            ws["E3"] = "td"

            # Right SF: name col F, checkbox col G, split two-row score
            ws["F2"] = " James Mallinder & Kate Jones"
            ws["G2"] = False
            ws["F3"] = " Rob Morton & Sue Brown"
            ws["G3"] = True
            ws["F4"] = "Score:"
            ws["F5"] = "6:2, 7:5"

            # Center Finals: asymmetric checkboxes (left C6, right E7) + Champion/Score box
            ws["C2"] = "Champion"
            ws["C3"] = "Paul Guénault & Alice Smith"
            ws["C4"] = "Score"
            ws["C5"] = "3-6;7-5;9-7"

            ws["C6"] = True
            ws["D6"] = " Paul Guénault &  Alice Smith"
            ws["D7"] = " Rob Morton & Sue Brown"
            ws["E7"] = False

            wb.save(bracket_path)

            # Companion Rankings .xlsx
            rankings_path = Path(tmp) / "6. Rankings - 2026.xlsx"
            rwb = openpyxl.Workbook()
            rws = rwb.active
            rws.title = "Sheet1"
            rws["A1"] = "Men Rankings"
            rws["D1"] = "Women Rankings"
            rws["G1"] = "Mixed Rankings"
            rws["A2"] = "Paul Guénault"
            rws["B2"] = "C "
            rws["A3"] = "James Mallinder"
            rws["B3"] = "G"
            rws["G2"] = "Paul Guénault &  James Mallinder"
            rws["H2"] = "D"
            rwb.save(rankings_path)

            provider = GoogleSheetsGridProvider()
            canonical = provider.load(
                bracket_path,
                year=2026,
                rankings_file=rankings_path,
            )
            self.assertEqual(len(canonical.ratings), 3)
            self.assertEqual(len(canonical.draws), 1)
            d = canonical.draws[0]
            self.assertEqual(d.gender_category, "mixed")
            self.assertTrue(d.is_doubles)
            self.assertEqual(len(d.rounds), 2)
            self.assertEqual(len(d.matches), 3)
            self.assertEqual(d.rounds[0].deadline_date.isoformat(), "2026-05-16")
            self.assertEqual(d.rounds[1].deadline_date.isoformat(), "2026-05-17")

            result = run_import(canonical, provider_name="gsheets", source_ref=str(bracket_path))
            self.assertEqual(result.stats["matches_created"], 3)
            self.assertEqual(result.stats["ratings_upserted"], 3)

            # Verify split score '6:2, 7:5' normalized for winner B -> 2-6, 5-7
            sf_right = TournamentMatch.objects.get(source_key="r1-m2")
            self.assertEqual(
                sf_right.sets_json,
                [{"a": 2, "b": 6, "tb": None}, {"a": 5, "b": 7, "tb": None}],
            )
            # Verify Finals summary score '3-6;7-5;9-7' parsed cleanly
            final_m = TournamentMatch.objects.get(source_key="r2-m1")
            self.assertEqual(
                final_m.sets_json,
                [
                    {"a": 3, "b": 6, "tb": None},
                    {"a": 7, "b": 5, "tb": None},
                    {"a": 9, "b": 7, "tb": None},
                ],
            )
            # Verify bye match outcome
            sf_left = TournamentMatch.objects.get(source_key="r1-m1")
            self.assertEqual(sf_left.outcome_type, TournamentMatch.OutcomeType.BYE)

            # Verify 2D JSON matrix input also works
            json_matrix_path = Path(tmp) / "matrix.json"
            grid_2d = [
                [ws.cell(r, c).value for c in range(1, ws.max_column + 1)]
                for r in range(1, ws.max_row + 1)
            ]
            json_matrix_path.write_text(
                json.dumps({"sheets": {"Bracket - 4": grid_2d}}), encoding="utf-8"
            )
            from_json_matrix = provider.load(json_matrix_path, year=2026, draw_name="Mixed Doubles")
            self.assertEqual(len(from_json_matrix.draws[0].matches), 3)

    def test_management_commands_and_lta_placeholder(self):
        # export_import_schema outputs valid JSON Schema + example
        out = StringIO()
        call_command("export_import_schema", stdout=out)
        exported = json.loads(out.getvalue())
        self.assertIn("schema", exported)
        self.assertIn("example", exported)
        self.assertIn("properties", exported["schema"])

        # import_competition_draw CLI works in dry-run and live mode
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "draw.json"
            p.write_text(json.dumps(self._sample_canonical_dict()), encoding="utf-8")

            dry_out = StringIO()
            call_command(
                "import_competition_draw",
                provider="json",
                file_path=str(p),
                dry_run=True,
                stdout=dry_out,
            )
            self.assertIn("DRY-RUN", dry_out.getvalue())
            self.assertEqual(Draw.objects.count(), 0)

            live_out = StringIO()
            call_command(
                "import_competition_draw",
                provider="json",
                file_path=str(p),
                stdout=live_out,
            )
            self.assertIn("ImportRun #", live_out.getvalue())
            self.assertEqual(Draw.objects.count(), 1)

        # LTA provider is registered and raises NotImplementedError cleanly
        lta = get_provider("lta")
        self.assertIsInstance(lta, LTATournamentSoftwareProvider)
        with self.assertRaises(NotImplementedError):
            lta.load("dummy.html")
