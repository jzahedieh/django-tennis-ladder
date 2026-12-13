from collections.abc import Iterable

from django.db.models import Q
from django.utils import timezone

from api.notifications import notify_users_after_commit
from competitions.models import (
    CompetitionEdition,
    Draw,
    DrawEntrant,
    TournamentMatch,
    draw_sort_key,
)
from competitions.privacy import format_entrant_label

_LIVE_EDITION_STATUSES = {
    CompetitionEdition.Status.UPCOMING,
    CompetitionEdition.Status.ACTIVE,
}

_PRIORITY_POTENTIAL_OPPONENT = 1
_PRIORITY_MATCH_RESULT = 2
_PRIORITY_PLATE_UPDATE = 3
_PRIORITY_NEXT_OPPONENT = 4


def _is_notifiable_edition(edition: CompetitionEdition) -> bool:
    """Only notify members for public Upcoming or Active competition editions."""
    return bool(edition.is_public and edition.status in _LIVE_EDITION_STATUSES)


def _is_confirmed_entrant(entrant: DrawEntrant | None) -> bool:
    """Return True if entrant is a real, populated side (not None, BYE, or pending feeder)."""
    if entrant is None or entrant.is_bye:
        return False
    if entrant.feeder_match_id is not None and not list(entrant.members.all()):
        return False
    return True


def _resolve_user_ids_for_entrants(entrants: Iterable[DrawEntrant]) -> set[int]:
    """
    Resolve active user IDs for all non-anonymized members of the given entrants,
    checking both Competitor.user and linked Competitor.ladder_player.user.
    """
    user_ids: set[int] = set()
    for entrant in entrants:
        if entrant is None or entrant.is_bye:
            continue
        for member in entrant.members.all():
            comp = member.competitor
            if comp is None or comp.is_anonymized:
                continue
            if comp.user_id is not None:
                user_ids.add(comp.user_id)
            lp = comp.ladder_player
            if lp is not None and not lp.is_anonymized and lp.user_id is not None:
                user_ids.add(lp.user_id)
    return user_ids


def _format_draw_names_list(names: list[str]) -> str:
    if len(names) == 1:
        return names[0]
    if len(names) == 2:
        return f"{names[0]} & {names[1]}"
    return f"{', '.join(names[:-1])} & {names[-1]}"


def notify_draws_published(
    edition: CompetitionEdition,
    *,
    draws: list[Draw] | None = None,
) -> int:
    """
    Send grouped push notifications to entrants when unnotified draws with
    generated matches become public on an Upcoming or Active edition.
    """
    if not _is_notifiable_edition(edition):
        return 0

    qs = Draw.objects.filter(
        edition=edition,
        published_notified_at__isnull=True,
        matches__isnull=False,
    ).distinct()
    if draws is not None:
        draw_pks = [d.pk for d in draws if d.pk is not None]
        if not draw_pks:
            return 0
        qs = qs.filter(pk__in=draw_pks)

    candidate_ids = list(qs.values_list("pk", flat=True))
    if not candidate_ids:
        return 0

    claimed_count = Draw.objects.filter(
        pk__in=candidate_ids,
        published_notified_at__isnull=True,
    ).update(published_notified_at=timezone.now())
    if claimed_count == 0:
        return 0

    claimed_draws = sorted(
        Draw.objects.filter(pk__in=candidate_ids)
        .select_related("edition__competition")
        .prefetch_related("entrants__members__competitor__ladder_player"),
        key=draw_sort_key,
    )

    draws_by_user: dict[int, list[Draw]] = {}
    for draw in claimed_draws:
        seen_users_in_draw: set[int] = set()
        for entrant in draw.entrants.all():
            if not _is_confirmed_entrant(entrant):
                continue
            for uid in _resolve_user_ids_for_entrants([entrant]):
                if uid not in seen_users_in_draw:
                    seen_users_in_draw.add(uid)
                    draws_by_user.setdefault(uid, []).append(draw)

    if not draws_by_user:
        return 0

    comp_slug = edition.competition.slug
    notifications_by_user: dict[int, dict] = {}
    for uid, user_draws in draws_by_user.items():
        if len(user_draws) == 1:
            draw = user_draws[0]
            title = f"{edition.name}: Draw Published"
            body = (
                f"The {draw.name} draw is now public — tap to view your bracket."
            )
            href = f"/competitions/{comp_slug}/{edition.year}/{draw.slug}"
        else:
            names_str = _format_draw_names_list([d.name for d in user_draws])
            title = f"{edition.name}: Draws Published"
            body = f"Your draws are now public: {names_str}."
            href = f"/competitions/{comp_slug}/{edition.year}?tab=draws"

        notifications_by_user[uid] = {
            "title": title,
            "body": body,
            "data": {
                "href": href,
                "type": "tournament_draw_published",
                "edition_id": edition.id,
            },
        }

    return notify_users_after_commit(notifications_by_user)


def capture_match_notification_context(match_obj: TournamentMatch) -> dict:
    """
    Snapshot pre-update match winner and pending Plate feeder entrant IDs
    before mutating or propagating a TournamentMatch.
    """
    pending_plate_ids = set(
        DrawEntrant.objects.filter(
            feeder_match=match_obj,
            is_bye=False,
            members__isnull=True,
        ).values_list("id", flat=True)
    )
    return {
        "prev_winner_id": match_obj.winner_id,
        "pending_plate_entrant_ids": pending_plate_ids,
    }


def _load_draw_bracket_index(
    draw_id: int,
) -> tuple[dict[int, TournamentMatch], dict[int, list[tuple[TournamentMatch, str]]]]:
    """Load all matches in a draw with entrant members for cycle-safe bracket traversal."""
    matches = list(
        TournamentMatch.objects.filter(draw_id=draw_id)
        .select_related("round", "draw", "winner", "entrant_a", "entrant_b")
        .prefetch_related(
            "winner__members__competitor__ladder_player",
            "entrant_a__members__competitor__ladder_player",
            "entrant_b__members__competitor__ladder_player",
        )
    )
    matches_by_id = {m.id: m for m in matches}
    next_by_source: dict[int, list[tuple[TournamentMatch, str]]] = {}
    for m in matches:
        if m.source_match_a_id is not None:
            next_by_source.setdefault(m.source_match_a_id, []).append((m, "a"))
        if m.source_match_b_id is not None:
            next_by_source.setdefault(m.source_match_b_id, []).append((m, "b"))
    return matches_by_id, next_by_source


def _collect_live_entrants_in_subtree(
    match_id: int,
    *,
    matches_by_id: dict[int, TournamentMatch],
    visited: set[int] | None = None,
) -> list[DrawEntrant]:
    """Return confirmed entrants still alive in the given feeder subtree."""
    if visited is None:
        visited = set()
    if match_id in visited:
        return []
    visited.add(match_id)

    match_obj = matches_by_id.get(match_id)
    if match_obj is None:
        return []

    if match_obj.winner_id is not None:
        if _is_confirmed_entrant(match_obj.winner):
            return [match_obj.winner]
        return []

    found: dict[int, DrawEntrant] = {}
    if _is_confirmed_entrant(match_obj.entrant_a):
        found[match_obj.entrant_a.id] = match_obj.entrant_a
    elif match_obj.source_match_a_id is not None:
        for ent in _collect_live_entrants_in_subtree(
            match_obj.source_match_a_id,
            matches_by_id=matches_by_id,
            visited=visited,
        ):
            found[ent.id] = ent

    if _is_confirmed_entrant(match_obj.entrant_b):
        found[match_obj.entrant_b.id] = match_obj.entrant_b
    elif match_obj.source_match_b_id is not None:
        for ent in _collect_live_entrants_in_subtree(
            match_obj.source_match_b_id,
            matches_by_id=matches_by_id,
            visited=visited,
        ):
            found[ent.id] = ent

    return list(found.values())


def _format_match_result_phrase(
    match_obj: TournamentMatch,
    winner: DrawEntrant,
    loser: DrawEntrant | None,
) -> str:
    """Format a human-readable result phrase for tournament push messages."""
    winner_name = format_entrant_label(winner, authenticated=True)
    round_name = match_obj.round.name
    raw_score = (match_obj.raw_score or "").strip()

    if match_obj.outcome_type == TournamentMatch.OutcomeType.WALKOVER and (
        not raw_score or raw_score.lower() in {"w/o", "wo", "walkover"}
    ):
        return f"{winner_name} advanced by walkover in {round_name}"

    if raw_score:
        score_part = f" ({raw_score})"
    elif match_obj.outcome_type == TournamentMatch.OutcomeType.RETIRED:
        score_part = " (retired)"
    elif match_obj.outcome_type == TournamentMatch.OutcomeType.DEFAULT:
        score_part = " (default)"
    else:
        score_part = ""

    if loser is not None and not loser.is_bye:
        loser_name = format_entrant_label(loser, authenticated=True)
        return f"{winner_name} beat {loser_name}{score_part} in {round_name}"
    return f"{winner_name} won {round_name}{score_part}"


def notify_tournament_match_decided(
    match_obj: TournamentMatch,
    *,
    prev_winner_id: int | None,
    actor_user_id: int | None = None,
    pending_plate_entrant_ids: set[int] | None = None,
) -> int:
    """
    Notify match participants (opponent and doubles partner, excluding actor),
    waiting next-round opponents, potential future opponents in sibling
    subtrees, and affected Plate draw entrants when a tournament match winner
    is newly recorded or changed.
    """
    match_obj = (
        TournamentMatch.objects.select_related(
            "draw__edition__competition",
            "round",
            "winner",
            "entrant_a",
            "entrant_b",
        )
        .prefetch_related(
            "winner__members__competitor__ladder_player",
            "entrant_a__members__competitor__ladder_player",
            "entrant_b__members__competitor__ladder_player",
        )
        .filter(pk=match_obj.pk)
        .first()
    )
    if match_obj is None:
        return 0

    draw = match_obj.draw
    edition = draw.edition
    if not _is_notifiable_edition(edition):
        return 0
    if (
        match_obj.winner_id is None
        or match_obj.outcome_type == TournamentMatch.OutcomeType.BYE
        or match_obj.winner_id == prev_winner_id
        or match_obj.winner is None
        or match_obj.winner.is_bye
    ):
        return 0

    pending_notifications: dict[int, tuple[int, dict]] = {}

    def _queue(user_ids: Iterable[int], priority: int, payload: dict) -> None:
        for uid in user_ids:
            if actor_user_id is not None and uid == actor_user_id:
                continue
            existing = pending_notifications.get(uid)
            if existing is None or priority > existing[0]:
                pending_notifications[uid] = (priority, payload)

    bracket_cache: dict[
        int,
        tuple[
            dict[int, TournamentMatch],
            dict[int, list[tuple[TournamentMatch, str]]],
        ],
    ] = {}

    def _get_bracket(draw_id: int):
        if draw_id not in bracket_cache:
            bracket_cache[draw_id] = _load_draw_bracket_index(draw_id)
        return bracket_cache[draw_id]

    def _notify_downstream_from_match(
        *,
        target_draw: Draw,
        start_match_id: int,
        advancing_entrant: DrawEntrant,
        summary_phrase: str,
        is_winner_change: bool,
        excluded_uids: set[int],
        draw_href: str,
    ) -> None:
        matches_by_id, next_by_source = _get_bracket(target_draw.id)
        adv_name = format_entrant_label(advancing_entrant, authenticated=True)
        queue = [start_match_id]
        visited: set[int] = set()

        while queue:
            cur_id = queue.pop(0)
            if cur_id in visited:
                continue
            visited.add(cur_id)

            for next_m, side in next_by_source.get(cur_id, []):
                if (
                    next_m.outcome_type == TournamentMatch.OutcomeType.BYE
                    and next_m.winner_id == advancing_entrant.id
                ):
                    queue.append(next_m.id)
                    continue
                if next_m.winner_id is not None:
                    continue

                other_entrant = (
                    next_m.entrant_b if side == "a" else next_m.entrant_a
                )
                other_source_id = (
                    next_m.source_match_b_id
                    if side == "a"
                    else next_m.source_match_a_id
                )

                if _is_confirmed_entrant(other_entrant):
                    target_uids = (
                        _resolve_user_ids_for_entrants([other_entrant])
                        - excluded_uids
                    )
                    title = (
                        f"{target_draw.name} — Next Opponent Updated"
                        if is_winner_change
                        else f"{target_draw.name} — Next Opponent Ready"
                    )
                    _queue(
                        target_uids,
                        _PRIORITY_NEXT_OPPONENT,
                        {
                            "title": title,
                            "body": (
                                f"{summary_phrase} and will play you in "
                                f"{next_m.round.name}."
                            ),
                            "data": {
                                "href": draw_href,
                                "type": "tournament_next_opponent",
                                "draw_id": target_draw.id,
                                "match_id": next_m.id,
                            },
                        },
                    )
                elif other_source_id is not None:
                    live_entrants = _collect_live_entrants_in_subtree(
                        other_source_id,
                        matches_by_id=matches_by_id,
                    )
                    target_uids = (
                        _resolve_user_ids_for_entrants(live_entrants)
                        - excluded_uids
                    )
                    other_source = matches_by_id.get(other_source_id)
                    if (
                        other_source is not None
                        and other_source.winner_id is None
                        and _is_confirmed_entrant(other_source.entrant_a)
                        and _is_confirmed_entrant(other_source.entrant_b)
                    ):
                        body = (
                            f"{summary_phrase} — winner of your "
                            f"{other_source.round.name} match plays {adv_name} "
                            f"in {next_m.round.name}."
                        )
                    else:
                        body = (
                            f"{summary_phrase} — potential opponent in "
                            f"{next_m.round.name}."
                        )
                    _queue(
                        target_uids,
                        _PRIORITY_POTENTIAL_OPPONENT,
                        {
                            "title": f"{target_draw.name} — Potential Opponent",
                            "body": body,
                            "data": {
                                "href": draw_href,
                                "type": "tournament_potential_opponent",
                                "draw_id": target_draw.id,
                                "match_id": match_obj.id,
                            },
                        },
                    )

    comp_slug = edition.competition.slug
    draw_href = f"/competitions/{comp_slug}/{edition.year}/{draw.slug}"
    loser = None
    if match_obj.entrant_a_id and match_obj.winner_id == match_obj.entrant_a_id:
        loser = match_obj.entrant_b
    elif match_obj.entrant_b_id and match_obj.winner_id == match_obj.entrant_b_id:
        loser = match_obj.entrant_a

    summary_phrase = _format_match_result_phrase(
        match_obj, match_obj.winner, loser
    )
    winner_uids = _resolve_user_ids_for_entrants([match_obj.winner])
    is_winner_change = prev_winner_id is not None

    participant_entrants = [
        ent
        for ent in (match_obj.entrant_a, match_obj.entrant_b)
        if _is_confirmed_entrant(ent)
    ]
    participant_uids = _resolve_user_ids_for_entrants(participant_entrants)
    participant_href = (
        f"/competitions/{comp_slug}/enter"
        if edition.status == CompetitionEdition.Status.ACTIVE
        else draw_href
    )
    _queue(
        participant_uids,
        _PRIORITY_MATCH_RESULT,
        {
            "title": (
                f"{draw.name} — Result Updated"
                if is_winner_change
                else f"{draw.name} — Result Recorded"
            ),
            "body": f"{summary_phrase}.",
            "data": {
                "href": participant_href,
                "type": "tournament_match_result",
                "draw_id": draw.id,
                "match_id": match_obj.id,
            },
        },
    )

    _notify_downstream_from_match(
        target_draw=draw,
        start_match_id=match_obj.id,
        advancing_entrant=match_obj.winner,
        summary_phrase=summary_phrase,
        is_winner_change=is_winner_change,
        excluded_uids=winner_uids,
        draw_href=draw_href,
    )

    if not draw.is_plate and pending_plate_entrant_ids:
        plate_entrants = list(
            DrawEntrant.objects.filter(
                pk__in=pending_plate_entrant_ids,
                draw__published_notified_at__isnull=False,
            )
            .select_related("draw")
            .prefetch_related("members__competitor__ladder_player")
        )
        for plate_ent in plate_entrants:
            plate_draw = plate_ent.draw
            plate_href = (
                f"/competitions/{comp_slug}/{edition.year}/{plate_draw.slug}"
            )
            pm = (
                TournamentMatch.objects.filter(draw=plate_draw)
                .filter(Q(entrant_a=plate_ent) | Q(entrant_b=plate_ent))
                .select_related("round", "entrant_a", "entrant_b")
                .prefetch_related(
                    "entrant_a__members__competitor__ladder_player",
                    "entrant_b__members__competitor__ladder_player",
                )
                .order_by("round__round_number", "position_in_round")
                .first()
            )
            if pm is None or pm.outcome_type in {
                TournamentMatch.OutcomeType.COMPLETED,
                TournamentMatch.OutcomeType.WALKOVER,
                TournamentMatch.OutcomeType.RETIRED,
                TournamentMatch.OutcomeType.DEFAULT,
            }:
                continue

            other = (
                pm.entrant_b
                if pm.entrant_a_id == plate_ent.id
                else pm.entrant_a
            )

            if not plate_ent.is_bye and list(plate_ent.members.all()):
                ent_name = format_entrant_label(plate_ent, authenticated=True)
                ent_uids = _resolve_user_ids_for_entrants([plate_ent])

                if _is_confirmed_entrant(other):
                    other_name = format_entrant_label(other, authenticated=True)
                    other_uids = _resolve_user_ids_for_entrants([other])
                    _queue(
                        other_uids - ent_uids,
                        _PRIORITY_NEXT_OPPONENT,
                        {
                            "title": f"{plate_draw.name} — Next Opponent Ready",
                            "body": (
                                f"{ent_name} entered {plate_draw.name} and "
                                f"will play you in {pm.round.name}."
                            ),
                            "data": {
                                "href": plate_href,
                                "type": "tournament_next_opponent",
                                "draw_id": plate_draw.id,
                                "match_id": pm.id,
                            },
                        },
                    )
                    _queue(
                        ent_uids,
                        _PRIORITY_PLATE_UPDATE,
                        {
                            "title": f"{plate_draw.name} — Match Set",
                            "body": (
                                f"You've entered {plate_draw.name} and will "
                                f"play {other_name} in {pm.round.name}."
                            ),
                            "data": {
                                "href": plate_href,
                                "type": "tournament_plate_entry",
                                "draw_id": plate_draw.id,
                                "match_id": pm.id,
                            },
                        },
                    )
                elif (
                    other is not None
                    and other.is_bye
                    and pm.winner_id == plate_ent.id
                ):
                    _queue(
                        ent_uids,
                        _PRIORITY_PLATE_UPDATE,
                        {
                            "title": f"{plate_draw.name} — You're In",
                            "body": (
                                f"You've entered {plate_draw.name} with a "
                                f"{pm.round.name} bye."
                            ),
                            "data": {
                                "href": plate_href,
                                "type": "tournament_plate_entry",
                                "draw_id": plate_draw.id,
                                "match_id": pm.id,
                            },
                        },
                    )
                    _notify_downstream_from_match(
                        target_draw=plate_draw,
                        start_match_id=pm.id,
                        advancing_entrant=plate_ent,
                        summary_phrase=(
                            f"{ent_name} entered {plate_draw.name} via a "
                            f"{pm.round.name} bye"
                        ),
                        is_winner_change=False,
                        excluded_uids=ent_uids,
                        draw_href=plate_href,
                    )
                else:
                    _queue(
                        ent_uids,
                        _PRIORITY_PLATE_UPDATE,
                        {
                            "title": f"{plate_draw.name} — You're In",
                            "body": (
                                f"You've entered {plate_draw.name} "
                                f"({pm.round.name}) — awaiting your opponent."
                            ),
                            "data": {
                                "href": plate_href,
                                "type": "tournament_plate_entry",
                                "draw_id": plate_draw.id,
                                "match_id": pm.id,
                            },
                        },
                    )
            elif plate_ent.is_bye:
                if _is_confirmed_entrant(other) and pm.winner_id == other.id:
                    other_name = format_entrant_label(other, authenticated=True)
                    other_uids = _resolve_user_ids_for_entrants([other])
                    _, plate_next_by_src = _get_bracket(plate_draw.id)
                    next_entries = plate_next_by_src.get(pm.id, [])
                    if next_entries:
                        next_pm, next_side = next_entries[0]
                        next_opp = (
                            next_pm.entrant_b
                            if next_side == "a"
                            else next_pm.entrant_a
                        )
                        if _is_confirmed_entrant(next_opp):
                            opp_name = format_entrant_label(
                                next_opp, authenticated=True
                            )
                            bye_body = (
                                f"You received a {pm.round.name} bye and will "
                                f"play {opp_name} in {next_pm.round.name}."
                            )
                        else:
                            bye_body = (
                                f"You received a {pm.round.name} bye and "
                                f"advance to {next_pm.round.name}."
                            )
                        _queue(
                            other_uids,
                            _PRIORITY_PLATE_UPDATE,
                            {
                                "title": (
                                    f"{plate_draw.name} — Bye to "
                                    f"{next_pm.round.name}"
                                ),
                                "body": bye_body,
                                "data": {
                                    "href": plate_href,
                                    "type": "tournament_plate_bye",
                                    "draw_id": plate_draw.id,
                                    "match_id": next_pm.id,
                                },
                            },
                        )

                    _notify_downstream_from_match(
                        target_draw=plate_draw,
                        start_match_id=pm.id,
                        advancing_entrant=other,
                        summary_phrase=(
                            f"{other_name} advanced by {pm.round.name} bye"
                        ),
                        is_winner_change=False,
                        excluded_uids=other_uids,
                        draw_href=plate_href,
                    )

    if not pending_notifications:
        return 0

    return notify_users_after_commit(
        {uid: payload for uid, (_, payload) in pending_notifications.items()}
    )
