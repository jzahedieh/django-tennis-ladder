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
  accent: "#5A79B0",
  accentSoft: "#EBF0F8",
  badgeText: "#1D3557",
  winGreen: "#217844",
  headerBg: "#A2B5D7",
  headerBorder: "#8EA4CE",
  headerText: "#12233B",
  isDarkHeader: false,
};

export const BROOKSIDE_THEME: CompetitionTheme = {
  id: "brookside-handicap",
  name: "Brookside",
  primary: "#8F3A24",
  accent: "#8F3A24",
  accentSoft: "#FBEEE9",
  badgeText: "#7C311D",
  winGreen: "#217844",
  headerBg: "#8F3A24",
  headerBorder: "#6E2B19",
  headerText: "#FFFFFF",
  isDarkHeader: true,
};

export const SUMMER_THEME: CompetitionTheme = {
  id: "summer-club-champs",
  name: "Summer Championships",
  primary: "#47704C",
  accent: "#47704C",
  accentSoft: "#EDF4EE",
  badgeText: "#2F4F33",
  winGreen: "#217844",
  headerBg: "#47704C",
  headerBorder: "#355639",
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
    return BROOKSIDE_THEME;
  }
  if (s.includes("summer") || s.includes("championship") || t === "championship") {
    return SUMMER_THEME;
  }
  if (!s) {
    return LADDER_THEME;
  }
  const customColor =
    accentColor && /^#/.test(accentColor) ? accentColor : BROOKSIDE_THEME.accent;
  return {
    ...BROOKSIDE_THEME,
    id: s,
    name: s,
    primary: customColor,
    accent: customColor,
    badgeText: customColor,
    headerBg: customColor,
    headerBorder: customColor,
  };
}

export interface SortableDraw {
  id?: number | null;
  slug?: string | null;
  name?: string | null;
  gender_category?: string | null;
  is_doubles?: boolean | null;
  is_plate?: boolean | null;
}

export function getDrawEventRank(draw: SortableDraw): number {
  const cat = (draw.gender_category ?? "").trim().toLowerCase();
  const isDoubles = Boolean(draw.is_doubles);

  if (cat === "men") return isDoubles ? 2 : 0;
  if (cat === "women") return isDoubles ? 3 : 1;
  if (cat === "mixed") return isDoubles ? 4 : 5;

  const text = `${draw.slug ?? ""} ${draw.name ?? ""}`.toLowerCase();
  if (text.includes("mixed")) return 4;
  if (text.includes("women") || text.includes("ladies")) {
    return text.includes("double") || isDoubles ? 3 : 1;
  }
  if (text.includes("men")) {
    return text.includes("double") || isDoubles ? 2 : 0;
  }
  return isDoubles ? 7 : 6;
}

export function sortDraws<T extends SortableDraw>(draws: readonly T[]): T[] {
  return [...draws].sort((a, b) => {
    const plateDiff = (a.is_plate ? 1 : 0) - (b.is_plate ? 1 : 0);
    if (plateDiff !== 0) return plateDiff;

    const rankDiff = getDrawEventRank(a) - getDrawEventRank(b);
    if (rankDiff !== 0) return rankDiff;

    const nameA = (a.name ?? "").toLowerCase();
    const nameB = (b.name ?? "").toLowerCase();
    if (nameA < nameB) return -1;
    if (nameA > nameB) return 1;

    return (a.id ?? 0) - (b.id ?? 0);
  });
}

export function formatHandicapPoints(points: number): string {
  if (points === 0) return "0";
  return points > 0 ? `+${points}` : `${points}`;
}

export function formatHandicapTableLabel(
  tableUsed: string | null | undefined,
  mixedUsesWomenTable?: boolean | null
): string {
  if (tableUsed === "table_2" || tableUsed === "table2") {
    return mixedUsesWomenTable ? "Table 2 (Women & Mixed)" : "Table 2 (Women)";
  }
  return mixedUsesWomenTable ? "Table 1 (Men)" : "Table 1 (Men & Mixed)";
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
      return null;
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
