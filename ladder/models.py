import datetime
import uuid
from django.core.exceptions import ValidationError
from django.core.validators import MinValueValidator
from django.db import models
from django.db.models import Avg, Count
from django.contrib.auth.models import User
from django.db.models.functions import TruncDate
from django.urls import reverse
from django.utils.timezone import now

from tennis.names import clean_display_name, normalize_name
from tennis.slugs import build_person_slug


class Season(models.Model):
    name = models.CharField(max_length=150)
    start_date = models.DateField('Start date')
    end_date = models.DateField('End date')
    season_round = models.IntegerField()
    is_draft = models.BooleanField(
        default=False,
        help_text="If enabled, this season is a draft and not yet published."
    )
    published_notified_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ['-start_date',]

    def __str__(self):
        return str(self.start_date.year) + ' Round ' + str(self.season_round)

    def get_stats(self):
        """
        Generates the season stats
        """
        # Get aggregated counts directly from related tables
        player_count = League.objects.filter(ladder__season=self).count()
        results_count = Result.objects.filter(ladder__season=self).count() / 2

        # Calculate total possible games by iterating through ladders
        # but get league counts efficiently
        ladder_league_counts = self.ladder_set.annotate(
            league_count=models.Count('league')
        ).values_list('league_count', flat=True)

        total_games_count = 0.0
        for league_count in ladder_league_counts:
            total_games_count += (league_count * (league_count - 1)) / 2

        # Avoid division by zero
        percentage_played = (results_count / total_games_count) * 100 if total_games_count > 0 else 0

        return {
            'divisions': self.ladder_set.count(),
            'percentage_played': "{0:.2f}".format(percentage_played),
            'total_games_count': total_games_count,
            'results_count': results_count,
            'player_count': player_count
        }

    def get_leader_stats(self, user):
        """
        Generates the list of leaders for current season
        """
        current_leaders = {}

        # Prefetch related data to avoid N+1 queries
        ladders = self.ladder_set.prefetch_related('league_set__player')

        for ladder in ladders:
            current_leaders[ladder.id] = ladder.get_leader(user=user)

        return {
            'current_leaders': current_leaders,
        }

    def get_progress(self):
        """
        Query how many games have been played so far.
        Returns all the existing fields plus:
          - season_start (YYYY-MM-DD)
          - today_day (int, clamped to [0, season_length])
        """
        # Daily result counts
        daily_results = (
            Result.objects
            .filter(ladder__season=self)
            .annotate(date_only=TruncDate('date_added'))
            .values('date_only')
            .annotate(added_count=Count('id'))
            .order_by('date_only')
        )

        # Player counts per ladder
        ladder_player_counts = (
            self.ladder_set
            .annotate(player_count=Count('league'))
            .values_list('player_count', flat=True)
        )

        # Process results
        played = []
        played_days = []
        played_cumulative = []
        played_cumulative_count = 0

        for r in daily_results:
            date_added = r['date_only']
            results_today = int(r['added_count'])

            # Convert results -> matches
            matches_today = results_today // 2

            played.append(matches_today)
            played_days.append((date_added - self.start_date).days)

            played_cumulative_count += matches_today
            played_cumulative.append(int(played_cumulative_count))

        # Total possible matches across ladders: nC2 per ladder
        total_matches = sum(
            (pc - 1) * pc // 2
            for pc in ladder_player_counts
        )

        season_length = (self.end_date - self.start_date).days
        # Compute "today" relative to start; clamp to chart domain
        today_idx = (now().date() - self.start_date).days
        today_idx = max(0, min(today_idx, season_length))

        return {
            "season_days": [0, season_length],
            "season_total_matches": [0, int(total_matches)],
            "played_days": played_days,
            "played": played,
            "played_cumulative": played_cumulative,
            "season_start": self.start_date.isoformat(),  # "YYYY-MM-DD"
            "today_day": today_idx,
        }

    def get_recent_results(self, user=None, limit: int = 50):
        """
        Returns up to `limit` completed matches in this season, newest first.
        Delegates to MatchService.
        """
        from ladder.services.match import MatchService
        return MatchService.get_recent_results_for_season(self, user=user, limit=limit)


class Player(models.Model):
    class ClubTeamTier(models.IntegerChoices):
        NON_TEAM = 0, "Non-team / Social"
        TEAM_1 = 1, "Team 1"
        TEAM_2 = 2, "Team 2"
        TEAM_3 = 3, "Team 3"
        TEAM_4 = 4, "Team 4"
        TEAM_5 = 5, "Team 5"
        TEAM_6 = 6, "Team 6"

    class Gender(models.TextChoices):
        MEN = "men", "Men"
        WOMEN = "women", "Women"

    first_name = models.CharField(max_length=100)
    last_name = models.CharField(max_length=100, blank=True, default="")
    slug = models.SlugField(max_length=140, unique=True, null=True, blank=True)
    user = models.ForeignKey(User, null=True, on_delete=models.SET_NULL, blank=True)
    club_team_tier = models.PositiveSmallIntegerField(
        null=True,
        blank=True,
        choices=ClubTeamTier.choices,
        db_index=True,
        help_text="Club team tier (1-6), 0 for non-team/social, or blank if unknown.",
    )
    gender = models.CharField(
        max_length=10,
        choices=Gender.choices,
        blank=True,
        default="",
        db_index=True,
    )
    coach_notes = models.TextField(blank=True, default="")
    merge_history = models.TextField(
        blank=True,
        default="",
        help_text="Audit log of duplicate Player records merged into this player.",
    )
    is_anonymized = models.BooleanField(default=False, db_index=True)
    anonymized_label = models.CharField(max_length=100, default="Former Member")
    is_authed = False

    class Meta:
        indexes = [
            models.Index(fields=["last_name", "first_name"]),
            models.Index(fields=["first_name"]),
        ]

    @property
    def full_display_name(self) -> str:
        if self.is_anonymized:
            return self.anonymized_label or "Former Member"
        return f"{self.first_name} {self.last_name}".strip()

    @property
    def normalized_full_name(self) -> str:
        return normalize_name(f"{self.first_name} {self.last_name}".strip())

    def _build_unique_slug(self) -> str:
        assert self.pk is not None
        if self.is_anonymized:
            return f"former-member-{self.pk}"
        return build_person_slug(
            first_name=clean_display_name(self.first_name),
            last_name=clean_display_name(self.last_name),
            pk=self.pk,
            existing_queryset=Player.objects,
            fallback_prefix="player",
        )

    def save(self, *args, **kwargs):
        creating = self.pk is None
        if creating:
            super().save(*args, **kwargs)
            if not self.slug or (
                self.is_anonymized and not self.slug.startswith("former-member-")
            ):
                self.slug = self._build_unique_slug()
                Player.objects.filter(pk=self.pk).update(slug=self.slug)
            return

        if not self.slug or (
            self.is_anonymized and not self.slug.startswith("former-member-")
        ):
            self.slug = self._build_unique_slug()
            update_fields = kwargs.get("update_fields")
            if update_fields is not None and "slug" not in update_fields:
                kwargs["update_fields"] = list(update_fields) + ["slug"]
        super().save(*args, **kwargs)

    def __str__(self):
        return self.full_name(authenticated=self.is_authed)

    def full_name(self, authenticated = False):
        if self.is_anonymized:
            return self.anonymized_label or "Former Member"
        first = clean_display_name(self.first_name)
        last = clean_display_name(self.last_name)
        if not first and not last:
            return ""
        if not last:
            return first
        if authenticated:
            return f"{first} {last}".strip()
        initial = ""
        for ch in last:
            if ch.isalpha():
                initial = ch.upper()
                break
        if not initial:
            initial = last[0].upper()
        return f"{first} {initial}." if first else f"{initial}."

    def player_stats(self):
        """
        Calculates stats about the players historical performance.
        """
        played = self.result_player.count()
        won = float(self.result_player.filter(result=9).count())
        lost = played - won  # more efficient than doing a count on the object

        # safe division (not by 0)
        if played != 0:
            win_rate = won / float(played) * 100.00
            # 2 points for winning, 1 for playing
            additional_points = ((won * 2) + played) / played
        else:
            return {
                'played': "-",
                'win_rate': "- %",
                'average': "-"
            }

        # work out the average with additional points
        average = list(self.result_player.aggregate(Avg('result')).values())[0]
        average_with_additional = average + additional_points

        leagues = self.league_set.filter(player=self, ladder__season__is_draft=False)

        match_count = 0
        for league in leagues:
            # count other players in ladder minus the player to get games
            match_count += league.ladder.league_set.count() - 1

        completion_rate = float(played) / float(match_count) * 100.00

        return {
            'played': played,
            'win_rate': "{0:.2f} %".format(win_rate),
            'completion_rate': "{0:.2f} %".format(completion_rate),
            'average': "{0:.2f}".format(average_with_additional)
        }

    def get_centile_history(self):
        """
        Calculates the player's finishing / current position, total players, and centile percentage.
        Delegates calculation to CentileService.
        """
        from ladder.services.centile import CentileService
        return CentileService.get_player_centile_history(self)


class Ladder(models.Model):
    season = models.ForeignKey(Season, on_delete=models.CASCADE)
    division = models.IntegerField()
    ladder_type = models.CharField(max_length=100)

    def __str__(self):
        return str(self.season.start_date.year) + ' Round ' + str(self.season.season_round) + ' - Division: ' + str(
            self.division)

    def is_closed(self):
        """
        Is the ladder finished
        """
        return datetime.date.today() > self.season.end_date

    def get_leader(self, user):
        """
        Finds the leader of the ladder
        """
        from collections import defaultdict

        # Use defaultdict to avoid KeyError handling
        totals = defaultdict(int)

        # Get results with player data in one query
        results = self.result_set.select_related('player').filter(ladder=self)

        for result in results:
            if result.result == 9:
                totals[result.player] += int(result.result) + 3
            else:
                totals[result.player] += int(result.result) + 1

        url = reverse('ladder', kwargs={
            'year': self.season.start_date.year,
            'season_round': self.season.season_round,
            'division_id': self.division
        })

        if not totals:
            return {
                'player': 'No Results',
                'player_id': None,
                'player_slug': None,
                'total': '-',
                'division': self.division,
                'url': url,
                'played': 0
            }

        # Find the leader
        player = max(totals.items(), key=lambda x: x[1])[0]

        # Calculate percentage played more efficiently
        league_count = self.league_set.filter(ladder__season__is_draft=False).count()
        if league_count > 1:
            total_matches = league_count * (league_count - 1) / 2
            matches_played = self.result_set.count() / 2
            perc_matches_played = (matches_played / total_matches) * 100 if total_matches > 0 else 0
        else:
            perc_matches_played = 0

        return {
            'player': player.full_name(authenticated=user.is_authenticated),
            'player_id': player.id,
            'player_slug': player.slug or str(player.id),
            'total': totals[player],
            'division': self.division,
            'url': url,
            'played': round(perc_matches_played, 2)
        }

    def get_email_latest(self, days: int = 1, limit: int = 5):
        """
        Return two buckets for the email:
          - 'new': all new results in the last `days` (deduped by pair, newest first)
          - 'recent': the next `limit` recent results (deduped) excluding those already in 'new'
        Structure of each item:
        {'player', 'player_result', 'opponent_result', 'opponent', 'date_added'}
        """
        since = now().date() - datetime.timedelta(days=days)

        # Helper to build the pairwise, deduped list with optional date filter
        def _collect(filter_since=None, exclude_keys=None, max_items=None):
            exclude_keys = exclude_keys or set()
            out = {}
            qs = self.result_set.filter(ladder=self)
            if filter_since is not None:
                qs = qs.filter(date_added__gte=filter_since)
            qs = qs.order_by('-date_added')

            for result in qs:
                try:
                    opponent = self.result_set.filter(
                        ladder=self, player=result.opponent, opponent=result.player
                    )[0]
                except IndexError:
                    continue  # skip incomplete pairs

                pair_key = ''.join(str(e) for e in sorted([result.player_id, opponent.player_id]))
                if pair_key in exclude_keys or pair_key in out:
                    continue

                reason = result.incomplete_reason or opponent.incomplete_reason
                is_incomplete_time = (
                    (result.result < 9 and opponent.result < 9)
                    or reason == Result.IncompleteReason.TIME
                )
                is_injury = (
                    reason == Result.IncompleteReason.INJURY
                    and (result.result == 9 or opponent.result == 9)
                )

                # Consistent ordering: winner first if completed/injury; otherwise keep result as player
                if (result.result == 9 or opponent.result == 9) and opponent.result == 9:
                    p1, p1_score = opponent.player, opponent.result
                    p2, p2_score = result.player, result.result
                else:
                    p1, p1_score = result.player, result.result
                    p2, p2_score = opponent.player, opponent.result

                out[pair_key] = {
                    'player': p1,
                    'player_name': p1.full_name(authenticated=True),
                    'player_result': p1_score,
                    'opponent_result': p2_score,
                    'opponent': p2,
                    'opponent_name': p2.full_name(authenticated=True),
                    'date_added': result.date_added,
                    'is_incomplete': is_incomplete_time,
                    'is_injury': is_injury,
                    'incomplete_reason': reason,
                    'status_label': '(Inc.)' if is_incomplete_time else ('(Ret.)' if is_injury else ''),
                }

                if max_items is not None and len(out) >= max_items:
                    break

            # order newest first
            ordered = sorted(out.values(), key=lambda x: x['date_added'], reverse=True)
            return ordered, set(out.keys())

        # (1) Everything new in the past `days`
        new_list, new_keys = _collect(filter_since=since)

        # (2) Next N recent excluding the above
        recent_list, _ = _collect(filter_since=None, exclude_keys=new_keys, max_items=limit)

        return {'new': new_list, 'recent': recent_list}

    def get_recent_results(self, user=None, limit: int = 50):
        """
        Returns up to `limit` completed matches in this division, newest first.
        Delegates to MatchService.
        """
        from ladder.services.match import MatchService
        return MatchService.get_recent_results_for_ladder(self, user=user, limit=limit)

    def get_stats(self, user=None, recent_results=None):
        """
        Generates the stats for current division, including player and match highlights.
        """
        league_count = len(self.league_set.all())
        total_matches = (league_count * (league_count - 1)) // 2 if league_count > 1 else 0

        matches = (
            recent_results
            if recent_results is not None
            else self.get_recent_results(user=user, limit=max(total_matches, 100))
        )
        total_matches_played = len(matches)
        matches_remaining = max(0, total_matches - total_matches_played)
        perc_matches_played = (total_matches_played / total_matches) * 100.0 if total_matches > 0 else 0.0

        from ladder.services.centile import PODIUM_MEDALS

        player_stats_map = {}
        for m in matches:
            w = m['winner']
            l = m['loser']
            is_inc = m.get('is_incomplete', False)
            is_inj = m.get('is_injury', False)
            w_pts = int(m['winner_score']) + (3 if int(m['winner_score']) == 9 and not is_inc else 1)
            l_pts = int(m['loser_score']) + 1

            if w.id not in player_stats_map:
                player_stats_map[w.id] = {
                    'player': w,
                    'player_id': w.id,
                    'player_slug': m.get('winner_slug') or w.slug or str(w.id),
                    'player_name': m['winner_name'],
                    'total': 0,
                    'played': 0,
                    'won': 0,
                    'lost': 0,
                    'retired': 0,
                    'incomplete': 0,
                }
            player_stats_map[w.id]['total'] += w_pts
            player_stats_map[w.id]['played'] += 1
            if is_inc:
                player_stats_map[w.id]['incomplete'] += 1
            else:
                player_stats_map[w.id]['won'] += 1

            if l.id not in player_stats_map:
                player_stats_map[l.id] = {
                    'player': l,
                    'player_id': l.id,
                    'player_slug': m.get('loser_slug') or l.slug or str(l.id),
                    'player_name': m['loser_name'],
                    'total': 0,
                    'played': 0,
                    'won': 0,
                    'lost': 0,
                    'retired': 0,
                    'incomplete': 0,
                }
            player_stats_map[l.id]['total'] += l_pts
            player_stats_map[l.id]['played'] += 1
            if is_inc:
                player_stats_map[l.id]['incomplete'] += 1
            elif is_inj:
                player_stats_map[l.id]['retired'] += 1
            else:
                player_stats_map[l.id]['lost'] += 1

        max_possible_per_player = max(0, league_count - 1)
        for p_stat in player_stats_map.values():
            avg_val = p_stat['total'] / p_stat['played'] if p_stat['played'] > 0 else 0.0
            p_stat['avg_val'] = avg_val
            p_stat['avg'] = f"{avg_val:.2f}"
            p_stat['max_possible'] = max_possible_per_player

        leader = None
        leaders = []
        podium = []
        avg_match_score = None
        avg_games_per_match = None
        total_games_played = 0
        close_matches_count = 0
        close_matches_pct = 0.0

        if player_stats_map:
            sort_order_map = {
                lg.player_id: (lg.sort_order, lg.id)
                for lg in self.league_set.all()
            }
            sorted_players = sorted(
                player_stats_map.values(),
                key=lambda s: (
                    -s['total'],
                    sort_order_map.get(s['player_id'], (999999, s['player_id']))[0],
                    sort_order_map.get(s['player_id'], (999999, s['player_id']))[1],
                ),
            )
            leader = sorted_players[0]
            top_total = leader['total']
            leaders = [p for p in sorted_players if p['total'] == top_total]
            for place, entry in enumerate(sorted_players[:3], start=1):
                if entry['total'] <= 0:
                    continue
                meta = PODIUM_MEDALS[place]
                podium.append({
                    **entry,
                    'place': place,
                    'medal': meta['medal'],
                    'ordinal': meta['ordinal'],
                })

        if matches:
            completed_matches = [m for m in matches if not m.get('is_incomplete', False)]
            total_games_played = sum(int(m['winner_score']) + int(m['loser_score']) for m in matches)
            avg_games_per_match = f"{(total_games_played / total_matches_played):.1f}"
            if completed_matches:
                total_loser_games = sum(int(m['loser_score']) for m in completed_matches)
                avg_loser_score = total_loser_games / len(completed_matches)
                avg_match_score = f"9 – {avg_loser_score:.1f}"
            else:
                avg_w = sum(int(m['winner_score']) for m in matches) / total_matches_played
                avg_l = sum(int(m['loser_score']) for m in matches) / total_matches_played
                avg_match_score = f"{avg_w:.1f} – {avg_l:.1f}"
            close_matches_count = sum(
                1 for m in completed_matches
                if not m.get('is_injury', False) and int(m['loser_score']) >= 7
            )
            close_matches_pct = (close_matches_count / total_matches_played) * 100.0

        return {
            'players_count': league_count,
            'total_matches_played': int(total_matches_played),
            'total_matches': int(total_matches),
            'matches_remaining': int(matches_remaining),
            'perc_matches_played': perc_matches_played,
            'leader': leader,
            'leaders': leaders,
            'podium': podium,
            'avg_match_score': avg_match_score,
            'avg_games_per_match': avg_games_per_match,
            'total_games_played': int(total_games_played),
            'close_matches_count': int(close_matches_count),
            'close_matches_pct': close_matches_pct,
        }


class LadderSubscription(models.Model):
    ladder = models.ForeignKey(Ladder, on_delete=models.CASCADE)
    user = models.ForeignKey(User, on_delete=models.CASCADE)
    subscribed_at = models.DateField()
    unsubscribe_token = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)

    def __str__(self):
        return self.user.email


class League(models.Model):
    ladder = models.ForeignKey(Ladder, on_delete=models.CASCADE)
    player = models.ForeignKey(Player, on_delete=models.CASCADE)
    sort_order = models.IntegerField(default=0)

    class Meta(object):
        ordering = ['sort_order']

    def __str__(self):
        return self.player.full_name(authenticated=True)

    def player_stats(self):
        """
        Generates the player stats for player listings - Optimized to use prefetched data
        """
        # Get all results for this player in this ladder
        # This should use prefetched data from 'player__result_player'
        results = [r for r in self.player.result_player.all() if r.ladder_id == self.ladder.id]

        if not results:
            return {
                'total_points': 0,
                'games': 0,
                'pointsdivgames': 0,
                'won_count': 0,
                'percplayed': 0
            }

        total_points = 0.0
        games = len(results)
        won_count = 0

        for result in results:
            if result.result == 9:
                total_points += (result.result + 2 + 1)  # two for winning one for playing
                won_count += 1
            else:
                total_points += (result.result + 1)  # one for playing

        # Calculate stats
        pointsdivgames = total_points / games if games > 0 else 0

        # Use prefetched league_set instead of .count() which always hits DB
        league_count = len(self.ladder.league_set.all())  # Uses prefetched data
        percplayed = games / (league_count - 1) * 100 if league_count > 1 else 0

        return {
            'total_points': total_points,
            'games': games,
            'pointsdivgames': pointsdivgames,
            'won_count': won_count,
            'percplayed': percplayed
        }


class Result(models.Model):
    class IncompleteReason(models.TextChoices):
        TIME = "time", "Ran out of time / conditions"
        INJURY = "injury", "Injury / retirement"

    ladder = models.ForeignKey(Ladder, on_delete=models.CASCADE)
    player = models.ForeignKey(Player, on_delete=models.CASCADE, related_name='result_player')
    opponent = models.ForeignKey(Player, on_delete=models.CASCADE, related_name='result_opponent')
    result = models.IntegerField()
    date_added = models.DateField('Date added')
    incomplete_reason = models.CharField(
        max_length=20,
        choices=IncompleteReason.choices,
        null=True,
        blank=True,
        default=None,
    )
    entered_by = models.ForeignKey(User, null=True, blank=True, on_delete=models.SET_NULL, related_name='entered_results')

    def __str__(self):
        return (
            f"{self.player.full_name(authenticated=True)} vs "
            f"{self.opponent.full_name(authenticated=True)} score: {self.result}"
        )


class Prospect(models.Model):
    class Status(models.TextChoices):
        NEW       = "new",       "New"
        CONTACTED = "contacted", "Contacted"
        READY     = "ready",     "Ready"
        ADDED     = "added",     "Added to draft"
        REJECTED  = "rejected",  "Rejected"

    first_name   = models.CharField(max_length=80)
    last_name    = models.CharField(max_length=80)
    email        = models.EmailField(unique=True)
    ability_note = models.CharField(max_length=200, blank=True)
    status       = models.CharField(
        max_length=20,
        choices=Status.choices,
        default=Status.NEW,
        db_index=True,
    )
    created_at   = models.DateTimeField(auto_now_add=True)
    updated_at   = models.DateTimeField(auto_now=True)

    def __str__(self):
        return f"{self.last_name}, {self.first_name} <{self.email}>"


class DraftRemoval(models.Model):
    season        = models.ForeignKey("Season", on_delete=models.CASCADE, related_name="draft_removals")
    player        = models.ForeignKey("Player", on_delete=models.CASCADE)
    from_division = models.PositiveIntegerField()
    note          = models.CharField(max_length=200, blank=True)
    removed_at    = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ("-removed_at",)
        indexes = [models.Index(fields=["season", "from_division"])]

    def __str__(self):
        return f"{self.player} from {self.season.name} division {self.from_division}"


class DivisionWhatsAppGroup(models.Model):
    """Long-lived WhatsApp group invite link keyed by division number."""

    division_number = models.PositiveSmallIntegerField(
        unique=True,
        validators=[MinValueValidator(1)],
    )
    invite_url = models.URLField(blank=True)
    is_active = models.BooleanField(default=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["division_number"]
        verbose_name = "Division WhatsApp group"
        verbose_name_plural = "Division WhatsApp groups"

    def clean(self):
        from ladder.services.whatsapp import normalize_and_validate_whatsapp_url

        try:
            self.invite_url = normalize_and_validate_whatsapp_url(self.invite_url)
        except ValidationError as exc:
            raise ValidationError({"invite_url": exc.messages}) from exc

    def __str__(self):
        return f"Division {self.division_number}"


class AccountDeletionRequest(models.Model):
    """Queued account deletion and anonymization request submitted via the web."""

    class Status(models.TextChoices):
        PENDING = "pending", "Pending"
        COMPLETED = "completed", "Completed"
        REJECTED = "rejected", "Rejected"

    user = models.ForeignKey(
        User,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="deletion_requests",
    )
    email = models.EmailField(db_index=True)
    full_name = models.CharField(max_length=200, blank=True, default="")
    reason = models.TextField(blank=True, default="")
    submitted_authenticated = models.BooleanField(default=False)
    status = models.CharField(
        max_length=20,
        choices=Status.choices,
        default=Status.PENDING,
        db_index=True,
    )
    requested_at = models.DateTimeField(auto_now_add=True)
    processed_at = models.DateTimeField(null=True, blank=True)
    processed_by = models.ForeignKey(
        User,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="processed_deletion_requests",
    )
    admin_notes = models.TextField(blank=True, default="")
    processing_summary = models.TextField(blank=True, default="")

    class Meta:
        ordering = ("-requested_at",)
        indexes = [models.Index(fields=["status", "requested_at"])]

    def __str__(self):
        return f"Deletion request #{self.pk} ({self.get_status_display()})"


