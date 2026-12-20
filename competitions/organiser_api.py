from typing import Literal

from django.db import transaction
from django.db.models import Count, Prefetch, Q
from django.http import HttpResponse
from django.shortcuts import get_object_or_404
from django.utils import timezone
from ninja import Router
from ninja.errors import HttpError

from api.auth import JWTAuth
from competitions.importers.scores import parse_tennis_score
from competitions.models import (
    Competition,
    CompetitionEdition,
    Competitor,
    Draw,
    DrawEntrant,
    DrawEntrantMember,
    EditionRating,
    HandicapRuleSet,
    Round,
    TournamentMatch,
)
from competitions.normalization import clean_display_name, normalize_name
from competitions.permissions import (
    can_manage_competition,
    require_any_competition_organiser,
    require_competition_organiser,
)
from competitions.privacy import (
    format_competitor_name,
    format_entrant_label,
)
from competitions.schemas import (
    OrganiserBulkApplyIn,
    OrganiserBulkApplyOut,
    OrganiserCompetitionsListOut,
    OrganiserCompetitorCreateIn,
    OrganiserCompetitorOut,
    OrganiserCompetitorUpdateIn,
    OrganiserCsvCommitIn,
    OrganiserCsvCommitOut,
    OrganiserCsvPreviewIn,
    OrganiserCsvPreviewOut,
    OrganiserDrawEntrantOptionOut,
    OrganiserDrawMatchesOut,
    OrganiserEditionCreateIn,
    OrganiserEditionsListOut,
    OrganiserEditionUpdateIn,
    OrganiserEntrantActionOut,
    OrganiserEntrantUpdateIn,
    OrganiserFinalsExportOut,
    OrganiserFinalsScheduleOut,
    OrganiserFinalsScheduleUpdateIn,
    OrganiserGenerateBracketIn,
    OrganiserGenerateBracketOut,
    OrganiserGeneratePlateIn,
    OrganiserGeneratePlateOut,
    OrganiserManualEntryIn,
    OrganiserManualEntryOut,
    OrganiserManualPairIn,
    OrganiserMatchUpdateIn,
    OrganiserMatchUpdateOut,
    OrganiserPairDrawOut,
    OrganiserPeopleSearchOut,
    OrganiserPlatePreviewOut,
    OrganiserRandomPairIn,
    OrganiserRatingUpsertIn,
    OrganiserRatingUpsertOut,
    OrganiserRoundUpdateIn,
    OrganiserRoundUpdateOut,
    OrganiserUnpairOut,
    OrganiserWorkspaceOut,
)
from competitions.services.brookside_2026_tables import (
    GRADE_SCALE,
    TBC_GRADE,
    VALID_GRADES,
)
from competitions.services.draw_builder import (
    _load_draw_competitor_context,
    generate_knockout_bracket,
    pair_draw_entrants_manually,
    pair_draw_entrants_randomly,
    serialize_draw_entrant,
    unpair_draw_entrant,
)
from competitions.services.entries import (
    CANONICAL_EVENTS,
    commit_csv_entries,
    preview_csv_entries,
    propagate_match_winner,
    resolve_or_create_competitor,
    search_organiser_people,
    sync_draw_entrant_grades_for_edition,
    withdraw_or_delete_entrant,
)
from competitions.services.excel_export import render_edition_excel_bytes
from competitions.services.finals_schedule import (
    build_finals_export_bundle,
    build_organiser_finals_schedule,
    normalize_privacy_mode,
    save_organiser_finals_schedule,
)
from competitions.services.handicap_engine import (
    _resolve_genders_for_competitors,
    build_edition_organiser_workspace,
    is_tbc_competitor,
)
from competitions.services.notifications import (
    capture_match_notification_context,
    notify_draws_published,
    notify_tournament_match_decided,
)
from competitions.services.plate_builder import (
    compute_match_handicap_snapshot,
    generate_plate_draw,
    preview_plate_candidates,
)
from competitions.services.rules import (
    edition_uses_handicap,
    normalize_rules_config,
    serialize_edition_rules_config,
)

organiser_router = Router(auth=JWTAuth())


def _resolve_handicap_competition(competition_slug: str | None = None) -> Competition:
    if competition_slug:
        return get_object_or_404(
            Competition,
            slug=competition_slug,
            competition_type=Competition.CompetitionType.HANDICAP,
        )
    comp = (
        Competition.objects.filter(competition_type=Competition.CompetitionType.HANDICAP)
        .order_by("id")
        .first()
    )
    if comp is None:
        raise HttpError(404, "No handicap competition configured.")
    return comp


def _get_competition_by_slug(competition_slug: str) -> Competition:
    return get_object_or_404(Competition, slug=competition_slug)


def _get_edition_for_competition(comp: Competition, year: int) -> CompetitionEdition:
    return get_object_or_404(
        CompetitionEdition.objects.select_related("competition", "handicap_ruleset"),
        competition=comp,
        year=year,
    )


def _get_handicap_edition(
    request, year: int, competition_slug: str | None = None
) -> CompetitionEdition:
    comp = _resolve_handicap_competition(competition_slug)
    require_competition_organiser(request, comp)
    return _get_edition_for_competition(comp, year)


def _get_scoped_edition(
    request, competition_slug: str, year: int
) -> CompetitionEdition:
    comp = _get_competition_by_slug(competition_slug)
    require_competition_organiser(request, comp)
    return _get_edition_for_competition(comp, year)


def _validate_grade_input(raw_grade: str | None) -> str:
    cleaned = str(raw_grade or "").strip().upper().replace(" ", "")
    if not cleaned:
        return TBC_GRADE
    if cleaned in {"A*", "A+"}:
        return "A"
    if cleaned not in VALID_GRADES:
        raise HttpError(
            400,
            f"Invalid grade {raw_grade!r}. Expected one of {', '.join(GRADE_SCALE)} or {TBC_GRADE}.",
        )
    return cleaned


def _user_display_label(user) -> str | None:
    if user is None:
        return None
    full = f"{getattr(user, 'first_name', '')} {getattr(user, 'last_name', '')}".strip()
    return full or getattr(user, "email", None) or getattr(user, "username", None)


def _serialize_edition_summary_dict(ed: CompetitionEdition) -> dict:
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


def _serialize_match_queue_item(m: TournamentMatch) -> dict:
    ent_a = m.entrant_a
    ent_b = m.entrant_b
    missing_winner = m.winner_id is None
    a_pending = bool(
        ent_a
        and ent_a.feeder_match_id is not None
        and not ent_a.is_bye
        and not list(ent_a.members.all())
    )
    b_pending = bool(
        ent_b
        and ent_b.feeder_match_id is not None
        and not ent_b.is_bye
        and not list(ent_b.members.all())
    )
    awaiting_feeder = bool(
        m.entrant_a_id is None
        or m.entrant_b_id is None
        or a_pending
        or b_pending
    )
    return {
        "match_id": m.id,
        "draw_id": m.draw_id,
        "draw_slug": m.draw.slug,
        "draw_name": m.draw.name,
        "round_number": m.round.round_number,
        "round_name": m.round.name,
        "round_deadline_date": m.round.deadline_date,
        "position_in_round": m.position_in_round,
        "source_key": m.source_key,
        "entrant_a_id": m.entrant_a_id,
        "entrant_a_label": (
            format_entrant_label(ent_a, authenticated=True)
            if ent_a is not None
            else "TBD"
        ),
        "entrant_a_grade": ent_a.effective_grade if ent_a else "",
        "entrant_b_id": m.entrant_b_id,
        "entrant_b_label": (
            format_entrant_label(ent_b, authenticated=True)
            if ent_b is not None
            else "TBD"
        ),
        "entrant_b_grade": ent_b.effective_grade if ent_b else "",
        "winner_id": m.winner_id,
        "outcome_type": m.outcome_type,
        "raw_score": m.raw_score or "",
        "sets": m.sets_json or [],
        "played_at": m.played_at,
        "scheduled_court": m.scheduled_court or "",
        "scheduled_start_time": (
            m.scheduled_start_time.strftime("%H:%M")
            if m.scheduled_start_time is not None
            else None
        ),
        "schedule_slot_order": m.schedule_slot_order,
        "schedule_note": m.schedule_note or "",
        "notes": m.notes or "",
        "queue_reason": (
            "unrecorded_winner"
            if missing_winner
            else (
                "missing_score"
                if (
                    m.outcome_type == TournamentMatch.OutcomeType.COMPLETED
                    and (not (m.raw_score or "").strip() or not (m.sets_json or []))
                )
                else "complete"
            )
        ),
        "awaiting_feeder": awaiting_feeder,
    }


def _list_editions_for_competition(comp: Competition) -> dict:
    editions = list(
        comp.editions.select_related("competition", "handicap_ruleset")
        .annotate(
            ratings_count=Count("ratings", distinct=True),
            draws_count=Count("draws", distinct=True),
        )
        .order_by("-year")
    )
    edition_ids = [ed.id for ed in editions]
    hc_edition_ids = [ed.id for ed in editions if edition_uses_handicap(ed)]
    non_hc_edition_ids = [ed.id for ed in editions if not edition_uses_handicap(ed)]

    tbc_counts_by_ed: dict[int, int] = {eid: 0 for eid in edition_ids}
    unplayed_by_ed: dict[int, int] = {eid: 0 for eid in edition_ids}
    missing_scores_by_ed: dict[int, int] = {eid: 0 for eid in edition_ids}

    if hc_edition_ids:
        for ed_id, cnt in (
            DrawEntrant.objects.filter(draw__edition_id__in=hc_edition_ids, is_bye=False)
            .exclude(feeder_match__isnull=False, members__isnull=True)
            .filter(
                Q(effective_grade="")
                | Q(effective_grade="TBC")
                | Q(members__competitor__isnull=True)
                | Q(members__competitor__first_name__iexact="TBC")
                | Q(raw_label__icontains="TBC")
            )
            .values("draw__edition_id")
            .annotate(c=Count("id", distinct=True))
            .values_list("draw__edition_id", "c")
        ):
            tbc_counts_by_ed[ed_id] = int(cnt)

    if non_hc_edition_ids:
        for ed_id, cnt in (
            DrawEntrant.objects.filter(
                draw__edition_id__in=non_hc_edition_ids, is_bye=False
            )
            .exclude(feeder_match__isnull=False, members__isnull=True)
            .filter(
                Q(members__competitor__isnull=True)
                | Q(members__competitor__first_name__iexact="TBC")
                | Q(raw_label__icontains="TBC")
            )
            .values("draw__edition_id")
            .annotate(c=Count("id", distinct=True))
            .values_list("draw__edition_id", "c")
        ):
            tbc_counts_by_ed[ed_id] = int(cnt)

    if edition_ids:
        for ed_id, cnt in (
            TournamentMatch.objects.filter(
                draw__edition_id__in=edition_ids,
                winner__isnull=True,
            )
            .exclude(outcome_type=TournamentMatch.OutcomeType.BYE)
            .exclude(entrant_a__is_bye=True)
            .exclude(entrant_b__is_bye=True)
            .values("draw__edition_id")
            .annotate(c=Count("id"))
            .values_list("draw__edition_id", "c")
        ):
            unplayed_by_ed[ed_id] = int(cnt)

        for ed_id, cnt in (
            TournamentMatch.objects.filter(
                draw__edition_id__in=edition_ids,
                winner__isnull=False,
                outcome_type=TournamentMatch.OutcomeType.COMPLETED,
                raw_score="",
            )
            .values("draw__edition_id")
            .annotate(c=Count("id"))
            .values_list("draw__edition_id", "c")
        ):
            missing_scores_by_ed[ed_id] = int(cnt)

    rulesets = (
        list(HandicapRuleSet.objects.order_by("-year", "name"))
        if comp.competition_type == Competition.CompetitionType.HANDICAP
        else []
    )

    return {
        "competition_slug": comp.slug,
        "competition_name": comp.name,
        "competition_type": comp.competition_type,
        "editions": [
            {
                "id": ed.id,
                "competition_slug": comp.slug,
                "competition_name": comp.name,
                "competition_type": comp.competition_type,
                "year": ed.year,
                "slug": ed.slug,
                "name": ed.name,
                "start_date": ed.start_date,
                "end_date": ed.end_date,
                "finals_day_notes": ed.finals_day_notes or "",
                "status": ed.status,
                "is_public": bool(ed.is_public),
                "handicap_ruleset_id": ed.handicap_ruleset_id,
                "notes": ed.notes or "",
                "rules_config": serialize_edition_rules_config(ed),
                "ratings_count": int(ed.ratings_count or 0),
                "draws_count": int(ed.draws_count or 0),
                "tbc_entrants_count": tbc_counts_by_ed.get(ed.id, 0),
                "unplayed_matches_count": unplayed_by_ed.get(ed.id, 0),
                "missing_scores_count": missing_scores_by_ed.get(ed.id, 0),
            }
            for ed in editions
        ],
        "rulesets": [
            {
                "id": rs.id,
                "name": rs.name,
                "year": rs.year,
                "mixed_uses_women_table": bool(rs.mixed_uses_women_table),
                "notes": rs.notes or "",
            }
            for rs in rulesets
        ],
    }


def _create_edition_for_competition(
    comp: Competition, body: OrganiserEditionCreateIn
) -> CompetitionEdition:
    if body.year < 1900 or body.year > 2100:
        raise HttpError(400, f"Invalid edition year: {body.year}.")
    if body.status not in CompetitionEdition.Status.values:
        raise HttpError(
            400,
            f"Invalid status {body.status!r}. Expected one of {', '.join(CompetitionEdition.Status.values)}.",
        )
    if CompetitionEdition.objects.filter(competition=comp, year=body.year).exists():
        raise HttpError(409, f"{comp.name} {body.year} already exists.")
    if body.start_date and body.end_date and body.end_date < body.start_date:
        raise HttpError(400, "End date cannot be before start date.")

    is_handicap_comp = comp.competition_type == Competition.CompetitionType.HANDICAP
    ruleset = None
    if body.handicap_ruleset_id is not None:
        ruleset = get_object_or_404(HandicapRuleSet, pk=body.handicap_ruleset_id)
    elif is_handicap_comp:
        ruleset = HandicapRuleSet.objects.order_by("-year", "id").first()

    rules_config: dict = {}
    if not is_handicap_comp and ruleset is None:
        if body.rules_config is not None:
            try:
                rules_config = normalize_rules_config(body.rules_config.model_dump())
            except ValueError as exc:
                raise HttpError(400, str(exc)) from exc
        elif body.copy_rules_from_previous:
            prev_ed = (
                CompetitionEdition.objects.filter(competition=comp, year__lt=body.year)
                .exclude(rules_config={})
                .order_by("-year")
                .first()
            )
            if prev_ed and prev_ed.rules_config:
                rules_config = normalize_rules_config(prev_ed.rules_config)
        if not rules_config:
            rules_config = normalize_rules_config({})

    return CompetitionEdition.objects.create(
        competition=comp,
        year=body.year,
        slug=str(body.year),
        name=(body.name or f"{comp.name} {body.year}").strip(),
        start_date=body.start_date,
        end_date=body.end_date,
        finals_day_notes=(body.finals_day_notes or "").strip(),
        status=body.status,
        is_public=bool(body.is_public),
        handicap_ruleset=ruleset,
        notes=body.notes or "",
        rules_config=rules_config,
    )


def _update_edition_impl(
    edition: CompetitionEdition, body: OrganiserEditionUpdateIn
) -> dict:
    was_public = bool(edition.is_public)
    prev_status = edition.status
    fields = body.model_fields_set
    updated_fields: list[str] = []

    if "name" in fields and body.name is not None:
        cleaned = body.name.strip()
        if not cleaned:
            raise HttpError(400, "Edition name cannot be empty.")
        edition.name = cleaned
        updated_fields.append("name")
    if "status" in fields and body.status is not None:
        if body.status not in CompetitionEdition.Status.values:
            raise HttpError(
                400,
                f"Invalid status {body.status!r}. Expected one of {', '.join(CompetitionEdition.Status.values)}.",
            )
        edition.status = body.status
        updated_fields.append("status")
    if "is_public" in fields and body.is_public is not None:
        edition.is_public = bool(body.is_public)
        updated_fields.append("is_public")
    if "start_date" in fields:
        edition.start_date = body.start_date
        updated_fields.append("start_date")
    if "end_date" in fields:
        edition.end_date = body.end_date
        updated_fields.append("end_date")
    if "finals_day_notes" in fields and body.finals_day_notes is not None:
        edition.finals_day_notes = body.finals_day_notes.strip()
        updated_fields.append("finals_day_notes")
    if "handicap_ruleset_id" in fields:
        if body.handicap_ruleset_id is not None:
            edition.handicap_ruleset = get_object_or_404(
                HandicapRuleSet, pk=body.handicap_ruleset_id
            )
        else:
            edition.handicap_ruleset = None
        updated_fields.append("handicap_ruleset")
    if "notes" in fields and body.notes is not None:
        edition.notes = body.notes
        updated_fields.append("notes")
    if "rules_config" in fields and body.rules_config is not None:
        if edition_uses_handicap(edition):
            raise HttpError(
                400, "Custom match rules_config does not apply to handicap editions."
            )
        try:
            edition.rules_config = normalize_rules_config(body.rules_config.model_dump())
        except ValueError as exc:
            raise HttpError(400, str(exc)) from exc
        updated_fields.append("rules_config")

    if edition.start_date and edition.end_date and edition.end_date < edition.start_date:
        raise HttpError(400, "End date cannot be before start date.")

    if updated_fields:
        edition.save(update_fields=[*updated_fields, "updated_at"])
        if edition.is_public and (not was_public or prev_status != edition.status):
            notify_draws_published(edition)

    return _serialize_edition_summary_dict(edition)


def _get_workspace_impl(edition: CompetitionEdition) -> dict:
    workspace = build_edition_organiser_workspace(edition)

    ruleset_detail = None
    if edition.handicap_ruleset is not None:
        rs = edition.handicap_ruleset
        ruleset_detail = {
            "id": rs.id,
            "name": rs.name,
            "year": rs.year,
            "mixed_uses_women_table": bool(rs.mixed_uses_women_table),
            "notes": rs.notes or "",
            "grade_scale": list(GRADE_SCALE),
            "men_mixed_table": rs.men_mixed_table_json or {},
            "women_table": rs.women_table_json or {},
            "doubles_combined_table": rs.doubles_combined_table_json or {},
        }

    return {
        "edition": _serialize_edition_summary_dict(edition),
        "handicap_ruleset": ruleset_detail,
        **workspace,
    }


def _upsert_rating_impl(
    actor, edition: CompetitionEdition, body: OrganiserRatingUpsertIn
) -> dict:
    if not edition_uses_handicap(edition):
        raise HttpError(400, "Ratings only apply to handicap editions.")
    cat = (body.category or "").strip().lower()
    if cat not in EditionRating.Category.values:
        raise HttpError(
            400,
            f"Invalid category {body.category!r}. Expected 'men', 'women', or 'mixed'.",
        )

    final_grade = _validate_grade_input(body.grade)
    suggested_grade = (
        _validate_grade_input(body.suggested_grade) if body.suggested_grade else ""
    )
    now_ts = timezone.now()

    with transaction.atomic():
        if cat == EditionRating.Category.MIXED:
            if body.competitor_a_id is None or body.competitor_b_id is None:
                raise HttpError(
                    400, "Mixed rating requires competitor_a_id and competitor_b_id."
                )
            if body.competitor_a_id == body.competitor_b_id:
                raise HttpError(400, "Mixed rating requires two distinct competitors.")
            ca = get_object_or_404(Competitor, pk=body.competitor_a_id)
            cb = get_object_or_404(Competitor, pk=body.competitor_b_id)
            low_c, high_c = (ca, cb) if ca.id < cb.id else (cb, ca)
            rating_obj, _ = EditionRating.objects.update_or_create(
                edition=edition,
                category=EditionRating.Category.MIXED,
                competitor_a=low_c,
                competitor_b=high_c,
                defaults={
                    "grade": final_grade,
                    "suggested_grade": suggested_grade,
                    "override_reason": body.override_reason or "",
                    "notes": body.notes or "",
                    "overridden_by": actor,
                    "overridden_at": now_ts,
                },
            )
            updated_entrants = (
                sync_draw_entrant_grades_for_edition(
                    edition, mixed_pair=(low_c.id, high_c.id)
                )
                if body.sync_draw_entrants
                else 0
            )
        else:
            if body.competitor_id is None:
                raise HttpError(400, f"{cat.title()} rating requires competitor_id.")
            comp = get_object_or_404(Competitor, pk=body.competitor_id)
            rating_obj, _ = EditionRating.objects.update_or_create(
                edition=edition,
                category=cat,
                competitor=comp,
                defaults={
                    "grade": final_grade,
                    "suggested_grade": suggested_grade,
                    "override_reason": body.override_reason or "",
                    "notes": body.notes or "",
                    "overridden_by": actor,
                    "overridden_at": now_ts,
                },
            )
            updated_entrants = (
                sync_draw_entrant_grades_for_edition(edition, competitor_ids={comp.id})
                if body.sync_draw_entrants
                else 0
            )

    return {
        "rating_id": rating_obj.id,
        "category": rating_obj.category,
        "final_grade": rating_obj.grade,
        "suggested_grade": rating_obj.suggested_grade or "",
        "override_reason": rating_obj.override_reason or "",
        "notes": rating_obj.notes or "",
        "overridden_by": _user_display_label(actor),
        "overridden_at": rating_obj.overridden_at,
        "updated_entrants_count": updated_entrants,
    }


def _bulk_apply_ratings_impl(
    actor, edition: CompetitionEdition, body: OrganiserBulkApplyIn
) -> dict:
    if not edition_uses_handicap(edition):
        raise HttpError(400, "Ratings only apply to handicap editions.")
    allowed_confs = {c.strip().lower() for c in (body.confidence_levels or ["high"])}
    allowed_cats = (
        {c.strip().lower() for c in body.categories}
        if body.categories
        else {"men", "women", "mixed"}
    )

    workspace = build_edition_organiser_workspace(edition)
    applied = 0
    skipped = 0
    now_ts = timezone.now()

    with transaction.atomic():
        for row in workspace["ratings_review"]:
            if row["category"] not in allowed_cats:
                continue
            sugg_grade = row["suggested_grade"]
            if not sugg_grade or sugg_grade == TBC_GRADE:
                skipped += 1
                continue
            if row["confidence"] not in allowed_confs:
                skipped += 1
                continue
            if not body.overwrite_existing and (
                row["final_grade"] != TBC_GRADE or row["is_overridden"]
            ):
                skipped += 1
                continue

            if row["category"] == EditionRating.Category.MIXED:
                ca_id = row["competitor_a"]["id"]
                cb_id = row["competitor_b"]["id"]
                low_id, high_id = sorted((ca_id, cb_id))
                EditionRating.objects.update_or_create(
                    edition=edition,
                    category=EditionRating.Category.MIXED,
                    competitor_a_id=low_id,
                    competitor_b_id=high_id,
                    defaults={
                        "grade": sugg_grade,
                        "suggested_grade": sugg_grade,
                        "overridden_by": actor,
                        "overridden_at": now_ts,
                    },
                )
            else:
                comp_id = row["competitor"]["id"]
                EditionRating.objects.update_or_create(
                    edition=edition,
                    category=row["category"],
                    competitor_id=comp_id,
                    defaults={
                        "grade": sugg_grade,
                        "suggested_grade": sugg_grade,
                        "overridden_by": actor,
                        "overridden_at": now_ts,
                    },
                )
            applied += 1

        updated_entrants = sync_draw_entrant_grades_for_edition(edition)

    return {
        "applied_count": applied,
        "skipped_count": skipped,
        "updated_entrants_count": updated_entrants,
    }


def _delete_rating_impl(edition: CompetitionEdition, rating_id: int) -> dict:
    if not edition_uses_handicap(edition):
        raise HttpError(400, "Ratings only apply to handicap editions.")
    rating_obj = get_object_or_404(EditionRating, pk=rating_id, edition=edition)

    with transaction.atomic():
        if rating_obj.category == EditionRating.Category.MIXED:
            pair = (
                tuple(sorted((rating_obj.competitor_a_id, rating_obj.competitor_b_id)))
                if rating_obj.competitor_a_id and rating_obj.competitor_b_id
                else None
            )
            rating_obj.delete()
            updated_entrants = (
                sync_draw_entrant_grades_for_edition(edition, mixed_pair=pair)
                if pair
                else 0
            )
        else:
            cid = rating_obj.competitor_id
            rating_obj.delete()
            updated_entrants = (
                sync_draw_entrant_grades_for_edition(edition, competitor_ids={cid})
                if cid
                else 0
            )

    return {"deleted": True, "updated_entrants_count": updated_entrants}


def _add_manual_entry_impl(
    actor, edition: CompetitionEdition, body: OrganiserManualEntryIn
) -> dict:
    uses_hc = edition_uses_handicap(edition)
    cat = (body.category or "").strip().lower()
    if cat not in EditionRating.Category.values:
        raise HttpError(400, f"Invalid category {body.category!r}.")
    is_doubles = True if cat == "mixed" else bool(body.is_doubles)
    allowed_counts = {1, 2} if is_doubles else {1}

    grade = _validate_grade_input(body.grade) if uses_hc else ""
    member_gender = cat if cat in {"men", "women"} else ""

    with transaction.atomic():
        resolved_comps: list[Competitor] = []
        for cid in body.competitor_ids:
            comp, _ = resolve_or_create_competitor(
                competitor_id=cid, gender=member_gender
            )
            resolved_comps.append(comp)
        for lpid in body.ladder_player_ids:
            comp, _ = resolve_or_create_competitor(
                ladder_player_id=lpid, gender=member_gender
            )
            resolved_comps.append(comp)
        for np in body.new_players:
            raw_name = f"{np.first_name} {np.last_name}".strip()
            comp, _ = resolve_or_create_competitor(
                raw_name=raw_name,
                gender=np.gender or member_gender,
                club_team_tier=np.club_team_tier,
            )
            resolved_comps.append(comp)

        if len(resolved_comps) not in allowed_counts:
            expect_lbl = "1 or 2 competitors" if is_doubles else "1 competitor"
            raise HttpError(
                400,
                f"Expected {expect_lbl} for {cat} {'doubles' if is_doubles else 'singles'}, got {len(resolved_comps)}.",
            )
        if len(resolved_comps) == 2 and resolved_comps[0].id == resolved_comps[1].id:
            raise HttpError(
                400, "Doubles pair cannot reference the same competitor twice."
            )

        rating_obj = None
        if uses_hc:
            if cat == EditionRating.Category.MIXED:
                if len(resolved_comps) == 2:
                    low_c, high_c = (
                        (resolved_comps[0], resolved_comps[1])
                        if resolved_comps[0].id < resolved_comps[1].id
                        else (resolved_comps[1], resolved_comps[0])
                    )
                    rating_obj, _ = EditionRating.objects.update_or_create(
                        edition=edition,
                        category=EditionRating.Category.MIXED,
                        competitor_a=low_c,
                        competitor_b=high_c,
                        defaults={
                            "grade": grade,
                            "override_reason": body.override_reason or "",
                            "notes": body.notes or "",
                            "overridden_by": actor,
                            "overridden_at": timezone.now(),
                        },
                    )
                else:
                    comp = resolved_comps[0]
                    g = comp.gender
                    if g not in {"men", "women"}:
                        g = _resolve_genders_for_competitors(
                            {comp.id: comp},
                            list(edition.ratings.all()),
                            list(edition.draws.prefetch_related("entrants__members")),
                        ).get(comp.id, "")
                    if g in {"men", "women"}:
                        if not comp.gender:
                            comp.gender = g
                            comp.save(update_fields=["gender", "updated_at"])
                        if grade != TBC_GRADE or body.override_reason or body.notes:
                            rating_obj, _ = EditionRating.objects.update_or_create(
                                edition=edition,
                                category=g,
                                competitor=comp,
                                defaults={
                                    "grade": grade,
                                    "override_reason": body.override_reason or "",
                                    "notes": body.notes or "",
                                    "overridden_by": actor,
                                    "overridden_at": timezone.now(),
                                },
                            )
                        else:
                            rating_obj, _ = EditionRating.objects.get_or_create(
                                edition=edition,
                                category=g,
                                competitor=comp,
                                defaults={"grade": TBC_GRADE},
                            )
            elif len(resolved_comps) == 1:
                rating_obj, _ = EditionRating.objects.update_or_create(
                    edition=edition,
                    category=cat,
                    competitor=resolved_comps[0],
                    defaults={
                        "grade": grade,
                        "override_reason": body.override_reason or "",
                        "notes": body.notes or "",
                        "overridden_by": actor,
                        "overridden_at": timezone.now(),
                    },
                )
            else:
                for comp in resolved_comps:
                    EditionRating.objects.get_or_create(
                        edition=edition,
                        category=cat,
                        competitor=comp,
                        defaults={"grade": TBC_GRADE},
                    )

        entrant = None
        draw_slug = None
        if body.add_to_draw:
            event_key = (
                "mixed_doubles"
                if cat == "mixed"
                else f"{'mens' if cat == 'men' else 'womens'}_{'doubles' if is_doubles else 'singles'}"
            )
            event_meta = CANONICAL_EVENTS[event_key]
            target_slug = (body.draw_slug or event_meta["slug"]).strip()
            draw = Draw.objects.filter(edition=edition, slug=target_slug).first()
            if draw is None:
                draw = Draw.objects.create(
                    edition=edition,
                    name=event_meta["name"],
                    slug=target_slug,
                    gender_category=event_meta["gender_category"],
                    is_doubles=is_doubles,
                    draw_format=Draw.DrawFormat.KNOCKOUT,
                )
            draw_slug = draw.slug
            target_set = tuple(sorted(c.id for c in resolved_comps))
            for existing in draw.entrants.filter(is_bye=False).prefetch_related("members"):
                ex_set = tuple(
                    sorted(m.competitor_id for m in existing.members.all() if m.competitor_id)
                )
                if ex_set == target_set:
                    entrant = existing
                    break
            if entrant is None:
                raw_label = " & ".join(c.full_display_name for c in resolved_comps)
                if uses_hc:
                    init_grade = (
                        grade
                        if (not is_doubles or (cat == "mixed" and len(resolved_comps) == 2))
                        else TBC_GRADE
                    )
                else:
                    init_grade = ""
                entrant = DrawEntrant.objects.create(
                    draw=draw,
                    raw_label=raw_label[:255],
                    effective_grade=init_grade,
                )
                for slot_idx, comp in enumerate(resolved_comps, start=1):
                    DrawEntrantMember.objects.create(
                        entrant=entrant,
                        competitor=comp,
                        slot=slot_idx,
                        raw_name=comp.full_display_name[:150],
                    )
                entrant.recompute_pair_key(save=True)

        if uses_hc:
            sync_draw_entrant_grades_for_edition(
                edition, competitor_ids={c.id for c in resolved_comps}
            )
            if entrant is not None:
                entrant.refresh_from_db()

    return {
        "rating_id": rating_obj.id if rating_obj else None,
        "entrant_id": entrant.id if entrant else None,
        "draw_slug": draw_slug,
        "competitor_ids": [c.id for c in resolved_comps],
        "display_label": " & ".join(c.full_display_name for c in resolved_comps),
        "grade": entrant.effective_grade if entrant else grade,
    }


def _list_draw_matches_impl(edition: CompetitionEdition, draw_slug: str) -> dict:
    draw = get_object_or_404(
        Draw.objects.select_related("parent_draw", "edition__competition", "edition__handicap_ruleset").prefetch_related(
            "rounds",
            Prefetch(
                "entrants",
                queryset=DrawEntrant.objects.select_related(
                    "feeder_match__round",
                    "feeder_eligible_entrant",
                ).prefetch_related(
                    "members__competitor",
                    "feeder_match__entrant_a__members__competitor",
                    "feeder_match__entrant_b__members__competitor",
                    "feeder_eligible_entrant__members__competitor",
                ),
            ),
            Prefetch(
                "matches",
                queryset=TournamentMatch.objects.select_related(
                    "draw",
                    "round",
                    "entrant_a__feeder_match__round",
                    "entrant_a__feeder_eligible_entrant",
                    "entrant_b__feeder_match__round",
                    "entrant_b__feeder_eligible_entrant",
                ).prefetch_related(
                    "entrant_a__members__competitor",
                    "entrant_a__feeder_match__entrant_a__members__competitor",
                    "entrant_a__feeder_match__entrant_b__members__competitor",
                    "entrant_a__feeder_eligible_entrant__members__competitor",
                    "entrant_b__members__competitor",
                    "entrant_b__feeder_match__entrant_a__members__competitor",
                    "entrant_b__feeder_match__entrant_b__members__competitor",
                    "entrant_b__feeder_eligible_entrant__members__competitor",
                ),
            ),
        ),
        edition=edition,
        slug=draw_slug,
    )
    entrants = sorted(
        draw.entrants.all(),
        key=lambda e: (e.seed if e.seed is not None else 10**9, e.id or 0),
    )
    matches = sorted(
        draw.matches.all(),
        key=lambda m: (m.round.round_number, m.position_in_round),
    )
    matches_per_round: dict[int, int] = {}
    for m in matches:
        matches_per_round[m.round_id] = matches_per_round.get(m.round_id, 0) + 1
    rounds = sorted(draw.rounds.all(), key=lambda r: r.round_number)
    genders, single_grades = _load_draw_competitor_context(draw)
    uses_hc = edition_uses_handicap(edition)

    return {
        "draw": {
            "id": draw.id,
            "slug": draw.slug,
            "name": draw.name,
            "gender_category": draw.gender_category,
            "is_doubles": bool(draw.is_doubles),
            "is_plate": bool(draw.is_plate),
            "parent_draw_slug": (
                draw.parent_draw.slug if draw.parent_draw_id else None
            ),
            "draw_format": draw.draw_format,
            "draw_size": draw.draw_size,
            "entrants_count": sum(1 for e in entrants if not e.is_bye),
            "matches_count": len(matches),
        },
        "rounds": [
            {
                "id": r.id,
                "round_number": r.round_number,
                "name": r.name,
                "deadline_date": r.deadline_date,
                "matches_count": matches_per_round.get(r.id, 0),
            }
            for r in rounds
        ],
        "entrants": [
            serialize_draw_entrant(
                ent,
                genders=genders,
                single_grades=single_grades,
                uses_handicap=uses_hc,
            )
            for ent in entrants
        ],
        "matches": [_serialize_match_queue_item(m) for m in matches],
    }


@organiser_router.get("/competitions/", response=OrganiserCompetitionsListOut)
def list_organiser_competitions(request):
    actor = require_any_competition_organiser(request)
    comps = [
        {
            "id": comp.id,
            "slug": comp.slug,
            "name": comp.name,
            "competition_type": comp.competition_type,
            "accent_color": comp.accent_color or "",
        }
        for comp in Competition.objects.order_by("id")
        if can_manage_competition(actor, comp)
    ]
    return {"competitions": comps}


@organiser_router.get("/brookside/editions/", response=OrganiserEditionsListOut)
def list_organiser_editions(request, competition_slug: str | None = None):
    comp = _resolve_handicap_competition(competition_slug)
    require_competition_organiser(request, comp)
    return _list_editions_for_competition(comp)


@organiser_router.get(
    "/competitions/{competition_slug}/editions/",
    response=OrganiserEditionsListOut,
)
def list_competition_editions(request, competition_slug: str):
    comp = _get_competition_by_slug(competition_slug)
    require_competition_organiser(request, comp)
    return _list_editions_for_competition(comp)


@organiser_router.post("/brookside/editions/", response={201: dict})
def create_organiser_edition(request, body: OrganiserEditionCreateIn):
    comp = _resolve_handicap_competition(body.competition_slug)
    require_competition_organiser(request, comp)
    edition = _create_edition_for_competition(comp, body)
    return 201, _serialize_edition_summary_dict(edition)


@organiser_router.post(
    "/competitions/{competition_slug}/editions/",
    response={201: dict},
)
def create_competition_edition(
    request, competition_slug: str, body: OrganiserEditionCreateIn
):
    comp = _get_competition_by_slug(competition_slug)
    require_competition_organiser(request, comp)
    edition = _create_edition_for_competition(comp, body)
    return 201, _serialize_edition_summary_dict(edition)


@organiser_router.patch("/brookside/{year}/", response=dict)
def update_organiser_edition(
    request,
    year: int,
    body: OrganiserEditionUpdateIn,
    competition_slug: str | None = None,
):
    edition = _get_handicap_edition(request, year, competition_slug=competition_slug)
    return _update_edition_impl(edition, body)


@organiser_router.patch("/competitions/{competition_slug}/{year}/", response=dict)
def update_competition_edition(
    request,
    competition_slug: str,
    year: int,
    body: OrganiserEditionUpdateIn,
):
    edition = _get_scoped_edition(request, competition_slug, year)
    return _update_edition_impl(edition, body)


@organiser_router.get("/brookside/{year}/workspace/", response=OrganiserWorkspaceOut)
def get_organiser_workspace(
    request, year: int, competition_slug: str | None = None
):
    edition = _get_handicap_edition(request, year, competition_slug=competition_slug)
    return _get_workspace_impl(edition)


@organiser_router.get(
    "/competitions/{competition_slug}/{year}/workspace/",
    response=OrganiserWorkspaceOut,
)
def get_competition_workspace(request, competition_slug: str, year: int):
    edition = _get_scoped_edition(request, competition_slug, year)
    return _get_workspace_impl(edition)


@organiser_router.put("/brookside/{year}/ratings/", response=OrganiserRatingUpsertOut)
def upsert_organiser_rating(
    request,
    year: int,
    body: OrganiserRatingUpsertIn,
    competition_slug: str | None = None,
):
    edition = _get_handicap_edition(request, year, competition_slug=competition_slug)
    return _upsert_rating_impl(request.auth, edition, body)


@organiser_router.put(
    "/competitions/{competition_slug}/{year}/ratings/",
    response=OrganiserRatingUpsertOut,
)
def upsert_competition_rating(
    request,
    competition_slug: str,
    year: int,
    body: OrganiserRatingUpsertIn,
):
    edition = _get_scoped_edition(request, competition_slug, year)
    return _upsert_rating_impl(request.auth, edition, body)


@organiser_router.post(
    "/brookside/{year}/ratings/apply-suggestions/",
    response=OrganiserBulkApplyOut,
)
def bulk_apply_rating_suggestions(
    request,
    year: int,
    body: OrganiserBulkApplyIn,
    competition_slug: str | None = None,
):
    edition = _get_handicap_edition(request, year, competition_slug=competition_slug)
    return _bulk_apply_ratings_impl(request.auth, edition, body)


@organiser_router.post(
    "/competitions/{competition_slug}/{year}/ratings/apply-suggestions/",
    response=OrganiserBulkApplyOut,
)
def bulk_apply_competition_rating_suggestions(
    request,
    competition_slug: str,
    year: int,
    body: OrganiserBulkApplyIn,
):
    edition = _get_scoped_edition(request, competition_slug, year)
    return _bulk_apply_ratings_impl(request.auth, edition, body)


@organiser_router.delete("/brookside/{year}/ratings/{rating_id}/", response=dict)
def delete_organiser_rating(
    request,
    year: int,
    rating_id: int,
    competition_slug: str | None = None,
):
    edition = _get_handicap_edition(request, year, competition_slug=competition_slug)
    return _delete_rating_impl(edition, rating_id)


@organiser_router.delete(
    "/competitions/{competition_slug}/{year}/ratings/{rating_id}/",
    response=dict,
)
def delete_competition_rating(
    request,
    competition_slug: str,
    year: int,
    rating_id: int,
):
    edition = _get_scoped_edition(request, competition_slug, year)
    return _delete_rating_impl(edition, rating_id)


@organiser_router.post(
    "/brookside/{year}/entries/csv-preview/",
    response=OrganiserCsvPreviewOut,
)
def csv_preview_endpoint(
    request,
    year: int,
    body: OrganiserCsvPreviewIn,
    competition_slug: str | None = None,
):
    edition = _get_handicap_edition(request, year, competition_slug=competition_slug)
    try:
        return preview_csv_entries(
            edition=edition,
            event_key=body.event_key,
            csv_text=body.csv_text,
            mapping=body.mapping.model_dump() if body.mapping else None,
        )
    except ValueError as exc:
        raise HttpError(400, str(exc)) from exc


@organiser_router.post(
    "/competitions/{competition_slug}/{year}/entries/csv-preview/",
    response=OrganiserCsvPreviewOut,
)
def competition_csv_preview_endpoint(
    request,
    competition_slug: str,
    year: int,
    body: OrganiserCsvPreviewIn,
):
    edition = _get_scoped_edition(request, competition_slug, year)
    try:
        return preview_csv_entries(
            edition=edition,
            event_key=body.event_key,
            csv_text=body.csv_text,
            mapping=body.mapping.model_dump() if body.mapping else None,
        )
    except ValueError as exc:
        raise HttpError(400, str(exc)) from exc


@organiser_router.post(
    "/brookside/{year}/entries/csv-commit/",
    response=OrganiserCsvCommitOut,
)
def csv_commit_endpoint(
    request,
    year: int,
    body: OrganiserCsvCommitIn,
    competition_slug: str | None = None,
):
    edition = _get_handicap_edition(request, year, competition_slug=competition_slug)
    try:
        return commit_csv_entries(
            edition=edition,
            event_key=body.event_key,
            rows=[r.model_dump() for r in body.rows],
            create_draw_if_missing=body.create_draw_if_missing,
            auto_assign_ratings=body.auto_assign_ratings,
        )
    except (ValueError, Competitor.DoesNotExist) as exc:
        raise HttpError(400, str(exc)) from exc


@organiser_router.post(
    "/competitions/{competition_slug}/{year}/entries/csv-commit/",
    response=OrganiserCsvCommitOut,
)
def competition_csv_commit_endpoint(
    request,
    competition_slug: str,
    year: int,
    body: OrganiserCsvCommitIn,
):
    edition = _get_scoped_edition(request, competition_slug, year)
    try:
        return commit_csv_entries(
            edition=edition,
            event_key=body.event_key,
            rows=[r.model_dump() for r in body.rows],
            create_draw_if_missing=body.create_draw_if_missing,
            auto_assign_ratings=body.auto_assign_ratings,
        )
    except (ValueError, Competitor.DoesNotExist) as exc:
        raise HttpError(400, str(exc)) from exc


@organiser_router.post("/brookside/{year}/entries/", response={201: OrganiserManualEntryOut})
def add_manual_entry_endpoint(
    request,
    year: int,
    body: OrganiserManualEntryIn,
    competition_slug: str | None = None,
):
    edition = _get_handicap_edition(request, year, competition_slug=competition_slug)
    return 201, _add_manual_entry_impl(request.auth, edition, body)


@organiser_router.post(
    "/competitions/{competition_slug}/{year}/entries/",
    response={201: OrganiserManualEntryOut},
)
def add_competition_manual_entry_endpoint(
    request,
    competition_slug: str,
    year: int,
    body: OrganiserManualEntryIn,
):
    edition = _get_scoped_edition(request, competition_slug, year)
    return 201, _add_manual_entry_impl(request.auth, edition, body)


@organiser_router.get("/people/search/", response=OrganiserPeopleSearchOut)
def organiser_people_search(request, q: str = "", limit: int = 15):
    require_any_competition_organiser(request)
    clamped = max(1, min(limit, 30))
    return {"options": search_organiser_people(q, limit=clamped)}


@organiser_router.post("/competitors/", response={201: OrganiserCompetitorOut})
def create_organiser_competitor(request, body: OrganiserCompetitorCreateIn):
    require_any_competition_organiser(request)
    first = clean_display_name(body.first_name)
    last = clean_display_name(body.last_name)
    if not first:
        raise HttpError(400, "first_name is required.")
    if body.gender not in {"", "men", "women"}:
        raise HttpError(400, "gender must be 'men', 'women', or ''.")
    if body.club_team_tier is not None and not (0 <= body.club_team_tier <= 6):
        raise HttpError(400, "club_team_tier must be between 0 and 6.")

    norm = normalize_name(f"{first} {last}".strip())
    for existing in Competitor.objects.filter(is_anonymized=False):
        if existing.normalized_full_name == norm:
            raise HttpError(
                409,
                f"Competitor '{existing.full_display_name}' already exists (ID {existing.id}).",
            )

    comp = Competitor.objects.create(
        first_name=first,
        last_name=last,
        gender=body.gender,
        club_team_tier=body.club_team_tier,
        coach_notes=body.coach_notes or "",
    )
    return 201, {
        "id": comp.id,
        "slug": comp.slug or str(comp.id),
        "display_name": comp.full_display_name,
        "first_name": comp.first_name,
        "last_name": comp.last_name,
        "is_anonymized": bool(comp.is_anonymized),
        "ladder_player_id": comp.ladder_player_id,
        "club_team_tier": comp.club_team_tier,
        "gender": comp.gender or "",
        "coach_notes": comp.coach_notes or "",
    }


@organiser_router.patch("/competitors/{competitor_id}/", response=OrganiserCompetitorOut)
def update_organiser_competitor(
    request, competitor_id: int, body: OrganiserCompetitorUpdateIn
):
    require_any_competition_organiser(request)
    comp = get_object_or_404(Competitor, pk=competitor_id)
    fields = body.model_fields_set
    updated_fields: list[str] = []

    if body.clear_club_team_tier:
        comp.club_team_tier = None
        updated_fields.append("club_team_tier")
    elif "club_team_tier" in fields:
        if body.club_team_tier is not None and not (0 <= body.club_team_tier <= 6):
            raise HttpError(400, "club_team_tier must be between 0 and 6.")
        comp.club_team_tier = body.club_team_tier
        updated_fields.append("club_team_tier")

    if "gender" in fields and body.gender is not None:
        if body.gender not in {"", "men", "women"}:
            raise HttpError(400, "gender must be 'men', 'women', or ''.")
        comp.gender = body.gender
        updated_fields.append("gender")

    if "coach_notes" in fields and body.coach_notes is not None:
        comp.coach_notes = body.coach_notes
        updated_fields.append("coach_notes")

    if updated_fields:
        comp.save(update_fields=[*updated_fields, "updated_at"])

    is_anon = bool(comp.is_anonymized)
    anon_label = comp.anonymized_label or "Former Member"
    return {
        "id": comp.id,
        "slug": comp.slug or str(comp.id),
        "display_name": format_competitor_name(comp, authenticated=True),
        "first_name": anon_label if is_anon else comp.first_name,
        "last_name": "" if is_anon else comp.last_name,
        "is_anonymized": is_anon,
        "ladder_player_id": None if is_anon else comp.ladder_player_id,
        "club_team_tier": comp.club_team_tier,
        "gender": comp.gender or "",
        "coach_notes": comp.coach_notes or "",
    }


@organiser_router.patch("/entrants/{entrant_id}/", response=OrganiserEntrantActionOut)
def update_organiser_entrant(
    request, entrant_id: int, body: OrganiserEntrantUpdateIn
):
    entrant = get_object_or_404(
        DrawEntrant.objects.select_related(
            "draw__edition__competition", "draw__edition__handicap_ruleset"
        ).prefetch_related("members__competitor"),
        pk=entrant_id,
    )
    draw = entrant.draw
    edition = draw.edition
    actor = require_competition_organiser(request, edition.competition)
    uses_hc = edition_uses_handicap(edition)

    if body.withdraw_mode:
        try:
            res = withdraw_or_delete_entrant(entrant, mode=body.withdraw_mode)
        except ValueError as exc:
            raise HttpError(400, str(exc)) from exc
        entrant.refresh_from_db()
        return {
            "entrant_id": entrant.id,
            "display_label": format_entrant_label(entrant, authenticated=True),
            "effective_grade": entrant.effective_grade,
            "seed": entrant.seed,
            "walkovers_awarded": res["walkovers_awarded"],
            "propagated_match_ids": res["propagated_match_ids"],
        }

    with transaction.atomic():
        members_changed = False
        if body.members is not None:
            member_gender = (
                draw.gender_category
                if draw.gender_category in {"men", "women"}
                else ""
            )
            seen_comp_ids: set[int] = set()
            kept_slots: set[int] = set()
            labels_for_slots: list[tuple[int, str]] = []
            for slot_in in sorted(body.members, key=lambda s: s.slot):
                if slot_in.slot not in {1, 2}:
                    raise HttpError(400, "Member slot must be 1 or 2.")
                if (
                    slot_in.competitor_id is not None
                    or slot_in.ladder_player_id is not None
                    or clean_display_name(slot_in.raw_name)
                ):
                    comp, _ = resolve_or_create_competitor(
                        competitor_id=slot_in.competitor_id,
                        ladder_player_id=slot_in.ladder_player_id,
                        raw_name=slot_in.raw_name,
                        gender=member_gender,
                    )
                    if is_tbc_competitor(comp):
                        raise HttpError(400, "Cannot assign placeholder TBC competitor.")
                    if comp.id in seen_comp_ids:
                        raise HttpError(
                            400, "Doubles entrant cannot contain the same competitor twice."
                        )
                    seen_comp_ids.add(comp.id)
                    DrawEntrantMember.objects.update_or_create(
                        entrant=entrant,
                        slot=slot_in.slot,
                        defaults={
                            "competitor": comp,
                            "raw_name": comp.full_display_name[:150],
                        },
                    )
                    labels_for_slots.append((slot_in.slot, comp.full_display_name))
                    kept_slots.add(slot_in.slot)

            DrawEntrantMember.objects.filter(entrant=entrant).exclude(
                slot__in=kept_slots
            ).delete()
            entrant._prefetched_objects_cache = {}
            if labels_for_slots:
                entrant.raw_label = " & ".join(lbl for _, lbl in labels_for_slots)[:255]
                entrant.save(update_fields=["raw_label"])
            entrant.recompute_pair_key(save=True)
            members_changed = True

        fields = body.model_fields_set
        if body.clear_seed:
            entrant.seed = None
            entrant.save(update_fields=["seed"])
        elif "seed" in fields:
            if body.seed is not None:
                if body.seed < 1:
                    raise HttpError(400, "Seed must be a positive integer.")
                if (
                    draw.entrants.filter(seed=body.seed)
                    .exclude(pk=entrant.pk)
                    .exists()
                ):
                    raise HttpError(
                        400, f"Seed {body.seed} is already assigned in this draw."
                    )
            entrant.seed = body.seed
            entrant.save(update_fields=["seed"])

        if "effective_grade" in fields and body.effective_grade is not None:
            if not uses_hc:
                raise HttpError(400, "Effective grades only apply to handicap editions.")
            new_grade = _validate_grade_input(body.effective_grade)
            entrant.effective_grade = new_grade
            entrant.save(update_fields=["effective_grade"])

            if body.also_save_edition_rating:
                comp_ids = [
                    m.competitor_id
                    for m in entrant.members.order_by("slot")
                    if m.competitor_id is not None
                ]
                now_ts = timezone.now()
                if (
                    draw.gender_category == Draw.GenderCategory.MIXED
                    and len(comp_ids) == 2
                ):
                    low_id, high_id = sorted(comp_ids)
                    EditionRating.objects.update_or_create(
                        edition=edition,
                        category=EditionRating.Category.MIXED,
                        competitor_a_id=low_id,
                        competitor_b_id=high_id,
                        defaults={
                            "grade": new_grade,
                            "overridden_by": actor,
                            "overridden_at": now_ts,
                        },
                    )
                elif (
                    draw.gender_category in {"men", "women"}
                    and not draw.is_doubles
                    and len(comp_ids) == 1
                ):
                    EditionRating.objects.update_or_create(
                        edition=edition,
                        category=draw.gender_category,
                        competitor_id=comp_ids[0],
                        defaults={
                            "grade": new_grade,
                            "overridden_by": actor,
                            "overridden_at": now_ts,
                        },
                    )
        elif members_changed and uses_hc:
            comp_ids = {
                m.competitor_id
                for m in entrant.members.all()
                if m.competitor_id is not None
            }
            if comp_ids:
                sync_draw_entrant_grades_for_edition(edition, competitor_ids=comp_ids)
            entrant.refresh_from_db()

    entrant = (
        DrawEntrant.objects.prefetch_related("members__competitor")
        .get(pk=entrant.pk)
    )
    return {
        "entrant_id": entrant.id,
        "display_label": format_entrant_label(entrant, authenticated=True),
        "effective_grade": entrant.effective_grade,
        "seed": entrant.seed,
        "walkovers_awarded": 0,
        "propagated_match_ids": [],
    }


@organiser_router.delete("/entrants/{entrant_id}/", response=OrganiserEntrantActionOut)
def delete_organiser_entrant(request, entrant_id: int):
    entrant = get_object_or_404(
        DrawEntrant.objects.select_related("draw__edition__competition").prefetch_related(
            "members__competitor"
        ),
        pk=entrant_id,
    )
    require_competition_organiser(request, entrant.draw.edition.competition)
    label = format_entrant_label(entrant, authenticated=True)
    try:
        withdraw_or_delete_entrant(entrant, mode="delete")
    except ValueError as exc:
        raise HttpError(400, str(exc)) from exc
    return {
        "entrant_id": None,
        "display_label": label,
        "effective_grade": "",
        "seed": None,
        "walkovers_awarded": 0,
        "propagated_match_ids": [],
    }


@organiser_router.get(
    "/brookside/{year}/draws/{draw_slug}/matches/",
    response=OrganiserDrawMatchesOut,
)
def list_draw_matches_for_organiser(
    request,
    year: int,
    draw_slug: str,
    competition_slug: str | None = None,
):
    edition = _get_handicap_edition(request, year, competition_slug=competition_slug)
    return _list_draw_matches_impl(edition, draw_slug)


@organiser_router.get(
    "/competitions/{competition_slug}/{year}/draws/{draw_slug}/matches/",
    response=OrganiserDrawMatchesOut,
)
def list_competition_draw_matches_for_organiser(
    request,
    competition_slug: str,
    year: int,
    draw_slug: str,
):
    edition = _get_scoped_edition(request, competition_slug, year)
    return _list_draw_matches_impl(edition, draw_slug)


@organiser_router.patch("/rounds/{round_id}/", response=OrganiserRoundUpdateOut)
def update_organiser_round(
    request, round_id: int, body: OrganiserRoundUpdateIn
):
    rnd = get_object_or_404(
        Round.objects.select_related("draw__edition__competition"),
        pk=round_id,
    )
    require_competition_organiser(request, rnd.draw.edition.competition)
    fields = body.model_fields_set
    updated_fields: list[str] = []

    if body.clear_deadline_date:
        rnd.deadline_date = None
        updated_fields.append("deadline_date")
    elif "deadline_date" in fields:
        rnd.deadline_date = body.deadline_date
        updated_fields.append("deadline_date")

    if "name" in fields and body.name is not None:
        cleaned_name = body.name.strip()
        if not cleaned_name:
            raise HttpError(400, "Round name cannot be empty.")
        rnd.name = cleaned_name[:80]
        updated_fields.append("name")

    updated_round_ids = [rnd.id]
    with transaction.atomic():
        if updated_fields:
            rnd.save(update_fields=updated_fields)

        if body.apply_to_same_round_name and (
            body.clear_deadline_date or "deadline_date" in fields
        ):
            sibling_rounds = list(
                Round.objects.filter(
                    draw__edition=rnd.draw.edition,
                    draw__is_plate=rnd.draw.is_plate,
                    name__iexact=rnd.name,
                ).exclude(pk=rnd.id)
            )
            for sib in sibling_rounds:
                sib.deadline_date = rnd.deadline_date
                sib.save(update_fields=["deadline_date"])
                updated_round_ids.append(sib.id)

    return {
        "round": {
            "id": rnd.id,
            "round_number": rnd.round_number,
            "name": rnd.name,
            "deadline_date": rnd.deadline_date,
            "matches_count": rnd.matches.count(),
        },
        "updated_round_ids": updated_round_ids,
    }


@organiser_router.get(
    "/brookside/{year}/draws/{draw_slug}/plate-preview/",
    response=OrganiserPlatePreviewOut,
)
def plate_preview_endpoint(
    request,
    year: int,
    draw_slug: str,
    competition_slug: str | None = None,
):
    edition = _get_handicap_edition(request, year, competition_slug=competition_slug)
    draw = get_object_or_404(Draw, edition=edition, slug=draw_slug)
    try:
        return preview_plate_candidates(draw)
    except ValueError as exc:
        raise HttpError(400, str(exc)) from exc


@organiser_router.get(
    "/competitions/{competition_slug}/{year}/draws/{draw_slug}/plate-preview/",
    response=OrganiserPlatePreviewOut,
)
def competition_plate_preview_endpoint(
    request,
    competition_slug: str,
    year: int,
    draw_slug: str,
):
    edition = _get_scoped_edition(request, competition_slug, year)
    draw = get_object_or_404(Draw, edition=edition, slug=draw_slug)
    try:
        return preview_plate_candidates(draw)
    except ValueError as exc:
        raise HttpError(400, str(exc)) from exc


@organiser_router.post(
    "/brookside/{year}/draws/{draw_slug}/generate-plate/",
    response=OrganiserGeneratePlateOut,
)
def generate_plate_endpoint(
    request,
    year: int,
    draw_slug: str,
    body: OrganiserGeneratePlateIn,
    competition_slug: str | None = None,
):
    edition = _get_handicap_edition(request, year, competition_slug=competition_slug)
    draw = get_object_or_404(Draw, edition=edition, slug=draw_slug)
    try:
        return generate_plate_draw(
            draw,
            excluded_slot_keys=body.excluded_slot_keys,
            seed=body.seed,
            force_reset=body.force_reset,
        )
    except ValueError as exc:
        raise HttpError(400, str(exc)) from exc


@organiser_router.post(
    "/competitions/{competition_slug}/{year}/draws/{draw_slug}/generate-plate/",
    response=OrganiserGeneratePlateOut,
)
def competition_generate_plate_endpoint(
    request,
    competition_slug: str,
    year: int,
    draw_slug: str,
    body: OrganiserGeneratePlateIn,
):
    edition = _get_scoped_edition(request, competition_slug, year)
    draw = get_object_or_404(Draw, edition=edition, slug=draw_slug)
    try:
        return generate_plate_draw(
            draw,
            excluded_slot_keys=body.excluded_slot_keys,
            seed=body.seed,
            force_reset=body.force_reset,
        )
    except ValueError as exc:
        raise HttpError(400, str(exc)) from exc


@organiser_router.post(
    "/brookside/{year}/draws/{draw_slug}/pair-random/",
    response=OrganiserPairDrawOut,
)
def pair_draw_randomly_endpoint(
    request,
    year: int,
    draw_slug: str,
    body: OrganiserRandomPairIn,
    competition_slug: str | None = None,
):
    edition = _get_handicap_edition(request, year, competition_slug=competition_slug)
    draw = get_object_or_404(Draw, edition=edition, slug=draw_slug)
    try:
        return pair_draw_entrants_randomly(
            draw,
            seed=body.seed,
            reset_existing_pairs=body.reset_existing_pairs,
        )
    except ValueError as exc:
        raise HttpError(400, str(exc)) from exc


@organiser_router.post(
    "/competitions/{competition_slug}/{year}/draws/{draw_slug}/pair-random/",
    response=OrganiserPairDrawOut,
)
def competition_pair_draw_randomly_endpoint(
    request,
    competition_slug: str,
    year: int,
    draw_slug: str,
    body: OrganiserRandomPairIn,
):
    edition = _get_scoped_edition(request, competition_slug, year)
    draw = get_object_or_404(Draw, edition=edition, slug=draw_slug)
    try:
        return pair_draw_entrants_randomly(
            draw,
            seed=body.seed,
            reset_existing_pairs=body.reset_existing_pairs,
        )
    except ValueError as exc:
        raise HttpError(400, str(exc)) from exc


@organiser_router.post(
    "/brookside/{year}/draws/{draw_slug}/pair-manual/",
    response=OrganiserDrawEntrantOptionOut,
)
def pair_draw_manually_endpoint(
    request,
    year: int,
    draw_slug: str,
    body: OrganiserManualPairIn,
    competition_slug: str | None = None,
):
    edition = _get_handicap_edition(request, year, competition_slug=competition_slug)
    draw = get_object_or_404(Draw, edition=edition, slug=draw_slug)
    try:
        return pair_draw_entrants_manually(
            draw,
            entrant_a_id=body.entrant_a_id,
            entrant_b_id=body.entrant_b_id,
        )
    except ValueError as exc:
        raise HttpError(400, str(exc)) from exc


@organiser_router.post(
    "/competitions/{competition_slug}/{year}/draws/{draw_slug}/pair-manual/",
    response=OrganiserDrawEntrantOptionOut,
)
def competition_pair_draw_manually_endpoint(
    request,
    competition_slug: str,
    year: int,
    draw_slug: str,
    body: OrganiserManualPairIn,
):
    edition = _get_scoped_edition(request, competition_slug, year)
    draw = get_object_or_404(Draw, edition=edition, slug=draw_slug)
    try:
        return pair_draw_entrants_manually(
            draw,
            entrant_a_id=body.entrant_a_id,
            entrant_b_id=body.entrant_b_id,
        )
    except ValueError as exc:
        raise HttpError(400, str(exc)) from exc


@organiser_router.post(
    "/brookside/{year}/draws/{draw_slug}/entrants/{entrant_id}/unpair/",
    response=OrganiserUnpairOut,
)
def unpair_draw_entrant_endpoint(
    request,
    year: int,
    draw_slug: str,
    entrant_id: int,
    competition_slug: str | None = None,
):
    edition = _get_handicap_edition(request, year, competition_slug=competition_slug)
    draw = get_object_or_404(Draw, edition=edition, slug=draw_slug)
    try:
        return unpair_draw_entrant(draw, entrant_id=entrant_id)
    except ValueError as exc:
        raise HttpError(400, str(exc)) from exc


@organiser_router.post(
    "/competitions/{competition_slug}/{year}/draws/{draw_slug}/entrants/{entrant_id}/unpair/",
    response=OrganiserUnpairOut,
)
def competition_unpair_draw_entrant_endpoint(
    request,
    competition_slug: str,
    year: int,
    draw_slug: str,
    entrant_id: int,
):
    edition = _get_scoped_edition(request, competition_slug, year)
    draw = get_object_or_404(Draw, edition=edition, slug=draw_slug)
    try:
        return unpair_draw_entrant(draw, entrant_id=entrant_id)
    except ValueError as exc:
        raise HttpError(400, str(exc)) from exc


@organiser_router.post(
    "/brookside/{year}/draws/{draw_slug}/generate-bracket/",
    response=OrganiserGenerateBracketOut,
)
def generate_draw_bracket_endpoint(
    request,
    year: int,
    draw_slug: str,
    body: OrganiserGenerateBracketIn,
    competition_slug: str | None = None,
):
    edition = _get_handicap_edition(request, year, competition_slug=competition_slug)
    draw = get_object_or_404(Draw, edition=edition, slug=draw_slug)
    try:
        return generate_knockout_bracket(
            draw,
            seed=body.seed,
            force_reset=body.force_reset,
            ignore_unpaired=body.ignore_unpaired,
        )
    except ValueError as exc:
        raise HttpError(400, str(exc)) from exc


@organiser_router.post(
    "/competitions/{competition_slug}/{year}/draws/{draw_slug}/generate-bracket/",
    response=OrganiserGenerateBracketOut,
)
def competition_generate_draw_bracket_endpoint(
    request,
    competition_slug: str,
    year: int,
    draw_slug: str,
    body: OrganiserGenerateBracketIn,
):
    edition = _get_scoped_edition(request, competition_slug, year)
    draw = get_object_or_404(Draw, edition=edition, slug=draw_slug)
    try:
        return generate_knockout_bracket(
            draw,
            seed=body.seed,
            force_reset=body.force_reset,
            ignore_unpaired=body.ignore_unpaired,
        )
    except ValueError as exc:
        raise HttpError(400, str(exc)) from exc


@organiser_router.patch("/matches/{match_id}/", response=OrganiserMatchUpdateOut)
def update_organiser_match(request, match_id: int, body: OrganiserMatchUpdateIn):
    match_obj = get_object_or_404(
        TournamentMatch.objects.select_related(
            "draw__edition__competition",
            "draw__edition__handicap_ruleset",
            "round",
            "entrant_a__feeder_match__round",
            "entrant_a__feeder_eligible_entrant",
            "entrant_b__feeder_match__round",
            "entrant_b__feeder_eligible_entrant",
        ).prefetch_related(
            "entrant_a__members__competitor",
            "entrant_a__feeder_match__entrant_a__members__competitor",
            "entrant_a__feeder_match__entrant_b__members__competitor",
            "entrant_a__feeder_eligible_entrant__members__competitor",
            "entrant_b__members__competitor",
            "entrant_b__feeder_match__entrant_a__members__competitor",
            "entrant_b__feeder_match__entrant_b__members__competitor",
            "entrant_b__feeder_eligible_entrant__members__competitor",
        ),
        pk=match_id,
    )
    actor = require_competition_organiser(request, match_obj.draw.edition.competition)
    notif_ctx = capture_match_notification_context(match_obj)
    fields = body.model_fields_set

    if body.clear_winner:
        match_obj.winner = None
    elif "winner_id" in fields:
        if body.winner_id is None:
            match_obj.winner = None
        elif body.winner_id not in {match_obj.entrant_a_id, match_obj.entrant_b_id}:
            raise HttpError(
                400,
                "winner_id must match entrant_a_id or entrant_b_id on this match.",
            )
        else:
            picked = (
                match_obj.entrant_a
                if body.winner_id == match_obj.entrant_a_id
                else match_obj.entrant_b
            )
            if (
                picked is not None
                and picked.feeder_match_id is not None
                and not picked.is_bye
                and not list(picked.members.all())
            ):
                raise HttpError(
                    400,
                    "Cannot select an unresolved feeder slot as match winner.",
                )
            match_obj.winner_id = body.winner_id

    explicit_outcome = None
    if "outcome_type" in fields and body.outcome_type is not None:
        if body.outcome_type not in TournamentMatch.OutcomeType.values:
            raise HttpError(
                400,
                f"Invalid outcome_type {body.outcome_type!r}. Expected one of {', '.join(TournamentMatch.OutcomeType.values)}.",
            )
        explicit_outcome = body.outcome_type

    if "raw_score" in fields and body.raw_score is not None:
        match_obj.raw_score = body.raw_score.strip()[:150]

    if body.clear_played_at:
        match_obj.played_at = None
    elif "played_at" in fields:
        match_obj.played_at = body.played_at

    if "notes" in fields and body.notes is not None:
        match_obj.notes = body.notes

    winner_side = None
    if match_obj.winner_id is not None:
        if match_obj.winner_id == match_obj.entrant_a_id:
            winner_side = "a"
        elif match_obj.winner_id == match_obj.entrant_b_id:
            winner_side = "b"

    is_bye_match = bool(
        (match_obj.entrant_a and match_obj.entrant_a.is_bye)
        or (match_obj.entrant_b and match_obj.entrant_b.is_bye)
    )
    parsed = parse_tennis_score(
        raw_score=match_obj.raw_score,
        winner_side=winner_side,
        explicit_outcome_type=explicit_outcome,
        is_bye_match=is_bye_match,
    )
    match_obj.outcome_type = parsed.outcome_type
    match_obj.sets_json = parsed.sets

    # Refresh handicap snapshot if applicable
    snap = compute_match_handicap_snapshot(match_obj)
    if snap is not None:
        match_obj.handicap_snapshot_json = snap

    if (
        match_obj.winner_id is not None
        and match_obj.outcome_type != TournamentMatch.OutcomeType.BYE
        and match_obj.result_notified_at is None
        and match_obj.draw.edition.is_public
        and match_obj.draw.edition.status
        in {
            CompetitionEdition.Status.UPCOMING,
            CompetitionEdition.Status.ACTIVE,
        }
    ):
        match_obj.result_notified_at = timezone.now()

    with transaction.atomic():
        match_obj.save()
        propagated_ids = (
            propagate_match_winner(match_obj) if body.propagate_to_next_round else []
        )
        notify_tournament_match_decided(
            match_obj,
            prev_winner_id=notif_ctx["prev_winner_id"],
            actor_user_id=getattr(actor, "id", None),
            pending_plate_entrant_ids=notif_ctx["pending_plate_entrant_ids"],
        )

    match_obj = (
        TournamentMatch.objects.select_related(
            "draw__edition__competition",
            "draw__edition__handicap_ruleset",
            "round",
            "entrant_a__feeder_match__round",
            "entrant_a__feeder_eligible_entrant",
            "entrant_b__feeder_match__round",
            "entrant_b__feeder_eligible_entrant",
        )
        .prefetch_related(
            "entrant_a__members__competitor",
            "entrant_a__feeder_match__entrant_a__members__competitor",
            "entrant_a__feeder_match__entrant_b__members__competitor",
            "entrant_a__feeder_eligible_entrant__members__competitor",
            "entrant_b__members__competitor",
            "entrant_b__feeder_match__entrant_a__members__competitor",
            "entrant_b__feeder_match__entrant_b__members__competitor",
            "entrant_b__feeder_eligible_entrant__members__competitor",
        )
        .get(pk=match_obj.pk)
    )
    return {
        "match": _serialize_match_queue_item(match_obj),
        "score_warnings": parsed.warnings,
        "propagated_match_ids": propagated_ids,
    }


@organiser_router.get(
    "/competitions/{competition_slug}/{year}/finals/",
    response=OrganiserFinalsScheduleOut,
)
def get_organiser_finals_schedule_endpoint(
    request, competition_slug: str, year: int
):
    edition = _get_scoped_edition(request, competition_slug, year)
    return build_organiser_finals_schedule(edition)


@organiser_router.put(
    "/competitions/{competition_slug}/{year}/finals/",
    response=OrganiserFinalsScheduleOut,
)
def update_organiser_finals_schedule_endpoint(
    request,
    competition_slug: str,
    year: int,
    body: OrganiserFinalsScheduleUpdateIn,
):
    edition = _get_scoped_edition(request, competition_slug, year)
    try:
        return save_organiser_finals_schedule(
            edition,
            finals_day_notes=body.finals_day_notes,
            slots=[s.model_dump() for s in body.slots],
        )
    except ValueError as exc:
        raise HttpError(400, str(exc)) from exc


@organiser_router.get(
    "/competitions/{competition_slug}/{year}/finals/export/",
    response=OrganiserFinalsExportOut,
)
def export_organiser_finals_schedule_endpoint(
    request,
    competition_slug: str,
    year: int,
    names: Literal["initial", "first"] = "initial",
):
    edition = _get_scoped_edition(request, competition_slug, year)
    privacy_mode = normalize_privacy_mode(names)
    return build_finals_export_bundle(
        edition,
        request,
        privacy_mode=privacy_mode,
    )


@organiser_router.get(
    "/competitions/{competition_slug}/{year}/export/",
    include_in_schema=False,
)
def export_competition_edition_excel(
    request, competition_slug: str, year: int
):
    edition = _get_scoped_edition(request, competition_slug, year)
    xlsx_bytes, filename = render_edition_excel_bytes(edition)
    resp = HttpResponse(
        xlsx_bytes,
        content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    )
    resp["Content-Disposition"] = f'attachment; filename="{filename}"'
    resp["Cache-Control"] = "no-cache, no-store, must-revalidate"
    resp["Pragma"] = "no-cache"
    return resp
