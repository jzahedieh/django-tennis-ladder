import type { PlayerAutocompleteOption } from "../api/types";

export interface NormalizedSearchOption {
  key: string;
  label: string;
  subtext?: string;
  href: string;
}

/**
 * Build the unified player profile route path from a slug or numeric ID.
 */
export function buildPlayerProfileHref(slugOrId: string | number): string {
  const key = encodeURIComponent(String(slugOrId).trim());
  return `/player/${key}`;
}

/**
 * Normalize unified player search API options for the search dropdown.
 */
export function mapPlayerSearchOptions(
  options: readonly PlayerAutocompleteOption[]
): NormalizedSearchOption[] {
  return options.map((opt) => ({
    key: `player-${opt.id}`,
    label: opt.label,
    subtext: opt.subtext || undefined,
    href: buildPlayerProfileHref((opt.slug || "").trim() || opt.id),
  }));
}
