import datetime
import json

import jwt
from django.contrib.auth.models import User
from django.core.management import call_command
from django.test import TestCase

from api.auth import _signing_key, create_access_token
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
from ladder.models import Player as LadderPlayer


class CompetitionsPrivacyTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        call_command("seed_brookside_rulesets")
        cls.ruleset = HandicapRuleSet.objects.get(year=2026)

        cls.member_user = User.objects.create_user(
            username="member@example.com",
            email="member@example.com",
            password="Password123!",
        )
        cls.staff_user = User.objects.create_user(
            username="staff@example.com",
            email="staff@example.com",
            password="Password123!",
            is_staff=True,
        )

        cls.ladder_alice = LadderPlayer.objects.create(
            first_name="Alice", last_name="Henderson", user=cls.member_user
        )
        cls.ladder_anon = LadderPlayer.objects.create(
            first_name="Secret", last_name="Withdrawn"
        )

        cls.alice = Competitor.objects.create(
            first_name="Alice",
            last_name="Henderson",
            ladder_player=cls.ladder_alice,
            user=cls.member_user,
        )
        cls.ayrton = Competitor.objects.create(
            first_name="Ayrton",
            last_name="de Beauffort",
        )
        cls.anon_comp = Competitor.objects.create(
            first_name="Secret",
            last_name="Withdrawn",
            ladder_player=cls.ladder_anon,
            is_anonymized=True,
            anonymized_label="Former Member",
        )

        cls.comp = Competition.objects.create(
            name="Brookside Handicap",
            slug="brookside-handicap",
            competition_type=Competition.CompetitionType.HANDICAP,
        )
        cls.public_edition = CompetitionEdition.objects.create(
            competition=cls.comp,
            year=2026,
            slug="2026",
            name="Brookside Handicap 2026",
            status=CompetitionEdition.Status.ACTIVE,
            is_public=True,
            handicap_ruleset=cls.ruleset,
        )
        cls.draft_edition = CompetitionEdition.objects.create(
            competition=cls.comp,
            year=2027,
            slug="2027",
            name="Brookside Handicap 2027 Draft",
            status=CompetitionEdition.Status.UPCOMING,
            is_public=False,
            handicap_ruleset=cls.ruleset,
        )

        EditionRating.objects.create(
            edition=cls.public_edition,
            category=EditionRating.Category.MEN,
            grade="C",
            competitor=cls.ayrton,
        )
        EditionRating.objects.create(
            edition=cls.public_edition,
            category=EditionRating.Category.MEN,
            grade="E",
            competitor=cls.anon_comp,
        )
        EditionRating.objects.create(
            edition=cls.public_edition,
            category=EditionRating.Category.MIXED,
            grade="B",
            competitor_a=cls.alice,
            competitor_b=cls.ayrton,
        )
        EditionRating.objects.create(
            edition=cls.draft_edition,
            category=EditionRating.Category.MEN,
            grade="A",
            competitor=cls.ayrton,
        )

        cls.draw = Draw.objects.create(
            edition=cls.public_edition,
            name="Mixed Doubles",
            slug="mixed-doubles",
            gender_category=Draw.GenderCategory.MIXED,
            is_doubles=True,
            draw_format=Draw.DrawFormat.KNOCKOUT,
            draw_size=4,
        )
        cls.ent_a = DrawEntrant.objects.create(
            draw=cls.draw,
            source_key="pair-1",
            raw_label="Alice Henderson & Ayrton de Beauffort",
        )
        DrawEntrantMember.objects.create(
            entrant=cls.ent_a,
            competitor=cls.alice,
            slot=1,
            raw_name="Alice Henderson",
        )
        DrawEntrantMember.objects.create(
            entrant=cls.ent_a,
            competitor=cls.ayrton,
            slot=2,
            raw_name="Ayrton de Beauffort",
        )
        cls.ent_a.recompute_pair_key(save=True)

        # Entrant B mixes an anonymized competitor and an UNLINKED raw_name
        cls.ent_b = DrawEntrant.objects.create(
            draw=cls.draw,
            source_key="pair-2",
            raw_label="Secret Withdrawn & Unlinked Surnametest",
        )
        DrawEntrantMember.objects.create(
            entrant=cls.ent_b,
            competitor=cls.anon_comp,
            slot=1,
            raw_name="Secret Withdrawn",
        )
        DrawEntrantMember.objects.create(
            entrant=cls.ent_b,
            competitor=None,
            slot=2,
            raw_name="Unlinked Surnametest",
        )

        cls.draw.champion_entrant = cls.ent_a
        cls.draw.runner_up_entrant = cls.ent_b
        cls.draw.save(update_fields=["champion_entrant", "runner_up_entrant"])

        cls.rnd = Round.objects.create(
            draw=cls.draw,
            round_number=1,
            name="Final",
            deadline_date=datetime.date(2026, 5, 17),
        )
        TournamentMatch.objects.create(
            draw=cls.draw,
            round=cls.rnd,
            position_in_round=1,
            source_key="r1-m1",
            entrant_a=cls.ent_a,
            entrant_b=cls.ent_b,
            winner=cls.ent_a,
            outcome_type=TournamentMatch.OutcomeType.COMPLETED,
            sets_json=[{"a": 6, "b": 4, "tb": None}, {"a": 6, "b": 2, "tb": None}],
            raw_score="6-4 6-2",
        )

    def _auth_header(self, user: User) -> dict:
        token, _ = create_access_token(user)
        return {"HTTP_AUTHORIZATION": f"Bearer {token}"}

    def test_unauthenticated_endpoints_never_leak_surnames_raw_labels_or_anonymized_names(self):
        forbidden_substrings = [
            "Henderson",
            "de Beauffort",
            "Beauffort",
            "Secret",
            "Withdrawn",
            "Surnametest",
            "raw_label",
            "last_name",
        ]
        urls = [
            "/v1/competitions/",
            "/v1/competitions/brookside-handicap/2026/",
            "/v1/competitions/brookside-handicap/2026/draws/mixed-doubles/",
            "/v1/competitions/brookside-handicap/2026/finals/",
            "/v1/competitions/brookside-handicap/2026/finals/live/",
            "/v1/competitions/brookside-handicap/2026/ratings/",
            (
                f"/v1/competitions/brookside-handicap/2026/handicap-calc/"
                f"?category=men&side_a_competitors={self.ayrton.id}&side_b_competitors={self.anon_comp.id}"
            ),
            f"/v1/competitions/competitors/{self.alice.slug}/",
            f"/v1/competitions/competitors/{self.anon_comp.slug}/",
            f"/v1/competitions/by-ladder-player/{self.ladder_alice.id}/",
            "/v1/competitions/competitors/search/?q=Alice",
            "/v1/competitions/brookside-handicap/stats/",
        ]
        for url in urls:
            resp = self.client.get(url)
            self.assertEqual(resp.status_code, 200, f"Unexpected status for {url}")
            raw_body = resp.content.decode("utf-8")
            for forbidden in forbidden_substrings:
                self.assertNotIn(
                    forbidden,
                    raw_body,
                    f"Leaked {forbidden!r} in unauthenticated response for {url}: {raw_body}",
                )

        # Verify expected masked labels in draw graph
        graph = self.client.get(
            "/v1/competitions/brookside-handicap/2026/draws/mixed-doubles/"
        ).json()
        labels = {e["display_label"] for e in graph["entrants"]}
        self.assertIn("Alice H. & Ayrton D.", labels)
        self.assertIn("Former Member & Unlinked S.", labels)

        # Live PNG schedule endpoint returns image/png with no-cache headers
        png_resp = self.client.get(
            "/v1/competitions/brookside-handicap/2026/finals/schedule.png"
        )
        self.assertEqual(png_resp.status_code, 200)
        self.assertEqual(png_resp["Content-Type"], "image/png")
        self.assertIn("no-store", png_resp["Cache-Control"])

    def test_authenticated_shows_full_names_except_anonymized_and_suppresses_ladder_link(self):
        headers = self._auth_header(self.member_user)

        graph = self.client.get(
            "/v1/competitions/brookside-handicap/2026/draws/mixed-doubles/",
            **headers,
        ).json()
        self.assertTrue(graph["is_authenticated_view"])
        labels = {e["display_label"] for e in graph["entrants"]}
        self.assertIn("Alice Henderson & Ayrton de Beauffort", labels)
        self.assertIn("Former Member & Unlinked Surnametest", labels)

        # Anonymized competitor still masked & ladder_player_id suppressed even when authenticated
        anon_profile = self.client.get(
            f"/v1/competitions/competitors/{self.anon_comp.slug}/",
            **headers,
        ).json()
        self.assertEqual(anon_profile["competitor"]["display_name"], "Former Member")
        self.assertTrue(anon_profile["competitor"]["is_anonymized"])
        self.assertIsNone(anon_profile["competitor"]["ladder_player_id"])
        self.assertNotIn("Secret", json.dumps(anon_profile))
        self.assertNotIn("Withdrawn", json.dumps(anon_profile))

        # Cannot de-anonymize via /by-ladder-player/{ladder_player_id}/
        anon_lookup = self.client.get(
            f"/v1/competitions/by-ladder-player/{self.ladder_anon.id}/",
            **headers,
        )
        self.assertEqual(anon_lookup.status_code, 404)

        # Authenticated stats shows full names for non-anonymized players, keeps anonymized masked
        stats_data = self.client.get(
            "/v1/competitions/brookside-handicap/stats/",
            **headers,
        ).json()
        self.assertTrue(stats_data["is_authenticated_view"])
        stats_dump = json.dumps(stats_data)
        self.assertIn("Alice Henderson", stats_dump)
        self.assertIn("Ayrton de Beauffort", stats_dump)
        self.assertIn("Former Member", stats_dump)
        self.assertNotIn("Secret", stats_dump)
        self.assertNotIn("Withdrawn", stats_dump)

    def test_search_enumeration_protection_and_anonymized_exclusion(self):
        # < 2 chars returns empty
        self.assertEqual(
            self.client.get("/v1/competitions/competitors/search/?q=A").json()["options"],
            [],
        )
        # Unauthenticated cannot search by surname alone
        self.assertEqual(
            self.client.get(
                "/v1/competitions/competitors/search/?q=Henderson"
            ).json()["options"],
            [],
        )
        # Unauthenticated cannot probe with full surname as 2nd token
        self.assertEqual(
            self.client.get(
                "/v1/competitions/competitors/search/?q=Alice%20Henderson"
            ).json()["options"],
            [],
        )
        # Unauthenticated CAN search by first name or first + single initial
        res_first = self.client.get(
            "/v1/competitions/competitors/search/?q=Alice"
        ).json()["options"]
        self.assertEqual(len(res_first), 1)
        self.assertEqual(res_first[0]["display_name"], "Alice H.")

        res_init = self.client.get(
            "/v1/competitions/competitors/search/?q=Alice%20H."
        ).json()["options"]
        self.assertEqual(len(res_init), 1)
        self.assertEqual(res_init[0]["display_name"], "Alice H.")

        # Anonymized competitor is NEVER searchable by real name (unauth or auth)
        self.assertEqual(
            self.client.get(
                "/v1/competitions/competitors/search/?q=Secret"
            ).json()["options"],
            [],
        )
        headers = self._auth_header(self.member_user)
        self.assertEqual(
            self.client.get(
                "/v1/competitions/competitors/search/?q=Withdrawn", **headers
            ).json()["options"],
            [],
        )
        # Authenticated CAN search non-anonymized surnames
        auth_res = self.client.get(
            "/v1/competitions/competitors/search/?q=Beauffort", **headers
        ).json()["options"]
        self.assertEqual(len(auth_res), 1)
        self.assertEqual(auth_res[0]["display_name"], "Ayrton de Beauffort")

    def test_expired_or_invalid_bearer_returns_401_never_downgrades(self):
        expired_token = jwt.encode(
            {
                "sub": str(self.member_user.id),
                "type": "access",
                "iat": 1000,
                "exp": 1001,
            },
            _signing_key(),
            algorithm="HS256",
        )
        for url in [
            "/v1/competitions/",
            "/v1/competitions/brookside-handicap/2026/",
            "/v1/competitions/brookside-handicap/2026/draws/mixed-doubles/",
            "/v1/competitions/brookside-handicap/stats/",
            "/v1/competitions/competitors/search/?q=Alice",
        ]:
            resp_exp = self.client.get(
                url, HTTP_AUTHORIZATION=f"Bearer {expired_token}"
            )
            self.assertEqual(resp_exp.status_code, 401, url)
            resp_bad = self.client.get(url, HTTP_AUTHORIZATION="Bearer garbage-jwt")
            self.assertEqual(resp_bad.status_code, 401, url)

    def test_non_public_edition_hidden_from_anonymous_and_regular_members_visible_to_staff(self):
        # Anonymous: 2027 draft is excluded from list and 404 on direct URLs
        anon_list = self.client.get("/v1/competitions/").json()
        anon_years = [e["year"] for e in anon_list["competitions"][0]["editions"]]
        self.assertEqual(anon_years, [2026])
        self.assertEqual(
            self.client.get("/v1/competitions/brookside-handicap/2027/").status_code,
            404,
        )
        self.assertEqual(
            self.client.get(
                "/v1/competitions/brookside-handicap/2027/ratings/"
            ).status_code,
            404,
        )

        # Regular authenticated member: STILL cannot see draft edition (matches ladder is_draft)
        member_headers = self._auth_header(self.member_user)
        mem_list = self.client.get("/v1/competitions/", **member_headers).json()
        mem_years = [e["year"] for e in mem_list["competitions"][0]["editions"]]
        self.assertEqual(mem_years, [2026])
        self.assertEqual(
            self.client.get(
                "/v1/competitions/brookside-handicap/2027/", **member_headers
            ).status_code,
            404,
        )
        # Draft edition rating is also excluded from competitor profile for regular members
        ayrton_prof = self.client.get(
            f"/v1/competitions/competitors/{self.ayrton.slug}/", **member_headers
        ).json()
        self.assertEqual(
            [r["year"] for r in ayrton_prof["ratings_history"]], [2026, 2026]
        )

        # Staff user: CAN preview draft edition
        staff_headers = self._auth_header(self.staff_user)
        staff_list = self.client.get("/v1/competitions/", **staff_headers).json()
        staff_years = [e["year"] for e in staff_list["competitions"][0]["editions"]]
        self.assertEqual(staff_years, [2027, 2026])
        self.assertEqual(
            self.client.get(
                "/v1/competitions/brookside-handicap/2027/", **staff_headers
            ).status_code,
            200,
        )
