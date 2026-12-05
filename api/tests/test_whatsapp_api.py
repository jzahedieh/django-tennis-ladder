import datetime

from django.contrib.auth.models import User
from django.test import TestCase

from api.auth import create_access_token
from ladder.models import (
    DivisionWhatsAppGroup,
    Ladder,
    LadderSubscription,
    League,
    Player,
    Result,
    Season,
)


class WhatsAppApiTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        Result.objects.all().delete()
        League.objects.all().delete()
        Ladder.objects.all().delete()
        Season.objects.all().delete()
        Player.objects.all().delete()
        DivisionWhatsAppGroup.objects.all().delete()

        cls.user_div1 = User.objects.create_user(
            username="div1@example.com",
            email="div1@example.com",
            password="Password123!",
        )
        cls.user_former = User.objects.create_user(
            username="former@example.com",
            email="former@example.com",
            password="Password123!",
        )
        cls.unlinked_user = User.objects.create_user(
            username="nolink@example.com",
            email="nolink@example.com",
            password="Password123!",
        )
        cls.superuser = User.objects.create_superuser(
            username="admin@example.com",
            email="admin@example.com",
            password="Password123!",
        )

        cls.player_div1 = Player.objects.create(
            first_name="Alice", last_name="Smith", user=cls.user_div1
        )
        cls.player_opp = Player.objects.create(first_name="Bob", last_name="Jones")
        cls.player_former = Player.objects.create(
            first_name="Cara", last_name="Old", user=cls.user_former
        )
        cls.player_super = Player.objects.create(
            first_name="Admin", last_name="Draft", user=cls.superuser
        )

        today = datetime.date.today()
        cls.season_old = Season.objects.create(
            name="2024 Round 1",
            start_date=datetime.date(2024, 1, 10),
            end_date=datetime.date(2024, 3, 20),
            season_round=1,
            is_draft=False,
        )
        cls.season_current = Season.objects.create(
            name="2026 Round 1",
            start_date=today - datetime.timedelta(days=10),
            end_date=today + datetime.timedelta(days=30),
            season_round=1,
            is_draft=False,
        )
        cls.season_draft = Season.objects.create(
            name="2026 Round 2 Draft",
            start_date=today + datetime.timedelta(days=40),
            end_date=today + datetime.timedelta(days=80),
            season_round=2,
            is_draft=True,
        )

        cls.ladder_c1 = Ladder.objects.create(
            season=cls.season_current, division=1, ladder_type="First to 9"
        )
        cls.ladder_c2 = Ladder.objects.create(
            season=cls.season_current, division=2, ladder_type="First to 9"
        )
        cls.ladder_o1 = Ladder.objects.create(
            season=cls.season_old, division=1, ladder_type="First to 9"
        )
        cls.ladder_draft1 = Ladder.objects.create(
            season=cls.season_draft, division=1, ladder_type="First to 9"
        )

        League.objects.create(ladder=cls.ladder_c1, player=cls.player_div1, sort_order=10)
        League.objects.create(ladder=cls.ladder_c1, player=cls.player_opp, sort_order=20)
        League.objects.create(ladder=cls.ladder_c2, player=cls.player_opp, sort_order=10)
        League.objects.create(ladder=cls.ladder_o1, player=cls.player_div1, sort_order=10)
        League.objects.create(ladder=cls.ladder_o1, player=cls.player_former, sort_order=20)
        League.objects.create(ladder=cls.ladder_draft1, player=cls.player_super, sort_order=10)

        LadderSubscription.objects.create(
            user=cls.user_div1, ladder=cls.ladder_c2, subscribed_at=today
        )

        cls.url_div1 = "https://chat.whatsapp.com/ApiTestDiv1"
        cls.url_div2 = "https://chat.whatsapp.com/ApiTestDiv2"
        cls.group1 = DivisionWhatsAppGroup.objects.create(
            division_number=1, invite_url=cls.url_div1, is_active=True
        )
        cls.group2 = DivisionWhatsAppGroup.objects.create(
            division_number=2, invite_url=cls.url_div2, is_active=True
        )

    def _auth_header(self, user):
        token, _ = create_access_token(user)
        return {"HTTP_AUTHORIZATION": f"Bearer {token}"}

    def test_current_overview_whatsapp_url(self):
        anon = self.client.get("/v1/ladder/seasons/current/overview")
        self.assertEqual(anon.status_code, 200)
        self.assertIsNone(anon.json()["my_division"])
        self.assertNotIn(self.url_div1, anon.content.decode("utf-8"))

        authed = self.client.get(
            "/v1/ladder/seasons/current/overview",
            **self._auth_header(self.user_div1),
        )
        self.assertEqual(authed.status_code, 200)
        self.assertEqual(
            authed.json()["my_division"]["whatsapp_invite_url"],
            self.url_div1,
        )

        self.group1.is_active = False
        self.group1.save(update_fields=["is_active"])
        inactive = self.client.get(
            "/v1/ladder/seasons/current/overview",
            **self._auth_header(self.user_div1),
        )
        self.assertIsNone(inactive.json()["my_division"]["whatsapp_invite_url"])
        self.group1.is_active = True
        self.group1.save(update_fields=["is_active"])

        orig_end = self.season_current.end_date
        try:
            self.season_current.end_date = datetime.date.today() - datetime.timedelta(
                days=1
            )
            self.season_current.save(update_fields=["end_date"])
            closed = self.client.get(
                "/v1/ladder/seasons/current/overview",
                **self._auth_header(self.user_div1),
            )
            self.assertIsNone(closed.json()["my_division"]["whatsapp_invite_url"])
        finally:
            self.season_current.end_date = orig_end
            self.season_current.save(update_fields=["end_date"])

    def test_division_detail_whatsapp_url(self):
        y = self.season_current.start_date.year
        r = self.season_current.season_round
        old_y = self.season_old.start_date.year
        old_r = self.season_old.season_round
        draft_y = self.season_draft.start_date.year
        draft_r = self.season_draft.season_round

        anon = self.client.get(f"/v1/ladder/seasons/{y}/round/{r}/division/1/")
        self.assertEqual(anon.status_code, 200)
        self.assertIsNone(anon.json()["whatsapp_invite_url"])
        self.assertNotIn(self.url_div1, anon.content.decode("utf-8"))

        own = self.client.get(
            f"/v1/ladder/seasons/{y}/round/{r}/division/1/",
            **self._auth_header(self.user_div1),
        )
        self.assertEqual(own.status_code, 200)
        self.assertEqual(own.json()["whatsapp_invite_url"], self.url_div1)

        other = self.client.get(
            f"/v1/ladder/seasons/{y}/round/{r}/division/2/",
            **self._auth_header(self.user_div1),
        )
        self.assertEqual(other.status_code, 200)
        self.assertIsNone(other.json()["whatsapp_invite_url"])

        historical = self.client.get(
            f"/v1/ladder/seasons/{old_y}/round/{old_r}/division/1/",
            **self._auth_header(self.user_div1),
        )
        self.assertEqual(historical.status_code, 200)
        self.assertIsNone(historical.json()["whatsapp_invite_url"])

        draft = self.client.get(
            f"/v1/ladder/seasons/{draft_y}/round/{draft_r}/division/1/",
            **self._auth_header(self.superuser),
        )
        self.assertEqual(draft.status_code, 200)
        self.assertIsNone(draft.json()["whatsapp_invite_url"])

        orig_end = self.season_current.end_date
        try:
            self.season_current.end_date = datetime.date.today() - datetime.timedelta(
                days=1
            )
            self.season_current.save(update_fields=["end_date"])
            closed = self.client.get(
                f"/v1/ladder/seasons/{y}/round/{r}/division/1/",
                **self._auth_header(self.user_div1),
            )
            self.assertIsNone(closed.json()["whatsapp_invite_url"])
        finally:
            self.season_current.end_date = orig_end
            self.season_current.save(update_fields=["end_date"])

    def test_result_entry_and_account_whatsapp_url(self):
        # Eligible active member
        entry_resp = self.client.get(
            "/v1/ladder/results/entry/",
            **self._auth_header(self.user_div1),
        )
        self.assertEqual(entry_resp.status_code, 200)
        self.assertEqual(entry_resp.json()["whatsapp_invite_url"], self.url_div1)

        acct_resp = self.client.get(
            "/v1/account/",
            **self._auth_header(self.user_div1),
        )
        self.assertEqual(acct_resp.status_code, 200)
        self.assertEqual(acct_resp.json()["whatsapp_invite_url"], self.url_div1)

        # Former player: get_active_ladder_for_user returns old Div 1, must NOT leak URL
        former_entry = self.client.get(
            "/v1/ladder/results/entry/",
            **self._auth_header(self.user_former),
        )
        self.assertEqual(former_entry.status_code, 200)
        self.assertTrue(former_entry.json()["has_active_ladder"])
        self.assertIsNone(former_entry.json()["whatsapp_invite_url"])

        former_acct = self.client.get(
            "/v1/account/",
            **self._auth_header(self.user_former),
        )
        self.assertEqual(former_acct.status_code, 200)
        self.assertIsNone(former_acct.json()["whatsapp_invite_url"])

        # Unlinked user
        unlinked_entry = self.client.get(
            "/v1/ladder/results/entry/",
            **self._auth_header(self.unlinked_user),
        )
        self.assertEqual(unlinked_entry.status_code, 200)
        self.assertFalse(unlinked_entry.json()["has_active_ladder"])
        self.assertIsNone(unlinked_entry.json()["whatsapp_invite_url"])

        # Closed round
        orig_end = self.season_current.end_date
        try:
            self.season_current.end_date = datetime.date.today() - datetime.timedelta(
                days=1
            )
            self.season_current.save(update_fields=["end_date"])

            closed_entry = self.client.get(
                "/v1/ladder/results/entry/",
                **self._auth_header(self.user_div1),
            )
            self.assertIsNone(closed_entry.json()["whatsapp_invite_url"])

            closed_acct = self.client.get(
                "/v1/account/",
                **self._auth_header(self.user_div1),
            )
            self.assertIsNone(closed_acct.json()["whatsapp_invite_url"])
        finally:
            self.season_current.end_date = orig_end
            self.season_current.save(update_fields=["end_date"])
