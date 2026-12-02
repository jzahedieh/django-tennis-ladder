import assert from "node:assert/strict";
import { describe, it } from "node:test";

import type { DrawEntrantOut, MatchOut, RoundOut } from "../../api/types.ts";
import {
  BRACKET_CARD_H,
  BRACKET_MIN_GAP,
  computeBracketLayout,
  computeCenterOnPointTransform,
  computeFitTransform,
  computeZoomAroundCenterTransform,
  findUserDeepestMatch,
} from "../bracketLayout.ts";

function makeMatch(overrides: Partial<MatchOut> & { id: number; round_number: number; position_in_round: number }): MatchOut {
  return {
    source_key: `m-${overrides.id}`,
    round_id: overrides.round_number,
    entrant_a_id: null,
    entrant_b_id: null,
    winner_id: null,
    source_match_a_id: null,
    source_match_b_id: null,
    outcome_type: "completed",
    sets: [],
    raw_score: "",
    handicap_snapshot: null,
    played_at: null,
    ...overrides,
  };
}

describe("bracketLayout", () => {
  const rounds: RoundOut[] = [
    { id: 1, round_number: 1, name: "Quarter-Finals", deadline_date: "2026-05-24" },
    { id: 2, round_number: 2, name: "Semi-Finals", deadline_date: "2026-06-07" },
    { id: 3, round_number: 3, name: "Final", deadline_date: "2026-06-21" },
  ];

  it("positions 8-player knockout tree via source_match_a/b and highlights champion path", () => {
    const matches: MatchOut[] = [
      makeMatch({ id: 1, round_number: 1, position_in_round: 1, entrant_a_id: 10, entrant_b_id: 11, winner_id: 10 }),
      makeMatch({ id: 2, round_number: 1, position_in_round: 2, entrant_a_id: 12, entrant_b_id: 13, winner_id: 13 }),
      makeMatch({ id: 3, round_number: 1, position_in_round: 3, entrant_a_id: 14, entrant_b_id: 15, winner_id: 14 }),
      makeMatch({ id: 4, round_number: 1, position_in_round: 4, entrant_a_id: 16, entrant_b_id: 17, winner_id: 17 }),
      makeMatch({
        id: 5,
        round_number: 2,
        position_in_round: 1,
        entrant_a_id: 10,
        entrant_b_id: 13,
        winner_id: 13,
        source_match_a_id: 1,
        source_match_b_id: 2,
      }),
      makeMatch({
        id: 6,
        round_number: 2,
        position_in_round: 2,
        entrant_a_id: 14,
        entrant_b_id: 17,
        winner_id: 14,
        source_match_a_id: 3,
        source_match_b_id: 4,
      }),
      makeMatch({
        id: 7,
        round_number: 3,
        position_in_round: 1,
        entrant_a_id: 13,
        entrant_b_id: 14,
        winner_id: 13,
        source_match_a_id: 5,
        source_match_b_id: 6,
      }),
    ];

    const layout = computeBracketLayout(rounds, matches);
    assert.equal(layout.columns.length, 3);
    assert.equal(layout.nodes.length, 7);
    assert.equal(layout.connectors.length, 6);

    const n1 = layout.nodeByMatchId.get(1)!;
    const n2 = layout.nodeByMatchId.get(2)!;
    const sf1 = layout.nodeByMatchId.get(5)!;
    const sf2 = layout.nodeByMatchId.get(6)!;
    const final = layout.nodeByMatchId.get(7)!;

    // SF1 centered vertically between QF1 and QF2
    assert.equal(sf1.y, (n1.y + n2.y) / 2);
    // Final centered vertically between SF1 and SF2
    assert.equal(final.y, (sf1.y + sf2.y) / 2);

    // Winner connector path highlights QF2 -> SF1 -> Final
    const c2to5 = layout.connectors.find((c) => c.fromMatchId === 2 && c.toMatchId === 5)!;
    const c1to5 = layout.connectors.find((c) => c.fromMatchId === 1 && c.toMatchId === 5)!;
    const c5to7 = layout.connectors.find((c) => c.fromMatchId === 5 && c.toMatchId === 7)!;
    const c6to7 = layout.connectors.find((c) => c.fromMatchId === 6 && c.toMatchId === 7)!;

    assert.equal(c2to5.isWinnerPath, true);
    assert.equal(c1to5.isWinnerPath, false);
    assert.equal(c5to7.isWinnerPath, true);
    assert.equal(c6to7.isWinnerPath, false);
  });

  it("falls back cleanly to positional feeding when source_match_* pointers are null", () => {
    const matches: MatchOut[] = [
      makeMatch({ id: 101, round_number: 1, position_in_round: 1, entrant_a_id: 1, entrant_b_id: 2, winner_id: 1 }),
      makeMatch({ id: 102, round_number: 1, position_in_round: 2, entrant_a_id: 3, entrant_b_id: 4, winner_id: 3 }),
      makeMatch({ id: 103, round_number: 2, position_in_round: 1, entrant_a_id: 1, entrant_b_id: 3, winner_id: null }),
    ];

    const layout = computeBracketLayout(rounds.slice(1), matches);
    assert.equal(layout.connectors.length, 2);
    assert.ok(layout.connectors.every((c) => c.isWinnerPath));
  });

  it("prevents vertical node overlap even when irregular source pointers point to the same area", () => {
    const matches: MatchOut[] = [
      makeMatch({ id: 1, round_number: 1, position_in_round: 1, winner_id: 10 }),
      makeMatch({ id: 2, round_number: 1, position_in_round: 2, winner_id: 11 }),
      makeMatch({ id: 3, round_number: 2, position_in_round: 1, source_match_a_id: 1 }),
      makeMatch({ id: 4, round_number: 2, position_in_round: 2, source_match_a_id: 1 }),
    ];

    const layout = computeBracketLayout(rounds.slice(0, 2), matches);
    const r2a = layout.nodeByMatchId.get(3)!;
    const r2b = layout.nodeByMatchId.get(4)!;
    assert.ok(r2b.y >= r2a.y + BRACKET_CARD_H + BRACKET_MIN_GAP);
  });

  it("finds user deepest match by ladder_player_id", () => {
    const entrants = new Map<number, DrawEntrantOut>([
      [
        10,
        {
          id: 10,
          seed: null,
          effective_grade: "C",
          is_bye: false,
          display_label: "Jonathan Z.",
          pair_key: "",
          members: [{ slot: 1, competitor_id: 5, display_name: "Jonathan Z.", is_anonymized: false, ladder_player_id: 370 }],
        },
      ],
      [
        11,
        {
          id: 11,
          seed: null,
          effective_grade: "D",
          is_bye: false,
          display_label: "Alex B.",
          pair_key: "",
          members: [{ slot: 1, competitor_id: 6, display_name: "Alex B.", is_anonymized: false, ladder_player_id: 771 }],
        },
      ],
    ]);
    const matches: MatchOut[] = [
      makeMatch({ id: 1, round_number: 1, position_in_round: 1, entrant_a_id: 10, entrant_b_id: 11, winner_id: 10 }),
      makeMatch({ id: 2, round_number: 2, position_in_round: 1, entrant_a_id: 10, entrant_b_id: null, source_match_a_id: 1 }),
    ];
    const layout = computeBracketLayout(rounds.slice(0, 2), matches);
    const deepest = findUserDeepestMatch(layout.nodes, entrants, 370);
    assert.equal(deepest?.match.id, 2);
    assert.equal(findUserDeepestMatch(layout.nodes, entrants, 999999), null);
  });

  it("computes accurate center-origin Fit, CenterOnPoint, and Zoom transforms", () => {
    const canvasW = 800;
    const canvasH = 500;
    const viewW = 360;
    const viewH = 440;

    const fit = computeFitTransform(canvasW, canvasH, viewW, viewH);
    assert.ok(fit.scale > 0.35 && fit.scale < 1);
    // Canvas center maps to viewport center
    const screenCenterX = fit.tx + canvasW / 2;
    const screenCenterY = fit.ty + canvasH / 2;
    assert.ok(Math.abs(screenCenterX - viewW / 2) < 1e-6);
    assert.ok(Math.abs(screenCenterY - viewH / 2) < 1e-6);

    const cx = 600;
    const cy = 350;
    const centered = computeCenterOnPointTransform(canvasW, canvasH, viewW, viewH, cx, cy, 1.0);
    const mappedX = centered.tx + canvasW / 2 + (cx - canvasW / 2) * centered.scale;
    const mappedY = centered.ty + canvasH / 2 + (cy - canvasH / 2) * centered.scale;
    assert.ok(Math.abs(mappedX - viewW / 2) < 1e-6);
    assert.ok(Math.abs(mappedY - viewH / 2) < 1e-6);

    const zoomed = computeZoomAroundCenterTransform(centered, canvasW, canvasH, viewW, viewH, 1.3);
    const mappedAfterZoomX = zoomed.tx + canvasW / 2 + (cx - canvasW / 2) * zoomed.scale;
    const mappedAfterZoomY = zoomed.ty + canvasH / 2 + (cy - canvasH / 2) * zoomed.scale;
    assert.ok(Math.abs(mappedAfterZoomX - viewW / 2) < 1e-6);
    assert.ok(Math.abs(mappedAfterZoomY - viewH / 2) < 1e-6);
  });

  it("lays out 8-player split bracket with left/right halves converging on center final", () => {
    const matches: MatchOut[] = [
      makeMatch({ id: 1, round_number: 1, position_in_round: 1, entrant_a_id: 10, entrant_b_id: 11, winner_id: 10 }),
      makeMatch({ id: 2, round_number: 1, position_in_round: 2, entrant_a_id: 12, entrant_b_id: 13, winner_id: 13 }),
      makeMatch({ id: 3, round_number: 1, position_in_round: 3, entrant_a_id: 14, entrant_b_id: 15, winner_id: 14 }),
      makeMatch({ id: 4, round_number: 1, position_in_round: 4, entrant_a_id: 16, entrant_b_id: 17, winner_id: 17 }),
      makeMatch({
        id: 5,
        round_number: 2,
        position_in_round: 1,
        entrant_a_id: 10,
        entrant_b_id: 13,
        winner_id: 13,
        source_match_a_id: 1,
        source_match_b_id: 2,
      }),
      makeMatch({
        id: 6,
        round_number: 2,
        position_in_round: 2,
        entrant_a_id: 14,
        entrant_b_id: 17,
        winner_id: 14,
        source_match_a_id: 3,
        source_match_b_id: 4,
      }),
      makeMatch({
        id: 7,
        round_number: 3,
        position_in_round: 1,
        entrant_a_id: 13,
        entrant_b_id: 14,
        winner_id: 13,
        source_match_a_id: 5,
        source_match_b_id: 6,
      }),
    ];

    const layout = computeBracketLayout(rounds, matches, "split");
    assert.equal(layout.columns.length, 5);
    assert.equal(layout.nodes.length, 7);
    assert.equal(layout.connectors.length, 6);

    const qfLeft = layout.nodeByMatchId.get(1)!;
    const sfLeft = layout.nodeByMatchId.get(5)!;
    const finalNode = layout.nodeByMatchId.get(7)!;
    const sfRight = layout.nodeByMatchId.get(6)!;
    const qfRight = layout.nodeByMatchId.get(3)!;

    // Left -> Center -> Right horizontal ordering
    assert.ok(qfLeft.x < sfLeft.x);
    assert.ok(sfLeft.x < finalNode.x);
    assert.ok(finalNode.x < sfRight.x);
    assert.ok(sfRight.x < qfRight.x);

    // Final centered vertically between SF1 and SF2
    assert.equal(finalNode.y, (sfLeft.y + sfRight.y) / 2);
  });
});
