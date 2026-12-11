import type { components } from "./schema";

export type ApiSchema<K extends keyof components["schemas"]> =
  components["schemas"][K];

export type ActiveDivisionRef = ApiSchema<"ActiveDivisionRef">;
export type UserMeOut = ApiSchema<"UserMeOut">;
export type TokenOut = ApiSchema<"TokenOut">;
export type AccountOut = ApiSchema<"AccountOut">;
export type SubscriptionRef = ApiSchema<"SubscriptionRef">;
export type AccountDeletionRequestIn = ApiSchema<"AccountDeletionRequestIn">;
export type AccountDeletionStatusOut = ApiSchema<"AccountDeletionStatusOut">;

export type SeasonSummaryRef = ApiSchema<"SeasonSummaryRef">;
export type SeasonStatsOut = ApiSchema<"SeasonStatsOut">;
export type DivisionLeaderOut = ApiSchema<"DivisionLeaderOut">;
export type SeasonProgressOut = ApiSchema<"SeasonProgressOut">;
export type RecentMatchOut = ApiSchema<"RecentMatchOut">;
export type MyDivisionSummaryOut = ApiSchema<"MyDivisionSummaryOut">;
export type CurrentSeasonOverviewOut = ApiSchema<"CurrentSeasonOverviewOut">;
export type SeasonArchiveItemOut = ApiSchema<"SeasonArchiveItemOut">;
export type SeasonListOut = ApiSchema<"SeasonListOut">;
export type GridCellOut = ApiSchema<"GridCellOut">;
export type GridRowOut = ApiSchema<"GridRowOut">;
export type DivisionGridOut = ApiSchema<"DivisionGridOut">;
export type SeasonDetailOut = ApiSchema<"SeasonDetailOut">;
export type DivisionPodiumEntryOut = ApiSchema<"DivisionPodiumEntryOut">;
export type DivisionStatsOut = ApiSchema<"DivisionStatsOut">;
export type DivisionDetailOut = ApiSchema<"DivisionDetailOut">;

export type OpponentQuickOut = ApiSchema<"OpponentQuickOut">;
export type EnteredMatchOut = ApiSchema<"EnteredMatchOut">;
export type ResultEntryContextOut = ApiSchema<"ResultEntryContextOut">;
export type SubmitResultIn = ApiSchema<"SubmitResultIn">;
export type EditResultIn = ApiSchema<"EditResultIn">;

export type DivisionPodiumBadgeOut = ApiSchema<"DivisionPodiumBadgeOut">;
export type PlayerAutocompleteOption = ApiSchema<"PlayerAutocompleteOption">;
export type PlayerProfileOut = ApiSchema<"PlayerProfileOut">;
export type PlayerH2HSummaryOut = ApiSchema<"PlayerH2HSummaryOut">;
export type PlayerSeasonHistoryOut = ApiSchema<"PlayerSeasonHistoryOut">;
export type CentilePointOut = ApiSchema<"CentilePointOut">;
export type HeadToHeadOut = ApiSchema<"HeadToHeadOut">;
export type H2HMatchOut = ApiSchema<"H2HMatchOut">;

export type ClubStatsOut = ApiSchema<"ClubStatsOut">;
export type ClubPlayerMatchStatOut = ApiSchema<"ClubPlayerMatchStatOut">;
export type ClubPlayerStandingStatOut = ApiSchema<"ClubPlayerStandingStatOut">;
export type ClubRivalryStatOut = ApiSchema<"ClubRivalryStatOut">;

export type CompetitorRefOut = ApiSchema<"CompetitorRefOut">;
export type CompetitionEditionSummaryOut = ApiSchema<"CompetitionEditionSummaryOut">;
export type CompetitionOut = ApiSchema<"CompetitionOut">;
export type CompetitionsListOut = ApiSchema<"CompetitionsListOut">;
export type EntrantMemberOut = ApiSchema<"EntrantMemberOut">;
export type EntrantBriefOut = ApiSchema<"EntrantBriefOut">;
export type DrawSummaryOut = ApiSchema<"DrawSummaryOut">;
export type RollOfHonourEntryOut = ApiSchema<"RollOfHonourEntryOut">;
export type EditionDetailOut = ApiSchema<"EditionDetailOut">;
export type HandicapRuleSetSummaryOut = ApiSchema<"HandicapRuleSetSummaryOut">;
export type HandicapRuleSetDetailOut = ApiSchema<"HandicapRuleSetDetailOut">;
export type RoundOut = ApiSchema<"RoundOut">;
export type DrawEntrantOut = ApiSchema<"DrawEntrantOut">;
export type SetScoreOut = ApiSchema<"SetScoreOut">;
export type MatchOut = ApiSchema<"MatchOut">;
export type DrawDetailMetaOut = ApiSchema<"DrawDetailMetaOut">;
export type DrawGraphOut = ApiSchema<"DrawGraphOut">;
export type RatingEntryOut = ApiSchema<"RatingEntryOut">;
export type EditionRatingsOut = ApiSchema<"EditionRatingsOut">;
export type HandicapPointsSideOut = ApiSchema<"HandicapPointsSideOut">;
export type HandicapCalcOut = ApiSchema<"HandicapCalcOut">;
export type CompetitorSearchOptionOut = ApiSchema<"CompetitorSearchOptionOut">;
export type CompetitorSearchOut = ApiSchema<"CompetitorSearchOut">;
export type CompetitorStatsOut = ApiSchema<"CompetitorStatsOut">;
export type CompetitorHonourOut = ApiSchema<"CompetitorHonourOut">;
export type CompetitorRatingHistoryOut = ApiSchema<"CompetitorRatingHistoryOut">;
export type DoublesPartnershipOut = ApiSchema<"DoublesPartnershipOut">;
export type CompetitorDrawHistoryOut = ApiSchema<"CompetitorDrawHistoryOut">;
export type CompetitorProfileOut = ApiSchema<"CompetitorProfileOut">;

export type CompetitionMetaOut = ApiSchema<"CompetitionMetaOut">;
export type CompetitionStatsFilterOut = ApiSchema<"CompetitionStatsFilterOut">;
export type EventFilterOptionOut = ApiSchema<"EventFilterOptionOut">;
export type CompetitionStatsSummaryOut = ApiSchema<"CompetitionStatsSummaryOut">;
export type CompetitionMatchInsightsOut = ApiSchema<"CompetitionMatchInsightsOut">;
export type CompetitionEditionHistoryPointOut = ApiSchema<"CompetitionEditionHistoryPointOut">;
export type CompetitionTitleBadgeOut = ApiSchema<"CompetitionTitleBadgeOut">;
export type CompetitionTitleStatOut = ApiSchema<"CompetitionTitleStatOut">;
export type CompetitionMatchStatOut = ApiSchema<"CompetitionMatchStatOut">;
export type CompetitionAppearanceStatOut = ApiSchema<"CompetitionAppearanceStatOut">;
export type CompetitionPartnershipStatOut = ApiSchema<"CompetitionPartnershipStatOut">;
export type CompetitionRivalryStatOut = ApiSchema<"CompetitionRivalryStatOut">;
export type CompetitionGradeStatOut = ApiSchema<"CompetitionGradeStatOut">;
export type CompetitionSeedStatOut = ApiSchema<"CompetitionSeedStatOut">;
export type CompetitionLeaderboardsOut = ApiSchema<"CompetitionLeaderboardsOut">;
export type CompetitionStatsOut = ApiSchema<"CompetitionStatsOut">;

export interface FormulaPointsRow {
  higher_serving: HandicapPointsSideOut;
  lower_serving: HandicapPointsSideOut;
}

export interface DoublesSideDerivation {
  input_grades: string[];
  combined_grade: string;
  used_table_3: boolean;
}
