from django.contrib.auth.models import Group
from django.db.models import Exists, Q
from django.http import HttpResponse
from django.shortcuts import get_object_or_404
from ninja import Router

from api.auth import OptionalJWTAuth, is_authenticated_request
from api.caching import apply_api_cache_headers
from api.schemas.players import (
    HeadToHeadOut,
    PlayerProfileOut,
    PlayerSearchOut,
)
from api.serializers import serialize_h2h_summary
from competitions.models import Competition, DrawEntrant, EditionRating
from competitions.permissions import BROOKSIDE_ORGANISER_GROUP, get_request_user
from competitions.privacy import can_view_non_public_editions
from competitions.schemas import PlayerCompetitionProfileOut
from competitions.services.profiles import build_player_competition_profile_for_request
from ladder.models import Player
from ladder.services.player import PlayerStatsService

router = Router(auth=OptionalJWTAuth())


def _player_has_visible_competition_history(
    player: Player, request, *, authenticated: bool
) -> bool:
    include_non_public = can_view_non_public_editions(request)
    entrant_qs = DrawEntrant.objects.filter(members__player=player)
    rating_qs = EditionRating.objects.filter(
        Q(player=player) | Q(player_a=player) | Q(player_b=player)
    )
    if not include_non_public:
        auth_obj = get_request_user(request)
        if authenticated and auth_obj is not None and getattr(auth_obj, "pk", None):
            is_brookside_org = Exists(
                Group.objects.filter(
                    name=BROOKSIDE_ORGANISER_GROUP,
                    user=auth_obj.pk,
                )
            )
            entrant_qs = entrant_qs.filter(
                Q(draw__edition__is_public=True)
                | (
                    Q(
                        draw__edition__competition__competition_type=Competition.CompetitionType.HANDICAP
                    )
                    & is_brookside_org
                )
            )
            rating_qs = rating_qs.filter(
                Q(edition__is_public=True)
                | (
                    Q(
                        edition__competition__competition_type=Competition.CompetitionType.HANDICAP
                    )
                    & is_brookside_org
                )
            )
        else:
            entrant_qs = entrant_qs.filter(draw__edition__is_public=True)
            rating_qs = rating_qs.filter(edition__is_public=True)
    return entrant_qs.exists() or rating_qs.exists()


@router.get("/search/", response=PlayerSearchOut)
def search_players(request, q: str = "", limit: int = 10):
    query = (q or "").strip()
    if len(query) < 2:
        return {"options": []}

    clamped_limit = max(1, min(limit, 25))
    options = PlayerStatsService.autocomplete_players(
        query=query,
        authenticated=is_authenticated_request(request),
        limit=clamped_limit,
    )
    return {"options": options}


@router.get("/{player_id}/", response=PlayerProfileOut)
def player_profile(request, response: HttpResponse, player_id: str):
    player = get_object_or_404(
        Player.objects.prefetch_related("result_player"), slug=player_id
    )
    apply_api_cache_headers(
        request,
        response,
        is_public_cacheable=True,
        is_historic=False,
        allow_private_client_cache=False,
    )
    authenticated = is_authenticated_request(request)
    data = PlayerStatsService.get_player_profile(
        player=player, authenticated=authenticated
    )

    raw_stats = dict(data["player_stats"])
    raw_stats.setdefault("completion_rate", "- %")

    raw_insights = dict(data["insights"])
    raw_insights["most_played_rival"] = serialize_h2h_summary(
        raw_insights.get("most_played_rival")
    )
    raw_insights["favourite_rival"] = serialize_h2h_summary(
        raw_insights.get("favourite_rival")
    )
    raw_insights["toughest_rival"] = serialize_h2h_summary(
        raw_insights.get("toughest_rival")
    )

    season_history = []
    for lg in data["league_set"]:
        st = lg.computed_stats
        season_obj = lg.ladder.season
        season_history.append(
            {
                "league_id": lg.id,
                "season_id": season_obj.id,
                "season_name": str(season_obj),
                "year": season_obj.start_date.year,
                "season_round": season_obj.season_round,
                "division": lg.ladder.division,
                "total_points": float(st["total_points"]),
                "games": int(st["games"]),
                "scheduled_matches": int(lg.scheduled_matches),
                "points_per_game": round(float(st["pointsdivgames"]), 2),
                "won_count": int(st["won_count"]),
                "pct_played": round(float(st["percplayed"]), 1),
                "is_division_winner": bool(lg.is_division_winner),
                "division_rank": lg.division_rank,
                "division_size": lg.division_size,
                "podium_place": lg.podium_place,
                "centile": lg.centile,
                "rank": lg.centile_rank,
                "total_players": lg.centile_total,
            }
        )

    has_comp = _player_has_visible_competition_history(
        player, request, authenticated=authenticated
    )

    return {
        "player_id": player.id,
        "player_slug": player.slug or str(player.id),
        "player_name": data["player_name"],
        "is_anonymized": bool(player.is_anonymized),
        "is_authenticated_view": authenticated,
        "has_ladder_history": len(season_history) > 0,
        "has_competition_history": has_comp,
        "stats": raw_stats,
        "insights": raw_insights,
        "centile_chart_data": data["centile_chart_data"],
        "head_to_head": [serialize_h2h_summary(h) for h in data["head"]],
        "season_history": season_history,
    }


@router.get("/{player_id}/competitions/", response=PlayerCompetitionProfileOut)
def player_competitions_profile(request, response: HttpResponse, player_id: str):
    player = get_object_or_404(Player, slug=player_id)
    apply_api_cache_headers(
        request,
        response,
        is_public_cacheable=True,
        is_historic=False,
        allow_private_client_cache=False,
    )
    authenticated = is_authenticated_request(request)
    return build_player_competition_profile_for_request(
        player, request, authenticated=authenticated
    )


@router.get("/{player_id}/vs/{opponent_id}/", response=HeadToHeadOut)
def head_to_head(request, response: HttpResponse, player_id: str, opponent_id: str):
    player = get_object_or_404(Player, slug=player_id)
    opponent = get_object_or_404(Player, slug=opponent_id)
    apply_api_cache_headers(
        request,
        response,
        is_public_cacheable=True,
        is_historic=False,
        allow_private_client_cache=False,
    )
    authenticated = is_authenticated_request(request)

    data = PlayerStatsService.get_head_to_head(
        player=player, opponent=opponent, authenticated=authenticated
    )

    matches = [
        {
            "date_added": m["date_added"],
            "year": m["year"],
            "season_round": m["season_round"],
            "division": m["division"],
            "ladder_full": m["ladder_full"],
            "ladder_short": m["ladder_short"],
            "player_won": m["player_won"],
            "is_incomplete": m["is_incomplete"],
            "is_injury": m["is_injury"],
            "winner_badge": m["winner_badge"],
            "loser_badge": m["loser_badge"],
            "winner_id": m["winner_id"],
            "winner_name": m["winner_name"],
            "loser_id": m["loser_id"],
            "loser_name": m["loser_name"],
            "winner_score": m["winner_score"],
            "losing_score": m["losing_score"],
            "player_score": m["player_score"],
            "opponent_score": m["opponent_score"],
            "score_display": m["score_display"],
            "is_close": m["is_close"],
        }
        for m in data["matches"]
    ]

    return {
        "player_id": player.id,
        "player_slug": player.slug or str(player.id),
        "player_name": data["player_name"],
        "opponent_id": opponent.id,
        "opponent_slug": opponent.slug or str(opponent.id),
        "opponent_name": data["opponent_name"],
        "stats": data["stats"],
        "matches": matches,
    }
