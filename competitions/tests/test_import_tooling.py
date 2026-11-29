from io import StringIO
import json
from pathlib import Path
import tempfile

from django.contrib.auth.models import User
from django.core.management import call_command
from django.test import TestCase, override_settings
import openpyxl

from api.auth import create_access_token
from competitions.importers.pipeline import run_import
from competitions.importers.providers import CanonicalJSONProvider
from competitions.importers.rankings_xlsx import parse_rankings_xlsx
from competitions.importers.scores import parse_tennis_score
from competitions.models import (
    Competition,
    CompetitionEdition,
    Competitor,
    Draw,
    DrawEntrant,
    DrawEntrantMember,
    EditionRating,
    HandicapRuleSet,
    TournamentMatch,
)
from competitions.services.identities import (
    IdentitiesManifestIn,
    apply_identities_manifest,
)
from ladder.models import Player as LadderPlayer


class ImportToolingAndAdminApiTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        call_command("seed_brookside_rulesets")
        cls.regular_user = User.objects.create_user(
            username="member@example.com",
            email="member@example.com",
            password="Password123!",
            is_staff=False,
        )
        cls.staff_user = User.objects.create_user(
            username="staff@example.com",
            email="staff@example.com",
            password="Password123!",
            is_staff=True,
        )
        cls.lp_maddie = LadderPlayer.objects.create(
            first_name="Madeleine", last_name="Maine", user=cls.regular_user
        )
        cls.lp_paul = LadderPlayer.objects.create(
            first_name="Paul", last_name="Guenault"
        )
        cls.lp_antonio = LadderPlayer.objects.create(
            first_name="Antonio", last_name="Agresta"
        )
        cls.lp_sarah = LadderPlayer.objects.create(
            first_name="Sarah", last_name="Burke"
        )

    def test_bracketed_match_tiebreak_score_parsing(self):
        parsed = parse_tennis_score("Score: 3-6, 7-5, [10-7]", winner_side="a")
        self.assertEqual(parsed.outcome_type, TournamentMatch.OutcomeType.COMPLETED)
        self.assertEqual(parsed.warnings, [])
        self.assertEqual(
            parsed.sets,
            [
                {"a": 3, "b": 6, "tb": None},
                {"a": 7, "b": 5, "tb": None},
                {"a": 10, "b": 7, "tb": None},
            ],
        )

        flipped = parse_tennis_score("6-3, 5-7, [10-4]", winner_side="b")
        self.assertEqual(flipped.warnings, [])
        self.assertEqual(
            flipped.sets,
            [
                {"a": 3, "b": 6, "tb": None},
                {"a": 7, "b": 5, "tb": None},
                {"a": 4, "b": 10, "tb": None},
            ],
        )

    def test_real_world_club_score_formats(self):
        cases = [
            ("4-2 (Retired)", "b", TournamentMatch.OutcomeType.RETIRED, [{"a": 4, "b": 2, "tb": None}]),
            ("7-5 5-0 (ret.)", "b", TournamentMatch.OutcomeType.RETIRED, [{"a": 7, "b": 5, "tb": None}, {"a": 5, "b": 0, "tb": None}]),
            ("2-6/0-5 conceded", "a", TournamentMatch.OutcomeType.RETIRED, [{"a": 2, "b": 6, "tb": None}, {"a": 0, "b": 5, "tb": None}]),
            ("6-4 - 3-0 Ret", "b", TournamentMatch.OutcomeType.RETIRED, [{"a": 6, "b": 4, "tb": None}, {"a": 3, "b": 0, "tb": None}]),
            ("6-3 / Withdrawn", "a", TournamentMatch.OutcomeType.RETIRED, [{"a": 6, "b": 3, "tb": None}]),
            ("Injured during the play, withdraw", "a", TournamentMatch.OutcomeType.RETIRED, []),
            ("4-6 6-1 7-6 (7-5)", "a", TournamentMatch.OutcomeType.COMPLETED, [{"a": 4, "b": 6, "tb": None}, {"a": 6, "b": 1, "tb": None}, {"a": 7, "b": 6, "tb": 5}]),
            ("6-0 7-6 (5)", "b", TournamentMatch.OutcomeType.COMPLETED, [{"a": 0, "b": 6, "tb": None}, {"a": 6, "b": 7, "tb": 5}]),
            ("5-7 6-4 (10-6)", "a", TournamentMatch.OutcomeType.COMPLETED, [{"a": 5, "b": 7, "tb": None}, {"a": 6, "b": 4, "tb": None}, {"a": 10, "b": 6, "tb": None}]),
            ("6-1, 6,0", "a", TournamentMatch.OutcomeType.COMPLETED, [{"a": 6, "b": 1, "tb": None}, {"a": 6, "b": 0, "tb": None}]),
            ("6 1 6 1", "a", TournamentMatch.OutcomeType.COMPLETED, [{"a": 6, "b": 1, "tb": None}, {"a": 6, "b": 1, "tb": None}]),
        ]
        for raw, winner_side, expected_outcome, expected_sets in cases:
            with self.subTest(raw=raw):
                parsed = parse_tennis_score(raw, winner_side=winner_side)
                self.assertEqual(parsed.warnings, [])
                self.assertEqual(parsed.outcome_type, expected_outcome)
                self.assertEqual(parsed.sets, expected_sets)

    def test_reset_competitions_guards_and_preserves_ladder_and_rulesets(self):
        call_command("seed_competitions_dev", force=True, stdout=StringIO())
        self.assertGreater(Competition.objects.count(), 0)
        self.assertGreater(HandicapRuleSet.objects.count(), 0)
        ladder_count_before = LadderPlayer.objects.count()

        # 1. DEBUG=False without --force skips
        with override_settings(DEBUG=False):
            out = StringIO()
            call_command("reset_competitions", confirm=True, stdout=out)
            self.assertIn("Refusing to run reset_competitions", out.getvalue())
            self.assertGreater(Competition.objects.count(), 0)

        # 2. Without --confirm does not delete
        out_preview = StringIO()
        call_command("reset_competitions", force=True, stdout=out_preview)
        self.assertIn("Dry preview", out_preview.getvalue())
        self.assertGreater(Competition.objects.count(), 0)

        # 3. With --force --confirm clears competitions_* while preserving rulesets & ladder
        call_command("reset_competitions", force=True, confirm=True, stdout=StringIO())
        self.assertEqual(Competition.objects.count(), 0)
        self.assertEqual(CompetitionEdition.objects.count(), 0)
        self.assertEqual(Draw.objects.count(), 0)
        self.assertEqual(TournamentMatch.objects.count(), 0)
        self.assertEqual(Competitor.objects.count(), 0)
        self.assertGreater(HandicapRuleSet.objects.count(), 0)
        self.assertEqual(LadderPlayer.objects.count(), ladder_count_before)

    def test_rankings_xlsx_parser_supports_2025_and_2026_layouts(self):
        with tempfile.TemporaryDirectory() as tmp:
            # 2026 layout: 3-column blocks with spacer columns & trailing spaces
            wb26 = openpyxl.Workbook()
            ws26 = wb26.active
            ws26.append(["Men Rankings", None, None, "Women Rankings", None, None, "Mixed Rankings", None])
            ws26.append(["Paul Guenault ", "B ", None, "Sarah Burke", "D", None, "Paul Guenault &  Sarah Burke ", "C"])
            ws26.append(["Antonio Agresta", "A", None, None, None, None, None, None])
            p26 = Path(tmp) / "rankings_2026.xlsx"
            wb26.save(p26)

            res26 = parse_rankings_xlsx(p26)
            self.assertEqual(res26.counts, {"men": 2, "women": 1, "mixed": 1})
            self.assertEqual(res26.warnings, [])
            self.assertEqual(
                res26.ratings[0],
                {"category": "men", "grade": "B", "members": ["Paul Guenault"]},
            )
            self.assertEqual(
                res26.ratings[2],
                {
                    "category": "mixed",
                    "grade": "C",
                    "members": ["Paul Guenault", "Sarah Burke"],
                },
            )

            # 2025 layout: row 2 header + Instructions column
            wb25 = openpyxl.Workbook()
            ws25 = wb25.active
            ws25.append([None] * 8)
            ws25.append(["Men", None, "Women", None, "Mixed", None, "Instructions", None])
            ws25.append(["Antonio Agresta", "A", "Madeleine Maine", "D", "Antonio Agresta & Madeleine Maine", "B", "At 6-6, next game wins.", None])
            p25 = Path(tmp) / "ratings_2025.xlsx"
            wb25.save(p25)

            res25 = parse_rankings_xlsx(p25)
            self.assertEqual(res25.counts, {"men": 1, "women": 1, "mixed": 1})
            self.assertEqual(res25.warnings, [])

    def test_pipeline_auto_hydrates_effective_grades_and_notes(self):
        comp_non_ladder = Competitor.objects.create(first_name="Dee", last_name="Ryder")
        payload = {
            "competition": {
                "slug": "brookside-handicap",
                "name": "Brookside Handicap",
                "competition_type": "handicap",
                "accent_color": "#8f3a24",
            },
            "edition": {
                "year": 2025,
                "name": "Brookside Handicap 2025",
                "status": "completed",
                "is_public": True,
                "handicap_ruleset_year": 2026,
                "notes": "Played as the handicapped Plate of Summer 2025 due to Brookside renovation.",
            },
            "ratings": [
                {"category": "men", "grade": "B", "members": ["Paul Guenault"]},
                {"category": "men", "grade": "A", "members": ["Antonio Agresta"]},
                {"category": "women", "grade": "D", "members": ["Sarah Burke"]},
                {"category": "women", "grade": "A", "members": ["Dee Ryder"]},
                {"category": "mixed", "grade": "B", "members": ["Paul Guenault", "Sarah Burke"]},
            ],
            "draws": [
                {
                    "slug": "mens-doubles-plate",
                    "name": "Men's Doubles Plate",
                    "gender_category": "men",
                    "is_doubles": True,
                    "is_plate": True,
                    "entrants": [
                        {"key": "pair1", "members": ["Antonio Agresta", "Paul Guenault"]},
                        {"key": "pair2", "members": ["Unknown Player", "Paul Guenault"]},
                    ],
                    "rounds": [{"round_number": 1, "name": "Final"}],
                    "matches": [
                        {
                            "source_key": "f-1",
                            "round_number": 1,
                            "position_in_round": 1,
                            "entrant_a_key": "pair1",
                            "entrant_b_key": "pair2",
                            "winner_key": "pair1",
                            "raw_score": "6-2 6-3",
                        }
                    ],
                },
                {
                    "slug": "mixed-doubles-plate",
                    "name": "Mixed Doubles Plate",
                    "gender_category": "mixed",
                    "is_doubles": True,
                    "is_plate": True,
                    "entrants": [
                        {"key": "mx1", "members": ["Paul Guenault", "Sarah Burke"]},
                        {"key": "mx2", "members": ["Antonio Agresta", "Dee Ryder"]},
                    ],
                    "rounds": [{"round_number": 1, "name": "Final"}],
                    "matches": [],
                },
            ],
        }
        canonical = CanonicalJSONProvider().load(payload)
        res = run_import(
            canonical,
            provider_name="json",
            source_ref="test",
            dry_run=False,
            force_draft=True,
        )
        self.assertGreaterEqual(res.stats["grades_hydrated"], 4)

        ed = CompetitionEdition.objects.get(competition__slug="brookside-handicap", year=2025)
        self.assertFalse(ed.is_public)
        self.assertIn("renovation", ed.notes)

        # Table 3 combined grade: A + B -> A
        e_pair1 = DrawEntrant.objects.get(draw__edition=ed, draw__slug="mens-doubles-plate", source_key="pair1")
        e_pair2 = DrawEntrant.objects.get(draw__edition=ed, draw__slug="mens-doubles-plate", source_key="pair2")
        self.assertEqual(e_pair1.effective_grade, "A")
        self.assertEqual(e_pair2.effective_grade, "TBC")

        # Mixed uses standalone rating (B), while unrated mixed pair becomes TBC (never Table 3)
        mx1 = DrawEntrant.objects.get(draw__edition=ed, draw__slug="mixed-doubles-plate", source_key="mx1")
        mx2 = DrawEntrant.objects.get(draw__edition=ed, draw__slug="mixed-doubles-plate", source_key="mx2")
        self.assertEqual(mx1.effective_grade, "B")
        self.assertEqual(mx2.effective_grade, "TBC")

    def test_identities_manifest_and_bundle_import(self):
        # Step A: import a draw with Maddie Maine (nickname) and NonLadder Member (non-ladder)
        # without identities first -> both unresolved
        draw_payload = {
            "competition": {
                "slug": "summer-club-champs",
                "name": "Summer Club Champs",
                "competition_type": "championship",
            },
            "edition": {"year": 2025, "name": "Summer Club Champs 2025", "is_public": True},
            "draws": [
                {
                    "slug": "womens-singles",
                    "name": "Women's Singles",
                    "gender_category": "women",
                    "entrants": [
                        {"key": "e1", "members": ["Maddie Maine"]},
                        {"key": "e2", "members": ["Ursule Taujanskaite"]},
                    ],
                    "rounds": [{"round_number": 1, "name": "Final"}],
                    "matches": [
                        {
                            "source_key": "f-1",
                            "round_number": 1,
                            "position_in_round": 1,
                            "entrant_a_key": "e1",
                            "entrant_b_key": "e2",
                            "winner_key": "e2",
                            "raw_score": "3-6, 7-5, [10-7]",
                        }
                    ],
                }
            ],
        }
        canonical = CanonicalJSONProvider().load(draw_payload)
        run_import(canonical, provider_name="json", source_ref="test")
        self.assertEqual(
            DrawEntrantMember.objects.filter(competitor__isnull=True).count(), 2
        )

        # Step B: apply_identities_manifest dry_run leaves members unlinked
        manifest = IdentitiesManifestIn.model_validate(
            {
                "link_to_ladder": [
                    {"ladder_name": "Madeleine Maine", "aliases": ["Maddie Maine"]}
                ],
                "create_competitors": [
                    {"first_name": "Ursule", "last_name": "Taujanskaite"}
                ],
            }
        )
        dry_res = apply_identities_manifest(manifest, dry_run=True)
        self.assertTrue(dry_res["dry_run"])
        self.assertEqual(
            DrawEntrantMember.objects.filter(competitor__isnull=True).count(), 2
        )

        # Step C: live apply backfills existing DrawEntrantMember rows!
        live_res = apply_identities_manifest(manifest, dry_run=False)
        self.assertEqual(live_res["stats"]["members_backfilled"], 2)
        self.assertEqual(
            DrawEntrantMember.objects.filter(competitor__isnull=True).count(), 0
        )
        maddie_comp = Competitor.objects.get(ladder_player=self.lp_maddie)
        self.assertIsNotNone(maddie_comp)

        # Step D: bundle import with --dir, --dry-run, --unresolved-out
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            (tmp_path / "identities.json").write_text(
                json.dumps(manifest.model_dump(mode="json")), encoding="utf-8"
            )
            payload_2026 = {
                **draw_payload,
                "edition": {"year": 2026, "name": "Summer Club Champs 2026", "is_public": True},
                "draws": [
                    {
                        **draw_payload["draws"][0],
                        "entrants": [
                            {"key": "e1", "members": ["Maddie Maine"]},
                            {"key": "e2", "members": ["Brand New Unresolved"]},
                        ],
                    }
                ],
            }
            (tmp_path / "summer-2026.json").write_text(
                json.dumps(payload_2026), encoding="utf-8"
            )
            unresolved_file = tmp_path / "unresolved_report.json"

            out_bundle = StringIO()
            call_command(
                "import_competition_bundle",
                bundle_dir=str(tmp_path),
                dry_run=True,
                unresolved_out=str(unresolved_file),
                stdout=out_bundle,
            )
            self.assertFalse(
                CompetitionEdition.objects.filter(
                    competition__slug="summer-club-champs", year=2026
                ).exists()
            )
            unresolved_data = json.loads(unresolved_file.read_text(encoding="utf-8"))
            self.assertEqual(len(unresolved_data), 1)
            self.assertEqual(unresolved_data[0]["raw_name"], "Brand New Unresolved")

    @override_settings(COMPETITIONS_IMPORT_API_KEY="secret-test-key-123")
    def test_admin_import_api_auth_and_endpoints(self):
        # 1. Anonymous & non-staff & bad key rejected
        self.assertEqual(self.client.get("/v1/competitions/admin/schema/").status_code, 401)
        member_tok, _ = create_access_token(self.regular_user)
        self.assertEqual(
            self.client.get(
                "/v1/competitions/admin/schema/",
                HTTP_AUTHORIZATION=f"Bearer {member_tok}",
            ).status_code,
            401,
        )
        self.assertEqual(
            self.client.get(
                "/v1/competitions/admin/schema/",
                HTTP_X_API_KEY="wrong-key",
            ).status_code,
            401,
        )

        # 2. Empty configured key disables API key auth
        with override_settings(COMPETITIONS_IMPORT_API_KEY=""):
            self.assertEqual(
                self.client.get(
                    "/v1/competitions/admin/schema/",
                    HTTP_X_API_KEY="",
                ).status_code,
                401,
            )

        # 3. Valid X-API-Key, Bearer <key>, and Staff JWT all succeed
        res_schema = self.client.get(
            "/v1/competitions/admin/schema/",
            HTTP_X_API_KEY="secret-test-key-123",
        )
        self.assertEqual(res_schema.status_code, 200)
        self.assertIn("edition_schema", res_schema.json())

        res_bearer_key = self.client.get(
            "/v1/competitions/admin/schema/",
            HTTP_AUTHORIZATION="Bearer secret-test-key-123",
        )
        self.assertEqual(res_bearer_key.status_code, 200)

        staff_tok, _ = create_access_token(self.staff_user)
        res_staff = self.client.get(
            "/v1/competitions/admin/schema/",
            HTTP_AUTHORIZATION=f"Bearer {staff_tok}",
        )
        self.assertEqual(res_staff.status_code, 200)

        # 4. POST /admin/identities/ (dry-run then live)
        manifest_body = {
            "link_to_ladder": [
                {"ladder_name": "Madeleine Maine", "aliases": ["Maddie Maine"]}
            ],
            "create_competitors": [
                {"first_name": "Dee", "last_name": "Ryder"}
            ],
        }
        id_dry = self.client.post(
            "/v1/competitions/admin/identities/?dry_run=true",
            data=json.dumps(manifest_body),
            content_type="application/json",
            HTTP_X_API_KEY="secret-test-key-123",
        )
        self.assertEqual(id_dry.status_code, 200)
        self.assertTrue(id_dry.json()["dry_run"])
        self.assertEqual(Competitor.objects.count(), 0)

        id_live = self.client.post(
            "/v1/competitions/admin/identities/?dry_run=false",
            data=json.dumps(manifest_body),
            content_type="application/json",
            HTTP_X_API_KEY="secret-test-key-123",
        )
        self.assertEqual(id_live.status_code, 200)
        self.assertEqual(Competitor.objects.count(), 2)

        # 5. POST /admin/import/ (draft) then PATCH /admin/editions/ to publish
        edition_body = {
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
            "ratings": [
                {"category": "women", "grade": "A", "members": ["Dee Ryder"]},
                {"category": "women", "grade": "D", "members": ["Maddie Maine"]},
            ],
            "draws": [
                {
                    "slug": "womens-singles",
                    "name": "Women's Singles",
                    "gender_category": "women",
                    "entrants": [
                        {"key": "e1", "members": ["Dee Ryder"]},
                        {"key": "e2", "members": ["Maddie Maine"]},
                    ],
                    "rounds": [{"round_number": 1, "name": "Final"}],
                    "matches": [
                        {
                            "source_key": "f-1",
                            "round_number": 1,
                            "position_in_round": 1,
                            "entrant_a_key": "e1",
                            "entrant_b_key": "e2",
                            "winner_key": "e1",
                            "raw_score": "6-2 6-1",
                        }
                    ],
                }
            ],
        }
        imp_res = self.client.post(
            "/v1/competitions/admin/import/?force_draft=true",
            data=json.dumps(edition_body),
            content_type="application/json",
            HTTP_X_API_KEY="secret-test-key-123",
        )
        self.assertEqual(imp_res.status_code, 200)
        imp_data = imp_res.json()
        self.assertEqual(imp_data["unresolved_identities"], [])
        self.assertEqual(imp_data["stats"]["grades_hydrated"], 2)

        # Draft hidden from public list endpoint
        pub_list_before = self.client.get("/v1/competitions/").json()
        self.assertEqual(pub_list_before["competitions"][0]["editions"], [])

        # Publish via PATCH
        patch_res = self.client.patch(
            "/v1/competitions/admin/editions/brookside-handicap/2026/",
            data=json.dumps({"is_public": True, "notes": "Verified & published"}),
            content_type="application/json",
            HTTP_X_API_KEY="secret-test-key-123",
        )
        self.assertEqual(patch_res.status_code, 200)
        self.assertTrue(patch_res.json()["is_public"])
        self.assertEqual(patch_res.json()["notes"], "Verified & published")

        pub_list_after = self.client.get("/v1/competitions/").json()
        self.assertEqual(len(pub_list_after["competitions"][0]["editions"]), 1)

    def test_run_import_auto_seeds_brookside_2026_ruleset_when_missing(self):
        HandicapRuleSet.objects.all().delete()
        self.assertEqual(HandicapRuleSet.objects.count(), 0)

        payload = {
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
            "ratings": [
                {"category": "men", "grade": "B", "members": ["Antonio Agresta"]},
                {"category": "men", "grade": "G", "members": ["Jonathan Zahedieh"]},
            ],
            "draws": [
                {
                    "slug": "mens-singles",
                    "name": "Men's Singles",
                    "gender_category": "men",
                    "entrants": [
                        {"key": "e1", "members": ["Antonio Agresta"]},
                        {"key": "e2", "members": ["Jonathan Zahedieh"]},
                    ],
                    "rounds": [{"round_number": 1, "name": "Final"}],
                    "matches": [
                        {
                            "source_key": "f-1",
                            "round_number": 1,
                            "position_in_round": 1,
                            "entrant_a_key": "e1",
                            "entrant_b_key": "e2",
                            "winner_key": "e1",
                            "raw_score": "6-4 6-3",
                        }
                    ],
                }
            ],
        }
        canonical = CanonicalJSONProvider().load(payload)
        res = run_import(canonical, provider_name="json", source_ref="test", dry_run=False)
        self.assertEqual(HandicapRuleSet.objects.filter(year=2026).count(), 1)
        self.assertFalse(any("not found" in w for w in res.warnings))
        self.assertEqual(res.stats["grades_hydrated"], 2)
        ant_ent = DrawEntrant.objects.get(
            draw__edition__year=2026, draw__slug="mens-singles", source_key="e1"
        )
        self.assertEqual(ant_ent.effective_grade, "B")
