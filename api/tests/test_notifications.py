import datetime
import gzip
import io
import json
import threading
import urllib.error
from unittest.mock import patch

from django.contrib.auth.models import Group, User
from django.test import TestCase, override_settings
from django.utils import timezone

from api.auth import create_access_token
from api.models import DevicePushToken
from api.notifications import build_expo_message, send_push_messages
from competitions.importers.pipeline import run_import
from competitions.importers.schemas import (
    CanonicalCompetitionMeta,
    CanonicalDrawInput,
    CanonicalEditionImport,
    CanonicalEditionMeta,
    CanonicalEntrantInput,
    CanonicalMatchInput,
    CanonicalRoundInput,
)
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
from competitions.permissions import BROOKSIDE_ORGANISER_GROUP
from competitions.services.draw_builder import generate_knockout_bracket
from competitions.services.entries import withdraw_or_delete_entrant
from competitions.services.plate_builder import generate_plate_draw
from ladder.models import Ladder, LadderSubscription, League, Player, Result, Season
from ladder.services.result_entry import ResultMutationService


def _auth_header(user: User) -> dict:
    token, _ = create_access_token(user)
    return {"HTTP_AUTHORIZATION": f"Bearer {token}"}


def _make_user(username: str, first: str, last: str, *, superuser: bool = False) -> User:
    if superuser:
        return User.objects.create_superuser(
            username=username,
            email=username,
            password="Password123!",
            first_name=first,
            last_name=last,
        )
    return User.objects.create_user(
        username=username,
        email=username,
        password="Password123!",
        first_name=first,
        last_name=last,
    )


def _register_token(user: User, suffix: str, *, active: bool = True) -> DevicePushToken:
    return DevicePushToken.objects.create(
        user=user,
        expo_push_token=f"ExponentPushToken[{suffix}]",
        platform=DevicePushToken.Platform.IOS,
        is_active=active,
    )


def _create_entrant(draw: Draw, comp: Competitor, *, seed: int | None = None) -> DrawEntrant:
    ent = DrawEntrant.objects.create(
        draw=draw,
        raw_label=comp.full_display_name,
        seed=seed,
    )
    DrawEntrantMember.objects.create(
        entrant=ent,
        competitor=comp,
        slot=1,
        raw_name=comp.full_display_name,
    )
    return ent


def _create_doubles_entrant(
    draw: Draw, comp_a: Competitor, comp_b: Competitor
) -> DrawEntrant:
    ent = DrawEntrant.objects.create(
        draw=draw,
        raw_label=f"{comp_a.full_display_name} & {comp_b.full_display_name}",
    )
    DrawEntrantMember.objects.create(
        entrant=ent,
        competitor=comp_a,
        slot=1,
        raw_name=comp_a.full_display_name,
    )
    DrawEntrantMember.objects.create(
        entrant=ent,
        competitor=comp_b,
        slot=2,
        raw_name=comp_b.full_display_name,
    )
    ent.recompute_pair_key(save=True)
    return ent


class _FakeHttpResponse:
    def __init__(self, payload: dict, *, gzipped: bool = False):
        raw = json.dumps(payload).encode("utf-8")
        self._data = gzip.compress(raw) if gzipped else raw
        self.headers = {"Content-Encoding": "gzip"} if gzipped else {}

    def read(self) -> bytes:
        return self._data

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        return False


@override_settings(
    PUSH_NOTIFICATIONS_ENABLED=True,
    PUSH_NOTIFICATIONS_ASYNC=False,
)
class ExpoDeliveryClientTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.user = _make_user("client_user@example.com", "Alex", "Client")

    def test_chunks_over_100_messages_and_deactivates_unregistered_tokens(self):
        tok_ok = _register_token(self.user, "tok_ok")
        tok_stale = _register_token(self.user, "tok_stale")

        messages = [
            build_expo_message(
                tok_stale.expo_push_token if i == 0 else tok_ok.expo_push_token,
                title="Test",
                body=f"Msg {i}",
                data={"href": "/account"},
            )
            for i in range(105)
        ]

        chunks_seen: list[int] = []

        def fake_post(chunk):
            chunks_seen.append(len(chunk))
            tickets = []
            for j, _ in enumerate(chunk):
                if len(chunks_seen) == 1 and j == 0:
                    tickets.append(
                        {
                            "status": "error",
                            "message": "Not registered",
                            "details": {"error": "DeviceNotRegistered"},
                        }
                    )
                else:
                    tickets.append({"status": "ok", "id": f"ticket-{j}"})
            return {"data": tickets}

        with patch("api.notifications._post_expo_chunk", side_effect=fake_post):
            res = send_push_messages(messages, async_send=False)

        self.assertEqual(chunks_seen, [100, 5])
        self.assertEqual(res["sent"], 104)
        self.assertEqual(res["failed"], 1)
        self.assertEqual(res["deactivated"], [tok_stale.expo_push_token])

        tok_stale.refresh_from_db()
        tok_ok.refresh_from_db()
        self.assertFalse(tok_stale.is_active)
        self.assertTrue(tok_ok.is_active)

    @override_settings(EXPO_ACCESS_TOKEN="secret-expo-token")
    def test_expo_access_token_header_sent_when_configured(self):
        tok = _register_token(self.user, "auth_hdr")
        captured_headers: dict = {}

        def fake_urlopen(req, timeout=10):
            captured_headers.update({k.lower(): v for k, v in req.header_items()})
            return _FakeHttpResponse({"data": [{"status": "ok", "id": "t1"}]})

        with patch("urllib.request.urlopen", side_effect=fake_urlopen):
            res = send_push_messages(
                [build_expo_message(tok.expo_push_token, title="Hi", body="Body")],
                async_send=False,
            )

        self.assertEqual(res["sent"], 1)
        self.assertEqual(
            captured_headers.get("authorization"), "Bearer secret-expo-token"
        )
        self.assertNotIn("gzip", captured_headers.get("accept-encoding", "").lower())

    def test_gzip_encoded_expo_response_is_decoded_safely(self):
        tok = _register_token(self.user, "gzip_hdr")
        captured_headers: dict = {}

        def fake_urlopen(req, timeout=10):
            captured_headers.update({k.lower(): v for k, v in req.header_items()})
            return _FakeHttpResponse(
                {"data": [{"status": "ok", "id": "gz1"}]}, gzipped=True
            )

        with patch("urllib.request.urlopen", side_effect=fake_urlopen):
            res = send_push_messages(
                [build_expo_message(tok.expo_push_token, title="Hi", body="Body")],
                async_send=False,
            )

        self.assertEqual(res["sent"], 1)
        self.assertEqual(res["failed"], 0)
        self.assertNotIn("accept-encoding", captured_headers)

    def test_network_error_handled_without_raising(self):
        tok = _register_token(self.user, "net_err")
        with patch(
            "api.notifications._post_expo_chunk",
            side_effect=urllib.error.URLError("timed out"),
        ):
            res = send_push_messages(
                [build_expo_message(tok.expo_push_token, title="Hi", body="Body")],
                async_send=False,
            )

        self.assertEqual(res["sent"], 0)
        self.assertEqual(res["failed"], 1)
        self.assertEqual(len(res["errors"]), 1)

    def test_async_send_uses_bounded_executor(self):
        tok = _register_token(self.user, "async_exec")
        done = threading.Event()
        seen_threads: list[str] = []

        def fake_post(chunk):
            seen_threads.append(threading.current_thread().name)
            done.set()
            return {"data": [{"status": "ok"} for _ in chunk]}

        with patch("api.notifications._post_expo_chunk", side_effect=fake_post):
            res = send_push_messages(
                [build_expo_message(tok.expo_push_token, title="Async", body="Hi")],
                async_send=True,
            )
            self.assertEqual(res, {"queued": 1})
            self.assertTrue(done.wait(timeout=5))

        self.assertTrue(seen_threads[0].startswith("expo-push"))

    def test_test_push_endpoint_flows(self):
        headers = _auth_header(self.user)

        # No active device -> 400
        no_dev = self.client.post(
            "/v1/account/devices/test-push/",
            data=json.dumps({}),
            content_type="application/json",
            **headers,
        )
        self.assertEqual(no_dev.status_code, 400)

        tok = _register_token(self.user, "test_ep_1")

        # Success -> 200
        with patch(
            "api.notifications._post_expo_chunk",
            return_value={"data": [{"status": "ok", "id": "ok-1"}]},
        ) as mock_post:
            ok_resp = self.client.post(
                "/v1/account/devices/test-push/",
                data=json.dumps({"expo_push_token": tok.expo_push_token}),
                content_type="application/json",
                **headers,
            )
        self.assertEqual(ok_resp.status_code, 200)
        self.assertEqual(mock_post.call_count, 1)
        sent_msg = mock_post.call_args[0][0][0]
        self.assertEqual(sent_msg["to"], tok.expo_push_token)
        self.assertEqual(sent_msg["data"]["href"], "/account")

        # DeviceNotRegistered -> 502 and deactivates token
        with patch(
            "api.notifications._post_expo_chunk",
            return_value={
                "data": [
                    {
                        "status": "error",
                        "message": "DeviceNotRegistered",
                        "details": {"error": "DeviceNotRegistered"},
                    }
                ]
            },
        ):
            fail_resp = self.client.post(
                "/v1/account/devices/test-push/",
                data=json.dumps({"expo_push_token": tok.expo_push_token}),
                content_type="application/json",
                **headers,
            )
        self.assertEqual(fail_resp.status_code, 502)
        tok.refresh_from_db()
        self.assertFalse(tok.is_active)


@override_settings(
    PUSH_NOTIFICATIONS_ENABLED=True,
    PUSH_NOTIFICATIONS_ASYNC=False,
)
class LadderPushNotificationTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.u_alice = _make_user("l_alice@example.com", "Alice", "Ace")
        cls.u_bob = _make_user("l_bob@example.com", "Bob", "Baseline")
        cls.u_carol = _make_user("l_carol@example.com", "Carol", "Court")
        cls.u_dave = _make_user("l_dave@example.com", "Dave", "Deuce")
        cls.u_unsub = _make_user("l_unsub@example.com", "Eve", "Unsub")
        cls.admin = _make_user(
            "l_admin@example.com", "Admin", "User", superuser=True
        )

        cls.p_alice = Player.objects.create(
            first_name="Alice", last_name="Ace", user=cls.u_alice
        )
        cls.p_bob = Player.objects.create(
            first_name="Bob", last_name="Baseline", user=cls.u_bob
        )
        cls.p_carol = Player.objects.create(
            first_name="Carol", last_name="Court", user=cls.u_carol
        )
        cls.p_dave = Player.objects.create(
            first_name="Dave", last_name="Deuce", user=cls.u_dave
        )

        today = datetime.date.today()
        cls.season = Season.objects.create(
            name="2026 Round 4",
            start_date=today - datetime.timedelta(days=10),
            end_date=today + datetime.timedelta(days=20),
            season_round=4,
            is_draft=False,
        )
        cls.ladder = Ladder.objects.create(
            season=cls.season, division=3, ladder_type="First to 9"
        )
        for p in (cls.p_alice, cls.p_bob, cls.p_carol, cls.p_dave):
            League.objects.create(ladder=cls.ladder, player=p)

        # Dave has an inactive token; unsub has no LadderSubscription
        _register_token(cls.u_alice, "l_alice_1", active=True)
        _register_token(cls.u_bob, "l_bob_1", active=True)
        _register_token(cls.u_carol, "l_carol_1", active=True)
        _register_token(cls.u_dave, "l_dave_inactive", active=False)
        _register_token(cls.u_unsub, "l_unsub_1", active=True)

    def _run_and_capture(self, fn):
        sent_messages: list[dict] = []

        def fake_post(chunk):
            sent_messages.extend(chunk)
            return {"data": [{"status": "ok"} for _ in chunk]}

        with patch("api.notifications._post_expo_chunk", side_effect=fake_post):
            with self.captureOnCommitCallbacks(execute=True):
                fn()
        return sent_messages

    def test_submit_result_formats_and_excludes_actor_and_inactive(self):
        # Completed win by Alice over Bob (9-6)
        msgs = self._run_and_capture(
            lambda: ResultMutationService.submit_result(
                user=self.u_alice,
                ladder=self.ladder,
                opponent_id=self.p_bob.id,
                outcome="won",
                primary_score=6,
            )
        )
        by_tok = {m["to"]: m for m in msgs}
        # Bob & Carol notified; Alice (actor), Dave (inactive token), Eve (unsubscribed) skipped
        self.assertEqual(
            set(by_tok.keys()),
            {"ExponentPushToken[l_bob_1]", "ExponentPushToken[l_carol_1]"},
        )
        sample = by_tok["ExponentPushToken[l_bob_1]"]
        self.assertEqual(sample["title"], "Division 3 Result")
        self.assertEqual(sample["body"], "Alice Ace beat Bob Baseline 9\u20136")
        expected_href = (
            f"/{self.season.start_date.year}/round/{self.season.season_round}/division/3"
        )
        self.assertEqual(sample["data"]["href"], expected_href)
        self.assertEqual(sample["data"]["type"], "ladder_result")

        # Injury retirement by Bob against Carol (9-4 (Ret.))
        msgs_inj = self._run_and_capture(
            lambda: ResultMutationService.submit_result(
                user=self.u_carol,
                ladder=self.ladder,
                opponent_id=self.p_bob.id,
                outcome="incomplete",
                primary_score=4,
                incomplete_reason=Result.IncompleteReason.INJURY,
                injured_player="me",
            )
        )
        self.assertEqual(
            {m["to"] for m in msgs_inj},
            {"ExponentPushToken[l_alice_1]", "ExponentPushToken[l_bob_1]"},
        )
        self.assertEqual(
            msgs_inj[0]["body"], "Bob Baseline beat Carol Court 9\u20134 (Ret.)"
        )

        # Incomplete out-of-time match (5-4 (Inc.))
        msgs_time = self._run_and_capture(
            lambda: ResultMutationService.submit_result(
                user=self.u_alice,
                ladder=self.ladder,
                opponent_id=self.p_carol.id,
                outcome="incomplete",
                primary_score=4,
                opponent_score=5,
                incomplete_reason=Result.IncompleteReason.TIME,
            )
        )
        self.assertEqual(
            msgs_time[0]["body"], "Carol Court 5\u20134 Alice Ace (Inc.)"
        )

    def test_edit_result_notifies_only_when_changed(self):
        created = self._run_and_capture(
            lambda: ResultMutationService.submit_result(
                user=self.u_alice,
                ladder=self.ladder,
                opponent_id=self.p_bob.id,
                outcome="won",
                primary_score=5,
            )
        )
        self.assertEqual(len(created), 2)
        pair_key = f"{min(self.p_alice.id, self.p_bob.id)}-{max(self.p_alice.id, self.p_bob.id)}"

        # No-op edit -> no notification
        noop_msgs = self._run_and_capture(
            lambda: ResultMutationService.edit_result(
                user=self.u_alice,
                pair_key=pair_key,
                match_mode="completed",
                winner_id=self.p_alice.id,
                losing_score=5,
            )
        )
        self.assertEqual(noop_msgs, [])

        # Changed score -> notifies with "Score Updated"
        upd_msgs = self._run_and_capture(
            lambda: ResultMutationService.edit_result(
                user=self.u_alice,
                pair_key=pair_key,
                match_mode="completed",
                winner_id=self.p_alice.id,
                losing_score=7,
            )
        )
        self.assertEqual(len(upd_msgs), 2)
        self.assertEqual(upd_msgs[0]["title"], "Division 3 Score Updated")
        self.assertEqual(
            upd_msgs[0]["body"], "Alice Ace beat Bob Baseline 9\u20137"
        )

    def test_admin_submit_skips_draft_and_old_closed_seasons(self):
        # Active season -> notifies all subscribed players (actor is admin)
        msgs = self._run_and_capture(
            lambda: ResultMutationService.admin_submit_result(
                user=self.admin,
                ladder=self.ladder,
                winner_id=self.p_alice.id,
                loser_id=self.p_bob.id,
                losing_score=3,
            )
        )
        self.assertEqual(len(msgs), 3)  # alice, bob, carol

        today = datetime.date.today()
        draft_season = Season.objects.create(
            name="Draft Round",
            start_date=today,
            end_date=today + datetime.timedelta(days=30),
            season_round=99,
            is_draft=True,
        )
        draft_ladder = Ladder.objects.create(
            season=draft_season, division=1, ladder_type="First to 9"
        )
        League.objects.create(ladder=draft_ladder, player=self.p_alice)
        League.objects.create(ladder=draft_ladder, player=self.p_bob)
        draft_msgs = self._run_and_capture(
            lambda: ResultMutationService.admin_submit_result(
                user=self.admin,
                ladder=draft_ladder,
                winner_id=self.p_alice.id,
                loser_id=self.p_bob.id,
                losing_score=4,
            )
        )
        self.assertEqual(draft_msgs, [])

        old_season = Season.objects.create(
            name="Old Closed Round",
            start_date=today - datetime.timedelta(days=60),
            end_date=today - datetime.timedelta(days=20),
            season_round=1,
            is_draft=False,
        )
        old_ladder = Ladder.objects.create(
            season=old_season, division=1, ladder_type="First to 9"
        )
        League.objects.create(ladder=old_ladder, player=self.p_alice)
        League.objects.create(ladder=old_ladder, player=self.p_bob)
        old_msgs = self._run_and_capture(
            lambda: ResultMutationService.admin_submit_result(
                user=self.admin,
                ladder=old_ladder,
                winner_id=self.p_alice.id,
                loser_id=self.p_bob.id,
                losing_score=4,
            )
        )
        self.assertEqual(old_msgs, [])

    def test_publish_draft_season_notifies_subscribed_users_once(self):
        today = datetime.date.today()
        draft_season = Season.objects.create(
            name="2026 Round 5",
            start_date=today,
            end_date=today + datetime.timedelta(days=40),
            season_round=5,
            is_draft=True,
        )
        div1 = Ladder.objects.create(
            season=draft_season, division=1, ladder_type="First to 9"
        )
        div2 = Ladder.objects.create(
            season=draft_season, division=2, ladder_type="First to 9"
        )
        # Alice & Dave (inactive token) in Div 1; Bob in Div 2
        League.objects.create(ladder=div1, player=self.p_alice)
        League.objects.create(ladder=div1, player=self.p_dave)
        League.objects.create(ladder=div2, player=self.p_bob)
        # Carol manually subscribed to both Div 1 & Div 2
        LadderSubscription.objects.create(
            ladder=div1, user=self.u_carol, subscribed_at=today
        )
        LadderSubscription.objects.create(
            ladder=div2, user=self.u_carol, subscribed_at=today
        )
        # Eve (u_unsub) not subscribed

        def _publish():
            draft_season.is_draft = False
            draft_season.save()

        msgs = self._run_and_capture(_publish)
        by_tok = {m["to"]: m for m in msgs}
        self.assertEqual(
            set(by_tok.keys()),
            {
                "ExponentPushToken[l_alice_1]",
                "ExponentPushToken[l_bob_1]",
                "ExponentPushToken[l_carol_1]",
            },
        )

        expected_title = f"{draft_season} Ladder Live"
        alice_msg = by_tok["ExponentPushToken[l_alice_1]"]
        self.assertEqual(alice_msg["title"], expected_title)
        self.assertEqual(
            alice_msg["body"],
            "Division 1 is now live — tap to view your opponents.",
        )
        self.assertEqual(
            alice_msg["data"]["href"],
            f"/{draft_season.start_date.year}/round/5/division/1",
        )
        self.assertEqual(alice_msg["data"]["type"], "ladder_season_published")

        bob_msg = by_tok["ExponentPushToken[l_bob_1]"]
        self.assertEqual(
            bob_msg["data"]["href"],
            f"/{draft_season.start_date.year}/round/5/division/2",
        )

        # Carol subscribed to 2 divisions -> 1 grouped notification to season overview
        carol_msg = by_tok["ExponentPushToken[l_carol_1]"]
        self.assertEqual(carol_msg["title"], expected_title)
        self.assertEqual(
            carol_msg["body"],
            "The new ladder round is live (Divisions 1 & 2) — tap to view.",
        )
        self.assertEqual(
            carol_msg["data"]["href"],
            f"/{draft_season.start_date.year}/round/5",
        )

        draft_season.refresh_from_db()
        self.assertIsNotNone(draft_season.published_notified_at)

        # Updating already-live season's name -> no notification
        def _rename_live():
            draft_season.name = "2026 Round 5 Edited"
            draft_season.save()

        self.assertEqual(self._run_and_capture(_rename_live), [])

        # Toggling Live -> Draft -> Live -> no duplicate notification
        def _republish():
            draft_season.is_draft = True
            draft_season.save()
            draft_season.is_draft = False
            draft_season.save()

        self.assertEqual(self._run_and_capture(_republish), [])

    def test_publish_expired_or_empty_draft_season_skips_notifications(self):
        today = datetime.date.today()
        expired_draft = Season.objects.create(
            name="Expired Draft",
            start_date=today - datetime.timedelta(days=40),
            end_date=today - datetime.timedelta(days=5),
            season_round=2,
            is_draft=True,
        )
        exp_div = Ladder.objects.create(
            season=expired_draft, division=1, ladder_type="First to 9"
        )
        League.objects.create(ladder=exp_div, player=self.p_alice)

        def _publish_expired():
            expired_draft.is_draft = False
            expired_draft.save()

        self.assertEqual(self._run_and_capture(_publish_expired), [])
        expired_draft.refresh_from_db()
        self.assertIsNone(expired_draft.published_notified_at)

        empty_draft = Season.objects.create(
            name="Empty Draft",
            start_date=today,
            end_date=today + datetime.timedelta(days=30),
            season_round=8,
            is_draft=True,
        )

        def _publish_empty():
            empty_draft.is_draft = False
            empty_draft.save()

        self.assertEqual(self._run_and_capture(_publish_empty), [])
        empty_draft.refresh_from_db()
        self.assertIsNone(empty_draft.published_notified_at)


@override_settings(
    PUSH_NOTIFICATIONS_ENABLED=True,
    PUSH_NOTIFICATIONS_ASYNC=False,
)
class TournamentDrawPublishedNotificationTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        grp, _ = Group.objects.get_or_create(name=BROOKSIDE_ORGANISER_GROUP)
        cls.organiser = _make_user("td_org@example.com", "Org", "User")
        cls.organiser.groups.add(grp)
        cls.admin = _make_user(
            "td_admin@example.com", "Admin", "User", superuser=True
        )

        # User linked via Competitor.user
        cls.u1 = _make_user("td_u1@example.com", "Sam", "Direct")
        # User linked via Competitor.ladder_player.user only
        cls.u2 = _make_user("td_u2@example.com", "Pat", "LadderLinked")
        cls.u3 = _make_user("td_u3@example.com", "Joe", "Third")
        cls.u4 = _make_user("td_u4@example.com", "Mia", "Fourth")

        _register_token(cls.u1, "td_u1")
        _register_token(cls.u2, "td_u2")
        _register_token(cls.u3, "td_u3")
        _register_token(cls.u4, "td_u4")

        cls.lp2 = Player.objects.create(
            first_name="Pat", last_name="LadderLinked", user=cls.u2
        )
        cls.comp1 = Competitor.objects.create(
            first_name="Sam", last_name="Direct", user=cls.u1
        )
        cls.comp2 = Competitor.objects.create(
            first_name="Pat", last_name="LadderLinked", ladder_player=cls.lp2
        )
        cls.comp3 = Competitor.objects.create(
            first_name="Joe", last_name="Third", user=cls.u3
        )
        cls.comp4 = Competitor.objects.create(
            first_name="Mia", last_name="Fourth", user=cls.u4
        )

        cls.comp = Competition.objects.create(
            name="Brookside Tournament",
            slug="brookside",
            competition_type=Competition.CompetitionType.HANDICAP,
        )

    def _run_and_capture(self, fn):
        sent_messages: list[dict] = []

        def fake_post(chunk):
            sent_messages.extend(chunk)
            return {"data": [{"status": "ok"} for _ in chunk]}

        with patch("api.notifications._post_expo_chunk", side_effect=fake_post):
            with self.captureOnCommitCallbacks(execute=True):
                res = fn()
        return res, sent_messages

    def test_edition_publish_groups_multi_draws_and_dedupes_republish(self):
        ed = CompetitionEdition.objects.create(
            competition=self.comp,
            year=2030,
            slug="2030",
            name="Brookside 2030",
            status=CompetitionEdition.Status.ACTIVE,
            is_public=False,
        )
        d_singles = Draw.objects.create(
            edition=ed,
            name="Men's Singles",
            slug="mens-singles",
            gender_category=Draw.GenderCategory.MEN,
            is_doubles=False,
        )
        d_doubles = Draw.objects.create(
            edition=ed,
            name="Men's Doubles",
            slug="mens-doubles",
            gender_category=Draw.GenderCategory.MEN,
            is_doubles=True,
        )
        # Empty draw with 0 matches should be ignored
        Draw.objects.create(
            edition=ed,
            name="Women's Singles",
            slug="womens-singles",
            gender_category=Draw.GenderCategory.WOMEN,
            is_doubles=False,
        )

        e1 = _create_entrant(d_singles, self.comp1)
        e2 = _create_entrant(d_singles, self.comp2)
        r_s = Round.objects.create(draw=d_singles, round_number=1, name="Final")
        TournamentMatch.objects.create(
            draw=d_singles,
            round=r_s,
            position_in_round=1,
            source_key="r1-m1",
            entrant_a=e1,
            entrant_b=e2,
        )

        # u1 is also in Men's Doubles; u3 is only in Men's Doubles
        ed1 = _create_doubles_entrant(d_doubles, self.comp1, self.comp3)
        ed2 = _create_doubles_entrant(d_doubles, self.comp2, self.comp4)
        r_d = Round.objects.create(draw=d_doubles, round_number=1, name="Final")
        TournamentMatch.objects.create(
            draw=d_doubles,
            round=r_d,
            position_in_round=1,
            source_key="r1-m1",
            entrant_a=ed1,
            entrant_b=ed2,
        )

        # Publish via organiser PATCH -> grouped notifications
        resp, msgs = self._run_and_capture(
            lambda: self.client.patch(
                f"/v1/competitions/organiser/brookside/{ed.year}/",
                data=json.dumps({"is_public": True}),
                content_type="application/json",
                **_auth_header(self.organiser),
            )
        )
        self.assertEqual(resp.status_code, 200)
        by_tok = {m["to"]: m for m in msgs}
        self.assertEqual(
            set(by_tok.keys()),
            {
                "ExponentPushToken[td_u1]",
                "ExponentPushToken[td_u2]",
                "ExponentPushToken[td_u3]",
                "ExponentPushToken[td_u4]",
            },
        )
        # u1 & u2 in both draws -> 1 grouped notification linking to ?tab=draws
        self.assertEqual(by_tok["ExponentPushToken[td_u1]"]["title"], "Brookside 2030: Draws Published")
        self.assertIn("Men's Singles & Men's Doubles", by_tok["ExponentPushToken[td_u1]"]["body"])
        self.assertEqual(
            by_tok["ExponentPushToken[td_u1]"]["data"]["href"],
            "/competitions/brookside/2030?tab=draws",
        )
        self.assertEqual(
            by_tok["ExponentPushToken[td_u2]"]["data"]["href"],
            "/competitions/brookside/2030?tab=draws",
        )
        # u3 only in Men's Doubles -> single draw link
        self.assertEqual(by_tok["ExponentPushToken[td_u3]"]["title"], "Brookside 2030: Draw Published")
        self.assertEqual(
            by_tok["ExponentPushToken[td_u3]"]["data"]["href"],
            "/competitions/brookside/2030/mens-doubles",
        )

        # Toggle Draft -> Public again -> no duplicate notifications
        self._run_and_capture(
            lambda: self.client.patch(
                f"/v1/competitions/organiser/brookside/{ed.year}/",
                data=json.dumps({"is_public": False}),
                content_type="application/json",
                **_auth_header(self.organiser),
            )
        )
        _, repub_msgs = self._run_and_capture(
            lambda: self.client.patch(
                f"/v1/competitions/organiser/brookside/{ed.year}/",
                data=json.dumps({"is_public": True}),
                content_type="application/json",
                **_auth_header(self.organiser),
            )
        )
        self.assertEqual(repub_msgs, [])

    def test_admin_patch_publishes_and_skips_completed_edition(self):
        ed_active = CompetitionEdition.objects.create(
            competition=self.comp,
            year=2031,
            slug="2031",
            name="Brookside 2031",
            status=CompetitionEdition.Status.UPCOMING,
            is_public=False,
        )
        draw = Draw.objects.create(
            edition=ed_active,
            name="Women's Singles",
            slug="womens-singles",
            gender_category=Draw.GenderCategory.WOMEN,
        )
        e1 = _create_entrant(draw, self.comp1)
        e4 = _create_entrant(draw, self.comp4)
        rnd = Round.objects.create(draw=draw, round_number=1, name="Final")
        TournamentMatch.objects.create(
            draw=draw,
            round=rnd,
            position_in_round=1,
            source_key="r1-m1",
            entrant_a=e1,
            entrant_b=e4,
        )

        resp, msgs = self._run_and_capture(
            lambda: self.client.patch(
                f"/v1/competitions/admin/editions/brookside/{ed_active.year}/",
                data=json.dumps({"is_public": True}),
                content_type="application/json",
                **_auth_header(self.admin),
            )
        )
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(len(msgs), 2)

        ed_completed = CompetitionEdition.objects.create(
            competition=self.comp,
            year=2020,
            slug="2020",
            name="Brookside 2020",
            status=CompetitionEdition.Status.COMPLETED,
            is_public=False,
        )
        d_old = Draw.objects.create(
            edition=ed_completed, name="Old Draw", slug="old-draw"
        )
        oe1 = _create_entrant(d_old, self.comp1)
        oe2 = _create_entrant(d_old, self.comp2)
        o_r = Round.objects.create(draw=d_old, round_number=1, name="Final")
        TournamentMatch.objects.create(
            draw=d_old,
            round=o_r,
            position_in_round=1,
            source_key="r1-m1",
            entrant_a=oe1,
            entrant_b=oe2,
        )
        _, old_msgs = self._run_and_capture(
            lambda: self.client.patch(
                f"/v1/competitions/admin/editions/brookside/{ed_completed.year}/",
                data=json.dumps({"is_public": True}),
                content_type="application/json",
                **_auth_header(self.admin),
            )
        )
        self.assertEqual(old_msgs, [])

    def test_generate_knockout_and_plate_draw_notify_once(self):
        ed = CompetitionEdition.objects.create(
            competition=self.comp,
            year=2032,
            slug="2032",
            name="Brookside 2032",
            status=CompetitionEdition.Status.ACTIVE,
            is_public=True,
        )
        main_draw = Draw.objects.create(
            edition=ed,
            name="Men's Singles",
            slug="mens-singles",
            gender_category=Draw.GenderCategory.MEN,
            is_doubles=False,
        )
        for c in (self.comp1, self.comp2, self.comp3, self.comp4):
            _create_entrant(main_draw, c)

        _, gen_msgs = self._run_and_capture(
            lambda: generate_knockout_bracket(main_draw, seed=42)
        )
        self.assertEqual(len(gen_msgs), 4)
        main_draw.refresh_from_db()
        self.assertIsNotNone(main_draw.published_notified_at)

        # force_reset=True does NOT duplicate
        _, regen_msgs = self._run_and_capture(
            lambda: generate_knockout_bracket(main_draw, seed=7, force_reset=True)
        )
        self.assertEqual(regen_msgs, [])

        # Decide one R1 match so Plate has 1 confirmed entrant and 1 conditional_either
        r1_matches = list(
            main_draw.matches.filter(round__round_number=1).order_by("position_in_round")
        )
        m1 = r1_matches[0]
        m1.winner = m1.entrant_a
        m1.outcome_type = TournamentMatch.OutcomeType.COMPLETED
        m1.save()
        confirmed_loser_uids = {
            m.competitor.user_id
            for m in m1.entrant_b.members.all()
            if m.competitor and m.competitor.user_id
        } | {
            m.competitor.ladder_player.user_id
            for m in m1.entrant_b.members.all()
            if m.competitor and m.competitor.ladder_player and m.competitor.ladder_player.user_id
        }

        _, plate_msgs = self._run_and_capture(
            lambda: generate_plate_draw(main_draw, seed=11)
        )
        # Only confirmed Plate entrant (not pending conditional_either) is notified
        self.assertEqual(len(plate_msgs), len(confirmed_loser_uids))
        self.assertIn("Plate", plate_msgs[0]["body"])

    def test_run_import_respects_dry_run_and_status(self):
        def _payload(year: int, status: str, is_public: bool):
            return CanonicalEditionImport(
                competition=CanonicalCompetitionMeta(
                    slug="club-champs",
                    name="Club Champs",
                    competition_type="championship",
                ),
                edition=CanonicalEditionMeta(
                    year=year,
                    name=f"Club Champs {year}",
                    status=status,
                    is_public=is_public,
                ),
                draws=[
                    CanonicalDrawInput(
                        slug="open-singles",
                        name="Open Singles",
                        gender_category="open",
                        entrants=[
                            CanonicalEntrantInput(key="a", members=["Sam Direct"]),
                            CanonicalEntrantInput(key="b", members=["Joe Third"]),
                        ],
                        rounds=[CanonicalRoundInput(round_number=1, name="Final")],
                        matches=[
                            CanonicalMatchInput(
                                source_key="r1-m1",
                                round_number=1,
                                position_in_round=1,
                                entrant_a_key="a",
                                entrant_b_key="b",
                            )
                        ],
                    )
                ],
            )

        # dry_run=True -> 0 pushes
        _, dry_msgs = self._run_and_capture(
            lambda: run_import(
                _payload(2033, "active", True),
                provider_name="json",
                dry_run=True,
            )
        )
        self.assertEqual(dry_msgs, [])

        # completed status -> 0 pushes
        _, comp_msgs = self._run_and_capture(
            lambda: run_import(
                _payload(2034, "completed", True),
                provider_name="json",
                dry_run=False,
            )
        )
        self.assertEqual(comp_msgs, [])

        # active + public -> notifies entrants
        _, live_msgs = self._run_and_capture(
            lambda: run_import(
                _payload(2035, "active", True),
                provider_name="json",
                dry_run=False,
            )
        )
        self.assertEqual(
            {m["to"] for m in live_msgs},
            {"ExponentPushToken[td_u1]", "ExponentPushToken[td_u3]"},
        )


@override_settings(
    PUSH_NOTIFICATIONS_ENABLED=True,
    PUSH_NOTIFICATIONS_ASYNC=False,
)
class TournamentMatchCompletedNotificationTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        grp, _ = Group.objects.get_or_create(name=BROOKSIDE_ORGANISER_GROUP)
        cls.organiser = _make_user("tm_org@example.com", "Org", "Manager")
        cls.organiser.groups.add(grp)

        cls.users = {}
        cls.comps = {}
        for i in range(1, 11):
            u = _make_user(f"tm_p{i}@example.com", f"Player{i}", f"Test{i}")
            _register_token(u, f"tm_p{i}")
            c = Competitor.objects.create(
                first_name=f"Player{i}", last_name=f"Test{i}", user=u
            )
            cls.users[i] = u
            cls.comps[i] = c

        cls.comp = Competition.objects.create(
            name="Brookside Cup",
            slug="brookside-cup",
            competition_type=Competition.CompetitionType.HANDICAP,
        )

    def _run_and_capture(self, fn):
        sent_messages: list[dict] = []

        def fake_post(chunk):
            sent_messages.extend(chunk)
            return {"data": [{"status": "ok"} for _ in chunk]}

        with patch("api.notifications._post_expo_chunk", side_effect=fake_post):
            with self.captureOnCommitCallbacks(execute=True):
                res = fn()
        return res, sent_messages

    def _patch_match(self, match_id: int, **body):
        return self._run_and_capture(
            lambda: self.client.patch(
                f"/v1/competitions/organiser/matches/{match_id}/",
                data=json.dumps(body),
                content_type="application/json",
                **_auth_header(self.organiser),
            )
        )

    def _build_8_bracket(self, year: int, *, status: str = "active", is_public: bool = True):
        ed = CompetitionEdition.objects.create(
            competition=self.comp,
            year=year,
            slug=str(year),
            name=f"Brookside {year}",
            status=status,
            is_public=is_public,
        )
        draw = Draw.objects.create(
            edition=ed,
            name="Men's Singles",
            slug="mens-singles",
            gender_category=Draw.GenderCategory.MEN,
            draw_format=Draw.DrawFormat.KNOCKOUT,
            draw_size=8,
            published_notified_at=timezone.now() if is_public else None,
        )
        entrants = {i: _create_entrant(draw, self.comps[i]) for i in range(1, 9)}
        r1 = Round.objects.create(draw=draw, round_number=1, name="Quarter-Finals")
        r2 = Round.objects.create(draw=draw, round_number=2, name="Semi-Finals")
        r3 = Round.objects.create(draw=draw, round_number=3, name="Final")

        qf1 = TournamentMatch.objects.create(
            draw=draw, round=r1, position_in_round=1, source_key="r1-m1",
            entrant_a=entrants[1], entrant_b=entrants[2],
        )
        qf2 = TournamentMatch.objects.create(
            draw=draw, round=r1, position_in_round=2, source_key="r1-m2",
            entrant_a=entrants[3], entrant_b=entrants[4],
        )
        qf3 = TournamentMatch.objects.create(
            draw=draw, round=r1, position_in_round=3, source_key="r1-m3",
            entrant_a=entrants[5], entrant_b=entrants[6],
        )
        qf4 = TournamentMatch.objects.create(
            draw=draw, round=r1, position_in_round=4, source_key="r1-m4",
            entrant_a=entrants[7], entrant_b=entrants[8],
        )
        sf1 = TournamentMatch.objects.create(
            draw=draw, round=r2, position_in_round=1, source_key="r2-m1",
            source_match_a=qf1, source_match_b=qf2,
        )
        sf2 = TournamentMatch.objects.create(
            draw=draw, round=r2, position_in_round=2, source_key="r2-m2",
            source_match_a=qf3, source_match_b=qf4,
        )
        final = TournamentMatch.objects.create(
            draw=draw, round=r3, position_in_round=1, source_key="r3-m1",
            source_match_a=sf1, source_match_b=sf2,
        )
        return ed, draw, entrants, (qf1, qf2, qf3, qf4, sf1, sf2, final)

    def test_potential_opponent_confirmed_opponent_deeper_subtree_and_edits(self):
        _, draw, entrants, (qf1, qf2, qf3, qf4, sf1, sf2, final) = self._build_8_bracket(2040)

        # 1. QF1 decided (P1 beats P2) while QF2 (P3 vs P4) is undecided ->
        #    P1 & P2 get Result Recorded; P3 & P4 get Potential Opponent
        resp1, msgs1 = self._patch_match(
            qf1.id, winner_id=entrants[1].id, raw_score="6-2 6-3"
        )
        self.assertEqual(resp1.status_code, 200)
        by_tok1 = {m["to"]: m for m in msgs1}
        self.assertEqual(
            set(by_tok1.keys()),
            {
                "ExponentPushToken[tm_p1]",
                "ExponentPushToken[tm_p2]",
                "ExponentPushToken[tm_p3]",
                "ExponentPushToken[tm_p4]",
            },
        )
        self.assertEqual(by_tok1["ExponentPushToken[tm_p1]"]["title"], "Men's Singles — Result Recorded")
        self.assertEqual(by_tok1["ExponentPushToken[tm_p2]"]["title"], "Men's Singles — Result Recorded")
        self.assertEqual(by_tok1["ExponentPushToken[tm_p2]"]["data"]["type"], "tournament_match_result")
        self.assertEqual(by_tok1["ExponentPushToken[tm_p2]"]["data"]["href"], "/competitions/brookside-cup/enter")
        self.assertIn("Player1 Test1 beat Player2 Test2 (6-2 6-3) in Quarter-Finals", by_tok1["ExponentPushToken[tm_p2]"]["body"])
        self.assertEqual(by_tok1["ExponentPushToken[tm_p3]"]["title"], "Men's Singles — Potential Opponent")
        self.assertIn("Player1 Test1 beat Player2 Test2 (6-2 6-3) in Quarter-Finals", by_tok1["ExponentPushToken[tm_p3]"]["body"])
        self.assertIn("Semi-Finals", by_tok1["ExponentPushToken[tm_p3]"]["body"])

        # 2. Decide QF2 (P3 beats P4) -> P1 (already waiting in SF1) gets Next Opponent Ready,
        #    and P3 & P4 get Result Recorded
        resp2, msgs2 = self._patch_match(
            qf2.id, winner_id=entrants[3].id, raw_score="7-5 6-4"
        )
        self.assertEqual(resp2.status_code, 200)
        by_tok2 = {m["to"]: m for m in msgs2}
        self.assertEqual(
            set(by_tok2.keys()),
            {
                "ExponentPushToken[tm_p1]",
                "ExponentPushToken[tm_p3]",
                "ExponentPushToken[tm_p4]",
            },
        )
        self.assertEqual(by_tok2["ExponentPushToken[tm_p1]"]["title"], "Men's Singles — Next Opponent Ready")
        self.assertIn("will play you in Semi-Finals", by_tok2["ExponentPushToken[tm_p1]"]["body"])
        self.assertEqual(by_tok2["ExponentPushToken[tm_p3]"]["title"], "Men's Singles — Result Recorded")
        self.assertEqual(by_tok2["ExponentPushToken[tm_p4]"]["title"], "Men's Singles — Result Recorded")

        # 3. Editing QF2 score typo WITHOUT changing winner -> no duplicate notification
        _, msgs_typo = self._patch_match(
            qf2.id, winner_id=entrants[3].id, raw_score="7-6 6-4"
        )
        self.assertEqual(msgs_typo, [])

        # 4. Changing QF2 winner to P4 -> P1 gets Next Opponent Updated, P3 & P4 get Result Updated
        _, msgs_flip = self._patch_match(
            qf2.id, winner_id=entrants[4].id, raw_score="6-4 6-4"
        )
        by_tok_flip = {m["to"]: m for m in msgs_flip}
        self.assertEqual(
            set(by_tok_flip.keys()),
            {
                "ExponentPushToken[tm_p1]",
                "ExponentPushToken[tm_p3]",
                "ExponentPushToken[tm_p4]",
            },
        )
        self.assertEqual(by_tok_flip["ExponentPushToken[tm_p1]"]["title"], "Men's Singles — Next Opponent Updated")
        self.assertEqual(by_tok_flip["ExponentPushToken[tm_p3]"]["title"], "Men's Singles — Result Updated")
        self.assertEqual(by_tok_flip["ExponentPushToken[tm_p4]"]["title"], "Men's Singles — Result Updated")

        # 5. Decide QF3 quietly, then finish SF1 (P1 beats P4) -> P1 & P4 get Result Recorded,
        #    while alive entrants in SF2 subtree (P5, P7, P8) get Potential Opponent
        qf3.winner = entrants[5]
        qf3.outcome_type = TournamentMatch.OutcomeType.COMPLETED
        qf3.save()
        sf2.entrant_a = entrants[5]
        sf2.save()

        _, msgs_sf1 = self._patch_match(
            sf1.id, winner_id=entrants[1].id, raw_score="6-1 6-2"
        )
        by_tok_sf1 = {m["to"]: m for m in msgs_sf1}
        # In SF2 subtree: P5 is alive (won QF3), P6 is ELIMINATED, P7 & P8 are alive in QF4
        self.assertEqual(
            set(by_tok_sf1.keys()),
            {
                "ExponentPushToken[tm_p1]",
                "ExponentPushToken[tm_p4]",
                "ExponentPushToken[tm_p5]",
                "ExponentPushToken[tm_p7]",
                "ExponentPushToken[tm_p8]",
            },
        )
        self.assertEqual(by_tok_sf1["ExponentPushToken[tm_p1]"]["title"], "Men's Singles — Result Recorded")
        self.assertEqual(by_tok_sf1["ExponentPushToken[tm_p4]"]["title"], "Men's Singles — Result Recorded")
        self.assertEqual(by_tok_sf1["ExponentPushToken[tm_p5]"]["title"], "Men's Singles — Potential Opponent")
        self.assertIn("potential opponent in Final", by_tok_sf1["ExponentPushToken[tm_p5]"]["body"])

        # 6. Complete QF4 -> P5 gets Next Opponent Ready in SF2
        self._patch_match(qf4.id, winner_id=entrants[7].id, raw_score="6-3 6-3")
        # Complete SF2 -> P1 (waiting in Final) gets Next Opponent Ready; P5 & P7 get Result Recorded
        _, msgs_sf2 = self._patch_match(
            sf2.id, winner_id=entrants[5].id, raw_score="6-4 6-4"
        )
        by_tok_sf2 = {m["to"]: m for m in msgs_sf2}
        self.assertEqual(
            set(by_tok_sf2.keys()),
            {
                "ExponentPushToken[tm_p1]",
                "ExponentPushToken[tm_p5]",
                "ExponentPushToken[tm_p7]",
            },
        )
        self.assertIn("will play you in Final", by_tok_sf2["ExponentPushToken[tm_p1]"]["body"])
        self.assertEqual(by_tok_sf2["ExponentPushToken[tm_p5]"]["title"], "Men's Singles — Result Recorded")
        self.assertEqual(by_tok_sf2["ExponentPushToken[tm_p7]"]["title"], "Men's Singles — Result Recorded")

        # 7. Final match decided -> both finalists get Result Recorded (no downstream opponents)
        _, msgs_final = self._patch_match(
            final.id, winner_id=entrants[1].id, raw_score="6-2 6-2"
        )
        by_tok_final = {m["to"]: m for m in msgs_final}
        self.assertEqual(
            set(by_tok_final.keys()),
            {"ExponentPushToken[tm_p1]", "ExponentPushToken[tm_p5]"},
        )
        self.assertEqual(by_tok_final["ExponentPushToken[tm_p1]"]["title"], "Men's Singles — Result Recorded")
        self.assertEqual(by_tok_final["ExponentPushToken[tm_p5]"]["title"], "Men's Singles — Result Recorded")

    def test_doubles_match_notifies_both_waiting_partners(self):
        ed = CompetitionEdition.objects.create(
            competition=self.comp,
            year=2041,
            slug="2041",
            name="Brookside 2041",
            status=CompetitionEdition.Status.ACTIVE,
            is_public=True,
        )
        draw = Draw.objects.create(
            edition=ed,
            name="Men's Doubles",
            slug="mens-doubles",
            gender_category=Draw.GenderCategory.MEN,
            is_doubles=True,
            published_notified_at=timezone.now(),
        )
        pair_a = _create_doubles_entrant(draw, self.comps[1], self.comps[2])
        pair_b = _create_doubles_entrant(draw, self.comps[3], self.comps[4])
        pair_c = _create_doubles_entrant(draw, self.comps[5], self.comps[6])
        r1 = Round.objects.create(draw=draw, round_number=1, name="Semi-Finals")
        r2 = Round.objects.create(draw=draw, round_number=2, name="Final")

        sf = TournamentMatch.objects.create(
            draw=draw, round=r1, position_in_round=1, source_key="r1-m1",
            entrant_a=pair_a, entrant_b=pair_b,
        )
        TournamentMatch.objects.create(
            draw=draw, round=r2, position_in_round=1, source_key="r2-m1",
            source_match_a=sf, entrant_b=pair_c,
        )

        _, msgs = self._patch_match(sf.id, winner_id=pair_a.id, raw_score="6-3 6-4")
        by_tok = {m["to"]: m for m in msgs}
        self.assertEqual(
            set(by_tok.keys()),
            {
                "ExponentPushToken[tm_p1]",
                "ExponentPushToken[tm_p2]",
                "ExponentPushToken[tm_p3]",
                "ExponentPushToken[tm_p4]",
                "ExponentPushToken[tm_p5]",
                "ExponentPushToken[tm_p6]",
            },
        )
        for p_idx in range(1, 5):
            self.assertEqual(by_tok[f"ExponentPushToken[tm_p{p_idx}]"]["title"], "Men's Doubles — Result Recorded")
        self.assertIn("Next Opponent Ready", by_tok["ExponentPushToken[tm_p5]"]["title"])
        self.assertIn("Next Opponent Ready", by_tok["ExponentPushToken[tm_p6]"]["title"])

    def test_draft_or_completed_edition_sends_no_match_notifications(self):
        _, _, entrants, (qf1, *_) = self._build_8_bracket(
            2042, status=CompetitionEdition.Status.ACTIVE, is_public=False
        )
        _, draft_msgs = self._patch_match(
            qf1.id, winner_id=entrants[1].id, raw_score="6-0 6-0"
        )
        self.assertEqual(draft_msgs, [])

        _, _, entrants_c, (qf1_c, *_) = self._build_8_bracket(
            2043, status=CompetitionEdition.Status.COMPLETED, is_public=True
        )
        _, comp_msgs = self._patch_match(
            qf1_c.id, winner_id=entrants_c[1].id, raw_score="6-0 6-0"
        )
        self.assertEqual(comp_msgs, [])

    def test_walkover_withdrawal_notifies_next_opponent(self):
        _, _, entrants, (qf1, qf2, _, _, sf1, *_) = self._build_8_bracket(2044)
        # P3 already waiting in SF1
        qf2.winner = entrants[3]
        qf2.outcome_type = TournamentMatch.OutcomeType.COMPLETED
        qf2.save()
        sf1.entrant_b = entrants[3]
        sf1.save()

        _, msgs = self._run_and_capture(
            lambda: withdraw_or_delete_entrant(entrants[2], mode="bye_walkover")
        )
        by_tok = {m["to"]: m for m in msgs}
        self.assertEqual(
            set(by_tok.keys()),
            {
                "ExponentPushToken[tm_p1]",
                "ExponentPushToken[tm_p2]",
                "ExponentPushToken[tm_p3]",
            },
        )
        self.assertEqual(by_tok["ExponentPushToken[tm_p1]"]["title"], "Men's Singles — Result Recorded")
        self.assertIn("walkover", by_tok["ExponentPushToken[tm_p1]"]["body"])
        self.assertEqual(by_tok["ExponentPushToken[tm_p2]"]["title"], "Men's Singles — Result Recorded")
        self.assertIn("walkover", by_tok["ExponentPushToken[tm_p2]"]["body"])
        self.assertEqual(by_tok["ExponentPushToken[tm_p3]"]["title"], "Men's Singles — Next Opponent Ready")
        self.assertIn("walkover", by_tok["ExponentPushToken[tm_p3]"]["body"])
        self.assertIn("Semi-Finals", by_tok["ExponentPushToken[tm_p3]"]["body"])

    def test_plate_feeder_resolution_notifications(self):
        ed = CompetitionEdition.objects.create(
            competition=self.comp,
            year=2045,
            slug="2045",
            name="Brookside 2045",
            status=CompetitionEdition.Status.ACTIVE,
            is_public=True,
        )
        main_draw = Draw.objects.create(
            edition=ed,
            name="Men's Singles",
            slug="mens-singles",
            gender_category=Draw.GenderCategory.MEN,
            published_notified_at=timezone.now(),
        )
        plate_draw = Draw.objects.create(
            edition=ed,
            name="Men's Singles Plate",
            slug="mens-singles-plate",
            gender_category=Draw.GenderCategory.MEN,
            is_plate=True,
            parent_draw=main_draw,
            published_notified_at=timezone.now(),
        )

        # Main draw: R1 match m1 (P1 vs P2), and R2 match m2 (P3 vs P4, where P3 had R1 bye)
        m_ents = {i: _create_entrant(main_draw, self.comps[i]) for i in range(1, 6)}
        mr1 = Round.objects.create(draw=main_draw, round_number=1, name="Round 1")
        mr2 = Round.objects.create(draw=main_draw, round_number=2, name="Round 2")
        m_r1 = TournamentMatch.objects.create(
            draw=main_draw, round=mr1, position_in_round=1, source_key="r1-m1",
            entrant_a=m_ents[1], entrant_b=m_ents[2],
        )
        m_r2 = TournamentMatch.objects.create(
            draw=main_draw, round=mr2, position_in_round=1, source_key="r2-m1",
            entrant_a=m_ents[3], entrant_b=m_ents[4],
        )

        # Plate draw:
        # P-R1-M1: confirmed P5 vs pending conditional_either (loser of m_r1)
        # P-R1-M2: confirmed P6 vs conditional_single (P3 if loses m_r2)
        p_ent5 = _create_entrant(plate_draw, self.comps[5])
        p_ent6 = _create_entrant(plate_draw, self.comps[6])
        p_ent7 = _create_entrant(plate_draw, self.comps[7])
        p_cond_either = DrawEntrant.objects.create(
            draw=plate_draw,
            raw_label="Player1 Test1 or Player2 Test2",
            feeder_match=m_r1,
        )
        p_cond_single = DrawEntrant.objects.create(
            draw=plate_draw,
            raw_label="Player3 Test3 (if loses R2)",
            feeder_match=m_r2,
            feeder_eligible_entrant=m_ents[3],
        )

        pr1 = Round.objects.create(draw=plate_draw, round_number=1, name="Quarter-Finals")
        pr2 = Round.objects.create(draw=plate_draw, round_number=2, name="Semi-Finals")
        TournamentMatch.objects.create(
            draw=plate_draw, round=pr1, position_in_round=1, source_key="r1-m1",
            entrant_a=p_ent5, entrant_b=p_cond_either,
        )
        pm2 = TournamentMatch.objects.create(
            draw=plate_draw, round=pr1, position_in_round=2, source_key="r1-m2",
            entrant_a=p_ent6, entrant_b=p_cond_single,
        )
        TournamentMatch.objects.create(
            draw=plate_draw, round=pr2, position_in_round=1, source_key="r2-m1",
            source_match_a=pm2, entrant_b=p_ent7,
        )

        # Case A: P1 beats P2 in m_r1 -> P1 gets Result Recorded; P2 gets higher-priority Plate Match Set vs waiting P5
        _, msgs_a = self._patch_match(
            m_r1.id, winner_id=m_ents[1].id, raw_score="6-3 6-4"
        )
        by_tok_a = {m["to"]: m for m in msgs_a}
        self.assertEqual(
            set(by_tok_a.keys()),
            {
                "ExponentPushToken[tm_p1]",
                "ExponentPushToken[tm_p2]",
                "ExponentPushToken[tm_p5]",
            },
        )
        self.assertEqual(by_tok_a["ExponentPushToken[tm_p1]"]["title"], "Men's Singles — Result Recorded")
        self.assertEqual(by_tok_a["ExponentPushToken[tm_p5]"]["title"], "Men's Singles Plate — Next Opponent Ready")
        self.assertEqual(by_tok_a["ExponentPushToken[tm_p2]"]["title"], "Men's Singles Plate — Match Set")
        self.assertIn("Player5 Test5", by_tok_a["ExponentPushToken[tm_p2]"]["body"])

        # Case B: P3 WINS m_r2 -> P3 & P4 get Result Recorded; conditional Plate slot becomes BYE -> P6 gets BYE & P7 gets Next Opponent Ready
        _, msgs_b = self._patch_match(
            m_r2.id, winner_id=m_ents[3].id, raw_score="6-2 6-1"
        )
        by_tok_b = {m["to"]: m for m in msgs_b}
        self.assertEqual(
            set(by_tok_b.keys()),
            {
                "ExponentPushToken[tm_p3]",
                "ExponentPushToken[tm_p4]",
                "ExponentPushToken[tm_p6]",
                "ExponentPushToken[tm_p7]",
            },
        )
        self.assertEqual(by_tok_b["ExponentPushToken[tm_p3]"]["title"], "Men's Singles — Result Recorded")
        self.assertEqual(by_tok_b["ExponentPushToken[tm_p4]"]["title"], "Men's Singles — Result Recorded")
        self.assertEqual(by_tok_b["ExponentPushToken[tm_p6]"]["title"], "Men's Singles Plate — Bye to Semi-Finals")
        self.assertIn("Player7 Test7", by_tok_b["ExponentPushToken[tm_p6]"]["body"])
        self.assertEqual(by_tok_b["ExponentPushToken[tm_p7]"]["title"], "Men's Singles Plate — Next Opponent Ready")
        self.assertIn("advanced by Quarter-Finals bye", by_tok_b["ExponentPushToken[tm_p7]"]["body"])

    def test_player_result_submission_notifies_opponent_excludes_actor_and_guards_edits(self):
        _, _, _, (qf1, *_) = self._build_8_bracket(2046)

        resp, msgs = self._run_and_capture(
            lambda: self.client.post(
                f"/v1/competitions/brookside-cup/results/entry/{qf1.id}/",
                data=json.dumps(
                    {
                        "outcome": "won",
                        "sets": [
                            {"my_games": 6, "opp_games": 4},
                            {"my_games": 6, "opp_games": 3},
                        ],
                    }
                ),
                content_type="application/json",
                **_auth_header(self.users[1]),
            )
        )
        self.assertEqual(resp.status_code, 200)
        by_tok = {m["to"]: m for m in msgs}
        # Actor (P1) must NOT be notified; P2 gets Result Recorded; P3 & P4 get Potential Opponent
        self.assertEqual(
            set(by_tok.keys()),
            {
                "ExponentPushToken[tm_p2]",
                "ExponentPushToken[tm_p3]",
                "ExponentPushToken[tm_p4]",
            },
        )
        opp_msg = by_tok["ExponentPushToken[tm_p2]"]
        self.assertEqual(opp_msg["title"], "Men's Singles — Result Recorded")
        self.assertEqual(opp_msg["data"]["type"], "tournament_match_result")
        self.assertEqual(opp_msg["data"]["href"], "/competitions/brookside-cup/enter")
        self.assertIn("Player1 Test1 beat Player2 Test2 (6-4 6-3)", opp_msg["body"])
        self.assertEqual(by_tok["ExponentPushToken[tm_p3]"]["title"], "Men's Singles — Potential Opponent")
        self.assertEqual(by_tok["ExponentPushToken[tm_p4]"]["title"], "Men's Singles — Potential Opponent")

        # Follow-up player edit must NOT send duplicate notifications
        edit_resp, edit_msgs = self._run_and_capture(
            lambda: self.client.put(
                f"/v1/competitions/brookside-cup/results/entry/{qf1.id}/",
                data=json.dumps(
                    {
                        "outcome": "lost",
                        "sets": [
                            {"my_games": 4, "opp_games": 6},
                            {"my_games": 3, "opp_games": 6},
                        ],
                    }
                ),
                content_type="application/json",
                **_auth_header(self.users[1]),
            )
        )
        self.assertEqual(edit_resp.status_code, 200)
        self.assertEqual(edit_msgs, [])

        # Deleting and re-submitting must still honor result_notified_at (0 notifications)
        del_resp, del_msgs = self._run_and_capture(
            lambda: self.client.delete(
                f"/v1/competitions/brookside-cup/results/entry/{qf1.id}/",
                **_auth_header(self.users[1]),
            )
        )
        self.assertEqual(del_resp.status_code, 200)
        self.assertEqual(del_msgs, [])

        resub_resp, resub_msgs = self._run_and_capture(
            lambda: self.client.post(
                f"/v1/competitions/brookside-cup/results/entry/{qf1.id}/",
                data=json.dumps(
                    {
                        "outcome": "won",
                        "sets": [
                            {"my_games": 6, "opp_games": 2},
                            {"my_games": 6, "opp_games": 2},
                        ],
                    }
                ),
                content_type="application/json",
                **_auth_header(self.users[1]),
            )
        )
        self.assertEqual(resub_resp.status_code, 200)
        self.assertEqual(resub_msgs, [])

    def test_doubles_player_submission_notifies_partner_and_opponents_not_actor(self):
        ed = CompetitionEdition.objects.create(
            competition=self.comp,
            year=2047,
            slug="2047",
            name="Brookside 2047",
            status=CompetitionEdition.Status.ACTIVE,
            is_public=True,
        )
        draw = Draw.objects.create(
            edition=ed,
            name="Men's Doubles",
            slug="mens-doubles",
            gender_category=Draw.GenderCategory.MEN,
            is_doubles=True,
            published_notified_at=timezone.now(),
        )
        pair_a = _create_doubles_entrant(draw, self.comps[1], self.comps[2])
        pair_b = _create_doubles_entrant(draw, self.comps[3], self.comps[4])
        pair_c = _create_doubles_entrant(draw, self.comps[5], self.comps[6])
        r1 = Round.objects.create(draw=draw, round_number=1, name="Semi-Finals")
        r2 = Round.objects.create(draw=draw, round_number=2, name="Final")

        sf = TournamentMatch.objects.create(
            draw=draw, round=r1, position_in_round=1, source_key="r1-m1",
            entrant_a=pair_a, entrant_b=pair_b,
        )
        TournamentMatch.objects.create(
            draw=draw, round=r2, position_in_round=1, source_key="r2-m1",
            source_match_a=sf, entrant_b=pair_c,
        )

        # P1 (paired with P2) submits Semi-Final win over P3 & P4
        resp, msgs = self._run_and_capture(
            lambda: self.client.post(
                f"/v1/competitions/brookside-cup/results/entry/{sf.id}/",
                data=json.dumps(
                    {
                        "outcome": "won",
                        "sets": [
                            {"my_games": 6, "opp_games": 4},
                            {"my_games": 6, "opp_games": 3},
                        ],
                    }
                ),
                content_type="application/json",
                **_auth_header(self.users[1]),
            )
        )
        self.assertEqual(resp.status_code, 200)
        by_tok = {m["to"]: m for m in msgs}
        # P1 (actor) excluded; P2 (partner) & P3, P4 (opponents) get Result Recorded; P5 & P6 get Next Opponent Ready
        self.assertEqual(
            set(by_tok.keys()),
            {
                "ExponentPushToken[tm_p2]",
                "ExponentPushToken[tm_p3]",
                "ExponentPushToken[tm_p4]",
                "ExponentPushToken[tm_p5]",
                "ExponentPushToken[tm_p6]",
            },
        )
        for p_idx in (2, 3, 4):
            msg = by_tok[f"ExponentPushToken[tm_p{p_idx}]"]
            self.assertEqual(msg["title"], "Men's Doubles — Result Recorded")
            self.assertEqual(msg["data"]["type"], "tournament_match_result")
            self.assertEqual(msg["data"]["href"], "/competitions/brookside-cup/enter")
            self.assertIn("6-4 6-3", msg["body"])
        self.assertEqual(by_tok["ExponentPushToken[tm_p5]"]["title"], "Men's Doubles — Next Opponent Ready")
        self.assertEqual(by_tok["ExponentPushToken[tm_p6]"]["title"], "Men's Doubles — Next Opponent Ready")

    def test_organiser_result_stamps_result_notified_at_preventing_player_duplicate(self):
        # Draft edition organiser update must NOT stamp result_notified_at
        _, _, entrants_draft, (qf_draft, *_) = self._build_8_bracket(
            2048, status=CompetitionEdition.Status.ACTIVE, is_public=False
        )
        draft_resp, draft_msgs = self._patch_match(
            qf_draft.id, winner_id=entrants_draft[1].id, raw_score="6-0 6-0"
        )
        self.assertEqual(draft_resp.status_code, 200)
        self.assertEqual(draft_msgs, [])
        qf_draft.refresh_from_db()
        self.assertIsNone(qf_draft.result_notified_at)

        # Live public edition organiser update stamps result_notified_at and notifies
        _, _, entrants, (qf1, *_) = self._build_8_bracket(2049)
        org_resp, org_msgs = self._patch_match(
            qf1.id, winner_id=entrants[1].id, raw_score="6-4 6-4"
        )
        self.assertEqual(org_resp.status_code, 200)
        self.assertEqual(
            {m["to"] for m in org_msgs},
            {
                "ExponentPushToken[tm_p1]",
                "ExponentPushToken[tm_p2]",
                "ExponentPushToken[tm_p3]",
                "ExponentPushToken[tm_p4]",
            },
        )
        qf1.refresh_from_db()
        self.assertIsNotNone(qf1.result_notified_at)

        # Player deletes and re-submits QF1 -> result_notified_at prevents duplicate notifications
        del_resp, del_msgs = self._run_and_capture(
            lambda: self.client.delete(
                f"/v1/competitions/brookside-cup/results/entry/{qf1.id}/",
                **_auth_header(self.users[1]),
            )
        )
        self.assertEqual(del_resp.status_code, 200)
        self.assertEqual(del_msgs, [])

        resub_resp, resub_msgs = self._run_and_capture(
            lambda: self.client.post(
                f"/v1/competitions/brookside-cup/results/entry/{qf1.id}/",
                data=json.dumps(
                    {
                        "outcome": "won",
                        "sets": [
                            {"my_games": 6, "opp_games": 4},
                            {"my_games": 6, "opp_games": 4},
                        ],
                    }
                ),
                content_type="application/json",
                **_auth_header(self.users[1]),
            )
        )
        self.assertEqual(resub_resp.status_code, 200)
        self.assertEqual(resub_msgs, [])
