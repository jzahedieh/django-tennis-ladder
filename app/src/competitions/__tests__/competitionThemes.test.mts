import assert from "node:assert/strict";
import { describe, it } from "node:test";

import {
  BROOKSIDE_THEME,
  LADDER_THEME,
  SUMMER_THEME,
  formatHandicapPoints,
  formatHandicapTableLabel,
  formatOutcomePill,
  getCompetitionTheme,
  getDrawEventRank,
  sortDraws,
} from "../../theme/competitionThemes.ts";

describe("competitionThemes", () => {
  it("aligns ladder blue, Brookside clay, and Summer green across selector and active themes", () => {
    assert.equal(LADDER_THEME.name, "Singles Ladder");
    assert.equal(LADDER_THEME.headerBg, "#A2B5D7");
    assert.equal(LADDER_THEME.isDarkHeader, false);

    assert.equal(BROOKSIDE_THEME.name, "Brookside");
    assert.equal(BROOKSIDE_THEME.headerBg, "#8F3A24");
    assert.equal(BROOKSIDE_THEME.accent, "#8F3A24");
    assert.equal(BROOKSIDE_THEME.primary, "#8F3A24");
    assert.equal(BROOKSIDE_THEME.isDarkHeader, true);

    assert.equal(SUMMER_THEME.name, "Summer Championships");
    assert.equal(SUMMER_THEME.headerBg, "#47704C");
    assert.equal(SUMMER_THEME.accent, "#47704C");
    assert.equal(SUMMER_THEME.primary, "#47704C");
    assert.equal(SUMMER_THEME.isDarkHeader, true);
  });

  it("resolves themes by slug, type, and custom accent color", () => {
    assert.equal(getCompetitionTheme(null), LADDER_THEME);
    assert.equal(getCompetitionTheme(""), LADDER_THEME);
    assert.equal(getCompetitionTheme("brookside-handicap", "handicap", "#8f3a24"), BROOKSIDE_THEME);
    assert.equal(getCompetitionTheme("summer-club-champs", "championship", "#47704c"), SUMMER_THEME);

    const custom = getCompetitionTheme("winter-cup", "other", "#334155");
    assert.equal(custom.headerBg, "#334155");
    assert.equal(custom.accent, "#334155");
    assert.equal(custom.primary, "#334155");
    assert.equal(custom.headerBorder, "#334155");
  });

  it("orders draws in canonical 5-event order with main draws before plates", () => {
    const scrambled = [
      { id: 10, slug: "mixed-doubles-plate", name: "Mixed Doubles Plate", gender_category: "mixed", is_doubles: true, is_plate: true },
      { id: 4, slug: "womens-doubles", name: "Women's Doubles", gender_category: "women", is_doubles: true, is_plate: false },
      { id: 7, slug: "womens-singles-plate", name: "Women's Singles Plate", gender_category: "women", is_doubles: false, is_plate: true },
      { id: 5, slug: "mixed-doubles", name: "Mixed Doubles", gender_category: "mixed", is_doubles: true, is_plate: false },
      { id: 8, slug: "mens-doubles-plate", name: "Men's Doubles Plate", gender_category: "men", is_doubles: true, is_plate: true },
      { id: 3, slug: "mens-doubles", name: "Men's Doubles", gender_category: "men", is_doubles: true, is_plate: false },
      { id: 2, slug: "womens-singles", name: "Women's Singles", gender_category: "women", is_doubles: false, is_plate: false },
      { id: 6, slug: "mens-singles-plate", name: "Men's Singles Plate", gender_category: "men", is_doubles: false, is_plate: true },
      { id: 9, slug: "womens-doubles-plate", name: "Women's Doubles Plate", gender_category: "women", is_doubles: true, is_plate: true },
      { id: 1, slug: "mens-singles", name: "Men's Singles", gender_category: "men", is_doubles: false, is_plate: false },
    ];

    const sorted = sortDraws(scrambled);
    assert.deepEqual(
      sorted.map((d) => d.slug),
      [
        "mens-singles",
        "womens-singles",
        "mens-doubles",
        "womens-doubles",
        "mixed-doubles",
        "mens-singles-plate",
        "womens-singles-plate",
        "mens-doubles-plate",
        "womens-doubles-plate",
        "mixed-doubles-plate",
      ]
    );
  });

  it("orders plate-only editions and open-category draws by event name", () => {
    const plateOnly = [
      { id: 1, slug: "mixed-doubles-plate", name: "Mixed Doubles Plate", gender_category: "open", is_doubles: true, is_plate: true },
      { id: 2, slug: "womens-doubles-plate", name: "Women's Doubles Plate", gender_category: "open", is_doubles: true, is_plate: true },
      { id: 3, slug: "mens-doubles-plate", name: "Men's Doubles Plate", gender_category: "open", is_doubles: true, is_plate: true },
      { id: 4, slug: "womens-singles-plate", name: "Women's Singles Plate", gender_category: "open", is_doubles: false, is_plate: true },
      { id: 5, slug: "mens-singles-plate", name: "Men's Singles Plate", gender_category: "open", is_doubles: false, is_plate: true },
    ];

    assert.equal(getDrawEventRank(plateOnly[4]), 0);
    assert.equal(getDrawEventRank(plateOnly[3]), 1);
    assert.equal(getDrawEventRank(plateOnly[2]), 2);
    assert.equal(getDrawEventRank(plateOnly[1]), 3);
    assert.equal(getDrawEventRank(plateOnly[0]), 4);

    assert.deepEqual(
      sortDraws(plateOnly).map((d) => d.slug),
      [
        "mens-singles-plate",
        "womens-singles-plate",
        "mens-doubles-plate",
        "womens-doubles-plate",
        "mixed-doubles-plate",
      ]
    );
  });

  it("formats handicap points with 0 for scratch", () => {
    assert.equal(formatHandicapPoints(0), "0");
    assert.equal(formatHandicapPoints(15), "+15");
    assert.equal(formatHandicapPoints(-30), "-30");
    assert.equal(formatHandicapPoints(-40), "-40");
  });

  it("formats handicap table labels for current and 2003-2005 historic rulesets", () => {
    assert.equal(formatHandicapTableLabel("table_1", false), "Table 1 (Men & Mixed)");
    assert.equal(formatHandicapTableLabel("table_2", false), "Table 2 (Women)");
    assert.equal(formatHandicapTableLabel("table_1", true), "Table 1 (Men)");
    assert.equal(formatHandicapTableLabel("table_2", true), "Table 2 (Women & Mixed)");
  });

  it("hides outcome pills for unplayed matches while keeping bye and walkover labels", () => {
    assert.equal(formatOutcomePill("unplayed"), null);
    assert.equal(formatOutcomePill(""), null);
    assert.deepEqual(formatOutcomePill("bye"), { label: "Bye", variant: "neutral" });
    assert.deepEqual(formatOutcomePill("walkover"), { label: "WO", variant: "amber" });
    assert.deepEqual(formatOutcomePill("retired"), { label: "Ret", variant: "danger" });
    assert.deepEqual(formatOutcomePill("default"), { label: "Def", variant: "danger" });
  });
});
