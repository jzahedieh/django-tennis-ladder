import datetime
from django.contrib.auth.models import User
from django.test import TestCase
from django.urls import reverse

from ladder.models import Ladder, League, Player, Result, Season
from ladder.services.player import PlayerStatsService


class PlayerStatsServiceTest(TestCase):
    def setUp(self):
        self.season = Season.objects.create(
            name="2026 Round 1",
            start_date=datetime.date(2026, 1, 1),
            end_date=datetime.date(2026, 3, 31),
            season_round=1,
            is_draft=False,
        )
        self.ladder = Ladder.objects.create(
            season=self.season,
            division=1,
            ladder_type="Main",
        )
        self.p1 = Player.objects.create(first_name="Alice", last_name="Anderson")
        self.p2 = Player.objects.create(first_name="Bob", last_name="Brown")
        self.p3 = Player.objects.create(first_name="Charlie", last_name="Clark")

        League.objects.create(ladder=self.ladder, player=self.p1, sort_order=1)
        League.objects.create(ladder=self.ladder, player=self.p2, sort_order=2)
        League.objects.create(ladder=self.ladder, player=self.p3, sort_order=3)

        # Match 1: Alice beats Bob 9-7 (close match)
        Result.objects.create(
            ladder=self.ladder,
            player=self.p1,
            opponent=self.p2,
            result=9,
            date_added=datetime.date(2026, 2, 1),
        )
        Result.objects.create(
            ladder=self.ladder,
            player=self.p2,
            opponent=self.p1,
            result=7,
            date_added=datetime.date(2026, 2, 1),
        )

        # Match 2: Alice beats Charlie 9-0 (bagel / dominant win)
        Result.objects.create(
            ladder=self.ladder,
            player=self.p1,
            opponent=self.p3,
            result=9,
            date_added=datetime.date(2026, 2, 10),
        )
        Result.objects.create(
            ladder=self.ladder,
            player=self.p3,
            opponent=self.p1,
            result=0,
            date_added=datetime.date(2026, 2, 10),
        )

    def test_get_player_profile_stats_and_insights(self):
        ctx = PlayerStatsService.get_player_profile(self.p1, authenticated=False)
        stats = ctx["player_stats"]
        insights = ctx["insights"]
        head = ctx["head"]

        self.assertEqual(ctx["player_name"], "Alice A.")
        self.assertEqual(
            PlayerStatsService.get_player_profile(self.p1, authenticated=True)["player_name"],
            "Alice Anderson",
        )
        self.assertEqual(stats["played"], 2)
        self.assertEqual(stats["won"], 2)
        self.assertEqual(stats["lost"], 0)
        self.assertEqual(stats["total_points"], 24)
        self.assertEqual(stats["unique_opponents"], 2)

        self.assertTrue(insights["has_matches"])
        self.assertEqual(insights["longest_win_streak"], 2)
        self.assertEqual(insights["clutch_played"], 1)
        self.assertEqual(insights["clutch_won"], 1)
        self.assertEqual(insights["bagels_won"], 1)
        self.assertEqual(insights["dominant_wins"], 1)
        self.assertEqual(insights["full_completion_rounds"], 1)

        # Check head-to-head Won/Played records
        by_opp = {h["opponent"]: h for h in head}
        self.assertEqual(by_opp[self.p2.id]["won_played_display"], "1/1")
        self.assertEqual(by_opp[self.p2.id]["opponent_name"], "Bob B.")

    def test_get_head_to_head_and_modal_view(self):
        h2h = PlayerStatsService.get_head_to_head(self.p1, self.p2, authenticated=False)
        self.assertEqual(h2h["stats"]["played"], 1)
        self.assertEqual(h2h["stats"]["won"], 1)
        self.assertEqual(h2h["stats"]["lost"], 0)
        self.assertEqual(h2h["stats"]["player_games"], 9)
        self.assertEqual(h2h["stats"]["opponent_games"], 7)
        self.assertEqual(h2h["stats"]["close_matches"], 1)

        # Modal request should render partial without base html nav
        url = reverse("head_to_head", args=(self.p1.id, self.p2.id))
        resp_modal = self.client.get(url + "?modal=1")
        self.assertEqual(resp_modal.status_code, 200)
        self.assertContains(resp_modal, "h2h-detail-content")
        self.assertNotContains(resp_modal, "<html")

        # Standard request should render full page
        resp_full = self.client.get(url)
        self.assertEqual(resp_full.status_code, 200)
        self.assertContains(resp_full, "<html")
        self.assertContains(resp_full, "h2h-detail-content")
        self.assertContains(resp_full, "Alice A. vs Bob B.")

        user = User.objects.create_user(username="h2h_viewer", password="password123")
        self.client.force_login(user)
        resp_auth = self.client.get(url)
        self.assertEqual(resp_auth.status_code, 200)
        self.assertContains(resp_auth, "Alice Anderson vs Bob Brown")

    def test_player_history_view_responsive_labels_and_lightbox(self):
        url = reverse("player_history", args=(self.p1.id,))
        resp = self.client.get(url)
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, "Alice A.")
        self.assertNotContains(resp, "Alice Anderson")
        # Mobile short label and desktop full label
        self.assertContains(resp, "2026 R1 &middot; Div 1")
        self.assertContains(resp, "2026 Round 1 &middot; Division 1")
        # Lightbox modal container and Won / Played header
        self.assertContains(resp, 'id="h2hLightboxModal"')
        self.assertContains(resp, "Won / Played")

        user = User.objects.create_user(username="history_viewer", password="password123")
        self.client.force_login(user)
        auth_resp = self.client.get(url)
        self.assertEqual(auth_resp.status_code, 200)
        self.assertContains(auth_resp, "Alice Anderson")

    def test_incomplete_and_injury_matches_in_profile_and_h2h(self):
        # Match 3: Bob vs Charlie incomplete (6-6, ran out of time)
        Result.objects.create(
            ladder=self.ladder,
            player=self.p2,
            opponent=self.p3,
            result=6,
            incomplete_reason=Result.IncompleteReason.TIME,
            date_added=datetime.date(2026, 2, 15),
        )
        Result.objects.create(
            ladder=self.ladder,
            player=self.p3,
            opponent=self.p2,
            result=6,
            incomplete_reason=Result.IncompleteReason.TIME,
            date_added=datetime.date(2026, 2, 15),
        )

        # Check Bob's profile: 2 played (0W, 1L, 0R, 1I), games won = 7+6=13, games lost = 9+6=15
        bob_ctx = PlayerStatsService.get_player_profile(self.p2, authenticated=True)
        bob_stats = bob_ctx["player_stats"]
        self.assertEqual(bob_stats["played"], 2)
        self.assertEqual(bob_stats["won"], 0)
        self.assertEqual(bob_stats["lost"], 1)
        self.assertEqual(bob_stats["retired"], 0)
        self.assertEqual(bob_stats["incomplete"], 1)
        self.assertEqual(bob_ctx["insights"]["total_games_won"], 13)
        self.assertEqual(bob_ctx["insights"]["total_games_lost"], 15)
        self.assertEqual(bob_ctx["insights"]["recent_form"][0]["outcome_code"], "I")

        # Check H2H between Bob and Charlie: 1 played, 0 won, 0 lost, 1 incomplete (not duplicated!)
        h2h = PlayerStatsService.get_head_to_head(self.p2, self.p3, authenticated=True)
        self.assertEqual(len(h2h["matches"]), 1)
        self.assertEqual(h2h["stats"]["played"], 1)
        self.assertEqual(h2h["stats"]["won"], 0)
        self.assertEqual(h2h["stats"]["lost"], 0)
        self.assertEqual(h2h["stats"]["incomplete"], 1)
        self.assertEqual(h2h["matches"][0]["score_display"], "6 \u2013 6 (Inc.)")

    def test_player_podium_medals_and_rendered_badges(self):
        # Add 4th player Diana with 0 points in Div 1, and a second round in Div 2
        diana = Player.objects.create(first_name="Diana", last_name="Dunn")
        League.objects.create(ladder=self.ladder, player=diana, sort_order=4)

        season2 = Season.objects.create(
            name="2026 Round 2",
            start_date=datetime.date(2026, 4, 1),
            end_date=datetime.date(2026, 6, 30),
            season_round=2,
            is_draft=False,
        )
        ladder2 = Ladder.objects.create(season=season2, division=2, ladder_type="Main")
        League.objects.create(ladder=ladder2, player=self.p2, sort_order=1)
        League.objects.create(ladder=ladder2, player=self.p1, sort_order=2)
        League.objects.create(ladder=ladder2, player=self.p3, sort_order=3)

        # In Round 2 Div 2: Bob beats Alice 9-4 (12 vs 5), Alice beats Charlie 9-6 (12 vs 7), Bob beats Charlie 9-2 (12 vs 3)
        # Totals: Bob 24 (1st), Alice 17 (2nd), Charlie 10 (3rd)
        Result.objects.create(ladder=ladder2, player=self.p2, opponent=self.p1, result=9, date_added=datetime.date(2026, 5, 1))
        Result.objects.create(ladder=ladder2, player=self.p1, opponent=self.p2, result=4, date_added=datetime.date(2026, 5, 1))
        Result.objects.create(ladder=ladder2, player=self.p1, opponent=self.p3, result=9, date_added=datetime.date(2026, 5, 2))
        Result.objects.create(ladder=ladder2, player=self.p3, opponent=self.p1, result=6, date_added=datetime.date(2026, 5, 2))
        Result.objects.create(ladder=ladder2, player=self.p2, opponent=self.p3, result=9, date_added=datetime.date(2026, 5, 3))
        Result.objects.create(ladder=ladder2, player=self.p3, opponent=self.p2, result=2, date_added=datetime.date(2026, 5, 3))

        # Alice: 1 Gold (R1 Div 1) + 1 Silver (R2 Div 2)
        alice_ctx = PlayerStatsService.get_player_profile(self.p1, authenticated=True)
        a_stats = alice_ctx["player_stats"]
        self.assertEqual(a_stats["division_titles"], 1)
        self.assertEqual(a_stats["gold_medals"], 1)
        self.assertEqual(a_stats["silver_medals"], 1)
        self.assertEqual(a_stats["bronze_medals"], 0)
        self.assertEqual(a_stats["podiums"], 2)
        self.assertEqual([(b["place"], b["division"]) for b in a_stats["podium_badges"]], [(1, 1), (2, 2)])
        self.assertEqual(alice_ctx["league_set"][0].division_rank, 2)
        self.assertEqual(alice_ctx["league_set"][0].podium_place, 2)
        self.assertEqual(alice_ctx["league_set"][1].division_rank, 1)
        self.assertEqual(alice_ctx["league_set"][1].podium_place, 1)

        # Charlie: 2 Bronze (R1 Div 1, R2 Div 2)
        charlie_ctx = PlayerStatsService.get_player_profile(self.p3, authenticated=True)
        c_stats = charlie_ctx["player_stats"]
        self.assertEqual(c_stats["gold_medals"], 0)
        self.assertEqual(c_stats["silver_medals"], 0)
        self.assertEqual(c_stats["bronze_medals"], 2)
        self.assertEqual(c_stats["podiums"], 2)

        # Diana: 0 points -> 0 podiums
        diana_ctx = PlayerStatsService.get_player_profile(diana, authenticated=True)
        self.assertEqual(diana_ctx["player_stats"]["podiums"], 0)
        self.assertIsNone(diana_ctx["league_set"][0].podium_place)

        # Verify rendered HTML on Alice's and Charlie's history pages
        alice_resp = self.client.get(reverse("player_history", args=(self.p1.id,)))
        self.assertEqual(alice_resp.status_code, 200)
        self.assertContains(alice_resp, "Podiums")
        self.assertContains(alice_resp, "badge-gold")
        self.assertContains(alice_resp, "badge-silver")
        self.assertContains(alice_resp, "1st")
        self.assertContains(alice_resp, "2nd")

        charlie_resp = self.client.get(reverse("player_history", args=(self.p3.id,)))
        self.assertEqual(charlie_resp.status_code, 200)
        self.assertContains(charlie_resp, "badge-bronze")
        self.assertContains(charlie_resp, "3rd")

