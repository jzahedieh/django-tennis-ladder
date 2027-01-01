import datetime

from django.conf import settings
from django.contrib.auth.models import User
from django.test import TestCase

from api.auth import create_access_token
from api.caching import (
    PRIVATE_HISTORIC_CACHE_CONTROL,
    PRIVATE_NO_STORE_CACHE_CONTROL,
    PUBLIC_HISTORIC_CACHE_CONTROL,
    PUBLIC_HISTORIC_CDN_CACHE_CONTROL,
    PUBLIC_SHORT_CACHE_CONTROL,
    PUBLIC_SHORT_CDN_CACHE_CONTROL,
)
from competitions.models import (
    Competition,
    CompetitionEdition,
    Draw,
    DrawEntrant,
    DrawEntrantMember,
    EditionRating,
    HandicapRuleSet,
)
from ladder.models import Ladder, League, Player, Result, Season


class ApiCachingAndCorsTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        today = datetime.date.today()

        cls.user = User.objects.create_user(
            username="member@example.com",
            email="member@example.com",
            password="Password123!",
            first_name="Alice",
            last_name="Wonderland",
        )
        cls.superuser = User.objects.create_superuser(
            username="admin@example.com",
            email="admin@example.com",
            password="AdminPassword123!",
        )

        cls.p1 = Player.objects.create(
            first_name="Alice", last_name="Wonderland", user=cls.user
        )
        cls.p2 = Player.objects.create(first_name="Bob", last_name="Builder")

        # Historic closed season (ended well over 2 days ago)
        cls.closed_season = Season.objects.create(
            name="2024 Round 1",
            start_date=datetime.date(2024, 1, 1),
            end_date=datetime.date(2024, 2, 28),
            season_round=1,
            is_draft=False,
        )
        cls.closed_ladder = Ladder.objects.create(
            season=cls.closed_season, division=1, ladder_type="Men's"
        )
        League.objects.create(ladder=cls.closed_ladder, player=cls.p1)
        League.objects.create(ladder=cls.closed_ladder, player=cls.p2)
        Result.objects.create(
            ladder=cls.closed_ladder,
            player=cls.p1,
            opponent=cls.p2,
            result=9,
            date_added=datetime.date(2024, 2, 1),
        )
        Result.objects.create(
            ladder=cls.closed_ladder,
            player=cls.p2,
            opponent=cls.p1,
            result=4,
            date_added=datetime.date(2024, 2, 1),
        )

        # Recently ended season (within 2-day grace period)
        cls.grace_season = Season.objects.create(
            name="Grace Round",
            start_date=today - datetime.timedelta(days=30),
            end_date=today - datetime.timedelta(days=1),
            season_round=1,
            is_draft=False,
        )
        cls.grace_ladder = Ladder.objects.create(
            season=cls.grace_season, division=1, ladder_type="Men's"
        )
        League.objects.create(ladder=cls.grace_ladder, player=cls.p1)

        # Active open season
        cls.open_season = Season.objects.create(
            name="Active Round",
            start_date=today - datetime.timedelta(days=5),
            end_date=today + datetime.timedelta(days=30),
            season_round=2,
            is_draft=False,
        )
        cls.open_ladder = Ladder.objects.create(
            season=cls.open_season, division=1, ladder_type="Men's"
        )
        League.objects.create(ladder=cls.open_ladder, player=cls.p1)

        # Draft season
        cls.draft_season = Season.objects.create(
            name="Draft Round",
            start_date=today + datetime.timedelta(days=40),
            end_date=today + datetime.timedelta(days=80),
            season_round=3,
            is_draft=True,
        )
        cls.draft_ladder = Ladder.objects.create(
            season=cls.draft_season, division=1, ladder_type="Men's"
        )

        # Competitions
        cls.comp = Competition.objects.create(
            name="Brookside Handicap",
            slug="brookside-handicap",
            competition_type=Competition.CompetitionType.HANDICAP,
        )
        cls.ruleset = HandicapRuleSet.objects.create(
            name="Brookside 2024",
            year=2024,
            men_mixed_table_json={},
            women_table_json={},
            doubles_combined_table_json={},
        )
        cls.completed_edition = CompetitionEdition.objects.create(
            competition=cls.comp,
            year=2024,
            slug="2024",
            name="Brookside 2024",
            status=CompetitionEdition.Status.COMPLETED,
            is_public=True,
            handicap_ruleset=cls.ruleset,
        )
        cls.completed_draw = Draw.objects.create(
            edition=cls.completed_edition,
            slug="mens-singles",
            name="Men's Singles",
            gender_category=Draw.GenderCategory.MEN,
            is_doubles=False,
            draw_format=Draw.DrawFormat.KNOCKOUT,
            draw_size=2,
        )
        ent = DrawEntrant.objects.create(draw=cls.completed_draw, seed=1)
        DrawEntrantMember.objects.create(entrant=ent, player=cls.p1, slot=1)
        EditionRating.objects.create(
            edition=cls.completed_edition,
            category=EditionRating.Category.MEN,
            grade="B",
            player=cls.p1,
        )

        cls.active_edition = CompetitionEdition.objects.create(
            competition=cls.comp,
            year=today.year,
            slug=str(today.year),
            name=f"Brookside {today.year}",
            status=CompetitionEdition.Status.ACTIVE,
            is_public=True,
            handicap_ruleset=cls.ruleset,
        )
        cls.private_completed_edition = CompetitionEdition.objects.create(
            competition=cls.comp,
            year=2023,
            slug="2023",
            name="Brookside 2023 Draft",
            status=CompetitionEdition.Status.COMPLETED,
            is_public=False,
            handicap_ruleset=cls.ruleset,
        )

    def _auth_headers(self, user, origin: str | None = None) -> dict[str, str]:
        token, _ = create_access_token(user)
        headers = {"HTTP_AUTHORIZATION": f"Bearer {token}"}
        if origin:
            headers["HTTP_ORIGIN"] = origin
        return headers

    def _vary_tokens(self, resp) -> set[str]:
        raw = resp.get("Vary", "")
        return {part.strip().lower() for part in raw.split(",") if part.strip()}

    def test_csrf_trusted_origins_include_old_subdomain(self):
        self.assertIn("https://old.highgate-ladder.co.uk", settings.CSRF_TRUSTED_ORIGINS)

    def test_historic_season_anon_sets_public_cache_and_wildcard_cors(self):
        self.assertIn("max-age=0", PUBLIC_HISTORIC_CACHE_CONTROL)
        self.assertIn("must-revalidate", PUBLIC_HISTORIC_CACHE_CONTROL)
        self.assertIn("s-maxage=31536000", PUBLIC_HISTORIC_CACHE_CONTROL)
        self.assertNotIn("stale-while-revalidate", PUBLIC_HISTORIC_CACHE_CONTROL)
        url = (
            f"/v1/ladder/seasons/{self.closed_season.start_date.year}"
            f"/round/{self.closed_season.season_round}/"
        )
        for origin in (
            "https://highgate-ladder.co.uk",
            "https://www.highgate-ladder.co.uk",
            None,
        ):
            headers = {"HTTP_ORIGIN": origin} if origin else {}
            resp = self.client.get(url, **headers)
            self.assertEqual(resp.status_code, 200)
            self.assertEqual(resp["Cache-Control"], PUBLIC_HISTORIC_CACHE_CONTROL)
            self.assertEqual(
                resp["CDN-Cache-Control"], PUBLIC_HISTORIC_CDN_CACHE_CONTROL
            )
            self.assertEqual(resp["Access-Control-Allow-Origin"], "*")
            self.assertNotIn("Access-Control-Allow-Credentials", resp)
            self.assertNotIn("origin", self._vary_tokens(resp))

    def test_historic_season_authed_sets_private_cache_and_exact_origin(self):
        url = (
            f"/v1/ladder/seasons/{self.closed_season.start_date.year}"
            f"/round/{self.closed_season.season_round}/"
        )
        resp = self.client.get(
            url, **self._auth_headers(self.user, origin="https://highgate-ladder.co.uk")
        )
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp["Cache-Control"], PRIVATE_HISTORIC_CACHE_CONTROL)
        self.assertEqual(resp["Cache-Control"], "private, no-store")
        self.assertNotIn("CDN-Cache-Control", resp)
        self.assertEqual(
            resp["Access-Control-Allow-Origin"], "https://highgate-ladder.co.uk"
        )
        self.assertEqual(resp["Access-Control-Allow-Credentials"], "true")
        self.assertIn("Alice Wonderland", resp.content.decode("utf-8"))

    def test_historic_division_detail_anon_public_vs_authed_no_store(self):
        url = (
            f"/v1/ladder/seasons/{self.closed_season.start_date.year}"
            f"/round/{self.closed_season.season_round}/division/1/"
        )
        anon_resp = self.client.get(url, HTTP_ORIGIN="https://highgate-ladder.co.uk")
        self.assertEqual(anon_resp.status_code, 200)
        self.assertEqual(anon_resp["Cache-Control"], PUBLIC_HISTORIC_CACHE_CONTROL)
        self.assertEqual(anon_resp["Access-Control-Allow-Origin"], "*")
        self.assertNotIn("Access-Control-Allow-Credentials", anon_resp)
        self.assertNotIn("origin", self._vary_tokens(anon_resp))

        auth_resp = self.client.get(
            url, **self._auth_headers(self.user, origin="https://highgate-ladder.co.uk")
        )
        self.assertEqual(auth_resp.status_code, 200)
        self.assertEqual(auth_resp["Cache-Control"], PRIVATE_NO_STORE_CACHE_CONTROL)

    def test_open_grace_and_draft_seasons_are_no_store(self):
        for s in (self.open_season, self.grace_season):
            url = f"/v1/ladder/seasons/{s.start_date.year}/round/{s.season_round}/"
            self.assertEqual(
                self.client.get(url)["Cache-Control"], PRIVATE_NO_STORE_CACHE_CONTROL
            )
            self.assertEqual(
                self.client.get(url, **self._auth_headers(self.user))["Cache-Control"],
                PRIVATE_NO_STORE_CACHE_CONTROL,
            )

        draft_url = (
            f"/v1/ladder/seasons/{self.draft_season.start_date.year}"
            f"/round/{self.draft_season.season_round}/"
        )
        draft_resp = self.client.get(draft_url, **self._auth_headers(self.superuser))
        self.assertEqual(draft_resp.status_code, 200)
        self.assertEqual(draft_resp["Cache-Control"], PRIVATE_NO_STORE_CACHE_CONTROL)

    def test_short_public_endpoints_and_players_search_default(self):
        self.assertIn("max-age=0", PUBLIC_SHORT_CACHE_CONTROL)
        self.assertIn("must-revalidate", PUBLIC_SHORT_CACHE_CONTROL)
        self.assertNotIn("stale-while-revalidate", PUBLIC_SHORT_CACHE_CONTROL)
        for url in (
            "/v1/ladder/seasons/",
            "/v1/ladder/seasons/current/overview",
            "/v1/competitions/",
            f"/v1/players/{self.p1.slug}/",
            f"/v1/players/{self.p1.slug}/competitions/",
            f"/v1/players/{self.p1.slug}/vs/{self.p2.slug}/",
        ):
            anon = self.client.get(url, HTTP_ORIGIN="https://highgate-ladder.co.uk")
            self.assertEqual(anon.status_code, 200, url)
            self.assertEqual(anon["Cache-Control"], PUBLIC_SHORT_CACHE_CONTROL, url)
            self.assertEqual(
                anon["CDN-Cache-Control"], PUBLIC_SHORT_CDN_CACHE_CONTROL, url
            )
            self.assertEqual(anon["Access-Control-Allow-Origin"], "*", url)
            self.assertNotIn("origin", self._vary_tokens(anon), url)

            authed = self.client.get(url, **self._auth_headers(self.user))
            self.assertEqual(authed.status_code, 200, url)
            self.assertEqual(
                authed["Cache-Control"], PRIVATE_NO_STORE_CACHE_CONTROL, url
            )
            self.assertNotIn("CDN-Cache-Control", authed, url)

        search_resp = self.client.get("/v1/players/search/?q=Alice")
        self.assertEqual(search_resp.status_code, 200)
        self.assertEqual(search_resp["Cache-Control"], PRIVATE_NO_STORE_CACHE_CONTROL)

    def test_competition_historic_endpoints_and_active_private_guards(self):
        historic_urls = [
            f"/v1/competitions/{self.comp.slug}/2024/",
            f"/v1/competitions/{self.comp.slug}/2024/draws/mens-singles/",
            f"/v1/competitions/{self.comp.slug}/2024/ratings/",
            f"/v1/competitions/{self.comp.slug}/2024/finals/",
            f"/v1/competitions/{self.comp.slug}/stats/?year=2024",
        ]
        for url in historic_urls:
            anon = self.client.get(url, HTTP_ORIGIN="https://highgate-ladder.co.uk")
            self.assertEqual(anon.status_code, 200, url)
            self.assertEqual(anon["Cache-Control"], PUBLIC_HISTORIC_CACHE_CONTROL, url)
            self.assertEqual(
                anon["CDN-Cache-Control"], PUBLIC_HISTORIC_CDN_CACHE_CONTROL, url
            )
            self.assertEqual(anon["Access-Control-Allow-Origin"], "*", url)
            self.assertNotIn("Access-Control-Allow-Credentials", anon, url)
            self.assertNotIn("origin", self._vary_tokens(anon), url)

            authed = self.client.get(
                url,
                **self._auth_headers(self.user, origin="https://highgate-ladder.co.uk"),
            )
            self.assertEqual(authed.status_code, 200, url)
            self.assertEqual(
                authed["Cache-Control"], PRIVATE_HISTORIC_CACHE_CONTROL, url
            )
            self.assertNotIn("CDN-Cache-Control", authed, url)
            self.assertEqual(
                authed["Access-Control-Allow-Origin"],
                "https://highgate-ladder.co.uk",
                url,
            )
            self.assertEqual(authed["Access-Control-Allow-Credentials"], "true", url)

        active_url = f"/v1/competitions/{self.comp.slug}/{self.active_edition.year}/"
        self.assertEqual(
            self.client.get(active_url)["Cache-Control"], PRIVATE_NO_STORE_CACHE_CONTROL
        )

        private_url = f"/v1/competitions/{self.comp.slug}/2023/"
        private_resp = self.client.get(
            private_url, **self._auth_headers(self.superuser)
        )
        self.assertEqual(private_resp.status_code, 200)
        self.assertEqual(private_resp["Cache-Control"], PRIVATE_NO_STORE_CACHE_CONTROL)

    def test_auth_and_account_endpoints_are_private_no_store_with_credentials_cors(self):
        for url in ("/v1/auth/me", "/v1/account/"):
            resp = self.client.get(
                url,
                **self._auth_headers(self.user, origin="https://highgate-ladder.co.uk"),
            )
            self.assertEqual(resp.status_code, 200, url)
            self.assertEqual(resp["Cache-Control"], PRIVATE_NO_STORE_CACHE_CONTROL, url)
            self.assertEqual(
                resp["Access-Control-Allow-Origin"],
                "https://highgate-ladder.co.uk",
                url,
            )
            self.assertEqual(resp["Access-Control-Allow-Credentials"], "true", url)

    def test_cookie_present_skips_wildcard_cors_normalization(self):
        url = (
            f"/v1/ladder/seasons/{self.closed_season.start_date.year}"
            f"/round/{self.closed_season.season_round}/"
        )
        self.client.cookies["sessionid"] = "abc123"
        resp = self.client.get(url, HTTP_ORIGIN="https://highgate-ladder.co.uk")
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(
            resp["Access-Control-Allow-Origin"], "https://highgate-ladder.co.uk"
        )
        self.assertEqual(resp["Access-Control-Allow-Credentials"], "true")
