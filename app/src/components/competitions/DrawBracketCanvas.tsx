import { Ionicons } from "@expo/vector-icons";
import React, { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  Animated,
  LayoutChangeEvent,
  Platform,
  Pressable,
  StyleSheet,
  Text,
  View,
} from "react-native";
import {
  GestureDetector,
  usePanGesture,
  usePinchGesture,
  useSimultaneousGestures,
} from "react-native-gesture-handler";
import Svg, { Line, Path } from "react-native-svg";

import type { DrawEntrantOut, MatchOut, RoundOut } from "../../api/types";
import {
  BRACKET_CARD_H,
  BRACKET_CARD_W,
  BRACKET_HEADER_H,
  computeBracketLayout,
  computeCenterOnPointTransform,
  computeFitTransform,
  computeWheelZoomScale,
  computeZoomAroundCenterTransform,
  computeZoomAroundPointTransform,
  findUserDeepestMatch,
} from "../../competitions/bracketLayout";
import {
  type CompetitionTheme,
  formatOutcomePill,
  formatSetScores,
  formatShortDeadline,
} from "../../theme/competitionThemes";
import { cardShadow, colors, radii, spacing, useResponsive } from "../../theme/tokens";

export function DrawBracketCanvas({
  rounds,
  matches,
  entrantsById,
  theme,
  hasHandicap,
  currentLadderPlayerId,
  onSelectMatch,
}: {
  rounds: RoundOut[];
  matches: MatchOut[];
  entrantsById: ReadonlyMap<number, DrawEntrantOut>;
  theme: CompetitionTheme;
  hasHandicap: boolean;
  currentLadderPlayerId?: number | null;
  onSelectMatch: (match: MatchOut) => void;
}) {
  const { isDesktop } = useResponsive();
  const layoutMode = isDesktop ? "split" : "linear";
  const layout = useMemo(
    () => computeBracketLayout(rounds, matches, layoutMode),
    [rounds, matches, layoutMode]
  );

  const userMatchNode = useMemo(
    () =>
      findUserDeepestMatch(layout.nodes, entrantsById, currentLadderPlayerId),
    [layout.nodes, entrantsById, currentLadderPlayerId]
  );

  const [viewSize, setViewSize] = useState<{ w: number; h: number } | null>(null);
  const [zoomPct, setZoomPct] = useState(100);
  const hasAutoFittedRef = useRef(false);
  const shellRef = useRef<React.ComponentRef<typeof View> | null>(null);
  const viewportRef = useRef<React.ComponentRef<typeof View> | null>(null);

  const txAnim = useRef(new Animated.Value(0)).current;
  const tyAnim = useRef(new Animated.Value(0)).current;
  const scaleAnim = useRef(new Animated.Value(1)).current;

  const txRef = useRef(0);
  const tyRef = useRef(0);
  const scaleRef = useRef(1);

  const applyTransform = useCallback(
    (next: { tx: number; ty: number; scale: number }, animate = false) => {
      txRef.current = next.tx;
      tyRef.current = next.ty;
      scaleRef.current = next.scale;
      const nextPct = Math.round(next.scale * 100);
      setZoomPct((prev) => (prev === nextPct ? prev : nextPct));

      if (animate) {
        const useNative = Platform.OS !== "web";
        Animated.parallel([
          Animated.timing(txAnim, {
            toValue: next.tx,
            duration: 220,
            useNativeDriver: useNative,
          }),
          Animated.timing(tyAnim, {
            toValue: next.ty,
            duration: 220,
            useNativeDriver: useNative,
          }),
          Animated.timing(scaleAnim, {
            toValue: next.scale,
            duration: 220,
            useNativeDriver: useNative,
          }),
        ]).start();
      } else {
        txAnim.setValue(next.tx);
        tyAnim.setValue(next.ty);
        scaleAnim.setValue(next.scale);
      }
    },
    [txAnim, tyAnim, scaleAnim]
  );

  // Reset auto-fit flag when switching draws
  useEffect(() => {
    hasAutoFittedRef.current = false;
  }, [layout.canvasWidth, layout.canvasHeight, matches.length]);

  const handleFit = useCallback(
    (animate = true) => {
      if (!viewSize) return;
      const fit = computeFitTransform(
        layout.canvasWidth,
        layout.canvasHeight,
        viewSize.w,
        viewSize.h
      );
      applyTransform(fit, animate);
    },
    [layout.canvasWidth, layout.canvasHeight, viewSize, applyTransform]
  );

  useEffect(() => {
    if (viewSize && viewSize.w > 0 && viewSize.h > 0 && !hasAutoFittedRef.current) {
      hasAutoFittedRef.current = true;
      handleFit(false);
    }
  }, [viewSize, handleFit]);

  const handleLayout = (e: LayoutChangeEvent) => {
    const { width, height } = e.nativeEvent.layout;
    if (width > 40 && height > 40) {
      setViewSize((prev) => {
        if (!prev) return { w: width, h: height };
        if (Math.abs(prev.w - width) > 2 || Math.abs(prev.h - height) > 2) {
          if (Math.abs(prev.w - width) > 40) {
            hasAutoFittedRef.current = false;
          }
          return { w: width, h: height };
        }
        return prev;
      });
    }
  };

  const handleZoomStep = (delta: number) => {
    const vw = viewSize?.w ?? 360;
    const vh = viewSize?.h ?? 460;
    const next = computeZoomAroundCenterTransform(
      { tx: txRef.current, ty: tyRef.current, scale: scaleRef.current },
      layout.canvasWidth,
      layout.canvasHeight,
      vw,
      vh,
      scaleRef.current + delta
    );
    applyTransform(next, true);
  };

  const handleFindMyMatch = () => {
    if (!userMatchNode) return;
    const vw = viewSize?.w ?? 360;
    const vh = viewSize?.h ?? 460;
    const cx = userMatchNode.x + BRACKET_CARD_W / 2;
    const cy = userMatchNode.y + BRACKET_CARD_H / 2;
    const centered = computeCenterOnPointTransform(
      layout.canvasWidth,
      layout.canvasHeight,
      vw,
      vh,
      cx,
      cy,
      Math.max(0.95, scaleRef.current)
    );
    applyTransform(centered, true);
  };

  const panGesture = usePanGesture({
    disableReanimated: true,
    runOnJS: true,
    minDistance: 8,
    onUpdate: (e) => {
      const nextTx = txRef.current + e.changeX;
      const nextTy = tyRef.current + e.changeY;
      txRef.current = nextTx;
      tyRef.current = nextTy;
      txAnim.setValue(nextTx);
      tyAnim.setValue(nextTy);
    },
  });

  const pinchGesture = usePinchGesture({
    disableReanimated: true,
    runOnJS: true,
    onUpdate: (e) => {
      const prevS = scaleRef.current || 1;
      const factor = Number.isFinite(e.scaleChange) ? e.scaleChange : 1;
      const fx = Number.isFinite(e.focalX) ? e.focalX : (viewSize?.w ?? 360) / 2;
      const fy = Number.isFinite(e.focalY) ? e.focalY : (viewSize?.h ?? 460) / 2;

      const next = computeZoomAroundPointTransform(
        { tx: txRef.current, ty: tyRef.current, scale: prevS },
        layout.canvasWidth,
        layout.canvasHeight,
        fx,
        fy,
        prevS * factor
      );

      scaleRef.current = next.scale;
      txRef.current = next.tx;
      tyRef.current = next.ty;

      scaleAnim.setValue(next.scale);
      txAnim.setValue(next.tx);
      tyAnim.setValue(next.ty);
    },
    onDeactivate: () => {
      setZoomPct(Math.round(scaleRef.current * 100));
    },
  });

  const composedGesture = useSimultaneousGestures(panGesture, pinchGesture);

  // Use a capture-phase non-passive wheel listener on web so preventDefault() blocks outer page scrolling
  // and browser ctrl+wheel / trackpad-pinch zoom while zooming the bracket around the cursor.
  useEffect(() => {
    if (Platform.OS !== "web") return;
    const shellEl = shellRef.current as unknown as HTMLElement | null;
    const viewportEl = viewportRef.current as unknown as HTMLElement | null;
    if (!shellEl || !viewportEl || typeof shellEl.addEventListener !== "function") {
      return;
    }

    const prevOverscroll = viewportEl.style.overscrollBehavior;
    viewportEl.style.overscrollBehavior = "contain";

    const handleWheel = (e: WheelEvent) => {
      const targetNode = e.target as Node | null;
      const inViewport = targetNode !== null && viewportEl.contains(targetNode);
      if (!inViewport && !e.ctrlKey) return;

      const hasVerticalDelta = Number.isFinite(e.deltaY) && e.deltaY !== 0;
      if (!hasVerticalDelta && !e.ctrlKey) return;

      e.preventDefault();
      e.stopPropagation();

      if (!hasVerticalDelta) return;

      const rect = viewportEl.getBoundingClientRect();
      const fx = inViewport
        ? Math.max(0, Math.min(rect.width, e.clientX - rect.left))
        : rect.width / 2;
      const fy = inViewport
        ? Math.max(0, Math.min(rect.height, e.clientY - rect.top))
        : rect.height / 2;
      const nextScale = computeWheelZoomScale(
        scaleRef.current,
        e.deltaY,
        e.deltaMode,
        {
          ctrlKey: e.ctrlKey,
          pageHeight: rect.height,
        }
      );
      const next = computeZoomAroundPointTransform(
        { tx: txRef.current, ty: tyRef.current, scale: scaleRef.current },
        layout.canvasWidth,
        layout.canvasHeight,
        fx,
        fy,
        nextScale
      );
      if (
        next.scale === scaleRef.current &&
        next.tx === txRef.current &&
        next.ty === tyRef.current
      ) {
        return;
      }
      applyTransform(next, false);
    };

    const preventGesture = (e: Event) => {
      e.preventDefault();
    };

    shellEl.addEventListener("wheel", handleWheel, { passive: false, capture: true });
    shellEl.addEventListener("gesturestart", preventGesture, { passive: false });
    shellEl.addEventListener("gesturechange", preventGesture, { passive: false });
    return () => {
      viewportEl.style.overscrollBehavior = prevOverscroll;
      shellEl.removeEventListener("wheel", handleWheel, { capture: true });
      shellEl.removeEventListener("gesturestart", preventGesture);
      shellEl.removeEventListener("gesturechange", preventGesture);
    };
  }, [layout.canvasWidth, layout.canvasHeight, applyTransform]);

  const entrantInvolvesUser = (entrant: DrawEntrantOut | undefined): boolean => {
    if (!entrant || !currentLadderPlayerId) return false;
    return entrant.members.some((m) => m.ladder_player_id === currentLadderPlayerId);
  };

  return (
    <View ref={shellRef} style={styles.shell}>
      {/* Compact Toolbar */}
      <View style={styles.toolbar}>
        <View style={styles.zoomControls}>
          <Pressable
            onPress={() => handleZoomStep(-0.18)}
            style={styles.toolBtn}
            accessibilityLabel="Zoom out"
          >
            <Text style={styles.toolBtnText}>−</Text>
          </Pressable>
          <Pressable
            onPress={() => handleFit(true)}
            style={[styles.toolBtn, styles.fitBtn]}
            accessibilityLabel="Fit bracket to screen"
          >
            <Text style={styles.toolBtnText}>Fit</Text>
          </Pressable>
          <Pressable
            onPress={() => handleZoomStep(0.18)}
            style={styles.toolBtn}
            accessibilityLabel="Zoom in"
          >
            <Text style={styles.toolBtnText}>+</Text>
          </Pressable>
          <Text style={styles.zoomPctText}>{zoomPct}%</Text>
        </View>

        {userMatchNode ? (
          <Pressable
            onPress={handleFindMyMatch}
            style={[styles.findMeBtn, { backgroundColor: theme.accent }]}
          >
            <Ionicons name="locate-outline" size={14} color={colors.white} />
            <Text style={styles.findMeText}>Find My Match</Text>
          </Pressable>
        ) : (
          <Text style={styles.panHint}>
            {Platform.OS === "web" && isDesktop
              ? "Drag to pan · Scroll to zoom · Tap match"
              : "Drag or pinch · Tap match"}
          </Text>
        )}
      </View>

      {/* Interactive Pan/Pinch Canvas */}
      <GestureDetector gesture={composedGesture}>
        <View ref={viewportRef} onLayout={handleLayout} style={styles.viewport}>
          <Animated.View
            style={{
              width: layout.canvasWidth,
              height: layout.canvasHeight,
              position: "relative",
              transform: [
                { translateX: txAnim },
                { translateY: tyAnim },
                { scale: scaleAnim },
              ],
            }}
          >
            {/* Round Dividers & Orthogonal SVG Connectors */}
            <Svg
              width={layout.canvasWidth}
              height={layout.canvasHeight}
              style={StyleSheet.absoluteFill}
              pointerEvents="none"
            >
              {layout.columns.slice(0, -1).map((col, idx) => {
                const nextCol = layout.columns[idx + 1];
                const dividerX =
                  col.x + BRACKET_CARD_W + (nextCol.x - (col.x + BRACKET_CARD_W)) / 2;
                return (
                  <Line
                    key={`div-${col.x}-${nextCol.x}`}
                    x1={dividerX}
                    y1={8}
                    x2={dividerX}
                    y2={layout.canvasHeight - 8}
                    stroke="#CBD5E1"
                    strokeWidth={1}
                    strokeDasharray="4, 4"
                    strokeOpacity={0.85}
                  />
                );
              })}
              {layout.connectors.map((c) => (
                <Path
                  key={c.id}
                  d={c.path}
                  fill="none"
                  stroke={c.isWinnerPath ? theme.winGreen : "#CBD5E1"}
                  strokeWidth={c.isWinnerPath ? 2.5 : 1.75}
                />
              ))}
            </Svg>

            {/* Round Column Headers */}
            {layout.columns.map((col) => {
              const dl = formatShortDeadline(col.deadlineDate);
              return (
                <View
                  key={`${col.roundNumber}-${col.x}`}
                  style={[
                    styles.colHeader,
                    { left: col.x, width: BRACKET_CARD_W, height: BRACKET_HEADER_H },
                  ]}
                >
                  <Text style={styles.colHeaderTitle} numberOfLines={1}>
                    {col.name}
                  </Text>
                  {dl ? (
                    <Text style={styles.colHeaderSub} numberOfLines={1}>
                      by {dl}
                    </Text>
                  ) : null}
                </View>
              );
            })}

            {/* Match Nodes */}
            {layout.nodes.map((node) => {
              const m = node.match;
              const entA = m.entrant_a_id ? entrantsById.get(m.entrant_a_id) : undefined;
              const entB = m.entrant_b_id ? entrantsById.get(m.entrant_b_id) : undefined;
              const aWon = Boolean(m.winner_id && m.entrant_a_id === m.winner_id);
              const bWon = Boolean(m.winner_id && m.entrant_b_id === m.winner_id);
              const involvesMe =
                entrantInvolvesUser(entA) || entrantInvolvesUser(entB);
              const scoreText = formatSetScores(m.sets) || m.raw_score || "";
              const pill = formatOutcomePill(m.outcome_type);
              const footerLabel = scoreText || (pill ? pill.label : "");

              return (
                <Pressable
                  key={m.id}
                  onPress={() => onSelectMatch(m)}
                  style={({ pressed }) => [
                    styles.nodeCard,
                    {
                      left: node.x,
                      top: node.y,
                      width: BRACKET_CARD_W,
                      height: BRACKET_CARD_H,
                    },
                    involvesMe && {
                      borderColor: theme.accent,
                      borderWidth: 2,
                    },
                    pressed && { opacity: 0.85 },
                  ]}
                >
                  {[
                    { side: "a", ent: entA, isWin: aWon },
                    { side: "b", ent: entB, isWin: bWon },
                  ].map(({ side, ent, isWin }) => (
                    <View key={side} style={styles.nodeRow}>
                      <View style={styles.nodeNameWrap}>
                        {ent?.seed ? (
                          <Text style={styles.nodeSeed}>[{ent.seed}]</Text>
                        ) : null}
                        <Text
                          style={[
                            styles.nodeName,
                            isWin && styles.nodeNameWin,
                            !ent && styles.nodeNameTbd,
                          ]}
                          numberOfLines={1}
                        >
                          {ent ? ent.display_label : "TBD"}
                        </Text>
                      </View>
                      {hasHandicap && ent?.effective_grade ? (
                        <View
                          style={[
                            styles.nodeGrade,
                            { backgroundColor: theme.accentSoft },
                          ]}
                        >
                          <Text
                            style={[
                              styles.nodeGradeText,
                              { color: theme.badgeText },
                            ]}
                          >
                            {ent.effective_grade}
                          </Text>
                        </View>
                      ) : isWin ? (
                        <View
                          style={[
                            styles.nodeWinDot,
                            { backgroundColor: theme.winGreen },
                          ]}
                        />
                      ) : null}
                    </View>
                  ))}

                  <View
                    style={[
                      styles.nodeFooter,
                      !footerLabel && styles.nodeFooterEmpty,
                    ]}
                  >
                    <Text
                      style={[
                        styles.nodeScore,
                        !scoreText && styles.nodeScoreMuted,
                      ]}
                      numberOfLines={1}
                    >
                      {footerLabel || " "}
                    </Text>
                    {pill && scoreText ? (
                      <Text style={styles.nodePillMini}>{pill.label}</Text>
                    ) : null}
                  </View>
                </Pressable>
              );
            })}
          </Animated.View>
        </View>
      </GestureDetector>
    </View>
  );
}

const styles = StyleSheet.create({
  shell: {
    backgroundColor: colors.surface,
    borderRadius: radii.lg,
    borderWidth: 1,
    borderColor: colors.border,
    overflow: "hidden",
    ...cardShadow,
  },
  toolbar: {
    flexDirection: "row",
    alignItems: "center",
    justifyContent: "space-between",
    paddingHorizontal: spacing.md,
    paddingVertical: spacing.sm,
    backgroundColor: colors.bg,
    borderBottomWidth: 1,
    borderBottomColor: colors.border,
    gap: spacing.sm,
  },
  zoomControls: {
    flexDirection: "row",
    alignItems: "center",
    gap: 6,
  },
  toolBtn: {
    minWidth: 30,
    height: 30,
    borderRadius: radii.sm,
    backgroundColor: colors.surface,
    borderWidth: 1,
    borderColor: colors.borderStrong,
    alignItems: "center",
    justifyContent: "center",
    paddingHorizontal: 6,
  },
  fitBtn: {
    paddingHorizontal: 10,
  },
  toolBtnText: {
    fontSize: 13,
    fontWeight: "800",
    color: colors.text,
  },
  zoomPctText: {
    fontSize: 12,
    fontWeight: "700",
    color: colors.textMuted,
    marginLeft: 2,
    fontVariant: ["tabular-nums"],
  },
  findMeBtn: {
    flexDirection: "row",
    alignItems: "center",
    gap: 5,
    paddingHorizontal: 10,
    paddingVertical: 6,
    borderRadius: radii.md,
  },
  findMeText: {
    fontSize: 12,
    fontWeight: "800",
    color: colors.white,
  },
  panHint: {
    fontSize: 11,
    fontWeight: "600",
    color: colors.textMuted,
  },
  viewport: {
    height: 460,
    backgroundColor: "#F8FAFC",
    overflow: "hidden",
    position: "relative",
  },
  colHeader: {
    position: "absolute",
    top: 8,
    alignItems: "center",
    justifyContent: "center",
    paddingHorizontal: 4,
  },
  colHeaderTitle: {
    fontSize: 12,
    fontWeight: "800",
    color: colors.text,
    textAlign: "center",
  },
  colHeaderSub: {
    fontSize: 10,
    fontWeight: "600",
    color: colors.textMuted,
    textAlign: "center",
  },
  nodeCard: {
    position: "absolute",
    backgroundColor: colors.surface,
    borderRadius: radii.md,
    borderWidth: 1,
    borderColor: colors.borderStrong,
    paddingHorizontal: 9,
    paddingVertical: 6,
    justifyContent: "space-between",
    ...cardShadow,
  },
  nodeRow: {
    flexDirection: "row",
    alignItems: "center",
    justifyContent: "space-between",
    gap: 4,
  },
  nodeNameWrap: {
    flex: 1,
    flexDirection: "row",
    alignItems: "center",
    gap: 3,
    minWidth: 0,
  },
  nodeSeed: {
    fontSize: 10,
    fontWeight: "800",
    color: colors.incompleteText,
  },
  nodeName: {
    fontSize: 12,
    fontWeight: "500",
    color: colors.textSecondary,
    flexShrink: 1,
  },
  nodeNameWin: {
    fontWeight: "800",
    color: colors.text,
  },
  nodeNameTbd: {
    fontStyle: "italic",
    color: colors.textMuted,
  },
  nodeGrade: {
    paddingHorizontal: 5,
    paddingVertical: 1,
    borderRadius: 4,
    minWidth: 20,
    alignItems: "center",
  },
  nodeGradeText: {
    fontSize: 10,
    fontWeight: "800",
  },
  nodeWinDot: {
    width: 6,
    height: 6,
    borderRadius: radii.pill,
  },
  nodeFooter: {
    flexDirection: "row",
    alignItems: "center",
    justifyContent: "space-between",
    borderTopWidth: 1,
    borderTopColor: colors.surfaceMuted,
    paddingTop: 3,
    gap: 4,
  },
  nodeFooterEmpty: {
    borderTopColor: "transparent",
  },
  nodeScore: {
    fontSize: 11,
    fontWeight: "700",
    color: "#166534",
    fontVariant: ["tabular-nums"],
    flex: 1,
  },
  nodeScoreMuted: {
    color: colors.textMuted,
    fontWeight: "500",
  },
  nodePillMini: {
    fontSize: 9,
    fontWeight: "800",
    color: colors.incompleteText,
    backgroundColor: colors.incompleteBg,
    paddingHorizontal: 4,
    paddingVertical: 1,
    borderRadius: 4,
  },
});
