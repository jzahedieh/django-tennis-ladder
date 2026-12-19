import assert from "node:assert/strict";
import test from "node:test";

import type { FinalsScheduleMatchOut } from "../../api/types.ts";
import {
  autoOrderFinalsSlots,
  buildLiveFinalsUrl,
  buildWhatsAppShareUrl,
  filterFinalsMatches,
  formatCompactMatchSchedule,
  formatLongFinalsDate,
  groupFinalsMatches,
} from "../finalsSchedule.ts";

function makeMatch(overrides: Partial<FinalsScheduleMatchOut>): FinalsScheduleMatchOut {
  return {
    match_id: 1,
    draw_id: 1,
    draw_slug: "mens-singles",
    draw_name: "Men's Singles",
    gender_category: "men",
    is_doubles: false,
    is_plate: false,
    round_name: "Final",
    scheduled_court: "Court 1",
    scheduled_start_time: "13:00",
    schedule_slot_order: 1,
    schedule_note: "",
    is_scheduled: true,
    entrant_a_label: "Alice H.",
    entrant_a_resolved: true,
    entrant_a_grade: "B",
    entrant_a_seed: null,
    entrant_a_members: [],
    entrant_b_label: "Bob J.",
    entrant_b_resolved: true,
    entrant_b_grade: "C",
    entrant_b_seed: null,
    entrant_b_members: [],
    winner_side: null,
    outcome_type: "unplayed",
    is_decided: false,
    score_display: "",
    handicap_summary: "",
    ...overrides,
  };
}

test("formatLongFinalsDate formats ISO dates deterministically", () => {
  assert.equal(formatLongFinalsDate("2026-05-17"), "Sunday 17 May 2026");
  assert.equal(formatLongFinalsDate(null), "");
});

test("buildWhatsAppShareUrl encodes newlines and special characters", () => {
  const url = buildWhatsAppShareUrl("Finals\n13:00 & 14:00");
  assert.equal(url, "https://wa.me/?text=Finals%0A13%3A00%20%26%2014%3A00");
});

test("buildLiveFinalsUrl trims trailing slash and encodes slug", () => {
  assert.equal(
    buildLiveFinalsUrl("https://api.highgate-ladder.co.uk/", "brookside", 2026, "first"),
    "https://api.highgate-ladder.co.uk/v1/competitions/brookside/2026/finals/live/?names=first"
  );
});

test("formatCompactMatchSchedule omits empty fields", () => {
  assert.equal(formatCompactMatchSchedule({}), null);
  assert.equal(
    formatCompactMatchSchedule({
      scheduled_court: "Show Court",
      scheduled_start_time: "14:30",
      schedule_note: "Umpired",
    }),
    "Show Court · 14:30 · Umpired"
  );
});

test("filterFinalsMatches and groupFinalsMatches sort courts naturally", () => {
  const items = [
    makeMatch({ match_id: 1, scheduled_court: "Court 10", scheduled_start_time: "14:00", is_plate: true }),
    makeMatch({ match_id: 2, scheduled_court: "Court 2", scheduled_start_time: "13:00", is_plate: false }),
    makeMatch({ match_id: 3, scheduled_court: "Court 2", scheduled_start_time: null, schedule_slot_order: 2, is_plate: false }),
  ];

  assert.equal(filterFinalsMatches(items, { scope: "plate", court: null }).length, 1);
  assert.equal(filterFinalsMatches(items, { scope: "all", court: "Court 2" }).length, 2);

  const byCourt = groupFinalsMatches(items, "court");
  assert.deepEqual(
    byCourt.map((g) => g.label),
    ["Court 2", "Court 10"]
  );

  const byTime = groupFinalsMatches(items, "time");
  assert.deepEqual(
    byTime.map((g) => g.label),
    ["14:00", "13:00", "Slot #2"]
  );
});

test("autoOrderFinalsSlots numbers scheduled rows chronologically with natural court tie-break", () => {
  const ordered = autoOrderFinalsSlots([
    { match_id: 1, scheduled_court: "Court 10", scheduled_start_time: "14:00", schedule_note: "", schedule_slot_order: "" },
    { match_id: 2, scheduled_court: "Court 2", scheduled_start_time: "14:00", schedule_note: "", schedule_slot_order: "" },
    { match_id: 3, scheduled_court: "", scheduled_start_time: "", schedule_note: "", schedule_slot_order: "" },
    { match_id: 4, scheduled_court: "Court 1", scheduled_start_time: "12:00", schedule_note: "", schedule_slot_order: "" },
  ]);
  const byId = new Map(ordered.map((r) => [r.match_id, r.schedule_slot_order]));
  assert.equal(byId.get(4), "1");
  assert.equal(byId.get(2), "2");
  assert.equal(byId.get(1), "3");
  assert.equal(byId.get(3), "");
});
