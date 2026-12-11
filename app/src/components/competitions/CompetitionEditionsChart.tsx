import { useRouter } from "expo-router";
import React, { useEffect, useRef, useState } from "react";
import {
  LayoutChangeEvent,
  Platform,
  Pressable,
  StyleSheet,
  Text,
  View,
  useWindowDimensions,
} from "react-native";
import Svg, { Line, Rect, Text as SvgText } from "react-native-svg";

import type { CompetitionEditionHistoryPointOut } from "../../api/types";
import type { CompetitionTheme } from "../../theme/competitionThemes";
import {
  MAX_CONTENT_WIDTH,
  colors,
  radii,
  spacing,
  useResponsive,
} from "../../theme/tokens";
import { Card, SectionHeader } from "../ui";

type ChartMetric = "players" | "matches";

function computeNiceScale(maxValue: number): { niceMax: number; ticks: number[] } {
  const safeMax = Math.max(4, maxValue);
  const rawStep = safeMax / 4;
  const candidates = [1, 2, 5, 10, 15, 20, 25, 30, 40, 50, 75, 100, 150, 200, 250, 500];
  let step = candidates.find((c) => c >= rawStep);
  if (!step) {
    step = Math.ceil(rawStep / 100) * 100;
  }
  const niceMax = step * 4;
  return {
    niceMax,
    ticks: [0, step, step * 2, step * 3, niceMax],
  };
}

export function CompetitionEditionsChart({
  slug,
  editions,
  theme,
}: {
  slug: string;
  editions: CompetitionEditionHistoryPointOut[];
  theme: CompetitionTheme;
}) {
  const router = useRouter();
  const { width: windowWidth } = useWindowDimensions();
  const { isDesktop } = useResponsive();
  const wrapRef = useRef<React.ComponentRef<typeof View> | null>(null);
  const [measuredWidth, setMeasuredWidth] = useState<number | null>(null);
  const [metric, setMetric] = useState<ChartMetric>("players");
  const [selectedIdx, setSelectedIdx] = useState<number>(
    Math.max(0, editions.length - 1)
  );

  const fallbackWidth = isDesktop
    ? Math.max(
        260,
        Math.floor(
          Math.min(windowWidth, MAX_CONTENT_WIDTH) -
            spacing.xl * 2 -
            spacing.md * 2 -
            2
        )
      )
    : Math.max(240, Math.floor(windowWidth - spacing.md * 4 - 2));
  const chartWidth = measuredWidth ?? fallbackWidth;

  useEffect(() => {
    setSelectedIdx(Math.max(0, editions.length - 1));
  }, [editions.length, editions[editions.length - 1]?.year]);

  useEffect(() => {
    if (Platform.OS !== "web") return;
    const node = wrapRef.current as unknown as HTMLElement | null;
    if (!node) return;

    const updateWidth = () => {
      const rectWidth = Math.floor(node.getBoundingClientRect().width);
      if (rectWidth > 140) {
        setMeasuredWidth((prev) => (prev === rectWidth ? prev : rectWidth));
      }
    };

    updateWidth();
    if (typeof ResizeObserver === "undefined") return;
    const observer = new ResizeObserver(() => {
      updateWidth();
    });
    observer.observe(node);
    return () => observer.disconnect();
  }, [editions.length]);

  if (editions.length <= 1) return null;

  const onLayout = (e: LayoutChangeEvent) => {
    const w = Math.floor(e.nativeEvent.layout.width);
    if (w > 140) {
      setMeasuredWidth((prev) => (prev === w ? prev : w));
    }
  };

  const safeIdx = Math.min(selectedIdx, editions.length - 1);
  const selected = editions[safeIdx];

  const values = editions.map((ed) =>
    metric === "players" ? ed.players_count : ed.matches_played
  );
  const maxVal = Math.max(1, ...values);
  const { niceMax, ticks } = computeNiceScale(maxVal);

  const height = 204;
  const padL = 38;
  const padR = 12;
  const padT = 14;
  const padB = 28;
  const plotW = Math.max(100, chartWidth - padL - padR);
  const plotH = height - padT - padB;
  const slotW = plotW / editions.length;
  const barW = Math.max(8, Math.min(44, slotW * 0.56));

  const yForValue = (v: number) => padT + plotH - (v / niceMax) * plotH;

  const maxLabels = Math.max(2, Math.floor(plotW / 40));
  const labelStep = Math.max(1, Math.ceil(editions.length / maxLabels));
  const shouldShowYearLabel = (idx: number) => {
    if (idx === 0 || idx === editions.length - 1) return true;
    if (idx % labelStep !== 0) return false;
    // Avoid colliding with the final year label
    return editions.length - 1 - idx >= Math.max(1, Math.ceil(labelStep * 0.6));
  };

  return (
    <Card style={styles.card}>
      <SectionHeader
        title="Participation & Matches by Edition"
        subtitle={`${editions[0].year}–${editions[editions.length - 1].year} · ${editions.length} editions`}
        right={
          <View style={styles.toggleRow}>
            {(
              [
                ["players", "Players"],
                ["matches", "Matches"],
              ] as const
            ).map(([key, label]) => {
              const active = metric === key;
              return (
                <Pressable
                  key={key}
                  onPress={() => setMetric(key)}
                  style={[
                    styles.toggleChip,
                    active && {
                      backgroundColor: theme.primary,
                      borderColor: theme.primary,
                    },
                  ]}
                >
                  <Text
                    style={[
                      styles.toggleChipText,
                      active && styles.toggleChipTextActive,
                    ]}
                  >
                    {label}
                  </Text>
                </Pressable>
              );
            })}
          </View>
        }
      />

      <View ref={wrapRef} onLayout={onLayout} style={styles.wrap}>
        <View
          style={[
            styles.selectedBar,
            {
              backgroundColor: theme.accentSoft,
              borderColor: `${theme.accent}40`,
            },
          ]}
        >
          <Text style={styles.selectedText}>
            <Text style={styles.selectedYear}>{selected.year}</Text> ·{" "}
            {selected.players_count} player
            {selected.players_count === 1 ? "" : "s"} ·{" "}
            {selected.matches_played} match
            {selected.matches_played === 1 ? "" : "es"} · {selected.draws_count}{" "}
            draw{selected.draws_count === 1 ? "" : "s"}
          </Text>
          <Pressable
            onPress={() =>
              router.push(
                `/competitions/${encodeURIComponent(slug)}/${selected.year}` as never
              )
            }
            hitSlop={6}
          >
            <Text style={[styles.viewEditionLink, { color: theme.badgeText }]}>
              View {selected.year} →
            </Text>
          </Pressable>
        </View>

        <View style={{ position: "relative", width: chartWidth, height }}>
          <Svg width={chartWidth} height={height}>
            {ticks.map((t) => {
              const y = yForValue(t);
              return (
                <React.Fragment key={`tick-${t}`}>
                  <Line
                    x1={padL}
                    y1={y}
                    x2={padL + plotW}
                    y2={y}
                    stroke={colors.border}
                    strokeWidth={1}
                  />
                  <SvgText
                    x={padL - 6}
                    y={y + 4}
                    fontSize={11}
                    fontWeight="600"
                    fill={colors.textMuted}
                    textAnchor="end"
                  >
                    {t}
                  </SvgText>
                </React.Fragment>
              );
            })}

            {editions.map((ed, idx) => {
              const val = values[idx];
              const rawBarH = (val / niceMax) * plotH;
              const barH = val > 0 ? Math.max(3, rawBarH) : 0;
              const x = padL + idx * slotW + (slotW - barW) / 2;
              const y = padT + plotH - barH;
              const isSelected = idx === safeIdx;
              const rx = Math.min(4, barW / 3);
              const showLbl = shouldShowYearLabel(idx);
              const anchor =
                idx === 0 && editions.length > 6
                  ? "start"
                  : idx === editions.length - 1 && editions.length > 6
                  ? "end"
                  : "middle";
              const textX =
                anchor === "start"
                  ? padL + idx * slotW
                  : anchor === "end"
                  ? padL + (idx + 1) * slotW
                  : padL + idx * slotW + slotW / 2;

              return (
                <React.Fragment key={`bar-${ed.year}`}>
                  {barH > 0 ? (
                    <Rect
                      x={x}
                      y={y}
                      width={barW}
                      height={barH}
                      rx={rx}
                      ry={rx}
                      fill={isSelected ? theme.primary : theme.accent}
                      opacity={isSelected ? 1 : 0.45}
                    />
                  ) : null}
                  {showLbl ? (
                    <SvgText
                      x={textX}
                      y={height - 7}
                      fontSize={11}
                      fontWeight={isSelected ? "800" : "600"}
                      fill={isSelected ? colors.text : colors.textMuted}
                      textAnchor={anchor}
                    >
                      {String(ed.year)}
                    </SvgText>
                  ) : null}
                </React.Fragment>
              );
            })}
          </Svg>

          {editions.map((ed, idx) => (
            <Pressable
              key={`hit-${ed.year}`}
              onPress={() => setSelectedIdx(idx)}
              accessibilityLabel={`${ed.year}: ${ed.players_count} players, ${ed.matches_played} matches`}
              style={{
                position: "absolute",
                left: padL + idx * slotW,
                top: padT,
                width: slotW,
                height: plotH + padB,
              }}
            />
          ))}
        </View>
      </View>
    </Card>
  );
}

const styles = StyleSheet.create({
  card: {
    padding: spacing.md,
  },
  wrap: {
    width: "100%",
  },
  toggleRow: {
    flexDirection: "row",
    gap: 6,
  },
  toggleChip: {
    paddingHorizontal: 10,
    paddingVertical: 5,
    borderRadius: radii.pill,
    backgroundColor: colors.surfaceMuted,
    borderWidth: 1,
    borderColor: colors.border,
  },
  toggleChipText: {
    fontSize: 12,
    fontWeight: "700",
    color: colors.textSecondary,
  },
  toggleChipTextActive: {
    color: colors.white,
  },
  selectedBar: {
    flexDirection: "row",
    alignItems: "center",
    justifyContent: "space-between",
    flexWrap: "wrap",
    gap: spacing.xs,
    borderWidth: 1,
    borderRadius: radii.md,
    paddingHorizontal: spacing.md,
    paddingVertical: 7,
    marginBottom: spacing.xs,
  },
  selectedText: {
    fontSize: 13,
    fontWeight: "600",
    color: colors.textSecondary,
    fontVariant: ["tabular-nums"],
  },
  selectedYear: {
    fontWeight: "800",
    color: colors.text,
  },
  viewEditionLink: {
    fontSize: 13,
    fontWeight: "800",
  },
});
