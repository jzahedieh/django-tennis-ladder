from collections import defaultdict
from django.db.models import Case, Count, F, IntegerField, Max, Min, Q, Value, When
from django.db.models.functions import Coalesce, ExtractYear, Greatest

from ladder.models import Player, Result
from ladder.services.centile import PODIUM_MEDALS, CentileService


class PlayerStatsService:
    """
    Service for computing player profile statistics, career insights,
    head-to-head summaries, season history, and head-to-head matchup details
    without N+1 queries.
    """

    DEFAULT_H2H_PAGE_SIZE = 10
    DEFAULT_HISTORY_PAGE_SIZE = 10

    @staticmethod
    def format_player_name(
        first_name: str,
        last_name: str,
        authenticated: bool,
        is_anonymized: bool = False,
        anonymized_label: str = "Former Member",
    ) -> str:
        if is_anonymized:
            return anonymized_label or "Former Member"
        p = Player(
            first_name=(first_name or "").strip(),
            last_name=(last_name or "").strip(),
        )
        return p.full_name(authenticated=authenticated)

    @classmethod
    def get_player_profile(cls, player: Player, authenticated: bool = False) -> dict:
        """
        Builds the complete context for the player history/profile page.
        """
        # 1. Fetch published league entries for the player
        league_list = list(
            player.league_set.filter(ladder__season__is_draft=False)
            .select_related("ladder__season")
            .prefetch_related("ladder__league_set")
            .order_by(
                "-ladder__season__start_date",
                "-ladder__season__season_round",
                "ladder__division",
            )
        )

        # 2. Compute centile history & division rankings across all seasons the player entered
        centile_history = CentileService.get_player_centile_history(player)
        season_ids = {lg.ladder.season_id for lg in league_list}
        standings = CentileService.compute_season_standings(season_ids)
        division_rank_by_league_id = standings["division_rank_by_league_id"]
        podium_by_league_id = standings["podium_by_league_id"]

        by_league_id = centile_history["by_league_id"]
        centiles_list = []
        division_titles = 0
        gold_medals = 0
        silver_medals = 0
        bronze_medals = 0
        divisions_won_counts = defaultdict(int)
        podium_counts = defaultdict(int)
        highest_division = None
        scheduled_matches_total = 0

        for lg in league_list:
            lg.player = player
            div = lg.ladder.division
            if highest_division is None or div < highest_division:
                highest_division = div

            div_size = len(lg.ladder.league_set.all())
            scheduled_in_lg = max(0, div_size - 1)
            scheduled_matches_total += scheduled_in_lg
            lg.scheduled_matches = scheduled_in_lg

            podium_place = podium_by_league_id.get(lg.id)
            lg.division_rank = division_rank_by_league_id.get(lg.id)
            lg.division_size = div_size
            lg.podium_place = podium_place
            lg.podium_medal = PODIUM_MEDALS[podium_place]["medal"] if podium_place else None
            lg.podium_ordinal = PODIUM_MEDALS[podium_place]["ordinal"] if podium_place else None
            lg.is_division_winner = podium_place == 1
            if podium_place == 1:
                division_titles += 1
                gold_medals += 1
                divisions_won_counts[div] += 1
                podium_counts[(1, div)] += 1
            elif podium_place == 2:
                silver_medals += 1
                podium_counts[(2, div)] += 1
            elif podium_place == 3:
                bronze_medals += 1
                podium_counts[(3, div)] += 1

            info = by_league_id.get(lg.id)
            if info and info["centile"] is not None:
                lg.centile = info["centile"]
                lg.centile_rank = info["rank"]
                lg.centile_total = info["total_players"]
                centiles_list.append(info["centile"])
            else:
                lg.centile = None
                lg.centile_rank = None
                lg.centile_total = None

        divisions_won_badges = [
            {
                "division": d,
                "count": cnt,
                "is_div1": (d == 1),
                "label": f"Div {d}" if cnt == 1 else f"Div {d} \u00d7{cnt}",
            }
            for d, cnt in sorted(divisions_won_counts.items())
        ]
        podium_badges = CentileService.build_podium_badges(podium_counts)

        # 3. Fetch all player results in one query (chronological order for streak calculations)
        all_results = list(
            Result.objects.filter(player=player)
            .select_related("opponent", "ladder__season")
            .order_by("date_added", "id")
        )

        # Fetch mirror rows for all matches involving this player
        mirror_rows = (
            Result.objects.filter(opponent=player)
            .values_list("ladder_id", "player_id", "result", "incomplete_reason")
        )
        mirror_map = {
            (ladder_id, opp_id): (int(score or 0), reason)
            for ladder_id, opp_id, score, reason in mirror_rows
        }

        # 4. Aggregate career stats, per-ladder stats, H2H records, and insights
        player_stats = player.player_stats()
        player_stats["best_centile"] = centile_history["best_centile"]
        player_stats["seasons_played"] = len(league_list)
        player_stats["division_titles"] = division_titles
        player_stats["divisions_won_badges"] = divisions_won_badges
        player_stats["gold_medals"] = gold_medals
        player_stats["silver_medals"] = silver_medals
        player_stats["bronze_medals"] = bronze_medals
        player_stats["podiums"] = gold_medals + silver_medals + bronze_medals
        player_stats["podium_badges"] = podium_badges
        player_stats["gold_divisions_label"] = CentileService.format_medal_divisions_summary(podium_badges, 1)
        player_stats["silver_divisions_label"] = CentileService.format_medal_divisions_summary(podium_badges, 2)
        player_stats["bronze_divisions_label"] = CentileService.format_medal_divisions_summary(podium_badges, 3)
        player_stats["highest_division"] = highest_division if highest_division is not None else "-"
        player_stats["scheduled_matches"] = scheduled_matches_total
        player_stats["avg_centile"] = (
            f"{sum(centiles_list) / len(centiles_list):.1f}%" if centiles_list else "- %"
        )

        if league_list:
            years = [lg.ladder.season.start_date.year for lg in league_list]
            player_stats["first_year"] = min(years)
            player_stats["last_year"] = max(years)
        else:
            player_stats["first_year"] = None
            player_stats["last_year"] = None

        # Find peak standing details
        best_centile_num = -1
        best_rank = None
        best_total_players = None
        best_season_label = None
        for item in centile_history["chart_data"]:
            if best_rank is None or (item["centile"], -item["rank"]) > (
                best_centile_num,
                -(best_rank or 999999),
            ):
                best_centile_num = item["centile"]
                best_rank = item["rank"]
                best_total_players = item["total_players"]
                best_season_label = f"{item['season_label']} \u00b7 Div {item['division']}"

        player_stats["best_rank"] = best_rank
        player_stats["best_total_players"] = best_total_players
        player_stats["best_season_label"] = best_season_label

        # Group results by opponent for Head-to-Head and compute match-level insights
        h2h_by_opponent = {}
        results_by_ladder = defaultdict(list)

        won_count = 0
        lost_count = 0
        retired_count = 0
        incomplete_count = 0
        total_points = 0
        total_games_won = 0
        total_games_lost = 0
        clutch_played = 0
        clutch_won = 0
        dominant_wins = 0
        bagels_won = 0
        win_loser_scores = []
        loss_player_scores = []

        longest_win_streak = 0
        current_win_streak = 0
        recent_matches = []

        for r in all_results:
            if r.ladder.season.is_draft:
                continue

            results_by_ladder[r.ladder_id].append(r)
            my_games = int(r.result or 0)
            default_opp_games = 0 if my_games == 9 else 9
            opp_games, opp_reason = mirror_map.get(
                (r.ladder_id, r.opponent_id), (default_opp_games, None)
            )
            reason = r.incomplete_reason or opp_reason

            is_incomplete_time = (
                (my_games < 9 and opp_games < 9)
                or reason == Result.IncompleteReason.TIME
            )
            is_injury = (
                reason == Result.IncompleteReason.INJURY
                and (my_games == 9 or opp_games == 9)
            )
            is_win = (my_games == 9) and not is_incomplete_time

            if is_incomplete_time:
                pts = my_games + 1
                incomplete_count += 1
                outcome_code = "I"
                score_display = f"{my_games}\u2013{opp_games} (Inc.)"
            elif is_win:
                pts = 12
                won_count += 1
                outcome_code = "W"
                score_display = (
                    f"{my_games}\u2013{opp_games} (Ret.)"
                    if is_injury
                    else f"{my_games}\u2013{opp_games}"
                )
                current_win_streak += 1
                if current_win_streak > longest_win_streak:
                    longest_win_streak = current_win_streak
                win_loser_scores.append(opp_games)

                if not is_injury:
                    if opp_games == 0:
                        bagels_won += 1
                    if opp_games <= 2:
                        dominant_wins += 1
                    if opp_games >= 7:
                        clutch_played += 1
                        clutch_won += 1
            else:
                pts = my_games + 1
                current_win_streak = 0
                loss_player_scores.append(my_games)
                if is_injury:
                    retired_count += 1
                    outcome_code = "R"
                    score_display = f"{my_games}\u2013{opp_games} (Ret.)"
                else:
                    lost_count += 1
                    outcome_code = "L"
                    score_display = f"{my_games}\u2013{opp_games}"
                    if my_games >= 7:
                        clutch_played += 1

            total_points += pts
            total_games_won += my_games
            total_games_lost += opp_games

            opp_id = r.opponent_id
            opp_slug = r.opponent.slug or str(opp_id)
            if r.opponent.is_anonymized:
                opp_first = ""
                opp_last = ""
                opp_name = r.opponent.full_name(authenticated=authenticated)
            else:
                opp_first = r.opponent.first_name or ""
                opp_last = r.opponent.last_name or ""
                opp_name = r.opponent.full_name(authenticated=authenticated)

            h_rec = h2h_by_opponent.get(opp_id)
            if h_rec is None:
                h_rec = {
                    "opponent": opp_id,
                    "opponent_slug": opp_slug,
                    "opponent__first_name": opp_first,
                    "opponent__last_name": opp_last,
                    "opponent_name": opp_name,
                    "times_played": 0,
                    "won": 0,
                    "lost": 0,
                    "retired": 0,
                    "incomplete": 0,
                    "last_played": r.date_added,
                }
                h2h_by_opponent[opp_id] = h_rec

            h_rec["times_played"] += 1
            if is_incomplete_time:
                h_rec["incomplete"] += 1
            elif is_win:
                h_rec["won"] += 1
            else:
                h_rec["lost"] += 1
                if is_injury:
                    h_rec["retired"] += 1
            if r.date_added and (h_rec["last_played"] is None or r.date_added > h_rec["last_played"]):
                h_rec["last_played"] = r.date_added

            recent_matches.append({
                "won": is_win,
                "outcome_code": outcome_code,
                "is_incomplete": is_incomplete_time,
                "is_injury": is_injury,
                "my_games": my_games,
                "opp_games": opp_games,
                "score_display": score_display,
                "opponent_id": opp_id,
                "opponent_slug": opp_slug,
                "opponent_name": opp_name,
                "date_added": r.date_added,
                "season_label": f"{r.ladder.season.start_date.year} R{r.ladder.season.season_round}",
            })

        played_total = len(recent_matches)
        player_stats["won"] = won_count
        player_stats["lost"] = lost_count
        player_stats["retired"] = retired_count
        player_stats["incomplete"] = incomplete_count
        player_stats["total_points"] = total_points
        player_stats["unique_opponents"] = len(h2h_by_opponent)

        # Finalize H2H rows
        head_list = []
        for h_rec in h2h_by_opponent.values():
            tp = h_rec["times_played"]
            w = h_rec["won"]
            wr = (w / tp) * 100.0 if tp > 0 else 0.0
            h_rec["win_rate"] = wr
            h_rec["win_rate_display"] = f"{wr:.0f}%"
            h_rec["won_played_display"] = f"{w}/{tp}"
            head_list.append(h_rec)

        head_list.sort(
            key=lambda x: (
                -x["times_played"],
                -x["won"],
                -(x["last_played"].toordinal() if x["last_played"] else 0),
                x["opponent_name"],
            )
        )

        # Compute round-level milestones without hitting the database
        full_completion_rounds = 0
        best_round_points = 0
        best_round_label = None

        for lg in league_list:
            lg_results = results_by_ladder.get(lg.ladder_id, [])
            games = len(lg_results)
            lg_won = sum(1 for r in lg_results if r.result == 9)
            lg_points = sum(12.0 if r.result == 9 else (r.result + 1.0) for r in lg_results)
            pointsdivgames = lg_points / games if games > 0 else 0
            percplayed = (
                (games / lg.scheduled_matches * 100.0) if lg.scheduled_matches > 0 else 0
            )
            lg_stats = {
                "total_points": lg_points,
                "games": games,
                "pointsdivgames": pointsdivgames,
                "won_count": lg_won,
                "percplayed": percplayed,
            }
            lg.computed_stats = lg_stats

            pts = int(round(lg_points))
            if pts > best_round_points:
                best_round_points = pts
                best_round_label = (
                    f"{lg.ladder.season.start_date.year} R{lg.ladder.season.season_round} "
                    f"\u00b7 Div {lg.ladder.division}"
                )
            if lg.scheduled_matches > 0 and games >= lg.scheduled_matches:
                full_completion_rounds += 1

        # Build Rivalry Superlatives
        most_played_rival = head_list[0] if head_list else None

        win_rivals = [h for h in head_list if h["won"] > 0]
        favourite_rival = (
            max(
                win_rivals,
                key=lambda x: (x["won"], x["win_rate"], -x["lost"], x["times_played"]),
            )
            if win_rivals
            else None
        )

        loss_rivals = [h for h in head_list if h["lost"] > 0]
        toughest_rival = (
            max(
                loss_rivals,
                key=lambda x: (x["lost"], -x["win_rate"], x["times_played"]),
            )
            if loss_rivals
            else None
        )

        total_games = total_games_won + total_games_lost
        games_win_rate = (total_games_won / total_games * 100.0) if total_games > 0 else 0.0
        clutch_win_rate = (clutch_won / clutch_played * 100.0) if clutch_played > 0 else 0.0
        full_comp_rate = (
            (full_completion_rounds / len(league_list) * 100.0) if league_list else 0.0
        )

        insights = {
            "has_matches": played_total > 0,
            "recent_form": list(reversed(recent_matches[-5:])),  # newest first
            "longest_win_streak": longest_win_streak,
            "current_win_streak": current_win_streak,
            "full_completion_rounds": full_completion_rounds,
            "full_completion_rate": f"{full_comp_rate:.0f}%",
            "best_round_points": best_round_points,
            "best_round_label": best_round_label,
            "clutch_played": clutch_played,
            "clutch_won": clutch_won,
            "clutch_lost": clutch_played - clutch_won,
            "clutch_win_rate": f"{clutch_win_rate:.0f}%",
            "dominant_wins": dominant_wins,
            "bagels_won": bagels_won,
            "total_games_won": total_games_won,
            "total_games_lost": total_games_lost,
            "games_win_rate": f"{games_win_rate:.1f}%",
            "avg_loser_score_in_wins": (
                f"{sum(win_loser_scores) / len(win_loser_scores):.1f}"
                if win_loser_scores
                else "-"
            ),
            "avg_player_score_in_losses": (
                f"{sum(loss_player_scores) / len(loss_player_scores):.1f}"
                if loss_player_scores
                else "-"
            ),
            "most_played_rival": most_played_rival,
            "favourite_rival": favourite_rival,
            "toughest_rival": toughest_rival,
        }

        return {
            "player": player,
            "player_name": player.full_name(authenticated=authenticated),
            "league_set": league_list,
            "ladder_set": league_list,
            "head": head_list,
            "player_stats": player_stats,
            "insights": insights,
            "centile_chart_data": centile_history["chart_data"],
            "h2h_page_size": cls.DEFAULT_H2H_PAGE_SIZE,
            "history_page_size": cls.DEFAULT_HISTORY_PAGE_SIZE,
        }

    @classmethod
    def get_head_to_head(
        cls, player: Player, opponent: Player, authenticated: bool = False
    ) -> dict:
        """
        Computes detailed head-to-head stats and match history between two players.
        Handles completed matches, injury retirements, and incomplete (time/conditions) matches.
        """
        all_rows = list(
            Result.objects.filter(
                Q(player=player, opponent=opponent) | Q(player=opponent, opponent=player),
                ladder__season__is_draft=False,
            )
            .select_related("ladder__season", "player", "opponent")
            .order_by("-date_added", "-ladder__season__end_date", "-id")
        )

        # Group by ladder_id while preserving chronological order
        by_ladder = {}
        ladder_order = []
        for r in all_rows:
            if r.ladder_id not in by_ladder:
                by_ladder[r.ladder_id] = []
                ladder_order.append(r.ladder_id)
            by_ladder[r.ladder_id].append(r)

        won = 0
        lost = 0
        retired = 0
        incomplete = 0
        player_games = 0
        opponent_games = 0
        close_matches = 0
        matches = []
        results_list = []

        player_name = player.full_name(authenticated=authenticated)
        opponent_name = opponent.full_name(authenticated=authenticated)

        for ladder_id in ladder_order:
            rows = by_ladder[ladder_id]
            p_row = next((r for r in rows if r.player_id == player.id), None)
            o_row = next((r for r in rows if r.player_id == opponent.id), None)

            if p_row is not None and o_row is not None:
                p_score = int(p_row.result or 0)
                o_score = int(o_row.result or 0)
                reason = p_row.incomplete_reason or o_row.incomplete_reason
                r_ref = o_row if p_score == 9 else p_row
            elif p_row is not None:
                p_score = int(p_row.result or 0)
                o_score = 9 if p_score < 9 else 0
                reason = p_row.incomplete_reason
                r_ref = p_row
            else:
                o_score = int(o_row.result or 0)
                p_score = 9 if o_score < 9 else 0
                reason = o_row.incomplete_reason
                r_ref = o_row

            results_list.append(r_ref)

            is_incomplete_time = (
                (p_score < 9 and o_score < 9)
                or reason == Result.IncompleteReason.TIME
            )
            is_injury = (
                reason == Result.IncompleteReason.INJURY
                and (p_score == 9 or o_score == 9)
            )

            player_games += p_score
            opponent_games += o_score
            season = r_ref.ladder.season

            if is_incomplete_time:
                incomplete += 1
                player_won = False
                if p_score >= o_score:
                    first_id, first_name, first_score = player.id, player_name, p_score
                    second_id, second_name, second_score = opponent.id, opponent_name, o_score
                else:
                    first_id, first_name, first_score = opponent.id, opponent_name, o_score
                    second_id, second_name, second_score = player.id, player_name, p_score

                matches.append({
                    "result_obj": r_ref,
                    "date_added": r_ref.date_added,
                    "year": season.start_date.year,
                    "season_round": season.season_round,
                    "division": r_ref.ladder.division,
                    "ladder_full": f"{season.start_date.year} Round {season.season_round} \u00b7 Division {r_ref.ladder.division}",
                    "ladder_short": f"{season.start_date.year} R{season.season_round} \u00b7 Div {r_ref.ladder.division}",
                    "player_won": False,
                    "is_incomplete": True,
                    "is_injury": False,
                    "winner_badge": "I",
                    "loser_badge": "I",
                    "winner_id": first_id,
                    "winner_name": first_name,
                    "loser_id": second_id,
                    "loser_name": second_name,
                    "winner_score": first_score,
                    "losing_score": second_score,
                    "player_score": p_score,
                    "opponent_score": o_score,
                    "score_display": f"{first_score} \u2013 {second_score} (Inc.)",
                    "is_close": False,
                })
            else:
                player_won = (p_score == 9)
                if player_won:
                    won += 1
                    losing_score = o_score
                    win_id, win_name = player.id, player_name
                    lose_id, lose_name = opponent.id, opponent_name
                else:
                    lost += 1
                    if is_injury:
                        retired += 1
                    losing_score = p_score
                    win_id, win_name = opponent.id, opponent_name
                    lose_id, lose_name = player.id, player_name

                is_close = (not is_injury) and (losing_score >= 7)
                if is_close:
                    close_matches += 1

                score_display = (
                    f"9 \u2013 {losing_score} (Ret.)"
                    if is_injury
                    else f"9 \u2013 {losing_score}"
                )

                matches.append({
                    "result_obj": r_ref,
                    "date_added": r_ref.date_added,
                    "year": season.start_date.year,
                    "season_round": season.season_round,
                    "division": r_ref.ladder.division,
                    "ladder_full": f"{season.start_date.year} Round {season.season_round} \u00b7 Division {r_ref.ladder.division}",
                    "ladder_short": f"{season.start_date.year} R{season.season_round} \u00b7 Div {r_ref.ladder.division}",
                    "player_won": player_won,
                    "is_incomplete": False,
                    "is_injury": is_injury,
                    "winner_badge": "W",
                    "loser_badge": "R" if is_injury else "L",
                    "winner_id": win_id,
                    "winner_name": win_name,
                    "loser_id": lose_id,
                    "loser_name": lose_name,
                    "winner_score": 9,
                    "losing_score": losing_score,
                    "player_score": p_score,
                    "opponent_score": o_score,
                    "score_display": score_display,
                    "is_close": is_close,
                })

        played = won + lost + incomplete
        decided = won + lost
        player_win_pct = round((won / decided) * 100) if decided > 0 else 0
        opponent_win_pct = (100 - player_win_pct) if decided > 0 else 0

        stats = {
            "played": played,
            "won": won,
            "lost": lost,
            "retired": retired,
            "incomplete": incomplete,
            "player_win_pct": player_win_pct,
            "opponent_win_pct": opponent_win_pct,
            "player_games": player_games,
            "opponent_games": opponent_games,
            "close_matches": close_matches,
            "first_played": matches[-1]["date_added"] if matches else None,
            "last_played": matches[0]["date_added"] if matches else None,
        }

        return {
            "player": player,
            "opponent": opponent,
            "player_name": player_name,
            "opponent_name": opponent_name,
            "stats": stats,
            "results": results_list,
            "matches": matches,
        }

    @classmethod
    def search_players(cls, query: str, authenticated: bool = False, limit: int = 25) -> list:
        """
        Searches ALL non-anonymized players across the entire platform (ladder and
        competitions) with relevance ranking (prefix matches first, then most recent
        activity across ladder or public competitions) and strict surname-enumeration
        protection for anonymous users.
        """
        terms = (query or "").split()
        if not terms:
            return []

        qs = Player.objects.filter(is_anonymized=False)

        if authenticated:
            for term in terms:
                qs = qs.filter(
                    Q(first_name__icontains=term)
                    | Q(last_name__icontains=term)
                    | Q(aliases__raw_name__icontains=term)
                )
            qs = qs.distinct()
        else:
            if len(terms) == 1:
                qs = qs.filter(first_name__icontains=terms[0])
            else:
                first = terms[0]
                last_token = terms[-1].rstrip(".")
                if len(last_token) == 1 and last_token.isalpha():
                    qs = qs.filter(
                        first_name__icontains=first,
                        last_name__istartswith=last_token,
                    )
                else:
                    # Reject multi-char surname probing for unauthenticated callers
                    return []

        first_term = terms[0]
        published_filter = Q(league__ladder__season__is_draft=False)
        public_comp_filter = Q(entrant_memberships__entrant__draw__edition__is_public=True)

        qs = qs.annotate(
            match_priority=Case(
                When(first_name__istartswith=first_term, then=Value(0)),
                When(
                    last_name__istartswith=first_term,
                    then=Value(1 if authenticated else 3),
                ),
                When(first_name__icontains=first_term, then=Value(2)),
                default=Value(3),
                output_field=IntegerField(),
            ),
            seasons_played=Count("league", filter=published_filter, distinct=True),
            first_season_date=Min("league__ladder__season__start_date", filter=published_filter),
            last_season_date=Max("league__ladder__season__start_date", filter=published_filter),
            last_ladder_year=Max(
                ExtractYear("league__ladder__season__start_date"),
                filter=published_filter,
                output_field=IntegerField(),
            ),
            last_comp_year=Max(
                "entrant_memberships__entrant__draw__edition__year",
                filter=public_comp_filter,
                output_field=IntegerField(),
            ),
        ).annotate(
            last_active_year=Greatest(
                Coalesce("last_ladder_year", Value(0), output_field=IntegerField()),
                Coalesce("last_comp_year", Value(0), output_field=IntegerField()),
                output_field=IntegerField(),
            )
        ).order_by(
            "match_priority",
            "-last_active_year",
            F("last_season_date").desc(nulls_last=True),
            "-seasons_played",
            "first_name",
            "last_name",
        )

        players = list(qs[:limit])
        for p in players:
            p.is_authed = authenticated
        return players

    @classmethod
    def autocomplete_players(cls, query: str, authenticated: bool = False, limit: int = 10) -> list:
        """
        Returns autocomplete option dicts [{'id': id, 'slug': slug, 'label': masked_name, 'subtext': ...}]
        covering both Singles Ladder rounds and public competition draws across the platform.
        """
        from competitions.models import DrawEntrantMember, EditionRating

        players = cls.search_players(query=query, authenticated=authenticated, limit=limit)
        player_ids = [p.id for p in players]

        comp_draws_by_player: dict[int, set[int]] = defaultdict(set)
        comp_years_by_player: dict[int, set[int]] = defaultdict(set)
        if player_ids:
            for pid, draw_id, year in DrawEntrantMember.objects.filter(
                player_id__in=player_ids,
                entrant__draw__edition__is_public=True,
            ).values_list("player_id", "entrant__draw_id", "entrant__draw__edition__year"):
                comp_draws_by_player[pid].add(draw_id)
                if year is not None:
                    comp_years_by_player[pid].add(int(year))

            for pid, pa_id, pb_id, year in EditionRating.objects.filter(
                Q(player_id__in=player_ids)
                | Q(player_a_id__in=player_ids)
                | Q(player_b_id__in=player_ids),
                edition__is_public=True,
            ).values_list("player_id", "player_a_id", "player_b_id", "edition__year"):
                if year is None:
                    continue
                yr = int(year)
                for candidate in (pid, pa_id, pb_id):
                    if candidate is not None and candidate in player_ids:
                        comp_years_by_player[candidate].add(yr)

        options = []
        for p in players:
            parts = []
            rounds = getattr(p, "seasons_played", 0) or 0
            draws = len(comp_draws_by_player.get(p.id, set()))
            first_date = getattr(p, "first_season_date", None)
            last_date = getattr(p, "last_season_date", None)

            if rounds:
                parts.append(f"{rounds} round{'s' if rounds != 1 else ''}")
            if draws:
                parts.append(f"{draws} draw{'s' if draws != 1 else ''}")

            years = set(comp_years_by_player.get(p.id, set()))
            if first_date:
                years.add(int(first_date.year))
            if last_date:
                years.add(int(last_date.year))
            if years:
                min_yr = min(years)
                max_yr = max(years)
                if min_yr == max_yr:
                    parts.append(f"active {max_yr}")
                else:
                    parts.append(f"active {min_yr}–{max_yr}")

            options.append({
                "id": p.id,
                "slug": p.slug or str(p.id),
                "label": p.full_name(authenticated=authenticated),
                "subtext": " · ".join(parts),
            })
        return options
