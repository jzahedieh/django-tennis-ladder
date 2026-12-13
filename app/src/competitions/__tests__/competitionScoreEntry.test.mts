import assert from "node:assert/strict";
import { describe, it } from "node:test";

import {
  applyMatchOutcomeChange,
  applySetWinnerChange,
  buildPlayerSubmitPayload,
  createDefaultScoreForm,
  formatBrooksideDeciderLabel,
  formatScoreFormPreview,
  formatStandardSetLabel,
  hydrateScoreFormFromEnteredMatch,
  needsThirdSet,
} from "../competitionScoreEntry.ts";

describe("competitionScoreEntry labels and defaults", () => {
  it("formats standard and Brookside win-by-2 labels cleanly", () => {
    assert.equal(formatStandardSetLabel(0), "6–0");
    assert.equal(formatStandardSetLabel(4), "6–4");
    assert.equal(formatStandardSetLabel(5), "7–5");
    assert.equal(formatStandardSetLabel(6), "7–6");

    assert.equal(formatBrooksideDeciderLabel(0), "2–0");
    assert.equal(formatBrooksideDeciderLabel(2), "4–2");
    assert.equal(formatBrooksideDeciderLabel(8), "10–8");
    assert.equal(formatBrooksideDeciderLabel(9), "11–9");
  });

  it("creates straight-set defaults matching outcome", () => {
    const wonForm = createDefaultScoreForm("won");
    assert.equal(wonForm.set1Winner, "me");
    assert.equal(wonForm.set2Winner, "me");
    assert.equal(needsThirdSet(wonForm), false);

    const lostForm = createDefaultScoreForm("lost");
    assert.equal(lostForm.set1Winner, "opp");
    assert.equal(lostForm.set2Winner, "opp");
    assert.equal(needsThirdSet(lostForm), false);
  });
});

describe("anti-contradiction set winner toggling", () => {
  it("opens Set 3 automatically when assigning a split set and closes on straight sets", () => {
    let form = createDefaultScoreForm("won");
    // Assigning Set 1 to opponent keeps Set 2 as "me" -> 1-1 split!
    form = applySetWinnerChange(form, 1, "opp");
    assert.equal(form.set1Winner, "opp");
    assert.equal(form.set2Winner, "me");
    assert.equal(needsThirdSet(form), true);

    // Assigning Set 2 to opponent auto-flips Set 1 to "me" so Sets 1 & 2 stay 1-1 (never 0-2 on a "won" match)
    form = applySetWinnerChange(form, 2, "opp");
    assert.equal(form.set1Winner, "me");
    assert.equal(form.set2Winner, "opp");
    assert.equal(needsThirdSet(form), true);

    // Assigning Set 2 back to "me" resolves to straight sets 2-0
    form = applySetWinnerChange(form, 2, "me");
    assert.equal(form.set1Winner, "me");
    assert.equal(form.set2Winner, "me");
    assert.equal(needsThirdSet(form), false);
  });

  it("handles outcome switching between won, lost, and retired", () => {
    let form = createDefaultScoreForm("won");
    form = applyMatchOutcomeChange(form, "lost");
    assert.equal(form.set1Winner, "opp");
    assert.equal(form.set2Winner, "opp");

    form = applyMatchOutcomeChange(form, "retired");
    assert.equal(form.specialWinner, "opp");
  });
});

describe("payload building & validation", () => {
  it("builds straight sets and Brookside win-by-2 3rd set payloads", () => {
    let form = createDefaultScoreForm("won");
    form.set1LoserGames = 6;
    form.set1Tb = "4";
    form.set2LoserGames = 3;
    assert.deepEqual(buildPlayerSubmitPayload(form, "handicap_win_by_two"), {
      outcome: "won",
      winner_side: null,
      sets: [
        { my_games: 7, opp_games: 6, tb: 4 },
        { my_games: 6, opp_games: 3, tb: null },
      ],
    });

    // Split sets + 12-10 stepper 3rd set in Brookside
    form = applySetWinnerChange(form, 2, "opp");
    form.set2LoserGames = 4;
    form.set3DeciderLoserGames = 10; // 12-10
    assert.deepEqual(buildPlayerSubmitPayload(form, "handicap_win_by_two"), {
      outcome: "won",
      winner_side: null,
      sets: [
        { my_games: 7, opp_games: 6, tb: 4 },
        { my_games: 4, opp_games: 6, tb: null },
        { my_games: 12, opp_games: 10, tb: null },
      ],
    });
    assert.equal(
      formatScoreFormPreview(form, "handicap_win_by_two"),
      "7–6(4), 4–6, 12–10"
    );
  });

  it("builds Club Championships best_of_3_tb7 3rd set payload", () => {
    let form = createDefaultScoreForm("lost");
    form = applySetWinnerChange(form, 1, "me");
    form.set1LoserGames = 4;
    form.set2LoserGames = 2;
    form.set3StdLoserGames = 6;
    form.set3StdTb = "5";

    assert.deepEqual(buildPlayerSubmitPayload(form, "best_of_3_tb7"), {
      outcome: "lost",
      winner_side: null,
      sets: [
        { my_games: 6, opp_games: 4, tb: null },
        { my_games: 2, opp_games: 6, tb: null },
        { my_games: 6, opp_games: 7, tb: 5 },
      ],
    });
    assert.equal(
      formatScoreFormPreview(form, "best_of_3_tb7"),
      "6–4, 2–6, 6–7(5)"
    );
  });

  it("builds walkover and retired payloads and rejects bad tiebreaks", () => {
    let form = createDefaultScoreForm("won");
    form.set1LoserGames = 6;
    form.set1Tb = "abc";
    assert.throws(
      () => buildPlayerSubmitPayload(form, "handicap_win_by_two"),
      /tiebreak/i
    );

    const wo = applyMatchOutcomeChange(createDefaultScoreForm("won"), "walkover");
    wo.specialWinner = "opp";
    assert.deepEqual(buildPlayerSubmitPayload(wo, "handicap_win_by_two"), {
      outcome: "walkover",
      winner_side: "opponent",
      sets: [],
    });

    const ret = applyMatchOutcomeChange(createDefaultScoreForm("won"), "retired");
    ret.retiredSets = [{ myGames: 6, oppGames: 4 }, { myGames: 2, oppGames: 1 }];
    assert.deepEqual(buildPlayerSubmitPayload(ret, "handicap_win_by_two"), {
      outcome: "retired",
      winner_side: "me",
      sets: [
        { my_games: 6, opp_games: 4, tb: null },
        { my_games: 2, opp_games: 1, tb: null },
      ],
    });
    assert.equal(
      formatScoreFormPreview(ret, "handicap_win_by_two"),
      "6–4, 2–1 (Ret.)"
    );
  });
});

describe("edit hydration round-trip", () => {
  it("hydrates Brookside 3-set match and Club Championships 3-set match accurately", () => {
    const brooksideForm = hydrateScoreFormFromEnteredMatch(
      {
        did_win: true,
        outcome_type: "completed",
        sets: [
          { my_games: 4, opp_games: 6, tb: null },
          { my_games: 7, opp_games: 6, tb: 3 },
          { my_games: 10, opp_games: 8, tb: null },
        ],
      },
      "handicap_win_by_two"
    );
    assert.deepEqual(
      buildPlayerSubmitPayload(brooksideForm, "handicap_win_by_two"),
      {
        outcome: "won",
        winner_side: null,
        sets: [
          { my_games: 4, opp_games: 6, tb: null },
          { my_games: 7, opp_games: 6, tb: 3 },
          { my_games: 10, opp_games: 8, tb: null },
        ],
      }
    );

    const champsForm = hydrateScoreFormFromEnteredMatch(
      {
        did_win: false,
        outcome_type: "completed",
        sets: [
          { my_games: 6, opp_games: 3, tb: null },
          { my_games: 4, opp_games: 6, tb: null },
          { my_games: 6, opp_games: 7, tb: 8 },
        ],
      },
      "best_of_3_tb7"
    );
    assert.deepEqual(
      buildPlayerSubmitPayload(champsForm, "best_of_3_tb7"),
      {
        outcome: "lost",
        winner_side: null,
        sets: [
          { my_games: 6, opp_games: 3, tb: null },
          { my_games: 4, opp_games: 6, tb: null },
          { my_games: 6, opp_games: 7, tb: 8 },
        ],
      }
    );
  });
});
