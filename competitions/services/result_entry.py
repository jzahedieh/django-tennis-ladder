import datetime

from django.db import transaction
from django.db.models import Max, Prefetch, Q
from django.shortcuts import get_object_or_404
from django.utils import timezone
from ninja.errors import HttpError

from competitions.models import (
    Competition,
    CompetitionEdition,
    Competitor,
    Draw,
    DrawEntrant,
    DrawEntrantMember,
    TournamentMatch,
    draw_sort_key,
)
from competitions.privacy import format_entrant_label, serialize_entrant_members
from competitions.services.entries import propagate_match_winner
from competitions.services.notifications import (
    capture_match_notification_context,
    notify_tournament_match_decided,
)
from competitions.services.plate_builder import (
    DECIDED_OUTCOMES,
    compute_match_handicap_snapshot,
    preview_plate_candidates,
)
from competitions.services.rules import (
    THIRD_SET_FULL_TB7,
    THIRD_SET_MATCH_TB10,
    THIRD_SET_MATCH_TB10_OPTIONAL,
    resolve_match_third_set_format,
    serialize_edition_rules_config,
)

SCORING_FORMAT_HANDICAP_WIN_BY_TWO = "handicap_win_by_two"
SCORING_FORMAT_BEST_OF_3_TB7 = "best_of_3_tb7"

_STANDARD_SET_PAIRS = {
    (6, 0),
    (6, 1),
    (6, 2),
    (6, 3),
    (6, 4),
    (7, 5),
    (7, 6),
}


def get_scoring_format(competition: Competition) -> str:
    if competition.competition_type == Competition.CompetitionType.HANDICAP:
        return SCORING_FORMAT_HANDICAP_WIN_BY_TWO
    return SCORING_FORMAT_BEST_OF_3_TB7


def get_user_competitors(user) -> list[Competitor]:
    if user is None or not getattr(user, "is_authenticated", False):
        return []
    qs = (
        Competitor.objects.filter(
            Q(user=user) | Q(ladder_player__user=user),
            is_anonymized=False,
        )
        .select_related("ladder_player")
        .distinct()
    )
    competitors = list(qs)
    competitors.sort(
        key=lambda c: (
            0
            if (c.ladder_player is not None and c.ladder_player.user_id == user.id)
            else 1,
            c.id,
        )
    )
    return competitors


def get_live_edition_for_competition(
    competition: Competition,
) -> CompetitionEdition | None:
    return (
        CompetitionEdition.objects.filter(
            competition=competition,
            is_public=True,
            status=CompetitionEdition.Status.ACTIVE,
        )
        .select_related("competition", "handicap_ruleset")
        .order_by("-year")
        .first()
    )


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


def _is_entrant_pending_feeder(entrant: DrawEntrant | None) -> bool:
    if entrant is None or entrant.is_bye:
        return False
    return bool(
        entrant.feeder_match_id is not None and not list(entrant.members.all())
    )


def _is_match_decided(match_obj: TournamentMatch) -> bool:
    return bool(
        match_obj.outcome_type in DECIDED_OUTCOMES
        or (
            match_obj.winner_id is not None
            and match_obj.outcome_type != TournamentMatch.OutcomeType.BYE
        )
    )


def _has_decided_downstream(
    start_match_id: int,
    next_by_source: dict[int, list[TournamentMatch]],
) -> bool:
    queue = list(next_by_source.get(start_match_id, []))
    visited: set[int] = set()
    while queue:
        next_m = queue.pop(0)
        if next_m.id in visited:
            continue
        visited.add(next_m.id)
        if _is_match_decided(next_m):
            return True
        if next_m.outcome_type == TournamentMatch.OutcomeType.BYE:
            queue.extend(next_by_source.get(next_m.id, []))
    return False


def _get_match_edit_lock_reason(match_obj: TournamentMatch) -> str | None:
    """
    Return a user-facing lock reason if editing/deleting `match_obj` is blocked
    because a downstream match or linked Plate match already has a recorded result.
    """
    draw_matches = list(
        TournamentMatch.objects.filter(draw_id=match_obj.draw_id).only(
            "id", "source_match_a_id", "source_match_b_id", "outcome_type", "winner_id"
        )
    )
    next_by_source: dict[int, list[TournamentMatch]] = {}
    for m in draw_matches:
        if m.source_match_a_id is not None:
            next_by_source.setdefault(m.source_match_a_id, []).append(m)
        if m.source_match_b_id is not None:
            next_by_source.setdefault(m.source_match_b_id, []).append(m)

    if _has_decided_downstream(match_obj.id, next_by_source):
        return "Locked because the next-round match has already been played."

    if not match_obj.draw.is_plate:
        plate_entrants = list(
            DrawEntrant.objects.filter(feeder_match_id=match_obj.id).values_list(
                "id", "draw_id"
            )
        )
        if plate_entrants:
            plate_draw_ids = {d_id for _, d_id in plate_entrants}
            plate_matches = list(
                TournamentMatch.objects.filter(draw_id__in=plate_draw_ids).only(
                    "id",
                    "draw_id",
                    "entrant_a_id",
                    "entrant_b_id",
                    "source_match_a_id",
                    "source_match_b_id",
                    "outcome_type",
                    "winner_id",
                )
            )
            plate_next: dict[int, list[TournamentMatch]] = {}
            for pm in plate_matches:
                if pm.source_match_a_id is not None:
                    plate_next.setdefault(pm.source_match_a_id, []).append(pm)
                if pm.source_match_b_id is not None:
                    plate_next.setdefault(pm.source_match_b_id, []).append(pm)

            plate_ent_ids = {ent_id for ent_id, _ in plate_entrants}
            for pm in plate_matches:
                if (
                    pm.entrant_a_id in plate_ent_ids
                    or pm.entrant_b_id in plate_ent_ids
                ):
                    if _is_match_decided(pm) or _has_decided_downstream(
                        pm.id, plate_next
                    ):
                        return "Locked because the linked Plate match has already been played."

    return None


def _validate_standard_set(
    g1: int, g2: int, tb: int | None, set_num: int
) -> None:
    if (max(g1, g2), min(g1, g2)) not in _STANDARD_SET_PAIRS:
        raise HttpError(
            400,
            f"Set {set_num} score {g1}-{g2} is not a valid standard tennis set.",
        )
    if (max(g1, g2), min(g1, g2)) == (7, 6):
        if tb is not None and (tb < 0 or tb > 99):
            raise HttpError(400, f"Set {set_num} tiebreak points must be 0–99.")
    elif tb is not None:
        raise HttpError(
            400,
            f"Tiebreak points can only be entered for a 7-6 set (Set {set_num}).",
        )


def _validate_win_by_two_set(g1: int, g2: int, tb: int | None) -> None:
    if tb is not None:
        raise HttpError(
            400,
            "Tiebreak points are not used in a win-by-2 third set.",
        )
    if g1 < 0 or g2 < 0 or max(g1, g2) > 50:
        raise HttpError(400, "Third-set games must be between 0 and 50.")
    if max(g1, g2) < 2 or abs(g1 - g2) != 2:
        raise HttpError(
            400,
            f"Brookside third set ({g1}-{g2}) must be won by exactly 2 clear games (e.g. 2-0, 3-1, 6-4, 10-8).",
        )


def _validate_match_tb10_set(g1: int, g2: int, tb: int | None) -> None:
    if tb is not None:
        raise HttpError(
            400,
            "Do not enter a separate tiebreak score for a 10-point championship tie-break.",
        )
    if min(g1, g2) < 0 or max(g1, g2) > 99:
        raise HttpError(400, "Championship tie-break points must be between 0 and 99.")
    hi = max(g1, g2)
    lo = min(g1, g2)
    valid = (hi == 10 and lo <= 8) or (hi > 10 and hi - lo == 2)
    if not valid:
        raise HttpError(
            400,
            f"Championship tie-break score ({g1}-{g2}) must be first to 10, win by 2 (e.g. 10-7, 10-8, 12-10).",
        )


def _validate_retired_sets(sets: list) -> None:
    if len(sets) > 3:
        raise HttpError(400, "At most 3 sets can be recorded for a retired match.")
    for idx, s in enumerate(sets, start=1):
        if s.my_games < 0 or s.opp_games < 0 or max(s.my_games, s.opp_games) > 30:
            raise HttpError(400, f"Set {idx} games must be between 0 and 30.")
        if s.tb is not None and (s.tb < 0 or s.tb > 99):
            raise HttpError(400, f"Set {idx} tiebreak points must be 0–99.")


def _format_set_token(g_left: int, g_right: int, tb: int | None) -> str:
    if tb is not None:
        return f"{g_left}-{g_right}({tb})"
    return f"{g_left}-{g_right}"


def _format_player_score_display(
    *,
    outcome_type: str,
    my_sets: list[dict],
    raw_score: str,
) -> str:
    if my_sets:
        base = ", ".join(
            _format_set_token(s["my_games"], s["opp_games"], s["tb"])
            for s in my_sets
        )
        if outcome_type == TournamentMatch.OutcomeType.RETIRED:
            return f"{base} (Ret.)"
        return base
    if outcome_type == TournamentMatch.OutcomeType.WALKOVER:
        return "Walkover"
    if outcome_type == TournamentMatch.OutcomeType.RETIRED:
        return "Retired"
    if outcome_type == TournamentMatch.OutcomeType.DEFAULT:
        return "Default"
    return raw_score or "Completed"


def _orient_sets_for_player(
    sets_json: list[dict] | None,
    my_side: str,
) -> list[dict]:
    out: list[dict] = []
    for s in sets_json or []:
        if not isinstance(s, dict):
            continue
        a = int(s.get("a", 0))
        b = int(s.get("b", 0))
        tb = s.get("tb")
        tb_val = int(tb) if tb is not None else None
        out.append(
            {
                "my_games": a if my_side == "a" else b,
                "opp_games": b if my_side == "a" else a,
                "tb": tb_val,
            }
        )
    return out


def _validate_and_normalize_submission(
    *,
    scoring_format: str,
    my_side: str,
    outcome: str,
    winner_side: str | None,
    sets: list,
) -> tuple[str, str, list[dict], str]:
    """
    Validate a player's submitted match result and return:
    (winner_side_ab: 'a'|'b', outcome_type, sets_json_in_a_perspective, winner_first_raw_score).
    """
    other_side = "b" if my_side == "a" else "a"

    if outcome == "walkover":
        if winner_side not in {"me", "opponent"}:
            raise HttpError(400, "Choose who won the walkover.")
        resolved_ab = my_side if winner_side == "me" else other_side
        return resolved_ab, TournamentMatch.OutcomeType.WALKOVER, [], "W/O"

    if outcome == "retired":
        if winner_side not in {"me", "opponent"}:
            raise HttpError(400, "Choose who won after the retirement.")
        _validate_retired_sets(sets)
        resolved_ab = my_side if winner_side == "me" else other_side
        sets_json = []
        raw_tokens = []
        for s in sets:
            a_g = s.my_games if my_side == "a" else s.opp_games
            b_g = s.opp_games if my_side == "a" else s.my_games
            sets_json.append({"a": a_g, "b": b_g, "tb": s.tb})
            win_g = s.my_games if winner_side == "me" else s.opp_games
            lose_g = s.opp_games if winner_side == "me" else s.my_games
            raw_tokens.append(_format_set_token(win_g, lose_g, s.tb))
        raw_score = (
            f"{' '.join(raw_tokens)} ret." if raw_tokens else "ret."
        )
        return resolved_ab, TournamentMatch.OutcomeType.RETIRED, sets_json, raw_score

    if outcome not in {"won", "lost"}:
        raise HttpError(400, f"Invalid outcome {outcome!r}.")

    match_winner_is_me = outcome == "won"
    if len(sets) not in {2, 3}:
        raise HttpError(400, "Completed matches require 2 or 3 sets.")

    _validate_standard_set(sets[0].my_games, sets[0].opp_games, sets[0].tb, 1)
    _validate_standard_set(sets[1].my_games, sets[1].opp_games, sets[1].tb, 2)

    my_sets_first_two = sum(1 for s in sets[:2] if s.my_games > s.opp_games)
    if my_sets_first_two == 2:
        if len(sets) != 2:
            raise HttpError(
                400,
                "Do not enter a third set when the match finished in straight sets.",
            )
        if not match_winner_is_me:
            raise HttpError(
                400,
                "Match outcome is 'Lost' but the first two sets were won by you.",
            )
    elif my_sets_first_two == 0:
        if len(sets) != 2:
            raise HttpError(
                400,
                "Do not enter a third set when the match finished in straight sets.",
            )
        if match_winner_is_me:
            raise HttpError(
                400,
                "Match outcome is 'Won' but the first two sets were lost by you.",
            )
    else:
        if len(sets) != 3:
            raise HttpError(
                400,
                "Sets 1 and 2 are tied 1-1; please enter the third set score.",
            )
        s3 = sets[2]
        if scoring_format == SCORING_FORMAT_HANDICAP_WIN_BY_TWO:
            _validate_win_by_two_set(s3.my_games, s3.opp_games, s3.tb)
        elif scoring_format == THIRD_SET_MATCH_TB10:
            _validate_match_tb10_set(s3.my_games, s3.opp_games, s3.tb)
        elif scoring_format == THIRD_SET_MATCH_TB10_OPTIONAL:
            try:
                _validate_match_tb10_set(s3.my_games, s3.opp_games, s3.tb)
            except HttpError:
                try:
                    _validate_standard_set(s3.my_games, s3.opp_games, s3.tb, 3)
                except HttpError as exc:
                    raise HttpError(
                        400,
                        f"Third set ({s3.my_games}-{s3.opp_games}) must be either a valid 10-point championship tie-break (e.g. 10-7, 12-10) or a standard set.",
                    ) from exc
        else:
            _validate_standard_set(s3.my_games, s3.opp_games, s3.tb, 3)

        s3_won_by_me = s3.my_games > s3.opp_games
        if match_winner_is_me != s3_won_by_me:
            raise HttpError(
                400,
                "Third-set winner does not match the selected match winner.",
            )

    resolved_ab = my_side if match_winner_is_me else other_side
    sets_json = []
    raw_tokens = []
    for s in sets:
        a_g = s.my_games if my_side == "a" else s.opp_games
        b_g = s.opp_games if my_side == "a" else s.my_games
        sets_json.append({"a": a_g, "b": b_g, "tb": s.tb})
        win_g = s.my_games if match_winner_is_me else s.opp_games
        lose_g = s.opp_games if match_winner_is_me else s.my_games
        raw_tokens.append(_format_set_token(win_g, lose_g, s.tb))

    return (
        resolved_ab,
        TournamentMatch.OutcomeType.COMPLETED,
        sets_json,
        " ".join(raw_tokens),
    )


def _get_participant_match_and_side(
    user,
    competition_slug: str,
    match_id: int,
    *,
    lock_row: bool = False,
) -> tuple[Competition, CompetitionEdition, TournamentMatch, str]:
    competition = get_object_or_404(Competition, slug=competition_slug)
    live_edition = get_live_edition_for_competition(competition)
    if live_edition is None:
        raise HttpError(
            400,
            f"{competition.name} does not currently have an active tournament open for result entry.",
        )

    user_comps = get_user_competitors(user)
    user_comp_ids = {c.id for c in user_comps}
    if not user_comp_ids:
        raise HttpError(
            403,
            "Your account is not linked to a competitor profile for this competition.",
        )

    qs = TournamentMatch.objects.select_related(
        "draw__edition__competition",
        "draw__edition__handicap_ruleset",
        "round",
        "entrant_a__feeder_match",
        "entrant_b__feeder_match",
    ).prefetch_related(
        "entrant_a__members__competitor",
        "entrant_b__members__competitor",
    )
    if lock_row:
        qs = qs.select_for_update()

    match_obj = get_object_or_404(qs, pk=match_id)
    if match_obj.draw.edition_id != live_edition.id:
        raise HttpError(
            400,
            "Result entry is only open for the current active edition.",
        )

    ent_a = match_obj.entrant_a
    ent_b = match_obj.entrant_b
    if (
        match_obj.outcome_type == TournamentMatch.OutcomeType.BYE
        or (ent_a and ent_a.is_bye)
        or (ent_b and ent_b.is_bye)
    ):
        raise HttpError(400, "Cannot record a result for a BYE match.")

    if (
        ent_a is None
        or ent_b is None
        or _is_entrant_pending_feeder(ent_a)
        or _is_entrant_pending_feeder(ent_b)
    ):
        raise HttpError(
            400,
            "Both sides must be decided before a match result can be recorded.",
        )

    a_comp_ids = {m.competitor_id for m in ent_a.members.all() if m.competitor_id}
    b_comp_ids = {m.competitor_id for m in ent_b.members.all() if m.competitor_id}

    in_a = bool(user_comp_ids & a_comp_ids)
    in_b = bool(user_comp_ids & b_comp_ids)
    if in_a == in_b:
        if not in_a:
            raise HttpError(
                403,
                "You can only record or edit results for your own matches.",
            )
        raise HttpError(400, "Ambiguous match membership for this account.")

    my_side = "a" if in_a else "b"
    return competition, live_edition, match_obj, my_side


def _find_partner_name(
    entrant: DrawEntrant,
    user_comp_ids: set[int],
) -> str | None:
    if not entrant.draw.is_doubles:
        return None
    others = []
    for member in sorted(entrant.members.all(), key=lambda m: (m.slot, m.id or 0)):
        if member.competitor_id in user_comp_ids:
            continue
        if member.competitor is not None:
            others.append(member.competitor.full_display_name)
        elif member.raw_name:
            others.append(member.raw_name)
    return " & ".join(others) if others else None


class CompetitionResultService:
    """Service layer for player self-entry of competition match results."""

    @staticmethod
    def get_entry_context(user, competition_slug: str) -> dict:
        competition = get_object_or_404(Competition, slug=competition_slug)
        scoring_format = get_scoring_format(competition)
        user_comps = get_user_competitors(user)
        user_comp_ids = {c.id for c in user_comps}
        primary_comp = user_comps[0] if user_comps else None

        live_edition = get_live_edition_for_competition(competition)
        if live_edition is None:
            latest_pub = (
                CompetitionEdition.objects.filter(
                    competition=competition,
                    is_public=True,
                )
                .select_related("competition")
                .order_by("-year")
                .first()
            )
            if (
                latest_pub is not None
                and latest_pub.status == CompetitionEdition.Status.UPCOMING
            ):
                closed_reason = (
                    f"{latest_pub.name} has not started yet. "
                    "Result entry opens once the tournament is active."
                )
            elif latest_pub is not None and latest_pub.status in {
                CompetitionEdition.Status.COMPLETED,
                CompetitionEdition.Status.ARCHIVED,
            }:
                closed_reason = (
                    f"{latest_pub.name} is now completed. "
                    "Result entry is only open while a tournament is active."
                )
            else:
                closed_reason = (
                    f"There is no active edition of {competition.name} "
                    "open for result entry right now."
                )
            return {
                "competition_slug": competition.slug,
                "competition_name": competition.name,
                "competition_type": competition.competition_type,
                "accent_color": competition.accent_color,
                "scoring_format": scoring_format,
                "has_active_edition": False,
                "is_open": False,
                "closed_reason": closed_reason,
                "edition": None,
                "has_competitor_profile": bool(primary_comp),
                "competitor_id": primary_comp.id if primary_comp else None,
                "competitor_slug": (
                    (primary_comp.slug or str(primary_comp.id))
                    if primary_comp
                    else None
                ),
                "playable_matches": [],
                "draw_statuses": [],
                "entered_matches": [],
            }

        if not user_comp_ids:
            return {
                "competition_slug": competition.slug,
                "competition_name": competition.name,
                "competition_type": competition.competition_type,
                "accent_color": competition.accent_color,
                "scoring_format": scoring_format,
                "has_active_edition": True,
                "is_open": True,
                "closed_reason": None,
                "edition": _serialize_edition_summary(live_edition),
                "has_competitor_profile": False,
                "competitor_id": None,
                "competitor_slug": None,
                "playable_matches": [],
                "draw_statuses": [],
                "entered_matches": [],
            }

        draws = sorted(
            live_edition.draws.select_related(
                "parent_draw", "champion_entrant", "runner_up_entrant"
            ).prefetch_related(
                "rounds",
                Prefetch(
                    "entrants",
                    queryset=DrawEntrant.objects.select_related(
                        "draw", "feeder_match__round", "feeder_eligible_entrant"
                    ).prefetch_related(
                        Prefetch(
                            "members",
                            queryset=DrawEntrantMember.objects.select_related(
                                "competitor__ladder_player"
                            ),
                        )
                    ),
                ),
                Prefetch(
                    "matches",
                    queryset=TournamentMatch.objects.select_related(
                        "round",
                        "draw__edition__competition",
                        "draw__edition__handicap_ruleset",
                        "entrant_a__feeder_match__round",
                        "entrant_a__feeder_eligible_entrant",
                        "entrant_b__feeder_match__round",
                        "entrant_b__feeder_eligible_entrant",
                        "winner",
                        "source_match_a__entrant_a",
                        "source_match_a__entrant_b",
                        "source_match_b__entrant_a",
                        "source_match_b__entrant_b",
                    ).prefetch_related(
                        "entrant_a__members__competitor__ladder_player",
                        "entrant_a__feeder_match__entrant_a__members__competitor",
                        "entrant_a__feeder_match__entrant_b__members__competitor",
                        "entrant_a__feeder_eligible_entrant__members__competitor",
                        "entrant_b__members__competitor__ladder_player",
                        "entrant_b__feeder_match__entrant_a__members__competitor",
                        "entrant_b__feeder_match__entrant_b__members__competitor",
                        "entrant_b__feeder_eligible_entrant__members__competitor",
                        "source_match_a__entrant_a__members__competitor",
                        "source_match_a__entrant_b__members__competitor",
                        "source_match_b__entrant_a__members__competitor",
                        "source_match_b__entrant_b__members__competitor",
                    ).order_by("round__round_number", "position_in_round", "id"),
                ),
            ),
            key=draw_sort_key,
        )

        plate_by_parent_id: dict[int, Draw] = {}
        plate_by_slug: dict[str, Draw] = {}
        for d in draws:
            if d.is_plate:
                plate_by_slug[d.slug] = d
                if d.parent_draw_id is not None:
                    plate_by_parent_id[d.parent_draw_id] = d

        playable_matches: list[dict] = []
        draw_statuses: list[dict] = []
        entered_matches: list[dict] = []

        for draw in draws:
            all_entrants = list(draw.entrants.all())
            all_matches = list(draw.matches.all())
            total_rounds = (
                max((r.round_number for r in draw.rounds.all()), default=0) or None
            )

            user_entrants = []
            for ent in all_entrants:
                if ent.is_bye:
                    continue
                ent_comp_ids = {
                    m.competitor_id for m in ent.members.all() if m.competitor_id
                }
                if ent_comp_ids & user_comp_ids:
                    user_entrants.append(ent)

            if not user_entrants:
                continue

            # Index downstream links in this draw once
            next_by_source: dict[int, list[TournamentMatch]] = {}
            for m in all_matches:
                if m.source_match_a_id is not None:
                    next_by_source.setdefault(m.source_match_a_id, []).append(m)
                if m.source_match_b_id is not None:
                    next_by_source.setdefault(m.source_match_b_id, []).append(m)

            linked_plate = plate_by_parent_id.get(draw.id) or plate_by_slug.get(
                f"{draw.slug}-plate"
            )
            linked_plate_has_matches = bool(
                linked_plate is not None and len(list(linked_plate.matches.all())) > 0
            )
            linked_plate_entrants = (
                list(linked_plate.entrants.all()) if linked_plate is not None else []
            )
            user_in_linked_plate = False
            if linked_plate_has_matches:
                for pe in linked_plate_entrants:
                    if pe.is_bye:
                        continue
                    if {
                        m.competitor_id for m in pe.members.all() if m.competitor_id
                    } & user_comp_ids:
                        user_in_linked_plate = True
                        break

            for user_ent in user_entrants:
                ent_matches = [
                    m
                    for m in all_matches
                    if m.entrant_a_id == user_ent.id or m.entrant_b_id == user_ent.id
                ]

                ready_for_ent: list[tuple[TournamentMatch, str, DrawEntrant]] = []
                decided_for_ent: list[tuple[TournamentMatch, str, DrawEntrant]] = []
                waiting_match: TournamentMatch | None = None
                loss_match: tuple[TournamentMatch, str, DrawEntrant] | None = None

                for m in ent_matches:
                    my_side = "a" if m.entrant_a_id == user_ent.id else "b"
                    opp_ent = m.entrant_b if my_side == "a" else m.entrant_a
                    is_bye_match = bool(
                        m.outcome_type == TournamentMatch.OutcomeType.BYE
                        or (opp_ent is not None and opp_ent.is_bye)
                    )
                    if is_bye_match:
                        continue

                    if _is_match_decided(m):
                        if opp_ent is not None and not opp_ent.is_bye:
                            decided_for_ent.append((m, my_side, opp_ent))
                            if m.winner_id is not None and m.winner_id != user_ent.id:
                                loss_match = (m, my_side, opp_ent)
                            opp_label = format_entrant_label(
                                opp_ent, authenticated=True
                            )
                            my_sets = _orient_sets_for_player(m.sets_json, my_side)
                            score_display = _format_player_score_display(
                                outcome_type=m.outcome_type,
                                my_sets=my_sets,
                                raw_score=m.raw_score,
                            )
                            lock_reason = _get_match_edit_lock_reason(m)
                            entered_matches.append(
                                {
                                    "match_id": m.id,
                                    "draw_id": draw.id,
                                    "draw_slug": draw.slug,
                                    "draw_name": draw.name,
                                    "is_doubles": bool(draw.is_doubles),
                                    "is_plate": bool(draw.is_plate),
                                    "round_number": m.round.round_number,
                                    "round_name": m.round.name,
                                    "my_side": my_side,
                                    "opponent_label": opp_label,
                                    "did_win": bool(m.winner_id == user_ent.id),
                                    "outcome_type": m.outcome_type,
                                    "sets": my_sets,
                                    "score_display": score_display,
                                    "raw_score": m.raw_score or "",
                                    "played_at": m.played_at,
                                    "can_edit": lock_reason is None,
                                    "can_delete": lock_reason is None,
                                    "lock_reason": lock_reason,
                                    "third_set_format": resolve_match_third_set_format(
                                        m, total_rounds=total_rounds
                                    ),
                                }
                            )
                    elif (
                        m.winner_id is None
                        and m.outcome_type == TournamentMatch.OutcomeType.UNPLAYED
                    ):
                        if (
                            opp_ent is not None
                            and not opp_ent.is_bye
                            and not _is_entrant_pending_feeder(opp_ent)
                        ):
                            ready_for_ent.append((m, my_side, opp_ent))
                            my_label = format_entrant_label(
                                user_ent, authenticated=True
                            )
                            opp_label = format_entrant_label(
                                opp_ent, authenticated=True
                            )
                            hc = None
                            if live_edition.handicap_ruleset_id is not None:
                                hc = (
                                    m.handicap_snapshot_json
                                    or compute_match_handicap_snapshot(m)
                                )
                            playable_matches.append(
                                {
                                    "match_id": m.id,
                                    "draw_id": draw.id,
                                    "draw_slug": draw.slug,
                                    "draw_name": draw.name,
                                    "is_doubles": bool(draw.is_doubles),
                                    "is_plate": bool(draw.is_plate),
                                    "gender_category": draw.gender_category,
                                    "round_number": m.round.round_number,
                                    "round_name": m.round.name,
                                    "deadline_date": m.round.deadline_date,
                                    "my_side": my_side,
                                    "my_entrant_id": user_ent.id,
                                    "opponent_entrant_id": opp_ent.id,
                                    "my_label": my_label,
                                    "partner_name": _find_partner_name(
                                        user_ent, user_comp_ids
                                    ),
                                    "opponent_label": opp_label,
                                    "opponent_members": serialize_entrant_members(
                                        opp_ent, authenticated=True
                                    ),
                                    "my_grade": user_ent.effective_grade or "",
                                    "opponent_grade": opp_ent.effective_grade or "",
                                    "handicap": hc,
                                    "third_set_format": resolve_match_third_set_format(
                                        m, total_rounds=total_rounds
                                    ),
                                }
                            )
                        elif waiting_match is None:
                            waiting_match = m

                # Per-draw status summary
                if draw.champion_entrant_id == user_ent.id:
                    draw_statuses.append(
                        {
                            "draw_id": draw.id,
                            "draw_slug": draw.slug,
                            "draw_name": draw.name,
                            "is_doubles": bool(draw.is_doubles),
                            "is_plate": bool(draw.is_plate),
                            "status": "champion",
                            "summary": f"Champion of {draw.name}",
                            "reached_round_name": "Winner",
                            "current_round_name": None,
                            "opponent_label": None,
                            "score_display": None,
                            "main_entrant_id": None,
                            "plate_opt_out": False,
                            "can_toggle_plate_opt_out": False,
                        }
                    )
                elif draw.runner_up_entrant_id == user_ent.id:
                    opp_lbl = (
                        format_entrant_label(loss_match[2], authenticated=True)
                        if loss_match
                        else None
                    )
                    loss_score = (
                        _format_player_score_display(
                            outcome_type=loss_match[0].outcome_type,
                            my_sets=_orient_sets_for_player(
                                loss_match[0].sets_json, loss_match[1]
                            ),
                            raw_score=loss_match[0].raw_score,
                        )
                        if loss_match
                        else None
                    )
                    draw_statuses.append(
                        {
                            "draw_id": draw.id,
                            "draw_slug": draw.slug,
                            "draw_name": draw.name,
                            "is_doubles": bool(draw.is_doubles),
                            "is_plate": bool(draw.is_plate),
                            "status": "runner_up",
                            "summary": (
                                f"Runner-up — lost Final to {opp_lbl}"
                                if opp_lbl
                                else f"Runner-up in {draw.name}"
                            ),
                            "reached_round_name": (
                                loss_match[0].round.name if loss_match else "Final"
                            ),
                            "current_round_name": None,
                            "opponent_label": opp_lbl,
                            "score_display": loss_score,
                            "main_entrant_id": None,
                            "plate_opt_out": False,
                            "can_toggle_plate_opt_out": False,
                        }
                    )
                elif ready_for_ent:
                    m_r, _, opp_r = ready_for_ent[0]
                    opp_lbl = format_entrant_label(opp_r, authenticated=True)
                    draw_statuses.append(
                        {
                            "draw_id": draw.id,
                            "draw_slug": draw.slug,
                            "draw_name": draw.name,
                            "is_doubles": bool(draw.is_doubles),
                            "is_plate": bool(draw.is_plate),
                            "status": "ready",
                            "summary": f"Ready in {m_r.round.name} vs {opp_lbl}",
                            "reached_round_name": m_r.round.name,
                            "current_round_name": m_r.round.name,
                            "opponent_label": opp_lbl,
                            "score_display": None,
                            "main_entrant_id": None,
                            "plate_opt_out": False,
                            "can_toggle_plate_opt_out": False,
                        }
                    )
                elif not all_matches:
                    draw_statuses.append(
                        {
                            "draw_id": draw.id,
                            "draw_slug": draw.slug,
                            "draw_name": draw.name,
                            "is_doubles": bool(draw.is_doubles),
                            "is_plate": bool(draw.is_plate),
                            "status": "not_drawn",
                            "summary": "Bracket not yet drawn.",
                            "reached_round_name": None,
                            "current_round_name": None,
                            "opponent_label": None,
                            "score_display": None,
                            "main_entrant_id": None,
                            "plate_opt_out": False,
                            "can_toggle_plate_opt_out": False,
                        }
                    )
                elif loss_match is not None:
                    lm, l_side, l_opp = loss_match
                    opp_lbl = format_entrant_label(l_opp, authenticated=True)
                    loss_score = _format_player_score_display(
                        outcome_type=lm.outcome_type,
                        my_sets=_orient_sets_for_player(lm.sets_json, l_side),
                        raw_score=lm.raw_score,
                    )

                    is_plate_eligible_waiting = False
                    if not draw.is_plate and not linked_plate_has_matches:
                        pv = preview_plate_candidates(draw)
                        is_plate_eligible_waiting = any(
                            c["kind"] == "confirmed"
                            and c["main_entrant_id"] == user_ent.id
                            for c in pv["candidates"]
                        )

                    if is_plate_eligible_waiting:
                        summary = (
                            "Opted out of Plate draw."
                            if user_ent.plate_opt_out
                            else "Eligible for Plate — waiting for draw."
                        )
                        draw_statuses.append(
                            {
                                "draw_id": draw.id,
                                "draw_slug": draw.slug,
                                "draw_name": draw.name,
                                "is_doubles": bool(draw.is_doubles),
                                "is_plate": False,
                                "status": "awaiting_plate_draw",
                                "summary": summary,
                                "reached_round_name": lm.round.name,
                                "current_round_name": None,
                                "opponent_label": opp_lbl,
                                "score_display": loss_score,
                                "main_entrant_id": user_ent.id,
                                "plate_opt_out": bool(user_ent.plate_opt_out),
                                "can_toggle_plate_opt_out": True,
                            }
                        )
                    elif user_in_linked_plate and linked_plate is not None:
                        draw_statuses.append(
                            {
                                "draw_id": draw.id,
                                "draw_slug": draw.slug,
                                "draw_name": draw.name,
                                "is_doubles": bool(draw.is_doubles),
                                "is_plate": False,
                                "status": "in_plate",
                                "summary": (
                                    f"Reached {lm.round.name} — entered {linked_plate.name}"
                                ),
                                "reached_round_name": lm.round.name,
                                "current_round_name": None,
                                "opponent_label": opp_lbl,
                                "score_display": loss_score,
                                "main_entrant_id": None,
                                "plate_opt_out": False,
                                "can_toggle_plate_opt_out": False,
                            }
                        )
                    else:
                        draw_statuses.append(
                            {
                                "draw_id": draw.id,
                                "draw_slug": draw.slug,
                                "draw_name": draw.name,
                                "is_doubles": bool(draw.is_doubles),
                                "is_plate": bool(draw.is_plate),
                                "status": "knocked_out",
                                "summary": (
                                    f"Reached {lm.round.name} — lost to {opp_lbl}"
                                ),
                                "reached_round_name": lm.round.name,
                                "current_round_name": None,
                                "opponent_label": opp_lbl,
                                "score_display": loss_score,
                                "main_entrant_id": None,
                                "plate_opt_out": False,
                                "can_toggle_plate_opt_out": False,
                            }
                        )
                elif waiting_match is not None:
                    other_ent = (
                        waiting_match.entrant_b
                        if waiting_match.entrant_a_id == user_ent.id
                        else waiting_match.entrant_a
                    )
                    other_source = (
                        waiting_match.source_match_b
                        if waiting_match.entrant_a_id == user_ent.id
                        else waiting_match.source_match_a
                    )
                    if _is_entrant_pending_feeder(other_ent):
                        opp_wait = format_entrant_label(other_ent, authenticated=True)
                        summary = (
                            f"Waiting in {waiting_match.round.name} — opponent is {opp_wait}"
                        )
                    elif (
                        other_source is not None
                        and other_source.entrant_a is not None
                        and other_source.entrant_b is not None
                        and not other_source.entrant_a.is_bye
                        and not other_source.entrant_b.is_bye
                    ):
                        ea_lbl = format_entrant_label(
                            other_source.entrant_a, authenticated=True
                        )
                        eb_lbl = format_entrant_label(
                            other_source.entrant_b, authenticated=True
                        )
                        opp_wait = f"{ea_lbl} or {eb_lbl}"
                        summary = (
                            f"Through to {waiting_match.round.name} — waiting on "
                            f"{ea_lbl} vs {eb_lbl}"
                        )
                    else:
                        opp_wait = None
                        summary = (
                            f"Through to {waiting_match.round.name} — awaiting opponent."
                        )
                    draw_statuses.append(
                        {
                            "draw_id": draw.id,
                            "draw_slug": draw.slug,
                            "draw_name": draw.name,
                            "is_doubles": bool(draw.is_doubles),
                            "is_plate": bool(draw.is_plate),
                            "status": "awaiting_opponent",
                            "summary": summary,
                            "reached_round_name": waiting_match.round.name,
                            "current_round_name": waiting_match.round.name,
                            "opponent_label": opp_wait,
                            "score_display": None,
                            "main_entrant_id": None,
                            "plate_opt_out": False,
                            "can_toggle_plate_opt_out": False,
                        }
                    )

        entered_matches.sort(
            key=lambda item: (
                item["played_at"] or datetime.date.min,
                item["match_id"],
            ),
            reverse=True,
        )

        return {
            "competition_slug": competition.slug,
            "competition_name": competition.name,
            "competition_type": competition.competition_type,
            "accent_color": competition.accent_color,
            "scoring_format": scoring_format,
            "has_active_edition": True,
            "is_open": True,
            "closed_reason": None,
            "edition": _serialize_edition_summary(live_edition),
            "has_competitor_profile": True,
            "competitor_id": primary_comp.id if primary_comp else None,
            "competitor_slug": (
                (primary_comp.slug or str(primary_comp.id))
                if primary_comp
                else None
            ),
            "playable_matches": playable_matches,
            "draw_statuses": draw_statuses,
            "entered_matches": entered_matches,
        }

    @staticmethod
    def submit_or_edit_result(
        user,
        competition_slug: str,
        match_id: int,
        body,
        *,
        is_edit: bool,
    ) -> dict:
        with transaction.atomic():
            competition, live_edition, match_obj, my_side = (
                _get_participant_match_and_side(
                    user, competition_slug, match_id, lock_row=True
                )
            )
            if is_edit:
                if not _is_match_decided(match_obj):
                    raise HttpError(
                        400,
                        "This match does not have a recorded result to edit yet.",
                    )
                lock_reason = _get_match_edit_lock_reason(match_obj)
                if lock_reason is not None:
                    raise HttpError(400, lock_reason)
            else:
                if _is_match_decided(match_obj):
                    raise HttpError(
                        400,
                        "A result has already been recorded for this match.",
                    )

            total_rounds = match_obj.draw.rounds.aggregate(
                max_rn=Max("round_number")
            )["max_rn"]
            effective_third_set = resolve_match_third_set_format(
                match_obj, total_rounds=total_rounds
            )
            resolved_ab, outcome_type, sets_json, raw_score = (
                _validate_and_normalize_submission(
                    scoring_format=effective_third_set,
                    my_side=my_side,
                    outcome=body.outcome,
                    winner_side=body.winner_side,
                    sets=list(body.sets or []),
                )
            )

            notif_ctx = capture_match_notification_context(match_obj)
            match_obj.winner_id = (
                match_obj.entrant_a_id
                if resolved_ab == "a"
                else match_obj.entrant_b_id
            )
            match_obj.outcome_type = outcome_type
            match_obj.sets_json = sets_json
            match_obj.raw_score = raw_score[:150]
            if match_obj.played_at is None:
                match_obj.played_at = datetime.date.today()
            match_obj.entered_by = user

            snap = compute_match_handicap_snapshot(match_obj)
            if snap is not None:
                match_obj.handicap_snapshot_json = snap

            match_obj.save()
            propagated_ids = propagate_match_winner(match_obj)

            if not is_edit and match_obj.result_notified_at is None:
                match_obj.result_notified_at = timezone.now()
                match_obj.save(update_fields=["result_notified_at"])
                notify_tournament_match_decided(
                    match_obj,
                    prev_winner_id=notif_ctx["prev_winner_id"],
                    actor_user_id=getattr(user, "id", None),
                    pending_plate_entrant_ids=notif_ctx[
                        "pending_plate_entrant_ids"
                    ],
                )

        opp_ent = (
            match_obj.entrant_b if my_side == "a" else match_obj.entrant_a
        )
        opp_label = format_entrant_label(opp_ent, authenticated=True)
        verb = "Updated" if is_edit else "Saved"
        return {
            "detail": (
                f"{verb} {match_obj.draw.name} ({match_obj.round.name}) "
                f"vs {opp_label}."
            ),
            "match_id": match_obj.id,
            "propagated_match_ids": propagated_ids,
        }

    @staticmethod
    def delete_result(user, competition_slug: str, match_id: int) -> dict:
        with transaction.atomic():
            _, _, match_obj, my_side = _get_participant_match_and_side(
                user, competition_slug, match_id, lock_row=True
            )
            if not _is_match_decided(match_obj):
                raise HttpError(
                    400,
                    "This match does not have a recorded result to delete.",
                )
            lock_reason = _get_match_edit_lock_reason(match_obj)
            if lock_reason is not None:
                raise HttpError(400, lock_reason)

            match_obj.winner = None
            match_obj.outcome_type = TournamentMatch.OutcomeType.UNPLAYED
            match_obj.sets_json = []
            match_obj.raw_score = ""
            match_obj.played_at = None
            match_obj.entered_by = None
            match_obj.save(
                update_fields=[
                    "winner",
                    "outcome_type",
                    "sets_json",
                    "raw_score",
                    "played_at",
                    "entered_by",
                ]
            )
            propagated_ids = propagate_match_winner(match_obj)

        opp_ent = (
            match_obj.entrant_b if my_side == "a" else match_obj.entrant_a
        )
        opp_label = format_entrant_label(opp_ent, authenticated=True)
        return {
            "detail": (
                f"Deleted result for {match_obj.draw.name} ({match_obj.round.name}) "
                f"vs {opp_label}."
            ),
            "match_id": match_obj.id,
            "propagated_match_ids": propagated_ids,
        }

    @staticmethod
    def set_plate_opt_out(
        user,
        competition_slug: str,
        entrant_id: int,
        opt_out: bool,
    ) -> dict:
        competition = get_object_or_404(Competition, slug=competition_slug)
        live_edition = get_live_edition_for_competition(competition)
        if live_edition is None:
            raise HttpError(
                400,
                f"{competition.name} does not currently have an active tournament open.",
            )

        user_comp_ids = {c.id for c in get_user_competitors(user)}
        if not user_comp_ids:
            raise HttpError(
                403,
                "Your account is not linked to a competitor profile.",
            )

        entrant = get_object_or_404(
            DrawEntrant.objects.select_related("draw").prefetch_related("members"),
            pk=entrant_id,
        )
        draw = entrant.draw
        if draw.edition_id != live_edition.id:
            raise HttpError(
                400,
                "Plate opt-out is only available for the current active edition.",
            )
        if draw.is_plate or entrant.is_bye:
            raise HttpError(
                400,
                "Plate opt-out only applies to Main draw entrants.",
            )

        ent_comp_ids = {
            m.competitor_id for m in entrant.members.all() if m.competitor_id
        }
        if not (user_comp_ids & ent_comp_ids):
            raise HttpError(
                403,
                "You can only update Plate eligibility for your own entry.",
            )

        pv = preview_plate_candidates(draw)
        if pv["existing_plate_matches_count"] > 0:
            raise HttpError(
                400,
                "The Plate draw has already been generated. Contact an organiser to withdraw.",
            )
        if not any(
            c["kind"] == "confirmed" and c["main_entrant_id"] == entrant.id
            for c in pv["candidates"]
        ):
            raise HttpError(
                400,
                "This entry is not currently in the confirmed Plate queue.",
            )

        entrant.plate_opt_out = bool(opt_out)
        entrant.save(update_fields=["plate_opt_out"])
        return {
            "entrant_id": entrant.id,
            "plate_opt_out": entrant.plate_opt_out,
            "detail": (
                f"Opted out of {draw.name} Plate."
                if entrant.plate_opt_out
                else f"Opted back in to {draw.name} Plate."
            ),
        }
