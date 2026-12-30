from collections import defaultdict

from django.db import transaction
from django.db.models import Count, Q, Value
from django.db.models.functions import Concat
from django.shortcuts import get_object_or_404
from ninja import Router
from ninja.errors import HttpError

from competitions.models import (
    DrawEntrantMember,
    EditionRating,
    PlayerAlias,
    UnresolvedIdentity,
)
from competitions.normalization import clean_display_name, normalize_name
from competitions.permissions import ADMIN_IMPORT_AUTH
from competitions.schemas import (
    AdminPlayerDetailOut,
    AdminPlayerMergeBatchIn,
    AdminPlayerMergeBatchOut,
    AdminPlayerMergeIn,
    AdminPlayerMergeOut,
    AdminPlayersListOut,
    AdminPlayerUpdateIn,
    AdminUnresolvedIdentitiesListOut,
)
from ladder.models import DraftRemoval, League, Player, Result
from ladder.services.player_merge import (
    PlayerMergeBatchRequest,
    PlayerMergeConflictError,
    PlayerMergeNotFoundError,
    PlayerMergeRequest,
    PlayerMergeValidationError,
    merge_players,
    merge_players_batch,
)

admin_router = Router(auth=ADMIN_IMPORT_AUTH)


def _hydrate_player_summaries(
    players: list[Player],
    *,
    include_details: bool = False,
) -> list[dict]:
    if not players:
        return []

    player_ids = [p.id for p in players]
    player_id_set = set(player_ids)

    # 1. Bulk-load aliases
    aliases_by_player: dict[int, list[dict]] = defaultdict(list)
    for alias in PlayerAlias.objects.filter(player_id__in=player_ids).order_by(
        "normalized_name", "source", "id"
    ):
        aliases_by_player[alias.player_id].append(
            {
                "id": alias.id,
                "raw_name": alias.raw_name,
                "normalized_name": alias.normalized_name,
                "source": alias.source,
                "external_id": alias.external_id,
            }
        )

    # 2. Bulk-load ladder stats
    leagues_count_by_player: dict[int, int] = defaultdict(int)
    seasons_by_player: dict[int, set[int]] = defaultdict(set)
    results_count_by_player: dict[int, int] = defaultdict(int)
    leagues_detail_by_player: dict[int, list[dict]] = defaultdict(list)
    draft_removals_by_player: dict[int, int] = defaultdict(int)

    if include_details:
        for lg in (
            League.objects.filter(player_id__in=player_ids)
            .select_related("ladder__season")
            .order_by("-ladder__season__start_date", "ladder__division", "id")
        ):
            leagues_count_by_player[lg.player_id] += 1
            if lg.ladder.season.start_date is not None:
                seasons_by_player[lg.player_id].add(int(lg.ladder.season.start_date.year))
            leagues_detail_by_player[lg.player_id].append(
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
            )
        for pid in DraftRemoval.objects.filter(player_id__in=player_ids).values_list(
            "player_id", flat=True
        ):
            draft_removals_by_player[pid] += 1
    else:
        for pid, start_dt in League.objects.filter(player_id__in=player_ids).values_list(
            "player_id", "ladder__season__start_date"
        ):
            leagues_count_by_player[pid] += 1
            if start_dt is not None:
                seasons_by_player[pid].add(int(start_dt.year))

    for row in (
        Result.objects.filter(player_id__in=player_ids)
        .values("player_id")
        .annotate(c=Count("id"))
    ):
        results_count_by_player[row["player_id"]] = int(row["c"])

    # 3. Bulk-load draw entrant memberships + partner names
    memberships = list(
        DrawEntrantMember.objects.filter(player_id__in=player_ids)
        .select_related("entrant__draw__edition__competition")
        .order_by("entrant__draw__edition__year", "entrant__draw__name", "entrant_id")
    )
    entrant_ids = list({m.entrant_id for m in memberships})
    co_members_by_entrant: dict[int, list[tuple[int | None, str]]] = defaultdict(list)
    if entrant_ids:
        for ent_id, pid, p_first, p_last, raw_name in DrawEntrantMember.objects.filter(
            entrant_id__in=entrant_ids
        ).values_list(
            "entrant_id",
            "player_id",
            "player__first_name",
            "player__last_name",
            "raw_name",
        ):
            if pid is not None:
                p_name = f"{p_first or ''} {p_last or ''}".strip() or raw_name or ""
            else:
                p_name = (raw_name or "").strip()
            co_members_by_entrant[ent_id].append((pid, p_name))

    draw_ids_by_player: dict[int, set[int]] = defaultdict(set)
    years_by_player: dict[int, set[int]] = defaultdict(set)
    comps_by_player: dict[int, set[str]] = defaultdict(set)
    cats_by_player: dict[int, set[str]] = defaultdict(set)
    partners_by_player: dict[int, set[str]] = defaultdict(set)
    appearances_by_player: dict[int, list[dict]] = defaultdict(list)

    for m in memberships:
        pid = m.player_id
        if pid is None:
            continue
        ent = m.entrant
        draw = ent.draw
        ed = draw.edition
        comp_slug = ed.competition.slug

        draw_ids_by_player[pid].add(draw.id)
        years_by_player[pid].add(ed.year)
        comps_by_player[pid].add(comp_slug)
        if draw.gender_category:
            cats_by_player[pid].add(draw.gender_category)

        partner_pid = None
        partner_name = None
        if draw.is_doubles:
            for co_pid, co_name in co_members_by_entrant.get(ent.id, []):
                if co_pid != pid:
                    partner_pid = co_pid
                    partner_name = co_name or None
                    if co_name:
                        partners_by_player[pid].add(co_name)
                    break

        if include_details:
            appearances_by_player[pid].append(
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
                    "partner_player_id": partner_pid,
                    "partner_name": partner_name,
                }
            )

    # 4. Bulk-load ratings referencing any page player
    rating_ids_by_player: dict[int, set[int]] = defaultdict(set)
    ratings_by_player: dict[int, list[dict]] = defaultdict(list)
    ratings_qs = (
        EditionRating.objects.filter(
            Q(player_id__in=player_ids)
            | Q(player_a_id__in=player_ids)
            | Q(player_b_id__in=player_ids)
        )
        .select_related(
            "edition__competition",
            "player_a",
            "player_b",
        )
        .order_by("-edition__year", "edition__competition__slug", "category", "id")
    )
    for r in ratings_qs:
        ed = r.edition
        comp_slug = ed.competition.slug
        if r.category == EditionRating.Category.MIXED:
            pairs = []
            if r.player_a_id in player_id_set:
                p_obj = r.player_b
                pairs.append(
                    (
                        r.player_a_id,
                        r.player_b_id,
                        p_obj.full_display_name if p_obj else None,
                    )
                )
            if r.player_b_id in player_id_set and r.player_b_id != r.player_a_id:
                p_obj = r.player_a
                pairs.append(
                    (
                        r.player_b_id,
                        r.player_a_id,
                        p_obj.full_display_name if p_obj else None,
                    )
                )
            for owner_id, p_pid, p_name in pairs:
                rating_ids_by_player[owner_id].add(r.id)
                years_by_player[owner_id].add(ed.year)
                comps_by_player[owner_id].add(comp_slug)
                cats_by_player[owner_id].add(r.category)
                if p_name:
                    partners_by_player[owner_id].add(p_name)
                if include_details:
                    ratings_by_player[owner_id].append(
                        {
                            "id": r.id,
                            "edition_year": ed.year,
                            "competition_slug": comp_slug,
                            "category": r.category,
                            "grade": r.grade,
                            "partner_player_id": p_pid,
                            "partner_name": p_name,
                            "notes": r.notes or "",
                        }
                    )
        elif r.player_id in player_id_set:
            owner_id = r.player_id
            rating_ids_by_player[owner_id].add(r.id)
            years_by_player[owner_id].add(ed.year)
            comps_by_player[owner_id].add(comp_slug)
            cats_by_player[owner_id].add(r.category)
            if include_details:
                ratings_by_player[owner_id].append(
                    {
                        "id": r.id,
                        "edition_year": ed.year,
                        "competition_slug": comp_slug,
                        "category": r.category,
                        "grade": r.grade,
                        "partner_player_id": None,
                        "partner_name": None,
                        "notes": r.notes or "",
                    }
                )

    resolved_counts: dict[int, int] = defaultdict(int)
    if include_details:
        for pid in UnresolvedIdentity.objects.filter(
            resolved_player_id__in=player_ids
        ).values_list("resolved_player_id", flat=True):
            resolved_counts[pid] += 1

    items: list[dict] = []
    for p in players:
        seasons_active = sorted(seasons_by_player.get(p.id, set()))
        years_active = sorted(
            set(seasons_active) | years_by_player.get(p.id, set())
        )
        entry = {
            "id": p.id,
            "slug": p.slug or str(p.id),
            "first_name": p.first_name,
            "last_name": p.last_name,
            "display_name": p.full_display_name,
            "normalized_name": p.normalized_full_name,
            "is_anonymized": bool(p.is_anonymized),
            "gender": p.gender or "",
            "club_team_tier": p.club_team_tier,
            "coach_notes": p.coach_notes or "",
            "merge_history": p.merge_history or "",
            "user_id": p.user_id,
            "aliases": aliases_by_player.get(p.id, []),
            "leagues_count": leagues_count_by_player.get(p.id, 0),
            "results_count": results_count_by_player.get(p.id, 0),
            "seasons_active": seasons_active,
            "draws_count": len(draw_ids_by_player.get(p.id, set())),
            "ratings_count": len(rating_ids_by_player.get(p.id, set())),
            "years_active": years_active,
            "competitions": sorted(comps_by_player.get(p.id, set())),
            "categories_seen": sorted(cats_by_player.get(p.id, set())),
            "partners": sorted(partners_by_player.get(p.id, set())),
        }
        if include_details:
            entry["draft_removals_count"] = draft_removals_by_player.get(p.id, 0)
            entry["leagues"] = leagues_detail_by_player.get(p.id, [])
            entry["draw_appearances"] = sorted(
                appearances_by_player.get(p.id, []),
                key=lambda a: (
                    -a["edition_year"],
                    a["competition_slug"],
                    a["draw_name"],
                    a["entrant_id"],
                ),
            )
            entry["ratings"] = ratings_by_player.get(p.id, [])
            entry["resolved_identities_count"] = resolved_counts.get(p.id, 0)
        items.append(entry)

    return items


@admin_router.get("/players/", response=AdminPlayersListOut)
def admin_list_players(
    request,
    q: str = "",
    include_anonymized: bool = False,
    has_competitions: bool | None = None,
    has_ladder: bool | None = None,
    competition_slug: str | None = None,
    year: int | None = None,
    limit: int = 500,
    offset: int = 0,
):
    clamped_limit = max(1, min(limit, 2000))
    clamped_offset = max(0, offset)

    qs = Player.objects.order_by("last_name", "first_name", "id")
    if not include_anonymized:
        qs = qs.filter(is_anonymized=False)

    if has_ladder is True:
        qs = qs.filter(league__isnull=False)
    elif has_ladder is False:
        qs = qs.filter(league__isnull=True)

    if has_competitions is True:
        qs = qs.filter(
            Q(entrant_memberships__isnull=False)
            | Q(edition_ratings__isnull=False)
            | Q(mixed_ratings_as_a__isnull=False)
            | Q(mixed_ratings_as_b__isnull=False)
        )
    elif has_competitions is False:
        qs = qs.filter(
            entrant_memberships__isnull=True,
            edition_ratings__isnull=True,
            mixed_ratings_as_a__isnull=True,
            mixed_ratings_as_b__isnull=True,
        )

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
    items = _hydrate_player_summaries(page, include_details=False)
    return {
        "total": total,
        "offset": clamped_offset,
        "limit": clamped_limit,
        "has_more": (clamped_offset + len(items)) < total,
        "items": items,
    }


@admin_router.post(
    "/players/merge/",
    response={200: AdminPlayerMergeOut, 409: AdminPlayerMergeOut},
)
def admin_merge_players(
    request,
    body: AdminPlayerMergeIn,
    dry_run: bool = False,
):
    req = PlayerMergeRequest.model_validate(body.model_dump())
    try:
        result = merge_players(req, dry_run=dry_run)
    except PlayerMergeNotFoundError as exc:
        raise HttpError(404, str(exc)) from exc
    except PlayerMergeValidationError as exc:
        raise HttpError(400, str(exc)) from exc
    except PlayerMergeConflictError as exc:
        return 409, exc.result
    return 200, result


@admin_router.post(
    "/players/merge/batch/",
    response={200: AdminPlayerMergeBatchOut, 409: AdminPlayerMergeBatchOut},
)
def admin_merge_players_batch(
    request,
    body: AdminPlayerMergeBatchIn,
    dry_run: bool = False,
):
    req = PlayerMergeBatchRequest.model_validate(body.model_dump())
    payload, ok = merge_players_batch(req, dry_run=dry_run)
    return (200 if ok else 409), payload


@admin_router.get(
    "/players/{int:player_id}/",
    response=AdminPlayerDetailOut,
)
def admin_player_detail(request, player_id: int):
    player = get_object_or_404(Player, pk=player_id)
    return _hydrate_player_summaries([player], include_details=True)[0]


@admin_router.patch(
    "/players/{int:player_id}/",
    response=AdminPlayerDetailOut,
)
def admin_update_player(
    request,
    player_id: int,
    body: AdminPlayerUpdateIn,
):
    fields = body.model_fields_set
    with transaction.atomic():
        player = Player.objects.select_for_update().filter(pk=player_id).first()
        if player is None:
            raise HttpError(404, f"Player #{player_id} not found.")

        updated_fields: list[str] = []

        prev_display = clean_display_name(f"{player.first_name} {player.last_name}")
        prev_norm = normalize_name(prev_display)
        name_changed = False

        if "first_name" in fields and body.first_name is not None:
            first_c = clean_display_name(body.first_name)
            if not first_c:
                raise HttpError(400, "first_name cannot be blank.")
            if player.first_name != first_c:
                player.first_name = first_c
                updated_fields.append("first_name")
                name_changed = True

        if "last_name" in fields and body.last_name is not None:
            last_c = clean_display_name(body.last_name)
            if player.last_name != last_c:
                player.last_name = last_c
                updated_fields.append("last_name")
                name_changed = True

        if name_changed and body.preserve_previous_name_as_alias:
            new_norm = normalize_name(f"{player.first_name} {player.last_name}")
            if (
                prev_norm
                and prev_norm != new_norm
                and not PlayerAlias.objects.filter(
                    player=player, normalized_name=prev_norm
                ).exists()
            ):
                PlayerAlias.objects.create(
                    player=player,
                    raw_name=prev_display[:150],
                    normalized_name=prev_norm[:150],
                    source=PlayerAlias.Source.MANUAL,
                )

        if "gender" in fields and body.gender is not None:
            if body.gender not in {"", "men", "women"}:
                raise HttpError(400, "gender must be 'men', 'women', or ''.")
            player.gender = body.gender
            updated_fields.append("gender")

        if body.clear_club_team_tier:
            player.club_team_tier = None
            updated_fields.append("club_team_tier")
        elif "club_team_tier" in fields:
            if body.club_team_tier is not None and not (0 <= body.club_team_tier <= 6):
                raise HttpError(400, "club_team_tier must be between 0 and 6.")
            player.club_team_tier = body.club_team_tier
            updated_fields.append("club_team_tier")

        if "coach_notes" in fields and body.coach_notes is not None:
            player.coach_notes = body.coach_notes
            updated_fields.append("coach_notes")

        if updated_fields:
            player.save(update_fields=list(set(updated_fields)))

        if body.remove_alias_ids:
            PlayerAlias.objects.filter(
                player=player, id__in=body.remove_alias_ids
            ).delete()

        for raw_alias in body.add_aliases:
            cleaned = clean_display_name(raw_alias)
            norm = normalize_name(cleaned)
            if not norm:
                continue
            PlayerAlias.objects.get_or_create(
                player=player,
                normalized_name=norm[:150],
                source=PlayerAlias.Source.MANUAL,
                defaults={"raw_name": cleaned[:150]},
            )

    player = Player.objects.get(pk=player_id)
    return _hydrate_player_summaries([player], include_details=True)[0]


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
                "resolved_player_id": u.resolved_player_id,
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
