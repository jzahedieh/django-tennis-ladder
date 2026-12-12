import datetime

from django.utils import timezone

from api.notifications import notify_users_after_commit
from ladder.models import Ladder, LadderSubscription, Player, Result, Season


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


def _format_division_numbers(divisions: list[int]) -> str:
    if len(divisions) == 1:
        return f"Division {divisions[0]}"
    if len(divisions) == 2:
        return f"Divisions {divisions[0]} & {divisions[1]}"
    return (
        f"Divisions {', '.join(str(d) for d in divisions[:-1])} "
        f"& {divisions[-1]}"
    )


def notify_ladder_season_published(season: Season) -> int:
    """
    Notify subscribed users once when a draft ladder season is published live
    (is_draft transitions from True to False).
    """
    if season.is_draft:
        return 0
    if season.published_notified_at is not None:
        return 0
    if season.end_date < datetime.date.today():
        return 0

    subs = list(
        LadderSubscription.objects.filter(
            ladder__season=season,
            user__is_active=True,
        )
        .select_related("ladder")
        .order_by("ladder__division")
    )
    if not subs:
        return 0

    now_ts = timezone.now()
    claimed = Season.objects.filter(
        pk=season.pk,
        published_notified_at__isnull=True,
    ).update(published_notified_at=now_ts)
    if claimed == 0:
        return 0
    season.published_notified_at = now_ts

    ladders_by_user: dict[int, list[Ladder]] = {}
    seen_pairs: set[tuple[int, int]] = set()
    for sub in subs:
        key = (sub.user_id, sub.ladder_id)
        if key not in seen_pairs:
            seen_pairs.add(key)
            ladders_by_user.setdefault(sub.user_id, []).append(sub.ladder)

    season_label = str(season)
    title = f"{season_label} Ladder Live"
    year = season.start_date.year
    season_round = season.season_round

    notifications_by_user: dict[int, dict] = {}
    for uid, user_ladders in ladders_by_user.items():
        if len(user_ladders) == 1:
            ladder = user_ladders[0]
            body = (
                f"Division {ladder.division} is now live — "
                "tap to view your opponents."
            )
            href = f"/{year}/round/{season_round}/division/{ladder.division}"
            data = {
                "href": href,
                "type": "ladder_season_published",
                "season_id": season.id,
                "ladder_id": ladder.id,
            }
        else:
            divs_str = _format_division_numbers(
                [ld.division for ld in user_ladders]
            )
            body = f"The new ladder round is live ({divs_str}) — tap to view."
            href = f"/{year}/round/{season_round}"
            data = {
                "href": href,
                "type": "ladder_season_published",
                "season_id": season.id,
            }

        notifications_by_user[uid] = {
            "title": title,
            "body": body,
            "data": data,
        }

    return notify_users_after_commit(notifications_by_user)
