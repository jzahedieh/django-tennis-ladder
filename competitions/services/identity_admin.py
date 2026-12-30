from django.db import transaction

from competitions.models import (
    DrawEntrant,
    DrawEntrantMember,
    PlayerAlias,
    UnresolvedIdentity,
)
from competitions.normalization import (
    clean_display_name,
    normalize_name,
    split_name,
)
from ladder.models import Player


def _source_from_provider(provider: str) -> str:
    p = (provider or "").strip().lower()
    if p in {"gsheets", "google_sheets", "sheets"}:
        return PlayerAlias.Source.GSHEETS
    if p in {"json", "canonical_json"}:
        return PlayerAlias.Source.JSON
    if p in {"lta", "lta_tournament_software"}:
        return PlayerAlias.Source.LTA
    return PlayerAlias.Source.MANUAL


def backfill_unlinked_members_for_name(
    normalized_target: str, player: Player
) -> int:
    """
    Backfills all unlinked DrawEntrantMember rows whose normalized raw_name
    matches normalized_target, and recomputes DrawEntrant.pair_key on affected
    entrants so doubles partnerships update immediately without re-importing.
    """
    if not normalized_target:
        return 0

    unlinked = list(
        DrawEntrantMember.objects.filter(player__isnull=True).select_related(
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
        ).update(player=player)

        entrants = DrawEntrant.objects.filter(
            id__in=affected_entrant_ids
        ).prefetch_related("members")
        for entrant in entrants:
            entrant.recompute_pair_key(save=True)

    return len(matched_members)


@transaction.atomic
def resolve_unresolved_to_existing(
    unresolved: UnresolvedIdentity, player: Player
) -> dict:
    """
    Resolve an UnresolvedIdentity by linking it to an existing Player,
    persisting a PlayerAlias, and backfilling unlinked DrawEntrantMembers.
    """
    norm = unresolved.normalized_name or normalize_name(unresolved.raw_name)
    source = _source_from_provider(
        unresolved.import_run.provider if unresolved.import_run_id else "manual"
    )
    PlayerAlias.objects.get_or_create(
        player=player,
        normalized_name=norm,
        source=source,
        defaults={"raw_name": clean_display_name(unresolved.raw_name)},
    )
    unresolved.status = UnresolvedIdentity.Status.LINKED
    unresolved.resolved_player = player
    unresolved.save(update_fields=["status", "resolved_player", "updated_at"])

    backfilled = backfill_unlinked_members_for_name(norm, player)
    return {"player": player, "backfilled_members": backfilled}


@transaction.atomic
def resolve_unresolved_create_new(unresolved: UnresolvedIdentity) -> dict:
    """
    Resolve an UnresolvedIdentity by creating a brand-new Player (splitting
    raw_name into first/last), persisting a PlayerAlias, and backfilling
    unlinked DrawEntrantMembers.
    """
    cleaned = clean_display_name(unresolved.raw_name)
    first_name, last_name = split_name(cleaned)
    norm = unresolved.normalized_name or normalize_name(cleaned)

    player = Player.objects.create(
        first_name=first_name or cleaned,
        last_name=last_name,
    )
    source = _source_from_provider(
        unresolved.import_run.provider if unresolved.import_run_id else "manual"
    )
    PlayerAlias.objects.get_or_create(
        player=player,
        normalized_name=norm,
        source=source,
        defaults={"raw_name": cleaned},
    )
    unresolved.status = UnresolvedIdentity.Status.CREATED_NEW
    unresolved.resolved_player = player
    unresolved.save(update_fields=["status", "resolved_player", "updated_at"])

    backfilled = backfill_unlinked_members_for_name(norm, player)
    return {"player": player, "backfilled_members": backfilled}
