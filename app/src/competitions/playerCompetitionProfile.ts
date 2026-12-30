import type { PlayerRatingHistoryOut } from "../api/types";

export interface GroupedRatingRow {
  key: string;
  competition_slug: string;
  competition_name: string;
  category: string;
  grade: string;
  years: number[];
  yearLabel: string;
  partner: PlayerRatingHistoryOut["partner"];
}

export interface GroupedBrooksideRatings {
  singles: GroupedRatingRow[];
  mixed: GroupedRatingRow[];
}

export interface PaginatedSlice<T> {
  items: T[];
  page: number;
  totalPages: number;
  total: number;
  start: number;
  end: number;
  hasPagination: boolean;
}

/**
 * Format rating years by deduplicating, sorting ascending, and collapsing
 * consecutive runs with an en-dash (e.g. "2017–2019, 2022").
 */
export function formatRatingYears(years: readonly number[]): string {
  const uniqueSorted = Array.from(new Set(years)).sort((a, b) => a - b);
  if (uniqueSorted.length === 0) {
    return "";
  }

  const parts: string[] = [];
  let runStart = uniqueSorted[0];
  let runEnd = uniqueSorted[0];

  for (let i = 1; i < uniqueSorted.length; i += 1) {
    const curr = uniqueSorted[i];
    if (curr === runEnd + 1) {
      runEnd = curr;
    } else {
      parts.push(runStart === runEnd ? `${runStart}` : `${runStart}\u2013${runEnd}`);
      runStart = curr;
      runEnd = curr;
    }
  }

  parts.push(runStart === runEnd ? `${runStart}` : `${runStart}\u2013${runEnd}`);
  return parts.join(", ");
}

/**
 * Capitalize a rating category slug for display (e.g. "men" -> "Men").
 */
export function formatRatingCategoryLabel(category: string): string {
  const trimmed = category.trim();
  if (!trimmed) return "";
  return trimmed.charAt(0).toUpperCase() + trimmed.slice(1);
}

function compareRatings(
  a: PlayerRatingHistoryOut,
  b: PlayerRatingHistoryOut
): number {
  if (b.year !== a.year) return b.year - a.year;
  const compCmp = a.competition_name.localeCompare(b.competition_name);
  if (compCmp !== 0) return compCmp;
  const catCmp = a.category.localeCompare(b.category);
  if (catCmp !== 0) return catCmp;
  const partnerCmp = (a.partner?.display_name ?? "").localeCompare(
    b.partner?.display_name ?? ""
  );
  if (partnerCmp !== 0) return partnerCmp;
  return (a.partner?.id ?? 0) - (b.partner?.id ?? 0);
}

function collapseAdjacentRatings(
  entries: readonly PlayerRatingHistoryOut[]
): GroupedRatingRow[] {
  const sorted = [...entries].sort(compareRatings);
  const buckets: {
    competition_slug: string;
    competition_name: string;
    category: string;
    categoryKey: string;
    grade: string;
    partner: PlayerRatingHistoryOut["partner"];
    partnerId: number | null;
    years: number[];
  }[] = [];

  for (const entry of sorted) {
    const categoryKey = entry.category.trim().toLowerCase();
    const partner = entry.partner ?? null;
    const partnerId = partner?.id ?? null;
    const prev = buckets[buckets.length - 1];

    if (
      prev &&
      prev.competition_slug === entry.competition_slug &&
      prev.categoryKey === categoryKey &&
      prev.grade === entry.grade &&
      prev.partnerId === partnerId
    ) {
      prev.years.push(entry.year);
    } else {
      buckets.push({
        competition_slug: entry.competition_slug,
        competition_name: entry.competition_name,
        category: entry.category.trim(),
        categoryKey,
        grade: entry.grade,
        partner,
        partnerId,
        years: [entry.year],
      });
    }
  }

  return buckets.map((bucket) => {
    const yearsDesc = Array.from(new Set(bucket.years)).sort((a, b) => b - a);
    return {
      key: `${bucket.competition_slug}-${bucket.categoryKey}-${bucket.partnerId ?? "s"}-${bucket.grade}-${yearsDesc.join("_")}`,
      competition_slug: bucket.competition_slug,
      competition_name: bucket.competition_name,
      category: bucket.category,
      grade: bucket.grade,
      years: yearsDesc,
      yearLabel: formatRatingYears(yearsDesc),
      partner: bucket.partner,
    };
  });
}

/**
 * Split Brookside ratings into singles (men/women) first and mixed second,
 * collapsing adjacent entries with the same competition, category, grade, and partner.
 */
export function groupBrooksideRatings(
  ratings: readonly PlayerRatingHistoryOut[]
): GroupedBrooksideRatings {
  const singlesRaw: PlayerRatingHistoryOut[] = [];
  const mixedRaw: PlayerRatingHistoryOut[] = [];

  for (const entry of ratings) {
    if (entry.category.trim().toLowerCase() === "mixed") {
      mixedRaw.push(entry);
    } else {
      singlesRaw.push(entry);
    }
  }

  return {
    singles: collapseAdjacentRatings(singlesRaw),
    mixed: collapseAdjacentRatings(mixedRaw),
  };
}

/**
 * Slice an array for 0-based client-side pagination with clamped page bounds.
 */
export function paginateItems<T>(
  items: readonly T[],
  page: number,
  pageSize: number
): PaginatedSlice<T> {
  const safePageSize = Math.max(1, Math.floor(pageSize));
  const total = items.length;
  const totalPages = Math.max(1, Math.ceil(total / safePageSize));
  const safePage = Math.max(0, Math.min(Math.floor(page), totalPages - 1));
  const start = safePage * safePageSize;
  const end = Math.min(start + safePageSize, total);

  return {
    items: items.slice(start, end),
    page: safePage,
    totalPages,
    total,
    start,
    end,
    hasPagination: total > safePageSize,
  };
}
