from django.db import transaction

from competitions.models import (
    Competitor,
    CompetitorAlias,
    DrawEntrant,
    DrawEntrantMember,
    UnresolvedIdentity,
)
from competitions.normalization import (
    clean_display_name,
    normalize_name,
    split_name,
)
from ladder.models import Player as LadderPlayer


def _source_from_provider(provider: str) -> str:
    p = (provider or "").strip().lower()
    if p in {"gsheets", "google_sheets", "sheets"}:
        return CompetitorAlias.Source.GSHEETS
    if p in {"json", "canonical_json"}:
        return CompetitorAlias.Source.JSON
    if p in {"lta", "lta_tournament_software"}:
        return CompetitorAlias.Source.LTA
    return CompetitorAlias.Source.MANUAL


def backfill_unlinked_members_for_name(
    normalized_target: str, competitor: Competitor
) -> int:
    """
    Backfills all unlinked DrawEntrantMember rows whose normalized raw_name
    matches normalized_target, and recomputes DrawEntrant.pair_key on affected
    entrants so doubles partnerships update immediately without re-importing.
    """
    if not normalized_target:
        return 0

    unlinked = list(
        DrawEntrantMember.objects.filter(competitor__isnull=True).select_related(
            "entrant"
        )
    )
    matched_members: list[DrawEntrantMember] = []
    affected_entrant_ids: set[int] = set()

    for member in unlinked:
        if normalize_name(member.raw_name) == normalized_target:
            matched_members.append(member)
            affected_entrant_ids.add(member.entrant_id)

    if matched_members:
        DrawEntrantMember.objects.filter(
            id__in=[m.id for m in matched_members]
        ).update(competitor=competitor)

        entrants = DrawEntrant.objects.filter(
            id__in=affected_entrant_ids
        ).prefetch_related("members")
        for entrant in entrants:
            entrant.recompute_pair_key(save=True)

    return len(matched_members)


@transaction.atomic
def resolve_unresolved_to_existing(
    unresolved: UnresolvedIdentity, competitor: Competitor
) -> dict:
    """
    Resolve an UnresolvedIdentity by linking it to an existing Competitor,
    persisting a CompetitorAlias, and backfilling unlinked DrawEntrantMembers.
    """
    norm = unresolved.normalized_name or normalize_name(unresolved.raw_name)
    source = _source_from_provider(
        unresolved.import_run.provider if unresolved.import_run_id else "manual"
    )
    CompetitorAlias.objects.get_or_create(
        competitor=competitor,
        normalized_name=norm,
        source=source,
        defaults={"raw_name": clean_display_name(unresolved.raw_name)},
    )
    unresolved.status = UnresolvedIdentity.Status.LINKED
    unresolved.resolved_competitor = competitor
    unresolved.save(update_fields=["status", "resolved_competitor", "updated_at"])

    backfilled = backfill_unlinked_members_for_name(norm, competitor)
    return {"competitor": competitor, "backfilled_members": backfilled}


@transaction.atomic
def resolve_unresolved_create_new(unresolved: UnresolvedIdentity) -> dict:
    """
    Resolve an UnresolvedIdentity by creating a brand-new Competitor (splitting
    raw_name into first/last), persisting a CompetitorAlias, and backfilling
    unlinked DrawEntrantMembers.
    """
    cleaned = clean_display_name(unresolved.raw_name)
    first_name, last_name = split_name(cleaned)
    norm = unresolved.normalized_name or normalize_name(cleaned)

    competitor = Competitor.objects.create(
        first_name=first_name or cleaned,
        last_name=last_name,
    )
    source = _source_from_provider(
        unresolved.import_run.provider if unresolved.import_run_id else "manual"
    )
    CompetitorAlias.objects.get_or_create(
        competitor=competitor,
        normalized_name=norm,
        source=source,
        defaults={"raw_name": cleaned},
    )
    unresolved.status = UnresolvedIdentity.Status.CREATED_NEW
    unresolved.resolved_competitor = competitor
    unresolved.save(update_fields=["status", "resolved_competitor", "updated_at"])

    backfilled = backfill_unlinked_members_for_name(norm, competitor)
    return {"competitor": competitor, "backfilled_members": backfilled}


@transaction.atomic
def link_competitor_to_ladder_player(
    competitor: Competitor, ladder_player: LadderPlayer
) -> Competitor:
    """Link a Competitor to a ladder.Player (and propagate user if unset)."""
    competitor.ladder_player = ladder_player
    if competitor.user_id is None and ladder_player.user_id is not None:
        competitor.user_id = ladder_player.user_id
    competitor.save(update_fields=["ladder_player", "user", "updated_at"])
    return competitor


@transaction.atomic
def anonymize_competitors(queryset) -> int:
    """Set is_anonymized=True on all selected Competitor records."""
    updated = 0
    for comp in queryset.filter(is_anonymized=False):
        comp.is_anonymized = True
        comp.merge_history = ""
        comp.save(update_fields=["is_anonymized", "merge_history", "slug", "updated_at"])
        updated += 1
    return updated
