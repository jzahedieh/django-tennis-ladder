from collections import defaultdict
import datetime
from typing import Any, Literal

from django.db import transaction
from django.db.models import Q
from pydantic import BaseModel, Field

from ladder.models import DraftRemoval, League, Player, Result

LadderPlayerLinkChoice = Literal["auto", "keep_target", "take_source"]


class LadderPlayerMergeRequest(BaseModel):
    source_player_id: int
    target_player_id: int
    user_choice: LadderPlayerLinkChoice = "auto"
    competitor_choice: LadderPlayerLinkChoice = "auto"
    allow_same_season: bool = False
    canonical_first_name: str | None = None
    canonical_last_name: str | None = None


class LadderPlayerMergeBatchRequest(BaseModel):
    merges: list[LadderPlayerMergeRequest] = Field(..., min_length=1, max_length=200)


class LadderPlayerMergeNotFoundError(Exception):
    """Raised when source or target ladder.Player does not exist."""


class LadderPlayerMergeValidationError(Exception):
    """Raised when ladder player merge parameters are invalid."""


class LadderPlayerMergeConflictError(Exception):
    """Raised when a live ladder player merge is blocked by guardrails/conflicts."""

    def __init__(self, result: dict[str, Any]):
        self.result = result
        blockers = result.get("blockers") or []
        summary = blockers[0]["message"] if blockers else "Ladder player merge blocked."
        super().__init__(summary)


def _clean_name(value: str | None) -> str:
    if not value:
        return ""
    return " ".join(str(value).split()).strip()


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


def _zero_stats() -> dict[str, Any]:
    return {
        "leagues_moved": 0,
        "leagues_deduplicated": 0,
        "results_as_player_repointed": 0,
        "results_as_opponent_repointed": 0,
        "draft_removals_repointed": 0,
        "competitor_relinked": False,
    }


def _player_snapshot(player: Player) -> dict[str, Any]:
    from competitions.models import Competitor

    comp = Competitor.objects.filter(ladder_player_id=player.id).first()
    league_rows = list(
        League.objects.filter(player_id=player.id).values_list(
            "ladder__season__start_date", flat=True
        )
    )
    seasons_active = sorted({int(d.year) for d in league_rows if d is not None})
    results_count = Result.objects.filter(player_id=player.id).count()
    display = _clean_name(f"{player.first_name} {player.last_name}")
    return {
        "id": player.id,
        "slug": player.slug or str(player.id),
        "first_name": player.first_name,
        "last_name": player.last_name,
        "display_name": display,
        "is_anonymized": bool(player.is_anonymized),
        "user_id": player.user_id,
        "merge_history": player.merge_history or "",
        "linked_competitor_id": comp.id if comp is not None else None,
        "linked_competitor_name": comp.full_display_name if comp is not None else None,
        "leagues_count": len(league_rows),
        "results_count": results_count,
        "seasons_active": seasons_active,
    }


def _assert_no_remaining_references(
    source: Player, *, ignore_competitor_conflict: bool
) -> None:
    from competitions.models import Competitor

    counts = {
        "leagues": League.objects.filter(player=source).count(),
        "results_as_player": Result.objects.filter(player=source).count(),
        "results_as_opponent": Result.objects.filter(opponent=source).count(),
        "draft_removals": DraftRemoval.objects.filter(player=source).count(),
    }
    if not ignore_competitor_conflict:
        counts["competitor"] = Competitor.objects.filter(ladder_player=source).count()
    leftover = {k: v for k, v in counts.items() if v}
    if leftover:
        raise RuntimeError(
            f"Refusing to delete ladder.Player #{source.id}; remaining references: {leftover}"
        )


def merge_ladder_players(
    req: LadderPlayerMergeRequest,
    *,
    dry_run: bool = False,
    ignore_competitor_conflict: bool = False,
) -> dict[str, Any]:
    """
    Transactionally merge `source_player_id` into `target_player_id`.

    Moves League (season/division memberships), Result (player & opponent), and
    DraftRemoval rows, preserves audit provenance in Player.merge_history, and
    hard-deletes the source Player once zero references remain.
    """
    from competitions.models import Competitor

    if req.source_player_id == req.target_player_id:
        raise LadderPlayerMergeValidationError(
            "source_player_id and target_player_id must be different."
        )

    cleaned_first: str | None = None
    cleaned_last: str | None = None
    if req.canonical_first_name is not None:
        cleaned_first = _clean_name(req.canonical_first_name)
        if not cleaned_first:
            raise LadderPlayerMergeValidationError(
                "canonical_first_name cannot be blank when provided."
            )
    if req.canonical_last_name is not None:
        cleaned_last = _clean_name(req.canonical_last_name)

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
            raise LadderPlayerMergeNotFoundError(
                f"Source ladder.Player #{req.source_player_id} not found."
            )
        if target is None:
            raise LadderPlayerMergeNotFoundError(
                f"Target ladder.Player #{req.target_player_id} not found."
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
                    "message": "Cannot merge anonymized ladder players.",
                    "overridable": False,
                    "details": {
                        "source_is_anonymized": bool(source.is_anonymized),
                        "target_is_anonymized": bool(target.is_anonymized),
                    },
                }
            )

        # 2. Direct head-to-head results between source and target (non-overridable)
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

        # 3. Conflicting results against the same third opponent in the same ladder (non-overridable)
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

        # 4. Same division / same season League overlap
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
            if not req.allow_same_season:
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
            if not req.allow_same_season:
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

        # 5. User resolution
        src_uid = source.user_id
        tgt_uid = target.user_id
        resolved_uid: int | None = None
        if src_uid is not None and tgt_uid is not None and src_uid != tgt_uid:
            if req.user_choice == "auto":
                blockers.append(
                    {
                        "code": "conflicting_users",
                        "message": (
                            f"Source ladder.Player (#{source.id}) is linked to user #{src_uid} "
                            f"and target ladder.Player (#{target.id}) is linked to user #{tgt_uid}."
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

        # 6. Linked Competitor resolution (skipped when orchestrated by merge_competitors)
        src_comp = None
        tgt_comp = None
        keep_comp = None
        detach_comp = None
        if not ignore_competitor_conflict:
            src_comp = Competitor.objects.filter(ladder_player=source).first()
            tgt_comp = Competitor.objects.filter(ladder_player=target).first()
            if src_comp is not None and tgt_comp is not None and src_comp.id != tgt_comp.id:
                if req.competitor_choice == "auto":
                    blockers.append(
                        {
                            "code": "conflicting_competitors",
                            "message": (
                                f"Source ladder.Player (#{source.id}) is linked to Competitor #{src_comp.id} "
                                f"({src_comp.full_display_name}) and target (#{target.id}) is linked to "
                                f"Competitor #{tgt_comp.id} ({tgt_comp.full_display_name})."
                            ),
                            "overridable": True,
                            "details": {
                                "source_competitor_id": src_comp.id,
                                "source_competitor_name": src_comp.full_display_name,
                                "target_competitor_id": tgt_comp.id,
                                "target_competitor_name": tgt_comp.full_display_name,
                            },
                        }
                    )
                elif req.competitor_choice == "keep_target":
                    keep_comp = tgt_comp
                    detach_comp = src_comp
                    warnings.append(
                        f"Detached source Competitor #{src_comp.id} ({src_comp.full_display_name!r}); "
                        f"kept target Competitor #{tgt_comp.id}."
                    )
                else:
                    keep_comp = src_comp
                    detach_comp = tgt_comp
                    warnings.append(
                        f"Detached target Competitor #{tgt_comp.id} ({tgt_comp.full_display_name!r}); "
                        f"took source Competitor #{src_comp.id}."
                    )
            elif src_comp is not None and tgt_comp is None:
                if req.competitor_choice == "keep_target":
                    detach_comp = src_comp
                    warnings.append(
                        f"Detached source Competitor #{src_comp.id} due to competitor_choice='keep_target'."
                    )
                else:
                    keep_comp = src_comp
            elif tgt_comp is not None and src_comp is None:
                if req.competitor_choice == "take_source":
                    detach_comp = tgt_comp
                    warnings.append(
                        f"Detached target Competitor #{tgt_comp.id} due to competitor_choice='take_source'."
                    )
                else:
                    keep_comp = tgt_comp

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
            raise LadderPlayerMergeConflictError(result)

        # --- Execution phase ---
        # 1. Update target user and optional canonical name
        target.user_id = resolved_uid
        if cleaned_first is not None:
            target.first_name = cleaned_first
        if cleaned_last is not None:
            target.last_name = cleaned_last
        target.save()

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

        # 3. Re-point Result rows (both player & opponent FKs)
        stats["results_as_player_repointed"] = Result.objects.filter(
            player=source
        ).update(player=target)
        stats["results_as_opponent_repointed"] = Result.objects.filter(
            opponent=source
        ).update(opponent=target)

        # 4. Re-point DraftRemoval rows
        stats["draft_removals_repointed"] = DraftRemoval.objects.filter(
            player=source
        ).update(player=target)

        # 5. Update linked Competitor safely (detach before attaching on OneToOneField)
        if not ignore_competitor_conflict:
            if detach_comp is not None:
                detach_comp.ladder_player = None
                detach_comp.save(update_fields=["ladder_player", "updated_at"])
            if keep_comp is not None and keep_comp.ladder_player_id != target.id:
                keep_comp.ladder_player = target
                update_fields = ["ladder_player", "updated_at"]
                if keep_comp.user_id is None and resolved_uid is not None:
                    keep_comp.user_id = resolved_uid
                    update_fields.append("user")
                keep_comp.save(update_fields=update_fields)
                stats["competitor_relinked"] = True

        # 6. Append timestamped audit entry (preserving any prior source.merge_history)
        today_str = datetime.datetime.now(datetime.timezone.utc).date().isoformat()
        src_display = source_snap["display_name"]
        src_slug = source.slug or str(source.id)
        audit_line = (
            f"{today_str}: Merged ladder.Player #{source.id} ({src_display!r}, "
            f"slug={src_slug}) into #{target.id} "
            f"(leagues_moved={stats['leagues_moved']}, "
            f"leagues_deduplicated={stats['leagues_deduplicated']}, "
            f"results_player={stats['results_as_player_repointed']}, "
            f"results_opponent={stats['results_as_opponent_repointed']}, "
            f"draft_removals={stats['draft_removals_repointed']})"
        )
        history = _merge_distinct_text(target.merge_history, source.merge_history)
        target.merge_history = _merge_distinct_text(history, audit_line)
        target.save(update_fields=["merge_history"])

        # 7. Hard-delete source only after verifying zero remaining references
        _assert_no_remaining_references(
            source, ignore_competitor_conflict=ignore_competitor_conflict
        )
        source.delete()

        # 8. Snapshot target_after and roll back cleanly on dry_run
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
    item: LadderPlayerMergeRequest,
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


def merge_ladder_players_batch(
    req: LadderPlayerMergeBatchRequest, *, dry_run: bool = False
) -> tuple[dict[str, Any], bool]:
    """
    Execute a sequence of ladder.Player merges cumulatively inside an outer
    transaction with per-item savepoints.
    """
    results: list[dict[str, Any]] = []
    with transaction.atomic():
        for item in req.merges:
            try:
                with transaction.atomic():
                    res = merge_ladder_players(item, dry_run=False)
                results.append(res)
            except LadderPlayerMergeConflictError as exc:
                results.append(exc.result)
            except LadderPlayerMergeNotFoundError as exc:
                results.append(
                    _blocked_error_item(
                        code="not_found",
                        message=str(exc),
                        item=item,
                        dry_run=dry_run,
                    )
                )
            except LadderPlayerMergeValidationError as exc:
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
