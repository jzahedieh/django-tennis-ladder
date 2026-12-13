import assert from "node:assert/strict";
import { describe, it } from "node:test";

import {
  buildClearMatchPayload,
  buildOrganiserMatchPayload,
  formatOrganiserSaveNotice,
  getMatchEditEligibility,
  getTodayIsoDate,
  isValidIsoDate,
  resolveEditableOutcome,
} from "../organiserMatchResult.ts";

describe("getMatchEditEligibility", () => {
  it("returns bye when outcome_type is bye or either entrant is a bye", () => {
    assert.equal(
      getMatchEditEligibility(
        { outcome_type: "bye" },
        { is_bye: false, is_pending_feeder: false },
        { is_bye: true, is_pending_feeder: false }
      ),
      "bye"
    );
    assert.equal(
      getMatchEditEligibility(
        { outcome_type: "unplayed" },
        { is_bye: true, is_pending_feeder: false },
        { is_bye: false, is_pending_feeder: false }
      ),
      "bye"
    );
    assert.equal(
      getMatchEditEligibility({ outcome_type: "bye" }, undefined, undefined),
      "bye"
    );
  });

  it("returns awaiting_entrants when either side is missing", () => {
    assert.equal(
      getMatchEditEligibility(
        { outcome_type: "unplayed" },
        { is_bye: false, is_pending_feeder: false },
        undefined
      ),
      "awaiting_entrants"
    );
    assert.equal(
      getMatchEditEligibility({ outcome_type: "unplayed" }, undefined, undefined),
      "awaiting_entrants"
    );
  });

  it("returns awaiting_feeder when either side is a conditional pending feeder", () => {
    assert.equal(
      getMatchEditEligibility(
        { outcome_type: "unplayed" },
        { is_bye: false, is_pending_feeder: true },
        { is_bye: false, is_pending_feeder: false }
      ),
      "awaiting_feeder"
    );
  });

  it("returns editable when both real entrants are decided", () => {
    assert.equal(
      getMatchEditEligibility(
        { outcome_type: "unplayed" },
        { is_bye: false, is_pending_feeder: false },
        { is_bye: false, is_pending_feeder: false }
      ),
      "editable"
    );
  });
});

describe("date helpers", () => {
  it("validates strict YYYY-MM-DD calendar dates", () => {
    assert.equal(isValidIsoDate("2026-06-14"), true);
    assert.equal(isValidIsoDate("2024-02-29"), true);
    assert.equal(isValidIsoDate("2026-02-29"), false);
    assert.equal(isValidIsoDate("2026-02-30"), false);
    assert.equal(isValidIsoDate("2026-13-01"), false);
    assert.equal(isValidIsoDate("2026-04-31"), false);
    assert.equal(isValidIsoDate("14/06/2026"), false);
    assert.equal(isValidIsoDate(" 2026-06-14 "), false);
  });

  it("formats local dates as YYYY-MM-DD", () => {
    assert.equal(getTodayIsoDate(new Date(2026, 5, 7, 15, 30)), "2026-06-07");
    assert.equal(getTodayIsoDate(new Date(2026, 11, 13, 9, 5)), "2026-12-13");
  });
});

describe("payload builders", () => {
  it("builds a completed match payload with trimmed score and played date", () => {
    assert.deepEqual(
      buildOrganiserMatchPayload({
        winnerId: 42,
        outcomeType: "completed",
        rawScore: " 6-4 6-3 ",
        playedAt: " 2026-06-14 ",
      }),
      {
        winner_id: 42,
        clear_winner: false,
        outcome_type: "completed",
        raw_score: "6-4 6-3",
        played_at: "2026-06-14",
        clear_played_at: false,
        propagate_to_next_round: true,
      }
    );
  });

  it("clears raw_score for walkover and default outcomes and clears played_at when blank", () => {
    assert.deepEqual(
      buildOrganiserMatchPayload({
        winnerId: 42,
        outcomeType: "walkover",
        rawScore: "6-4 6-3",
        playedAt: "",
      }),
      {
        winner_id: 42,
        clear_winner: false,
        outcome_type: "walkover",
        raw_score: "",
        played_at: null,
        clear_played_at: true,
        propagate_to_next_round: true,
      }
    );
    assert.deepEqual(
      buildOrganiserMatchPayload({
        winnerId: 42,
        outcomeType: "default",
        rawScore: "6-1",
        playedAt: "   ",
      }),
      {
        winner_id: 42,
        clear_winner: false,
        outcome_type: "default",
        raw_score: "",
        played_at: null,
        clear_played_at: true,
        propagate_to_next_round: true,
      }
    );
  });

  it("preserves partial score for retired outcomes", () => {
    assert.equal(
      buildOrganiserMatchPayload({
        winnerId: 10,
        outcomeType: "retired",
        rawScore: " 6-4 2-1 ret ",
        playedAt: "",
      }).raw_score,
      "6-4 2-1 ret"
    );
  });

  it("rejects missing winner or invalid calendar date", () => {
    assert.throws(
      () =>
        buildOrganiserMatchPayload({
          winnerId: null,
          outcomeType: "completed",
          rawScore: "6-4 6-3",
          playedAt: "",
        }),
      /winner/i
    );
    assert.throws(
      () =>
        buildOrganiserMatchPayload({
          winnerId: 42,
          outcomeType: "completed",
          rawScore: "6-4 6-3",
          playedAt: "2026-02-30",
        }),
      /YYYY-MM-DD/
    );
  });

  it("builds a reset payload for clearing a match result", () => {
    assert.deepEqual(buildClearMatchPayload(), {
      winner_id: null,
      clear_winner: true,
      outcome_type: "unplayed",
      raw_score: "",
      played_at: null,
      clear_played_at: true,
      propagate_to_next_round: true,
    });
  });

  it("normalizes editable outcome types", () => {
    assert.equal(resolveEditableOutcome("unplayed"), "completed");
    assert.equal(resolveEditableOutcome("walkover"), "walkover");
    assert.equal(resolveEditableOutcome("retired"), "retired");
    assert.equal(resolveEditableOutcome("default"), "default");
  });
});

describe("formatOrganiserSaveNotice", () => {
  it("formats ok and warning notices cleanly", () => {
    assert.deepEqual(
      formatOrganiserSaveNotice({
        score_warnings: [],
        propagated_match_ids: [101],
      }),
      {
        tone: "ok",
        text: "Result saved · Advanced 1 slot.",
      }
    );
    assert.deepEqual(
      formatOrganiserSaveNotice({
        score_warnings: ["Match has a winner recorded but no score string."],
        propagated_match_ids: [101, 102],
      }),
      {
        tone: "warn",
        text: "Result saved · Advanced 2 slots. Match has a winner recorded but no score string.",
      }
    );
  });
});
