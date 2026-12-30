from typing import Any, Literal
from urllib.parse import urlencode

from django.db.models import Count, Prefetch
from django.http import Http404, HttpResponse
from django.shortcuts import get_object_or_404
from ninja import Body, Router
from ninja.errors import HttpError
from pydantic import ValidationError

from api.auth import JWTAuth, OptionalJWTAuth, is_authenticated_request
from competitions.importers.pipeline import run_import
from competitions.importers.providers import CanonicalJSONProvider
from competitions.importers.schemas import (
    CanonicalDrawImport,
    CanonicalEditionImport,
    build_example_draw_import,
)
from competitions.models import (
    Competition,
    CompetitionEdition,
    Competitor,
    Draw,
    DrawEntrant,
    DrawEntrantMember,
    EditionRating,
    TournamentMatch,
    draw_sort_key,
)
from competitions.admin_api import admin_router
from competitions.organiser_api import organiser_router
from competitions.permissions import (
    ADMIN_IMPORT_AUTH as _ADMIN_IMPORT_AUTH,
    ImportAPIKeyAuth,
    StaffJWTAuth,
)
from competitions.privacy import (
    filter_visible_editions,
    format_competitor_name,
    format_entrant_label,
    search_competitors,
    serialize_competitor_ref,
    serialize_entrant_members,
)
from competitions.schemas import (
    AdminCompetitorUpdateIn,
    AdminEditionUpdateIn,
    AdminIdentitiesResultOut,
    AdminImportResultOut,
    AdminLadderPlayerUpdateIn,
    AdminSchemaOut,
    CompetitionEditionSummaryOut,
    CompetitionMatchMutationOut,
    CompetitionPlateOptOutIn,
    CompetitionPlateOptOutOut,
    CompetitionPlayerMatchSubmitIn,
    CompetitionResultEntryOut,
    CompetitionsListOut,
    CompetitionStatsOut,
    CompetitorProfileOut,
    CompetitorSearchOut,
    DrawGraphOut,
    EditionDetailOut,
    EditionRatingsOut,
    FinalsOrderOfPlayOut,
    HandicapCalcOut,
)
from competitions.services.brookside_2026_tables import GRADE_RANK, GRADE_SCALE
from competitions.services.competitor_merge import (
    CompetitorMergeBatchRequest,
    CompetitorMergeRequest,
)
from competitions.services.finals_schedule import (
    build_public_finals_schedule,
    edition_finals_schedule_counts,
    normalize_privacy_mode,
    privacy_query_param,
    render_finals_live_html_page,
    render_finals_schedule_png,
    resolve_safe_app_origin,
)
from competitions.services.handicap import (
    HandicapCalculationError,
    calculate_handicap,
    calculate_handicap_for_competitors,
)
from competitions.services.identities import (
    IdentitiesManifestIn,
    apply_identities_manifest,
)
from competitions.services.notifications import notify_draws_published
from competitions.services.profiles import build_competitor_profile_for_request
from competitions.services.result_entry import CompetitionResultService
from competitions.services.rules import (
    resolve_match_third_set_format,
    serialize_edition_rules_config,
)
from competitions.services.stats import CompetitionStatsService
from ladder.services.player_merge import (
    LadderPlayerMergeBatchRequest,
    LadderPlayerMergeRequest,
)

router = Router(auth=OptionalJWTAuth())


def _serialize_edition_summary(ed: CompetitionEdition) -> dict:
    return {
        "id": ed.id,
        "competition_slug": ed.competition.slug,
        "competition_name": ed.competition.name,
        "competition_type": ed.competition.competition_type,
        "year": ed.year,
        "slug": ed.slug,
        "name": ed.name,
        "start_date": ed.start_date,
        "end_date": ed.end_date,
        "finals_day_notes": ed.finals_day_notes or "",
        "status": ed.status,
        "is_public": bool(ed.is_public),
        "has_handicap_ruleset": ed.handicap_ruleset_id is not None,
        "handicap_ruleset_id": ed.handicap_ruleset_id,
        "notes": ed.notes or "",
        "rules_config": serialize_edition_rules_config(ed),
    }


def _serialize_entrant_brief(
    entrant: DrawEntrant | None, authenticated: bool
) -> dict | None:
    if entrant is None:
        return None
    return {
        "id": entrant.id,
        "display_label": format_entrant_label(entrant, authenticated=authenticated),
        "seed": entrant.seed,
        "effective_grade": entrant.effective_grade,
        "is_bye": bool(entrant.is_bye),
        "members": serialize_entrant_members(entrant, authenticated=authenticated),
    }


def _get_visible_edition_or_404(
    request, slug: str, year: int
) -> CompetitionEdition:
    qs = filter_visible_editions(
        CompetitionEdition.objects.select_related("competition", "handicap_ruleset"),
        request,
    )
    return get_object_or_404(qs, competition__slug=slug, year=year)


def _parse_csv_strings(value: str | None) -> list[str]:
    if not value:
        return []
    return [part.strip() for part in value.split(",") if part.strip()]


def _parse_csv_ints(value: str | None, param_name: str) -> list[int]:
    items = _parse_csv_strings(value)
    out: list[int] = []
    for item in items:
        try:
            out.append(int(item))
        except ValueError as exc:
            raise HttpError(
                400, f"Invalid integer in {param_name}: {item!r}."
            ) from exc
    return out


@router.get("/", response=CompetitionsListOut)
def list_competitions(request):
    visible_editions_qs = filter_visible_editions(
        CompetitionEdition.objects.select_related("competition").order_by("-year"),
        request,
    )
    competitions = list(
        Competition.objects.prefetch_related(
            Prefetch("editions", queryset=visible_editions_qs)
        ).order_by("name")
    )

    comp_items = []
    active_editions = []
    for comp in competitions:
        editions = list(comp.editions.all())
        serialized_eds = [_serialize_edition_summary(ed) for ed in editions]
        for ed_dict in serialized_eds:
            if ed_dict["status"] == CompetitionEdition.Status.ACTIVE:
                active_editions.append(ed_dict)
        comp_items.append(
            {
                "id": comp.id,
                "name": comp.name,
                "slug": comp.slug,
                "description": comp.description,
                "competition_type": comp.competition_type,
                "accent_color": comp.accent_color,
                "editions": serialized_eds,
            }
        )

    return {
        "competitions": comp_items,
        "has_active_edition": len(active_editions) > 0,
        "active_editions": active_editions,
    }


@router.get("/competitors/search/", response=CompetitorSearchOut)
def search_competitors_endpoint(request, q: str = "", limit: int = 10):
    query = (q or "").strip()
    if len(query) < 2:
        return {"options": []}

    authenticated = is_authenticated_request(request)
    clamped_limit = max(1, min(limit, 25))
    competitors = search_competitors(
        query=query, authenticated=authenticated, limit=clamped_limit
    )
    return {
        "options": [
            {
                "id": c.id,
                "slug": c.slug or str(c.id),
                "display_name": format_competitor_name(
                    c, authenticated=authenticated
                ),
                "ladder_player_id": (
                    None if c.is_anonymized else c.ladder_player_id
                ),
            }
            for c in competitors
        ]
    }


@router.get("/competitors/{competitor_id}/", response=CompetitorProfileOut)
def competitor_profile(request, competitor_id: str):
    competitor = get_object_or_404(Competitor, slug=competitor_id)
    authenticated = is_authenticated_request(request)
    return build_competitor_profile_for_request(
        competitor, request, authenticated=authenticated
    )


@router.get("/by-ladder-player/{player_id}/", response=CompetitorProfileOut)
def competitor_by_ladder_player(request, player_id: int):
    # Suppress anonymized competitors from ladder_player_id lookup so a caller
    # cannot re-identify a former member via their ladder Player ID.
    competitor = Competitor.objects.filter(
        ladder_player_id=player_id, is_anonymized=False
    ).first()
    if competitor is None:
        raise Http404("No linked competitor found for this ladder player.")
    authenticated = is_authenticated_request(request)
    return build_competitor_profile_for_request(
        competitor, request, authenticated=authenticated
    )


@router.get("/admin/schema/", response=AdminSchemaOut, auth=_ADMIN_IMPORT_AUTH)
def admin_import_schema(request):
    return {
        "edition_schema": CanonicalEditionImport.model_json_schema(),
        "draw_schema": CanonicalDrawImport.model_json_schema(),
        "identities_schema": IdentitiesManifestIn.model_json_schema(),
        "competitor_merge_schema": CompetitorMergeRequest.model_json_schema(),
        "competitor_merge_batch_schema": CompetitorMergeBatchRequest.model_json_schema(),
        "competitor_update_schema": AdminCompetitorUpdateIn.model_json_schema(),
        "ladder_player_merge_schema": LadderPlayerMergeRequest.model_json_schema(),
        "ladder_player_merge_batch_schema": LadderPlayerMergeBatchRequest.model_json_schema(),
        "ladder_player_update_schema": AdminLadderPlayerUpdateIn.model_json_schema(),
        "example_draw": build_example_draw_import(),
    }


@router.post(
    "/admin/identities/",
    response=AdminIdentitiesResultOut,
    auth=_ADMIN_IMPORT_AUTH,
)
def admin_apply_identities(
    request, dry_run: bool = False, payload: dict[str, Any] = Body(...)
):
    try:
        manifest = IdentitiesManifestIn.model_validate(payload)
    except ValidationError as exc:
        raise HttpError(422, str(exc)) from exc
    return apply_identities_manifest(manifest, dry_run=dry_run)


@router.post(
    "/admin/import/",
    response=AdminImportResultOut,
    auth=_ADMIN_IMPORT_AUTH,
)
def admin_import_competition(
    request,
    dry_run: bool = False,
    force_draft: bool = False,
    payload: dict[str, Any] = Body(...),
):
    provider = CanonicalJSONProvider()
    try:
        canonical = provider.load(payload)
    except (ValidationError, ValueError, TypeError) as exc:
        raise HttpError(422, str(exc)) from exc

    result = run_import(
        canonical,
        provider_name=provider.name,
        source_ref="api_admin_import",
        dry_run=dry_run,
        force_draft=force_draft,
    )
    return {
        "import_run_id": result.import_run_id,
        "dry_run": result.dry_run,
        "status": result.status,
        "payload_hash": result.payload_hash,
        "edition_id": result.edition_id,
        "competition_slug": canonical.competition.slug,
        "year": canonical.edition.year,
        "stats": result.stats,
        "warnings": result.warnings,
        "unresolved_identities": result.unresolved_identities,
    }


@router.patch(
    "/admin/editions/{slug}/{year}/",
    response=CompetitionEditionSummaryOut,
    auth=_ADMIN_IMPORT_AUTH,
)
def admin_update_edition(
    request, slug: str, year: int, body: AdminEditionUpdateIn
):
    edition = get_object_or_404(
        CompetitionEdition.objects.select_related("competition"),
        competition__slug=slug,
        year=year,
    )
    was_public = bool(edition.is_public)
    prev_status = edition.status
    updated_fields: list[str] = []
    if body.is_public is not None:
        edition.is_public = body.is_public
        updated_fields.append("is_public")
    if body.status is not None:
        if body.status not in CompetitionEdition.Status.values:
            raise HttpError(
                400,
                f"Invalid status {body.status!r}. Expected one of: {', '.join(CompetitionEdition.Status.values)}.",
            )
        edition.status = body.status
        updated_fields.append("status")
    if body.notes is not None:
        edition.notes = body.notes
        updated_fields.append("notes")
    if updated_fields:
        edition.save(update_fields=[*updated_fields, "updated_at"])
        if edition.is_public and (not was_public or prev_status != edition.status):
            notify_draws_published(edition)
    return _serialize_edition_summary(edition)


router.add_router("/admin", admin_router, tags=["Competition Admin"])
router.add_router("/organiser", organiser_router, tags=["Competition Organiser"])


@router.get("/{slug}/stats/", response=CompetitionStatsOut)
def competition_stats(
    request,
    slug: str,
    period: str = "all",
    year: int | None = None,
    draw_scope: str = "all",
    event: str = "all",
):
    competition = get_object_or_404(Competition, slug=slug)
    authenticated = is_authenticated_request(request)
    return CompetitionStatsService.get_competition_stats(
        competition,
        request,
        period=period,
        year=year,
        draw_scope=draw_scope,
        event=event,
        authenticated=authenticated,
    )


@router.get(
    "/{slug}/results/entry/",
    response=CompetitionResultEntryOut,
    auth=JWTAuth(),
)
def competition_result_entry_context(request, slug: str):
    return CompetitionResultService.get_entry_context(request.auth, slug)


@router.post(
    "/{slug}/results/entry/{match_id}/",
    response=CompetitionMatchMutationOut,
    auth=JWTAuth(),
)
def submit_competition_result(
    request,
    slug: str,
    match_id: int,
    body: CompetitionPlayerMatchSubmitIn,
):
    return CompetitionResultService.submit_or_edit_result(
        request.auth,
        slug,
        match_id,
        body,
        is_edit=False,
    )


@router.put(
    "/{slug}/results/entry/{match_id}/",
    response=CompetitionMatchMutationOut,
    auth=JWTAuth(),
)
def edit_competition_result(
    request,
    slug: str,
    match_id: int,
    body: CompetitionPlayerMatchSubmitIn,
):
    return CompetitionResultService.submit_or_edit_result(
        request.auth,
        slug,
        match_id,
        body,
        is_edit=True,
    )


@router.delete(
    "/{slug}/results/entry/{match_id}/",
    response=CompetitionMatchMutationOut,
    auth=JWTAuth(),
)
def delete_competition_result(request, slug: str, match_id: int):
    return CompetitionResultService.delete_result(request.auth, slug, match_id)


@router.post(
    "/{slug}/results/plate-opt-out/{entrant_id}/",
    response=CompetitionPlateOptOutOut,
    auth=JWTAuth(),
)
def set_competition_plate_opt_out(
    request,
    slug: str,
    entrant_id: int,
    body: CompetitionPlateOptOutIn,
):
    return CompetitionResultService.set_plate_opt_out(
        request.auth,
        slug,
        entrant_id,
        body.opt_out,
    )


@router.get("/{slug}/{int:year}/", response=EditionDetailOut)
def edition_detail(request, slug: str, year: int):
    edition = _get_visible_edition_or_404(request, slug, year)
    authenticated = is_authenticated_request(request)

    draws = sorted(
        edition.draws.select_related(
            "parent_draw", "champion_entrant", "runner_up_entrant"
        )
        .prefetch_related(
            "champion_entrant__members__competitor",
            "runner_up_entrant__members__competitor",
        )
        .annotate(matches_count=Count("matches")),
        key=draw_sort_key,
    )

    draws_out = []
    roll_of_honour = []
    for draw in draws:
        champ = _serialize_entrant_brief(
            draw.champion_entrant, authenticated=authenticated
        )
        ru = _serialize_entrant_brief(
            draw.runner_up_entrant, authenticated=authenticated
        )
        draws_out.append(
            {
                "id": draw.id,
                "slug": draw.slug,
                "name": draw.name,
                "gender_category": draw.gender_category,
                "is_doubles": bool(draw.is_doubles),
                "draw_format": draw.draw_format,
                "draw_size": draw.draw_size,
                "is_plate": bool(draw.is_plate),
                "parent_draw_slug": (
                    draw.parent_draw.slug if draw.parent_draw_id else None
                ),
                "matches_count": int(draw.matches_count or 0),
                "champion": champ,
                "runner_up": ru,
            }
        )
        if champ is not None or ru is not None:
            roll_of_honour.append(
                {
                    "draw_id": draw.id,
                    "draw_slug": draw.slug,
                    "draw_name": draw.name,
                    "gender_category": draw.gender_category,
                    "is_doubles": bool(draw.is_doubles),
                    "is_plate": bool(draw.is_plate),
                    "champion": champ,
                    "runner_up": ru,
                }
            )

    has_finals_schedule, finals_scheduled_count = edition_finals_schedule_counts(edition)

    return {
        "id": edition.id,
        "competition_slug": edition.competition.slug,
        "competition_name": edition.competition.name,
        "competition_type": edition.competition.competition_type,
        "accent_color": edition.competition.accent_color,
        "year": edition.year,
        "slug": edition.slug,
        "name": edition.name,
        "start_date": edition.start_date,
        "end_date": edition.end_date,
        "finals_day_notes": edition.finals_day_notes or "",
        "has_finals_schedule": has_finals_schedule,
        "finals_scheduled_count": finals_scheduled_count,
        "status": edition.status,
        "is_public": bool(edition.is_public),
        "has_handicap_ruleset": edition.handicap_ruleset_id is not None,
        "handicap_ruleset_id": edition.handicap_ruleset_id,
        "notes": edition.notes or "",
        "rules_config": serialize_edition_rules_config(edition),
        "is_authenticated_view": authenticated,
        "draws": draws_out,
        "roll_of_honour": roll_of_honour,
    }


@router.get("/{slug}/{int:year}/draws/{draw_slug}/", response=DrawGraphOut)
def draw_graph(request, slug: str, year: int, draw_slug: str):
    edition = _get_visible_edition_or_404(request, slug, year)
    authenticated = is_authenticated_request(request)

    draw = get_object_or_404(
        Draw.objects.select_related("parent_draw").prefetch_related(
            "rounds",
            Prefetch(
                "entrants",
                queryset=DrawEntrant.objects.select_related(
                    "feeder_match__round",
                    "feeder_eligible_entrant",
                )
                .prefetch_related(
                    Prefetch(
                        "members",
                        queryset=DrawEntrantMember.objects.select_related(
                            "competitor__ladder_player"
                        ),
                    ),
                    "feeder_match__entrant_a__members__competitor",
                    "feeder_match__entrant_b__members__competitor",
                    "feeder_eligible_entrant__members__competitor",
                )
                .order_by("seed", "id"),
            ),
            Prefetch(
                "matches",
                queryset=TournamentMatch.objects.select_related(
                    "round",
                    "draw__edition__competition",
                    "draw__edition__handicap_ruleset",
                ).order_by(
                    "round__round_number", "position_in_round"
                ),
            ),
        ),
        edition=edition,
        slug=draw_slug,
    )

    ruleset_summary = None
    if edition.handicap_ruleset is not None:
        rs = edition.handicap_ruleset
        ruleset_summary = {
            "id": rs.id,
            "name": rs.name,
            "year": rs.year,
            "mixed_uses_women_table": bool(rs.mixed_uses_women_table),
            "notes": rs.notes,
        }

    rounds_out = [
        {
            "id": r.id,
            "round_number": r.round_number,
            "name": r.name,
            "deadline_date": r.deadline_date,
        }
        for r in draw.rounds.all()
    ]

    entrants_out = []
    for ent in draw.entrants.all():
        members_out = serialize_entrant_members(ent, authenticated=authenticated)
        entrants_out.append(
            {
                "id": ent.id,
                "seed": ent.seed,
                "effective_grade": ent.effective_grade,
                "is_bye": bool(ent.is_bye),
                "is_pending_feeder": bool(
                    ent.feeder_match_id is not None
                    and not ent.is_bye
                    and len(members_out) == 0
                ),
                "display_label": format_entrant_label(
                    ent, authenticated=authenticated
                ),
                "pair_key": ent.pair_key,
                "members": members_out,
            }
        )

    total_rounds = (
        max((r.round_number for r in draw.rounds.all()), default=0) or None
    )
    matches_out = [
        {
            "id": m.id,
            "source_key": m.source_key,
            "round_id": m.round_id,
            "round_number": m.round.round_number,
            "position_in_round": m.position_in_round,
            "entrant_a_id": m.entrant_a_id,
            "entrant_b_id": m.entrant_b_id,
            "winner_id": m.winner_id,
            "source_match_a_id": m.source_match_a_id,
            "source_match_b_id": m.source_match_b_id,
            "outcome_type": m.outcome_type,
            "sets": m.sets_json or [],
            "raw_score": m.raw_score,
            "handicap_snapshot": m.handicap_snapshot_json,
            "played_at": m.played_at,
            "scheduled_court": m.scheduled_court or "",
            "scheduled_start_time": (
                m.scheduled_start_time.strftime("%H:%M")
                if m.scheduled_start_time is not None
                else None
            ),
            "schedule_slot_order": m.schedule_slot_order,
            "schedule_note": m.schedule_note or "",
            "third_set_format": resolve_match_third_set_format(
                m, total_rounds=total_rounds
            ),
        }
        for m in draw.matches.all()
    ]

    return {
        "edition": _serialize_edition_summary(edition),
        "draw": {
            "id": draw.id,
            "slug": draw.slug,
            "name": draw.name,
            "gender_category": draw.gender_category,
            "is_doubles": bool(draw.is_doubles),
            "draw_format": draw.draw_format,
            "draw_size": draw.draw_size,
            "is_plate": bool(draw.is_plate),
            "parent_draw_slug": (
                draw.parent_draw.slug if draw.parent_draw_id else None
            ),
            "champion_entrant_id": draw.champion_entrant_id,
            "runner_up_entrant_id": draw.runner_up_entrant_id,
        },
        "handicap_ruleset": ruleset_summary,
        "is_authenticated_view": authenticated,
        "rounds": rounds_out,
        "entrants": entrants_out,
        "matches": matches_out,
    }


@router.get("/{slug}/{int:year}/ratings/", response=EditionRatingsOut)
def edition_ratings(request, slug: str, year: int):
    edition = _get_visible_edition_or_404(request, slug, year)
    authenticated = is_authenticated_request(request)

    ratings = list(
        edition.ratings.select_related("competitor", "competitor_a", "competitor_b")
    )

    grouped: dict[str, list[dict]] = {"men": [], "women": [], "mixed": []}
    for r in ratings:
        if r.category == EditionRating.Category.MIXED:
            ref_a = (
                serialize_competitor_ref(r.competitor_a, authenticated=authenticated)
                if r.competitor_a
                else None
            )
            ref_b = (
                serialize_competitor_ref(r.competitor_b, authenticated=authenticated)
                if r.competitor_b
                else None
            )
            parts = [ref["display_name"] for ref in (ref_a, ref_b) if ref]
            label = " & ".join(parts)
            item = {
                "id": r.id,
                "category": r.category,
                "grade": r.grade,
                "competitor": None,
                "competitor_a": ref_a,
                "competitor_b": ref_b,
                "display_label": label,
                "notes": r.notes,
            }
        else:
            ref = (
                serialize_competitor_ref(r.competitor, authenticated=authenticated)
                if r.competitor
                else None
            )
            item = {
                "id": r.id,
                "category": r.category,
                "grade": r.grade,
                "competitor": ref,
                "competitor_a": None,
                "competitor_b": None,
                "display_label": ref["display_name"] if ref else "",
                "notes": r.notes,
            }
        grouped.setdefault(r.category, []).append(item)

    for cat in ("men", "women", "mixed"):
        grouped[cat].sort(
            key=lambda x: (
                GRADE_RANK.get(x["grade"], 999),
                x["display_label"].lower(),
            )
        )

    ruleset_detail = None
    if edition.handicap_ruleset is not None:
        rs = edition.handicap_ruleset
        ruleset_detail = {
            "id": rs.id,
            "name": rs.name,
            "year": rs.year,
            "mixed_uses_women_table": bool(rs.mixed_uses_women_table),
            "notes": rs.notes,
            "grade_scale": list(GRADE_SCALE),
            "men_mixed_table": rs.men_mixed_table_json or {},
            "women_table": rs.women_table_json or {},
            "doubles_combined_table": rs.doubles_combined_table_json or {},
        }

    return {
        "edition": _serialize_edition_summary(edition),
        "is_authenticated_view": authenticated,
        "men": grouped["men"],
        "women": grouped["women"],
        "mixed": grouped["mixed"],
        "handicap_ruleset": ruleset_detail,
    }


@router.get("/{slug}/{int:year}/handicap-calc/", response=HandicapCalcOut)
def handicap_calculator(
    request,
    slug: str,
    year: int,
    category: str = "men",
    is_doubles: bool = False,
    side_a_grades: str | None = None,
    side_b_grades: str | None = None,
    side_a_competitors: str | None = None,
    side_b_competitors: str | None = None,
):
    edition = _get_visible_edition_or_404(request, slug, year)
    if edition.handicap_ruleset is None:
        raise HttpError(
            400, f"Edition '{edition.name}' does not have a handicap ruleset configured."
        )

    authenticated = is_authenticated_request(request)
    use_competitors = bool(side_a_competitors or side_b_competitors)
    use_grades = bool(side_a_grades or side_b_grades)

    if use_competitors and use_grades:
        raise HttpError(
            400,
            "Provide either grade parameters (side_a_grades/side_b_grades) OR "
            "competitor parameters (side_a_competitors/side_b_competitors), not both.",
        )
    if not use_competitors and not use_grades:
        raise HttpError(
            400,
            "Provide side_a_grades & side_b_grades (or side_a_competitors & side_b_competitors).",
        )

    side_a_labels = None
    side_b_labels = None

    try:
        if use_competitors:
            a_ids = _parse_csv_ints(side_a_competitors, "side_a_competitors")
            b_ids = _parse_csv_ints(side_b_competitors, "side_b_competitors")
            result = calculate_handicap_for_competitors(
                edition=edition,
                category=category,
                is_doubles=is_doubles,
                side_a_competitor_ids=a_ids,
                side_b_competitor_ids=b_ids,
            )
            comps_map = {
                c.id: c
                for c in Competitor.objects.filter(id__in=set(a_ids + b_ids))
            }
            side_a_labels = [
                format_competitor_name(comps_map[cid], authenticated=authenticated)
                for cid in a_ids
                if cid in comps_map
            ]
            side_b_labels = [
                format_competitor_name(comps_map[cid], authenticated=authenticated)
                for cid in b_ids
                if cid in comps_map
            ]
        else:
            result = calculate_handicap(
                ruleset=edition.handicap_ruleset,
                category=category,
                is_doubles=is_doubles,
                side_a_grades=_parse_csv_strings(side_a_grades),
                side_b_grades=_parse_csv_strings(side_b_grades),
            )
    except HandicapCalculationError as exc:
        raise HttpError(400, str(exc)) from exc

    payload = result.to_dict()
    payload["side_a_labels"] = side_a_labels
    payload["side_b_labels"] = side_b_labels
    return payload


@router.get("/{slug}/{int:year}/finals/", response=FinalsOrderOfPlayOut)
def edition_finals_order_of_play(request, slug: str, year: int):
    edition = _get_visible_edition_or_404(request, slug, year)
    authenticated = is_authenticated_request(request)
    return build_public_finals_schedule(edition, authenticated=authenticated)


@router.get("/{slug}/{int:year}/finals/schedule.png", include_in_schema=False)
def edition_finals_schedule_png(
    request,
    slug: str,
    year: int,
    names: Literal["initial", "first"] = "initial",
    v: str | None = None,
):
    edition = _get_visible_edition_or_404(request, slug, year)
    privacy_mode = normalize_privacy_mode(names)
    # ALWAYS privacy-safe — never expose full surnames in rendered images.
    payload = build_public_finals_schedule(
        edition,
        authenticated=False,
        privacy_mode_override=privacy_mode,
    )
    png_bytes, _, _ = render_finals_schedule_png(
        payload,
        theme_accent=edition.competition.accent_color or "",
    )
    resp = HttpResponse(png_bytes, content_type="image/png")
    resp["Cache-Control"] = "no-cache, no-store, must-revalidate, max-age=0"
    resp["Pragma"] = "no-cache"
    resp["Expires"] = "0"
    resp["Cross-Origin-Resource-Policy"] = "cross-origin"
    resp["Content-Disposition"] = (
        f'inline; filename="{edition.competition.slug}-{edition.year}-finals-order-of-play.png"'
    )
    return resp


@router.get("/{slug}/{int:year}/finals/live/", include_in_schema=False)
def edition_finals_live_html(
    request,
    slug: str,
    year: int,
    names: Literal["initial", "first"] = "initial",
    embed: bool = False,
):
    edition = _get_visible_edition_or_404(request, slug, year)
    privacy_mode = normalize_privacy_mode(names)
    names_q = privacy_query_param(privacy_mode)
    # ALWAYS privacy-safe — never expose full surnames on public live/embed pages.
    payload = build_public_finals_schedule(
        edition,
        authenticated=False,
        privacy_mode_override=privacy_mode,
    )
    _, img_w, img_h = render_finals_schedule_png(
        payload,
        theme_accent=edition.competition.accent_color or "",
    )
    img_qs = urlencode({"names": names_q, "v": payload["schedule_version"]})
    live_image_url = request.build_absolute_uri(
        f"/v1/competitions/{edition.competition.slug}/{edition.year}/finals/schedule.png?{img_qs}"
    )
    safe_origin = resolve_safe_app_origin(request)
    app_finals_url = (
        f"{safe_origin}/competitions/{edition.competition.slug}/{edition.year}/finals"
    )
    html = render_finals_live_html_page(
        payload,
        live_image_url=live_image_url,
        image_width=img_w,
        image_height=img_h,
        app_finals_url=app_finals_url,
        embed=bool(embed),
    )
    resp = HttpResponse(html, content_type="text/html; charset=utf-8")
    resp["Cache-Control"] = "no-cache, no-store, must-revalidate, max-age=0"
    resp["Pragma"] = "no-cache"
    resp["Expires"] = "0"
    resp.xframe_options_exempt = True
    return resp
