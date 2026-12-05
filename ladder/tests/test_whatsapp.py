import datetime

from django.contrib.auth.models import AnonymousUser, Permission, User
from django.core.exceptions import ValidationError
from django.test import TestCase
from django.urls import reverse

from ladder.models import (
    DivisionWhatsAppGroup,
    Ladder,
    LadderSubscription,
    League,
    Player,
    Result,
    Season,
)
from ladder.services.whatsapp import (
    bulk_import_whatsapp_links,
    get_user_active_division_whatsapp_url,
    normalize_and_validate_whatsapp_url,
    parse_bulk_whatsapp_links,
)


class WhatsAppValidatorAndBulkImportTests(TestCase):
    def test_normalize_and_validate_whatsapp_url_strips_tracking_and_normalizes(self):
        self.assertEqual(
            normalize_and_validate_whatsapp_url(
                "  https://chat.whatsapp.com/TestCode123/?s=cl&p=a&iam=2#frag  "
            ),
            "https://chat.whatsapp.com/TestCode123",
        )
        self.assertEqual(
            normalize_and_validate_whatsapp_url(
                "HTTPS://CHAT.WHATSAPP.COM/invite/AbC_12-x/"
            ),
            "https://chat.whatsapp.com/AbC_12-x",
        )
        self.assertEqual(normalize_and_validate_whatsapp_url("   "), "")

    def test_normalize_and_validate_whatsapp_url_rejects_invalid_urls(self):
        bad_urls = [
            "http://chat.whatsapp.com/TestCode123",
            "https://whatsapp.com/TestCode123",
            "https://evil.example/chat.whatsapp.com/TestCode123",
            "https://chat.whatsapp.com/",
            "https://chat.whatsapp.com/invite",
            "https://chat.whatsapp.com/invite/",
            "https://chat.whatsapp.com/extra/path",
            "https://chat.whatsapp.com/bad!code",
            "[https://chat.whatsapp.com/TestCode123](https://chat.whatsapp.com/TestCode123)",
        ]
        for url in bad_urls:
            with self.subTest(url=url), self.assertRaises(ValidationError):
                normalize_and_validate_whatsapp_url(url)

    def test_model_clean_strips_params_and_validates_division_number(self):
        group = DivisionWhatsAppGroup(
            division_number=3,
            invite_url="https://chat.whatsapp.com/TestDiv3?s=cl&p=a&iam=2",
        )
        group.full_clean()
        self.assertEqual(group.invite_url, "https://chat.whatsapp.com/TestDiv3")

        zero_div = DivisionWhatsAppGroup(
            division_number=0,
            invite_url="https://chat.whatsapp.com/TestDiv0",
        )
        with self.assertRaises(ValidationError):
            zero_div.full_clean()

        bad_url = DivisionWhatsAppGroup(
            division_number=4,
            invite_url="https://example.com/not-whatsapp",
        )
        with self.assertRaises(ValidationError):
            bad_url.full_clean()

    def test_bulk_import_parses_strips_query_params_and_upserts(self):
        DivisionWhatsAppGroup.objects.create(
            division_number=1,
            invite_url="https://chat.whatsapp.com/OldCodeDiv1",
            is_active=False,
        )

        raw = """

        1: https://chat.whatsapp.com/NewCodeDiv1?s=cl&p=a&iam=2
        2:   https://chat.whatsapp.com/NewCodeDiv2/

        19: https://chat.whatsapp.com/NewCodeDiv19?mode=r_c
        """
        result = bulk_import_whatsapp_links(raw)

        self.assertEqual(result, {"created": 2, "updated": 1, "errors": []})
        g1 = DivisionWhatsAppGroup.objects.get(division_number=1)
        g2 = DivisionWhatsAppGroup.objects.get(division_number=2)
        g19 = DivisionWhatsAppGroup.objects.get(division_number=19)
        self.assertEqual(g1.invite_url, "https://chat.whatsapp.com/NewCodeDiv1")
        self.assertTrue(g1.is_active)
        self.assertEqual(g2.invite_url, "https://chat.whatsapp.com/NewCodeDiv2")
        self.assertEqual(g19.invite_url, "https://chat.whatsapp.com/NewCodeDiv19")

    def test_bulk_import_rejects_all_atomically_on_any_invalid_line(self):
        existing = DivisionWhatsAppGroup.objects.create(
            division_number=1,
            invite_url="https://chat.whatsapp.com/ExistingDiv1",
            is_active=True,
        )

        bad_inputs = [
            "1: https://chat.whatsapp.com/NewDiv1\n2: https://bad.example/abc",
            "1: https://chat.whatsapp.com/NewDiv1\n2:",
            "1: https://chat.whatsapp.com/NewDiv1\n0: https://chat.whatsapp.com/Div0",
            "1: https://chat.whatsapp.com/NewDiv1\nabc: https://chat.whatsapp.com/DivX",
            "1: https://chat.whatsapp.com/NewDiv1\n1: https://chat.whatsapp.com/DupDiv1",
            "1: https://chat.whatsapp.com/NewDiv1\nmissing-colon",
            "   \n  \n",
        ]
        for raw in bad_inputs:
            with self.subTest(raw=raw):
                result = bulk_import_whatsapp_links(raw)
                self.assertEqual(result["created"], 0)
                self.assertEqual(result["updated"], 0)
                self.assertTrue(result["errors"])
                self.assertEqual(DivisionWhatsAppGroup.objects.count(), 1)
                existing.refresh_from_db()
                self.assertEqual(
                    existing.invite_url, "https://chat.whatsapp.com/ExistingDiv1"
                )

    def test_parse_bulk_whatsapp_links_reports_line_numbers(self):
        entries, errors = parse_bulk_whatsapp_links(
            "1: https://chat.whatsapp.com/Valid1\n\n3: not-a-url"
        )
        self.assertEqual(entries, [(1, "https://chat.whatsapp.com/Valid1")])
        self.assertEqual(len(errors), 1)
        self.assertIn("Line 3:", errors[0])


class WhatsAppAdminBulkImportViewTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.superuser = User.objects.create_superuser(
            username="admin@example.com",
            email="admin@example.com",
            password="Password123!",
        )
        cls.regular_user = User.objects.create_user(
            username="player@example.com",
            email="player@example.com",
            password="Password123!",
        )
        cls.limited_staff = User.objects.create_user(
            username="staff@example.com",
            email="staff@example.com",
            password="Password123!",
            is_staff=True,
        )
        cls.add_only_staff = User.objects.create_user(
            username="addonly@example.com",
            email="addonly@example.com",
            password="Password123!",
            is_staff=True,
        )
        add_perm = Permission.objects.get(
            codename="add_divisionwhatsappgroup",
            content_type__app_label="ladder",
        )
        cls.add_only_staff.user_permissions.add(add_perm)

    def test_changelist_and_bulk_import_flow_for_superuser(self):
        self.client.force_login(self.superuser)
        changelist_url = reverse("admin:ladder_divisionwhatsappgroup_changelist")
        bulk_url = reverse("admin:ladder_divisionwhatsappgroup_bulk_import")

        list_resp = self.client.get(changelist_url)
        self.assertEqual(list_resp.status_code, 200)
        self.assertContains(list_resp, bulk_url)

        get_resp = self.client.get(bulk_url)
        self.assertEqual(get_resp.status_code, 200)

        # Bad paste is rejected atomically and preserves input
        bad_payload = (
            "1: https://chat.whatsapp.com/ValidDiv1\n"
            "2: https://invalid.example.com/nope"
        )
        bad_resp = self.client.post(bulk_url, {"links": bad_payload})
        self.assertEqual(bad_resp.status_code, 200)
        self.assertContains(bad_resp, "Line 2:")
        self.assertContains(bad_resp, "https://chat.whatsapp.com/ValidDiv1")
        self.assertEqual(DivisionWhatsAppGroup.objects.count(), 0)

        # Valid paste imports and shows flash summary on changelist
        good_payload = (
            "1: https://chat.whatsapp.com/TestDiv1?s=cl&p=a\n"
            "2: https://chat.whatsapp.com/TestDiv2"
        )
        good_resp = self.client.post(bulk_url, {"links": good_payload}, follow=True)
        self.assertRedirects(good_resp, changelist_url)
        self.assertContains(good_resp, "2 created, 0 updated")
        self.assertEqual(
            DivisionWhatsAppGroup.objects.get(division_number=1).invite_url,
            "https://chat.whatsapp.com/TestDiv1",
        )

    def test_bulk_import_requires_staff_and_model_permissions(self):
        bulk_url = reverse("admin:ladder_divisionwhatsappgroup_bulk_import")

        # Anonymous -> redirected to admin login
        anon_resp = self.client.get(bulk_url)
        self.assertEqual(anon_resp.status_code, 302)

        # Regular non-staff user -> redirected to admin login
        self.client.force_login(self.regular_user)
        user_resp = self.client.post(
            bulk_url, {"links": "1: https://chat.whatsapp.com/TestDiv1"}
        )
        self.assertEqual(user_resp.status_code, 302)

        # Staff without add/change permission -> 403
        self.client.force_login(self.limited_staff)
        staff_resp = self.client.post(
            bulk_url, {"links": "1: https://chat.whatsapp.com/TestDiv1"}
        )
        self.assertEqual(staff_resp.status_code, 403)

        # Staff with add-only permission (missing change) -> 403
        self.client.force_login(self.add_only_staff)
        add_only_resp = self.client.post(
            bulk_url, {"links": "1: https://chat.whatsapp.com/TestDiv1"}
        )
        self.assertEqual(add_only_resp.status_code, 403)
        self.assertEqual(DivisionWhatsAppGroup.objects.count(), 0)


class WhatsAppEligibilityAndLegacyViewsTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        Result.objects.all().delete()
        League.objects.all().delete()
        Ladder.objects.all().delete()
        Season.objects.all().delete()
        Player.objects.all().delete()
        DivisionWhatsAppGroup.objects.all().delete()

        cls.user_div1 = User.objects.create_user(
            username="div1@example.com", email="div1@example.com", password="Password123!"
        )
        cls.user_former = User.objects.create_user(
            username="former@example.com",
            email="former@example.com",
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

        # Subscribe Div 1 user to Div 2 emails to confirm subscription alone never grants WhatsApp access.
        LadderSubscription.objects.create(
            user=cls.user_div1, ladder=cls.ladder_c2, subscribed_at=today
        )

        cls.url_div1 = "https://chat.whatsapp.com/TestInviteDiv1"
        cls.url_div2 = "https://chat.whatsapp.com/TestInviteDiv2"
        cls.group1 = DivisionWhatsAppGroup.objects.create(
            division_number=1, invite_url=cls.url_div1, is_active=True
        )
        cls.group2 = DivisionWhatsAppGroup.objects.create(
            division_number=2, invite_url=cls.url_div2, is_active=True
        )

    def test_eligibility_helper_rules(self):
        # Unauthenticated
        self.assertIsNone(get_user_active_division_whatsapp_url(None, self.ladder_c1))
        self.assertIsNone(
            get_user_active_division_whatsapp_url(AnonymousUser(), self.ladder_c1)
        )

        # Eligible active member in open published round
        self.assertEqual(
            get_user_active_division_whatsapp_url(self.user_div1, self.ladder_c1),
            self.url_div1,
        )

        # Member viewing another division (even with email subscription) -> None
        self.assertIsNone(
            get_user_active_division_whatsapp_url(self.user_div1, self.ladder_c2)
        )

        # Member viewing historical round same division -> None
        self.assertIsNone(
            get_user_active_division_whatsapp_url(self.user_div1, self.ladder_o1)
        )

        # Non-member superuser -> None
        self.assertIsNone(
            get_user_active_division_whatsapp_url(self.superuser, self.ladder_c1)
        )

        # Draft round even for member superuser -> None
        self.assertIsNone(
            get_user_active_division_whatsapp_url(self.superuser, self.ladder_draft1)
        )

        # Inactive group -> None
        self.group1.is_active = False
        self.group1.save(update_fields=["is_active"])
        self.assertIsNone(
            get_user_active_division_whatsapp_url(self.user_div1, self.ladder_c1)
        )
        self.group1.is_active = True
        self.group1.save(update_fields=["is_active"])

        # Blank URL -> None
        self.group1.invite_url = ""
        self.group1.save(update_fields=["invite_url"])
        self.assertIsNone(
            get_user_active_division_whatsapp_url(self.user_div1, self.ladder_c1)
        )
        self.group1.invite_url = self.url_div1
        self.group1.save(update_fields=["invite_url"])

        # Closed current round (end_date < today) -> None
        orig_end = self.season_current.end_date
        try:
            self.season_current.end_date = datetime.date.today() - datetime.timedelta(
                days=1
            )
            self.season_current.save(update_fields=["end_date"])
            self.ladder_c1.refresh_from_db()
            self.assertIsNone(
                get_user_active_division_whatsapp_url(self.user_div1, self.ladder_c1)
            )
        finally:
            self.season_current.end_date = orig_end
            self.season_current.save(update_fields=["end_date"])

    def test_legacy_division_table_view_visibility(self):
        div1_url = reverse(
            "ladder",
            args=[
                self.season_current.start_date.year,
                self.season_current.season_round,
                1,
            ],
        )
        div2_url = reverse(
            "ladder",
            args=[
                self.season_current.start_date.year,
                self.season_current.season_round,
                2,
            ],
        )
        old_div1_url = reverse(
            "ladder",
            args=[self.season_old.start_date.year, self.season_old.season_round, 1],
        )

        # Anonymous never sees WhatsApp URL
        anon_resp = self.client.get(div1_url)
        self.assertEqual(anon_resp.status_code, 200)
        self.assertNotContains(anon_resp, self.url_div1)

        # Eligible active Div 1 member sees Div 1 link with safe link attrs
        self.client.force_login(self.user_div1)
        member_resp = self.client.get(div1_url)
        self.assertEqual(member_resp.status_code, 200)
        self.assertContains(member_resp, self.url_div1)
        self.assertContains(member_resp, 'target="_blank"')
        self.assertContains(member_resp, 'rel="noopener noreferrer"')

        # Div 1 member viewing Div 2 or historical Div 1 never sees WhatsApp URL
        other_div_resp = self.client.get(div2_url)
        self.assertEqual(other_div_resp.status_code, 200)
        self.assertNotContains(other_div_resp, self.url_div2)
        self.assertNotContains(other_div_resp, self.url_div1)

        old_resp = self.client.get(old_div1_url)
        self.assertEqual(old_resp.status_code, 200)
        self.assertNotContains(old_resp, self.url_div1)

    def test_legacy_result_entry_and_account_visibility(self):
        entry_url = reverse("result_entry")
        entry_add_url = reverse("result_entry_add")
        account_url = reverse("account")

        # Eligible active member sees link on result entry, invalid POST, and account
        self.client.force_login(self.user_div1)
        entry_resp = self.client.get(entry_url)
        self.assertEqual(entry_resp.status_code, 200)
        self.assertContains(entry_resp, self.url_div1)

        invalid_post_resp = self.client.post(entry_add_url, {})
        self.assertEqual(invalid_post_resp.status_code, 200)
        self.assertContains(invalid_post_resp, self.url_div1)

        acct_resp = self.client.get(account_url)
        self.assertEqual(acct_resp.status_code, 200)
        self.assertContains(acct_resp, self.url_div1)

        # Former player (in historical Div 1 only) gets old ladder on /result/entry/
        # and must NOT receive current Div 1 WhatsApp URL on /result/entry/ or /account/
        self.client.force_login(self.user_former)
        former_entry_resp = self.client.get(entry_url)
        self.assertEqual(former_entry_resp.status_code, 200)
        self.assertNotContains(former_entry_resp, self.url_div1)

        former_acct_resp = self.client.get(account_url)
        self.assertEqual(former_acct_resp.status_code, 200)
        self.assertNotContains(former_acct_resp, self.url_div1)

        # Closed round hides WhatsApp link everywhere
        self.client.force_login(self.user_div1)
        orig_end = self.season_current.end_date
        try:
            self.season_current.end_date = datetime.date.today() - datetime.timedelta(
                days=1
            )
            self.season_current.save(update_fields=["end_date"])

            closed_entry = self.client.get(entry_url)
            self.assertEqual(closed_entry.status_code, 200)
            self.assertNotContains(closed_entry, self.url_div1)

            closed_acct = self.client.get(account_url)
            self.assertEqual(closed_acct.status_code, 200)
            self.assertNotContains(closed_acct, self.url_div1)
        finally:
            self.season_current.end_date = orig_end
            self.season_current.save(update_fields=["end_date"])
