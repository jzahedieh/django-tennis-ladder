import datetime

from api.notifications import notify_users_after_commit
from ladder.models import Ladder, LadderSubscription, Player, Result


def _format_ladder_result_body(
    *,
    player_a: Player,
    score_a: int,
    player_b: Player,
    score_b: int,
    incomplete_reason: str | None,
) -> str:
    """Format a concise match result summary for ladder push notifications."""
    is_incomplete_time = (
        score_a < 9 and score_b < 9
    ) or incomplete_reason == Result.IncompleteReason.TIME

    if is_incomplete_time:
        if score_b > score_a:
            p1, s1, p2, s2 = player_b, score_b, player_a, score_a
        else:
            p1, s1, p2, s2 = player_a, score_a, player_b, score_b
        return (
            f"{p1.full_name(authenticated=True)} {s1}\u2013{s2} "
            f"{p2.full_name(authenticated=True)} (Inc.)"
        )

    if score_a == 9:
        winner, w_score, loser, l_score = player_a, score_a, player_b, score_b
    else:
        winner, w_score, loser, l_score = player_b, score_b, player_a, score_a

    suffix = (
        " (Ret.)"
        if incomplete_reason == Result.IncompleteReason.INJURY
        else ""
    )
    return (
        f"{winner.full_name(authenticated=True)} beat "
        f"{loser.full_name(authenticated=True)} {w_score}\u2013{l_score}{suffix}"
    )


def notify_ladder_result_entered(
    *,
    ladder: Ladder,
    player_a: Player,
    score_a: int,
    player_b: Player,
    score_b: int,
    incomplete_reason: str | None = None,
    actor_user_id: int | None = None,
    is_update: bool = False,
) -> int:
    """
    Notify subscribed users (excluding the actor) when a ladder match score is
    entered or updated in an active/recently ended published season.
    """
    season = ladder.season
    if season.is_draft:
        return 0
    if season.end_date < (datetime.date.today() - datetime.timedelta(days=14)):
        return 0

    qs = LadderSubscription.objects.filter(ladder=ladder, user__is_active=True)
    if actor_user_id is not None:
        qs = qs.exclude(user_id=actor_user_id)
    recipient_ids = list(qs.values_list("user_id", flat=True).distinct())
    if not recipient_ids:
        return 0

    title = (
        f"Division {ladder.division} Score Updated"
        if is_update
        else f"Division {ladder.division} Result"
    )
    body = _format_ladder_result_body(
        player_a=player_a,
        score_a=score_a,
        player_b=player_b,
        score_b=score_b,
        incomplete_reason=incomplete_reason,
    )
    href = f"/{season.start_date.year}/round/{season.season_round}/division/{ladder.division}"
    data = {
        "href": href,
        "type": "ladder_result",
        "ladder_id": ladder.id,
    }
    return notify_users_after_commit(
        {
            uid: {"title": title, "body": body, "data": data}
            for uid in recipient_ids
        }
    )
