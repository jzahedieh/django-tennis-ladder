import type {
  DrawEntrantOut,
  MatchOut,
  OrganiserMatchUpdateIn,
} from "../api/types";

export const ORGANISER_MATCH_OUTCOMES = [
  "completed",
  "walkover",
  "retired",
  "default",
] as const;

export type OrganiserMatchOutcome = (typeof ORGANISER_MATCH_OUTCOMES)[number];

export type MatchEditEligibility =
  | "bye"
  | "awaiting_entrants"
  | "awaiting_feeder"
  | "editable";

/** Determine whether an organiser can enter or edit a result for this match. */
export function getMatchEditEligibility(
  match: Pick<MatchOut, "outcome_type">,
  entrantA: Pick<DrawEntrantOut, "is_bye" | "is_pending_feeder"> | undefined,
  entrantB: Pick<DrawEntrantOut, "is_bye" | "is_pending_feeder"> | undefined
): MatchEditEligibility {
  if (
    match.outcome_type === "bye" ||
    Boolean(entrantA?.is_bye || entrantB?.is_bye)
  ) {
    return "bye";
  }
  if (!entrantA || !entrantB) {
    return "awaiting_entrants";
  }
  if (Boolean(entrantA.is_pending_feeder || entrantB.is_pending_feeder)) {
    return "awaiting_feeder";
  }
  return "editable";
}

/** Validate a strict YYYY-MM-DD calendar date string. */
export function isValidIsoDate(value: string): boolean {
  const m = /^(\d{4})-(\d{2})-(\d{2})$/.exec(value);
  if (!m) {
    return false;
  }
  const year = Number(m[1]);
  const month = Number(m[2]);
  const day = Number(m[3]);
  if (month < 1 || month > 12 || day < 1 || day > 31) {
    return false;
  }
  const check = new Date(Date.UTC(year, month - 1, day));
  return (
    check.getUTCFullYear() === year &&
    check.getUTCMonth() === month - 1 &&
    check.getUTCDate() === day
  );
}

/** Format a local Date as YYYY-MM-DD. */
export function getTodayIsoDate(now: Date = new Date()): string {
  const year = String(now.getFullYear()).padStart(4, "0");
  const month = String(now.getMonth() + 1).padStart(2, "0");
  const day = String(now.getDate()).padStart(2, "0");
  return `${year}-${month}-${day}`;
}

/** Normalize an existing match outcome string to a valid editable outcome option. */
export function resolveEditableOutcome(
  outcomeType: string | null | undefined
): OrganiserMatchOutcome {
  if (
    outcomeType === "completed" ||
    outcomeType === "walkover" ||
    outcomeType === "retired" ||
    outcomeType === "default"
  ) {
    return outcomeType;
  }
  return "completed";
}

/** Validate inline form inputs and build the organiser match PATCH payload. */
export function buildOrganiserMatchPayload({
  winnerId,
  outcomeType,
  rawScore,
  playedAt,
}: {
  winnerId: number | null;
  outcomeType: OrganiserMatchOutcome;
  rawScore: string;
  playedAt: string;
}): OrganiserMatchUpdateIn {
  if (winnerId === null) {
    throw new Error("Select a match winner before saving.");
  }
  const trimmedDate = playedAt.trim();
  if (trimmedDate && !isValidIsoDate(trimmedDate)) {
    throw new Error("Enter Played Date as YYYY-MM-DD (e.g. 2026-06-14) or leave blank.");
  }
  const normalizedScore =
    outcomeType === "walkover" || outcomeType === "default"
      ? ""
      : rawScore.trim();

  return {
    winner_id: winnerId,
    clear_winner: false,
    outcome_type: outcomeType,
    raw_score: normalizedScore,
    played_at: trimmedDate || null,
    clear_played_at: !trimmedDate,
    propagate_to_next_round: true,
  };
}

/** Build the payload to reset a match back to unplayed. */
export function buildClearMatchPayload(): OrganiserMatchUpdateIn {
  return {
    winner_id: null,
    clear_winner: true,
    outcome_type: "unplayed",
    raw_score: "",
    played_at: null,
    clear_played_at: true,
    propagate_to_next_round: true,
  };
}

/** Format user-facing feedback after an organiser match save. */
export function formatOrganiserSaveNotice(res: {
  score_warnings: string[];
  propagated_match_ids: number[];
}): { tone: "ok" | "warn"; text: string } {
  const advanced =
    res.propagated_match_ids.length > 0
      ? ` · Advanced ${res.propagated_match_ids.length} slot${
          res.propagated_match_ids.length === 1 ? "" : "s"
        }`
      : "";
  const warnings = res.score_warnings
    .map((w) => w.trim())
    .filter((w) => w.length > 0);
  if (warnings.length > 0) {
    return {
      tone: "warn",
      text: `Result saved${advanced}. ${warnings.join(" ")}`,
    };
  }
  return {
    tone: "ok",
    text: `Result saved${advanced}.`,
  };
}
