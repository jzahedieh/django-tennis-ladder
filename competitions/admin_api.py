from collections import defaultdict

from django.db import transaction
from django.db.models import Count, Q, Value
from django.db.models.functions import Concat
from django.shortcuts import get_object_or_404
from ninja import Router
from ninja.errors import HttpError

from competitions.models import (
    Competitor,
    CompetitorAlias,
    DrawEntrantMember,
    EditionRating,
    UnresolvedIdentity,
)
from competitions.normalization import clean_display_name, normalize_name
from competitions.permissions import ADMIN_IMPORT_AUTH
from competitions.schemas import (
    AdminCompetitorDetailOut,
    AdminCompetitorMergeBatchIn,
    AdminCompetitorMergeBatchOut,
    AdminCompetitorMergeIn,
    AdminCompetitorMergeOut,
    AdminCompetitorsListOut,
    AdminCompetitorUpdateIn,
    AdminLadderPlayerDetailOut,
    AdminLadderPlayerMergeBatchIn,
    AdminLadderPlayerMergeBatchOut,
    AdminLadderPlayerMergeIn,
    AdminLadderPlayerMergeOut,
    AdminLadderPlayersListOut,
    AdminLadderPlayerUpdateIn,
    AdminUnresolvedIdentitiesListOut,
)
from competitions.services.competitor_merge import (
    CompetitorMergeBatchRequest,
    CompetitorMergeConflictError,
    CompetitorMergeNotFoundError,
    CompetitorMergeRequest,
    CompetitorMergeValidationError,
    merge_competitors,
    merge_competitors_batch,
)
from ladder.models import DraftRemoval, League, Player as LadderPlayer, Result
from ladder.services.player_merge import (
    LadderPlayerMergeBatchRequest,
    LadderPlayerMergeConflictError,
    LadderPlayerMergeNotFoundError,
    LadderPlayerMergeRequest,
    LadderPlayerMergeValidationError,
    merge_ladder_players,
    merge_ladder_players_batch,
)

admin_router = Router(auth=ADMIN_IMPORT_AUTH)


def _hydrate_competitor_summaries(
    competitors: list[Competitor],
    *,
    include_details: bool = False,
) -> list[dict]:
    if not competitors:
        return []

    comp_ids = [c.id for c in competitors]

    # 1. Bulk-load aliases
    aliases_by_comp: dict[int, list[dict]] = defaultdict(list)
    for alias in CompetitorAlias.objects.filter(competitor_id__in=comp_ids).order_by(
        "normalized_name", "source", "id"
    ):
        aliases_by_comp[alias.competitor_id].append(
            {
                "id": alias.id,
                "raw_name": alias.raw_name,
                "normalized_name": alias.normalized_name,
                "source": alias.source,
                "external_id": alias.external_id,
            }
        )

    # 2. Bulk-load draw entrant memberships + partner names in 2 queries
    memberships = list(
        DrawEntrantMember.objects.filter(competitor_id__in=comp_ids)
        .select_related("entrant__draw__edition__competition")
        .order_by("entrant__draw__edition__year", "entrant__draw__name", "entrant_id")
    )
    entrant_ids = list({m.entrant_id for m in memberships})
    co_members_by_entrant: dict[int, list[tuple[int | None, str]]] = defaultdict(list)
    if entrant_ids:
        for row in DrawEntrantMember.objects.filter(
            entrant_id__in=entrant_ids
        ).values_list(
            "entrant_id",
            "competitor_id",
            "competitor__first_name",
            "competitor__last_name",
            "raw_name",
        ):
            ent_id, cid, c_first, c_last, raw_name = row
            if cid is not None:
                p_name = f"{c_first or ''} {c_last or ''}".strip() or raw_name or ""
            else:
                p_name = (raw_name or "").strip()
            co_members_by_entrant[ent_id].append((cid, p_name))

    draw_ids_by_comp: dict[int, set[int]] = defaultdict(set)
    years_by_comp: dict[int, set[int]] = defaultdict(set)
    comps_by_comp: dict[int, set[str]] = defaultdict(set)
    cats_by_comp: dict[int, set[str]] = defaultdict(set)
    partners_by_comp: dict[int, set[str]] = defaultdict(set)
    appearances_by_comp: dict[int, list[dict]] = defaultdict(list)

    for m in memberships:
        cid = m.competitor_id
        if cid is None:
            continue
        ent = m.entrant
        draw = ent.draw
        ed = draw.edition
        comp_slug = ed.competition.slug

        draw_ids_by_comp[cid].add(draw.id)
        years_by_comp[cid].add(ed.year)
        comps_by_comp[cid].add(comp_slug)
        if draw.gender_category:
            cats_by_comp[cid].add(draw.gender_category)

        partner_cid = None
        partner_name = None
        if draw.is_doubles:
            for co_cid, co_name in co_members_by_entrant.get(ent.id, []):
                if co_cid != cid:
                    partner_cid = co_cid
                    partner_name = co_name or None
                    if co_name:
                        partners_by_comp[cid].add(co_name)
                    break

        if include_details:
            appearances_by_comp[cid].append(
                {
                    "draw_id": draw.id,
                    "edition_year": ed.year,
                    "competition_slug": comp_slug,
                    "draw_slug": draw.slug,
                    "draw_name": draw.name,
                    "gender_category": draw.gender_category,
                    "is_doubles": bool(draw.is_doubles),
                    "is_plate": bool(draw.is_plate),
                    "entrant_id": ent.id,
                    "raw_label": ent.raw_label or "",
                    "member_raw_name": m.raw_name or "",
                    "effective_grade": ent.effective_grade or "",
                    "partner_competitor_id": partner_cid,
                    "partner_name": partner_name,
                }
            )

    # 3. Bulk-load ratings referencing any page competitor
    rating_ids_by_comp: dict[int, set[int]] = defaultdict(set)
    ratings_by_comp: dict[int, list[dict]] = defaultdict(list)
    comp_id_set = set(comp_ids)
    ratings_qs = (
        EditionRating.objects.filter(
            Q(competitor_id__in=comp_ids)
            | Q(competitor_a_id__in=comp_ids)
            | Q(competitor_b_id__in=comp_ids)
        )
        .select_related(
            "edition__competition",
            "competitor_a",
            "competitor_b",
        )
        .order_by("-edition__year", "edition__competition__slug", "category", "id")
    )
    for r in ratings_qs:
        ed = r.edition
        comp_slug = ed.competition.slug
        if r.category == EditionRating.Category.MIXED:
            pairs = []
            if r.competitor_a_id in comp_id_set:
                p_obj = r.competitor_b
                pairs.append(
                    (
                        r.competitor_a_id,
                        r.competitor_b_id,
                        p_obj.full_display_name if p_obj else None,
                    )
                )
            if (
                r.competitor_b_id in comp_id_set
                and r.competitor_b_id != r.competitor_a_id
            ):
                p_obj = r.competitor_a
                pairs.append(
                    (
                        r.competitor_b_id,
                        r.competitor_a_id,
                        p_obj.full_display_name if p_obj else None,
                    )
                )
            for owner_id, p_cid, p_name in pairs:
                rating_ids_by_comp[owner_id].add(r.id)
                years_by_comp[owner_id].add(ed.year)
                comps_by_comp[owner_id].add(comp_slug)
                cats_by_comp[owner_id].add(r.category)
                if p_name:
                    partners_by_comp[owner_id].add(p_name)
                if include_details:
                    ratings_by_comp[owner_id].append(
                        {
                            "id": r.id,
                            "edition_year": ed.year,
                            "competition_slug": comp_slug,
                            "category": r.category,
                            "grade": r.grade,
                            "partner_competitor_id": p_cid,
                            "partner_name": p_name,
                            "notes": r.notes or "",
                        }
                    )
        elif r.competitor_id in comp_id_set:
            owner_id = r.competitor_id
            rating_ids_by_comp[owner_id].add(r.id)
            years_by_comp[owner_id].add(ed.year)
            comps_by_comp[owner_id].add(comp_slug)
            cats_by_comp[owner_id].add(r.category)
            if include_details:
                ratings_by_comp[owner_id].append(
                    {
                        "id": r.id,
                        "edition_year": ed.year,
                        "competition_slug": comp_slug,
                        "category": r.category,
                        "grade": r.grade,
                        "partner_competitor_id": None,
                        "partner_name": None,
                        "notes": r.notes or "",
                    }
                )

    resolved_counts: dict[int, int] = defaultdict(int)
    if include_details:
        for cid in UnresolvedIdentity.objects.filter(
            resolved_competitor_id__in=comp_ids
        ).values_list("resolved_competitor_id", flat=True):
            resolved_counts[cid] += 1

    items: list[dict] = []
    for c in competitors:
        lp = c.ladder_player
        lp_name = (
            f"{lp.first_name} {lp.last_name}".strip()
            if lp is not None
            else None
        )
        entry = {
            "id": c.id,
            "slug": c.slug or str(c.id),
            "first_name": c.first_name,
            "last_name": c.last_name,
            "display_name": c.full_display_name,
            "normalized_name": c.normalized_full_name,
            "is_anonymized": bool(c.is_anonymized),
            "gender": c.gender or "",
            "club_team_tier": c.club_team_tier,
            "coach_notes": c.coach_notes or "",
            "merge_history": c.merge_history or "",
            "ladder_player_id": c.ladder_player_id,
            "ladder_player_name": lp_name,
            "ladder_player_slug": (lp.slug or str(lp.id)) if lp is not None else None,
            "ladder_player_user_id": lp.user_id if lp is not None else None,
            "user_id": c.user_id,
            "aliases": aliases_by_comp.get(c.id, []),
            "draws_count": len(draw_ids_by_comp.get(c.id, set())),
            "ratings_count": len(rating_ids_by_comp.get(c.id, set())),
            "years_active": sorted(years_by_comp.get(c.id, set())),
            "competitions": sorted(comps_by_comp.get(c.id, set())),
            "categories_seen": sorted(cats_by_comp.get(c.id, set())),
            "partners": sorted(partners_by_comp.get(c.id, set())),
        }
        if include_details:
            entry["draw_appearances"] = sorted(
                appearances_by_comp.get(c.id, []),
                key=lambda a: (-a["edition_year"], a["competition_slug"], a["draw_name"], a["entrant_id"]),
            )
            entry["ratings"] = ratings_by_comp.get(c.id, [])
            entry["resolved_identities_count"] = resolved_counts.get(c.id, 0)
        items.append(entry)

    return items


@admin_router.get("/competitors/", response=AdminCompetitorsListOut)
def admin_list_competitors(
    request,
    q: str = "",
    include_anonymized: bool = False,
    unlinked_only: bool = False,
    competition_slug: str | None = None,
    year: int | None = None,
    limit: int = 500,
    offset: int = 0,
):
    clamped_limit = max(1, min(limit, 2000))
    clamped_offset = max(0, offset)

    qs = Competitor.objects.select_related("ladder_player").order_by(
        "last_name", "first_name", "id"
    )
    if not include_anonymized:
        qs = qs.filter(is_anonymized=False)
    if unlinked_only:
        qs = qs.filter(ladder_player__isnull=True)

    query = clean_display_name(q)
    if query:
        norm_q = normalize_name(query)
        q_filter = (
            Q(first_name__icontains=query)
            | Q(last_name__icontains=query)
            | Q(slug__icontains=query)
            | Q(aliases__raw_name__icontains=query)
        )
        if norm_q:
            q_filter |= Q(aliases__normalized_name__icontains=norm_q)
        qs = qs.annotate(
            _full_name=Concat("first_name", Value(" "), "last_name")
        ).filter(q_filter | Q(_full_name__icontains=query))

    if competition_slug or year is not None:
        member_filter = Q()
        rating_single_filter = Q()
        rating_a_filter = Q()
        rating_b_filter = Q()
        if competition_slug:
            member_filter &= Q(
                entrant_memberships__entrant__draw__edition__competition__slug=competition_slug
            )
            rating_single_filter &= Q(
                edition_ratings__edition__competition__slug=competition_slug
            )
            rating_a_filter &= Q(
                mixed_ratings_as_a__edition__competition__slug=competition_slug
            )
            rating_b_filter &= Q(
                mixed_ratings_as_b__edition__competition__slug=competition_slug
            )
        if year is not None:
            member_filter &= Q(
                entrant_memberships__entrant__draw__edition__year=year
            )
            rating_single_filter &= Q(edition_ratings__edition__year=year)
            rating_a_filter &= Q(mixed_ratings_as_a__edition__year=year)
            rating_b_filter &= Q(mixed_ratings_as_b__edition__year=year)
        qs = qs.filter(
            member_filter | rating_single_filter | rating_a_filter | rating_b_filter
        )

    qs = qs.distinct()
    total = qs.count()
    page = list(qs[clamped_offset : clamped_offset + clamped_limit])
    items = _hydrate_competitor_summaries(page, include_details=False)
    return {
        "total": total,
        "offset": clamped_offset,
        "limit": clamped_limit,
        "has_more": (clamped_offset + len(items)) < total,
        "items": items,
    }


@admin_router.post(
    "/competitors/merge/",
    response={200: AdminCompetitorMergeOut, 409: AdminCompetitorMergeOut},
)
def admin_merge_competitors(
    request,
    body: AdminCompetitorMergeIn,
    dry_run: bool = False,
):
    req = CompetitorMergeRequest.model_validate(body.model_dump())
    try:
        result = merge_competitors(req, dry_run=dry_run)
    except CompetitorMergeNotFoundError as exc:
        raise HttpError(404, str(exc)) from exc
    except CompetitorMergeValidationError as exc:
        raise HttpError(400, str(exc)) from exc
    except CompetitorMergeConflictError as exc:
        return 409, exc.result
    return 200, result


@admin_router.post(
    "/competitors/merge/batch/",
    response={200: AdminCompetitorMergeBatchOut, 409: AdminCompetitorMergeBatchOut},
)
def admin_merge_competitors_batch(
    request,
    body: AdminCompetitorMergeBatchIn,
    dry_run: bool = False,
):
    req = CompetitorMergeBatchRequest.model_validate(body.model_dump())
    payload, ok = merge_competitors_batch(req, dry_run=dry_run)
    return (200 if ok else 409), payload


@admin_router.get(
    "/competitors/{int:competitor_id}/",
    response=AdminCompetitorDetailOut,
)
def admin_competitor_detail(request, competitor_id: int):
    comp = get_object_or_404(
        Competitor.objects.select_related("ladder_player"),
        pk=competitor_id,
    )
    return _hydrate_competitor_summaries([comp], include_details=True)[0]


@admin_router.patch(
    "/competitors/{int:competitor_id}/",
    response=AdminCompetitorDetailOut,
)
def admin_update_competitor(
    request,
    competitor_id: int,
    body: AdminCompetitorUpdateIn,
):
    fields = body.model_fields_set
    if body.unlink_ladder_player and body.ladder_player_id is not None:
        raise HttpError(
            400, "Cannot specify both unlink_ladder_player=true and ladder_player_id."
        )

    with transaction.atomic():
        # Lock Competitor row cleanly without nullable select_related
        comp = (
            Competitor.objects.select_for_update()
            .filter(pk=competitor_id)
            .first()
        )
        if comp is None:
            raise HttpError(404, f"Competitor #{competitor_id} not found.")

        updated_fields: list[str] = []

        # Name updates with optional previous-name alias preservation
        prev_display = clean_display_name(f"{comp.first_name} {comp.last_name}")
        prev_norm = normalize_name(prev_display)
        name_changed = False

        if "first_name" in fields and body.first_name is not None:
            first_c = clean_display_name(body.first_name)
            if not first_c:
                raise HttpError(400, "first_name cannot be blank.")
            if comp.first_name != first_c:
                comp.first_name = first_c
                updated_fields.append("first_name")
                name_changed = True

        if "last_name" in fields and body.last_name is not None:
            last_c = clean_display_name(body.last_name)
            if comp.last_name != last_c:
                comp.last_name = last_c
                updated_fields.append("last_name")
                name_changed = True

        if name_changed and body.preserve_previous_name_as_alias:
            new_norm = normalize_name(f"{comp.first_name} {comp.last_name}")
            if (
                prev_norm
                and prev_norm != new_norm
                and not CompetitorAlias.objects.filter(
                    competitor=comp, normalized_name=prev_norm
                ).exists()
            ):
                CompetitorAlias.objects.create(
                    competitor=comp,
                    raw_name=prev_display[:150],
                    normalized_name=prev_norm[:150],
                    source=CompetitorAlias.Source.MANUAL,
                )

        if "gender" in fields and body.gender is not None:
            if body.gender not in {"", "men", "women"}:
                raise HttpError(400, "gender must be 'men', 'women', or ''.")
            comp.gender = body.gender
            updated_fields.append("gender")

        if body.clear_club_team_tier:
            comp.club_team_tier = None
            updated_fields.append("club_team_tier")
        elif "club_team_tier" in fields:
            if body.club_team_tier is not None and not (0 <= body.club_team_tier <= 6):
                raise HttpError(400, "club_team_tier must be between 0 and 6.")
            comp.club_team_tier = body.club_team_tier
            updated_fields.append("club_team_tier")

        if "coach_notes" in fields and body.coach_notes is not None:
            comp.coach_notes = body.coach_notes
            updated_fields.append("coach_notes")

        if body.unlink_ladder_player:
            comp.ladder_player = None
            updated_fields.append("ladder_player")
        elif body.ladder_player_id is not None:
            lp = get_object_or_404(LadderPlayer, pk=body.ladder_player_id)
            if lp.is_anonymized:
                raise HttpError(
                    409,
                    f"ladder.Player #{lp.id} is anonymized and cannot be linked.",
                )
            other = (
                Competitor.objects.filter(ladder_player=lp)
                .exclude(pk=comp.pk)
                .first()
            )
            if other is not None:
                raise HttpError(
                    409,
                    f"ladder.Player #{lp.id} is already linked to Competitor #{other.id} "
                    f"({other.full_display_name}).",
                )
            comp.ladder_player = lp
            updated_fields.append("ladder_player")
            if comp.user_id is None and lp.user_id is not None:
                comp.user_id = lp.user_id
                updated_fields.append("user")

        if updated_fields:
            comp.save(update_fields=[*set(updated_fields), "updated_at"])

        if body.remove_alias_ids:
            CompetitorAlias.objects.filter(
                competitor=comp, id__in=body.remove_alias_ids
            ).delete()

        for raw_alias in body.add_aliases:
            cleaned = clean_display_name(raw_alias)
            norm = normalize_name(cleaned)
            if not norm:
                continue
            CompetitorAlias.objects.get_or_create(
                competitor=comp,
                normalized_name=norm[:150],
                source=CompetitorAlias.Source.MANUAL,
                defaults={"raw_name": cleaned[:150]},
            )

    comp = Competitor.objects.select_related("ladder_player").get(pk=competitor_id)
    return _hydrate_competitor_summaries([comp], include_details=True)[0]


@admin_router.get("/ladder-players/", response=AdminLadderPlayersListOut)
def admin_list_ladder_players(
    request,
    q: str = "",
    unlinked_only: bool = False,
    include_anonymized: bool = False,
    limit: int = 500,
    offset: int = 0,
):
    clamped_limit = max(1, min(limit, 2000))
    clamped_offset = max(0, offset)

    qs = LadderPlayer.objects.select_related("competitor").order_by(
        "last_name", "first_name", "id"
    )
    if not include_anonymized:
        qs = qs.filter(is_anonymized=False)
    if unlinked_only:
        qs = qs.filter(competitor__isnull=True)

    query = clean_display_name(q)
    if query:
        qs = qs.annotate(
            _full_name=Concat("first_name", Value(" "), "last_name")
        ).filter(
            Q(first_name__icontains=query)
            | Q(last_name__icontains=query)
            | Q(slug__icontains=query)
            | Q(_full_name__icontains=query)
        )

    total = qs.count()
    page = list(qs[clamped_offset : clamped_offset + clamped_limit])
    player_ids = [p.id for p in page]

    seasons_by_player: dict[int, set[int]] = defaultdict(set)
    leagues_count_by_player: dict[int, int] = defaultdict(int)
    results_count_by_player: dict[int, int] = defaultdict(int)
    if player_ids:
        for pid, start_dt in League.objects.filter(
            player_id__in=player_ids
        ).values_list("player_id", "ladder__season__start_date"):
            leagues_count_by_player[pid] += 1
            if start_dt is not None:
                seasons_by_player[pid].add(int(start_dt.year))
        for row in (
            Result.objects.filter(player_id__in=player_ids)
            .values("player_id")
            .annotate(c=Count("id"))
        ):
            results_count_by_player[row["player_id"]] = int(row["c"])

    items = []
    for p in page:
        linked_comp = getattr(p, "competitor", None)
        full = f"{p.first_name} {p.last_name}".strip()
        items.append(
            {
                "id": p.id,
                "slug": p.slug or str(p.id),
                "first_name": p.first_name,
                "last_name": p.last_name,
                "display_name": full,
                "normalized_name": normalize_name(full),
                "user_id": p.user_id,
                "is_anonymized": bool(p.is_anonymized),
                "merge_history": p.merge_history or "",
                "linked_competitor_id": linked_comp.id if linked_comp else None,
                "linked_competitor_name": (
                    linked_comp.full_display_name if linked_comp else None
                ),
                "leagues_count": leagues_count_by_player.get(p.id, 0),
                "results_count": results_count_by_player.get(p.id, 0),
                "seasons_active": sorted(seasons_by_player.get(p.id, set())),
            }
        )

    return {
        "total": total,
        "offset": clamped_offset,
        "limit": clamped_limit,
        "has_more": (clamped_offset + len(items)) < total,
        "items": items,
    }


def _build_ladder_player_detail(p: LadderPlayer) -> dict:
    linked_comp = getattr(p, "competitor", None)
    league_rows = list(
        League.objects.filter(player_id=p.id)
        .select_related("ladder__season")
        .order_by("-ladder__season__start_date", "ladder__division", "id")
    )
    seasons_active = sorted(
        {
            int(lg.ladder.season.start_date.year)
            for lg in league_rows
            if lg.ladder.season.start_date is not None
        }
    )
    full = f"{p.first_name} {p.last_name}".strip()
    return {
        "id": p.id,
        "slug": p.slug or str(p.id),
        "first_name": p.first_name,
        "last_name": p.last_name,
        "display_name": full,
        "normalized_name": normalize_name(full),
        "user_id": p.user_id,
        "is_anonymized": bool(p.is_anonymized),
        "merge_history": p.merge_history or "",
        "linked_competitor_id": linked_comp.id if linked_comp else None,
        "linked_competitor_name": (
            linked_comp.full_display_name if linked_comp else None
        ),
        "linked_competitor_slug": (
            (linked_comp.slug or str(linked_comp.id)) if linked_comp else None
        ),
        "leagues_count": len(league_rows),
        "results_count": Result.objects.filter(player_id=p.id).count(),
        "draft_removals_count": DraftRemoval.objects.filter(player_id=p.id).count(),
        "seasons_active": seasons_active,
        "leagues": [
            {
                "league_id": lg.id,
                "ladder_id": lg.ladder_id,
                "season_id": lg.ladder.season_id,
                "season_name": lg.ladder.season.name,
                "season_year": int(lg.ladder.season.start_date.year),
                "season_round": lg.ladder.season.season_round,
                "division": lg.ladder.division,
                "is_draft": bool(lg.ladder.season.is_draft),
            }
            for lg in league_rows
        ],
    }


@admin_router.post(
    "/ladder-players/merge/",
    response={200: AdminLadderPlayerMergeOut, 409: AdminLadderPlayerMergeOut},
)
def admin_merge_ladder_players(
    request,
    body: AdminLadderPlayerMergeIn,
    dry_run: bool = False,
):
    req = LadderPlayerMergeRequest.model_validate(body.model_dump())
    try:
        result = merge_ladder_players(req, dry_run=dry_run)
    except LadderPlayerMergeNotFoundError as exc:
        raise HttpError(404, str(exc)) from exc
    except LadderPlayerMergeValidationError as exc:
        raise HttpError(400, str(exc)) from exc
    except LadderPlayerMergeConflictError as exc:
        return 409, exc.result
    return 200, result


@admin_router.post(
    "/ladder-players/merge/batch/",
    response={200: AdminLadderPlayerMergeBatchOut, 409: AdminLadderPlayerMergeBatchOut},
)
def admin_merge_ladder_players_batch(
    request,
    body: AdminLadderPlayerMergeBatchIn,
    dry_run: bool = False,
):
    req = LadderPlayerMergeBatchRequest.model_validate(body.model_dump())
    payload, ok = merge_ladder_players_batch(req, dry_run=dry_run)
    return (200 if ok else 409), payload


@admin_router.get(
    "/ladder-players/{int:player_id}/",
    response=AdminLadderPlayerDetailOut,
)
def admin_ladder_player_detail(request, player_id: int):
    p = get_object_or_404(
        LadderPlayer.objects.select_related("competitor"),
        pk=player_id,
    )
    return _build_ladder_player_detail(p)


@admin_router.patch(
    "/ladder-players/{int:player_id}/",
    response=AdminLadderPlayerDetailOut,
)
def admin_update_ladder_player(
    request,
    player_id: int,
    body: AdminLadderPlayerUpdateIn,
):
    fields = body.model_fields_set
    with transaction.atomic():
        p = LadderPlayer.objects.select_for_update().filter(pk=player_id).first()
        if p is None:
            raise HttpError(404, f"ladder.Player #{player_id} not found.")
        updated_fields: list[str] = []
        if "first_name" in fields and body.first_name is not None:
            first_c = clean_display_name(body.first_name)
            if not first_c:
                raise HttpError(400, "first_name cannot be blank.")
            if p.first_name != first_c:
                p.first_name = first_c
                updated_fields.append("first_name")
        if "last_name" in fields and body.last_name is not None:
            last_c = clean_display_name(body.last_name)
            if p.last_name != last_c:
                p.last_name = last_c
                updated_fields.append("last_name")
        if updated_fields:
            p.save(update_fields=updated_fields)

    p = LadderPlayer.objects.select_related("competitor").get(pk=player_id)
    return _build_ladder_player_detail(p)


@admin_router.get(
    "/unresolved-identities/",
    response=AdminUnresolvedIdentitiesListOut,
)
def admin_list_unresolved_identities(
    request,
    status: str = "pending",
    q: str = "",
    limit: int = 200,
    offset: int = 0,
):
    clamped_limit = max(1, min(limit, 1000))
    clamped_offset = max(0, offset)

    qs = UnresolvedIdentity.objects.select_related(
        "import_run__edition__competition"
    ).order_by("-created_at", "raw_name", "id")

    status_clean = (status or "pending").strip().lower()
    if status_clean != "all":
        if status_clean not in UnresolvedIdentity.Status.values:
            raise HttpError(
                400,
                f"Invalid status {status!r}. Expected 'all' or one of: "
                f"{', '.join(UnresolvedIdentity.Status.values)}.",
            )
        qs = qs.filter(status=status_clean)

    query = clean_display_name(q)
    if query:
        norm_q = normalize_name(query)
        q_filter = Q(raw_name__icontains=query)
        if norm_q:
            q_filter |= Q(normalized_name__icontains=norm_q)
        qs = qs.filter(q_filter)

    total = qs.count()
    page = list(qs[clamped_offset : clamped_offset + clamped_limit])
    items = []
    for u in page:
        ed = u.import_run.edition if u.import_run_id else None
        items.append(
            {
                "id": u.id,
                "raw_name": u.raw_name,
                "normalized_name": u.normalized_name,
                "status": u.status,
                "import_run_id": u.import_run_id,
                "edition_year": ed.year if ed is not None else None,
                "competition_slug": ed.competition.slug if ed is not None else None,
                "resolved_competitor_id": u.resolved_competitor_id,
                "suggested_candidates": list(u.suggested_candidates_json or []),
            }
        )

    return {
        "total": total,
        "offset": clamped_offset,
        "limit": clamped_limit,
        "has_more": (clamped_offset + len(items)) < total,
        "items": items,
    }
