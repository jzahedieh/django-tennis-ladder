import assert from "node:assert/strict";
import { describe, it } from "node:test";

import type { PlayerRatingHistoryOut } from "../../api/types";
import {
  formatRatingCategoryLabel,
  formatRatingYears,
  groupBrooksideRatings,
  paginateItems,
} from "../playerCompetitionProfile.ts";

function rating(
  overrides: Partial<PlayerRatingHistoryOut> & {
    year: number;
    category: string;
    grade: string;
  }
): PlayerRatingHistoryOut {
  return {
    competition_slug: "brookside",
    competition_name: "Brookside",
    partner: null,
    notes: "",
    ...overrides,
  };
}

describe("formatRatingYears", () => {
  it("handles empty, single, consecutive, and disjoint years", () => {
    assert.equal(formatRatingYears([]), "");
    assert.equal(formatRatingYears([2026]), "2026");
    assert.equal(formatRatingYears([2026, 2025]), "2025–2026");
    assert.equal(formatRatingYears([2026, 2025, 2024]), "2024–2026");
    assert.equal(formatRatingYears([2026, 2024]), "2024, 2026");
    assert.equal(formatRatingYears([2022, 2019, 2018, 2017]), "2017–2019, 2022");
    assert.equal(formatRatingYears([2026, 2023, 2022]), "2022–2023, 2026");
  });

  it("deduplicates and sorts unsorted inputs", () => {
    assert.equal(formatRatingYears([2024, 2026, 2025, 2025, 2024]), "2024–2026");
  });
});

describe("formatRatingCategoryLabel", () => {
  it("trims and capitalizes category slugs", () => {
    assert.equal(formatRatingCategoryLabel("men"), "Men");
    assert.equal(formatRatingCategoryLabel(" women "), "Women");
    assert.equal(formatRatingCategoryLabel("mixed"), "Mixed");
    assert.equal(formatRatingCategoryLabel(""), "");
  });
});

describe("groupBrooksideRatings", () => {
  it("returns empty arrays when given no ratings", () => {
    assert.deepEqual(groupBrooksideRatings([]), { singles: [], mixed: [] });
  });

  it("splits singles and mixed and collapses adjacent matching ratings", () => {
    const grouped = groupBrooksideRatings([
      rating({ year: 2026, category: "men", grade: "C" }),
      rating({ year: 2025, category: "men", grade: "C" }),
      rating({ year: 2024, category: "men", grade: "C" }),
      rating({ year: 2023, category: "men", grade: "D" }),
      rating({ year: 2022, category: "men", grade: "E" }),
      rating({ year: 2019, category: "men", grade: "E" }),
      rating({ year: 2018, category: "men", grade: "E" }),
      rating({ year: 2017, category: "men", grade: "E" }),
      rating({
        year: 2025,
        category: "mixed",
        grade: "E",
        partner: { id: 10, slug: "partner-a", display_name: "Alice A.", is_anonymized: false },
      }),
      rating({
        year: 2024,
        category: "mixed",
        grade: "E",
        partner: { id: 10, slug: "partner-a", display_name: "Alice A.", is_anonymized: false },
      }),
    ]);

    assert.equal(grouped.singles.length, 3);
    assert.deepEqual(
      grouped.singles.map((r) => [r.category, r.grade, r.yearLabel, r.years]),
      [
        ["men", "C", "2024–2026", [2026, 2025, 2024]],
        ["men", "D", "2023", [2023]],
        ["men", "E", "2017–2019, 2022", [2022, 2019, 2018, 2017]],
      ]
    );

    assert.equal(grouped.mixed.length, 1);
    assert.equal(grouped.mixed[0].yearLabel, "2024–2025");
    assert.deepEqual(grouped.mixed[0].years, [2025, 2024]);
    assert.equal(grouped.mixed[0].partner?.display_name, "Alice A.");
  });

  it("preserves chronological split when another grade occurred in between", () => {
    const grouped = groupBrooksideRatings([
      rating({ year: 2026, category: "women", grade: "D" }),
      rating({ year: 2021, category: "women", grade: "C" }),
      rating({ year: 2016, category: "women", grade: "D" }),
    ]);

    assert.deepEqual(
      grouped.singles.map((r) => [r.grade, r.yearLabel]),
      [
        ["D", "2026"],
        ["C", "2021"],
        ["D", "2016"],
      ]
    );
  });

  it("does not merge different partners in the same year, grade changes, or different competitions", () => {
    const partnerA = {
      id: 1,
      slug: "maurice-v",
      display_name: "Maurice V.",
      is_anonymized: false,
    };
    const partnerB = {
      id: 2,
      slug: "jeff-t",
      display_name: "Jeff T.",
      is_anonymized: false,
    };

    const grouped = groupBrooksideRatings([
      rating({ year: 2016, category: "mixed", grade: "G", partner: partnerB }),
      rating({ year: 2016, category: "mixed", grade: "G", partner: partnerA }),
      rating({ year: 2015, category: "mixed", grade: "F", partner: partnerA }),
      rating({
        year: 2014,
        category: "mixed",
        grade: "F",
        partner: partnerA,
        competition_slug: "other-comp",
        competition_name: "Other Comp",
      }),
    ]);

    assert.deepEqual(
      grouped.mixed.map((r) => [
        r.competition_slug,
        r.partner?.display_name,
        r.grade,
        r.yearLabel,
      ]),
      [
        ["brookside", "Jeff T.", "G", "2016"],
        ["brookside", "Maurice V.", "G", "2016"],
        ["brookside", "Maurice V.", "F", "2015"],
        ["other-comp", "Maurice V.", "F", "2014"],
      ]
    );
  });
});

describe("paginateItems", () => {
  it("handles empty list and exact page size", () => {
    assert.deepEqual(paginateItems([], 0, 10), {
      items: [],
      page: 0,
      totalPages: 1,
      total: 0,
      start: 0,
      end: 0,
      hasPagination: false,
    });

    const exact = paginateItems([1, 2, 3, 4], 0, 4);
    assert.deepEqual(exact, {
      items: [1, 2, 3, 4],
      page: 0,
      totalPages: 1,
      total: 4,
      start: 0,
      end: 4,
      hasPagination: false,
    });
  });

  it("slices first, middle, and partial last pages and clamps out-of-range pages", () => {
    const data = [1, 2, 3, 4, 5, 6, 7];

    assert.deepEqual(paginateItems(data, -3, 3), {
      items: [1, 2, 3],
      page: 0,
      totalPages: 3,
      total: 7,
      start: 0,
      end: 3,
      hasPagination: true,
    });

    assert.deepEqual(paginateItems(data, 1, 3), {
      items: [4, 5, 6],
      page: 1,
      totalPages: 3,
      total: 7,
      start: 3,
      end: 6,
      hasPagination: true,
    });

    assert.deepEqual(paginateItems(data, 99, 3), {
      items: [7],
      page: 2,
      totalPages: 3,
      total: 7,
      start: 6,
      end: 7,
      hasPagination: true,
    });
  });
});
