import datetime
import json

from django.contrib.auth.models import Group, User
from django.core.management import call_command
from django.test import TestCase, override_settings

from api.auth import create_access_token
from competitions.models import (
    Competition,
    CompetitionEdition,
    Competitor,
    Draw,
    DrawEntrant,
    DrawEntrantMember,
    EditionRating,
)
from competitions.permissions import BROOKSIDE_ORGANISER_GROUP
from competitions.services.competitor_merge import (
    CompetitorMergeConflictError,
    CompetitorMergeRequest,
    merge_competitors,
)
from ladder.models import (
    AccountDeletionRequest,
    DraftRemoval,
    Ladder,
    League,
    Player as LadderPlayer,
    Result,
    Season,
)
from ladder.services.account_deletion import (
    anonymize_players,
    process_account_deletion_request,
)
from ladder.services.player import PlayerStatsService
from ladder.services.player_merge import (
    LadderPlayerMergeBatchRequest,
    LadderPlayerMergeConflictError,
    LadderPlayerMergeNotFoundError,
    LadderPlayerMergeRequest,
    LadderPlayerMergeValidationError,
    merge_ladder_players,
    merge_ladder_players_batch,
)


def _make_season(name: str, year: int, round_num: int = 1) -> Season:
    return Season.objects.create(
        name=name,
        start_date=datetime.date(year, 5, 1),
        end_date=datetime.date(year, 6, 30),
        season_round=round_num,
    )


def _record_match(
    ladder: Ladder,
    winner: LadderPlayer,
    loser: LadderPlayer,
    loser_score: int = 4,
    match_date: datetime.date | None = None,
) -> tuple[Result, Result]:
    dt = match_date or ladder.season.start_date
    r1 = Result.objects.create(
        ladder=ladder, player=winner, opponent=loser, result=9, date_added=dt
    )
    r2 = Result.objects.create(
        ladder=ladder, player=loser, opponent=winner, result=loser_score, date_added=dt
    )
    return r1, r2


class LadderPlayerMergeServiceTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        call_command("seed_brookside_rulesets")
        cls.season_2022 = _make_season("Summer 2022", 2022, 1)
        cls.season_2023 = _make_season("Summer 2023", 2023, 1)
        cls.season_2024 = _make_season("Summer 2024", 2024, 1)
        cls.lad_2022_d1 = Ladder.objects.create(
            season=cls.season_2022, division=1, ladder_type="S"
        )
        cls.lad_2023_d1 = Ladder.objects.create(
            season=cls.season_2023, division=1, ladder_type="S"
        )
        cls.lad_2023_d2 = Ladder.objects.create(
            season=cls.season_2023, division=2, ladder_type="S"
        )
        cls.lad_2024_d1 = Ladder.objects.create(
            season=cls.season_2024, division=1, ladder_type="S"
        )

    def test_merge_moves_leagues_results_draft_removals_competitor_and_history(self):
        user = User.objects.create_user(
            username="ralph@example.com", email="ralph@example.com", password="pw"
        )
        opp = LadderPlayer.objects.create(first_name="Alex", last_name="Opp")
        src = LadderPlayer.objects.create(first_name="Ralph", last_name="Wherle")
        tgt = LadderPlayer.objects.create(
            first_name="Ralph", last_name="Wehrle", user=user
        )
        comp = Competitor.objects.create(
            first_name="Ralph", last_name="Wherle", ladder_player=src
        )

        League.objects.create(ladder=self.lad_2022_d1, player=src, sort_order=10)
        League.objects.create(ladder=self.lad_2022_d1, player=opp, sort_order=20)
        _record_match(self.lad_2022_d1, src, opp, loser_score=3)
        DraftRemoval.objects.create(
            season=self.season_2022, player=src, from_division=1, note="injured"
        )

        League.objects.create(ladder=self.lad_2024_d1, player=tgt, sort_order=10)
        League.objects.create(ladder=self.lad_2024_d1, player=opp, sort_order=20)
        _record_match(self.lad_2024_d1, tgt, opp, loser_score=5)

        src_id = src.id
        src_slug = src.slug

        # Dry run leaves DB completely untouched
        dry = merge_ladder_players(
            LadderPlayerMergeRequest(
                source_player_id=src_id, target_player_id=tgt.id
            ),
            dry_run=True,
        )
        self.assertTrue(dry["dry_run"])
        self.assertTrue(dry["can_merge"])
        self.assertFalse(dry["applied"])
        self.assertEqual(dry["stats"]["leagues_moved"], 1)
        self.assertEqual(dry["stats"]["results_as_player_repointed"], 1)
        self.assertEqual(dry["stats"]["results_as_opponent_repointed"], 1)
        self.assertEqual(dry["stats"]["draft_removals_repointed"], 1)
        self.assertTrue(dry["stats"]["competitor_relinked"])
        self.assertTrue(LadderPlayer.objects.filter(pk=src_id).exists())
        tgt.refresh_from_db()
        self.assertEqual(tgt.merge_history, "")

        # Live merge
        live = merge_ladder_players(
            LadderPlayerMergeRequest(
                source_player_id=src_id,
                target_player_id=tgt.id,
                canonical_first_name="Ralph",
                canonical_last_name="Wehrle",
            ),
            dry_run=False,
        )
        self.assertTrue(live["applied"])
        self.assertFalse(LadderPlayer.objects.filter(pk=src_id).exists())

        tgt.refresh_from_db()
        self.assertIn(f"ladder.Player #{src_id}", tgt.merge_history)
        self.assertIn("Ralph Wherle", tgt.merge_history)
        self.assertIn(f"slug={src_slug}", tgt.merge_history)
        self.assertEqual(League.objects.filter(player=tgt).count(), 2)
        self.assertEqual(Result.objects.filter(player=tgt).count(), 2)
        self.assertEqual(Result.objects.filter(opponent=tgt).count(), 2)
        self.assertEqual(DraftRemoval.objects.filter(player=tgt).count(), 1)

        comp.refresh_from_db()
        self.assertEqual(comp.ladder_player_id, tgt.id)
        self.assertEqual(comp.user_id, user.id)

        # Consolidated ladder profile reflects both matches & both divisions
        profile = PlayerStatsService.get_player_profile(tgt, authenticated=True)
        self.assertEqual(profile["player_stats"]["played"], 2)
        self.assertEqual(profile["player_stats"]["win_rate"], "100.00 %")
        self.assertEqual(len(profile["league_set"]), 2)

    def test_guardrails_played_each_other_conflicting_result_same_season_and_users(self):
        opp = LadderPlayer.objects.create(first_name="Third", last_name="Player")
        a = LadderPlayer.objects.create(first_name="A", last_name="One")
        b = LadderPlayer.objects.create(first_name="B", last_name="Two")

        # Self merge -> 400 validation error
        with self.assertRaises(LadderPlayerMergeValidationError):
            merge_ladder_players(
                LadderPlayerMergeRequest(source_player_id=a.id, target_player_id=a.id)
            )
        # Missing -> 404
        with self.assertRaises(LadderPlayerMergeNotFoundError):
            merge_ladder_players(
                LadderPlayerMergeRequest(source_player_id=999999, target_player_id=a.id)
            )

        # Same division + played each other + conflicting result against same third opponent
        League.objects.create(ladder=self.lad_2022_d1, player=a)
        League.objects.create(ladder=self.lad_2022_d1, player=b)
        _record_match(self.lad_2022_d1, a, b, loser_score=4)
        _record_match(self.lad_2022_d1, a, opp, loser_score=2)
        _record_match(self.lad_2022_d1, b, opp, loser_score=6)

        res = merge_ladder_players(
            LadderPlayerMergeRequest(
                source_player_id=a.id,
                target_player_id=b.id,
                allow_same_season=True,
            ),
            dry_run=True,
        )
        self.assertFalse(res["can_merge"])
        codes = {bl["code"] for bl in res["blockers"]}
        self.assertIn("played_each_other", codes)
        self.assertIn("conflicting_result", codes)
        self.assertNotIn("same_division", codes)

        # Clean same_division (no conflicting results) blocked by default, deduplicates when allowed
        c = LadderPlayer.objects.create(first_name="C", last_name="Three")
        d = LadderPlayer.objects.create(first_name="D", last_name="Four")
        League.objects.create(ladder=self.lad_2023_d1, player=c)
        League.objects.create(ladder=self.lad_2023_d1, player=d)
        with self.assertRaises(LadderPlayerMergeConflictError) as ctx_sd:
            merge_ladder_players(
                LadderPlayerMergeRequest(source_player_id=c.id, target_player_id=d.id)
            )
        self.assertEqual(ctx_sd.exception.result["blockers"][0]["code"], "same_division")
        ok_sd = merge_ladder_players(
            LadderPlayerMergeRequest(
                source_player_id=c.id,
                target_player_id=d.id,
                allow_same_season=True,
            )
        )
        self.assertTrue(ok_sd["applied"])
        self.assertEqual(ok_sd["stats"]["leagues_deduplicated"], 1)
        self.assertEqual(League.objects.filter(ladder=self.lad_2023_d1, player=d).count(), 1)

        # Same season (different divisions) blocked by default, overridable
        e = LadderPlayer.objects.create(first_name="E", last_name="Five")
        f = LadderPlayer.objects.create(first_name="F", last_name="Six")
        League.objects.create(ladder=self.lad_2023_d1, player=e)
        League.objects.create(ladder=self.lad_2023_d2, player=f)
        with self.assertRaises(LadderPlayerMergeConflictError) as ctx_ss:
            merge_ladder_players(
                LadderPlayerMergeRequest(source_player_id=e.id, target_player_id=f.id)
            )
        self.assertEqual(ctx_ss.exception.result["blockers"][0]["code"], "same_season")
        ok_ss = merge_ladder_players(
            LadderPlayerMergeRequest(
                source_player_id=e.id,
                target_player_id=f.id,
                allow_same_season=True,
            )
        )
        self.assertTrue(ok_ss["applied"])
        self.assertEqual(League.objects.filter(player=f).count(), 2)

        # Conflicting users & competitors + anonymized player
        u1 = User.objects.create_user(username="lu1@example.com", email="lu1@example.com", password="pw")
        u2 = User.objects.create_user(username="lu2@example.com", email="lu2@example.com", password="pw")
        g = LadderPlayer.objects.create(first_name="G", last_name="Seven", user=u1)
        h = LadderPlayer.objects.create(first_name="H", last_name="Eight", user=u2)
        c_g = Competitor.objects.create(first_name="G", last_name="Seven", ladder_player=g)
        c_h = Competitor.objects.create(first_name="H", last_name="Eight", ladder_player=h)

        with self.assertRaises(LadderPlayerMergeConflictError) as ctx_uc:
            merge_ladder_players(
                LadderPlayerMergeRequest(source_player_id=g.id, target_player_id=h.id)
            )
        uc_codes = {bl["code"] for bl in ctx_uc.exception.result["blockers"]}
        self.assertIn("conflicting_users", uc_codes)
        self.assertIn("conflicting_competitors", uc_codes)

        ok_uc = merge_ladder_players(
            LadderPlayerMergeRequest(
                source_player_id=g.id,
                target_player_id=h.id,
                user_choice="take_source",
                competitor_choice="take_source",
            )
        )
        self.assertTrue(ok_uc["applied"])
        h.refresh_from_db()
        c_g.refresh_from_db()
        c_h.refresh_from_db()
        self.assertEqual(h.user_id, u1.id)
        self.assertEqual(c_g.ladder_player_id, h.id)
        self.assertIsNone(c_h.ladder_player_id)

        anon = LadderPlayer.objects.create(
            first_name="Former", last_name="Member", is_anonymized=True
        )
        with self.assertRaises(LadderPlayerMergeConflictError) as ctx_anon:
            merge_ladder_players(
                LadderPlayerMergeRequest(source_player_id=anon.id, target_player_id=h.id)
            )
        self.assertEqual(
            ctx_anon.exception.result["blockers"][0]["code"], "anonymized_player"
        )

    def test_chain_batch_rollback_and_gdpr_scrubbing(self):
        p1 = LadderPlayer.objects.create(first_name="P", last_name="One")
        p2 = LadderPlayer.objects.create(first_name="P", last_name="Two")
        p3 = LadderPlayer.objects.create(first_name="P", last_name="Three")
        p1_id, p2_id = p1.id, p2.id

        # Failing live batch rolls back all items atomically
        bad_payload, ok_bad = merge_ladder_players_batch(
            LadderPlayerMergeBatchRequest(
                merges=[
                    LadderPlayerMergeRequest(source_player_id=p1_id, target_player_id=p2_id),
                    LadderPlayerMergeRequest(source_player_id=999999, target_player_id=p3.id),
                ]
            ),
            dry_run=False,
        )
        self.assertFalse(ok_bad)
        self.assertFalse(bad_payload["applied"])
        self.assertEqual(LadderPlayer.objects.filter(pk__in=[p1_id, p2_id, p3.id]).count(), 3)

        # Chained batch merge: p1 -> p2, p2 -> p3 preserves both entries in merge_history
        ok_payload, ok = merge_ladder_players_batch(
            LadderPlayerMergeBatchRequest(
                merges=[
                    LadderPlayerMergeRequest(source_player_id=p1_id, target_player_id=p2_id),
                    LadderPlayerMergeRequest(source_player_id=p2_id, target_player_id=p3.id),
                ]
            ),
            dry_run=False,
        )
        self.assertTrue(ok)
        self.assertTrue(ok_payload["applied"])
        p3.refresh_from_db()
        self.assertIn(f"#{p1_id}", p3.merge_history)
        self.assertIn(f"#{p2_id}", p3.merge_history)

        # anonymize_players scrubs merge_history
        anonymize_players(LadderPlayer.objects.filter(pk=p3.id))
        p3.refresh_from_db()
        self.assertEqual(p3.merge_history, "")

        # process_account_deletion_request scrubs Player.merge_history
        u = User.objects.create_user(username="ldel@example.com", email="ldel@example.com", password="pw")
        p_del = LadderPlayer.objects.create(
            first_name="Del",
            last_name="Player",
            user=u,
            merge_history="2026-12-30: Merged ladder.Player #5 into #6",
        )
        req = AccountDeletionRequest.objects.create(
            user=u, email="ldel@example.com", full_name="Del Player"
        )
        process_account_deletion_request(req)
        p_del.refresh_from_db()
        self.assertTrue(p_del.is_anonymized)
        self.assertEqual(p_del.merge_history, "")

    def test_integrated_competitor_merge_with_ladder_player_merge(self):
        user = User.objects.create_user(
            username="rmech@example.com", email="rmech@example.com", password="pw"
        )
        opp = LadderPlayer.objects.create(first_name="Opp", last_name="Player")
        lp_old = LadderPlayer.objects.create(first_name="Richard", last_name="Mechan")
        lp_new = LadderPlayer.objects.create(
            first_name="Richard", last_name="Mechen", user=user
        )
        League.objects.create(ladder=self.lad_2022_d1, player=lp_old)
        _record_match(self.lad_2022_d1, lp_old, opp, loser_score=3)
        DraftRemoval.objects.create(
            season=self.season_2022, player=lp_old, from_division=1
        )
        League.objects.create(ladder=self.lad_2024_d1, player=lp_new)

        c_old = Competitor.objects.create(
            first_name="Richard", last_name="Mechan", ladder_player=lp_old
        )
        c_new = Competitor.objects.create(
            first_name="Richard", last_name="Mechen", ladder_player=lp_new, user=user
        )

        comp = Competition.objects.create(
            name="Brookside Handicap",
            slug="brookside-handicap",
            competition_type=Competition.CompetitionType.HANDICAP,
        )
        ed = CompetitionEdition.objects.create(
            competition=comp, year=2022, slug="2022", name="Brookside 2022", is_public=True
        )
        draw = Draw.objects.create(
            edition=ed, name="Men's Singles", slug="mens-singles", gender_category="men"
        )
        ent = DrawEntrant.objects.create(draw=draw, source_key="e1", raw_label="Richard Mechan")
        DrawEntrantMember.objects.create(
            entrant=ent, competitor=c_old, slot=1, raw_name="Richard Mechan"
        )
        EditionRating.objects.create(edition=ed, category="men", grade="D", competitor=c_old)

        lp_old_id = lp_old.id
        c_old_id = c_old.id

        # 1. Dry-run with merge_into_target leaves BOTH Competitor and ladder.Player untouched
        dry = merge_competitors(
            CompetitorMergeRequest(
                source_competitor_id=c_old_id,
                target_competitor_id=c_new.id,
                ladder_player_choice="merge_into_target",
            ),
            dry_run=True,
        )
        self.assertTrue(dry["can_merge"])
        self.assertTrue(dry["dry_run"])
        self.assertFalse(dry["applied"])
        self.assertEqual(dry["stats"]["ladder_players_merged"], 1)
        self.assertEqual(dry["stats"]["ladder_leagues_moved"], 1)
        self.assertEqual(dry["stats"]["ladder_results_repointed"], 2)
        self.assertEqual(dry["stats"]["ladder_draft_removals_repointed"], 1)
        self.assertTrue(Competitor.objects.filter(pk=c_old_id).exists())
        self.assertTrue(LadderPlayer.objects.filter(pk=lp_old_id).exists())
        self.assertEqual(League.objects.filter(player=lp_old).count(), 1)

        # 2. Live merge consolidates BOTH Competitor and ladder.Player and deletes both old rows
        live = merge_competitors(
            CompetitorMergeRequest(
                source_competitor_id=c_old_id,
                target_competitor_id=c_new.id,
                ladder_player_choice="merge_into_target",
            ),
            dry_run=False,
        )
        self.assertTrue(live["applied"])
        self.assertFalse(Competitor.objects.filter(pk=c_old_id).exists())
        self.assertFalse(LadderPlayer.objects.filter(pk=lp_old_id).exists())
        c_new.refresh_from_db()
        lp_new.refresh_from_db()
        self.assertEqual(c_new.ladder_player_id, lp_new.id)
        self.assertEqual(League.objects.filter(player=lp_new).count(), 2)
        self.assertEqual(Result.objects.filter(player=lp_new).count(), 1)
        self.assertEqual(DraftRemoval.objects.filter(player=lp_new).count(), 1)
        self.assertIn(f"#{lp_old_id}", lp_new.merge_history)

        # 3. merge_into_source direction keeps source ladder.Player and deletes target's old one
        lp_s = LadderPlayer.objects.create(first_name="Keep", last_name="Me")
        lp_t = LadderPlayer.objects.create(first_name="Old", last_name="Me")
        League.objects.create(ladder=self.lad_2022_d1, player=lp_s)
        League.objects.create(ladder=self.lad_2024_d1, player=lp_t)
        c_s = Competitor.objects.create(first_name="Keep", last_name="Me", ladder_player=lp_s)
        c_t = Competitor.objects.create(first_name="Old", last_name="Me", ladder_player=lp_t)
        lp_t_id = lp_t.id

        res_src = merge_competitors(
            CompetitorMergeRequest(
                source_competitor_id=c_s.id,
                target_competitor_id=c_t.id,
                ladder_player_choice="merge_into_source",
            )
        )
        self.assertTrue(res_src["applied"])
        self.assertFalse(LadderPlayer.objects.filter(pk=lp_t_id).exists())
        c_t.refresh_from_db()
        self.assertEqual(c_t.ladder_player_id, lp_s.id)
        self.assertEqual(League.objects.filter(player=lp_s).count(), 2)

        # 4. Ladder blocker (played_each_other) blocks entire Competitor merge cleanly
        lp_x = LadderPlayer.objects.create(first_name="X", last_name="Guy")
        lp_y = LadderPlayer.objects.create(first_name="Y", last_name="Guy")
        _record_match(self.lad_2023_d1, lp_x, lp_y, loser_score=2)
        c_x = Competitor.objects.create(first_name="X", last_name="Guy", ladder_player=lp_x)
        c_y = Competitor.objects.create(first_name="Y", last_name="Guy", ladder_player=lp_y)
        with self.assertRaises(CompetitorMergeConflictError) as ctx_block:
            merge_competitors(
                CompetitorMergeRequest(
                    source_competitor_id=c_x.id,
                    target_competitor_id=c_y.id,
                    ladder_player_choice="merge_into_target",
                )
            )
        self.assertIn(
            "played_each_other",
            {bl["code"] for bl in ctx_block.exception.result["blockers"]},
        )
        self.assertTrue(Competitor.objects.filter(pk=c_x.id).exists())
        self.assertTrue(LadderPlayer.objects.filter(pk=lp_x.id).exists())

        # 5. Same season blocks by default, allowed with allow_same_ladder_season=True
        lp_m = LadderPlayer.objects.create(first_name="M", last_name="Same")
        lp_n = LadderPlayer.objects.create(first_name="N", last_name="Same")
        League.objects.create(ladder=self.lad_2023_d1, player=lp_m)
        League.objects.create(ladder=self.lad_2023_d2, player=lp_n)
        c_m = Competitor.objects.create(first_name="M", last_name="Same", ladder_player=lp_m)
        c_n = Competitor.objects.create(first_name="N", last_name="Same", ladder_player=lp_n)
        with self.assertRaises(CompetitorMergeConflictError):
            merge_competitors(
                CompetitorMergeRequest(
                    source_competitor_id=c_m.id,
                    target_competitor_id=c_n.id,
                    ladder_player_choice="merge_into_target",
                )
            )
        ok_same = merge_competitors(
            CompetitorMergeRequest(
                source_competitor_id=c_m.id,
                target_competitor_id=c_n.id,
                ladder_player_choice="merge_into_target",
                allow_same_ladder_season=True,
            )
        )
        self.assertTrue(ok_same["applied"])
        self.assertEqual(ok_same["stats"]["ladder_leagues_moved"], 1)


@override_settings(COMPETITIONS_IMPORT_API_KEY="ladder-merge-key-abc")
class LadderPlayerMergeAdminApiTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.regular_user = User.objects.create_user(
            username="lmem@example.com", email="lmem@example.com", password="pw"
        )
        cls.org_user = User.objects.create_user(
            username="lorg@example.com", email="lorg@example.com", password="pw"
        )
        grp, _ = Group.objects.get_or_create(name=BROOKSIDE_ORGANISER_GROUP)
        cls.org_user.groups.add(grp)
        cls.staff_user = User.objects.create_user(
            username="lstaff@example.com",
            email="lstaff@example.com",
            password="pw",
            is_staff=True,
        )

        cls.s2024 = _make_season("Summer 2024", 2024, 1)
        cls.s2025 = _make_season("Summer 2025", 2025, 1)
        cls.l2024 = Ladder.objects.create(season=cls.s2024, division=2, ladder_type="S")
        cls.l2025 = Ladder.objects.create(season=cls.s2025, division=1, ladder_type="S")

        cls.lp_opp = LadderPlayer.objects.create(first_name="Opp", last_name="Guy")
        cls.lp_old = LadderPlayer.objects.create(first_name="Ardu", last_name="Wakil")
        cls.lp_new = LadderPlayer.objects.create(
            first_name="Ardu", last_name="Vakil", user=cls.regular_user
        )
        League.objects.create(ladder=cls.l2024, player=cls.lp_old)
        _record_match(cls.l2024, cls.lp_old, cls.lp_opp, loser_score=3)
        League.objects.create(ladder=cls.l2025, player=cls.lp_new)

        cls.c_old = Competitor.objects.create(
            first_name="Ardu", last_name="Wakil", ladder_player=cls.lp_old
        )
        cls.c_new = Competitor.objects.create(
            first_name="Ardu",
            last_name="Vakil",
            ladder_player=cls.lp_new,
            user=cls.regular_user,
        )

    def _headers(self) -> dict:
        return {"HTTP_X_API_KEY": "ladder-merge-key-abc"}

    def test_auth_schema_detail_patch_and_merge_endpoints(self):
        mem_tok, _ = create_access_token(self.regular_user)
        org_tok, _ = create_access_token(self.org_user)
        staff_tok, _ = create_access_token(self.staff_user)

        for url in [
            f"/v1/competitions/admin/ladder-players/{self.lp_new.id}/",
        ]:
            self.assertEqual(self.client.get(url).status_code, 401)
            self.assertEqual(
                self.client.get(url, HTTP_AUTHORIZATION=f"Bearer {mem_tok}").status_code,
                401,
            )
            self.assertEqual(
                self.client.get(url, HTTP_AUTHORIZATION=f"Bearer {org_tok}").status_code,
                401,
            )
            self.assertEqual(
                self.client.get(url, HTTP_X_API_KEY="wrong").status_code, 401
            )
            self.assertEqual(
                self.client.get(url, HTTP_AUTHORIZATION=f"Bearer {staff_tok}").status_code,
                200,
            )
            self.assertEqual(self.client.get(url, **self._headers()).status_code, 200)

        schema = self.client.get(
            "/v1/competitions/admin/schema/", **self._headers()
        ).json()
        self.assertIn("ladder_player_merge_schema", schema)
        self.assertIn("ladder_player_merge_batch_schema", schema)
        self.assertIn("ladder_player_update_schema", schema)

        # List includes leagues_count, results_count, merge_history (scoped via q)
        lst = self.client.get(
            "/v1/competitions/admin/ladder-players/?q=Ardu", **self._headers()
        ).json()
        self.assertEqual(lst["total"], 2)
        old_row = next(i for i in lst["items"] if i["id"] == self.lp_old.id)
        self.assertEqual(old_row["leagues_count"], 1)
        self.assertEqual(old_row["results_count"], 1)
        self.assertEqual(old_row["seasons_active"], [2024])
        self.assertEqual(old_row["merge_history"], "")

        # Detail
        det = self.client.get(
            f"/v1/competitions/admin/ladder-players/{self.lp_old.id}/",
            **self._headers(),
        ).json()
        self.assertEqual(det["linked_competitor_id"], self.c_old.id)
        self.assertEqual(len(det["leagues"]), 1)
        self.assertEqual(det["leagues"][0]["division"], 2)
        self.assertEqual(det["leagues"][0]["season_year"], 2024)

        # PATCH trims whitespace and rejects blank first_name
        self.assertEqual(
            self.client.patch(
                f"/v1/competitions/admin/ladder-players/{self.lp_new.id}/",
                data=json.dumps({"first_name": "   "}),
                content_type="application/json",
                **self._headers(),
            ).status_code,
            400,
        )
        patched = self.client.patch(
            f"/v1/competitions/admin/ladder-players/{self.lp_new.id}/",
            data=json.dumps({"first_name": "  Ardu  ", "last_name": "  Vakil  "}),
            content_type="application/json",
            **self._headers(),
        )
        self.assertEqual(patched.status_code, 200)
        self.assertEqual(patched.json()["display_name"], "Ardu Vakil")

        # Standalone ladder merge conflict (409 when competitors conflict under auto)
        conflict = self.client.post(
            "/v1/competitions/admin/ladder-players/merge/",
            data=json.dumps(
                {
                    "source_player_id": self.lp_old.id,
                    "target_player_id": self.lp_new.id,
                }
            ),
            content_type="application/json",
            **self._headers(),
        )
        self.assertEqual(conflict.status_code, 409)

        # Self 400 / missing 404
        self.assertEqual(
            self.client.post(
                "/v1/competitions/admin/ladder-players/merge/",
                data=json.dumps(
                    {
                        "source_player_id": self.lp_old.id,
                        "target_player_id": self.lp_old.id,
                    }
                ),
                content_type="application/json",
                **self._headers(),
            ).status_code,
            400,
        )
        self.assertEqual(
            self.client.post(
                "/v1/competitions/admin/ladder-players/merge/",
                data=json.dumps(
                    {
                        "source_player_id": 999999,
                        "target_player_id": self.lp_new.id,
                    }
                ),
                content_type="application/json",
                **self._headers(),
            ).status_code,
            404,
        )

        # Batch rollback returns 409
        b_fail = self.client.post(
            "/v1/competitions/admin/ladder-players/merge/batch/",
            data=json.dumps(
                {
                    "merges": [
                        {
                            "source_player_id": self.lp_old.id,
                            "target_player_id": self.lp_new.id,
                            "competitor_choice": "keep_target",
                        },
                        {
                            "source_player_id": 999999,
                            "target_player_id": self.lp_new.id,
                        },
                    ]
                }
            ),
            content_type="application/json",
            **self._headers(),
        )
        self.assertEqual(b_fail.status_code, 409)
        self.assertFalse(b_fail.json()["applied"])
        self.assertTrue(LadderPlayer.objects.filter(pk=self.lp_old.id).exists())

        # Integrated competitor merge via API with ladder_player_choice='merge_into_target'
        comp_merge = self.client.post(
            "/v1/competitions/admin/competitors/merge/",
            data=json.dumps(
                {
                    "source_competitor_id": self.c_old.id,
                    "target_competitor_id": self.c_new.id,
                    "ladder_player_choice": "merge_into_target",
                }
            ),
            content_type="application/json",
            **self._headers(),
        )
        self.assertEqual(comp_merge.status_code, 200)
        cm_data = comp_merge.json()
        self.assertTrue(cm_data["applied"])
        self.assertEqual(cm_data["stats"]["ladder_players_merged"], 1)
        self.assertEqual(cm_data["stats"]["ladder_leagues_moved"], 1)
        self.assertEqual(cm_data["stats"]["ladder_results_repointed"], 2)
        self.assertFalse(LadderPlayer.objects.filter(pk=self.lp_old.id).exists())
        self.assertFalse(Competitor.objects.filter(pk=self.c_old.id).exists())
