import datetime
from typing import Any, Literal

from ninja import Schema
from pydantic import Field


class CompetitorRefOut(Schema):
    id: int
    slug: str = ""
    display_name: str
    is_anonymized: bool
    ladder_player_id: int | None = None
    ladder_player_slug: str | None = None


class EditionRulesConfigSchema(Schema):
    third_set_format: Literal[
        "full_set_tb7", "match_tb10", "match_tb10_optional"
    ] = "full_set_tb7"
    late_round_from: Literal["qf", "sf", "final"] | None = None
    deuce_rule: Literal["advantage", "sudden_death"] = "advantage"
    default_surface: str = ""
    balls_policy: str = ""
    match_guidance: str = ""


class CompetitionEditionSummaryOut(Schema):
    id: int
    competition_slug: str
    competition_name: str
    competition_type: str = "handicap"
    year: int
    slug: str
    name: str
    start_date: datetime.date | None = None
    end_date: datetime.date | None = None
    finals_day_notes: str = ""
    status: str
    is_public: bool
    has_handicap_ruleset: bool
    handicap_ruleset_id: int | None = None
    notes: str = ""
    rules_config: EditionRulesConfigSchema | None = None


class CompetitionOut(Schema):
    id: int
    name: str
    slug: str
    description: str
    competition_type: str
    accent_color: str
    editions: list[CompetitionEditionSummaryOut]


class CompetitionsListOut(Schema):
    competitions: list[CompetitionOut]
    has_active_edition: bool
    active_editions: list[CompetitionEditionSummaryOut]


class EntrantMemberOut(Schema):
    slot: int
    competitor_id: int | None = None
    competitor_slug: str | None = None
    display_name: str
    is_anonymized: bool
    ladder_player_id: int | None = None
    ladder_player_slug: str | None = None


class EntrantBriefOut(Schema):
    id: int
    display_label: str
    seed: int | None = None
    effective_grade: str = ""
    is_bye: bool
    members: list[EntrantMemberOut]


class DrawSummaryOut(Schema):
    id: int
    slug: str
    name: str
    gender_category: str
    is_doubles: bool
    draw_format: str
    draw_size: int | None = None
    is_plate: bool
    parent_draw_slug: str | None = None
    matches_count: int
    champion: EntrantBriefOut | None = None
    runner_up: EntrantBriefOut | None = None


class RollOfHonourEntryOut(Schema):
    draw_id: int
    draw_slug: str
    draw_name: str
    gender_category: str
    is_doubles: bool
    is_plate: bool
    champion: EntrantBriefOut | None = None
    runner_up: EntrantBriefOut | None = None


class EditionDetailOut(Schema):
    id: int
    competition_slug: str
    competition_name: str
    competition_type: str
    accent_color: str
    year: int
    slug: str
    name: str
    start_date: datetime.date | None = None
    end_date: datetime.date | None = None
    finals_day_notes: str = ""
    has_finals_schedule: bool = False
    finals_scheduled_count: int = 0
    status: str
    is_public: bool
    has_handicap_ruleset: bool
    handicap_ruleset_id: int | None = None
    notes: str = ""
    rules_config: EditionRulesConfigSchema | None = None
    is_authenticated_view: bool
    draws: list[DrawSummaryOut]
    roll_of_honour: list[RollOfHonourEntryOut]


class HandicapRuleSetSummaryOut(Schema):
    id: int
    name: str
    year: int
    mixed_uses_women_table: bool = False
    notes: str


class HandicapRuleSetDetailOut(HandicapRuleSetSummaryOut):
    grade_scale: list[str]
    men_mixed_table: dict[str, Any]
    women_table: dict[str, Any]
    doubles_combined_table: dict[str, str]


class RoundOut(Schema):
    id: int
    round_number: int
    name: str
    deadline_date: datetime.date | None = None


class DrawEntrantOut(Schema):
    id: int
    seed: int | None = None
    effective_grade: str = ""
    is_bye: bool
    is_pending_feeder: bool = False
    display_label: str
    pair_key: str = ""
    members: list[EntrantMemberOut]


class SetScoreOut(Schema):
    a: int
    b: int
    tb: int | None = None


class MatchOut(Schema):
    id: int
    source_key: str
    round_id: int
    round_number: int
    position_in_round: int
    entrant_a_id: int | None = None
    entrant_b_id: int | None = None
    winner_id: int | None = None
    source_match_a_id: int | None = None
    source_match_b_id: int | None = None
    outcome_type: str
    sets: list[SetScoreOut]
    raw_score: str = ""
    handicap_snapshot: dict[str, Any] | None = None
    played_at: datetime.date | None = None
    scheduled_court: str = ""
    scheduled_start_time: str | None = None
    schedule_slot_order: int | None = None
    schedule_note: str = ""
    third_set_format: str = ""


class DrawDetailMetaOut(Schema):
    id: int
    slug: str
    name: str
    gender_category: str
    is_doubles: bool
    draw_format: str
    draw_size: int | None = None
    is_plate: bool
    parent_draw_slug: str | None = None
    champion_entrant_id: int | None = None
    runner_up_entrant_id: int | None = None


class DrawGraphOut(Schema):
    edition: CompetitionEditionSummaryOut
    draw: DrawDetailMetaOut
    handicap_ruleset: HandicapRuleSetSummaryOut | None = None
    is_authenticated_view: bool
    rounds: list[RoundOut]
    entrants: list[DrawEntrantOut]
    matches: list[MatchOut]


class RatingEntryOut(Schema):
    id: int
    category: str
    grade: str
    competitor: CompetitorRefOut | None = None
    competitor_a: CompetitorRefOut | None = None
    competitor_b: CompetitorRefOut | None = None
    display_label: str
    notes: str = ""


class EditionRatingsOut(Schema):
    edition: CompetitionEditionSummaryOut
    is_authenticated_view: bool
    men: list[RatingEntryOut]
    women: list[RatingEntryOut]
    mixed: list[RatingEntryOut]
    handicap_ruleset: HandicapRuleSetDetailOut | None = None


class HandicapPointsSideOut(Schema):
    higher: int
    lower: int


class HandicapCalcOut(Schema):
    status: str
    category: str
    is_doubles: bool
    table_used: str
    mixed_uses_women_table: bool = False
    higher_side: str | None = None
    effective_grade_a: str
    effective_grade_b: str
    higher_grade: str | None = None
    lower_grade: str | None = None
    higher_serving: HandicapPointsSideOut | None = None
    lower_serving: HandicapPointsSideOut | None = None
    doubles_derivation: dict[str, Any] | None = None
    side_a_labels: list[str] | None = None
    side_b_labels: list[str] | None = None
    reason: str | None = None


class CompetitorSearchOptionOut(Schema):
    id: int
    slug: str = ""
    display_name: str
    ladder_player_id: int | None = None
    ladder_player_slug: str | None = None


class CompetitorSearchOut(Schema):
    options: list[CompetitorSearchOptionOut]


class CompetitorStatsOut(Schema):
    draws_entered: int
    matches_played: int
    wins: int
    losses: int
    titles: int
    finals: int


class CompetitorHonourOut(Schema):
    competition_slug: str
    competition_name: str
    year: int
    draw_slug: str
    draw_name: str
    gender_category: str
    is_doubles: bool
    is_plate: bool
    result: str  # "champion" | "runner_up"
    partner: CompetitorRefOut | None = None


class CompetitorRatingHistoryOut(Schema):
    competition_slug: str
    competition_name: str
    year: int
    category: str
    grade: str
    partner: CompetitorRefOut | None = None
    notes: str = ""


class DoublesPartnershipOut(Schema):
    pair_key: str
    partner: CompetitorRefOut
    draws_together: int
    matches_played: int
    wins: int
    losses: int
    titles: int
    finals: int


class CompetitorDrawHistoryOut(Schema):
    competition_slug: str
    competition_name: str
    year: int
    draw_id: int
    draw_slug: str
    draw_name: str
    gender_category: str
    is_doubles: bool
    is_plate: bool
    effective_grade: str = ""
    partner: CompetitorRefOut | None = None
    matches_played: int
    wins: int
    losses: int
    best_round: str | None = None
    is_champion: bool
    is_runner_up: bool


class CompetitorProfileOut(Schema):
    competitor: CompetitorRefOut
    is_authenticated_view: bool
    stats: CompetitorStatsOut
    titles: list[CompetitorHonourOut]
    finals: list[CompetitorHonourOut]
    ratings_history: list[CompetitorRatingHistoryOut]
    doubles_partnerships: list[DoublesPartnershipOut]
    tournament_history: list[CompetitorDrawHistoryOut]


class AdminSchemaOut(Schema):
    edition_schema: dict[str, Any]
    draw_schema: dict[str, Any]
    identities_schema: dict[str, Any]
    competitor_merge_schema: dict[str, Any]
    competitor_merge_batch_schema: dict[str, Any]
    competitor_update_schema: dict[str, Any]
    ladder_player_merge_schema: dict[str, Any]
    ladder_player_merge_batch_schema: dict[str, Any]
    ladder_player_update_schema: dict[str, Any]
    example_draw: dict[str, Any]


class AdminIdentitiesResultOut(Schema):
    dry_run: bool
    stats: dict[str, int]
    warnings: list[str]


class AdminImportResultOut(Schema):
    import_run_id: int | None = None
    dry_run: bool
    status: str
    payload_hash: str
    edition_id: int | None = None
    competition_slug: str
    year: int
    stats: dict[str, int]
    warnings: list[str]
    unresolved_identities: list[dict[str, Any]]


class AdminEditionUpdateIn(Schema):
    is_public: bool | None = None
    status: str | None = None
    notes: str | None = None


MergeLinkChoice = Literal["auto", "keep_target", "take_source"]
MergeLadderPlayerChoice = Literal[
    "auto", "keep_target", "take_source", "merge_into_target", "merge_into_source"
]
MergeRatingConflictStrategy = Literal["block", "keep_target", "take_source"]


class AdminCompetitorAliasOut(Schema):
    id: int
    raw_name: str
    normalized_name: str
    source: str
    external_id: str | None = None


class AdminCompetitorSummaryOut(Schema):
    id: int
    slug: str
    first_name: str
    last_name: str
    display_name: str
    normalized_name: str
    is_anonymized: bool
    gender: str = ""
    club_team_tier: int | None = None
    coach_notes: str = ""
    merge_history: str = ""
    ladder_player_id: int | None = None
    ladder_player_name: str | None = None
    ladder_player_slug: str | None = None
    ladder_player_user_id: int | None = None
    user_id: int | None = None
    aliases: list[AdminCompetitorAliasOut] = Field(default_factory=list)
    draws_count: int = 0
    ratings_count: int = 0
    years_active: list[int] = Field(default_factory=list)
    competitions: list[str] = Field(default_factory=list)
    categories_seen: list[str] = Field(default_factory=list)
    partners: list[str] = Field(default_factory=list)


class AdminCompetitorsListOut(Schema):
    total: int
    offset: int
    limit: int
    has_more: bool
    items: list[AdminCompetitorSummaryOut]


class AdminCompetitorDrawAppearanceOut(Schema):
    draw_id: int
    edition_year: int
    competition_slug: str
    draw_slug: str
    draw_name: str
    gender_category: str
    is_doubles: bool
    is_plate: bool
    entrant_id: int
    raw_label: str = ""
    member_raw_name: str = ""
    effective_grade: str = ""
    partner_competitor_id: int | None = None
    partner_name: str | None = None


class AdminCompetitorRatingOut(Schema):
    id: int
    edition_year: int
    competition_slug: str
    category: str
    grade: str
    partner_competitor_id: int | None = None
    partner_name: str | None = None
    notes: str = ""


class AdminCompetitorDetailOut(AdminCompetitorSummaryOut):
    draw_appearances: list[AdminCompetitorDrawAppearanceOut] = Field(
        default_factory=list
    )
    ratings: list[AdminCompetitorRatingOut] = Field(default_factory=list)
    resolved_identities_count: int = 0


class AdminCompetitorUpdateIn(Schema):
    first_name: str | None = None
    last_name: str | None = None
    preserve_previous_name_as_alias: bool = True
    gender: str | None = None
    club_team_tier: int | None = None
    clear_club_team_tier: bool = False
    coach_notes: str | None = None
    ladder_player_id: int | None = None
    unlink_ladder_player: bool = False
    add_aliases: list[str] = Field(default_factory=list)
    remove_alias_ids: list[int] = Field(default_factory=list)


class MergeConflictOut(Schema):
    code: str
    message: str
    overridable: bool
    details: dict[str, Any] = Field(default_factory=dict)


class AdminCompetitorMergeSnapshotOut(Schema):
    id: int
    slug: str
    first_name: str
    last_name: str
    display_name: str
    is_anonymized: bool
    gender: str = ""
    club_team_tier: int | None = None
    coach_notes: str = ""
    merge_history: str = ""
    ladder_player_id: int | None = None
    ladder_player_name: str | None = None
    user_id: int | None = None
    aliases: list[AdminCompetitorAliasOut] = Field(default_factory=list)


class AdminCompetitorMergeStatsOut(Schema):
    entrant_members_repointed: int
    entrants_pair_keys_updated: int
    entrants_grades_updated: int
    ratings_moved: int
    ratings_merged: int
    ratings_deleted: int
    aliases_moved: int
    aliases_deduplicated: int
    aliases_created: int
    unresolved_identities_repointed: int
    ladder_players_merged: int = 0
    ladder_leagues_moved: int = 0
    ladder_leagues_deduplicated: int = 0
    ladder_results_repointed: int = 0
    ladder_draft_removals_repointed: int = 0


class AdminCompetitorMergeIn(Schema):
    source_competitor_id: int
    target_competitor_id: int
    ladder_player_choice: MergeLadderPlayerChoice = "auto"
    user_choice: MergeLinkChoice = "auto"
    rating_conflict_strategy: MergeRatingConflictStrategy = "block"
    allow_same_draw: bool = False
    allow_same_ladder_season: bool = False
    preserve_source_name_as_alias: bool = True
    canonical_first_name: str | None = None
    canonical_last_name: str | None = None


class AdminCompetitorMergeOut(Schema):
    dry_run: bool
    can_merge: bool
    applied: bool
    source: AdminCompetitorMergeSnapshotOut | None = None
    target_before: AdminCompetitorMergeSnapshotOut | None = None
    target_after: AdminCompetitorMergeSnapshotOut | None = None
    blockers: list[MergeConflictOut] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    stats: AdminCompetitorMergeStatsOut


class AdminCompetitorMergeBatchIn(Schema):
    merges: list[AdminCompetitorMergeIn] = Field(..., min_length=1, max_length=200)


class AdminCompetitorMergeBatchOut(Schema):
    dry_run: bool
    applied: bool
    all_can_merge: bool
    total: int
    succeeded_count: int
    blocked_count: int
    results: list[AdminCompetitorMergeOut]


class AdminLadderPlayerSummaryOut(Schema):
    id: int
    slug: str
    first_name: str
    last_name: str
    display_name: str
    normalized_name: str
    user_id: int | None = None
    is_anonymized: bool
    merge_history: str = ""
    linked_competitor_id: int | None = None
    linked_competitor_name: str | None = None
    leagues_count: int = 0
    results_count: int = 0
    seasons_active: list[int] = Field(default_factory=list)


class AdminLadderPlayersListOut(Schema):
    total: int
    offset: int
    limit: int
    has_more: bool
    items: list[AdminLadderPlayerSummaryOut]


class AdminLadderLeagueAppearanceOut(Schema):
    league_id: int
    ladder_id: int
    season_id: int
    season_name: str
    season_year: int
    season_round: int
    division: int
    is_draft: bool


class AdminLadderPlayerDetailOut(AdminLadderPlayerSummaryOut):
    linked_competitor_slug: str | None = None
    draft_removals_count: int = 0
    leagues: list[AdminLadderLeagueAppearanceOut] = Field(default_factory=list)


class AdminLadderPlayerUpdateIn(Schema):
    first_name: str | None = None
    last_name: str | None = None


class AdminLadderPlayerMergeSnapshotOut(Schema):
    id: int
    slug: str
    first_name: str
    last_name: str
    display_name: str
    is_anonymized: bool
    user_id: int | None = None
    merge_history: str = ""
    linked_competitor_id: int | None = None
    linked_competitor_name: str | None = None
    leagues_count: int = 0
    results_count: int = 0
    seasons_active: list[int] = Field(default_factory=list)


class AdminLadderPlayerMergeStatsOut(Schema):
    leagues_moved: int
    leagues_deduplicated: int
    results_as_player_repointed: int
    results_as_opponent_repointed: int
    draft_removals_repointed: int
    competitor_relinked: bool


class AdminLadderPlayerMergeIn(Schema):
    source_player_id: int
    target_player_id: int
    user_choice: MergeLinkChoice = "auto"
    competitor_choice: MergeLinkChoice = "auto"
    allow_same_season: bool = False
    canonical_first_name: str | None = None
    canonical_last_name: str | None = None


class AdminLadderPlayerMergeOut(Schema):
    dry_run: bool
    can_merge: bool
    applied: bool
    source: AdminLadderPlayerMergeSnapshotOut | None = None
    target_before: AdminLadderPlayerMergeSnapshotOut | None = None
    target_after: AdminLadderPlayerMergeSnapshotOut | None = None
    blockers: list[MergeConflictOut] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    stats: AdminLadderPlayerMergeStatsOut


class AdminLadderPlayerMergeBatchIn(Schema):
    merges: list[AdminLadderPlayerMergeIn] = Field(..., min_length=1, max_length=200)


class AdminLadderPlayerMergeBatchOut(Schema):
    dry_run: bool
    applied: bool
    all_can_merge: bool
    total: int
    succeeded_count: int
    blocked_count: int
    results: list[AdminLadderPlayerMergeOut]


class AdminUnresolvedIdentityOut(Schema):
    id: int
    raw_name: str
    normalized_name: str
    status: str
    import_run_id: int
    edition_year: int | None = None
    competition_slug: str | None = None
    resolved_competitor_id: int | None = None
    suggested_candidates: list[dict[str, Any]] = Field(default_factory=list)


class AdminUnresolvedIdentitiesListOut(Schema):
    total: int
    offset: int
    limit: int
    has_more: bool
    items: list[AdminUnresolvedIdentityOut]


class CompetitionMetaOut(Schema):
    id: int
    name: str
    slug: str
    description: str = ""
    competition_type: str
    accent_color: str = ""


class CompetitionStatsFilterOut(Schema):
    filter_type: str
    period: str | None = None
    selected_year: int | None = None
    draw_scope: str
    event: str
    filter_label: str
    min_matches: int


class EventFilterOptionOut(Schema):
    value: str
    label: str
    draws_count: int


class CompetitionStatsSummaryOut(Schema):
    editions_count: int
    draws_count: int
    matches_played: int
    active_players: int


class CompetitionMatchInsightsOut(Schema):
    completed_matches: int
    scored_matches: int
    walkovers_count: int
    retirements_count: int
    three_setters_count: int
    three_setters_pct: float
    straight_sets_count: int
    straight_sets_pct: float
    tiebreaks_count: int


class CompetitionEditionHistoryPointOut(Schema):
    year: int
    edition_name: str
    draws_count: int
    players_count: int
    matches_played: int


class CompetitionTitleBadgeOut(Schema):
    label: str
    count: int
    is_plate: bool


class CompetitionTitleStatOut(Schema):
    competitor_id: int
    competitor_slug: str
    competitor_name: str
    is_anonymized: bool
    titles: int
    main_titles: int
    plate_titles: int
    finals: int
    runners_up: int
    final_win_rate: float
    final_win_rate_display: str
    singles_titles: int
    doubles_titles: int
    editions_entered: int
    title_badges: list[CompetitionTitleBadgeOut]


class CompetitionMatchStatOut(Schema):
    competitor_id: int
    competitor_slug: str
    competitor_name: str
    is_anonymized: bool
    played: int
    won: int
    lost: int
    win_rate: float
    win_rate_display: str
    editions_entered: int
    draws_entered: int


class CompetitionAppearanceStatOut(Schema):
    competitor_id: int
    competitor_slug: str
    competitor_name: str
    is_anonymized: bool
    editions_entered: int
    draws_entered: int
    played: int
    won: int
    lost: int
    titles: int


class CompetitionPartnershipStatOut(Schema):
    pair_key: str
    partner_a_id: int
    partner_a_slug: str
    partner_a_name: str
    partner_a_anonymized: bool
    partner_b_id: int
    partner_b_slug: str
    partner_b_name: str
    partner_b_anonymized: bool
    draws_together: int
    played: int
    won: int
    lost: int
    win_rate: float
    win_rate_display: str
    titles: int
    main_titles: int
    plate_titles: int
    finals: int


class CompetitionRivalryStatOut(Schema):
    competitor_a_id: int
    competitor_a_slug: str
    competitor_a_name: str
    competitor_a_anonymized: bool
    competitor_a_wins: int
    competitor_b_id: int
    competitor_b_slug: str
    competitor_b_name: str
    competitor_b_anonymized: bool
    competitor_b_wins: int
    matches_played: int
    last_year: int
    finals_met: int


class CompetitionGradeStatOut(Schema):
    grade: str
    entries: int
    played: int
    won: int
    lost: int
    win_rate: float
    win_rate_display: str
    titles: int
    main_titles: int
    plate_titles: int
    finals: int


class CompetitionSeedStatOut(Schema):
    bucket: str
    entries: int
    played: int
    won: int
    lost: int
    win_rate: float
    win_rate_display: str
    titles: int
    finals: int


class CompetitionLeaderboardsOut(Schema):
    most_titles: list[CompetitionTitleStatOut]
    most_finals: list[CompetitionTitleStatOut]
    most_won: list[CompetitionMatchStatOut]
    best_win_rate: list[CompetitionMatchStatOut]
    most_appearances: list[CompetitionAppearanceStatOut]
    top_partnerships: list[CompetitionPartnershipStatOut]
    top_rivalries: list[CompetitionRivalryStatOut]


class CompetitionStatsOut(Schema):
    competition: CompetitionMetaOut
    is_authenticated_view: bool
    filter: CompetitionStatsFilterOut
    available_years: list[int]
    available_events: list[EventFilterOptionOut]
    has_plate_draws: bool
    has_handicap_grades: bool
    has_seeds: bool
    summary: CompetitionStatsSummaryOut
    match_insights: CompetitionMatchInsightsOut
    editions_history: list[CompetitionEditionHistoryPointOut]
    leaderboards: CompetitionLeaderboardsOut
    grade_breakdown: list[CompetitionGradeStatOut]
    handicap_upsets: int
    handicap_upsets_total: int
    handicap_upsets_pct: float
    seed_breakdown: list[CompetitionSeedStatOut]
    seed_upsets: int
    seed_upsets_total: int
    seed_upsets_pct: float
    page_size: int


class OrganiserRuleSetOptionOut(Schema):
    id: int
    name: str
    year: int
    notes: str = ""


class OrganiserCompetitionOptionOut(Schema):
    id: int
    slug: str
    name: str
    competition_type: str
    accent_color: str = ""


class OrganiserCompetitionsListOut(Schema):
    competitions: list[OrganiserCompetitionOptionOut]


class OrganiserEditionHealthOut(Schema):
    id: int
    competition_slug: str
    competition_name: str
    competition_type: str = "handicap"
    year: int
    slug: str
    name: str
    start_date: datetime.date | None = None
    end_date: datetime.date | None = None
    finals_day_notes: str = ""
    status: str
    is_public: bool
    handicap_ruleset_id: int | None = None
    notes: str = ""
    rules_config: EditionRulesConfigSchema | None = None
    ratings_count: int
    draws_count: int
    tbc_entrants_count: int
    unplayed_matches_count: int
    missing_scores_count: int


class OrganiserEditionsListOut(Schema):
    competition_slug: str
    competition_name: str
    competition_type: str = "handicap"
    editions: list[OrganiserEditionHealthOut]
    rulesets: list[OrganiserRuleSetOptionOut]


class OrganiserEditionCreateIn(Schema):
    year: int
    name: str | None = None
    start_date: datetime.date | None = None
    end_date: datetime.date | None = None
    finals_day_notes: str = ""
    status: str = "upcoming"
    is_public: bool = False
    handicap_ruleset_id: int | None = None
    notes: str = ""
    competition_slug: str | None = None
    rules_config: EditionRulesConfigSchema | None = None
    copy_rules_from_previous: bool = True


class OrganiserEditionUpdateIn(Schema):
    name: str | None = None
    status: str | None = None
    is_public: bool | None = None
    start_date: datetime.date | None = None
    end_date: datetime.date | None = None
    finals_day_notes: str | None = None
    handicap_ruleset_id: int | None = None
    notes: str | None = None
    rules_config: EditionRulesConfigSchema | None = None


class OrganiserCompetitorOut(Schema):
    id: int
    slug: str = ""
    display_name: str
    first_name: str
    last_name: str = ""
    is_anonymized: bool
    ladder_player_id: int | None = None
    club_team_tier: int | None = None
    gender: str = ""
    coach_notes: str = ""


class RatingSignalsOut(Schema):
    ladder_division: int | None = None
    ladder_season_name: str | None = None
    ladder_matches_recent: int = 0
    ladder_win_rate: float | None = None
    ladder_div_delta: int | None = None
    club_team_tier: int | None = None
    prior_brookside_grade: str | None = None
    prior_brookside_year: int | None = None
    prior_brookside_finish: str | None = None
    prior_champs_finish: str | None = None


class OrganiserRatingRowOut(Schema):
    row_key: str
    rating_id: int | None = None
    category: str
    final_grade: str
    persisted_suggested_grade: str = ""
    suggested_grade: str
    suggested_index: float | None = None
    confidence: str
    is_new_player: bool
    woman_a_override_indicator: bool
    is_overridden: bool
    formula_summary: str
    adjustment_hints: list[str]
    override_reason: str = ""
    notes: str = ""
    overridden_by: str | None = None
    overridden_at: datetime.datetime | None = None
    competitor: OrganiserCompetitorOut | None = None
    competitor_a: OrganiserCompetitorOut | None = None
    competitor_b: OrganiserCompetitorOut | None = None
    display_label: str
    signals: RatingSignalsOut


class OrganiserEntrantMemberOut(Schema):
    slot: int
    competitor_id: int | None = None
    raw_name: str = ""
    display_name: str = ""
    is_tbc_placeholder: bool = False
    gender: str = ""
    individual_grade: str = ""


class OrganiserEntrantQueueItemOut(Schema):
    entrant_id: int
    draw_id: int
    draw_slug: str
    draw_name: str
    gender_category: str
    is_doubles: bool
    is_plate: bool
    display_label: str
    effective_grade: str = ""
    suggested_effective_grade: str = ""
    seed: int | None = None
    issue_reasons: list[str]
    members: list[OrganiserEntrantMemberOut]


class OrganiserMatchQueueItemOut(Schema):
    match_id: int
    draw_id: int
    draw_slug: str
    draw_name: str
    round_number: int
    round_name: str
    round_deadline_date: datetime.date | None = None
    position_in_round: int
    source_key: str
    entrant_a_id: int | None = None
    entrant_a_label: str
    entrant_a_grade: str = ""
    entrant_b_id: int | None = None
    entrant_b_label: str
    entrant_b_grade: str = ""
    winner_id: int | None = None
    outcome_type: str
    raw_score: str = ""
    sets: list[SetScoreOut]
    played_at: datetime.date | None = None
    scheduled_court: str = ""
    scheduled_start_time: str | None = None
    schedule_slot_order: int | None = None
    schedule_note: str = ""
    notes: str = ""
    queue_reason: str
    awaiting_feeder: bool = False


class OrganiserCompetitorTeamItemOut(Schema):
    competitor: OrganiserCompetitorOut
    ladder_division: int | None = None
    ladder_season_name: str | None = None
    current_rating: str | None = None


class OrganiserDrawMetaOut(Schema):
    id: int
    slug: str
    name: str
    gender_category: str
    is_doubles: bool
    is_plate: bool
    parent_draw_slug: str | None = None
    draw_format: str
    draw_size: int | None = None
    entrants_count: int
    matches_count: int


class OrganiserWorkspaceCountsOut(Schema):
    total_ratings_rows: int
    rated_count: int
    overridden_count: int
    tbc_or_unrated_entrants: int
    low_or_new_players: int
    unrecorded_matches: int
    missing_score_matches: int
    missing_club_team: int


class OrganiserWorkspaceOut(Schema):
    edition: CompetitionEditionSummaryOut
    handicap_ruleset: HandicapRuleSetDetailOut | None = None
    counts: OrganiserWorkspaceCountsOut
    ratings_review: list[OrganiserRatingRowOut]
    tbc_entrants: list[OrganiserEntrantQueueItemOut]
    matches_queue: list[OrganiserMatchQueueItemOut]
    missing_team_competitors: list[OrganiserCompetitorTeamItemOut]
    draws: list[OrganiserDrawMetaOut]


class OrganiserRatingUpsertIn(Schema):
    category: str
    competitor_id: int | None = None
    competitor_a_id: int | None = None
    competitor_b_id: int | None = None
    grade: str
    suggested_grade: str = ""
    override_reason: str = ""
    notes: str = ""
    sync_draw_entrants: bool = True


class OrganiserRatingUpsertOut(Schema):
    rating_id: int
    category: str
    final_grade: str
    suggested_grade: str = ""
    override_reason: str = ""
    notes: str = ""
    overridden_by: str | None = None
    overridden_at: datetime.datetime | None = None
    updated_entrants_count: int = 0


class OrganiserBulkApplyIn(Schema):
    confidence_levels: list[str] = ["high"]
    overwrite_existing: bool = False
    categories: list[str] | None = None


class OrganiserBulkApplyOut(Schema):
    applied_count: int
    skipped_count: int
    updated_entrants_count: int


class OrganiserCsvMappingIn(Schema):
    event_col: str | None = None
    member_id_col: str | None = None
    name_col: str | None = None
    first_name_col: str | None = None
    last_name_col: str | None = None
    partner_name_col: str | None = None
    partner_first_col: str | None = None
    partner_last_col: str | None = None
    email_col: str | None = None
    partner_email_col: str | None = None
    team_col: str | None = None
    grade_col: str | None = None
    notes_col: str | None = None


class OrganiserCsvPreviewIn(Schema):
    event_key: str = "auto"
    csv_text: str
    mapping: OrganiserCsvMappingIn | None = None


class OrganiserCsvCandidateOut(Schema):
    kind: str
    competitor_id: int | None = None
    ladder_player_id: int | None = None
    display_name: str
    score: float
    reasons: list[str]


class OrganiserCsvMemberPreviewOut(Schema):
    raw_name: str
    email: str = ""
    status: str
    match_method: str | None = None
    competitor_id: int | None = None
    ladder_player_id: int | None = None
    matched_display_name: str | None = None
    candidates: list[OrganiserCsvCandidateOut]


class OrganiserCsvRowPreviewOut(Schema):
    row_index: int
    person_key: str = ""
    event_key: str = ""
    event_label: str = ""
    member_id: str = ""
    raw_display: str
    members: list[OrganiserCsvMemberPreviewOut]
    already_in_draw: bool
    awaiting_partner: bool = False
    inferred_gender: str = ""
    existing_grade: str = ""
    prior_grade: str = ""
    prior_year: int | None = None
    auto_grade: str = ""
    auto_grade_source: str = ""
    parsed_team: int | None = None
    parsed_grade: str = ""
    notes: str = ""
    warnings: list[str]


class OrganiserCsvSuggestedPairOut(Schema):
    pair_id: str
    row_index_a: int
    name_a: str
    comment_a: str = ""
    row_index_b: int
    name_b: str
    comment_b: str = ""
    confidence: str
    default_accepted: bool = True
    reason: str = ""


class OrganiserCsvUnpairedEntrantOut(Schema):
    row_index: int
    name: str
    comment: str = ""
    status: str
    reason: str = ""


class OrganiserCsvDoublesEventPairingOut(Schema):
    event_key: str
    event_label: str
    suggested_pairs: list[OrganiserCsvSuggestedPairOut]
    unpaired: list[OrganiserCsvUnpairedEntrantOut]


class OrganiserCsvPreviewOut(Schema):
    event_key: str
    headers: list[str]
    detected_mapping: dict[str, str | None]
    rows: list[OrganiserCsvRowPreviewOut]
    total_rows: int
    matched_ready: int
    needs_review: int
    duplicates: int
    filtered_out_rows: int = 0
    events_detected: dict[str, int] = {}
    doubles_pairings: list[OrganiserCsvDoublesEventPairingOut] = []


class OrganiserCsvMemberCommitIn(Schema):
    competitor_id: int | None = None
    ladder_player_id: int | None = None
    raw_name: str = ""
    gender: str = ""


class OrganiserCsvRowCommitIn(Schema):
    event_key: str = ""
    members: list[OrganiserCsvMemberCommitIn]
    parsed_team: int | None = None
    grade: str = ""
    notes: str = ""
    skip: bool = False


class OrganiserCsvCommitIn(Schema):
    event_key: str = "auto"
    rows: list[OrganiserCsvRowCommitIn]
    create_draw_if_missing: bool = True
    auto_assign_ratings: bool = True


class OrganiserCsvCommitOut(Schema):
    draw_slug: str
    draws_touched: list[str] = []
    entrants_created: int
    entrants_skipped_duplicate: int
    competitors_created: int
    ratings_created: int
    ratings_auto_assigned: int = 0


class OrganiserNewPersonIn(Schema):
    first_name: str
    last_name: str = ""
    gender: str = ""
    club_team_tier: int | None = None


class OrganiserManualEntryIn(Schema):
    category: str  # "men" | "women" | "mixed"
    is_doubles: bool = False
    draw_slug: str | None = None
    add_to_draw: bool = True
    competitor_ids: list[int] = []
    ladder_player_ids: list[int] = []
    new_players: list[OrganiserNewPersonIn] = []
    grade: str = "TBC"
    override_reason: str = ""
    notes: str = ""


class OrganiserManualEntryOut(Schema):
    rating_id: int | None = None
    entrant_id: int | None = None
    draw_slug: str | None = None
    competitor_ids: list[int]
    display_label: str
    grade: str


class OrganiserPeopleSearchOptionOut(Schema):
    kind: str
    competitor_id: int | None = None
    ladder_player_id: int | None = None
    display_name: str
    club_team_tier: int | None = None
    gender: str = ""
    latest_ladder_div: int | None = None


class OrganiserPeopleSearchOut(Schema):
    options: list[OrganiserPeopleSearchOptionOut]


class OrganiserCompetitorCreateIn(Schema):
    first_name: str
    last_name: str = ""
    gender: str = ""
    club_team_tier: int | None = None
    coach_notes: str = ""


class OrganiserCompetitorUpdateIn(Schema):
    club_team_tier: int | None = None
    clear_club_team_tier: bool = False
    gender: str | None = None
    coach_notes: str | None = None


class OrganiserEntrantMemberSlotIn(Schema):
    slot: int
    competitor_id: int | None = None
    ladder_player_id: int | None = None
    raw_name: str = ""


class OrganiserEntrantUpdateIn(Schema):
    members: list[OrganiserEntrantMemberSlotIn] | None = None
    effective_grade: str | None = None
    seed: int | None = None
    clear_seed: bool = False
    also_save_edition_rating: bool = True
    withdraw_mode: str | None = None  # "bye_walkover"


class OrganiserEntrantActionOut(Schema):
    entrant_id: int | None = None
    display_label: str = ""
    effective_grade: str = ""
    seed: int | None = None
    walkovers_awarded: int = 0
    propagated_match_ids: list[int] = []


class OrganiserMatchUpdateIn(Schema):
    winner_id: int | None = None
    clear_winner: bool = False
    outcome_type: str | None = None
    raw_score: str | None = None
    played_at: datetime.date | None = None
    clear_played_at: bool = False
    notes: str | None = None
    propagate_to_next_round: bool = True


class OrganiserMatchUpdateOut(Schema):
    match: OrganiserMatchQueueItemOut
    score_warnings: list[str]
    propagated_match_ids: list[int]


class OrganiserDrawEntrantOptionOut(Schema):
    id: int
    display_label: str
    effective_grade: str = ""
    seed: int | None = None
    is_bye: bool
    is_pending_feeder: bool = False
    feeder_match_id: int | None = None
    members: list[OrganiserEntrantMemberOut]


class OrganiserRoundOut(Schema):
    id: int
    round_number: int
    name: str
    deadline_date: datetime.date | None = None
    matches_count: int = 0


class OrganiserRoundUpdateIn(Schema):
    deadline_date: datetime.date | None = None
    clear_deadline_date: bool = False
    name: str | None = None
    apply_to_same_round_name: bool = False


class OrganiserRoundUpdateOut(Schema):
    round: OrganiserRoundOut
    updated_round_ids: list[int]


class OrganiserDrawMatchesOut(Schema):
    draw: OrganiserDrawMetaOut
    rounds: list[OrganiserRoundOut] = []
    entrants: list[OrganiserDrawEntrantOptionOut]
    matches: list[OrganiserMatchQueueItemOut]


class OrganiserRandomPairIn(Schema):
    seed: int | None = None
    reset_existing_pairs: bool = False


class OrganiserPairDrawOut(Schema):
    draw_slug: str
    pairs_created: int
    unpaired_remaining: int
    unresolved_gender_count: int
    mixed_ratings_created: int


class OrganiserManualPairIn(Schema):
    entrant_a_id: int
    entrant_b_id: int


class OrganiserUnpairOut(Schema):
    draw_slug: str
    unpaired_entrant_ids: list[int]


class OrganiserGenerateBracketIn(Schema):
    seed: int | None = None
    force_reset: bool = False
    ignore_unpaired: bool = False


class OrganiserGenerateBracketOut(Schema):
    draw_slug: str
    draw_size: int
    entrants_placed: int
    byes_count: int
    rounds_created: int
    matches_created: int


class OrganiserPlateCandidateOut(Schema):
    slot_key: str
    kind: str
    source_round_number: int
    source_round_name: str
    main_match_id: int
    main_entrant_id: int | None = None
    eligible_entrant_id: int | None = None
    display_label: str
    effective_grade: str = ""
    main_outcome_type: str = ""
    detail: str = ""
    plate_opt_out: bool = False
    default_included: bool = True


class OrganiserPlatePreviewOut(Schema):
    main_draw_slug: str
    main_draw_name: str
    existing_plate_slug: str | None = None
    existing_plate_name: str | None = None
    existing_plate_matches_count: int = 0
    existing_plate_has_played_matches: bool = False
    confirmed_count: int
    conditional_either_count: int
    conditional_single_count: int
    projected_draw_size: int
    projected_byes_count: int
    active_r1_slots: int
    conditional_exceeds_r1_slots: bool
    candidates: list[OrganiserPlateCandidateOut]


class OrganiserGeneratePlateIn(Schema):
    excluded_slot_keys: list[str] = []
    seed: int | None = None
    force_reset: bool = False


class OrganiserGeneratePlateOut(Schema):
    plate_draw_slug: str
    plate_draw_name: str
    draw_size: int
    entrants_placed: int
    confirmed_count: int
    conditional_count: int
    conditional_in_r1_count: int
    byes_count: int
    rounds_created: int
    matches_created: int


class PlayerSetScoreOut(Schema):
    my_games: int
    opp_games: int
    tb: int | None = None


class PlayerSetScoreIn(Schema):
    my_games: int
    opp_games: int
    tb: int | None = None


class CompetitionPlayableMatchOut(Schema):
    match_id: int
    draw_id: int
    draw_slug: str
    draw_name: str
    is_doubles: bool
    is_plate: bool
    gender_category: str
    round_number: int
    round_name: str
    deadline_date: datetime.date | None = None
    my_side: str
    my_entrant_id: int
    opponent_entrant_id: int
    my_label: str
    partner_name: str | None = None
    opponent_label: str
    opponent_members: list[EntrantMemberOut]
    my_grade: str = ""
    opponent_grade: str = ""
    handicap: HandicapCalcOut | None = None
    third_set_format: str = "full_set_tb7"


class CompetitionDrawStatusOut(Schema):
    draw_id: int
    draw_slug: str
    draw_name: str
    is_doubles: bool
    is_plate: bool
    status: str
    summary: str
    reached_round_name: str | None = None
    current_round_name: str | None = None
    opponent_label: str | None = None
    score_display: str | None = None
    main_entrant_id: int | None = None
    plate_opt_out: bool = False
    can_toggle_plate_opt_out: bool = False


class CompetitionEnteredMatchOut(Schema):
    match_id: int
    draw_id: int
    draw_slug: str
    draw_name: str
    is_doubles: bool
    is_plate: bool
    round_number: int
    round_name: str
    my_side: str
    opponent_label: str
    did_win: bool
    outcome_type: str
    sets: list[PlayerSetScoreOut]
    score_display: str
    raw_score: str = ""
    played_at: datetime.date | None = None
    can_edit: bool
    can_delete: bool
    lock_reason: str | None = None
    third_set_format: str = "full_set_tb7"


class CompetitionResultEntryOut(Schema):
    competition_slug: str
    competition_name: str
    competition_type: str
    accent_color: str = ""
    scoring_format: str
    has_active_edition: bool
    is_open: bool
    closed_reason: str | None = None
    edition: CompetitionEditionSummaryOut | None = None
    has_competitor_profile: bool
    competitor_id: int | None = None
    competitor_slug: str | None = None
    playable_matches: list[CompetitionPlayableMatchOut]
    draw_statuses: list[CompetitionDrawStatusOut]
    entered_matches: list[CompetitionEnteredMatchOut]


class CompetitionPlayerMatchSubmitIn(Schema):
    outcome: Literal["won", "lost", "retired", "walkover"]
    winner_side: Literal["me", "opponent"] | None = None
    sets: list[PlayerSetScoreIn] = Field(default_factory=list)


class CompetitionMatchMutationOut(Schema):
    detail: str
    match_id: int
    propagated_match_ids: list[int]


class CompetitionPlateOptOutIn(Schema):
    opt_out: bool


class CompetitionPlateOptOutOut(Schema):
    entrant_id: int
    plate_opt_out: bool
    detail: str


class FinalsScheduleMatchOut(Schema):
    match_id: int
    draw_id: int
    draw_slug: str
    draw_name: str
    gender_category: str
    is_doubles: bool
    is_plate: bool
    round_name: str
    scheduled_court: str = ""
    scheduled_start_time: str | None = None
    schedule_slot_order: int | None = None
    schedule_note: str = ""
    is_scheduled: bool = False
    entrant_a_label: str
    entrant_a_resolved: bool = True
    entrant_a_grade: str = ""
    entrant_a_seed: int | None = None
    entrant_a_members: list[EntrantMemberOut] = Field(default_factory=list)
    entrant_b_label: str
    entrant_b_resolved: bool = True
    entrant_b_grade: str = ""
    entrant_b_seed: int | None = None
    entrant_b_members: list[EntrantMemberOut] = Field(default_factory=list)
    winner_side: str | None = None
    outcome_type: str = "unplayed"
    is_decided: bool = False
    score_display: str = ""
    handicap_summary: str = ""


class FinalsOrderOfPlayOut(Schema):
    edition_id: int
    competition_slug: str
    competition_name: str
    competition_type: str
    accent_color: str = ""
    year: int
    edition_name: str
    finals_date: datetime.date | None = None
    finals_day_notes: str = ""
    is_public: bool
    is_authenticated_view: bool
    scheduled_count: int
    total_finals_count: int
    courts: list[str] = Field(default_factory=list)
    schedule_version: str = ""
    matches: list[FinalsScheduleMatchOut] = Field(default_factory=list)


class OrganiserFinalsScheduleMatchOut(FinalsScheduleMatchOut):
    privacy_preview_a: str = ""
    privacy_preview_b: str = ""


class OrganiserFinalsScheduleOut(Schema):
    edition_id: int
    competition_slug: str
    competition_name: str
    competition_type: str
    accent_color: str = ""
    year: int
    edition_name: str
    finals_date: datetime.date | None = None
    finals_day_notes: str = ""
    is_public: bool
    scheduled_count: int
    total_finals_count: int
    courts: list[str] = Field(default_factory=list)
    draws_without_final: list[str] = Field(default_factory=list)
    schedule_version: str = ""
    matches: list[OrganiserFinalsScheduleMatchOut] = Field(default_factory=list)


class OrganiserFinalsSlotIn(Schema):
    match_id: int
    scheduled_court: str = ""
    scheduled_start_time: str | None = None
    schedule_slot_order: int | None = None
    schedule_note: str = ""


class OrganiserFinalsScheduleUpdateIn(Schema):
    finals_day_notes: str | None = None
    slots: list[OrganiserFinalsSlotIn] = Field(default_factory=list)


class OrganiserFinalsExportOut(Schema):
    edition_name: str
    finals_date: datetime.date | None = None
    is_public: bool
    privacy_mode: str
    subject: str
    live_image_url: str
    live_page_url: str
    app_finals_url: str
    schedule_version: str
    image_width: int
    image_height: int
    live_email_html: str
    static_email_html: str
    plain_text_email: str
    whatsapp_text: str
    iframe_embed_html: str
    preview_image_data_uri: str
