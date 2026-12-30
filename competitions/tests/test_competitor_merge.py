import datetime
import json

from django.contrib.auth.models import Group, User
from django.core.management import call_command
from django.test import RequestFactory, TestCase, override_settings

from api.auth import create_access_token
from competitions.importers.pipeline import run_import
from competitions.importers.providers import CanonicalJSONProvider
from competitions.models import (
    Competition,
    CompetitionEdition,
    Competitor,
    CompetitorAlias,
    Draw,
    DrawEntrant,
    DrawEntrantMember,
    EditionRating,
    HandicapRuleSet,
    ImportRun,
    Round,
    TournamentMatch,
    UnresolvedIdentity,
)
from competitions.permissions import BROOKSIDE_ORGANISER_GROUP
from competitions.services.competitor_merge import (
    CompetitorMergeBatchRequest,
    CompetitorMergeConflictError,
    CompetitorMergeNotFoundError,
    CompetitorMergeRequest,
    CompetitorMergeValidationError,
    merge_competitors,
    merge_competitors_batch,
)
from competitions.services.identity_admin import anonymize_competitors
from competitions.services.profiles import build_competitor_profile
from competitions.services.stats import CompetitionStatsService
from ladder.models import (
    AccountDeletionRequest,
    Ladder,
    League,
    Player as LadderPlayer,
    Season,
)
from ladder.services.account_deletion import process_account_deletion_request


class CompetitorMergeServiceTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        call_command("seed_brookside_rulesets")
        cls.ruleset = HandicapRuleSet.objects.get(year=2026)
        cls.comp = Competition.objects.create(
            name="Brookside Handicap",
            slug="brookside-handicap",
            competition_type=Competition.CompetitionType.HANDICAP,
        )
        cls.ed_2024 = CompetitionEdition.objects.create(
            competition=cls.comp,
            year=2024,
            slug="2024",
            name="Brookside Handicap 2024",
            status=CompetitionEdition.Status.COMPLETED,
            is_public=True,
            handicap_ruleset=cls.ruleset,
        )
        cls.ed_2025 = CompetitionEdition.objects.create(
            competition=cls.comp,
            year=2025,
            slug="2025",
            name="Brookside Handicap 2025",
            status=CompetitionEdition.Status.COMPLETED,
            is_public=True,
            handicap_ruleset=cls.ruleset,
        )
        cls.ed_2026 = CompetitionEdition.objects.create(
            competition=cls.comp,
            year=2026,
            slug="2026",
            name="Brookside Handicap 2026",
            status=CompetitionEdition.Status.ACTIVE,
            is_public=True,
            handicap_ruleset=cls.ruleset,
        )

    def _make_draw_with_entrant(
        self,
        edition: CompetitionEdition,
        slug: str,
        name: str,
        members: list[Competitor],
        *,
        gender_category: str = "men",
        is_doubles: bool = False,
        effective_grade: str = "",
        source_key: str | None = None,
    ) -> tuple[Draw, DrawEntrant]:
        draw, _ = Draw.objects.get_or_create(
            edition=edition,
            slug=slug,
            defaults={
                "name": name,
                "gender_category": gender_category,
                "is_doubles": is_doubles,
                "draw_size": 4,
            },
        )
        key = source_key or f"e-{draw.entrants.count() + 1}"
        entrant = DrawEntrant.objects.create(
            draw=draw,
            source_key=key,
            effective_grade=effective_grade,
            raw_label=" & ".join(m.full_display_name for m in members),
        )
        for idx, member in enumerate(members, start=1):
            DrawEntrantMember.objects.create(
                entrant=entrant,
                competitor=member,
                slot=idx,
                raw_name=member.full_display_name,
            )
        entrant.recompute_pair_key(save=True)
        return draw, entrant

    def test_merge_repoints_members_aliases_unresolved_history_and_future_import(self):
        partner = Competitor.objects.create(first_name="Paul", last_name="Guenault")
        opp = Competitor.objects.create(first_name="Antonio", last_name="Agresta")
        src = Competitor.objects.create(
            first_name="Jon",
            last_name="Smith",
            gender="men",
            club_team_tier=3,
            coach_notes="Strong forehand",
        )
        tgt = Competitor.objects.create(
            first_name="Jonathan",
            last_name="Smith",
            coach_notes="Existing note",
        )

        # Aliases: exact duplicate + null->non-null external_id promotion + distinct alias
        CompetitorAlias.objects.create(
            competitor=tgt,
            raw_name="J Smith",
            source=CompetitorAlias.Source.MANUAL,
        )
        CompetitorAlias.objects.create(
            competitor=src,
            raw_name="J Smith",
            source=CompetitorAlias.Source.MANUAL,
            external_id="EXT-123",
        )
        CompetitorAlias.objects.create(
            competitor=src,
            raw_name="Johnny Smith",
            source=CompetitorAlias.Source.GSHEETS,
        )

        # Unresolved identity pointing to source
        imp_run = ImportRun.objects.create(
            provider="json", source_ref="test", edition=self.ed_2024
        )
        unresolved = UnresolvedIdentity.objects.create(
            import_run=imp_run,
            raw_name="Jonny Smith",
            normalized_name="jonny smith",
            status=UnresolvedIdentity.Status.LINKED,
            resolved_competitor=src,
        )

        # Singles in 2024 for source, doubles in 2024 for source + partner, singles in 2025 for target
        draw_s24, ent_src_s24 = self._make_draw_with_entrant(
            self.ed_2024, "mens-singles", "Men's Singles", [src], effective_grade="D"
        )
        _, ent_opp_s24 = self._make_draw_with_entrant(
            self.ed_2024, "mens-singles", "Men's Singles", [opp], effective_grade="B"
        )
        rnd_s24 = Round.objects.create(draw=draw_s24, round_number=1, name="Final")
        TournamentMatch.objects.create(
            draw=draw_s24,
            round=rnd_s24,
            position_in_round=1,
            source_key="f-1",
            entrant_a=ent_src_s24,
            entrant_b=ent_opp_s24,
            winner=ent_src_s24,
            outcome_type=TournamentMatch.OutcomeType.COMPLETED,
            raw_score="6-3 6-4",
        )
        draw_s24.champion_entrant = ent_src_s24
        draw_s24.save(update_fields=["champion_entrant"])

        _, ent_d24 = self._make_draw_with_entrant(
            self.ed_2024,
            "mens-doubles",
            "Men's Doubles",
            [src, partner],
            is_doubles=True,
            effective_grade="C",
        )
        old_pair_key = ent_d24.pair_key

        draw_s25, ent_tgt_s25 = self._make_draw_with_entrant(
            self.ed_2025, "mens-singles", "Men's Singles", [tgt], effective_grade="C"
        )
        _, ent_opp_s25 = self._make_draw_with_entrant(
            self.ed_2025, "mens-singles", "Men's Singles", [opp], effective_grade="B"
        )
        rnd_s25 = Round.objects.create(draw=draw_s25, round_number=1, name="Final")
        TournamentMatch.objects.create(
            draw=draw_s25,
            round=rnd_s25,
            position_in_round=1,
            source_key="f-1",
            entrant_a=ent_tgt_s25,
            entrant_b=ent_opp_s25,
            winner=ent_tgt_s25,
            outcome_type=TournamentMatch.OutcomeType.COMPLETED,
            raw_score="6-4 6-2",
        )
        draw_s25.champion_entrant = ent_tgt_s25
        draw_s25.save(update_fields=["champion_entrant"])

        src_id = src.id
        src_slug = src.slug

        # Dry run leaves DB completely untouched
        dry_res = merge_competitors(
            CompetitorMergeRequest(
                source_competitor_id=src_id, target_competitor_id=tgt.id
            ),
            dry_run=True,
        )
        self.assertTrue(dry_res["dry_run"])
        self.assertTrue(dry_res["can_merge"])
        self.assertFalse(dry_res["applied"])
        self.assertEqual(dry_res["stats"]["entrant_members_repointed"], 2)
        self.assertEqual(dry_res["stats"]["entrants_pair_keys_updated"], 1)
        self.assertEqual(dry_res["stats"]["aliases_moved"], 1)
        self.assertEqual(dry_res["stats"]["aliases_deduplicated"], 1)
        self.assertEqual(dry_res["stats"]["aliases_created"], 1)
        self.assertEqual(dry_res["stats"]["unresolved_identities_repointed"], 1)
        self.assertIn(f"#{src_id}", dry_res["target_after"]["merge_history"])
        self.assertTrue(Competitor.objects.filter(pk=src_id).exists())
        tgt.refresh_from_db()
        self.assertEqual(tgt.merge_history, "")
        self.assertEqual(tgt.gender, "")
        self.assertIsNone(tgt.club_team_tier)
        ent_d24.refresh_from_db()
        self.assertEqual(ent_d24.pair_key, old_pair_key)

        # Live merge
        live_res = merge_competitors(
            CompetitorMergeRequest(
                source_competitor_id=src_id, target_competitor_id=tgt.id
            ),
            dry_run=False,
        )
        self.assertFalse(live_res["dry_run"])
        self.assertTrue(live_res["can_merge"])
        self.assertTrue(live_res["applied"])
        self.assertFalse(Competitor.objects.filter(pk=src_id).exists())

        tgt.refresh_from_db()
        self.assertEqual(tgt.gender, "men")
        self.assertEqual(tgt.club_team_tier, 3)
        self.assertIn("Existing note", tgt.coach_notes)
        self.assertIn("Strong forehand", tgt.coach_notes)
        self.assertIn(f"Competitor #{src_id}", tgt.merge_history)
        self.assertIn("Jon Smith", tgt.merge_history)
        self.assertIn(f"slug={src_slug}", tgt.merge_history)

        # Pair key recomputed on doubles entrant, historical raw_name preserved
        ent_d24.refresh_from_db()
        expected_pk = ",".join(str(x) for x in sorted([tgt.id, partner.id]))
        self.assertEqual(ent_d24.pair_key, expected_pk)
        moved_member = DrawEntrantMember.objects.get(entrant=ent_d24, slot=1)
        self.assertEqual(moved_member.competitor_id, tgt.id)
        self.assertEqual(moved_member.raw_name, "Jon Smith")

        # Alias external_id promoted + source name preserved
        j_alias = CompetitorAlias.objects.get(
            competitor=tgt, normalized_name="j smith", source=CompetitorAlias.Source.MANUAL
        )
        self.assertEqual(j_alias.external_id, "EXT-123")
        self.assertTrue(
            CompetitorAlias.objects.filter(
                competitor=tgt, normalized_name="johnny smith"
            ).exists()
        )
        self.assertTrue(
            CompetitorAlias.objects.filter(
                competitor=tgt, normalized_name="jon smith"
            ).exists()
        )

        # UnresolvedIdentity re-pointed
        unresolved.refresh_from_db()
        self.assertEqual(unresolved.resolved_competitor_id, tgt.id)

        # Profile & Stats reflect consolidated history (2 wins, 2 titles)
        profile = build_competitor_profile(tgt, authenticated=True, include_non_public=True)
        self.assertEqual(profile["stats"]["draws_entered"], 3)
        self.assertEqual(profile["stats"]["wins"], 2)
        self.assertEqual(profile["stats"]["titles"], 2)

        rf = RequestFactory()
        stats = CompetitionStatsService.get_competition_stats(
            self.comp, rf.get("/"), authenticated=True
        )
        tgt_title_row = next(
            row
            for row in stats["leaderboards"]["most_titles"]
            if row["competitor_id"] == tgt.id
        )
        self.assertEqual(tgt_title_row["titles"], 2)

        # Subsequent import using old spelling resolves cleanly to target
        import_payload = {
            "competition": {
                "slug": "brookside-handicap",
                "name": "Brookside Handicap",
                "competition_type": "handicap",
            },
            "edition": {
                "year": 2026,
                "name": "Brookside Handicap 2026",
                "status": "active",
                "is_public": True,
                "handicap_ruleset_year": 2026,
            },
            "draws": [
                {
                    "slug": "mens-singles",
                    "name": "Men's Singles",
                    "gender_category": "men",
                    "entrants": [{"key": "e1", "members": ["Jon Smith"]}],
                    "rounds": [],
                    "matches": [],
                }
            ],
        }
        imp_res = run_import(
            CanonicalJSONProvider().load(import_payload),
            provider_name="json",
            source_ref="post-merge-test",
        )
        self.assertEqual(imp_res.unresolved_identities, [])
        e1 = DrawEntrant.objects.get(
            draw__edition=self.ed_2026, draw__slug="mens-singles", source_key="e1"
        )
        self.assertEqual(e1.members.first().competitor_id, tgt.id)

    def test_rating_moves_upgrades_conflicts_and_mixed_order_flip(self):
        # Pick IDs so that moving source -> target flips mixed (a, b) order
        partner = Competitor.objects.create(first_name="Sarah", last_name="Burke")
        src = Competitor.objects.create(first_name="Tom", last_name="Jones")
        tgt = Competitor.objects.create(first_name="Thomas", last_name="Jones")
        opp = Competitor.objects.create(first_name="Alex", last_name="Brown")
        # Ensure partner.id < src.id < tgt.id so order stays; also create high_partner > tgt.id
        high_partner = Competitor.objects.create(first_name="Emma", last_name="White")

        # Non-conflicting single rating in 2024 on source
        EditionRating.objects.create(
            edition=self.ed_2024, category="men", grade="E", competitor=src, notes="2024 note"
        )
        # TBC vs concrete upgrade in 2025 (target TBC -> source D)
        EditionRating.objects.create(
            edition=self.ed_2025, category="men", grade="TBC", competitor=tgt
        )
        EditionRating.objects.create(
            edition=self.ed_2025, category="men", grade="D", competitor=src, notes="Upgraded note"
        )
        draw_25, ent_tgt_25 = self._make_draw_with_entrant(
            self.ed_2025, "mens-singles", "Men's Singles", [tgt], effective_grade="TBC"
        )
        _, ent_opp_25 = self._make_draw_with_entrant(
            self.ed_2025, "mens-singles", "Men's Singles", [opp], effective_grade="B"
        )
        rnd_25 = Round.objects.create(draw=draw_25, round_number=1, name="R1")
        unplayed_match = TournamentMatch.objects.create(
            draw=draw_25,
            round=rnd_25,
            position_in_round=1,
            source_key="r1-m1",
            entrant_a=ent_tgt_25,
            entrant_b=ent_opp_25,
            outcome_type=TournamentMatch.OutcomeType.UNPLAYED,
            handicap_snapshot_json={"status": "stale"},
        )
        played_match = TournamentMatch.objects.create(
            draw=draw_25,
            round=rnd_25,
            position_in_round=2,
            source_key="r1-m2",
            entrant_a=ent_tgt_25,
            entrant_b=ent_opp_25,
            winner=ent_tgt_25,
            outcome_type=TournamentMatch.OutcomeType.COMPLETED,
            handicap_snapshot_json={"status": "locked"},
        )

        # Concrete historic draw grade in 2026 with NO rating should NOT be downgraded to TBC
        _, ent_src_26 = self._make_draw_with_entrant(
            self.ed_2026, "mens-singles", "Men's Singles", [src], effective_grade="F"
        )

        # Mixed rating with partner (partner.id < src.id < tgt.id) and dedupe with high_partner
        EditionRating.objects.create(
            edition=self.ed_2024,
            category="mixed",
            grade="C",
            competitor_a=partner,
            competitor_b=src,
        )
        EditionRating.objects.create(
            edition=self.ed_2025,
            category="mixed",
            grade="B",
            competitor_a=src,
            competitor_b=high_partner,
            notes="Source mixed",
        )
        EditionRating.objects.create(
            edition=self.ed_2025,
            category="mixed",
            grade="B",
            competitor_a=tgt,
            competitor_b=high_partner,
            notes="Target mixed",
        )

        # Concrete conflict in 2026 (block by default)
        EditionRating.objects.create(
            edition=self.ed_2026, category="men", grade="C", competitor=tgt
        )
        EditionRating.objects.create(
            edition=self.ed_2026, category="men", grade="E", competitor=src
        )

        with self.assertRaises(CompetitorMergeConflictError) as ctx:
            merge_competitors(
                CompetitorMergeRequest(
                    source_competitor_id=src.id,
                    target_competitor_id=tgt.id,
                )
            )
        codes = [b["code"] for b in ctx.exception.result["blockers"]]
        self.assertIn("conflicting_edition_rating", codes)

        # Resolve using take_source
        res = merge_competitors(
            CompetitorMergeRequest(
                source_competitor_id=src.id,
                target_competitor_id=tgt.id,
                rating_conflict_strategy="take_source",
            )
        )
        self.assertTrue(res["applied"])
        self.assertEqual(res["stats"]["ratings_moved"], 2)
        self.assertEqual(res["stats"]["ratings_merged"], 3)
        self.assertEqual(res["stats"]["ratings_deleted"], 3)

        # 2024 single moved
        self.assertEqual(
            EditionRating.objects.get(edition=self.ed_2024, category="men", competitor=tgt).grade,
            "E",
        )
        # 2025 single upgraded TBC -> D, unplayed snapshot cleared, played snapshot kept
        self.assertEqual(
            EditionRating.objects.get(edition=self.ed_2025, category="men", competitor=tgt).grade,
            "D",
        )
        ent_tgt_25.refresh_from_db()
        self.assertEqual(ent_tgt_25.effective_grade, "D")
        unplayed_match.refresh_from_db()
        played_match.refresh_from_db()
        self.assertIsNone(unplayed_match.handicap_snapshot_json)
        self.assertEqual(played_match.handicap_snapshot_json, {"status": "locked"})

        # 2026 rating updated to E and entrant hydrated to E
        self.assertEqual(
            EditionRating.objects.get(edition=self.ed_2026, category="men", competitor=tgt).grade,
            "E",
        )
        ent_src_26.refresh_from_db()
        self.assertEqual(ent_src_26.effective_grade, "E")

        # 2025 mixed pair notes merged
        mx_25 = EditionRating.objects.get(
            edition=self.ed_2025,
            category="mixed",
            competitor_a=tgt,
            competitor_b=high_partner,
        )
        self.assertIn("Target mixed", mx_25.notes)
        self.assertIn("Source mixed", mx_25.notes)

        # Now test ID-order flip (src.id < partner.id < tgt.id) and historic grade non-downgrade
        new_low = Competitor.objects.create(first_name="Low", last_name="Id")
        mid_partner = Competitor.objects.create(first_name="Mid", last_name="Partner")
        new_high = Competitor.objects.create(first_name="High", last_name="Id")
        EditionRating.objects.create(
            edition=self.ed_2024,
            category="mixed",
            grade="G",
            competitor_a=new_low,
            competitor_b=mid_partner,
        )
        _, historic_ent = self._make_draw_with_entrant(
            self.ed_2024, "mens-singles", "Men's Singles", [new_low], effective_grade="H"
        )
        merge_competitors(
            CompetitorMergeRequest(
                source_competitor_id=new_low.id,
                target_competitor_id=new_high.id,
            )
        )
        flipped = EditionRating.objects.get(
            edition=self.ed_2024,
            category="mixed",
            competitor_a=mid_partner,
            competitor_b=new_high,
        )
        self.assertEqual(flipped.grade, "G")
        historic_ent.refresh_from_db()
        self.assertEqual(historic_ent.effective_grade, "H")

    def test_ladder_player_and_user_transfer_and_conflicts(self):
        u1 = User.objects.create_user(username="u1@example.com", email="u1@example.com", password="pw")
        u2 = User.objects.create_user(username="u2@example.com", email="u2@example.com", password="pw")
        lp1 = LadderPlayer.objects.create(first_name="Sam", last_name="Lee", user=u1)
        lp2 = LadderPlayer.objects.create(first_name="Samuel", last_name="Lee", user=u2)

        # Case 1: Transfer source.ladder_player -> unlinked target without OneToOne IntegrityError
        src = Competitor.objects.create(first_name="Sam", last_name="Lee", ladder_player=lp1, user=u1)
        tgt = Competitor.objects.create(first_name="Samuel", last_name="Lee")
        res = merge_competitors(
            CompetitorMergeRequest(source_competitor_id=src.id, target_competitor_id=tgt.id)
        )
        self.assertTrue(res["applied"])
        tgt.refresh_from_db()
        self.assertEqual(tgt.ladder_player_id, lp1.id)
        self.assertEqual(tgt.user_id, u1.id)

        # Case 2: Both linked to different ladder players & users -> blocked under auto
        src2 = Competitor.objects.create(first_name="Sam2", last_name="Lee", ladder_player=lp2, user=u2)
        with self.assertRaises(CompetitorMergeConflictError) as ctx:
            merge_competitors(
                CompetitorMergeRequest(source_competitor_id=src2.id, target_competitor_id=tgt.id)
            )
        codes = {b["code"] for b in ctx.exception.result["blockers"]}
        self.assertIn("conflicting_ladder_players", codes)
        self.assertIn("conflicting_users", codes)

        # Resolve with keep_target; detached lp2 row still exists
        res2 = merge_competitors(
            CompetitorMergeRequest(
                source_competitor_id=src2.id,
                target_competitor_id=tgt.id,
                ladder_player_choice="keep_target",
                user_choice="keep_target",
            )
        )
        self.assertTrue(res2["applied"])
        self.assertTrue(LadderPlayer.objects.filter(pk=lp2.id).exists())
        tgt.refresh_from_db()
        self.assertEqual(tgt.ladder_player_id, lp1.id)
        self.assertEqual(tgt.user_id, u1.id)

        # Case 3: user_ladder_player_mismatch blocked under auto
        u3 = User.objects.create_user(username="u3@example.com", email="u3@example.com", password="pw")
        src3 = Competitor.objects.create(first_name="Sam3", last_name="Lee", user=u3)
        tgt3 = Competitor.objects.create(first_name="Sam4", last_name="Lee", ladder_player=lp2)
        with self.assertRaises(CompetitorMergeConflictError) as ctx3:
            merge_competitors(
                CompetitorMergeRequest(source_competitor_id=src3.id, target_competitor_id=tgt3.id)
            )
        self.assertIn(
            "user_ladder_player_mismatch",
            {b["code"] for b in ctx3.exception.result["blockers"]},
        )

    def test_guardrails_same_doubles_same_mixed_same_draw_anonymized_and_self(self):
        a = Competitor.objects.create(first_name="Jon", last_name="Taylor", gender="men", club_team_tier=1)
        b = Competitor.objects.create(first_name="John", last_name="Taylor", gender="women", club_team_tier=2)

        # Self merge -> validation error
        with self.assertRaises(CompetitorMergeValidationError):
            merge_competitors(
                CompetitorMergeRequest(source_competitor_id=a.id, target_competitor_id=a.id)
            )

        # Missing competitor -> not found
        with self.assertRaises(CompetitorMergeNotFoundError):
            merge_competitors(
                CompetitorMergeRequest(source_competitor_id=999999, target_competitor_id=a.id)
            )

        # Same doubles entrant -> ALWAYS blocked even with allow_same_draw=True
        self._make_draw_with_entrant(
            self.ed_2024, "mens-doubles", "Men's Doubles", [a, b], is_doubles=True
        )
        # Same mixed rating pair -> ALWAYS blocked
        EditionRating.objects.create(
            edition=self.ed_2024, category="mixed", grade="D", competitor_a=a, competitor_b=b
        )
        dry = merge_competitors(
            CompetitorMergeRequest(
                source_competitor_id=a.id,
                target_competitor_id=b.id,
                allow_same_draw=True,
            ),
            dry_run=True,
        )
        self.assertFalse(dry["can_merge"])
        blocker_codes = {bl["code"] for bl in dry["blockers"]}
        self.assertIn("same_doubles_entrant", blocker_codes)
        self.assertIn("same_mixed_rating_pair", blocker_codes)
        self.assertTrue(any("Gender mismatch" in w for w in dry["warnings"]))
        self.assertTrue(any("Club team tier mismatch" in w for w in dry["warnings"]))

        # Same draw (separate entrants who played each other) -> blocked by default, overridable
        c = Competitor.objects.create(first_name="James", last_name="Hill")
        d = Competitor.objects.create(first_name="Jamie", last_name="Hill")
        draw_s25, ent_c = self._make_draw_with_entrant(
            self.ed_2025, "mens-singles", "Men's Singles", [c]
        )
        _, ent_d = self._make_draw_with_entrant(
            self.ed_2025, "mens-singles", "Men's Singles", [d]
        )
        rnd = Round.objects.create(draw=draw_s25, round_number=1, name="R1")
        TournamentMatch.objects.create(
            draw=draw_s25,
            round=rnd,
            position_in_round=1,
            source_key="r1-m1",
            entrant_a=ent_c,
            entrant_b=ent_d,
            winner=ent_c,
            outcome_type=TournamentMatch.OutcomeType.COMPLETED,
        )
        dry_same_draw = merge_competitors(
            CompetitorMergeRequest(source_competitor_id=c.id, target_competitor_id=d.id),
            dry_run=True,
        )
        self.assertFalse(dry_same_draw["can_merge"])
        same_draw_b = dry_same_draw["blockers"][0]
        self.assertEqual(same_draw_b["code"], "same_draw")
        self.assertTrue(same_draw_b["overridable"])
        self.assertTrue(same_draw_b["details"]["played_each_other"])

        ok_override = merge_competitors(
            CompetitorMergeRequest(
                source_competitor_id=c.id,
                target_competitor_id=d.id,
                allow_same_draw=True,
                canonical_first_name="James",
                canonical_last_name="Hill",
            ),
            dry_run=False,
        )
        self.assertTrue(ok_override["applied"])
        self.assertTrue(any("Overrode same_draw" in w for w in ok_override["warnings"]))
        d.refresh_from_db()
        self.assertEqual(d.first_name, "James")
        self.assertTrue(
            CompetitorAlias.objects.filter(
                competitor=d, normalized_name="jamie hill"
            ).exists()
        )

        # Anonymized competitor blocked
        anon_c = Competitor.objects.create(
            first_name="Former", last_name="Member", is_anonymized=True
        )
        with self.assertRaises(CompetitorMergeConflictError) as ctx_anon:
            merge_competitors(
                CompetitorMergeRequest(source_competitor_id=anon_c.id, target_competitor_id=d.id)
            )
        self.assertEqual(ctx_anon.exception.result["blockers"][0]["code"], "anonymized_competitor")

        # Anonymized ladder player blocked
        anon_lp = LadderPlayer.objects.create(
            first_name="Former", last_name="Member", is_anonymized=True
        )
        src_lp = Competitor.objects.create(first_name="X", last_name="Y", ladder_player=anon_lp)
        with self.assertRaises(CompetitorMergeConflictError) as ctx_lp:
            merge_competitors(
                CompetitorMergeRequest(source_competitor_id=src_lp.id, target_competitor_id=d.id)
            )
        self.assertEqual(
            ctx_lp.exception.result["blockers"][0]["code"], "anonymized_ladder_player"
        )

    def test_merge_history_preserved_across_chain_and_scrubbed_on_anonymization(self):
        a = Competitor.objects.create(first_name="Rob", last_name="Green")
        b = Competitor.objects.create(first_name="Bob", last_name="Green")
        c = Competitor.objects.create(first_name="Robert", last_name="Green")
        a_id, b_id = a.id, b.id

        # Chained batch merge: A -> B, then B -> C
        batch_dry, ok_dry = merge_competitors_batch(
            CompetitorMergeBatchRequest(
                merges=[
                    CompetitorMergeRequest(source_competitor_id=a_id, target_competitor_id=b_id),
                    CompetitorMergeRequest(source_competitor_id=b_id, target_competitor_id=c.id),
                ]
            ),
            dry_run=True,
        )
        self.assertTrue(ok_dry)
        self.assertTrue(batch_dry["all_can_merge"])
        self.assertFalse(batch_dry["applied"])
        self.assertEqual(Competitor.objects.filter(pk__in=[a_id, b_id, c.id]).count(), 3)

        batch_live, ok_live = merge_competitors_batch(
            CompetitorMergeBatchRequest(
                merges=[
                    CompetitorMergeRequest(source_competitor_id=a_id, target_competitor_id=b_id),
                    CompetitorMergeRequest(source_competitor_id=b_id, target_competitor_id=c.id),
                ]
            ),
            dry_run=False,
        )
        self.assertTrue(ok_live)
        self.assertTrue(batch_live["applied"])
        c.refresh_from_db()
        self.assertIn(f"#{a_id}", c.merge_history)
        self.assertIn(f"#{b_id}", c.merge_history)

        # Anonymize via identity_admin helper scrubs merge_history
        anonymize_competitors(Competitor.objects.filter(pk=c.id))
        c.refresh_from_db()
        self.assertEqual(c.merge_history, "")

        # Anonymize via account deletion flow also scrubs merge_history
        user = User.objects.create_user(
            username="del@example.com", email="del@example.com", password="pw"
        )
        comp_del = Competitor.objects.create(
            first_name="Del",
            last_name="User",
            user=user,
            merge_history="2026-12-30: Merged Competitor #99 ('Old Name') into #100",
        )
        del_req = AccountDeletionRequest.objects.create(
            user=user, email="del@example.com", full_name="Del User"
        )
        process_account_deletion_request(del_req)
        comp_del.refresh_from_db()
        self.assertTrue(comp_del.is_anonymized)
        self.assertEqual(comp_del.merge_history, "")

    def test_batch_detects_cross_source_collision_and_rolls_back_atomically(self):
        c = Competitor.objects.create(first_name="Nick", last_name="Bell")
        a = Competitor.objects.create(first_name="Nicky", last_name="Bell")
        b = Competitor.objects.create(first_name="Nicholas", last_name="Bell")
        self._make_draw_with_entrant(
            self.ed_2025, "mens-singles", "Men's Singles", [a]
        )
        self._make_draw_with_entrant(
            self.ed_2025, "mens-singles", "Men's Singles", [b]
        )

        # Dry-run sees item 1 succeeds and item 2 hits cumulative same_draw collision
        dry_payload, ok_dry = merge_competitors_batch(
            CompetitorMergeBatchRequest(
                merges=[
                    CompetitorMergeRequest(source_competitor_id=a.id, target_competitor_id=c.id),
                    CompetitorMergeRequest(source_competitor_id=b.id, target_competitor_id=c.id),
                ]
            ),
            dry_run=True,
        )
        self.assertTrue(ok_dry)
        self.assertFalse(dry_payload["all_can_merge"])
        self.assertEqual(dry_payload["succeeded_count"], 1)
        self.assertEqual(dry_payload["blocked_count"], 1)
        self.assertEqual(dry_payload["results"][1]["blockers"][0]["code"], "same_draw")
        self.assertEqual(Competitor.objects.filter(pk__in=[a.id, b.id, c.id]).count(), 3)

        # Live batch rolls back ALL items (including item 1)
        live_payload, ok_live = merge_competitors_batch(
            CompetitorMergeBatchRequest(
                merges=[
                    CompetitorMergeRequest(source_competitor_id=a.id, target_competitor_id=c.id),
                    CompetitorMergeRequest(source_competitor_id=b.id, target_competitor_id=c.id),
                ]
            ),
            dry_run=False,
        )
        self.assertFalse(ok_live)
        self.assertFalse(live_payload["applied"])
        self.assertEqual(Competitor.objects.filter(pk__in=[a.id, b.id, c.id]).count(), 3)
        self.assertTrue(Competitor.objects.filter(pk=a.id).exists())
        c.refresh_from_db()
        self.assertEqual(c.merge_history, "")


@override_settings(COMPETITIONS_IMPORT_API_KEY="merge-api-key-xyz")
class CompetitorMergeAdminApiTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        call_command("seed_brookside_rulesets")
        cls.regular_user = User.objects.create_user(
            username="member@example.com", email="member@example.com", password="pw"
        )
        cls.organiser_user = User.objects.create_user(
            username="org@example.com", email="org@example.com", password="pw"
        )
        grp, _ = Group.objects.get_or_create(name=BROOKSIDE_ORGANISER_GROUP)
        cls.organiser_user.groups.add(grp)
        cls.staff_user = User.objects.create_user(
            username="staff@example.com",
            email="staff@example.com",
            password="pw",
            is_staff=True,
        )

        cls.comp = Competition.objects.create(
            name="Brookside Handicap",
            slug="brookside-handicap",
            competition_type=Competition.CompetitionType.HANDICAP,
        )
        cls.ed_2025 = CompetitionEdition.objects.create(
            competition=cls.comp,
            year=2025,
            slug="2025",
            name="Brookside Handicap 2025",
            status=CompetitionEdition.Status.COMPLETED,
            is_public=True,
        )
        cls.season_2025 = Season.objects.create(
            name="Summer 2025",
            start_date=datetime.date(2025, 5, 1),
            end_date=datetime.date(2025, 6, 30),
            season_round=1,
        )
        cls.ladder_2025 = Ladder.objects.create(
            season=cls.season_2025, division=1, ladder_type="S"
        )

        cls.lp_linked = LadderPlayer.objects.create(
            first_name="Dave", last_name="Miller", user=cls.regular_user
        )
        cls.lp_unlinked = LadderPlayer.objects.create(
            first_name="Kate", last_name="Evans"
        )
        cls.lp_anon = LadderPlayer.objects.create(
            first_name="Former", last_name="Member", is_anonymized=True
        )
        League.objects.create(ladder=cls.ladder_2025, player=cls.lp_linked)
        League.objects.create(ladder=cls.ladder_2025, player=cls.lp_unlinked)

        cls.c_dave = Competitor.objects.create(
            first_name="Dave",
            last_name="Miller",
            ladder_player=cls.lp_linked,
            user=cls.regular_user,
            gender="men",
        )
        cls.c_david = Competitor.objects.create(
            first_name="David",
            last_name="Miller",
            gender="men",
        )
        CompetitorAlias.objects.create(
            competitor=cls.c_david,
            raw_name="D. Miller",
            source=CompetitorAlias.Source.GSHEETS,
        )
        cls.c_partner = Competitor.objects.create(
            first_name="Lucy", last_name="Grant", gender="women"
        )
        cls.c_anon = Competitor.objects.create(
            first_name="Former", last_name="Member", is_anonymized=True
        )

        draw = Draw.objects.create(
            edition=cls.ed_2025,
            name="Mixed Doubles",
            slug="mixed-doubles",
            gender_category=Draw.GenderCategory.MIXED,
            is_doubles=True,
        )
        ent = DrawEntrant.objects.create(
            draw=draw, source_key="e1", raw_label="David Miller & Lucy Grant"
        )
        DrawEntrantMember.objects.create(
            entrant=ent, competitor=cls.c_david, slot=1, raw_name="David Miller"
        )
        DrawEntrantMember.objects.create(
            entrant=ent, competitor=cls.c_partner, slot=2, raw_name="Lucy Grant"
        )
        ent.recompute_pair_key(save=True)
        EditionRating.objects.create(
            edition=cls.ed_2025,
            category="mixed",
            grade="C",
            competitor_a=cls.c_david,
            competitor_b=cls.c_partner,
        )

        imp_run = ImportRun.objects.create(
            provider="json", source_ref="api-test", edition=cls.ed_2025
        )
        UnresolvedIdentity.objects.create(
            import_run=imp_run,
            raw_name="Davy Miller",
            normalized_name="davy miller",
            status=UnresolvedIdentity.Status.PENDING,
        )

    def _api_key_headers(self) -> dict:
        return {"HTTP_X_API_KEY": "merge-api-key-xyz"}

    def test_auth_parity_across_new_admin_endpoints(self):
        member_tok, _ = create_access_token(self.regular_user)
        org_tok, _ = create_access_token(self.organiser_user)
        staff_tok, _ = create_access_token(self.staff_user)

        endpoints = [
            "/v1/competitions/admin/competitors/",
            f"/v1/competitions/admin/competitors/{self.c_dave.id}/",
            "/v1/competitions/admin/ladder-players/",
            "/v1/competitions/admin/unresolved-identities/",
        ]
        for url in endpoints:
            self.assertEqual(self.client.get(url).status_code, 401)
            self.assertEqual(
                self.client.get(url, HTTP_AUTHORIZATION=f"Bearer {member_tok}").status_code,
                401,
            )
            self.assertEqual(
                self.client.get(url, HTTP_AUTHORIZATION=f"Bearer {org_tok}").status_code,
                401,
            )
            self.assertEqual(
                self.client.get(url, HTTP_X_API_KEY="wrong").status_code,
                401,
            )
            with override_settings(COMPETITIONS_IMPORT_API_KEY=""):
                self.assertEqual(
                    self.client.get(url, HTTP_X_API_KEY="").status_code,
                    401,
                )
            self.assertEqual(
                self.client.get(url, **self._api_key_headers()).status_code,
                200,
            )
            self.assertEqual(
                self.client.get(
                    url, HTTP_AUTHORIZATION="Bearer merge-api-key-xyz"
                ).status_code,
                200,
            )
            self.assertEqual(
                self.client.get(
                    url, HTTP_AUTHORIZATION=f"Bearer {staff_tok}"
                ).status_code,
                200,
            )

        # Schema endpoint exposes new merge & update schemas
        schema_data = self.client.get(
            "/v1/competitions/admin/schema/", **self._api_key_headers()
        ).json()
        self.assertIn("competitor_merge_schema", schema_data)
        self.assertIn("competitor_merge_batch_schema", schema_data)
        self.assertIn("competitor_update_schema", schema_data)

    def test_list_competitors_filters_enrichment_and_bounded_queries(self):
        # Unfiltered (excludes anonymized by default) and bounded query count (no N+1)
        with self.assertNumQueries(6):
            res = self.client.get(
                "/v1/competitions/admin/competitors/",
                **self._api_key_headers(),
            )
        self.assertEqual(res.status_code, 200)
        data = res.json()
        self.assertEqual(data["total"], 3)
        self.assertFalse(data["has_more"])

        david_row = next(i for i in data["items"] if i["id"] == self.c_david.id)
        self.assertEqual(david_row["years_active"], [2025])
        self.assertEqual(david_row["competitions"], ["brookside-handicap"])
        self.assertEqual(david_row["categories_seen"], ["mixed"])
        self.assertEqual(david_row["partners"], ["Lucy Grant"])
        self.assertEqual(david_row["draws_count"], 1)
        self.assertEqual(david_row["ratings_count"], 1)
        self.assertEqual(david_row["aliases"][0]["raw_name"], "D. Miller")

        # include_anonymized
        res_anon = self.client.get(
            "/v1/competitions/admin/competitors/?include_anonymized=true",
            **self._api_key_headers(),
        ).json()
        self.assertEqual(res_anon["total"], 4)

        # unlinked_only
        res_unlinked = self.client.get(
            "/v1/competitions/admin/competitors/?unlinked_only=true",
            **self._api_key_headers(),
        ).json()
        self.assertEqual(res_unlinked["total"], 2)

        # Multi-word search & alias search
        res_multi = self.client.get(
            "/v1/competitions/admin/competitors/?q=David%20Miller",
            **self._api_key_headers(),
        ).json()
        self.assertEqual([i["id"] for i in res_multi["items"]], [self.c_david.id])

        res_alias = self.client.get(
            "/v1/competitions/admin/competitors/?q=D.%20Miller",
            **self._api_key_headers(),
        ).json()
        self.assertEqual([i["id"] for i in res_alias["items"]], [self.c_david.id])

        # Filter by competition_slug + year
        res_fy = self.client.get(
            "/v1/competitions/admin/competitors/?competition_slug=brookside-handicap&year=2025",
            **self._api_key_headers(),
        ).json()
        self.assertEqual(
            sorted(i["id"] for i in res_fy["items"]),
            sorted([self.c_david.id, self.c_partner.id]),
        )

        # Detail dossier
        detail = self.client.get(
            f"/v1/competitions/admin/competitors/{self.c_david.id}/",
            **self._api_key_headers(),
        )
        self.assertEqual(detail.status_code, 200)
        detail_data = detail.json()
        self.assertEqual(len(detail_data["draw_appearances"]), 1)
        self.assertEqual(detail_data["draw_appearances"][0]["partner_name"], "Lucy Grant")
        self.assertEqual(len(detail_data["ratings"]), 1)

    def test_patch_competitor_rename_link_aliases_and_conflicts(self):
        # Conflict when trying to link lp_linked (already on c_dave) to c_david
        conflict = self.client.patch(
            f"/v1/competitions/admin/competitors/{self.c_david.id}/",
            data=json.dumps({"ladder_player_id": self.lp_linked.id}),
            content_type="application/json",
            **self._api_key_headers(),
        )
        self.assertEqual(conflict.status_code, 409)

        # Mutually exclusive unlink + ladder_player_id -> 400
        bad = self.client.patch(
            f"/v1/competitions/admin/competitors/{self.c_david.id}/",
            data=json.dumps(
                {"unlink_ladder_player": True, "ladder_player_id": self.lp_unlinked.id}
            ),
            content_type="application/json",
            **self._api_key_headers(),
        )
        self.assertEqual(bad.status_code, 400)

        # Rename with alias preservation + add_aliases + link lp_unlinked
        ok = self.client.patch(
            f"/v1/competitions/admin/competitors/{self.c_partner.id}/",
            data=json.dumps(
                {
                    "first_name": "Lucille",
                    "last_name": "Grant",
                    "ladder_player_id": self.lp_unlinked.id,
                    "add_aliases": ["L. Grant"],
                }
            ),
            content_type="application/json",
            **self._api_key_headers(),
        )
        self.assertEqual(ok.status_code, 200)
        data = ok.json()
        self.assertEqual(data["display_name"], "Lucille Grant")
        self.assertEqual(data["ladder_player_id"], self.lp_unlinked.id)
        alias_norms = {a["normalized_name"] for a in data["aliases"]}
        self.assertIn("lucy grant", alias_norms)
        self.assertIn("l grant", alias_norms)

        # Remove alias & unlink
        to_remove = next(
            a["id"] for a in data["aliases"] if a["normalized_name"] == "l grant"
        )
        ok2 = self.client.patch(
            f"/v1/competitions/admin/competitors/{self.c_partner.id}/",
            data=json.dumps(
                {"unlink_ladder_player": True, "remove_alias_ids": [to_remove]}
            ),
            content_type="application/json",
            **self._api_key_headers(),
        )
        self.assertEqual(ok2.status_code, 200)
        self.assertIsNone(ok2.json()["ladder_player_id"])
        self.assertNotIn(
            "l grant", {a["normalized_name"] for a in ok2.json()["aliases"]}
        )

    def test_merge_and_batch_endpoints_and_helper_lists(self):
        # Single dry-run
        dry = self.client.post(
            "/v1/competitions/admin/competitors/merge/?dry_run=true",
            data=json.dumps(
                {
                    "source_competitor_id": self.c_david.id,
                    "target_competitor_id": self.c_dave.id,
                }
            ),
            content_type="application/json",
            **self._api_key_headers(),
        )
        self.assertEqual(dry.status_code, 200)
        self.assertTrue(dry.json()["can_merge"])
        self.assertTrue(dry.json()["dry_run"])
        self.assertTrue(Competitor.objects.filter(pk=self.c_david.id).exists())

        # Live conflict returns 409 (same_doubles_entrant with partner)
        blocked = self.client.post(
            "/v1/competitions/admin/competitors/merge/",
            data=json.dumps(
                {
                    "source_competitor_id": self.c_david.id,
                    "target_competitor_id": self.c_partner.id,
                }
            ),
            content_type="application/json",
            **self._api_key_headers(),
        )
        self.assertEqual(blocked.status_code, 409)
        self.assertFalse(blocked.json()["can_merge"])

        # Self-merge 400 and missing 404
        self.assertEqual(
            self.client.post(
                "/v1/competitions/admin/competitors/merge/",
                data=json.dumps(
                    {
                        "source_competitor_id": self.c_dave.id,
                        "target_competitor_id": self.c_dave.id,
                    }
                ),
                content_type="application/json",
                **self._api_key_headers(),
            ).status_code,
            400,
        )
        self.assertEqual(
            self.client.post(
                "/v1/competitions/admin/competitors/merge/",
                data=json.dumps(
                    {
                        "source_competitor_id": 999999,
                        "target_competitor_id": self.c_dave.id,
                    }
                ),
                content_type="application/json",
                **self._api_key_headers(),
            ).status_code,
            404,
        )

        # Batch live rollback returns 409
        batch_409 = self.client.post(
            "/v1/competitions/admin/competitors/merge/batch/",
            data=json.dumps(
                {
                    "merges": [
                        {
                            "source_competitor_id": self.c_david.id,
                            "target_competitor_id": self.c_dave.id,
                        },
                        {
                            "source_competitor_id": 999999,
                            "target_competitor_id": self.c_dave.id,
                        },
                    ]
                }
            ),
            content_type="application/json",
            **self._api_key_headers(),
        )
        self.assertEqual(batch_409.status_code, 409)
        self.assertFalse(batch_409.json()["applied"])
        self.assertTrue(Competitor.objects.filter(pk=self.c_david.id).exists())

        # Batch live success returns 200
        batch_ok = self.client.post(
            "/v1/competitions/admin/competitors/merge/batch/",
            data=json.dumps(
                {
                    "merges": [
                        {
                            "source_competitor_id": self.c_david.id,
                            "target_competitor_id": self.c_dave.id,
                        }
                    ]
                }
            ),
            content_type="application/json",
            **self._api_key_headers(),
        )
        self.assertEqual(batch_ok.status_code, 200)
        self.assertTrue(batch_ok.json()["applied"])
        self.assertFalse(Competitor.objects.filter(pk=self.c_david.id).exists())

        # Ladder players list (unlinked_only + q + seasons_active)
        lp_res = self.client.get(
            "/v1/competitions/admin/ladder-players/?unlinked_only=true&q=Kate%20Evans",
            **self._api_key_headers(),
        ).json()
        self.assertEqual(lp_res["total"], 1)
        self.assertEqual(lp_res["items"][0]["id"], self.lp_unlinked.id)
        self.assertEqual(lp_res["items"][0]["seasons_active"], [2025])
        lp_linked_filtered = self.client.get(
            "/v1/competitions/admin/ladder-players/?unlinked_only=true&q=Dave%20Miller",
            **self._api_key_headers(),
        ).json()
        self.assertEqual(lp_linked_filtered["total"], 0)

        # Unresolved identities list + invalid status 400
        ui_res = self.client.get(
            "/v1/competitions/admin/unresolved-identities/?status=pending&q=davy",
            **self._api_key_headers(),
        ).json()
        self.assertEqual(ui_res["total"], 1)
        self.assertEqual(ui_res["items"][0]["raw_name"], "Davy Miller")
        self.assertEqual(
            self.client.get(
                "/v1/competitions/admin/unresolved-identities/?status=bogus",
                **self._api_key_headers(),
            ).status_code,
            400,
        )
