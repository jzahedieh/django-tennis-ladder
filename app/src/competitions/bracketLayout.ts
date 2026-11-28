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

export function clampZoom(scale: number, minScale = 0.35, maxScale = 1.65): number {
  if (!Number.isFinite(scale)) return 1;
  return Math.max(minScale, Math.min(maxScale, scale));
}

export function computeBracketLayout(
  rounds: readonly RoundOut[],
  matches: readonly MatchOut[]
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
  const scale = clampZoom(Math.min(1, rawScale), 0.35, 1.0);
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

export function computeZoomAroundCenterTransform(
  current: ViewportTransform,
  canvasW: number,
  canvasH: number,
  viewW: number,
  viewH: number,
  nextScaleRaw: number
): ViewportTransform {
  const nextScale = clampZoom(nextScaleRaw);
  const s0 = current.scale || 1;
  // Canvas point currently sitting at screen center (viewW / 2, viewH / 2)
  const cx = canvasW / 2 + (viewW / 2 - canvasW / 2 - current.tx) / s0;
  const cy = canvasH / 2 + (viewH / 2 - canvasH / 2 - current.ty) / s0;
  return computeCenterOnPointTransform(
    canvasW,
    canvasH,
    viewW,
    viewH,
    cx,
    cy,
    nextScale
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
