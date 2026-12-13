import type { EditionRulesConfigSchema } from "../api/types";

export const THIRD_SET_FORMAT_OPTIONS = [
  {
    id: "full_set_tb7",
    label: "Full 3rd Set",
    description: "Full 3rd set with a 7-point tie-break at 6–6",
  },
  {
    id: "match_tb10",
    label: "10-pt TB",
    description: "10-point championship tie-break at 1 set all",
  },
  {
    id: "match_tb10_optional",
    label: "Optional 10-pt TB",
    description:
      "Optional 10-point tie-break if all agree before starting; else full 3rd set",
  },
] as const;

export const LATE_ROUND_FROM_OPTIONS = [
  { id: null, label: "All rounds" },
  { id: "qf", label: "From QF" },
  { id: "sf", label: "From SF" },
  { id: "final", label: "Final only" },
] as const;

export const DEUCE_RULE_OPTIONS = [
  { id: "advantage", label: "Regular Deuce" },
  { id: "sudden_death", label: "Sudden-Death Deuce" },
] as const;

export function formatThirdSetFormatLabel(fmt: string | null | undefined): string {
  switch (fmt) {
    case "match_tb10":
      return "10-point championship tie-break at 1 set all";
    case "match_tb10_optional":
      return "Optional 10-point tie-break (if all agree before starting; else full 3rd set)";
    case "handicap_win_by_two":
      return "Win-by-two decider set";
    default:
      return "Full 3rd set (7-pt tie-break at 6–6)";
  }
}

export function formatLateRoundFromLabel(
  threshold: string | null | undefined
): string {
  switch (threshold) {
    case "qf":
      return "Quarter-Finals onwards";
    case "sf":
      return "Semi-Finals onwards";
    case "final":
      return "Final only";
    default:
      return "All rounds (no late-round change)";
  }
}

export function formatDeuceRuleLabel(rule: string | null | undefined): string {
  if (rule === "sudden_death") {
    return "Sudden-death deuce (deciding point)";
  }
  return "Regular advantage deuce";
}

function shortThirdSetRule(fmt: string | null | undefined): string | null {
  switch (fmt) {
    case "match_tb10":
      return "10-pt championship TB at 1–1";
    case "match_tb10_optional":
      return "Optional 10-pt TB at 1–1 (full set if any disagree)";
    case "full_set_tb7":
      return "Full 3rd set (7-pt TB at 6–6)";
    default:
      return null;
  }
}

export function formatMatchRulesLine(
  thirdSetFormat?: string | null,
  rules?: EditionRulesConfigSchema | null
): string | null {
  const effectiveThirdSet = thirdSetFormat || rules?.third_set_format;
  const thirdSetShort = shortThirdSetRule(effectiveThirdSet);
  if (!thirdSetShort && !rules) {
    return null;
  }

  const parts: string[] = ["Best of 3 sets"];
  if (thirdSetShort) {
    parts.push(thirdSetShort);
  }
  if (rules?.deuce_rule === "sudden_death") {
    parts.push("Sudden-death deuce");
  } else if (rules) {
    parts.push("Regular deuce");
  }
  if (rules?.default_surface?.trim()) {
    parts.push(rules.default_surface.trim());
  }
  return parts.join(" · ");
}
