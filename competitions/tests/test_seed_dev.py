from io import StringIO

from django.contrib.auth.models import User
from django.core.management import call_command
from django.test import TestCase, override_settings

from api.auth import create_access_token
from competitions.models import (
    Competition,
    CompetitionEdition,
    Competitor,
    Draw,
    EditionRating,
    TournamentMatch,
)
from ladder.models import Player as LadderPlayer


class SeedCompetitionsDevTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.user = User.objects.create_user(
            username="jon@example.com",
            email="jon@example.com",
            password="Password123!",
        )
        cls.lp_jon = LadderPlayer.objects.create(
            first_name="Jonathan", last_name="Zahedieh", user=cls.user
        )
        cls.lp_antonio = LadderPlayer.objects.create(
            first_name="Antonio", last_name="Agresta"
        )

    @override_settings(DEBUG=False)
    def test_guard_skips_when_debug_false_without_force(self):
        out = StringIO()
        call_command("seed_competitions_dev", stdout=out)
        self.assertIn("Skipping seed_competitions_dev", out.getvalue())
        self.assertEqual(Competition.objects.count(), 0)
        self.assertEqual(CompetitionEdition.objects.count(), 0)

    @override_settings(DEBUG=False)
    def test_runs_with_force_and_is_idempotent(self):
        out1 = StringIO()
        call_command("seed_competitions_dev", force=True, stdout=out1)
        counts_1 = (
            Competition.objects.count(),
            CompetitionEdition.objects.count(),
            Draw.objects.count(),
            TournamentMatch.objects.count(),
            EditionRating.objects.count(),
            Competitor.objects.count(),
        )
        self.assertEqual(counts_1[0], 2)
        self.assertEqual(counts_1[1], 7)
        self.assertEqual(counts_1[2], 25)
        self.assertGreater(counts_1[3], 40)
        self.assertGreater(counts_1[4], 40)

        out2 = StringIO()
        call_command("seed_competitions_dev", force=True, stdout=out2)
        counts_2 = (
            Competition.objects.count(),
            CompetitionEdition.objects.count(),
            Draw.objects.count(),
            TournamentMatch.objects.count(),
            EditionRating.objects.count(),
            Competitor.objects.count(),
        )
        self.assertEqual(counts_1, counts_2)

        # Verify ladder players were linked cleanly
        self.assertTrue(
            Competitor.objects.filter(
                ladder_player=self.lp_jon, is_anonymized=False
            ).exists()
        )
        self.assertTrue(
            Competitor.objects.filter(
                ladder_player__isnull=True, is_anonymized=False
            ).exists()
        )
        self.assertEqual(Competitor.objects.filter(is_anonymized=True).count(), 1)

        # Verify competition names and canonical draw ordering
        self.assertEqual(
            set(Competition.objects.values_list("name", flat=True)),
            {"Brookside", "Summer Championships"},
        )
        self.assertEqual(
            CompetitionEdition.objects.get(
                competition__slug="brookside-handicap", year=2026
            ).name,
            "Brookside 2026",
        )
        self.assertEqual(
            CompetitionEdition.objects.get(
                competition__slug="summer-club-champs", year=2026
            ).name,
            "Summer Championships 2026",
        )
        ed_res = self.client.get("/v1/competitions/brookside-handicap/2026/")
        self.assertEqual(ed_res.status_code, 200)
        self.assertEqual(
            [d["slug"] for d in ed_res.json()["draws"]],
            [
                "mens-singles",
                "womens-singles",
                "mens-doubles",
                "womens-doubles",
                "mixed-doubles",
                "mens-singles-plate",
            ],
        )

    @override_settings(DEBUG=True)
    def test_runs_when_debug_true_without_force(self):
        out = StringIO()
        call_command("seed_competitions_dev", stdout=out)
        self.assertEqual(Competition.objects.count(), 2)
        self.assertEqual(CompetitionEdition.objects.count(), 7)

    def test_off_season_flag_marks_all_editions_non_active(self):
        call_command(
            "seed_competitions_dev", force=True, off_season=True, stdout=StringIO()
        )
        res = self.client.get("/v1/competitions/")
        self.assertEqual(res.status_code, 200)
        payload = res.json()
        self.assertFalse(payload["has_active_edition"])
        self.assertEqual(payload["active_editions"], [])

    def test_privacy_masking_for_anonymized_and_unlinked_entrants(self):
        call_command("seed_competitions_dev", force=True, stdout=StringIO())

        # Unauthenticated draw view
        res_anon = self.client.get(
            "/v1/competitions/brookside-handicap/2025/draws/mens-singles/"
        )
        self.assertEqual(res_anon.status_code, 200)
        entrants_anon = res_anon.json()["entrants"]
        labels_anon = {e["display_label"] for e in entrants_anon}
        self.assertIn("Former Member", labels_anon)
        self.assertIn("Arthur P.", labels_anon)
        self.assertNotIn("Arthur Pendelton", labels_anon)
        self.assertIn("Jonathan Z.", labels_anon)
        self.assertNotIn("Jonathan Zahedieh", labels_anon)

        anon_entrant = next(
            e for e in entrants_anon if e["display_label"] == "Former Member"
        )
        self.assertTrue(anon_entrant["members"][0]["is_anonymized"])
        self.assertIsNone(anon_entrant["members"][0]["ladder_player_id"])

        arthur_anon = next(
            e for e in entrants_anon if e["display_label"] == "Arthur P."
        )
        self.assertIsNone(arthur_anon["members"][0]["competitor_id"])
        self.assertIsNone(arthur_anon["members"][0]["ladder_player_id"])

        # Authenticated draw view
        token, _ = create_access_token(self.user)
        res_auth = self.client.get(
            "/v1/competitions/brookside-handicap/2025/draws/mens-singles/",
            HTTP_AUTHORIZATION=f"Bearer {token}",
        )
        self.assertEqual(res_auth.status_code, 200)
        labels_auth = {e["display_label"] for e in res_auth.json()["entrants"]}
        self.assertIn("Former Member", labels_auth)
        self.assertIn("Arthur Pendelton", labels_auth)
        self.assertIn("Jonathan Zahedieh", labels_auth)

        # Anonymized competitor profile still hides real name & ladder link even when logged in
        anon_comp = Competitor.objects.get(is_anonymized=True)
        prof_res = self.client.get(
            f"/v1/competitions/competitors/{anon_comp.slug}/",
            HTTP_AUTHORIZATION=f"Bearer {token}",
        )
        self.assertEqual(prof_res.status_code, 200)
        prof = prof_res.json()
        self.assertEqual(prof["competitor"]["display_name"], "Former Member")
        self.assertTrue(prof["competitor"]["is_anonymized"])
        self.assertIsNone(prof["competitor"]["ladder_player_id"])
