import type {
  CompetitionEnteredMatchOut,
  CompetitionPlayerMatchSubmitIn,
  PlayerSetScoreIn,
} from "../api/types";

export type ThirdSetFormat =
  | "handicap_win_by_two"
  | "full_set_tb7"
  | "match_tb10"
  | "match_tb10_optional";

export type ScoringFormat = ThirdSetFormat | "best_of_3_tb7";
export type SetSideWinner = "me" | "opp";
export type PlayerOutcomeChoice = "won" | "lost" | "retired" | "walkover";

export const STANDARD_LOSER_GAMES = [0, 1, 2, 3, 4, 5, 6] as const;
export const BROOKSIDE_DECIDER_LOSER_GAMES = [0, 1, 2, 3, 4, 5, 6, 7, 8] as const;
export const MATCH_TB10_LOSER_POINTS = [0, 1, 2, 3, 4, 5, 6, 7, 8] as const;

export interface RetiredSetDraft {
  myGames: number;
  oppGames: number;
  tb?: number | null;
}

export interface ScoreFormState {
  outcome: PlayerOutcomeChoice;
  specialWinner: SetSideWinner;
  set1Winner: SetSideWinner;
  set1LoserGames: number;
  set1Tb: string;
  set2Winner: SetSideWinner;
  set2LoserGames: number;
  set2Tb: string;
  set3Mode: "full_set" | "match_tb10";
  set3DeciderLoserGames: number;
  set3Tb10LoserPoints: number;
  set3StdLoserGames: number;
  set3StdTb: string;
  retiredSets: RetiredSetDraft[];
}

export function resolveEffectiveThirdSetFormat(
  matchThirdSetFormat?: string | null,
  fallbackScoringFormat?: string | null
): ThirdSetFormat {
  const candidate = matchThirdSetFormat || fallbackScoringFormat;
  if (
    candidate === "handicap_win_by_two" ||
    candidate === "full_set_tb7" ||
    candidate === "match_tb10" ||
    candidate === "match_tb10_optional"
  ) {
    return candidate;
  }
  return "full_set_tb7";
}

export function formatStandardSetLabel(loserGames: number): string {
  if (loserGames === 5) return "7–5";
  if (loserGames === 6) return "7–6";
  return `6–${loserGames}`;
}

export function formatBrooksideDeciderLabel(loserGames: number): string {
  const safeLoser = Math.max(0, loserGames);
  return `${safeLoser + 2}–${safeLoser}`;
}

export function formatMatchTb10Label(loserPoints: number): string {
  const safeLoser = Math.max(0, Math.floor(loserPoints));
  return safeLoser <= 8 ? `10–${safeLoser}` : `${safeLoser + 2}–${safeLoser}`;
}

export function standardLoserToGames(
  winner: SetSideWinner,
  loserGames: number
): { my_games: number; opp_games: number } {
  const winGames = loserGames >= 5 ? 7 : 6;
  return winner === "me"
    ? { my_games: winGames, opp_games: loserGames }
    : { my_games: loserGames, opp_games: winGames };
}

export function deciderLoserToGames(
  winner: SetSideWinner,
  loserGames: number
): { my_games: number; opp_games: number } {
  const safeLoser = Math.max(0, Math.min(48, Math.floor(loserGames)));
  const winGames = safeLoser + 2;
  return winner === "me"
    ? { my_games: winGames, opp_games: safeLoser }
    : { my_games: safeLoser, opp_games: winGames };
}

export function matchTb10LoserToPoints(
  winner: SetSideWinner,
  loserPoints: number
): { my_games: number; opp_games: number } {
  const safeLoser = Math.max(0, Math.min(97, Math.floor(loserPoints)));
  const winPts = safeLoser <= 8 ? 10 : safeLoser + 2;
  return winner === "me"
    ? { my_games: winPts, opp_games: safeLoser }
    : { my_games: safeLoser, opp_games: winPts };
}

export function isMatchTb10SetScore(s: {
  my_games: number;
  opp_games: number;
  tb?: number | null;
}): boolean {
  return Math.max(s.my_games, s.opp_games) >= 10 && s.tb == null;
}

export function createDefaultScoreForm(
  outcome: PlayerOutcomeChoice = "won"
): ScoreFormState {
  const side: SetSideWinner = outcome === "lost" ? "opp" : "me";
  return {
    outcome,
    specialWinner: side,
    set1Winner: side,
    set1LoserGames: 4,
    set1Tb: "",
    set2Winner: side,
    set2LoserGames: 4,
    set2Tb: "",
    set3Mode: "match_tb10",
    set3DeciderLoserGames: 0,
    set3Tb10LoserPoints: 7,
    set3StdLoserGames: 4,
    set3StdTb: "",
    retiredSets: [],
  };
}

export function needsThirdSet(form: ScoreFormState): boolean {
  return (
    (form.outcome === "won" || form.outcome === "lost") &&
    form.set1Winner !== form.set2Winner
  );
}

export function applyMatchOutcomeChange(
  form: ScoreFormState,
  nextOutcome: PlayerOutcomeChoice
): ScoreFormState {
  if (nextOutcome === "retired" || nextOutcome === "walkover") {
    const inferredWinner: SetSideWinner =
      form.outcome === "lost"
        ? "opp"
        : form.outcome === "won"
        ? "me"
        : form.specialWinner;
    return {
      ...form,
      outcome: nextOutcome,
      specialWinner: inferredWinner,
    };
  }

  const nextWinner: SetSideWinner = nextOutcome === "won" ? "me" : "opp";
  const wasSplit = needsThirdSet(form);
  if (wasSplit && (form.outcome === "won" || form.outcome === "lost")) {
    return {
      ...form,
      outcome: nextOutcome,
      specialWinner: nextWinner,
    };
  }
  return {
    ...form,
    outcome: nextOutcome,
    specialWinner: nextWinner,
    set1Winner: nextWinner,
    set2Winner: nextWinner,
  };
}

/**
 * Update the winner of Set 1 or Set 2 while keeping Sets 1 & 2 consistent
 * with the overall match winner (preventing impossible 0-2 contradictions).
 */
export function applySetWinnerChange(
  form: ScoreFormState,
  setIndex: 1 | 2,
  nextSetWinner: SetSideWinner
): ScoreFormState {
  const matchWinner: SetSideWinner = form.outcome === "lost" ? "opp" : "me";
  if (setIndex === 1) {
    return {
      ...form,
      set1Winner: nextSetWinner,
      set2Winner: nextSetWinner !== matchWinner ? matchWinner : form.set2Winner,
    };
  }
  return {
    ...form,
    set2Winner: nextSetWinner,
    set1Winner: nextSetWinner !== matchWinner ? matchWinner : form.set1Winner,
  };
}

function parseOptionalTiebreak(
  raw: string,
  loserGames: number,
  setNum: number
): number | null {
  if (loserGames !== 6) {
    return null;
  }
  const trimmed = raw.trim();
  if (!trimmed) {
    return null;
  }
  if (!/^\d+$/.test(trimmed)) {
    throw new Error(`Set ${setNum} tiebreak points must be a whole number (0–99).`);
  }
  const num = Number(trimmed);
  if (num < 0 || num > 99) {
    throw new Error(`Set ${setNum} tiebreak points must be between 0 and 99.`);
  }
  return num;
}

export function buildPlayerSubmitPayload(
  form: ScoreFormState,
  scoringFormat: ScoringFormat
): CompetitionPlayerMatchSubmitIn {
  if (form.outcome === "walkover") {
    return {
      outcome: "walkover",
      winner_side: form.specialWinner === "me" ? "me" : "opponent",
      sets: [],
    };
  }

  if (form.outcome === "retired") {
    const retiredSets: PlayerSetScoreIn[] = form.retiredSets
      .slice(0, 3)
      .map((rs, idx) => {
        if (
          !Number.isInteger(rs.myGames) ||
          !Number.isInteger(rs.oppGames) ||
          rs.myGames < 0 ||
          rs.oppGames < 0 ||
          Math.max(rs.myGames, rs.oppGames) > 30
        ) {
          throw new Error(`Set ${idx + 1} games must be between 0 and 30.`);
        }
        return {
          my_games: rs.myGames,
          opp_games: rs.oppGames,
          tb: rs.tb ?? null,
        };
      });
    return {
      outcome: "retired",
      winner_side: form.specialWinner === "me" ? "me" : "opponent",
      sets: retiredSets,
    };
  }

  const s1Games = standardLoserToGames(form.set1Winner, form.set1LoserGames);
  const s1Tb = parseOptionalTiebreak(form.set1Tb, form.set1LoserGames, 1);

  const s2Games = standardLoserToGames(form.set2Winner, form.set2LoserGames);
  const s2Tb = parseOptionalTiebreak(form.set2Tb, form.set2LoserGames, 2);

  const sets: PlayerSetScoreIn[] = [
    { ...s1Games, tb: s1Tb },
    { ...s2Games, tb: s2Tb },
  ];

  if (needsThirdSet(form)) {
    const matchWinner: SetSideWinner = form.outcome === "won" ? "me" : "opp";
    if (scoringFormat === "handicap_win_by_two") {
      sets.push({
        ...deciderLoserToGames(matchWinner, form.set3DeciderLoserGames),
        tb: null,
      });
    } else if (
      scoringFormat === "match_tb10" ||
      (scoringFormat === "match_tb10_optional" && form.set3Mode === "match_tb10")
    ) {
      sets.push({
        ...matchTb10LoserToPoints(matchWinner, form.set3Tb10LoserPoints),
        tb: null,
      });
    } else {
      const s3Games = standardLoserToGames(matchWinner, form.set3StdLoserGames);
      const s3Tb = parseOptionalTiebreak(form.set3StdTb, form.set3StdLoserGames, 3);
      sets.push({ ...s3Games, tb: s3Tb });
    }
  }

  return {
    outcome: form.outcome,
    winner_side: null,
    sets,
  };
}

export function formatScoreFormPreview(
  form: ScoreFormState,
  scoringFormat: ScoringFormat
): string {
  if (form.outcome === "walkover") {
    return form.specialWinner === "me"
      ? "Walkover (You Win)"
      : "Walkover (Opponent Wins)";
  }
  if (form.outcome === "retired") {
    if (form.retiredSets.length === 0) {
      return form.specialWinner === "me"
        ? "Retired (You Win)"
        : "Retired (Opponent Wins)";
    }
    const base = form.retiredSets
      .map((s) =>
        s.tb !== null && s.tb !== undefined
          ? `${s.myGames}–${s.oppGames}(${s.tb})`
          : `${s.myGames}–${s.oppGames}`
      )
      .join(", ");
    return `${base} (Ret.)`;
  }

  const s1 = standardLoserToGames(form.set1Winner, form.set1LoserGames);
  const s2 = standardLoserToGames(form.set2Winner, form.set2LoserGames);
  const fmt = (
    g: { my_games: number; opp_games: number },
    tbRaw: string,
    loserG: number
  ) => {
    const tb = loserG === 6 && /^\d+$/.test(tbRaw.trim()) ? tbRaw.trim() : "";
    return tb ? `${g.my_games}–${g.opp_games}(${tb})` : `${g.my_games}–${g.opp_games}`;
  };

  const parts = [
    fmt(s1, form.set1Tb, form.set1LoserGames),
    fmt(s2, form.set2Tb, form.set2LoserGames),
  ];

  if (needsThirdSet(form)) {
    const matchWinner: SetSideWinner = form.outcome === "won" ? "me" : "opp";
    if (scoringFormat === "handicap_win_by_two") {
      const s3 = deciderLoserToGames(matchWinner, form.set3DeciderLoserGames);
      parts.push(`${s3.my_games}–${s3.opp_games}`);
    } else if (
      scoringFormat === "match_tb10" ||
      (scoringFormat === "match_tb10_optional" && form.set3Mode === "match_tb10")
    ) {
      const s3 = matchTb10LoserToPoints(matchWinner, form.set3Tb10LoserPoints);
      parts.push(`${s3.my_games}–${s3.opp_games}`);
    } else {
      const s3 = standardLoserToGames(matchWinner, form.set3StdLoserGames);
      parts.push(fmt(s3, form.set3StdTb, form.set3StdLoserGames));
    }
  }

  return parts.join(", ");
}

export function hydrateScoreFormFromEnteredMatch(
  match: Pick<
    CompetitionEnteredMatchOut,
    "did_win" | "outcome_type" | "sets"
  >,
  scoringFormat: ScoringFormat
): ScoreFormState {
  const baseOutcome: PlayerOutcomeChoice = match.did_win ? "won" : "lost";
  const form = createDefaultScoreForm(baseOutcome);

  if (match.outcome_type === "walkover") {
    return {
      ...form,
      outcome: "walkover",
      specialWinner: match.did_win ? "me" : "opp",
    };
  }

  if (match.outcome_type === "retired") {
    return {
      ...form,
      outcome: "retired",
      specialWinner: match.did_win ? "me" : "opp",
      retiredSets: (match.sets ?? []).slice(0, 3).map((s) => ({
        myGames: s.my_games,
        oppGames: s.opp_games,
        tb: s.tb ?? null,
      })),
    };
  }

  const s1 = match.sets?.[0];
  const s2 = match.sets?.[1];
  const s3 = match.sets?.[2];

  const next: ScoreFormState = {
    ...form,
    set1Winner: s1 ? (s1.my_games >= s1.opp_games ? "me" : "opp") : form.set1Winner,
    set1LoserGames: s1 ? Math.min(6, Math.min(s1.my_games, s1.opp_games)) : 4,
    set1Tb: s1?.tb !== null && s1?.tb !== undefined ? String(s1.tb) : "",
    set2Winner: s2 ? (s2.my_games >= s2.opp_games ? "me" : "opp") : form.set2Winner,
    set2LoserGames: s2 ? Math.min(6, Math.min(s2.my_games, s2.opp_games)) : 4,
    set2Tb: s2?.tb !== null && s2?.tb !== undefined ? String(s2.tb) : "",
  };

  if (s3) {
    const loserG3 = Math.min(s3.my_games, s3.opp_games);
    if (scoringFormat === "handicap_win_by_two") {
      next.set3DeciderLoserGames = Math.max(0, loserG3);
    } else if (
      scoringFormat === "match_tb10" ||
      (scoringFormat === "match_tb10_optional" && isMatchTb10SetScore(s3))
    ) {
      next.set3Mode = "match_tb10";
      next.set3Tb10LoserPoints = Math.max(0, loserG3);
    } else {
      next.set3Mode = "full_set";
      next.set3StdLoserGames = Math.min(6, loserG3);
      next.set3StdTb =
        s3.tb !== null && s3.tb !== undefined ? String(s3.tb) : "";
    }
  }

  return next;
}
