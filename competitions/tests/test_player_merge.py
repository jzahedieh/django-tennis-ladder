import datetime
import json

from django.contrib.auth.models import User
from django.core.management import call_command
from django.test import TestCase, override_settings

from competitions.models import (
    Competition,
    CompetitionEdition,
    Draw,
    DrawEntrant,
    DrawEntrantMember,
    EditionRating,
    HandicapRuleSet,
    ImportRun,
    PlayerAlias,
    Round,
    TournamentMatch,
    UnresolvedIdentity,
)
from ladder.models import DraftRemoval, Ladder, League, Player, Result, Season


@override_settings(COMPETITIONS_IMPORT_API_KEY="merge-test-key-123")
class UnifiedPlayerMergeApiTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        call_command("seed_brookside_rulesets")
        cls.ruleset = HandicapRuleSet.objects.get(year=2026)
        cls.headers = {"HTTP_X_API_KEY": "merge-test-key-123"}

        cls.comp = Competition.objects.create(
            name="Brookside Handicap",
            slug="brookside",
            competition_type=Competition.CompetitionType.HANDICAP,
        )
        cls.ed_2025 = CompetitionEdition.objects.create(
            competition=cls.comp,
            year=2025,
            slug="2025",
            name="Brookside 2025",
            status=CompetitionEdition.Status.COMPLETED,
            is_public=True,
            handicap_ruleset=cls.ruleset,
        )
        cls.ed_2026 = CompetitionEdition.objects.create(
            competition=cls.comp,
            year=2026,
            slug="2026",
            name="Brookside 2026",
            status=CompetitionEdition.Status.ACTIVE,
            is_public=True,
            handicap_ruleset=cls.ruleset,
        )

        cls.season_2024 = Season.objects.create(
            name="2024 Round 1",
            start_date=datetime.date(2024, 1, 1),
            end_date=datetime.date(2024, 4, 1),
            season_round=1,
            is_draft=False,
        )
        cls.season_2026 = Season.objects.create(
            name="2026 Round 1",
            start_date=datetime.date(2026, 1, 1),
            end_date=datetime.date(2026, 4, 1),
            season_round=1,
            is_draft=False,
        )
        cls.ladder_2024_d1 = Ladder.objects.create(
            season=cls.season_2024, division=1, ladder_type="First to 9"
        )
        cls.ladder_2026_d2 = Ladder.objects.create(
            season=cls.season_2026, division=2, ladder_type="First to 9"
        )

    def _post_merge(self, body: dict, *, dry_run: bool = False):
        return self.client.post(
            f"/v1/competitions/admin/players/merge/?dry_run={'true' if dry_run else 'false'}",
            data=json.dumps(body),
            content_type="application/json",
            **self.headers,
        )

    def _post_batch(self, merges: list[dict], *, dry_run: bool = False):
        return self.client.post(
            f"/v1/competitions/admin/players/merge/batch/?dry_run={'true' if dry_run else 'false'}",
            data=json.dumps({"merges": merges}),
            content_type="application/json",
            **self.headers,
        )

    def test_admin_schema_and_player_list_detail_patch_endpoints(self):
        schema_resp = self.client.get("/v1/competitions/admin/schema/", **self.headers)
        self.assertEqual(schema_resp.status_code, 200)
        schema_data = schema_resp.json()
        self.assertIn("player_merge_schema", schema_data)
        self.assertIn("player_merge_batch_schema", schema_data)
        self.assertIn("player_update_schema", schema_data)

        u = User.objects.create_user(username="u1@example.com", email="u1@example.com", password="Password123!")
        p = Player.objects.create(first_name="Jon", last_name="Smith", user=u, gender="men")
        PlayerAlias.objects.create(
            player=p, raw_name="Jonathan Smith", normalized_name="jonathan smith", source=PlayerAlias.Source.MANUAL
        )
        League.objects.create(ladder=self.ladder_2026_d2, player=p)

        list_resp = self.client.get(
            "/v1/competitions/admin/players/?q=jonathan&has_ladder=true",
            **self.headers,
        )
        self.assertEqual(list_resp.status_code, 200)
        items = list_resp.json()["items"]
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0]["id"], p.id)
        self.assertEqual(items[0]["leagues_count"], 1)

        detail_resp = self.client.get(
            f"/v1/competitions/admin/players/{p.id}/", **self.headers
        )
        self.assertEqual(detail_resp.status_code, 200)
        self.assertEqual(len(detail_resp.json()["leagues"]), 1)

        patch_resp = self.client.patch(
            f"/v1/competitions/admin/players/{p.id}/",
            data=json.dumps({"first_name": "Jonathan", "club_team_tier": 2, "coach_notes": "Lefty"}),
            content_type="application/json",
            **self.headers,
        )
        self.assertEqual(patch_resp.status_code, 200)
        p.refresh_from_db()
        self.assertEqual(p.first_name, "Jonathan")
        self.assertEqual(p.club_team_tier, 2)
        self.assertEqual(p.coach_notes, "Lefty")
        self.assertTrue(
            PlayerAlias.objects.filter(player=p, normalized_name="jon smith").exists()
        )

    def test_combined_ladder_and_competition_merge_dry_run_and_live(self):
        u_src = User.objects.create_user(username="src@example.com", email="src@example.com", password="Password123!")
        src = Player.objects.create(
            first_name="Rob",
            last_name="Morton",
            user=u_src,
            gender="men",
            club_team_tier=2,
            coach_notes="Source note",
            merge_history="2025-01-01: prior source history",
        )
        tgt = Player.objects.create(
            first_name="Robert",
            last_name="Morton",
            coach_notes="Target note",
        )
        opp = Player.objects.create(first_name="Sam", last_name="Opponent", gender="men")
        partner = Player.objects.create(first_name="Jane", last_name="Partner", gender="women")

        # Ladder records on source & opponent
        League.objects.create(ladder=self.ladder_2024_d1, player=src)
        League.objects.create(ladder=self.ladder_2024_d1, player=opp)
        Result.objects.create(
            ladder=self.ladder_2024_d1, player=src, opponent=opp, result=9, date_added=datetime.date(2024, 2, 1)
        )
        Result.objects.create(
            ladder=self.ladder_2024_d1, player=opp, opponent=src, result=5, date_added=datetime.date(2024, 2, 1)
        )
        DraftRemoval.objects.create(season=self.season_2024, player=src, from_division=1, note="Moved")

        # Competition records: singles draw + mixed doubles draw + ratings + aliases + unresolved identity
        ms_draw = Draw.objects.create(
            edition=self.ed_2026,
            name="Men's Singles",
            slug="mens-singles",
            gender_category=Draw.GenderCategory.MEN,
        )
        ent_s = DrawEntrant.objects.create(draw=ms_draw, raw_label="Rob Morton", effective_grade="TBC")
        DrawEntrantMember.objects.create(entrant=ent_s, player=src, slot=1, raw_name="Rob Morton")

        xd_draw = Draw.objects.create(
            edition=self.ed_2026,
            name="Mixed Doubles",
            slug="mixed-doubles",
            gender_category=Draw.GenderCategory.MIXED,
            is_doubles=True,
        )
        ent_xd = DrawEntrant.objects.create(draw=xd_draw, raw_label="Rob Morton & Jane Partner", effective_grade="TBC")
        DrawEntrantMember.objects.create(entrant=ent_xd, player=src, slot=1, raw_name="Rob Morton")
        DrawEntrantMember.objects.create(entrant=ent_xd, player=partner, slot=2, raw_name="Jane Partner")
        ent_xd.recompute_pair_key(save=True)

        # Target has TBC rating in 2026 men, source has D -> upgrades target & hydrates entrant
        EditionRating.objects.create(edition=self.ed_2026, category="men", player=tgt, grade="TBC")
        EditionRating.objects.create(edition=self.ed_2026, category="men", player=src, grade="D")
        pa_lo, pa_hi = sorted([src.id, partner.id])
        EditionRating.objects.create(
            edition=self.ed_2026,
            category="mixed",
            player_a_id=pa_lo,
            player_b_id=pa_hi,
            grade="C",
        )

        # Aliases: 1 duplicate + 1 distinct with external_id
        PlayerAlias.objects.create(
            player=tgt, raw_name="Bobby Morton", normalized_name="bobby morton", source=PlayerAlias.Source.MANUAL
        )
        PlayerAlias.objects.create(
            player=src, raw_name="Bobby Morton", normalized_name="bobby morton", source=PlayerAlias.Source.MANUAL, external_id="EXT-1"
        )
        PlayerAlias.objects.create(
            player=src, raw_name="R. Morton", normalized_name="r morton", source=PlayerAlias.Source.GSHEETS
        )

        run = ImportRun.objects.create(provider="json", source_ref="t.json", edition=self.ed_2026, status=ImportRun.Status.SUCCEEDED)
        unres = UnresolvedIdentity.objects.create(
            import_run=run,
            raw_name="R. M.",
            normalized_name="r m",
            status=UnresolvedIdentity.Status.LINKED,
            resolved_player=src,
            suggested_candidates_json=[{"kind": "player", "player_id": src.id, "name": "Rob Morton", "score": 0.9}],
        )

        # 1. Dry-run rolls back completely
        dry = self._post_merge(
            {
                "source_player_id": src.id,
                "target_player_id": tgt.id,
                "user_choice": "auto",
                "canonical_first_name": "Robert",
                "canonical_last_name": "Morton",
            },
            dry_run=True,
        )
        self.assertEqual(dry.status_code, 200)
        self.assertTrue(dry.json()["can_merge"])
        self.assertFalse(dry.json()["applied"])
        self.assertTrue(Player.objects.filter(pk=src.id).exists())
        tgt.refresh_from_db()
        self.assertIsNone(tgt.user_id)
        self.assertEqual(tgt.merge_history, "")

        # 2. Live merge applies everything cleanly
        live = self._post_merge(
            {
                "source_player_id": src.id,
                "target_player_id": tgt.id,
                "user_choice": "auto",
            },
            dry_run=False,
        )
        self.assertEqual(live.status_code, 200)
        res = live.json()
        self.assertTrue(res["applied"])
        self.assertFalse(Player.objects.filter(pk=src.id).exists())

        tgt.refresh_from_db()
        self.assertEqual(tgt.user_id, u_src.id)
        self.assertEqual(tgt.gender, "men")
        self.assertEqual(tgt.club_team_tier, 2)
        self.assertIn("Source note", tgt.coach_notes)
        self.assertIn("Target note", tgt.coach_notes)
        self.assertIn("prior source history", tgt.merge_history)
        self.assertIn(f"Merged Player #{src.id}", tgt.merge_history)

        self.assertEqual(League.objects.filter(player=tgt).count(), 1)
        self.assertEqual(Result.objects.filter(player=tgt).count(), 1)
        self.assertEqual(Result.objects.filter(opponent=tgt).count(), 1)
        self.assertEqual(DraftRemoval.objects.filter(player=tgt).count(), 1)

        ent_s.refresh_from_db()
        ent_xd.refresh_from_db()
        self.assertEqual(ent_s.effective_grade, "D")
        self.assertEqual(ent_xd.effective_grade, "C")
        self.assertEqual(
            ent_xd.pair_key,
            f"{min(tgt.id, partner.id)},{max(tgt.id, partner.id)}",
        )

        # Mixed rating re-canonicalized with target + partner
        mixed_r = EditionRating.objects.get(edition=self.ed_2026, category="mixed")
        self.assertEqual(
            (mixed_r.player_a_id, mixed_r.player_b_id),
            (min(tgt.id, partner.id), max(tgt.id, partner.id)),
        )

        # Alias external_id merged, R. Morton moved, Rob Morton created
        self.assertEqual(
            PlayerAlias.objects.get(player=tgt, normalized_name="bobby morton").external_id,
            "EXT-1",
        )
        self.assertTrue(PlayerAlias.objects.filter(player=tgt, normalized_name="r morton").exists())
        self.assertTrue(PlayerAlias.objects.filter(player=tgt, normalized_name="rob morton").exists())

        unres.refresh_from_db()
        self.assertEqual(unres.resolved_player_id, tgt.id)
        self.assertEqual(unres.suggested_candidates_json[0]["player_id"], tgt.id)

    def test_merge_blockers_and_overrides(self):
        # 1. Non-overridable: anonymized_player
        p_anon = Player.objects.create(first_name="Former", last_name="Member", is_anonymized=True)
        p_ok = Player.objects.create(first_name="Alex", last_name="Ok")
        r_anon = self._post_merge({"source_player_id": p_anon.id, "target_player_id": p_ok.id})
        self.assertEqual(r_anon.status_code, 409)
        self.assertIn("anonymized_player", {b["code"] for b in r_anon.json()["blockers"]})

        # 2. Non-overridable: played_each_other (ladder)
        p1 = Player.objects.create(first_name="One", last_name="Player")
        p2 = Player.objects.create(first_name="Two", last_name="Player")
        League.objects.create(ladder=self.ladder_2024_d1, player=p1)
        League.objects.create(ladder=self.ladder_2024_d1, player=p2)
        Result.objects.create(ladder=self.ladder_2024_d1, player=p1, opponent=p2, result=9, date_added=datetime.date(2024, 2, 1))
        Result.objects.create(ladder=self.ladder_2024_d1, player=p2, opponent=p1, result=4, date_added=datetime.date(2024, 2, 1))
        r_played = self._post_merge(
            {"source_player_id": p1.id, "target_player_id": p2.id, "allow_same_ladder_season": True}
        )
        self.assertEqual(r_played.status_code, 409)
        codes = {b["code"] for b in r_played.json()["blockers"]}
        self.assertIn("played_each_other", codes)

        # 3. Overridable: conflicting_edition_rating + conflicting_users
        u_a = User.objects.create_user(username="ua@example.com", email="ua@example.com", password="Password123!")
        u_b = User.objects.create_user(username="ub@example.com", email="ub@example.com", password="Password123!")
        ra = Player.objects.create(first_name="Rate", last_name="A", user=u_a)
        rb = Player.objects.create(first_name="Rate", last_name="B", user=u_b)
        EditionRating.objects.create(edition=self.ed_2025, category="men", player=ra, grade="B")
        EditionRating.objects.create(edition=self.ed_2025, category="men", player=rb, grade="F")

        r_conf = self._post_merge({"source_player_id": ra.id, "target_player_id": rb.id})
        self.assertEqual(r_conf.status_code, 409)
        c_codes = {b["code"] for b in r_conf.json()["blockers"]}
        self.assertIn("conflicting_edition_rating", c_codes)
        self.assertIn("conflicting_users", c_codes)

        r_override = self._post_merge(
            {
                "source_player_id": ra.id,
                "target_player_id": rb.id,
                "user_choice": "take_source",
                "rating_conflict_strategy": "take_source",
            }
        )
        self.assertEqual(r_override.status_code, 200)
        rb.refresh_from_db()
        self.assertEqual(rb.user_id, u_a.id)
        self.assertEqual(EditionRating.objects.get(edition=self.ed_2025, player=rb).grade, "B")

        # 4. Non-overridable: same_doubles_partner + mixed_rating_self_pair + played_each_other_in_draw
        dp1 = Player.objects.create(first_name="D", last_name="One")
        dp2 = Player.objects.create(first_name="D", last_name="Two")
        d_dbl = Draw.objects.create(edition=self.ed_2026, name="Men's Doubles", slug="md-b", gender_category="men", is_doubles=True)
        e_pair = DrawEntrant.objects.create(draw=d_dbl, raw_label="D One & D Two")
        DrawEntrantMember.objects.create(entrant=e_pair, player=dp1, slot=1)
        DrawEntrantMember.objects.create(entrant=e_pair, player=dp2, slot=2)
        lo, hi = sorted([dp1.id, dp2.id])
        EditionRating.objects.create(edition=self.ed_2026, category="mixed", player_a_id=lo, player_b_id=hi, grade="C")
        r_dbl = self._post_merge(
            {"source_player_id": dp1.id, "target_player_id": dp2.id, "allow_same_draw": True}
        )
        self.assertEqual(r_dbl.status_code, 409)
        d_codes = {b["code"] for b in r_dbl.json()["blockers"]}
        self.assertIn("same_doubles_partner", d_codes)
        self.assertIn("mixed_rating_self_pair", d_codes)

        s1 = Player.objects.create(first_name="S", last_name="One")
        s2 = Player.objects.create(first_name="S", last_name="Two")
        d_sng = Draw.objects.create(edition=self.ed_2026, name="Open Singles", slug="os-b", gender_category="open")
        es1 = DrawEntrant.objects.create(draw=d_sng, raw_label="S One")
        es2 = DrawEntrant.objects.create(draw=d_sng, raw_label="S Two")
        DrawEntrantMember.objects.create(entrant=es1, player=s1, slot=1)
        DrawEntrantMember.objects.create(entrant=es2, player=s2, slot=1)
        rnd = Round.objects.create(draw=d_sng, round_number=1, name="Final")
        TournamentMatch.objects.create(draw=d_sng, round=rnd, position_in_round=1, source_key="f-1", entrant_a=es1, entrant_b=es2)
        r_vs = self._post_merge(
            {"source_player_id": s1.id, "target_player_id": s2.id, "allow_same_draw": True}
        )
        self.assertEqual(r_vs.status_code, 409)
        self.assertIn("played_each_other_in_draw", {b["code"] for b in r_vs.json()["blockers"]})

    def test_batch_merge_rolls_back_all_if_any_item_blocked(self):
        a = Player.objects.create(first_name="Batch", last_name="A")
        b = Player.objects.create(first_name="Batch", last_name="B")
        c = Player.objects.create(first_name="Batch", last_name="C", is_anonymized=True)
        d = Player.objects.create(first_name="Batch", last_name="D")

        batch_resp = self._post_batch(
            [
                {"source_player_id": a.id, "target_player_id": b.id},
                {"source_player_id": c.id, "target_player_id": d.id},
            ],
            dry_run=False,
        )
        self.assertEqual(batch_resp.status_code, 409)
        data = batch_resp.json()
        self.assertFalse(data["applied"])
        self.assertEqual(data["succeeded_count"], 1)
        self.assertEqual(data["blocked_count"], 1)
        # First merge MUST have been rolled back because second merge was blocked
        self.assertTrue(Player.objects.filter(pk=a.id).exists())
        self.assertTrue(Player.objects.filter(pk=c.id).exists())
