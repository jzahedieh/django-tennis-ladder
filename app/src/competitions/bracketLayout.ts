import type { DrawEntrantOut, MatchOut, RoundOut } from "../api/types";

export const BRACKET_CARD_W = 204;
export const BRACKET_CARD_H = 84;
export const BRACKET_COL_GAP = 42;
export const BRACKET_BASE_ROW_H = 104;
export const BRACKET_HEADER_H = 38;
export const BRACKET_PAD = 16;
export const BRACKET_MIN_GAP = 14;

export interface BracketColumnHeader {
  roundNumber: number;
  name: string;
  deadlineDate: string | null;
  x: number;
}

export interface BracketNode {
  match: MatchOut;
  roundIndex: number;
  roundNumber: number;
  x: number;
  y: number;
}

export interface BracketConnector {
  id: string;
  path: string;
  isWinnerPath: boolean;
  fromMatchId: number;
  toMatchId: number;
}

export interface BracketLayout {
  columns: BracketColumnHeader[];
  nodes: BracketNode[];
  nodeByMatchId: Map<number, BracketNode>;
  connectors: BracketConnector[];
  canvasWidth: number;
  canvasHeight: number;
}

export interface ViewportTransform {
  tx: number;
  ty: number;
  scale: number;
}

export function clampZoom(scale: number, minScale = 0.2, maxScale = 1.65): number {
  if (!Number.isFinite(scale)) return 1;
  return Math.max(minScale, Math.min(maxScale, scale));
}

export type BracketLayoutMode = "linear" | "split";

export function computeBracketLayout(
  rounds: readonly RoundOut[],
  matches: readonly MatchOut[],
  mode: BracketLayoutMode = "linear"
): BracketLayout {
  const roundMetaByNum = new Map<number, RoundOut>();
  for (const r of rounds) {
    roundMetaByNum.set(r.round_number, r);
  }
  for (const m of matches) {
    if (!roundMetaByNum.has(m.round_number)) {
      roundMetaByNum.set(m.round_number, {
        id: m.round_id,
        round_number: m.round_number,
        name: `Round ${m.round_number}`,
        deadline_date: null,
      });
    }
  }

  const sortedRounds = Array.from(roundMetaByNum.values()).sort(
    (a, b) => a.round_number - b.round_number
  );

  const matchesByRound = new Map<number, MatchOut[]>();
  for (const m of matches) {
    const bucket = matchesByRound.get(m.round_number);
    if (bucket) {
      bucket.push(m);
    } else {
      matchesByRound.set(m.round_number, [m]);
    }
  }
  for (const bucket of matchesByRound.values()) {
    bucket.sort((a, b) => a.position_in_round - b.position_in_round || a.id - b.id);
  }

  if (mode === "split" && sortedRounds.length >= 2) {
    const finalRound = sortedRounds[sortedRounds.length - 1];
    const finalMatches = matchesByRound.get(finalRound.round_number) ?? [];
    if (finalMatches.length === 1) {
      return computeSplitBracketLayout(sortedRounds, matchesByRound, finalMatches[0]);
    }
  }

  const columns: BracketColumnHeader[] = [];
  const allNodes: BracketNode[] = [];
  const nodeByMatchId = new Map<number, BracketNode>();
  const nodesByRoundIndex: BracketNode[][] = [];
  const feedersByTargetId = new Map<
    number,
    { srcA: BracketNode | undefined; srcB: BracketNode | undefined }
  >();

  sortedRounds.forEach((rnd, rIdx) => {
    const colX = BRACKET_PAD + rIdx * (BRACKET_CARD_W + BRACKET_COL_GAP);
    columns.push({
      roundNumber: rnd.round_number,
      name: rnd.name,
      deadlineDate: rnd.deadline_date ?? null,
      x: colX,
    });

    const roundMatches = matchesByRound.get(rnd.round_number) ?? [];
    const prevNodes = rIdx > 0 ? nodesByRoundIndex[rIdx - 1] ?? [] : [];
    const provisional: BracketNode[] = [];

    roundMatches.forEach((m, idx) => {
      let srcA: BracketNode | undefined;
      let srcB: BracketNode | undefined;
      let desiredY: number;

      if (rIdx === 0) {
        const step = BRACKET_BASE_ROW_H;
        desiredY = BRACKET_HEADER_H + BRACKET_PAD + idx * step + (step - BRACKET_CARD_H) / 2;
      } else {
        const hasExplicitSources =
          m.source_match_a_id !== null && m.source_match_a_id !== undefined
            ? true
            : m.source_match_b_id !== null && m.source_match_b_id !== undefined;

        if (hasExplicitSources) {
          if (m.source_match_a_id !== null && m.source_match_a_id !== undefined) {
            srcA = nodeByMatchId.get(m.source_match_a_id);
          }
          if (m.source_match_b_id !== null && m.source_match_b_id !== undefined) {
            srcB = nodeByMatchId.get(m.source_match_b_id);
          }
        } else if (prevNodes.length > 0) {
          // Graceful fallback to positional feeding when source_match_* pointers are missing
          srcA = prevNodes[idx * 2];
          srcB = prevNodes[idx * 2 + 1];
        }

        feedersByTargetId.set(m.id, { srcA, srcB });

        if (srcA && srcB) {
          desiredY = (srcA.y + srcB.y) / 2;
        } else if (srcA) {
          desiredY = srcA.y;
        } else if (srcB) {
          desiredY = srcB.y;
        } else {
          const step = BRACKET_BASE_ROW_H * Math.pow(2, rIdx);
          desiredY =
            BRACKET_HEADER_H + BRACKET_PAD + idx * step + (step - BRACKET_CARD_H) / 2;
        }
      }

      provisional.push({
        match: m,
        roundIndex: rIdx,
        roundNumber: rnd.round_number,
        x: colX,
        y: desiredY,
      });
    });

    // Prevent vertical overlap in draws with withdrawals / irregular feeder counts
    provisional.sort(
      (a, b) =>
        a.y - b.y ||
        a.match.position_in_round - b.match.position_in_round ||
        a.match.id - b.match.id
    );
    let minAllowedY = BRACKET_HEADER_H + BRACKET_PAD;
    for (const node of provisional) {
      if (node.y < minAllowedY) {
        node.y = minAllowedY;
      }
      minAllowedY = node.y + BRACKET_CARD_H + BRACKET_MIN_GAP;
      nodeByMatchId.set(node.match.id, node);
      allNodes.push(node);
    }

    nodesByRoundIndex.push(provisional);
  });

  const connectors: BracketConnector[] = [];
  for (const node of allNodes) {
    if (node.roundIndex === 0) continue;
    const feeders = feedersByTargetId.get(node.match.id);
    if (!feeders) continue;

    for (const [slotKey, src] of [
      ["a", feeders.srcA],
      ["b", feeders.srcB],
    ] as const) {
      if (!src) continue;
      const sx = src.x + BRACKET_CARD_W;
      const sy = src.y + BRACKET_CARD_H / 2;
      const tx = node.x;
      const ty = node.y + BRACKET_CARD_H / 2;
      const midX = sx + (tx - sx) / 2;
      const path = `M ${sx} ${sy} H ${midX} V ${ty} H ${tx}`;

      const srcWinner = src.match.winner_id ?? null;
      const targetWinner = node.match.winner_id ?? null;
      const isWinnerPath =
        srcWinner !== null &&
        (targetWinner !== null
          ? srcWinner === targetWinner
          : node.match.entrant_a_id === srcWinner ||
            node.match.entrant_b_id === srcWinner ||
            (node.match.entrant_a_id == null && node.match.entrant_b_id == null));

      connectors.push({
        id: `${src.match.id}->${node.match.id}:${slotKey}`,
        path,
        isWinnerPath,
        fromMatchId: src.match.id,
        toMatchId: node.match.id,
      });
    }
  }

  const maxRight =
    allNodes.length > 0
      ? Math.max(...allNodes.map((n) => n.x + BRACKET_CARD_W))
      : columns.length > 0
      ? columns[columns.length - 1].x + BRACKET_CARD_W
      : BRACKET_CARD_W;
  const maxBottom =
    allNodes.length > 0
      ? Math.max(...allNodes.map((n) => n.y + BRACKET_CARD_H))
      : BRACKET_HEADER_H + BRACKET_CARD_H;

  return {
    columns,
    nodes: allNodes,
    nodeByMatchId,
    connectors,
    canvasWidth: Math.max(320, maxRight + BRACKET_PAD),
    canvasHeight: Math.max(240, maxBottom + BRACKET_PAD),
  };
}

function computeSplitBracketLayout(
  sortedRounds: readonly RoundOut[],
  matchesByRound: ReadonlyMap<number, MatchOut[]>,
  finalMatch: MatchOut
): BracketLayout {
  const numRounds = sortedRounds.length;
  const finalRoundIdx = numRounds - 1;
  const matchById = new Map<number, MatchOut>();
  for (const bucket of matchesByRound.values()) {
    for (const m of bucket) {
      matchById.set(m.id, m);
    }
  }

  const collectFeederSubtree = (rootId: number | null | undefined, out: Set<number>) => {
    if (rootId === null || rootId === undefined || out.has(rootId)) return;
    out.add(rootId);
    const m = matchById.get(rootId);
    if (!m) return;
    collectFeederSubtree(m.source_match_a_id, out);
    collectFeederSubtree(m.source_match_b_id, out);
  };

  const leftMatchIds = new Set<number>();
  const rightMatchIds = new Set<number>();
  collectFeederSubtree(finalMatch.source_match_a_id, leftMatchIds);
  collectFeederSubtree(finalMatch.source_match_b_id, rightMatchIds);

  const columns: BracketColumnHeader[] = [];
  const allNodes: BracketNode[] = [];
  const nodeByMatchId = new Map<number, BracketNode>();
  const feedersByTargetId = new Map<
    number,
    { srcA: BracketNode | undefined; srcB: BracketNode | undefined; side: "left" | "right" | "center" }
  >();

  const colXAt = (colIdx: number) =>
    BRACKET_PAD + colIdx * (BRACKET_CARD_W + BRACKET_COL_GAP);

  const layoutHalf = (side: "left" | "right") => {
    const nodesByRoundIndex: BracketNode[][] = [];
    for (let rIdx = 0; rIdx < finalRoundIdx; rIdx++) {
      const rnd = sortedRounds[rIdx];
      const colIdx = side === "left" ? rIdx : 2 * finalRoundIdx - rIdx;
      const colX = colXAt(colIdx);
      columns.push({
        roundNumber: rnd.round_number,
        name: rnd.name,
        deadlineDate: rnd.deadline_date ?? null,
        x: colX,
      });

      const roundMatches = matchesByRound.get(rnd.round_number) ?? [];
      const halfCount = Math.ceil(roundMatches.length / 2);
      const halfMatches = roundMatches.filter((m, idx) => {
        if (leftMatchIds.has(m.id)) return side === "left";
        if (rightMatchIds.has(m.id)) return side === "right";
        return side === "left" ? idx < halfCount : idx >= halfCount;
      });

      const prevNodes = rIdx > 0 ? nodesByRoundIndex[rIdx - 1] ?? [] : [];
      const provisional: BracketNode[] = [];

      halfMatches.forEach((m, idx) => {
        let srcA: BracketNode | undefined;
        let srcB: BracketNode | undefined;
        let desiredY: number;

        if (rIdx === 0) {
          const step = BRACKET_BASE_ROW_H;
          desiredY =
            BRACKET_HEADER_H + BRACKET_PAD + idx * step + (step - BRACKET_CARD_H) / 2;
        } else {
          const hasExplicitSources =
            (m.source_match_a_id !== null && m.source_match_a_id !== undefined) ||
            (m.source_match_b_id !== null && m.source_match_b_id !== undefined);

          if (hasExplicitSources) {
            if (m.source_match_a_id !== null && m.source_match_a_id !== undefined) {
              srcA = nodeByMatchId.get(m.source_match_a_id);
            }
            if (m.source_match_b_id !== null && m.source_match_b_id !== undefined) {
              srcB = nodeByMatchId.get(m.source_match_b_id);
            }
          } else if (prevNodes.length > 0) {
            srcA = prevNodes[idx * 2];
            srcB = prevNodes[idx * 2 + 1];
          }

          feedersByTargetId.set(m.id, { srcA, srcB, side });

          if (srcA && srcB) {
            desiredY = (srcA.y + srcB.y) / 2;
          } else if (srcA) {
            desiredY = srcA.y;
          } else if (srcB) {
            desiredY = srcB.y;
          } else {
            const step = BRACKET_BASE_ROW_H * Math.pow(2, rIdx);
            desiredY =
              BRACKET_HEADER_H + BRACKET_PAD + idx * step + (step - BRACKET_CARD_H) / 2;
          }
        }

        provisional.push({
          match: m,
          roundIndex: rIdx,
          roundNumber: rnd.round_number,
          x: colX,
          y: desiredY,
        });
      });

      provisional.sort(
        (a, b) =>
          a.y - b.y ||
          a.match.position_in_round - b.match.position_in_round ||
          a.match.id - b.match.id
      );
      let minAllowedY = BRACKET_HEADER_H + BRACKET_PAD;
      for (const node of provisional) {
        if (node.y < minAllowedY) {
          node.y = minAllowedY;
        }
        minAllowedY = node.y + BRACKET_CARD_H + BRACKET_MIN_GAP;
        nodeByMatchId.set(node.match.id, node);
        allNodes.push(node);
      }

      nodesByRoundIndex.push(provisional);
    }
    return nodesByRoundIndex;
  };

  const leftByRound = layoutHalf("left");
  const rightByRound = layoutHalf("right");

  // Center Final column
  const finalRound = sortedRounds[finalRoundIdx];
  const centerColX = colXAt(finalRoundIdx);
  columns.push({
    roundNumber: finalRound.round_number,
    name: finalRound.name,
    deadlineDate: finalRound.deadline_date ?? null,
    x: centerColX,
  });

  const leftSF =
    finalMatch.source_match_a_id != null
      ? nodeByMatchId.get(finalMatch.source_match_a_id)
      : leftByRound[finalRoundIdx - 1]?.[0];
  const rightSF =
    finalMatch.source_match_b_id != null
      ? nodeByMatchId.get(finalMatch.source_match_b_id)
      : rightByRound[finalRoundIdx - 1]?.[0];

  feedersByTargetId.set(finalMatch.id, { srcA: leftSF, srcB: rightSF, side: "center" });

  let finalY = BRACKET_HEADER_H + BRACKET_PAD;
  if (leftSF && rightSF) {
    finalY = (leftSF.y + rightSF.y) / 2;
  } else if (leftSF) {
    finalY = leftSF.y;
  } else if (rightSF) {
    finalY = rightSF.y;
  }

  const finalNode: BracketNode = {
    match: finalMatch,
    roundIndex: finalRoundIdx,
    roundNumber: finalRound.round_number,
    x: centerColX,
    y: finalY,
  };
  nodeByMatchId.set(finalNode.match.id, finalNode);
  allNodes.push(finalNode);

  columns.sort((a, b) => a.x - b.x);

  const connectors: BracketConnector[] = [];
  for (const node of allNodes) {
    if (node.roundIndex === 0) continue;
    const feeders = feedersByTargetId.get(node.match.id);
    if (!feeders) continue;

    for (const [slotKey, src] of [
      ["a", feeders.srcA],
      ["b", feeders.srcB],
    ] as const) {
      if (!src) continue;
      const srcIsRightHalf = src.x > node.x;
      const sx = srcIsRightHalf ? src.x : src.x + BRACKET_CARD_W;
      const sy = src.y + BRACKET_CARD_H / 2;
      const tx = srcIsRightHalf ? node.x + BRACKET_CARD_W : node.x;
      const ty = node.y + BRACKET_CARD_H / 2;
      const midX = sx + (tx - sx) / 2;
      const path = `M ${sx} ${sy} H ${midX} V ${ty} H ${tx}`;

      const srcWinner = src.match.winner_id ?? null;
      const targetWinner = node.match.winner_id ?? null;
      const isWinnerPath =
        srcWinner !== null &&
        (targetWinner !== null
          ? srcWinner === targetWinner
          : node.match.entrant_a_id === srcWinner ||
            node.match.entrant_b_id === srcWinner ||
            (node.match.entrant_a_id == null && node.match.entrant_b_id == null));

      connectors.push({
        id: `${src.match.id}->${node.match.id}:${slotKey}`,
        path,
        isWinnerPath,
        fromMatchId: src.match.id,
        toMatchId: node.match.id,
      });
    }
  }

  const maxRight =
    allNodes.length > 0
      ? Math.max(...allNodes.map((n) => n.x + BRACKET_CARD_W))
      : columns.length > 0
      ? columns[columns.length - 1].x + BRACKET_CARD_W
      : BRACKET_CARD_W;
  const maxBottom =
    allNodes.length > 0
      ? Math.max(...allNodes.map((n) => n.y + BRACKET_CARD_H))
      : BRACKET_HEADER_H + BRACKET_CARD_H;

  return {
    columns,
    nodes: allNodes,
    nodeByMatchId,
    connectors,
    canvasWidth: Math.max(320, maxRight + BRACKET_PAD),
    canvasHeight: Math.max(240, maxBottom + BRACKET_PAD),
  };
}

/**
 * Center-origin viewport transform matching RN transform order:
 * [{ translateX: tx }, { translateY: ty }, { scale }]
 *
 * A canvas point (cx, cy) maps to screen point:
 *   screenX = tx + canvasW / 2 + (cx - canvasW / 2) * scale
 *   screenY = ty + canvasH / 2 + (cy - canvasH / 2) * scale
 */
export function computeCenterOnPointTransform(
  canvasW: number,
  canvasH: number,
  viewW: number,
  viewH: number,
  cx: number,
  cy: number,
  scale: number
): ViewportTransform {
  const s = clampZoom(scale);
  return {
    tx: viewW / 2 - canvasW / 2 - (cx - canvasW / 2) * s,
    ty: viewH / 2 - canvasH / 2 - (cy - canvasH / 2) * s,
    scale: s,
  };
}

export function computeFitTransform(
  canvasW: number,
  canvasH: number,
  viewW: number,
  viewH: number
): ViewportTransform {
  if (canvasW <= 0 || canvasH <= 0 || viewW <= 0 || viewH <= 0) {
    return { tx: 0, ty: 0, scale: 1 };
  }
  const rawScale = Math.min((viewW - 24) / canvasW, (viewH - 24) / canvasH);
  const scale = clampZoom(Math.min(1, rawScale), 0.2, 1.0);
  return computeCenterOnPointTransform(
    canvasW,
    canvasH,
    viewW,
    viewH,
    canvasW / 2,
    canvasH / 2,
    scale
  );
}

/**
 * Computes a new viewport transform with `nextScaleRaw` while keeping the canvas
 * point under `(focalX, focalY)` anchored at the same viewport coordinates.
 */
export function computeZoomAroundPointTransform(
  current: ViewportTransform,
  canvasW: number,
  canvasH: number,
  focalX: number,
  focalY: number,
  nextScaleRaw: number
): ViewportTransform {
  const nextScale = clampZoom(nextScaleRaw);
  const s0 = current.scale || 1;
  if (Math.abs(nextScale - s0) < 1e-9) {
    return { tx: current.tx, ty: current.ty, scale: nextScale };
  }
  const cx = canvasW / 2 + (focalX - canvasW / 2 - current.tx) / s0;
  const cy = canvasH / 2 + (focalY - canvasH / 2 - current.ty) / s0;
  return {
    tx: focalX - canvasW / 2 - (cx - canvasW / 2) * nextScale,
    ty: focalY - canvasH / 2 - (cy - canvasH / 2) * nextScale,
    scale: nextScale,
  };
}

/**
 * Normalizes a DOM wheel event delta into a clamped multiplicative zoom scale.
 */
export function computeWheelZoomScale(
  currentScale: number,
  deltaY: number,
  deltaMode = 0,
  options?: { ctrlKey?: boolean; pageHeight?: number }
): number {
  const baseScale =
    Number.isFinite(currentScale) && currentScale > 0 ? currentScale : 1;
  if (!Number.isFinite(deltaY) || deltaY === 0) {
    return clampZoom(baseScale);
  }
  const pageH =
    options?.pageHeight && options.pageHeight > 0 ? options.pageHeight : 460;
  let deltaPx = deltaY;
  if (deltaMode === 1) {
    // DOM_DELTA_LINE (e.g. Firefox mouse wheel, typically ~3 lines per notch)
    deltaPx = deltaY * 32;
  } else if (deltaMode === 2) {
    // DOM_DELTA_PAGE
    deltaPx = deltaY * pageH;
  }
  const sensitivity = options?.ctrlKey ? 0.01 : 0.0012;
  const exponent = Math.max(-0.28, Math.min(0.28, -deltaPx * sensitivity));
  return clampZoom(baseScale * Math.exp(exponent));
}

export function computeZoomAroundCenterTransform(
  current: ViewportTransform,
  canvasW: number,
  canvasH: number,
  viewW: number,
  viewH: number,
  nextScaleRaw: number
): ViewportTransform {
  return computeZoomAroundPointTransform(
    current,
    canvasW,
    canvasH,
    viewW / 2,
    viewH / 2,
    nextScaleRaw
  );
}

export function findUserDeepestMatch(
  nodes: readonly BracketNode[],
  entrantsById: ReadonlyMap<number, DrawEntrantOut>,
  ladderPlayerId: number | null | undefined
): BracketNode | null {
  if (!ladderPlayerId) return null;
  const entrantHasPlayer = (entrantId: number | null | undefined): boolean => {
    if (!entrantId) return false;
    const ent = entrantsById.get(entrantId);
    if (!ent) return false;
    return ent.members.some((mem) => mem.ladder_player_id === ladderPlayerId);
  };

  const sorted = [...nodes].sort(
    (a, b) =>
      b.roundNumber - a.roundNumber ||
      a.match.position_in_round - b.match.position_in_round
  );
  for (const node of sorted) {
    if (
      entrantHasPlayer(node.match.entrant_a_id) ||
      entrantHasPlayer(node.match.entrant_b_id)
    ) {
      return node;
    }
  }
  return null;
}
