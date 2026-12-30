from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models

from competitions.normalization import clean_display_name, normalize_name
from tennis.slugs import build_person_slug


class Competition(models.Model):
    class CompetitionType(models.TextChoices):
        HANDICAP = "handicap", "Handicap"
        CHAMPIONSHIP = "championship", "Championship"
        OTHER = "other", "Other"

    name = models.CharField(max_length=150)
    slug = models.SlugField(max_length=120, unique=True)
    description = models.TextField(blank=True, default="")
    competition_type = models.CharField(
        max_length=20,
        choices=CompetitionType.choices,
        default=CompetitionType.HANDICAP,
        db_index=True,
    )
    accent_color = models.CharField(max_length=32, blank=True, default="")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["name"]

    def __str__(self) -> str:
        return self.name


class HandicapRuleSet(models.Model):
    name = models.CharField(max_length=150)
    year = models.PositiveIntegerField(db_index=True)
    men_mixed_table_json = models.JSONField(default=dict)
    women_table_json = models.JSONField(default=dict)
    doubles_combined_table_json = models.JSONField(default=dict)
    mixed_uses_women_table = models.BooleanField(default=False)
    notes = models.TextField(blank=True, default="")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-year", "name"]
        constraints = [
            models.UniqueConstraint(
                fields=["name", "year"],
                name="uniq_handicap_ruleset_name_year",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.name} ({self.year})"


class CompetitionEdition(models.Model):
    class Status(models.TextChoices):
        UPCOMING = "upcoming", "Upcoming"
        ACTIVE = "active", "Active"
        COMPLETED = "completed", "Completed"
        ARCHIVED = "archived", "Archived"

    competition = models.ForeignKey(
        Competition,
        on_delete=models.CASCADE,
        related_name="editions",
    )
    year = models.PositiveIntegerField(db_index=True)
    slug = models.SlugField(max_length=120)
    name = models.CharField(max_length=150)
    start_date = models.DateField(null=True, blank=True)
    end_date = models.DateField(null=True, blank=True)
    finals_day_notes = models.TextField(blank=True, default="")
    status = models.CharField(
        max_length=20,
        choices=Status.choices,
        default=Status.UPCOMING,
        db_index=True,
    )
    is_public = models.BooleanField(default=True, db_index=True)
    handicap_ruleset = models.ForeignKey(
        HandicapRuleSet,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="editions",
    )
    notes = models.TextField(blank=True, default="")
    rules_config = models.JSONField(default=dict, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-year", "competition__name"]
        constraints = [
            models.UniqueConstraint(
                fields=["competition", "year"],
                name="uniq_edition_competition_year",
            ),
            models.UniqueConstraint(
                fields=["competition", "slug"],
                name="uniq_edition_competition_slug",
            ),
        ]
        indexes = [
            models.Index(fields=["is_public", "status"]),
        ]

    def __str__(self) -> str:
        return f"{self.competition.name} {self.year}"


class Competitor(models.Model):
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
    ladder_player = models.OneToOneField(
        "ladder.Player",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="competitor",
    )
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="competitors",
    )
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
        help_text="Audit log of duplicate Competitor records merged into this competitor.",
    )
    is_anonymized = models.BooleanField(default=False, db_index=True)
    anonymized_label = models.CharField(max_length=100, default="Former Member")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["last_name", "first_name"]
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
            existing_queryset=Competitor.objects,
            fallback_prefix="competitor",
        )

    def save(self, *args, **kwargs):
        creating = self.pk is None
        if creating:
            super().save(*args, **kwargs)
            if not self.slug or (
                self.is_anonymized and not self.slug.startswith("former-member-")
            ):
                self.slug = self._build_unique_slug()
                Competitor.objects.filter(pk=self.pk).update(slug=self.slug)
            return

        if not self.slug or (
            self.is_anonymized and not self.slug.startswith("former-member-")
        ):
            self.slug = self._build_unique_slug()
        super().save(*args, **kwargs)

    def __str__(self) -> str:
        if self.is_anonymized:
            return f"{self.anonymized_label} (#{self.pk})"
        return f"{self.first_name} {self.last_name}".strip() or f"Competitor #{self.pk}"


class CompetitorAlias(models.Model):
    class Source(models.TextChoices):
        MANUAL = "manual", "Manual"
        GSHEETS = "gsheets", "Google Sheets"
        JSON = "json", "JSON"
        LTA = "lta", "LTA"

    competitor = models.ForeignKey(
        Competitor,
        on_delete=models.CASCADE,
        related_name="aliases",
    )
    raw_name = models.CharField(max_length=150)
    normalized_name = models.CharField(max_length=150, db_index=True)
    source = models.CharField(
        max_length=20,
        choices=Source.choices,
        default=Source.MANUAL,
        db_index=True,
    )
    external_id = models.CharField(
        max_length=100,
        null=True,
        blank=True,
        db_index=True,
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["normalized_name", "source"]
        indexes = [
            models.Index(fields=["source", "external_id"]),
            models.Index(fields=["competitor", "normalized_name"]),
        ]

    def save(self, *args, **kwargs):
        if self.raw_name:
            self.normalized_name = normalize_name(self.raw_name)
        elif self.normalized_name:
            self.normalized_name = normalize_name(self.normalized_name)
        if self.external_id == "":
            self.external_id = None
        super().save(*args, **kwargs)

    def __str__(self) -> str:
        return f"{self.raw_name} -> {self.competitor_id} ({self.source})"


class ImportRun(models.Model):
    class Status(models.TextChoices):
        PENDING = "pending", "Pending"
        SUCCEEDED = "succeeded", "Succeeded"
        FAILED = "failed", "Failed"

    provider = models.CharField(max_length=50, db_index=True)
    source_ref = models.CharField(max_length=255, blank=True, default="")
    edition = models.ForeignKey(
        CompetitionEdition,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="import_runs",
    )
    dry_run = models.BooleanField(default=False)
    status = models.CharField(
        max_length=20,
        choices=Status.choices,
        default=Status.PENDING,
        db_index=True,
    )
    payload_hash = models.CharField(max_length=64, blank=True, default="", db_index=True)
    raw_payload_json = models.JSONField(default=dict, blank=True)
    warnings_json = models.JSONField(default=list, blank=True)
    stats_json = models.JSONField(default=dict, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at", "-id"]

    def __str__(self) -> str:
        mode = "DRY-RUN" if self.dry_run else "LIVE"
        return f"ImportRun #{self.pk} [{self.provider}/{mode}] {self.status}"


class UnresolvedIdentity(models.Model):
    class Status(models.TextChoices):
        PENDING = "pending", "Pending"
        LINKED = "linked", "Linked to existing"
        CREATED_NEW = "created_new", "Created new"
        IGNORED = "ignored", "Ignored"

    import_run = models.ForeignKey(
        ImportRun,
        on_delete=models.CASCADE,
        related_name="unresolved_identities",
    )
    raw_name = models.CharField(max_length=150)
    normalized_name = models.CharField(max_length=150, db_index=True)
    suggested_candidates_json = models.JSONField(default=list, blank=True)
    status = models.CharField(
        max_length=20,
        choices=Status.choices,
        default=Status.PENDING,
        db_index=True,
    )
    resolved_competitor = models.ForeignKey(
        Competitor,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="resolved_identities",
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at", "raw_name"]
        verbose_name_plural = "Unresolved identities"
        indexes = [
            models.Index(fields=["status", "normalized_name"]),
        ]

    def save(self, *args, **kwargs):
        if self.raw_name and not self.normalized_name:
            self.normalized_name = normalize_name(self.raw_name)
        super().save(*args, **kwargs)

    def __str__(self) -> str:
        return f"{self.raw_name} ({self.status})"


class EditionRating(models.Model):
    class Category(models.TextChoices):
        MEN = "men", "Men"
        WOMEN = "women", "Women"
        MIXED = "mixed", "Mixed"

    class Grade(models.TextChoices):
        A_STAR = "A*", "A*"
        A = "A", "A"
        B = "B", "B"
        C = "C", "C"
        D = "D", "D"
        E = "E", "E"
        F = "F", "F"
        G = "G", "G"
        H = "H", "H"
        J = "J", "J"
        K = "K", "K"
        L = "L", "L"
        M = "M", "M"
        TBC = "TBC", "TBC"

    edition = models.ForeignKey(
        CompetitionEdition,
        on_delete=models.CASCADE,
        related_name="ratings",
    )
    category = models.CharField(
        max_length=20,
        choices=Category.choices,
        db_index=True,
    )
    grade = models.CharField(
        max_length=10,
        choices=Grade.choices,
        default=Grade.TBC,
        db_index=True,
    )
    competitor = models.ForeignKey(
        Competitor,
        null=True,
        blank=True,
        on_delete=models.CASCADE,
        related_name="edition_ratings",
    )
    competitor_a = models.ForeignKey(
        Competitor,
        null=True,
        blank=True,
        on_delete=models.CASCADE,
        related_name="mixed_ratings_as_a",
    )
    competitor_b = models.ForeignKey(
        Competitor,
        null=True,
        blank=True,
        on_delete=models.CASCADE,
        related_name="mixed_ratings_as_b",
    )
    notes = models.TextField(blank=True, default="")
    suggested_grade = models.CharField(
        max_length=10,
        choices=Grade.choices,
        blank=True,
        default="",
    )
    override_reason = models.TextField(blank=True, default="")
    overridden_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="overridden_edition_ratings",
    )
    overridden_at = models.DateTimeField(null=True, blank=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["edition", "category", "grade", "id"]
        constraints = [
            models.UniqueConstraint(
                fields=["edition", "category", "competitor"],
                name="uniq_edition_rating_single",
            ),
            models.UniqueConstraint(
                fields=["edition", "category", "competitor_a", "competitor_b"],
                name="uniq_edition_rating_mixed_pair",
            ),
        ]
        indexes = [
            models.Index(fields=["edition", "category"]),
        ]

    def _canonicalize_pair(self):
        if (
            self.category == self.Category.MIXED
            and self.competitor_a_id is not None
            and self.competitor_b_id is not None
            and self.competitor_a_id > self.competitor_b_id
        ):
            self.competitor_a_id, self.competitor_b_id = (
                self.competitor_b_id,
                self.competitor_a_id,
            )

    def clean(self):
        self._canonicalize_pair()
        if self.category == self.Category.MIXED:
            if self.competitor_id is not None:
                raise ValidationError(
                    "Mixed ratings must use competitor_a and competitor_b, not competitor."
                )
            if self.competitor_a_id is None or self.competitor_b_id is None:
                raise ValidationError(
                    "Mixed ratings require both competitor_a and competitor_b."
                )
            if self.competitor_a_id == self.competitor_b_id:
                raise ValidationError(
                    "Mixed ratings must reference two distinct competitors."
                )
        else:
            if self.competitor_id is None:
                raise ValidationError(
                    "Men/Women ratings require competitor to be set."
                )
            if self.competitor_a_id is not None or self.competitor_b_id is not None:
                raise ValidationError(
                    "Men/Women ratings must not set competitor_a or competitor_b."
                )

    def save(self, *args, **kwargs):
        self._canonicalize_pair()
        self.full_clean()
        super().save(*args, **kwargs)

    def __str__(self) -> str:
        if self.category == self.Category.MIXED:
            return f"{self.edition} [mixed] {self.competitor_a_id} & {self.competitor_b_id}: {self.grade}"
        return f"{self.edition} [{self.category}] {self.competitor_id}: {self.grade}"


class Draw(models.Model):
    class GenderCategory(models.TextChoices):
        MEN = "men", "Men"
        WOMEN = "women", "Women"
        MIXED = "mixed", "Mixed"
        OPEN = "open", "Open"

    class DrawFormat(models.TextChoices):
        KNOCKOUT = "knockout", "Knockout"
        ROUND_ROBIN = "round_robin", "Round Robin"
        COMPASS = "compass", "Compass"

    edition = models.ForeignKey(
        CompetitionEdition,
        on_delete=models.CASCADE,
        related_name="draws",
    )
    name = models.CharField(max_length=150)
    slug = models.SlugField(max_length=120)
    gender_category = models.CharField(
        max_length=20,
        choices=GenderCategory.choices,
        default=GenderCategory.OPEN,
        db_index=True,
    )
    is_doubles = models.BooleanField(default=False)
    draw_format = models.CharField(
        max_length=20,
        choices=DrawFormat.choices,
        default=DrawFormat.KNOCKOUT,
    )
    draw_size = models.PositiveIntegerField(null=True, blank=True)
    is_plate = models.BooleanField(default=False, db_index=True)
    parent_draw = models.ForeignKey(
        "self",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="plate_draws",
    )
    champion_entrant = models.ForeignKey(
        "DrawEntrant",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="+",
    )
    runner_up_entrant = models.ForeignKey(
        "DrawEntrant",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="+",
    )
    source_key = models.CharField(max_length=150, blank=True, default="")
    published_notified_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["is_plate", "name"]
        constraints = [
            models.UniqueConstraint(
                fields=["edition", "slug"],
                name="uniq_draw_edition_slug",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.edition} — {self.name}"


def draw_event_rank(
    gender_category: str,
    is_doubles: bool,
    slug: str = "",
    name: str = "",
) -> int:
    """Return canonical sort rank: Men's Singles, Women's Singles, Men's Doubles, Women's Doubles, Mixed Doubles."""
    cat = (gender_category or "").strip().lower()
    doubles = bool(is_doubles)
    direct = {
        ("men", False): 0,
        ("women", False): 1,
        ("men", True): 2,
        ("women", True): 3,
        ("mixed", True): 4,
        ("mixed", False): 5,
    }
    if (cat, doubles) in direct:
        return direct[(cat, doubles)]

    text = f"{slug} {name}".lower()
    if "mixed" in text:
        return 4
    if "women" in text or "ladies" in text:
        return 3 if ("double" in text or doubles) else 1
    if "men" in text:
        return 2 if ("double" in text or doubles) else 0
    return 7 if doubles else 6


def draw_sort_key(draw: "Draw") -> tuple[int, int, str, int]:
    """Return canonical draw sort key placing main draws before plates in 5-event order."""
    return (
        1 if draw.is_plate else 0,
        draw_event_rank(
            draw.gender_category,
            bool(draw.is_doubles),
            draw.slug,
            draw.name,
        ),
        (draw.name or "").lower(),
        draw.id or 0,
    )


class DrawEntrant(models.Model):
    draw = models.ForeignKey(
        Draw,
        on_delete=models.CASCADE,
        related_name="entrants",
    )
    source_key = models.CharField(max_length=150, null=True, blank=True)
    seed = models.PositiveIntegerField(null=True, blank=True)
    effective_grade = models.CharField(max_length=10, blank=True, default="")
    is_bye = models.BooleanField(default=False, db_index=True)
    raw_label = models.CharField(max_length=255, blank=True, default="")
    pair_key = models.CharField(max_length=100, blank=True, default="", db_index=True)
    feeder_match = models.ForeignKey(
        "TournamentMatch",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="fed_plate_entrants",
        help_text="Main-draw match whose loser populates this Plate entrant slot once decided.",
    )
    feeder_eligible_entrant = models.ForeignKey(
        "self",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="conditional_plate_slots",
        help_text="If set, only this Main-draw entrant enters the Plate if they lose feeder_match; if they win, this slot resolves to a BYE.",
    )
    plate_opt_out = models.BooleanField(
        default=False,
        help_text="Entrant opted out of the Plate draw (e.g. injured or unavailable).",
    )

    class Meta:
        ordering = ["draw_id", "seed", "id"]
        constraints = [
            models.UniqueConstraint(
                fields=["draw", "source_key"],
                name="uniq_draw_entrant_source_key",
            ),
        ]

    @property
    def is_pending_feeder(self) -> bool:
        return bool(
            self.feeder_match_id is not None
            and not self.is_bye
            and not self.members.exists()
        )

    def save(self, *args, **kwargs):
        if self.source_key == "":
            self.source_key = None
        super().save(*args, **kwargs)

    def recompute_pair_key(self, save: bool = True) -> str:
        member_ids = sorted(
            {
                m.competitor_id
                for m in self.members.all()
                if m.competitor_id is not None
            }
        )
        new_key = ",".join(str(cid) for cid in member_ids) if len(member_ids) >= 2 else ""
        if self.pair_key != new_key:
            self.pair_key = new_key
            if save and self.pk:
                self.save(update_fields=["pair_key"])
        return self.pair_key

    def __str__(self) -> str:
        if self.is_bye:
            return f"BYE ({self.draw_id})"
        return self.raw_label or f"Entrant #{self.pk}"


class DrawEntrantMember(models.Model):
    entrant = models.ForeignKey(
        DrawEntrant,
        on_delete=models.CASCADE,
        related_name="members",
    )
    competitor = models.ForeignKey(
        Competitor,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="entrant_memberships",
    )
    slot = models.PositiveSmallIntegerField(default=1)
    raw_name = models.CharField(max_length=150, blank=True, default="")

    class Meta:
        ordering = ["entrant_id", "slot"]
        constraints = [
            models.UniqueConstraint(
                fields=["entrant", "slot"],
                name="uniq_entrant_member_slot",
            ),
        ]
        indexes = [
            models.Index(fields=["competitor"]),
        ]

    def __str__(self) -> str:
        return f"Slot {self.slot}: {self.raw_name or self.competitor_id}"


class Round(models.Model):
    draw = models.ForeignKey(
        Draw,
        on_delete=models.CASCADE,
        related_name="rounds",
    )
    round_number = models.PositiveSmallIntegerField()
    name = models.CharField(max_length=80)
    deadline_date = models.DateField(null=True, blank=True)

    class Meta:
        ordering = ["draw_id", "round_number"]
        constraints = [
            models.UniqueConstraint(
                fields=["draw", "round_number"],
                name="uniq_round_draw_number",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.draw} — R{self.round_number} ({self.name})"


class TournamentMatch(models.Model):
    class OutcomeType(models.TextChoices):
        COMPLETED = "completed", "Completed"
        WALKOVER = "walkover", "Walkover"
        RETIRED = "retired", "Retired"
        DEFAULT = "default", "Default"
        BYE = "bye", "Bye"
        UNPLAYED = "unplayed", "Unplayed"

    draw = models.ForeignKey(
        Draw,
        on_delete=models.CASCADE,
        related_name="matches",
    )
    round = models.ForeignKey(
        Round,
        on_delete=models.CASCADE,
        related_name="matches",
    )
    position_in_round = models.PositiveIntegerField()
    source_key = models.CharField(max_length=150)
    entrant_a = models.ForeignKey(
        DrawEntrant,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="matches_as_a",
    )
    entrant_b = models.ForeignKey(
        DrawEntrant,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="matches_as_b",
    )
    winner = models.ForeignKey(
        DrawEntrant,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="matches_won",
    )
    source_match_a = models.ForeignKey(
        "self",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="next_as_a",
    )
    source_match_b = models.ForeignKey(
        "self",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="next_as_b",
    )
    outcome_type = models.CharField(
        max_length=20,
        choices=OutcomeType.choices,
        default=OutcomeType.UNPLAYED,
        db_index=True,
    )
    sets_json = models.JSONField(default=list, blank=True)
    raw_score = models.CharField(max_length=150, blank=True, default="")
    handicap_snapshot_json = models.JSONField(null=True, blank=True)
    played_at = models.DateField(null=True, blank=True)
    scheduled_court = models.CharField(max_length=64, blank=True, default="")
    scheduled_start_time = models.TimeField(null=True, blank=True)
    schedule_slot_order = models.PositiveSmallIntegerField(null=True, blank=True)
    schedule_note = models.CharField(max_length=200, blank=True, default="")
    notes = models.TextField(blank=True, default="")
    entered_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="entered_tournament_matches",
    )
    result_notified_at = models.DateTimeField(
        null=True,
        blank=True,
        help_text="Timestamp when player-submitted result notifications were first sent for this match.",
    )

    class Meta:
        ordering = ["draw_id", "round__round_number", "position_in_round"]
        verbose_name_plural = "Tournament matches"
        constraints = [
            models.UniqueConstraint(
                fields=["draw", "source_key"],
                name="uniq_match_draw_source_key",
            ),
        ]
        indexes = [
            models.Index(fields=["draw", "round", "position_in_round"]),
        ]

    def __str__(self) -> str:
        return f"{self.draw_id}:{self.source_key} ({self.outcome_type})"
