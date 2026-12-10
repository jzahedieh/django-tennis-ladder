from collections import defaultdict
from django.db.models import Case, When, Value, FloatField, F, Sum

from ladder.models import League, Result

PODIUM_MEDALS = {
    1: {"place": 1, "medal": "gold", "ordinal": "1st", "label": "Gold"},
    2: {"place": 2, "medal": "silver", "ordinal": "2nd", "label": "Silver"},
    3: {"place": 3, "medal": "bronze", "ordinal": "3rd", "label": "Bronze"},
}


class CentileService:
    """
    Encapsulates the calculation of a player's centile standing across published seasons.
    
    Centile calculation:
      - Within each division of a season, players are ranked by total points scored (descending).
      - Ties in points are broken by initial league sort_order.
      - A player's overall club rank for the season is:
          (total players in higher divisions) + (player's rank within their division).
        Centile is measured from the bottom up across [0%, 100%], so Rank 1 is always 100%
        and Rank N is always 0%:
          round(((total_season_players - rank) / (total_season_players - 1)) * 100).
    """

    @staticmethod
    def calculate_centile(rank: int, total_players: int):
        """
        Computes integer centile in [0, 100] where rank=1 -> 100% and rank=total_players -> 0%.
        """
        if total_players <= 0 or rank <= 0:
            return None
        if total_players == 1:
            return 100
        return round(((total_players - rank) / (total_players - 1)) * 100)

    @classmethod
    def compute_season_standings(cls, season_ids) -> dict:
        """
        Given a collection of published season_ids, computes club-wide rankings,
        division ranks, top-3 podium placements, and division sizes in two bulk queries.
        """
        if not season_ids:
            return {
                "season_totals": {},
                "rank_by_league_id": {},
                "division_rank_by_league_id": {},
                "podium_by_league_id": {},
                "division_winner_league_ids": set(),
                "division_sizes": {},
            }

        # 1. Fetch total points for all players across relevant seasons in a single query
        points_expr = Case(
            When(result=9, then=Value(12.0)),  # 9 games + 2 win + 1 play = 12 pts
            default=F('result') + Value(1.0),   # loser games + 1 play pt
            output_field=FloatField(),
        )
        points_agg = (
            Result.objects
            .filter(ladder__season_id__in=season_ids, ladder__season__is_draft=False)
            .values('ladder__season_id', 'ladder__division', 'player_id')
            .annotate(total=Sum(points_expr))
        )
        points_map = {
            (row['ladder__season_id'], row['ladder__division'], row['player_id']): float(row['total'] or 0.0)
            for row in points_agg
        }

        # 2. Fetch all league entries in these seasons to compute division & club ranks
        all_season_leagues = (
            League.objects
            .filter(ladder__season_id__in=season_ids, ladder__season__is_draft=False)
            .values('id', 'player_id', 'ladder__season_id', 'ladder__division', 'sort_order')
            .order_by('ladder__season_id', 'ladder__division', 'sort_order', 'id')
        )

        # 3. Group leagues by season and division
        season_div_leagues = defaultdict(lambda: defaultdict(list))
        for lg in all_season_leagues:
            season_div_leagues[lg['ladder__season_id']][lg['ladder__division']].append(lg)

        # 4. Rank players across each division and the whole season:
        #    For each division (in ascending division order):
        #      Sort players by points (descending), then sort_order, then id
        season_totals = {}
        rank_by_league_id = {}
        division_rank_by_league_id = {}
        podium_by_league_id = {}
        division_winner_league_ids = set()
        division_sizes = {}

        for season_id, divisions in season_div_leagues.items():
            current_rank = 0
            for div_num in sorted(divisions.keys()):
                div_leagues = divisions[div_num]
                division_sizes[(season_id, div_num)] = len(div_leagues)
                div_leagues.sort(
                    key=lambda x: (
                        -points_map.get((season_id, div_num, x['player_id']), 0.0),
                        x['sort_order'],
                        x['id'],
                    )
                )

                for div_rank, item in enumerate(div_leagues, start=1):
                    current_rank += 1
                    rank_by_league_id[item['id']] = current_rank
                    division_rank_by_league_id[item['id']] = div_rank
                    pts = points_map.get((season_id, div_num, item['player_id']), 0.0)
                    if div_rank <= 3 and pts > 0:
                        podium_by_league_id[item['id']] = div_rank
                        if div_rank == 1:
                            division_winner_league_ids.add(item['id'])

            season_totals[season_id] = current_rank

        return {
            "season_totals": season_totals,
            "rank_by_league_id": rank_by_league_id,
            "division_rank_by_league_id": division_rank_by_league_id,
            "podium_by_league_id": podium_by_league_id,
            "division_winner_league_ids": division_winner_league_ids,
            "division_sizes": division_sizes,
        }

    @classmethod
    def compute_season_rankings(cls, season_ids, include_division_winners: bool = False):
        """
        Given a collection of published season_ids, computes club-wide rankings
        and total player counts per season in two bulk queries.
        Returns:
          (season_totals, rank_by_league_id)
          or (season_totals, rank_by_league_id, division_winner_league_ids, division_sizes) if include_division_winners=True.
        """
        standings = cls.compute_season_standings(season_ids)
        if include_division_winners:
            return (
                standings["season_totals"],
                standings["rank_by_league_id"],
                standings["division_winner_league_ids"],
                standings["division_sizes"],
            )
        return standings["season_totals"], standings["rank_by_league_id"]

    @staticmethod
    def build_podium_badges(podium_counts: dict[tuple[int, int], int]) -> list[dict]:
        """
        Formats {(place, division): count} counts into sorted Gold/Silver/Bronze badges.
        """
        badges = []
        for (place, div), cnt in sorted(podium_counts.items()):
            meta = PODIUM_MEDALS.get(place)
            if not meta or cnt <= 0:
                continue
            badges.append({
                "division": div,
                "place": place,
                "medal": meta["medal"],
                "ordinal": meta["ordinal"],
                "count": cnt,
                "is_div1": (div == 1),
                "label": f"Div {div}" if cnt == 1 else f"Div {div} \u00d7{cnt}",
            })
        return badges

    @staticmethod
    def format_medal_divisions_summary(podium_badges: list[dict], place: int) -> str:
        """
        Returns comma-separated division labels for the given podium place (e.g. 'Div 1, Div 2 ×2').
        """
        return ", ".join(b["label"] for b in podium_badges if b["place"] == place)

    @classmethod
    def get_player_centile_history(cls, player) -> dict:
        """
        Returns centile metrics and chart data for the given player.
        """
        player_leagues = list(
            player.league_set
            .filter(ladder__season__is_draft=False)
            .select_related('ladder__season')
            .order_by('ladder__season__start_date', 'ladder__season__season_round', 'ladder__division')
        )

        if not player_leagues:
            return {
                'by_league_id': {},
                'best_centile': "- %",
                'chart_data': [],
            }

        season_ids = {lg.ladder.season_id for lg in player_leagues}
        season_totals, rank_by_league_id = cls.compute_season_rankings(season_ids)

        by_league_id = {}
        chart_data = []
        best_centile_val = None

        for lg in player_leagues:
            season_id = lg.ladder.season_id
            total_players = season_totals.get(season_id, 0)
            rank = rank_by_league_id.get(lg.id, 0)
            centile = cls.calculate_centile(rank, total_players)
            if centile is not None:
                if best_centile_val is None or centile > best_centile_val:
                    best_centile_val = centile

            season_obj = lg.ladder.season
            entry = {
                'league_id': lg.id,
                'season_label': f"{season_obj.start_date.year} R{season_obj.season_round}",
                'season_name': str(season_obj),
                'division': lg.ladder.division,
                'rank': rank,
                'total_players': total_players,
                'centile': centile,
            }
            by_league_id[lg.id] = entry
            if centile is not None:
                chart_data.append(entry)

        best_centile_str = f"{best_centile_val}%" if best_centile_val is not None else "- %"

        return {
            'by_league_id': by_league_id,
            'best_centile': best_centile_str,
            'chart_data': chart_data,
        }

