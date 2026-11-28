import type { SetScoreOut } from "../api/types";

export interface CompetitionTheme {
  id: string;
  name: string;
  primary: string;
  accent: string;
  accentSoft: string;
  badgeText: string;
  winGreen: string;
  headerBg: string;
  headerBorder: string;
  headerText: string;
  isDarkHeader: boolean;
}

export const LADDER_THEME: CompetitionTheme = {
  id: "ladder",
  name: "Singles Ladder",
  primary: "#1D3557",
  accent: "#1F7A4C",
  accentSoft: "#E6F4EC",
  badgeText: "#166534",
  winGreen: "#217844",
  headerBg: "#A2B5D7",
  headerBorder: "#8EA4CE",
  headerText: "#12233B",
  isDarkHeader: false,
};

export const BROOKSIDE_THEME: CompetitionTheme = {
  id: "brookside-handicap",
  name: "Brookside Handicap",
  primary: "#1b3352",
  accent: "#8f3a24",
  accentSoft: "#fbeee9",
  badgeText: "#8f3a24",
  winGreen: "#217844",
  headerBg: "#1b3352",
  headerBorder: "#12233B",
  headerText: "#FFFFFF",
  isDarkHeader: true,
};

export const SUMMER_THEME: CompetitionTheme = {
  id: "summer-club-champs",
  name: "Summer Club Champs",
  primary: "#184a2c",
  accent: "#b45309",
  accentSoft: "#fef3c7",
  badgeText: "#92400e",
  winGreen: "#217844",
  headerBg: "#184a2c",
  headerBorder: "#10351f",
  headerText: "#FFFFFF",
  isDarkHeader: true,
};

export function getCompetitionTheme(
  slug?: string | null,
  competitionType?: string | null,
  accentColor?: string | null
): CompetitionTheme {
  const s = (slug ?? "").toLowerCase();
  const t = (competitionType ?? "").toLowerCase();

  if (s.includes("brookside") || t === "handicap") {
    return accentColor && /^#/.test(accentColor)
      ? { ...BROOKSIDE_THEME, accent: accentColor, badgeText: accentColor }
      : BROOKSIDE_THEME;
  }
  if (s.includes("summer") || t === "championship") {
    return SUMMER_THEME;
  }
  if (!s) {
    return LADDER_THEME;
  }
  return {
    ...BROOKSIDE_THEME,
    id: s,
    name: s,
    accent: accentColor && /^#/.test(accentColor) ? accentColor : BROOKSIDE_THEME.accent,
  };
}

export function formatHandicapPoints(points: number): string {
  if (points === 0) return "Scr";
  return points > 0 ? `+${points}` : `${points}`;
}

export function formatSetScores(sets: readonly SetScoreOut[]): string {
  if (!sets || sets.length === 0) return "";
  return sets
    .map((s) => (s.tb !== null && s.tb !== undefined ? `${s.a}-${s.b}(${s.tb})` : `${s.a}-${s.b}`))
    .join(", ");
}

export function formatOutcomePill(
  outcomeType: string
): { label: string; variant: "green" | "amber" | "danger" | "neutral" | "blue" } | null {
  switch ((outcomeType || "").toLowerCase()) {
    case "walkover":
      return { label: "WO", variant: "amber" };
    case "retired":
      return { label: "Ret", variant: "danger" };
    case "default":
      return { label: "Def", variant: "danger" };
    case "bye":
      return { label: "Bye", variant: "neutral" };
    case "unplayed":
      return { label: "Scheduled", variant: "blue" };
    default:
      return null;
  }
}

export function formatShortDeadline(isoDate: string | null | undefined): string {
  if (!isoDate) return "";
  const match = /^(\d{4})-(\d{2})-(\d{2})/.exec(isoDate.trim());
  if (!match) return isoDate;
  const months = [
    "Jan",
    "Feb",
    "Mar",
    "Apr",
    "May",
    "Jun",
    "Jul",
    "Aug",
    "Sep",
    "Oct",
    "Nov",
    "Dec",
  ];
  const monthIdx = Number(match[2]) - 1;
  const day = Number(match[3]);
  const month = months[monthIdx];
  if (!month || day < 1 || day > 31) return isoDate;
  return `${day} ${month}`;
}

export function getSafeInitials(
  displayName: string | null | undefined,
  isAnonymized?: boolean
): string {
  if (isAnonymized) return "FM";
  const cleaned = (displayName ?? "").trim();
  if (!cleaned) return "?";
  const parts = cleaned.split(/\s+/).filter(Boolean);
  if (parts.length === 0) return "?";
  if (parts.length === 1) {
    return parts[0].slice(0, 2).toUpperCase();
  }
  const firstCh = parts[0].replace(/[^A-Za-z0-9]/g, "")[0] ?? parts[0][0] ?? "";
  const lastPart = parts[parts.length - 1].replace(/[^A-Za-z0-9]/g, "");
  const lastCh = lastPart[0] ?? "";
  return `${firstCh}${lastCh}`.toUpperCase() || "?";
}
