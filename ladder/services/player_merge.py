from collections import defaultdict
import datetime
from typing import Any, Literal

from django.db import transaction
from django.db.models import Q
from pydantic import BaseModel, Field

from ladder.models import DraftRemoval, League, Player, Result
from tennis.names import clean_display_name, normalize_name

MergeLinkChoice = Literal["auto", "keep_target", "take_source"]
MergeRatingConflictStrategy = Literal["block", "keep_target", "take_source"]


class PlayerMergeRequest(BaseModel):
    source_player_id: int
    target_player_id: int
    user_choice: MergeLinkChoice = "auto"
    rating_conflict_strategy: MergeRatingConflictStrategy = "block"
    allow_same_draw: bool = False
    allow_same_ladder_season: bool = False
    preserve_source_name_as_alias: bool = True
    canonical_first_name: str | None = None
    canonical_last_name: str | None = None


class PlayerMergeBatchRequest(BaseModel):
    merges: list[PlayerMergeRequest] = Field(..., min_length=1, max_length=200)


class PlayerMergeNotFoundError(Exception):
    """Raised when source or target Player does not exist."""


class PlayerMergeValidationError(Exception):
    """Raised when player merge parameters are invalid."""


class PlayerMergeConflictError(Exception):
    """Raised when a live player merge is blocked by guardrails/conflicts."""

    def __init__(self, result: dict[str, Any]):
        self.result = result
        blockers = result.get("blockers") or []
        summary = blockers[0]["message"] if blockers else "Player merge blocked."
        super().__init__(summary)


def _merge_distinct_text(existing: str | None, incoming: str | None) -> str:
    base = (existing or "").strip()
    extra = (incoming or "").strip()
    if not extra:
        return base
    if not base:
        return extra
    if extra in base:
        return base
    return f"{base}\n{extra}"


def _zero_stats() -> dict[str, int]:
    return {
        "leagues_moved": 0,
        "leagues_deduplicated": 0,
        "results_as_player_repointed": 0,
        "results_as_opponent_repointed": 0,
        "draft_removals_repointed": 0,
        "entrant_members_repointed": 0,
        "entrants_pair_keys_updated": 0,
        "entrants_grades_updated": 0,
        "ratings_moved": 0,
        "ratings_merged": 0,
        "ratings_deleted": 0,
        "aliases_moved": 0,
        "aliases_deduplicated": 0,
        "aliases_created": 0,
        "unresolved_identities_repointed": 0,
    }


def _serialize_aliases(player_id: int) -> list[dict[str, Any]]:
    from competitions.models import PlayerAlias

    return [
        {
            "id": a.id,
            "raw_name": a.raw_name,
            "normalized_name": a.normalized_name,
            "source": a.source,
            "external_id": a.external_id,
        }
        for a in PlayerAlias.objects.filter(player_id=player_id).order_by(
            "normalized_name", "source", "id"
        )
    ]


def _player_snapshot(player: Player) -> dict[str, Any]:
    from competitions.models import DrawEntrantMember, EditionRating

    league_rows = list(
        League.objects.filter(player_id=player.id).values_list(
            "ladder__season__start_date", flat=True
        )
    )
    seasons_active = sorted({int(d.year) for d in league_rows if d is not None})
    results_count = Result.objects.filter(player_id=player.id).count()

    member_rows = list(
        DrawEntrantMember.objects.filter(player_id=player.id).values_list(
            "entrant__draw_id", "entrant__draw__edition__year"
        )
    )
    draw_ids = {row[0] for row in member_rows}
    comp_years = {int(row[1]) for row in member_rows if row[1] is not None}

    rating_rows = list(
        EditionRating.objects.filter(
            Q(player_id=player.id) | Q(player_a_id=player.id) | Q(player_b_id=player.id)
        ).values_list("id", "edition__year")
    )
    rating_ids = {row[0] for row in rating_rows}
    comp_years.update(int(row[1]) for row in rating_rows if row[1] is not None)

    return {
        "id": player.id,
        "slug": player.slug or str(player.id),
        "first_name": player.first_name,
        "last_name": player.last_name,
        "display_name": player.full_display_name,
        "is_anonymized": bool(player.is_anonymized),
        "gender": player.gender or "",
        "club_team_tier": player.club_team_tier,
        "coach_notes": player.coach_notes or "",
        "merge_history": player.merge_history or "",
        "user_id": player.user_id,
        "aliases": _serialize_aliases(player.id),
        "leagues_count": len(league_rows),
        "results_count": results_count,
        "draws_count": len(draw_ids),
        "ratings_count": len(rating_ids),
        "seasons_active": seasons_active,
        "years_active": sorted(set(seasons_active) | comp_years),
    }


def _rating_plan_entry(
    *,
    action: str,
    source_rating: Any,
    target_rating: Any | None,
    edition_id: int,
    new_mixed_pair: tuple[int, int] | None = None,
) -> dict[str, Any]:
    return {
        "action": action,
        "source_rating": source_rating,
        "target_rating": target_rating,
        "edition_id": edition_id,
        "new_mixed_pair": new_mixed_pair,
    }


def _classify_rating_pair(
    *,
    source_rating: Any,
    target_rating: Any | None,
    edition_id: int,
    category: str,
    partner_player_id: int | None,
    strategy: MergeRatingConflictStrategy,
    new_mixed_pair: tuple[int, int] | None,
    blockers: list[dict[str, Any]],
    warnings: list[str],
    plans: list[dict[str, Any]],
) -> None:
    from competitions.services.brookside_2026_tables import TBC_GRADE
    from competitions.services.handicap_engine import normalize_historical_grade

    if target_rating is None:
        plans.append(
            _rating_plan_entry(
                action="move",
                source_rating=source_rating,
                target_rating=None,
                edition_id=edition_id,
                new_mixed_pair=new_mixed_pair,
            )
        )
        return

    src_grade = normalize_historical_grade(source_rating.grade)
    tgt_grade = normalize_historical_grade(target_rating.grade)
    ed = source_rating.edition

    if src_grade == tgt_grade:
        plans.append(
            _rating_plan_entry(
                action="dedupe_keep_target",
                source_rating=source_rating,
                target_rating=target_rating,
                edition_id=edition_id,
                new_mixed_pair=new_mixed_pair,
            )
        )
        return

    if tgt_grade == TBC_GRADE and src_grade != TBC_GRADE:
        plans.append(
            _rating_plan_entry(
                action="upgrade_target",
                source_rating=source_rating,
                target_rating=target_rating,
                edition_id=edition_id,
                new_mixed_pair=new_mixed_pair,
            )
        )
        return

    if src_grade == TBC_GRADE and tgt_grade != TBC_GRADE:
        plans.append(
            _rating_plan_entry(
                action="dedupe_keep_target",
                source_rating=source_rating,
                target_rating=target_rating,
                edition_id=edition_id,
                new_mixed_pair=new_mixed_pair,
            )
        )
        return

    pair_desc = (
        f" (partner #{partner_player_id})"
        if partner_player_id is not None
        else ""
    )
    if strategy == "block":
        blockers.append(
            {
                "code": "conflicting_edition_rating",
                "message": (
                    f"Conflicting {category} ratings in {ed.competition.slug} {ed.year}{pair_desc}: "
                    f"source={src_grade} vs target={tgt_grade}."
                ),
                "overridable": True,
                "details": {
                    "edition_id": edition_id,
                    "edition_year": ed.year,
                    "competition_slug": ed.competition.slug,
                    "category": category,
                    "source_rating_id": source_rating.id,
                    "source_grade": src_grade,
                    "target_rating_id": target_rating.id,
                    "target_grade": tgt_grade,
                    "partner_player_id": partner_player_id,
                },
            }
        )
    elif strategy == "keep_target":
        warnings.append(
            f"Resolved {category} rating conflict in {ed.competition.slug} {ed.year}{pair_desc} "
            f"using keep_target ({tgt_grade}, dropped source {src_grade})."
        )
        plans.append(
            _rating_plan_entry(
                action="dedupe_keep_target",
                source_rating=source_rating,
                target_rating=target_rating,
                edition_id=edition_id,
                new_mixed_pair=new_mixed_pair,
            )
        )
    else:
        warnings.append(
            f"Resolved {category} rating conflict in {ed.competition.slug} {ed.year}{pair_desc} "
            f"using take_source ({src_grade}, replaced target {tgt_grade})."
        )
        plans.append(
            _rating_plan_entry(
                action="take_source",
                source_rating=source_rating,
                target_rating=target_rating,
                edition_id=edition_id,
                new_mixed_pair=new_mixed_pair,
            )
        )


def _hydrate_target_entrant_grades(
    *,
    target: Player,
    hydrate_edition_ids: set[int],
    concrete_rating_changed_editions: set[int],
) -> int:
    """
    Refresh DrawEntrant.effective_grade for entrants containing `target` in affected
    handicap editions WITHOUT ever downgrading a concrete historic grade to TBC.
    Clears handicap_snapshot_json only on unplayed matches whose entrant grade changed.
    """
    from competitions.models import (
        CompetitionEdition,
        Draw,
        DrawEntrant,
        EditionRating,
        TournamentMatch,
    )
    from competitions.services.brookside_2026_tables import TBC_GRADE
    from competitions.services.handicap_engine import (
        normalize_historical_grade,
        suggest_doubles_grade,
    )

    if not hydrate_edition_ids:
        return 0

    editions = list(
        CompetitionEdition.objects.filter(
            id__in=hydrate_edition_ids, handicap_ruleset__isnull=False
        ).select_related("handicap_ruleset")
    )
    updated_count = 0

    for edition in editions:
        single_grades: dict[tuple[str, int], str] = {}
        mixed_grades: dict[tuple[int, int], str] = {}
        for r in EditionRating.objects.filter(edition=edition):
            norm = normalize_historical_grade(r.grade)
            if r.category == EditionRating.Category.MIXED:
                if r.player_a_id and r.player_b_id:
                    pair = (
                        min(r.player_a_id, r.player_b_id),
                        max(r.player_a_id, r.player_b_id),
                    )
                    mixed_grades[pair] = norm
            elif r.player_id:
                single_grades[(r.category, r.player_id)] = norm

        entrants = (
            DrawEntrant.objects.filter(
                draw__edition=edition,
                is_bye=False,
                members__player=target,
            )
            .select_related("draw")
            .prefetch_related("members")
            .distinct()
        )
        for ent in entrants:
            members_list = list(ent.members.all())
            if ent.feeder_match_id is not None and not members_list:
                continue
            draw = ent.draw
            if draw.gender_category not in {
                Draw.GenderCategory.MEN,
                Draw.GenderCategory.WOMEN,
                Draw.GenderCategory.MIXED,
            }:
                continue
            pids = [
                m.player_id
                for m in sorted(members_list, key=lambda x: x.slot)
                if m.player_id is not None
            ]
            if draw.gender_category == Draw.GenderCategory.MIXED:
                if len(pids) == 2:
                    pair = (min(pids[0], pids[1]), max(pids[0], pids[1]))
                    new_grade = mixed_grades.get(pair, TBC_GRADE)
                else:
                    new_grade = TBC_GRADE
            elif draw.is_doubles:
                if len(pids) == 2:
                    g1 = single_grades.get((draw.gender_category, pids[0]), TBC_GRADE)
                    g2 = single_grades.get((draw.gender_category, pids[1]), TBC_GRADE)
                    new_grade = suggest_doubles_grade(g1, g2, edition.handicap_ruleset)
                else:
                    new_grade = TBC_GRADE
            else:
                new_grade = (
                    single_grades.get((draw.gender_category, pids[0]), TBC_GRADE)
                    if pids
                    else TBC_GRADE
                )

            if new_grade == TBC_GRADE:
                continue

            current_grade = normalize_historical_grade(ent.effective_grade)
            should_update = (
                not ent.effective_grade
                or current_grade == TBC_GRADE
                or edition.id in concrete_rating_changed_editions
            )
            if should_update and ent.effective_grade != new_grade:
                ent.effective_grade = new_grade
                ent.save(update_fields=["effective_grade"])
                TournamentMatch.objects.filter(
                    draw=draw,
                    winner__isnull=True,
                    outcome_type=TournamentMatch.OutcomeType.UNPLAYED,
                    handicap_snapshot_json__isnull=False,
                ).filter(Q(entrant_a=ent) | Q(entrant_b=ent)).update(
                    handicap_snapshot_json=None
                )
                updated_count += 1

    return updated_count


def _rewrite_unresolved_candidate_refs(source_id: int, target_id: int) -> None:
    """Update UnresolvedIdentity.suggested_candidates_json references from source -> target."""
    from competitions.models import UnresolvedIdentity

    updated = []
    for item in UnresolvedIdentity.objects.exclude(suggested_candidates_json=[]):
        raw = item.suggested_candidates_json
        if not isinstance(raw, list):
            continue
        changed = False
        new_list = []
        for cand in raw:
            if isinstance(cand, dict) and cand.get("player_id") == source_id:
                copied = dict(cand)
                copied["player_id"] = target_id
                new_list.append(copied)
                changed = True
            else:
                new_list.append(cand)
        if changed:
            item.suggested_candidates_json = new_list
            updated.append(item)
    if updated:
        UnresolvedIdentity.objects.bulk_update(
            updated, ["suggested_candidates_json"], batch_size=500
        )


def _assert_no_remaining_references(source: Player) -> None:
    from competitions.models import (
        DrawEntrantMember,
        EditionRating,
        PlayerAlias,
        UnresolvedIdentity,
    )

    counts = {
        "leagues": League.objects.filter(player=source).count(),
        "results_as_player": Result.objects.filter(player=source).count(),
        "results_as_opponent": Result.objects.filter(opponent=source).count(),
        "draft_removals": DraftRemoval.objects.filter(player=source).count(),
        "entrant_memberships": DrawEntrantMember.objects.filter(player=source).count(),
        "edition_ratings": EditionRating.objects.filter(player=source).count(),
        "mixed_ratings_as_a": EditionRating.objects.filter(player_a=source).count(),
        "mixed_ratings_as_b": EditionRating.objects.filter(player_b=source).count(),
        "aliases": PlayerAlias.objects.filter(player=source).count(),
        "resolved_identities": UnresolvedIdentity.objects.filter(
            resolved_player=source
        ).count(),
    }
    leftover = {k: v for k, v in counts.items() if v}
    if leftover:
        raise RuntimeError(
            f"Refusing to delete Player #{source.id}; remaining references: {leftover}"
        )


def merge_players(
    req: PlayerMergeRequest, *, dry_run: bool = False
) -> dict[str, Any]:
    """
    Transactionally merge `source_player_id` into `target_player_id`.

    Moves ALL ladder references (League, Result player/opponent, DraftRemoval)
    and ALL competition references (DrawEntrantMember + pair_key, EditionRating
    single/mixed + grade hydration, PlayerAlias, UnresolvedIdentity), preserves
    audit provenance in Player.merge_history, and hard-deletes the source Player
    once zero references remain.
    """
    from competitions.models import (
        DrawEntrant,
        DrawEntrantMember,
        EditionRating,
        PlayerAlias,
        TournamentMatch,
        UnresolvedIdentity,
    )

    if req.source_player_id == req.target_player_id:
        raise PlayerMergeValidationError(
            "source_player_id and target_player_id must be different."
        )

    cleaned_first: str | None = None
    cleaned_last: str | None = None
    if req.canonical_first_name is not None:
        cleaned_first = clean_display_name(req.canonical_first_name)
        if not cleaned_first:
            raise PlayerMergeValidationError(
                "canonical_first_name cannot be blank when provided."
            )
    if req.canonical_last_name is not None:
        cleaned_last = clean_display_name(req.canonical_last_name)

    with transaction.atomic():
        # Lock only Player rows without nullable select_related for MySQL 8.4 + SQLite safety
        locked = list(
            Player.objects.select_for_update()
            .filter(pk__in=[req.source_player_id, req.target_player_id])
            .order_by("pk")
        )
        by_id = {p.id: p for p in locked}
        source = by_id.get(req.source_player_id)
        target = by_id.get(req.target_player_id)
        if source is None:
            raise PlayerMergeNotFoundError(
                f"Source Player #{req.source_player_id} not found."
            )
        if target is None:
            raise PlayerMergeNotFoundError(
                f"Target Player #{req.target_player_id} not found."
            )

        source_snap = _player_snapshot(source)
        target_before_snap = _player_snapshot(target)

        blockers: list[dict[str, Any]] = []
        warnings: list[str] = []

        # 1. Anonymization guardrail
        if source.is_anonymized or target.is_anonymized:
            blockers.append(
                {
                    "code": "anonymized_player",
                    "message": "Cannot merge anonymized players.",
                    "overridable": False,
                    "details": {
                        "source_is_anonymized": bool(source.is_anonymized),
                        "target_is_anonymized": bool(target.is_anonymized),
                    },
                }
            )

        # 2. Ladder direct head-to-head results (non-overridable)
        direct_results = list(
            Result.objects.filter(
                Q(player=source, opponent=target) | Q(player=target, opponent=source)
            )
            .select_related("ladder__season")
            .order_by("ladder_id", "id")
        )
        if direct_results:
            by_ladder: dict[int, list[Result]] = defaultdict(list)
            for r in direct_results:
                by_ladder[r.ladder_id].append(r)
            for lad_id, rows in by_ladder.items():
                lad = rows[0].ladder
                sea = lad.season
                blockers.append(
                    {
                        "code": "played_each_other",
                        "message": (
                            f"Source and target played each other in {sea.name} "
                            f"Division {lad.division}."
                        ),
                        "overridable": False,
                        "details": {
                            "ladder_id": lad_id,
                            "season_id": sea.id,
                            "season_name": sea.name,
                            "division": lad.division,
                            "result_ids": [r.id for r in rows],
                        },
                    }
                )

        # 3. Conflicting ladder results vs same third opponent in same ladder (non-overridable)
        src_opps_by_ladder: dict[int, set[int]] = defaultdict(set)
        tgt_opps_by_ladder: dict[int, set[int]] = defaultdict(set)
        ladder_meta: dict[int, Any] = {}
        for r in (
            Result.objects.filter(
                Q(player=source)
                | Q(opponent=source)
                | Q(player=target)
                | Q(opponent=target)
            )
            .select_related("ladder__season")
            .order_by("ladder_id", "id")
        ):
            ladder_meta[r.ladder_id] = r.ladder
            if r.player_id == source.id and r.opponent_id != target.id:
                src_opps_by_ladder[r.ladder_id].add(r.opponent_id)
            if r.opponent_id == source.id and r.player_id != target.id:
                src_opps_by_ladder[r.ladder_id].add(r.player_id)
            if r.player_id == target.id and r.opponent_id != source.id:
                tgt_opps_by_ladder[r.ladder_id].add(r.opponent_id)
            if r.opponent_id == target.id and r.player_id != source.id:
                tgt_opps_by_ladder[r.ladder_id].add(r.player_id)

        for lad_id in sorted(set(src_opps_by_ladder) & set(tgt_opps_by_ladder)):
            shared_opps = sorted(src_opps_by_ladder[lad_id] & tgt_opps_by_ladder[lad_id])
            if shared_opps:
                lad = ladder_meta[lad_id]
                sea = lad.season
                blockers.append(
                    {
                        "code": "conflicting_result",
                        "message": (
                            f"Both players recorded results against the same opponent(s) "
                            f"{shared_opps} in {sea.name} Division {lad.division}."
                        ),
                        "overridable": False,
                        "details": {
                            "ladder_id": lad_id,
                            "season_id": sea.id,
                            "season_name": sea.name,
                            "division": lad.division,
                            "opponent_ids": shared_opps,
                        },
                    }
                )

        # 4. Same ladder division / season overlap
        source_leagues = list(
            League.objects.filter(player=source)
            .select_related("ladder__season")
            .order_by("ladder_id", "id")
        )
        target_leagues = list(
            League.objects.filter(player=target)
            .select_related("ladder__season")
            .order_by("ladder_id", "id")
        )

        src_by_ladder: dict[int, League] = {lg.ladder_id: lg for lg in source_leagues}
        tgt_by_ladder: dict[int, League] = {lg.ladder_id: lg for lg in target_leagues}
        shared_ladder_ids = sorted(set(src_by_ladder) & set(tgt_by_ladder))
        for lad_id in shared_ladder_ids:
            lad = src_by_ladder[lad_id].ladder
            sea = lad.season
            src_rc = Result.objects.filter(ladder_id=lad_id, player=source).count()
            tgt_rc = Result.objects.filter(ladder_id=lad_id, player=target).count()
            if not req.allow_same_ladder_season:
                blockers.append(
                    {
                        "code": "same_division",
                        "message": (
                            f"Both players appear in {sea.name} Division {lad.division}."
                        ),
                        "overridable": True,
                        "details": {
                            "ladder_id": lad_id,
                            "season_id": sea.id,
                            "season_name": sea.name,
                            "season_year": int(sea.start_date.year),
                            "season_round": sea.season_round,
                            "division": lad.division,
                            "source_results_count": src_rc,
                            "target_results_count": tgt_rc,
                        },
                    }
                )
            else:
                warnings.append(
                    f"Deduplicated duplicate League entry in {sea.name} Division {lad.division} "
                    f"(kept target League, removed source League)."
                )

        src_by_season: dict[int, list[League]] = defaultdict(list)
        for lg in source_leagues:
            if lg.ladder_id not in shared_ladder_ids:
                src_by_season[lg.ladder.season_id].append(lg)
        tgt_by_season: dict[int, list[League]] = defaultdict(list)
        for lg in target_leagues:
            if lg.ladder_id not in shared_ladder_ids:
                tgt_by_season[lg.ladder.season_id].append(lg)

        shared_season_ids = sorted(set(src_by_season) & set(tgt_by_season))
        for sea_id in shared_season_ids:
            sea = src_by_season[sea_id][0].ladder.season
            src_divs = sorted({lg.ladder.division for lg in src_by_season[sea_id]})
            tgt_divs = sorted({lg.ladder.division for lg in tgt_by_season[sea_id]})
            if not req.allow_same_ladder_season:
                blockers.append(
                    {
                        "code": "same_season",
                        "message": (
                            f"Both players appear in {sea.name} across different divisions "
                            f"(source={src_divs}, target={tgt_divs})."
                        ),
                        "overridable": True,
                        "details": {
                            "season_id": sea_id,
                            "season_name": sea.name,
                            "season_year": int(sea.start_date.year),
                            "season_round": sea.season_round,
                            "source_divisions": src_divs,
                            "target_divisions": tgt_divs,
                        },
                    }
                )
            else:
                warnings.append(
                    f"Overrode same_season in {sea.name} "
                    f"(source divisions={src_divs}, target divisions={tgt_divs})."
                )

        # 5. Competition entrant memberships & same-draw guardrails
        source_members = list(
            DrawEntrantMember.objects.filter(player=source).select_related(
                "entrant__draw__edition__competition"
            )
        )
        target_members = list(
            DrawEntrantMember.objects.filter(player=target).select_related(
                "entrant__draw__edition__competition"
            )
        )

        src_by_entrant: dict[int, Any] = {m.entrant_id: m for m in source_members}
        tgt_by_entrant: dict[int, Any] = {m.entrant_id: m for m in target_members}
        shared_entrant_ids = sorted(set(src_by_entrant) & set(tgt_by_entrant))
        for ent_id in shared_entrant_ids:
            ent = src_by_entrant[ent_id].entrant
            draw = ent.draw
            ed = draw.edition
            blockers.append(
                {
                    "code": "same_doubles_partner",
                    "message": (
                        f"Source and target are partners in the same doubles entrant "
                        f"(#{ent.id} '{ent.raw_label}') in {ed.competition.slug} {ed.year} {draw.name}."
                    ),
                    "overridable": False,
                    "details": {
                        "draw_id": draw.id,
                        "edition_year": ed.year,
                        "competition_slug": ed.competition.slug,
                        "draw_name": draw.name,
                        "entrant_id": ent.id,
                        "raw_label": ent.raw_label,
                    },
                }
            )

        src_by_draw: dict[int, list[Any]] = defaultdict(list)
        for m in source_members:
            if m.entrant_id not in shared_entrant_ids:
                src_by_draw[m.entrant.draw_id].append(m)
        tgt_by_draw: dict[int, list[Any]] = defaultdict(list)
        for m in target_members:
            if m.entrant_id not in shared_entrant_ids:
                tgt_by_draw[m.entrant.draw_id].append(m)

        shared_draw_ids = sorted(set(src_by_draw) & set(tgt_by_draw))
        for draw_id in shared_draw_ids:
            s_mems = src_by_draw[draw_id]
            t_mems = tgt_by_draw[draw_id]
            s_ent_ids = [m.entrant_id for m in s_mems]
            t_ent_ids = [m.entrant_id for m in t_mems]
            draw = s_mems[0].entrant.draw
            ed = draw.edition
            played_each_other = TournamentMatch.objects.filter(draw_id=draw_id).filter(
                (Q(entrant_a_id__in=s_ent_ids) & Q(entrant_b_id__in=t_ent_ids))
                | (Q(entrant_a_id__in=t_ent_ids) & Q(entrant_b_id__in=s_ent_ids))
            ).exists()
            if played_each_other:
                blockers.append(
                    {
                        "code": "played_each_other_in_draw",
                        "message": (
                            f"Source and target played each other in "
                            f"{ed.competition.slug} {ed.year} {draw.name}."
                        ),
                        "overridable": False,
                        "details": {
                            "draw_id": draw.id,
                            "edition_year": ed.year,
                            "competition_slug": ed.competition.slug,
                            "draw_name": draw.name,
                            "source_entrant_ids": sorted(set(s_ent_ids)),
                            "target_entrant_ids": sorted(set(t_ent_ids)),
                        },
                    }
                )
            elif not req.allow_same_draw:
                blockers.append(
                    {
                        "code": "same_draw",
                        "message": (
                            f"Both players appear in {ed.competition.slug} {ed.year} {draw.name}."
                        ),
                        "overridable": True,
                        "details": {
                            "draw_id": draw.id,
                            "edition_year": ed.year,
                            "competition_slug": ed.competition.slug,
                            "draw_name": draw.name,
                            "source_entrant_ids": sorted(set(s_ent_ids)),
                            "target_entrant_ids": sorted(set(t_ent_ids)),
                        },
                    }
                )
            else:
                warnings.append(
                    f"Overrode same_draw in {ed.competition.slug} {ed.year} {draw.name}."
                )

        # 6. Competition EditionRating & mixed pair guardrails
        source_ratings = list(
            EditionRating.objects.filter(
                Q(player=source) | Q(player_a=source) | Q(player_b=source)
            )
            .select_related("edition__competition")
            .order_by("id")
        )
        target_ratings = list(
            EditionRating.objects.filter(
                Q(player=target) | Q(player_a=target) | Q(player_b=target)
            )
            .select_related("edition__competition")
            .order_by("id")
        )

        tgt_single_by_key: dict[tuple[int, str], Any] = {}
        tgt_mixed_by_key: dict[tuple[int, int, int], Any] = {}
        for r in target_ratings:
            if r.category == EditionRating.Category.MIXED:
                if r.player_a_id is not None and r.player_b_id is not None:
                    low_id = min(r.player_a_id, r.player_b_id)
                    high_id = max(r.player_a_id, r.player_b_id)
                    tgt_mixed_by_key[(r.edition_id, low_id, high_id)] = r
            else:
                tgt_single_by_key[(r.edition_id, r.category)] = r

        rating_plans: list[dict[str, Any]] = []
        for r in source_ratings:
            if r.category == EditionRating.Category.MIXED:
                partner_id = (
                    r.player_b_id if r.player_a_id == source.id else r.player_a_id
                )
                if partner_id == target.id:
                    ed = r.edition
                    blockers.append(
                        {
                            "code": "mixed_rating_self_pair",
                            "message": (
                                f"Source and target are rated together as a Mixed pair "
                                f"(rating #{r.id}, grade {r.grade}) in {ed.competition.slug} {ed.year}."
                            ),
                            "overridable": False,
                            "details": {
                                "rating_id": r.id,
                                "edition_id": r.edition_id,
                                "edition_year": ed.year,
                                "competition_slug": ed.competition.slug,
                                "grade": r.grade,
                            },
                        }
                    )
                    continue
                if partner_id is None:
                    continue
                new_pair = (min(target.id, partner_id), max(target.id, partner_id))
                existing_tgt = tgt_mixed_by_key.get(
                    (r.edition_id, new_pair[0], new_pair[1])
                )
                _classify_rating_pair(
                    source_rating=r,
                    target_rating=existing_tgt,
                    edition_id=r.edition_id,
                    category=r.category,
                    partner_player_id=partner_id,
                    strategy=req.rating_conflict_strategy,
                    new_mixed_pair=new_pair,
                    blockers=blockers,
                    warnings=warnings,
                    plans=rating_plans,
                )
            else:
                existing_tgt = tgt_single_by_key.get((r.edition_id, r.category))
                _classify_rating_pair(
                    source_rating=r,
                    target_rating=existing_tgt,
                    edition_id=r.edition_id,
                    category=r.category,
                    partner_player_id=None,
                    strategy=req.rating_conflict_strategy,
                    new_mixed_pair=None,
                    blockers=blockers,
                    warnings=warnings,
                    plans=rating_plans,
                )

        # 7. User resolution
        src_uid = source.user_id
        tgt_uid = target.user_id
        resolved_uid: int | None = None
        if src_uid is not None and tgt_uid is not None and src_uid != tgt_uid:
            if req.user_choice == "auto":
                blockers.append(
                    {
                        "code": "conflicting_users",
                        "message": (
                            f"Source Player (#{source.id}) is linked to user #{src_uid} "
                            f"and target Player (#{target.id}) is linked to user #{tgt_uid}."
                        ),
                        "overridable": True,
                        "details": {
                            "source_user_id": src_uid,
                            "target_user_id": tgt_uid,
                        },
                    }
                )
            elif req.user_choice == "keep_target":
                resolved_uid = tgt_uid
                warnings.append(
                    f"Dropped source user #{src_uid}; kept target user #{tgt_uid}."
                )
            else:
                resolved_uid = src_uid
                warnings.append(
                    f"Dropped target user #{tgt_uid}; took source user #{src_uid}."
                )
        elif src_uid == tgt_uid:
            resolved_uid = tgt_uid
        elif src_uid is not None and tgt_uid is None:
            if req.user_choice == "keep_target":
                resolved_uid = None
                warnings.append(
                    f"Dropped source user #{src_uid} due to user_choice='keep_target'."
                )
            else:
                resolved_uid = src_uid
        else:
            if req.user_choice == "take_source":
                resolved_uid = None
                warnings.append(
                    f"Dropped target user #{tgt_uid} due to user_choice='take_source'."
                )
            else:
                resolved_uid = tgt_uid

        # 8. Soft metadata conflict warnings
        if source.gender and target.gender and source.gender != target.gender:
            warnings.append(
                f"Gender mismatch: source={source.gender!r} vs target={target.gender!r}; kept target."
            )
        if (
            source.club_team_tier is not None
            and target.club_team_tier is not None
            and source.club_team_tier != target.club_team_tier
        ):
            warnings.append(
                f"Club team tier mismatch: source={source.club_team_tier} vs target={target.club_team_tier}; kept target."
            )

        stats = _zero_stats()
        if blockers:
            result = {
                "dry_run": dry_run,
                "can_merge": False,
                "applied": False,
                "source": source_snap,
                "target_before": target_before_snap,
                "target_after": None,
                "blockers": blockers,
                "warnings": warnings,
                "stats": stats,
            }
            if dry_run:
                transaction.set_rollback(True)
                return result
            raise PlayerMergeConflictError(result)

        # --- Execution phase ---
        # 1. Update target user, metadata, and optional canonical name
        target.user_id = resolved_uid
        if not target.gender and source.gender:
            target.gender = source.gender
        if target.club_team_tier is None and source.club_team_tier is not None:
            target.club_team_tier = source.club_team_tier

        if source.coach_notes.strip():
            merged_notes = _merge_distinct_text(target.coach_notes, source.coach_notes)
            if merged_notes != (target.coach_notes or "").strip():
                warnings.append("Merged non-empty coach_notes from source into target.")
            target.coach_notes = merged_notes

        prev_target_display = clean_display_name(
            f"{target.first_name} {target.last_name}"
        )
        prev_target_norm = normalize_name(prev_target_display)
        if cleaned_first is not None:
            target.first_name = cleaned_first
        if cleaned_last is not None:
            target.last_name = cleaned_last
        new_target_norm = normalize_name(f"{target.first_name} {target.last_name}")
        target.save()

        if (
            prev_target_norm
            and prev_target_norm != new_target_norm
            and not PlayerAlias.objects.filter(
                player=target, normalized_name=prev_target_norm
            ).exists()
        ):
            PlayerAlias.objects.create(
                player=target,
                raw_name=prev_target_display[:150],
                normalized_name=prev_target_norm[:150],
                source=PlayerAlias.Source.MANUAL,
            )
            stats["aliases_created"] += 1

        # 2. Move / deduplicate League rows
        target_ladder_ids = set(
            League.objects.filter(player=target).values_list("ladder_id", flat=True)
        )
        if target_ladder_ids:
            deleted_count, _ = League.objects.filter(
                player=source, ladder_id__in=target_ladder_ids
            ).delete()
            stats["leagues_deduplicated"] = deleted_count
        stats["leagues_moved"] = League.objects.filter(player=source).update(
            player=target
        )

        # 3. Re-point Result & DraftRemoval rows
        stats["results_as_player_repointed"] = Result.objects.filter(
            player=source
        ).update(player=target)
        stats["results_as_opponent_repointed"] = Result.objects.filter(
            opponent=source
        ).update(opponent=target)
        stats["draft_removals_repointed"] = DraftRemoval.objects.filter(
            player=source
        ).update(player=target)

        # 4. Re-point DrawEntrantMember rows & recompute pair_key on affected entrants
        affected_entrant_ids = {m.entrant_id for m in source_members}
        affected_edition_ids = {m.entrant.draw.edition_id for m in source_members}
        if affected_entrant_ids:
            stats["entrant_members_repointed"] = DrawEntrantMember.objects.filter(
                player=source
            ).update(player=target)
            for entrant in DrawEntrant.objects.filter(
                id__in=affected_entrant_ids
            ).prefetch_related("members"):
                old_key = entrant.pair_key
                new_key = entrant.recompute_pair_key(save=True)
                if new_key != old_key:
                    stats["entrants_pair_keys_updated"] += 1

        # 5. Apply EditionRating moves / dedupes / updates
        hydrate_edition_ids: set[int] = set(affected_edition_ids)
        concrete_rating_changed_editions: set[int] = set()
        for plan in rating_plans:
            action = plan["action"]
            s_r = plan["source_rating"]
            t_r = plan["target_rating"]
            ed_id = plan["edition_id"]
            new_mixed_pair = plan["new_mixed_pair"]

            if action == "move":
                if s_r.category == EditionRating.Category.MIXED and new_mixed_pair:
                    s_r.player_a_id, s_r.player_b_id = new_mixed_pair
                else:
                    s_r.player = target
                s_r.save()
                stats["ratings_moved"] += 1
                hydrate_edition_ids.add(ed_id)
            elif action == "dedupe_keep_target":
                assert t_r is not None
                merged_r_notes = _merge_distinct_text(t_r.notes, s_r.notes)
                merged_override = _merge_distinct_text(
                    t_r.override_reason, s_r.override_reason
                )
                r_updates: list[str] = []
                if merged_r_notes != (t_r.notes or "").strip():
                    t_r.notes = merged_r_notes
                    r_updates.append("notes")
                if merged_override != (t_r.override_reason or "").strip():
                    t_r.override_reason = merged_override
                    r_updates.append("override_reason")
                if not t_r.suggested_grade and s_r.suggested_grade:
                    t_r.suggested_grade = s_r.suggested_grade
                    r_updates.append("suggested_grade")
                if r_updates:
                    t_r.save(update_fields=[*r_updates, "updated_at"])
                s_r.delete()
                stats["ratings_merged"] += 1
                stats["ratings_deleted"] += 1
            elif action in {"upgrade_target", "take_source"}:
                assert t_r is not None
                t_r.grade = s_r.grade
                t_r.notes = _merge_distinct_text(t_r.notes, s_r.notes)
                t_r.override_reason = _merge_distinct_text(
                    t_r.override_reason, s_r.override_reason
                )
                if not t_r.suggested_grade and s_r.suggested_grade:
                    t_r.suggested_grade = s_r.suggested_grade
                if s_r.overridden_by_id is not None:
                    t_r.overridden_by_id = s_r.overridden_by_id
                    t_r.overridden_at = s_r.overridden_at
                t_r.save()
                s_r.delete()
                stats["ratings_merged"] += 1
                stats["ratings_deleted"] += 1
                hydrate_edition_ids.add(ed_id)
                concrete_rating_changed_editions.add(ed_id)

        if hydrate_edition_ids:
            stats["entrants_grades_updated"] = _hydrate_target_entrant_grades(
                target=target,
                hydrate_edition_ids=hydrate_edition_ids,
                concrete_rating_changed_editions=concrete_rating_changed_editions,
            )

        # 6. Move / deduplicate PlayerAlias rows + preserve source display name
        target_aliases_by_key: dict[tuple[str, str], list[Any]] = defaultdict(list)
        for ta in PlayerAlias.objects.filter(player=target).order_by("id"):
            target_aliases_by_key[(ta.normalized_name, ta.source)].append(ta)

        for sa in list(PlayerAlias.objects.filter(player=source).order_by("id")):
            key = (sa.normalized_name, sa.source)
            existing_list = target_aliases_by_key.get(key, [])
            exact_match = next(
                (ea for ea in existing_list if ea.external_id == sa.external_id), None
            )
            if exact_match is not None:
                sa.delete()
                stats["aliases_deduplicated"] += 1
                continue

            if sa.external_id is not None:
                null_ext_match = next(
                    (ea for ea in existing_list if ea.external_id is None), None
                )
                if null_ext_match is not None:
                    null_ext_match.external_id = sa.external_id
                    null_ext_match.save(update_fields=["external_id"])
                    sa.delete()
                    stats["aliases_deduplicated"] += 1
                    continue
            else:
                if existing_list:
                    sa.delete()
                    stats["aliases_deduplicated"] += 1
                    continue

            sa.player = target
            sa.save(update_fields=["player"])
            target_aliases_by_key[key].append(sa)
            stats["aliases_moved"] += 1

        src_clean = clean_display_name(f"{source.first_name} {source.last_name}")
        src_norm = normalize_name(src_clean)
        if (
            req.preserve_source_name_as_alias
            and src_norm
            and src_norm != target.normalized_full_name
            and not PlayerAlias.objects.filter(
                player=target, normalized_name=src_norm
            ).exists()
        ):
            PlayerAlias.objects.create(
                player=target,
                raw_name=src_clean[:150],
                normalized_name=src_norm[:150],
                source=PlayerAlias.Source.MANUAL,
            )
            stats["aliases_created"] += 1

        # 7. Re-point UnresolvedIdentity audit links and candidate JSON refs
        stats["unresolved_identities_repointed"] = UnresolvedIdentity.objects.filter(
            resolved_player=source
        ).update(resolved_player=target)
        _rewrite_unresolved_candidate_refs(source.id, target.id)

        # 8. Append timestamped audit entry (preserving any prior source.merge_history)
        today_str = datetime.datetime.now(datetime.timezone.utc).date().isoformat()
        src_display = source_snap["display_name"]
        src_slug = source.slug or str(source.id)
        audit_line = (
            f"{today_str}: Merged Player #{source.id} ({src_display!r}, "
            f"slug={src_slug}) into #{target.id} "
            f"(leagues_moved={stats['leagues_moved']}, "
            f"leagues_deduplicated={stats['leagues_deduplicated']}, "
            f"results_player={stats['results_as_player_repointed']}, "
            f"results_opponent={stats['results_as_opponent_repointed']}, "
            f"draft_removals={stats['draft_removals_repointed']}, "
            f"members={stats['entrant_members_repointed']}, "
            f"ratings_moved={stats['ratings_moved']}, "
            f"ratings_merged={stats['ratings_merged']}, "
            f"aliases_moved={stats['aliases_moved']}, "
            f"aliases_created={stats['aliases_created']})"
        )
        history = _merge_distinct_text(target.merge_history, source.merge_history)
        target.merge_history = _merge_distinct_text(history, audit_line)
        target.save(update_fields=["merge_history"])

        # 9. Hard-delete source only after verifying zero remaining references
        _assert_no_remaining_references(source)
        source.delete()

        # 10. Snapshot target_after and roll back cleanly on dry_run
        target.refresh_from_db()
        target_after_snap = _player_snapshot(target)

        if dry_run:
            transaction.set_rollback(True)

        return {
            "dry_run": dry_run,
            "can_merge": True,
            "applied": not dry_run,
            "source": source_snap,
            "target_before": target_before_snap,
            "target_after": target_after_snap,
            "blockers": [],
            "warnings": warnings,
            "stats": stats,
        }


def _blocked_error_item(
    *,
    code: str,
    message: str,
    item: PlayerMergeRequest,
    dry_run: bool,
) -> dict[str, Any]:
    return {
        "dry_run": dry_run,
        "can_merge": False,
        "applied": False,
        "source": None,
        "target_before": None,
        "target_after": None,
        "blockers": [
            {
                "code": code,
                "message": message,
                "overridable": False,
                "details": {
                    "source_player_id": item.source_player_id,
                    "target_player_id": item.target_player_id,
                },
            }
        ],
        "warnings": [],
        "stats": _zero_stats(),
    }


def merge_players_batch(
    req: PlayerMergeBatchRequest, *, dry_run: bool = False
) -> tuple[dict[str, Any], bool]:
    """
    Execute a sequence of Player merges cumulatively inside an outer transaction
    with per-item savepoints.
    """
    results: list[dict[str, Any]] = []
    with transaction.atomic():
        for item in req.merges:
            try:
                with transaction.atomic():
                    res = merge_players(item, dry_run=False)
                results.append(res)
            except PlayerMergeConflictError as exc:
                results.append(exc.result)
            except PlayerMergeNotFoundError as exc:
                results.append(
                    _blocked_error_item(
                        code="not_found",
                        message=str(exc),
                        item=item,
                        dry_run=dry_run,
                    )
                )
            except PlayerMergeValidationError as exc:
                results.append(
                    _blocked_error_item(
                        code="validation_error",
                        message=str(exc),
                        item=item,
                        dry_run=dry_run,
                    )
                )

        succeeded_count = sum(1 for r in results if r["can_merge"])
        blocked_count = len(results) - succeeded_count
        all_can_merge = blocked_count == 0

        if dry_run:
            for r in results:
                r["dry_run"] = True
                r["applied"] = False
            transaction.set_rollback(True)
            return (
                {
                    "dry_run": True,
                    "applied": False,
                    "all_can_merge": all_can_merge,
                    "total": len(results),
                    "succeeded_count": succeeded_count,
                    "blocked_count": blocked_count,
                    "results": results,
                },
                True,
            )

        if not all_can_merge:
            for r in results:
                r["applied"] = False
            transaction.set_rollback(True)
            return (
                {
                    "dry_run": False,
                    "applied": False,
                    "all_can_merge": False,
                    "total": len(results),
                    "succeeded_count": succeeded_count,
                    "blocked_count": blocked_count,
                    "results": results,
                },
                False,
            )

        return (
            {
                "dry_run": False,
                "applied": True,
                "all_can_merge": True,
                "total": len(results),
                "succeeded_count": succeeded_count,
                "blocked_count": 0,
                "results": results,
            },
            True,
        )
