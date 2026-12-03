import datetime
from typing import Any

from ninja import Schema


class CompetitorRefOut(Schema):
    id: int
    slug: str = ""
    display_name: str
    is_anonymized: bool
    ladder_player_id: int | None = None
    ladder_player_slug: str | None = None


class CompetitionEditionSummaryOut(Schema):
    id: int
    competition_slug: str
    competition_name: str
    year: int
    slug: str
    name: str
    start_date: datetime.date | None = None
    end_date: datetime.date | None = None
    finals_date: datetime.date | None = None
    status: str
    is_public: bool
    has_handicap_ruleset: bool
    notes: str = ""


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
    finals_date: datetime.date | None = None
    status: str
    is_public: bool
    has_handicap_ruleset: bool
    handicap_ruleset_id: int | None = None
    notes: str = ""
    is_authenticated_view: bool
    draws: list[DrawSummaryOut]
    roll_of_honour: list[RollOfHonourEntryOut]


class HandicapRuleSetSummaryOut(Schema):
    id: int
    name: str
    year: int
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
