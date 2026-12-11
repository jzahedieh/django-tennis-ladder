import datetime

from django.contrib.auth.models import User
from django.core import mail
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from api.auth import create_access_token, hash_refresh_token
from api.models import DevicePushToken, RefreshToken
from competitions.models import (
    Competition,
    CompetitionEdition,
    Competitor,
    CompetitorAlias,
    Draw,
    DrawEntrant,
    DrawEntrantMember,
)
from competitions.services.identity_admin import anonymize_competitors
from ladder.models import (
    AccountDeletionRequest,
    Ladder,
    LadderSubscription,
    League,
    Player,
    Prospect,
    Result,
    Season,
)
from ladder.services.account_deletion import (
    ACCOUNT_DELETION_NOTIFY_EMAIL,
    process_account_deletion_request,
)
from ladder.services.player import PlayerStatsService
from ladder.services.stats import ClubStatsService


class LegalPagesAndDeletionQueueTests(TestCase):
    def setUp(self):
        self.season = Season.objects.create(
            name="2026 Round 1",
            start_date=datetime.date(2026, 1, 1),
            end_date=datetime.date(2026, 12, 31),
            season_round=1,
            is_draft=False,
        )
        self.ladder = Ladder.objects.create(
            season=self.season,
            division=1,
            ladder_type="Singles",
        )
        self.user = User.objects.create_user(
            username="andy@example.com",
            email="andy@example.com",
            password="StrongPassword123!",
            first_name="Andy",
            last_name="Murray",
        )
        self.player = Player.objects.create(
            first_name="Andy",
            last_name="Murray",
            user=self.user,
        )
        self.opponent = Player.objects.create(
            first_name="Tim",
            last_name="Henman",
        )
        League.objects.create(ladder=self.ladder, player=self.player, sort_order=10)
        League.objects.create(ladder=self.ladder, player=self.opponent, sort_order=20)
        Result.objects.create(
            ladder=self.ladder,
            player=self.player,
            opponent=self.opponent,
            result=9,
            date_added=datetime.date(2026, 2, 1),
            entered_by=self.user,
        )
        Result.objects.create(
            ladder=self.ladder,
            player=self.opponent,
            opponent=self.player,
            result=6,
            date_added=datetime.date(2026, 2, 1),
            entered_by=self.user,
        )

    def test_legal_pages_public_and_linked(self):
        for path in ("/privacy/", "/terms/", "/delete-account/"):
            resp = self.client.get(path)
            self.assertEqual(resp.status_code, 200)

        for short_path in ("/privacy", "/terms", "/delete-account"):
            resp = self.client.get(short_path)
            self.assertEqual(resp.status_code, 301)
            followed = self.client.get(short_path, follow=True)
            self.assertEqual(followed.status_code, 200)

        home = self.client.get(reverse("index"))
        self.assertContains(home, reverse("privacy_policy"))
        self.assertContains(home, reverse("terms_and_conditions"))
        self.assertContains(home, reverse("delete_account"))

        self.client.force_login(self.user)
        account_resp = self.client.get(reverse("account"))
        self.assertContains(account_resp, reverse("delete_account"))
        self.assertContains(account_resp, reverse("privacy_policy"))
        self.assertContains(account_resp, reverse("terms_and_conditions"))

    def test_unauthenticated_deletion_submission_idempotent_non_enumerating(self):
        mail.outbox.clear()

        resp = self.client.post(
            reverse("delete_account"),
            {
                "email": "  ANDY@example.com ",
                "full_name": "Andy Murray",
                "reason": "Moving club",
                "confirm": "on",
            },
        )
        self.assertRedirects(resp, f"{reverse('delete_account')}?submitted=1")
        self.assertEqual(AccountDeletionRequest.objects.count(), 1)
        req = AccountDeletionRequest.objects.first()
        self.assertEqual(req.email, "andy@example.com")
        self.assertIsNone(req.user)
        self.assertFalse(req.submitted_authenticated)
        self.assertEqual(req.status, AccountDeletionRequest.Status.PENDING)
        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual(mail.outbox[0].to, [ACCOUNT_DELETION_NOTIFY_EMAIL])

        # Duplicate pending submission for same email is idempotent
        dup_resp = self.client.post(
            reverse("delete_account"),
            {
                "email": "andy@example.com",
                "confirm": "on",
            },
        )
        self.assertRedirects(dup_resp, f"{reverse('delete_account')}?submitted=1")
        self.assertEqual(AccountDeletionRequest.objects.count(), 1)
        self.assertEqual(len(mail.outbox), 1)

        # Non-existent email produces identical response to avoid enumeration
        unknown_resp = self.client.post(
            reverse("delete_account"),
            {
                "email": "unknown@example.com",
                "confirm": "on",
            },
            follow=True,
        )
        self.assertEqual(unknown_resp.status_code, 200)
        self.assertContains(unknown_resp, "Deletion Request Received")
        self.assertEqual(AccountDeletionRequest.objects.count(), 2)

    def test_honeypot_and_missing_confirm_validation(self):
        mail.outbox.clear()

        honeypot_resp = self.client.post(
            reverse("delete_account"),
            {
                "email": "bot@example.com",
                "confirm": "on",
                "website": "https://spam.example",
            },
        )
        self.assertRedirects(
            honeypot_resp, f"{reverse('delete_account')}?submitted=1"
        )
        self.assertEqual(AccountDeletionRequest.objects.count(), 0)
        self.assertEqual(len(mail.outbox), 0)

        invalid_resp = self.client.post(
            reverse("delete_account"),
            {
                "email": "andy@example.com",
            },
        )
        self.assertEqual(invalid_resp.status_code, 200)
        self.assertContains(invalid_resp, "is-invalid")
        self.assertEqual(AccountDeletionRequest.objects.count(), 0)

    def test_authenticated_deletion_submission_enforces_user_email_and_pending_banner(self):
        self.client.force_login(self.user)
        resp = self.client.post(
            reverse("delete_account"),
            {
                "email": "someoneelse@example.com",
                "reason": "Please remove my login",
                "confirm": "on",
            },
        )
        self.assertRedirects(resp, f"{reverse('delete_account')}?submitted=1")
        req = AccountDeletionRequest.objects.get()
        self.assertEqual(req.user_id, self.user.id)
        self.assertEqual(req.email, "andy@example.com")
        self.assertTrue(req.submitted_authenticated)

        get_resp = self.client.get(reverse("delete_account"))
        self.assertContains(get_resp, "Pending Deletion Request Already Queued")

    def test_player_anonymization_behavior_across_search_profiles_and_stats(self):
        self.player.is_anonymized = True
        self.player.save()
        self.player.refresh_from_db()

        self.assertEqual(self.player.full_name(authenticated=True), "Former Member")
        self.assertEqual(self.player.full_name(authenticated=False), "Former Member")
        self.assertEqual(self.player.slug, f"former-member-{self.player.pk}")

        self.assertEqual(
            PlayerStatsService.search_players("Andy", authenticated=True), []
        )
        self.assertEqual(
            PlayerStatsService.autocomplete_players("Andy", authenticated=True), []
        )

        opp_profile = PlayerStatsService.get_player_profile(
            self.opponent, authenticated=True
        )
        self.assertEqual(opp_profile["head"][0]["opponent_name"], "Former Member")

        # Add a second victory so rivalries leaderboard threshold (>=2 matches) triggers
        season2 = Season.objects.create(
            name="2026 Round 2",
            start_date=datetime.date(2026, 3, 1),
            end_date=datetime.date(2026, 6, 30),
            season_round=2,
            is_draft=False,
        )
        ladder2 = Ladder.objects.create(
            season=season2, division=1, ladder_type="Singles"
        )
        League.objects.create(ladder=ladder2, player=self.player, sort_order=10)
        League.objects.create(ladder=ladder2, player=self.opponent, sort_order=20)
        Result.objects.create(
            ladder=ladder2,
            player=self.player,
            opponent=self.opponent,
            result=9,
            date_added=datetime.date(2026, 4, 1),
        )
        Result.objects.create(
            ladder=ladder2,
            player=self.opponent,
            opponent=self.player,
            result=5,
            date_added=datetime.date(2026, 4, 1),
        )

        stats = ClubStatsService.get_club_stats(period="all", authenticated=True)
        for board_name in ("most_won", "most_played", "most_points", "best_centile"):
            names = {row["player_name"] for row in stats["leaderboards"][board_name]}
            self.assertIn("Former Member", names)
            self.assertNotIn("Andy Murray", names)

        rivalry_names = {
            (r["player_a_name"], r["player_b_name"])
            for r in stats["leaderboards"]["top_rivalries"]
        }
        self.assertTrue(
            any("Former Member" in pair for pair in rivalry_names),
            rivalry_names,
        )
        self.assertFalse(
            any("Andy Murray" in pair for pair in rivalry_names),
            rivalry_names,
        )

    def test_anonymize_competitors_updates_slug(self):
        comp = Competitor.objects.create(first_name="Laura", last_name="Robson")
        self.assertFalse(comp.slug.startswith("former-member-"))
        updated = anonymize_competitors(Competitor.objects.filter(pk=comp.pk))
        self.assertEqual(updated, 1)
        comp.refresh_from_db()
        self.assertTrue(comp.is_anonymized)
        self.assertEqual(comp.slug, f"former-member-{comp.pk}")

    def test_process_account_deletion_request_end_to_end(self):
        staff = User.objects.create_superuser(
            username="admin_user",
            email="admin@example.com",
            password="AdminPassword123!",
        )
        RefreshToken.objects.create(
            user=self.user,
            token_hash=hash_refresh_token("refresh-secret-token"),
            device_label="Pixel",
            expires_at=timezone.now() + datetime.timedelta(days=30),
        )
        DevicePushToken.objects.create(
            user=self.user,
            expo_push_token="ExponentPushToken[abc123]",
            platform=DevicePushToken.Platform.ANDROID,
        )
        LadderSubscription.objects.create(
            ladder=self.ladder,
            user=self.user,
            subscribed_at=datetime.date(2026, 1, 5),
        )
        Prospect.objects.create(
            first_name="Andy",
            last_name="Murray",
            email="ANDY@example.com",
            status=Prospect.Status.ADDED,
        )

        partner_comp = Competitor.objects.create(first_name="Jamie", last_name="Murray")
        comp = Competitor.objects.create(
            first_name="Andy",
            last_name="Murray",
            ladder_player=self.player,
            user=self.user,
        )
        CompetitorAlias.objects.create(
            competitor=comp,
            raw_name="Andy Murray",
            normalized_name="andy murray",
            source=CompetitorAlias.Source.MANUAL,
        )
        competition = Competition.objects.create(
            name="Club Championships",
            slug="club-championships",
            competition_type=Competition.CompetitionType.CHAMPIONSHIP,
        )
        edition = CompetitionEdition.objects.create(
            competition=competition,
            year=2026,
            slug="2026",
            name="Club Championships 2026",
            is_public=True,
        )
        draw = Draw.objects.create(
            edition=edition,
            name="Men's Doubles",
            slug="mens-doubles",
            is_doubles=True,
        )
        entrant = DrawEntrant.objects.create(
            draw=draw,
            raw_label="Andy Murray & Jamie Murray",
        )
        member_target = DrawEntrantMember.objects.create(
            entrant=entrant,
            competitor=comp,
            slot=1,
            raw_name="Andy Murray",
        )
        member_partner = DrawEntrantMember.objects.create(
            entrant=entrant,
            competitor=partner_comp,
            slot=2,
            raw_name="Jamie Murray",
        )

        access_token, _ = create_access_token(self.user)
        req = AccountDeletionRequest.objects.create(
            user=self.user,
            email="andy@example.com",
            full_name="Andy Murray",
            reason="Leaving club",
            submitted_authenticated=True,
        )

        outcome = process_account_deletion_request(req, processed_by=staff)
        self.assertEqual(outcome["status"], "completed")
        self.assertEqual(outcome["players_anonymized"], 1)
        self.assertEqual(outcome["competitors_anonymized"], 1)

        self.user.refresh_from_db()
        self.assertFalse(self.user.is_active)
        self.assertFalse(self.user.has_usable_password())
        self.assertEqual(self.user.email, "")
        self.assertEqual(self.user.first_name, "Former")
        self.assertEqual(self.user.last_name, "Member")
        self.assertEqual(self.user.username, f"former-member-{self.user.pk}")

        # API JWT access fails for deactivated user
        api_resp = self.client.get(
            "/v1/account/",
            HTTP_AUTHORIZATION=f"Bearer {access_token}",
        )
        self.assertEqual(api_resp.status_code, 401)
        self.assertFalse(
            self.client.login(username="andy@example.com", password="StrongPassword123!")
        )

        self.assertEqual(RefreshToken.objects.filter(user=self.user).count(), 0)
        self.assertEqual(DevicePushToken.objects.filter(user=self.user).count(), 0)
        self.assertEqual(LadderSubscription.objects.filter(user=self.user).count(), 0)
        self.assertEqual(Prospect.objects.filter(email__iexact="andy@example.com").count(), 0)
        self.assertEqual(CompetitorAlias.objects.filter(competitor=comp).count(), 0)

        self.player.refresh_from_db()
        self.assertTrue(self.player.is_anonymized)
        self.assertEqual(self.player.first_name, "Former")
        self.assertEqual(self.player.last_name, "Member")
        self.assertIsNone(self.player.user)
        self.assertEqual(self.player.slug, f"former-member-{self.player.pk}")

        comp.refresh_from_db()
        self.assertTrue(comp.is_anonymized)
        self.assertEqual(comp.first_name, "Former")
        self.assertEqual(comp.last_name, "Member")
        self.assertIsNone(comp.user)
        self.assertEqual(comp.slug, f"former-member-{comp.pk}")

        member_target.refresh_from_db()
        member_partner.refresh_from_db()
        entrant.refresh_from_db()
        self.assertEqual(member_target.raw_name, "Former Member")
        self.assertEqual(member_partner.raw_name, "Jamie Murray")
        self.assertEqual(entrant.raw_label, "Former Member & Jamie Murray")

        # Historical match & league records remain intact under Former Member
        self.assertEqual(League.objects.filter(player=self.player).count(), 1)
        self.assertEqual(Result.objects.filter(player=self.player).count(), 1)
        self.assertFalse(
            Result.objects.filter(ladder=self.ladder, entered_by__isnull=False).exists()
        )

        req.refresh_from_db()
        self.assertEqual(req.status, AccountDeletionRequest.Status.COMPLETED)
        self.assertEqual(req.processed_by, staff)
        self.assertIsNotNone(req.processed_at)
        self.assertEqual(req.email, f"deleted-request-{req.pk}@redacted.invalid")
        self.assertEqual(req.full_name, "")
        self.assertEqual(req.reason, "")
        self.assertIn("Deactivated user", req.processing_summary)

    def test_admin_actions_and_staff_safety_guards(self):
        staff = User.objects.create_superuser(
            username="superadmin",
            email="superadmin@example.com",
            password="AdminPassword123!",
        )
        self.client.force_login(staff)

        staff_req = AccountDeletionRequest.objects.create(
            user=staff,
            email="superadmin@example.com",
        )
        unmatched_req = AccountDeletionRequest.objects.create(
            email="nobody@example.com",
        )
        reject_req = AccountDeletionRequest.objects.create(
            email="rejectme@example.com",
        )
        valid_req = AccountDeletionRequest.objects.create(
            email="andy@example.com",
        )

        changelist_url = reverse("admin:ladder_accountdeletionrequest_changelist")
        resp = self.client.post(
            changelist_url,
            {
                "action": "process_selected_requests",
                "_selected_action": [str(staff_req.pk), str(unmatched_req.pk), str(valid_req.pk)],
            },
            follow=True,
        )
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, "Processed 1 account deletion request(s).")
        self.assertContains(resp, "Skipped 1 request(s): no matching user found.")
        self.assertContains(
            resp,
            "Skipped 1 request(s): staff/superuser accounts require manual review.",
        )

        staff.refresh_from_db()
        self.assertTrue(staff.is_active)
        staff_req.refresh_from_db()
        unmatched_req.refresh_from_db()
        valid_req.refresh_from_db()
        self.assertEqual(staff_req.status, AccountDeletionRequest.Status.PENDING)
        self.assertEqual(unmatched_req.status, AccountDeletionRequest.Status.PENDING)
        self.assertEqual(valid_req.status, AccountDeletionRequest.Status.COMPLETED)

        reject_resp = self.client.post(
            changelist_url,
            {
                "action": "reject_selected_requests",
                "_selected_action": [str(reject_req.pk)],
            },
            follow=True,
        )
        self.assertEqual(reject_resp.status_code, 200)
        self.assertContains(reject_resp, "Marked 1 request(s) as Rejected.")
        reject_req.refresh_from_db()
        self.assertEqual(reject_req.status, AccountDeletionRequest.Status.REJECTED)

        player_admin_resp = self.client.post(
            reverse("admin:ladder_player_changelist"),
            {
                "action": "anonymize_selected_players",
                "_selected_action": [str(self.opponent.pk)],
            },
            follow=True,
        )
        self.assertEqual(player_admin_resp.status_code, 200)
        self.assertContains(player_admin_resp, "Anonymized 1 player(s).")
        self.opponent.refresh_from_db()
        self.assertTrue(self.opponent.is_anonymized)
        self.assertEqual(self.opponent.slug, f"former-member-{self.opponent.pk}")
