from collections import defaultdict
import datetime
from typing import Any, Literal

from django.db import transaction
from django.db.models import Q
from pydantic import BaseModel, Field

from competitions.models import (
    CompetitionEdition,
    Competitor,
    CompetitorAlias,
    Draw,
    DrawEntrant,
    DrawEntrantMember,
    EditionRating,
    TournamentMatch,
    UnresolvedIdentity,
)
from competitions.normalization import clean_display_name, normalize_name
from competitions.services.brookside_2026_tables import TBC_GRADE
from competitions.services.handicap_engine import (
    normalize_historical_grade,
    suggest_doubles_grade,
)
from ladder.models import Player as LadderPlayer
from ladder.services.player_merge import (
    LadderPlayerMergeRequest,
    merge_ladder_players,
)

MergeLinkChoice = Literal["auto", "keep_target", "take_source"]
MergeLadderPlayerChoice = Literal[
    "auto", "keep_target", "take_source", "merge_into_target", "merge_into_source"
]
MergeRatingConflictStrategy = Literal["block", "keep_target", "take_source"]


class CompetitorMergeRequest(BaseModel):
    source_competitor_id: int
    target_competitor_id: int
    ladder_player_choice: MergeLadderPlayerChoice = "auto"
    user_choice: MergeLinkChoice = "auto"
    rating_conflict_strategy: MergeRatingConflictStrategy = "block"
    allow_same_draw: bool = False
    allow_same_ladder_season: bool = False
    preserve_source_name_as_alias: bool = True
    canonical_first_name: str | None = None
    canonical_last_name: str | None = None


class CompetitorMergeBatchRequest(BaseModel):
    merges: list[CompetitorMergeRequest] = Field(..., min_length=1, max_length=200)


class CompetitorMergeNotFoundError(Exception):
    """Raised when source or target Competitor does not exist."""


class CompetitorMergeValidationError(Exception):
    """Raised when merge request parameters are invalid."""


class CompetitorMergeConflictError(Exception):
    """Raised when a live merge is blocked by guardrails/conflicts."""

    def __init__(self, result: dict[str, Any]):
        self.result = result
        blockers = result.get("blockers") or []
        summary = blockers[0]["message"] if blockers else "Competitor merge blocked."
        super().__init__(summary)


def _zero_stats() -> dict[str, int]:
    return {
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
        "ladder_players_merged": 0,
        "ladder_leagues_moved": 0,
        "ladder_leagues_deduplicated": 0,
        "ladder_results_repointed": 0,
        "ladder_draft_removals_repointed": 0,
    }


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


def _load_ladder_player(lp_id: int | None) -> LadderPlayer | None:
    if lp_id is None:
        return None
    return LadderPlayer.objects.filter(pk=lp_id).first()


def _serialize_aliases(comp_id: int) -> list[dict[str, Any]]:
    return [
        {
            "id": a.id,
            "raw_name": a.raw_name,
            "normalized_name": a.normalized_name,
            "source": a.source,
            "external_id": a.external_id,
        }
        for a in CompetitorAlias.objects.filter(competitor_id=comp_id).order_by(
            "normalized_name", "source", "id"
        )
    ]


def _competitor_snapshot(
    comp: Competitor,
    ladder_player: LadderPlayer | None,
) -> dict[str, Any]:
    lp_name = None
    if ladder_player is not None:
        lp_name = (
            f"{ladder_player.first_name} {ladder_player.last_name}".strip()
            or f"Player #{ladder_player.id}"
        )
    return {
        "id": comp.id,
        "slug": comp.slug or str(comp.id),
        "first_name": comp.first_name,
        "last_name": comp.last_name,
        "display_name": comp.full_display_name,
        "is_anonymized": bool(comp.is_anonymized),
        "gender": comp.gender or "",
        "club_team_tier": comp.club_team_tier,
        "coach_notes": comp.coach_notes or "",
        "merge_history": comp.merge_history or "",
        "ladder_player_id": comp.ladder_player_id,
        "ladder_player_name": lp_name,
        "user_id": comp.user_id,
        "aliases": _serialize_aliases(comp.id),
    }


def _rating_plan_entry(
    *,
    action: str,
    source_rating: EditionRating,
    target_rating: EditionRating | None,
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
    source_rating: EditionRating,
    target_rating: EditionRating | None,
    edition_id: int,
    category: str,
    partner_competitor_id: int | None,
    strategy: MergeRatingConflictStrategy,
    new_mixed_pair: tuple[int, int] | None,
    blockers: list[dict[str, Any]],
    warnings: list[str],
    plans: list[dict[str, Any]],
) -> None:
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
        f" (partner #{partner_competitor_id})"
        if partner_competitor_id is not None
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
                    "partner_competitor_id": partner_competitor_id,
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
    target: Competitor,
    hydrate_edition_ids: set[int],
    concrete_rating_changed_editions: set[int],
) -> int:
    """
    Refresh DrawEntrant.effective_grade for entrants containing `target` in affected
    handicap editions WITHOUT ever downgrading a concrete historic grade to TBC.
    Clears handicap_snapshot_json only on unplayed matches whose entrant grade changed.
    """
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
                if r.competitor_a_id and r.competitor_b_id:
                    pair = (
                        min(r.competitor_a_id, r.competitor_b_id),
                        max(r.competitor_a_id, r.competitor_b_id),
                    )
                    mixed_grades[pair] = norm
            elif r.competitor_id:
                single_grades[(r.category, r.competitor_id)] = norm

        entrants = (
            DrawEntrant.objects.filter(
                draw__edition=edition,
                is_bye=False,
                members__competitor=target,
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
            cids = [
                m.competitor_id
                for m in sorted(members_list, key=lambda x: x.slot)
                if m.competitor_id is not None
            ]
            if draw.gender_category == Draw.GenderCategory.MIXED:
                if len(cids) == 2:
                    pair = (min(cids[0], cids[1]), max(cids[0], cids[1]))
                    new_grade = mixed_grades.get(pair, TBC_GRADE)
                else:
                    new_grade = TBC_GRADE
            elif draw.is_doubles:
                if len(cids) == 2:
                    g1 = single_grades.get((draw.gender_category, cids[0]), TBC_GRADE)
                    g2 = single_grades.get((draw.gender_category, cids[1]), TBC_GRADE)
                    new_grade = suggest_doubles_grade(g1, g2, edition.handicap_ruleset)
                else:
                    new_grade = TBC_GRADE
            else:
                new_grade = (
                    single_grades.get((draw.gender_category, cids[0]), TBC_GRADE)
                    if cids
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


def _assert_no_remaining_references(source: Competitor) -> None:
    counts = {
        "entrant_memberships": DrawEntrantMember.objects.filter(competitor=source).count(),
        "edition_ratings": EditionRating.objects.filter(competitor=source).count(),
        "mixed_ratings_as_a": EditionRating.objects.filter(competitor_a=source).count(),
        "mixed_ratings_as_b": EditionRating.objects.filter(competitor_b=source).count(),
        "aliases": CompetitorAlias.objects.filter(competitor=source).count(),
        "resolved_identities": UnresolvedIdentity.objects.filter(
            resolved_competitor=source
        ).count(),
    }
    leftover = {k: v for k, v in counts.items() if v}
    if leftover:
        raise RuntimeError(
            f"Refusing to delete Competitor #{source.id}; remaining references: {leftover}"
        )


def merge_competitors(
    req: CompetitorMergeRequest, *, dry_run: bool = False
) -> dict[str, Any]:
    """
    Transactionally merge `source_competitor_id` into `target_competitor_id`.

    When dry_run=True, executes all validation and mutation steps inside a
    transaction and rolls back so the database is untouched while returning the
    full preview, blockers, warnings, and stats.
    """
    if req.source_competitor_id == req.target_competitor_id:
        raise CompetitorMergeValidationError(
            "source_competitor_id and target_competitor_id must be different."
        )

    cleaned_canonical_first: str | None = None
    cleaned_canonical_last: str | None = None
    if req.canonical_first_name is not None:
        cleaned_canonical_first = clean_display_name(req.canonical_first_name)
        if not cleaned_canonical_first:
            raise CompetitorMergeValidationError(
                "canonical_first_name cannot be blank when provided."
            )
    if req.canonical_last_name is not None:
        cleaned_canonical_last = clean_display_name(req.canonical_last_name)

    with transaction.atomic():
        # Lock only Competitor rows without nullable select_related so MySQL 8.4
        # InnoDB and SQLite both handle SELECT ... FOR UPDATE safely.
        locked = list(
            Competitor.objects.select_for_update()
            .filter(pk__in=[req.source_competitor_id, req.target_competitor_id])
            .order_by("pk")
        )
        by_id = {c.id: c for c in locked}
        source = by_id.get(req.source_competitor_id)
        target = by_id.get(req.target_competitor_id)
        if source is None:
            raise CompetitorMergeNotFoundError(
                f"Source competitor #{req.source_competitor_id} not found."
            )
        if target is None:
            raise CompetitorMergeNotFoundError(
                f"Target competitor #{req.target_competitor_id} not found."
            )

        src_lp = _load_ladder_player(source.ladder_player_id)
        tgt_lp = _load_ladder_player(target.ladder_player_id)

        source_snap = _competitor_snapshot(source, src_lp)
        target_before_snap = _competitor_snapshot(target, tgt_lp)

        blockers: list[dict[str, Any]] = []
        warnings: list[str] = []

        # 1. Anonymization guardrail
        if source.is_anonymized or target.is_anonymized:
            blockers.append(
                {
                    "code": "anonymized_competitor",
                    "message": "Cannot merge anonymized competitors.",
                    "overridable": False,
                    "details": {
                        "source_is_anonymized": bool(source.is_anonymized),
                        "target_is_anonymized": bool(target.is_anonymized),
                    },
                }
            )

        # 2. Entrant memberships & same-draw guardrails
        source_members = list(
            DrawEntrantMember.objects.filter(competitor=source).select_related(
                "entrant__draw__edition__competition"
            )
        )
        target_members = list(
            DrawEntrantMember.objects.filter(competitor=target).select_related(
                "entrant__draw__edition__competition"
            )
        )

        src_by_entrant: dict[int, DrawEntrantMember] = {
            m.entrant_id: m for m in source_members
        }
        tgt_by_entrant: dict[int, DrawEntrantMember] = {
            m.entrant_id: m for m in target_members
        }
        shared_entrant_ids = sorted(set(src_by_entrant) & set(tgt_by_entrant))
        for ent_id in shared_entrant_ids:
            ent = src_by_entrant[ent_id].entrant
            draw = ent.draw
            ed = draw.edition
            blockers.append(
                {
                    "code": "same_doubles_entrant",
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

        src_by_draw: dict[int, list[DrawEntrantMember]] = defaultdict(list)
        for m in source_members:
            if m.entrant_id not in shared_entrant_ids:
                src_by_draw[m.entrant.draw_id].append(m)
        tgt_by_draw: dict[int, list[DrawEntrantMember]] = defaultdict(list)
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
            if not req.allow_same_draw:
                blockers.append(
                    {
                        "code": "same_draw",
                        "message": (
                            f"Both competitors appear in {ed.competition.slug} {ed.year} {draw.name}"
                            f"{' and played each other' if played_each_other else ''}."
                        ),
                        "overridable": True,
                        "details": {
                            "draw_id": draw.id,
                            "edition_year": ed.year,
                            "competition_slug": ed.competition.slug,
                            "draw_name": draw.name,
                            "source_entrant_ids": sorted(set(s_ent_ids)),
                            "target_entrant_ids": sorted(set(t_ent_ids)),
                            "played_each_other": played_each_other,
                        },
                    }
                )
            else:
                warnings.append(
                    f"Overrode same_draw in {ed.competition.slug} {ed.year} {draw.name} "
                    f"(played_each_other={played_each_other})."
                )

        # 3. Edition ratings & mixed pair guardrails
        source_ratings = list(
            EditionRating.objects.filter(
                Q(competitor=source) | Q(competitor_a=source) | Q(competitor_b=source)
            )
            .select_related("edition__competition")
            .order_by("id")
        )
        target_ratings = list(
            EditionRating.objects.filter(
                Q(competitor=target) | Q(competitor_a=target) | Q(competitor_b=target)
            )
            .select_related("edition__competition")
            .order_by("id")
        )

        tgt_single_by_key: dict[tuple[int, str], EditionRating] = {}
        tgt_mixed_by_key: dict[tuple[int, int, int], EditionRating] = {}
        for r in target_ratings:
            if r.category == EditionRating.Category.MIXED:
                if r.competitor_a_id is not None and r.competitor_b_id is not None:
                    low_id = min(r.competitor_a_id, r.competitor_b_id)
                    high_id = max(r.competitor_a_id, r.competitor_b_id)
                    tgt_mixed_by_key[(r.edition_id, low_id, high_id)] = r
            else:
                tgt_single_by_key[(r.edition_id, r.category)] = r

        rating_plans: list[dict[str, Any]] = []
        for r in source_ratings:
            if r.category == EditionRating.Category.MIXED:
                partner_id = (
                    r.competitor_b_id
                    if r.competitor_a_id == source.id
                    else r.competitor_a_id
                )
                if partner_id == target.id:
                    ed = r.edition
                    blockers.append(
                        {
                            "code": "same_mixed_rating_pair",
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
                    partner_competitor_id=partner_id,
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
                    partner_competitor_id=None,
                    strategy=req.rating_conflict_strategy,
                    new_mixed_pair=None,
                    blockers=blockers,
                    warnings=warnings,
                    plans=rating_plans,
                )

        # 4. ladder_player resolution
        final_lp: LadderPlayer | None = None
        lp_merge_pair: tuple[LadderPlayer, LadderPlayer] | None = None
        lp_expected_user_id: int | None = None
        lp_flagged_anonymized = False
        if src_lp is not None and tgt_lp is not None and src_lp.id != tgt_lp.id:
            if req.ladder_player_choice in {"merge_into_target", "merge_into_source"}:
                if req.ladder_player_choice == "merge_into_target":
                    lp_merge_src, lp_merge_tgt = src_lp, tgt_lp
                else:
                    lp_merge_src, lp_merge_tgt = tgt_lp, src_lp
                lp_merge_pair = (lp_merge_src, lp_merge_tgt)
                final_lp = lp_merge_tgt
                # Run preflight inside a savepoint so dry_run rollback stays strictly scoped.
                with transaction.atomic():
                    lp_preview = merge_ladder_players(
                        LadderPlayerMergeRequest(
                            source_player_id=lp_merge_src.id,
                            target_player_id=lp_merge_tgt.id,
                            user_choice=req.user_choice,
                            competitor_choice="auto",
                            allow_same_season=req.allow_same_ladder_season,
                        ),
                        dry_run=True,
                        ignore_competitor_conflict=True,
                    )
                if not lp_preview["can_merge"]:
                    for bl in lp_preview["blockers"]:
                        if bl["code"] == "anonymized_player":
                            lp_flagged_anonymized = True
                        blockers.append(bl)
                else:
                    lp_expected_user_id = (
                        lp_preview["target_after"]["user_id"]
                        if lp_preview["target_after"] is not None
                        else final_lp.user_id
                    )
            elif req.ladder_player_choice == "auto":
                blockers.append(
                    {
                        "code": "conflicting_ladder_players",
                        "message": (
                            f"Source (#{source.id}) is linked to ladder.Player #{src_lp.id} and "
                            f"target (#{target.id}) is linked to ladder.Player #{tgt_lp.id}."
                        ),
                        "overridable": True,
                        "details": {
                            "source_ladder_player_id": src_lp.id,
                            "source_ladder_player_name": (
                                f"{src_lp.first_name} {src_lp.last_name}".strip()
                            ),
                            "source_ladder_player_user_id": src_lp.user_id,
                            "target_ladder_player_id": tgt_lp.id,
                            "target_ladder_player_name": (
                                f"{tgt_lp.first_name} {tgt_lp.last_name}".strip()
                            ),
                            "target_ladder_player_user_id": tgt_lp.user_id,
                        },
                    }
                )
            elif req.ladder_player_choice == "keep_target":
                final_lp = tgt_lp
                src_lp_label = f"{src_lp.first_name} {src_lp.last_name}".strip()
                warnings.append(
                    f"Detached source ladder.Player #{src_lp.id} "
                    f"({src_lp_label!r}); kept target #{tgt_lp.id}."
                )
            else:
                final_lp = src_lp
                tgt_lp_label = f"{tgt_lp.first_name} {tgt_lp.last_name}".strip()
                warnings.append(
                    f"Detached target ladder.Player #{tgt_lp.id} "
                    f"({tgt_lp_label!r}); took source #{src_lp.id}."
                )
        elif src_lp is not None and tgt_lp is None:
            if req.ladder_player_choice == "keep_target":
                final_lp = None
                warnings.append(
                    f"Detached source ladder.Player #{src_lp.id} due to ladder_player_choice='keep_target'."
                )
            else:
                final_lp = src_lp
        elif tgt_lp is not None and src_lp is None:
            if req.ladder_player_choice == "take_source":
                final_lp = None
                warnings.append(
                    f"Detached target ladder.Player #{tgt_lp.id} due to ladder_player_choice='take_source'."
                )
            else:
                final_lp = tgt_lp
        else:
            final_lp = tgt_lp

        if lp_expected_user_id is None and final_lp is not None:
            lp_expected_user_id = final_lp.user_id

        if (
            final_lp is not None
            and final_lp.is_anonymized
            and not lp_flagged_anonymized
        ):
            blockers.append(
                {
                    "code": "anonymized_ladder_player",
                    "message": (
                        f"Retained ladder.Player #{final_lp.id} is anonymized and cannot be linked."
                    ),
                    "overridable": False,
                    "details": {"ladder_player_id": final_lp.id},
                }
            )

        # 5. user resolution
        src_uid = source.user_id
        tgt_uid = target.user_id
        resolved_uid: int | None = None
        if src_uid is not None and tgt_uid is not None and src_uid != tgt_uid:
            if req.user_choice == "auto":
                if not any(b["code"] == "conflicting_users" for b in blockers):
                    blockers.append(
                        {
                            "code": "conflicting_users",
                            "message": (
                                f"Source (#{source.id}) is linked to user #{src_uid} and "
                                f"target (#{target.id}) is linked to user #{tgt_uid}."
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

        if final_lp is not None and lp_expected_user_id is not None:
            if resolved_uid is None and req.user_choice == "auto":
                resolved_uid = lp_expected_user_id
            elif resolved_uid is not None and resolved_uid != lp_expected_user_id:
                if req.user_choice == "auto":
                    blockers.append(
                        {
                            "code": "user_ladder_player_mismatch",
                            "message": (
                                f"Resolved user #{resolved_uid} does not match retained "
                                f"ladder.Player #{final_lp.id}'s user #{lp_expected_user_id}."
                            ),
                            "overridable": True,
                            "details": {
                                "resolved_user_id": resolved_uid,
                                "ladder_player_id": final_lp.id,
                                "ladder_player_user_id": lp_expected_user_id,
                            },
                        }
                    )
                else:
                    warnings.append(
                        f"Resolved user #{resolved_uid} differs from retained "
                        f"ladder.Player #{final_lp.id}'s user #{lp_expected_user_id}."
                    )

        # 6. Soft metadata warnings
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
            raise CompetitorMergeConflictError(result)

        # --- Execution phase ---
        # 1. Swap/merge ladder_player safely (clear source BEFORE assigning/merging to avoid OneToOne violation)
        if lp_merge_pair is not None:
            lp_merge_src, lp_merge_tgt = lp_merge_pair
            if source.ladder_player_id is not None:
                source.ladder_player = None
                source.save(update_fields=["ladder_player", "updated_at"])
            if lp_merge_tgt.id == src_lp.id and target.ladder_player_id is not None:
                target.ladder_player = None
                target.save(update_fields=["ladder_player", "updated_at"])
            lp_live = merge_ladder_players(
                LadderPlayerMergeRequest(
                    source_player_id=lp_merge_src.id,
                    target_player_id=lp_merge_tgt.id,
                    user_choice=req.user_choice,
                    competitor_choice="auto",
                    allow_same_season=req.allow_same_ladder_season,
                ),
                dry_run=False,
                ignore_competitor_conflict=True,
            )
            final_lp = _load_ladder_player(lp_merge_tgt.id)
            stats["ladder_players_merged"] = 1
            stats["ladder_leagues_moved"] = lp_live["stats"]["leagues_moved"]
            stats["ladder_leagues_deduplicated"] = lp_live["stats"][
                "leagues_deduplicated"
            ]
            stats["ladder_results_repointed"] = (
                lp_live["stats"]["results_as_player_repointed"]
                + lp_live["stats"]["results_as_opponent_repointed"]
            )
            stats["ladder_draft_removals_repointed"] = lp_live["stats"][
                "draft_removals_repointed"
            ]
            warnings.extend(lp_live["warnings"])
        elif source.ladder_player_id is not None and (
            final_lp is None or final_lp.id == source.ladder_player_id
        ):
            source.ladder_player = None
            source.save(update_fields=["ladder_player", "updated_at"])

        target.ladder_player = final_lp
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

        # Apply optional canonical name override while preserving prior target display name as alias
        prev_target_display = clean_display_name(
            f"{target.first_name} {target.last_name}"
        )
        prev_target_norm = normalize_name(prev_target_display)
        if cleaned_canonical_first is not None:
            target.first_name = cleaned_canonical_first
        if cleaned_canonical_last is not None:
            target.last_name = cleaned_canonical_last
        new_target_norm = normalize_name(f"{target.first_name} {target.last_name}")
        if (
            prev_target_norm
            and prev_target_norm != new_target_norm
            and not CompetitorAlias.objects.filter(
                competitor=target, normalized_name=prev_target_norm
            ).exists()
        ):
            CompetitorAlias.objects.create(
                competitor=target,
                raw_name=prev_target_display[:150],
                normalized_name=prev_target_norm[:150],
                source=CompetitorAlias.Source.MANUAL,
            )
            stats["aliases_created"] += 1

        # Save target links/metadata before moving dependent rows
        target.save()

        # 2. Re-point DrawEntrantMember rows & recompute pair_key on affected entrants
        affected_entrant_ids = {m.entrant_id for m in source_members}
        affected_edition_ids = {m.entrant.draw.edition_id for m in source_members}
        if affected_entrant_ids:
            stats["entrant_members_repointed"] = DrawEntrantMember.objects.filter(
                competitor=source
            ).update(competitor=target)
            for entrant in DrawEntrant.objects.filter(
                id__in=affected_entrant_ids
            ).prefetch_related("members"):
                old_key = entrant.pair_key
                new_key = entrant.recompute_pair_key(save=True)
                if new_key != old_key:
                    stats["entrants_pair_keys_updated"] += 1

        # 3. Apply EditionRating moves / dedupes / updates
        hydrate_edition_ids: set[int] = set(affected_edition_ids)
        concrete_rating_changed_editions: set[int] = set()
        for plan in rating_plans:
            action = plan["action"]
            s_r: EditionRating = plan["source_rating"]
            t_r: EditionRating | None = plan["target_rating"]
            ed_id: int = plan["edition_id"]
            new_mixed_pair: tuple[int, int] | None = plan["new_mixed_pair"]

            if action == "move":
                if s_r.category == EditionRating.Category.MIXED and new_mixed_pair:
                    s_r.competitor_a_id, s_r.competitor_b_id = new_mixed_pair
                else:
                    s_r.competitor = target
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

        # 4. Move/deduplicate CompetitorAlias rows + preserve source display name
        target_aliases_by_key: dict[tuple[str, str], list[CompetitorAlias]] = defaultdict(
            list
        )
        for ta in CompetitorAlias.objects.filter(competitor=target).order_by("id"):
            target_aliases_by_key[(ta.normalized_name, ta.source)].append(ta)

        for sa in list(CompetitorAlias.objects.filter(competitor=source).order_by("id")):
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

            sa.competitor = target
            sa.save(update_fields=["competitor"])
            target_aliases_by_key[key].append(sa)
            stats["aliases_moved"] += 1

        src_clean = clean_display_name(f"{source.first_name} {source.last_name}")
        src_norm = normalize_name(src_clean)
        if (
            req.preserve_source_name_as_alias
            and src_norm
            and src_norm != target.normalized_full_name
            and not CompetitorAlias.objects.filter(
                competitor=target, normalized_name=src_norm
            ).exists()
        ):
            CompetitorAlias.objects.create(
                competitor=target,
                raw_name=src_clean[:150],
                normalized_name=src_norm[:150],
                source=CompetitorAlias.Source.MANUAL,
            )
            stats["aliases_created"] += 1

        # 5. Re-point UnresolvedIdentity audit links
        stats["unresolved_identities_repointed"] = UnresolvedIdentity.objects.filter(
            resolved_competitor=source
        ).update(resolved_competitor=target)

        # 6. Append timestamped audit entry (preserving any prior source.merge_history)
        today_str = datetime.datetime.now(datetime.timezone.utc).date().isoformat()
        source_display_name = source_snap["display_name"]
        source_slug = source.slug or str(source.id)
        audit_line = (
            f"{today_str}: Merged Competitor #{source.id} ({source_display_name!r}, "
            f"slug={source_slug}) into #{target.id} "
            f"(members={stats['entrant_members_repointed']}, "
            f"ratings_moved={stats['ratings_moved']}, "
            f"ratings_merged={stats['ratings_merged']}, "
            f"aliases_moved={stats['aliases_moved']}, "
            f"aliases_created={stats['aliases_created']})"
        )
        history = _merge_distinct_text(target.merge_history, source.merge_history)
        target.merge_history = _merge_distinct_text(history, audit_line)
        target.save(update_fields=["merge_history", "updated_at"])

        # 7. Hard-delete source only after verifying zero remaining references
        _assert_no_remaining_references(source)
        source.delete()

        # 8. Snapshot target_after and roll back cleanly on dry_run
        target.refresh_from_db()
        target_after_lp = _load_ladder_player(target.ladder_player_id)
        target_after_snap = _competitor_snapshot(target, target_after_lp)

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
    item: CompetitorMergeRequest,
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
                    "source_competitor_id": item.source_competitor_id,
                    "target_competitor_id": item.target_competitor_id,
                },
            }
        ],
        "warnings": [],
        "stats": _zero_stats(),
    }


def merge_competitors_batch(
    req: CompetitorMergeBatchRequest, *, dry_run: bool = False
) -> tuple[dict[str, Any], bool]:
    """
    Execute a sequence of merges cumulatively inside an outer transaction with
    per-item savepoints.

    - dry_run=True: validates every item cumulatively (without aborting on first
      error), rolls back the outer transaction, and returns (payload, True).
    - dry_run=False: commits atomically if all items succeed (payload, True);
      otherwise rolls back ALL items and returns (payload, False).
    """
    results: list[dict[str, Any]] = []
    with transaction.atomic():
        for item in req.merges:
            try:
                with transaction.atomic():
                    res = merge_competitors(item, dry_run=False)
                results.append(res)
            except CompetitorMergeConflictError as exc:
                results.append(exc.result)
            except CompetitorMergeNotFoundError as exc:
                results.append(
                    _blocked_error_item(
                        code="not_found",
                        message=str(exc),
                        item=item,
                        dry_run=dry_run,
                    )
                )
            except CompetitorMergeValidationError as exc:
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
