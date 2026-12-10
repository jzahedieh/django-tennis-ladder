import type {
  CompetitorSearchOptionOut,
  PlayerAutocompleteOption,
} from "../api/types";

export type PlayerSearchMode = "ladder" | "competition";

export interface NormalizedSearchOption {
  key: string;
  label: string;
  subtext?: string;
  href: string;
}

const COMPETITION_ROUTE_RE = /^\/(?:competitions|competitor)(?:\/|$)/;

/**
 * Determine whether the global search bar should query Singles Ladder players
 * or tournament competitors based on active competition context and route.
 */
export function resolvePlayerSearchMode(
  pathname: string | null | undefined,
  currentCompetitionSlug: string | null | undefined
): PlayerSearchMode {
  if (currentCompetitionSlug && currentCompetitionSlug.trim().length > 0) {
    return "competition";
  }
  if (COMPETITION_ROUTE_RE.test((pathname || "").trim())) {
    return "competition";
  }
  return "ladder";
}

/**
 * Build the profile route path for a ladder player or tournament competitor.
 */
export function buildProfileHref(
  mode: PlayerSearchMode,
  slugOrId: string | number
): string {
  const key = encodeURIComponent(String(slugOrId).trim());
  return mode === "competition" ? `/competitor/${key}` : `/player/${key}`;
}

/**
 * Normalize ladder autocomplete API options for the search dropdown.
 */
export function mapLadderSearchOptions(
  options: readonly PlayerAutocompleteOption[]
): NormalizedSearchOption[] {
  return options.map((opt) => ({
    key: `ladder-${opt.id}`,
    label: opt.label,
    subtext: opt.subtext || undefined,
    href: buildProfileHref("ladder", (opt.slug || "").trim() || opt.id),
  }));
}

/**
 * Normalize competition competitor search API options for the search dropdown.
 */
export function mapCompetitorSearchOptions(
  options: readonly CompetitorSearchOptionOut[]
): NormalizedSearchOption[] {
  return options.map((opt) => ({
    key: `competition-${opt.id}`,
    label: opt.display_name,
    href: buildProfileHref("competition", (opt.slug || "").trim() || opt.id),
  }));
}
