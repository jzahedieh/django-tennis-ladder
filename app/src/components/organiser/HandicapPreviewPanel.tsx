import { Ionicons } from "@expo/vector-icons";
import React, { useEffect, useMemo, useState } from "react";
import {
  Modal,
  Pressable,
  ScrollView,
  StyleSheet,
  Text,
  TextInput,
  View,
} from "react-native";

import type {
  FormulaPointsRow,
  HandicapRuleSetDetailOut,
  OrganiserRatingRowOut,
} from "../../api/types";
import {
  BROOKSIDE_THEME,
  formatHandicapPoints,
  formatHandicapTableLabel,
} from "../../theme/competitionThemes";
import { colors, radii, spacing } from "../../theme/tokens";
import { Badge, Card, EmptyState } from "../ui";

const DEFAULT_GRADE_SCALE = [
  "A*",
  "A",
  "B",
  "C",
  "D",
  "E",
  "F",
  "G",
  "H",
  "J",
  "K",
  "L",
  "M",
];

type PreviewCategory =
  | "mens_singles"
  | "womens_singles"
  | "mens_doubles"
  | "womens_doubles"
  | "mixed_doubles";

const PREVIEW_CATEGORIES: readonly {
  id: PreviewCategory;
  label: string;
  ratingCat: "men" | "women" | "mixed";
  tableType: "table_1" | "table_2";
  isDoubles: boolean;
  needsTwoPerSide: boolean;
}[] = [
  {
    id: "mens_singles",
    label: "Men's Singles",
    ratingCat: "men",
    tableType: "table_1",
    isDoubles: false,
    needsTwoPerSide: false,
  },
  {
    id: "womens_singles",
    label: "Women's Singles",
    ratingCat: "women",
    tableType: "table_2",
    isDoubles: false,
    needsTwoPerSide: false,
  },
  {
    id: "mens_doubles",
    label: "Men's Doubles",
    ratingCat: "men",
    tableType: "table_1",
    isDoubles: true,
    needsTwoPerSide: true,
  },
  {
    id: "womens_doubles",
    label: "Women's Doubles",
    ratingCat: "women",
    tableType: "table_2",
    isDoubles: true,
    needsTwoPerSide: true,
  },
  {
    id: "mixed_doubles",
    label: "Mixed Doubles",
    ratingCat: "mixed",
    tableType: "table_1",
    isDoubles: true,
    needsTwoPerSide: false,
  },
];

function asFormulaRow(val: unknown): FormulaPointsRow | null {
  if (!val || typeof val !== "object") return null;
  const rec = val as Record<string, unknown>;
  const hs = rec.higher_serving as Record<string, unknown> | undefined;
  const ls = rec.lower_serving as Record<string, unknown> | undefined;
  if (!hs || !ls) return null;
  if (
    typeof hs.higher !== "number" ||
    typeof hs.lower !== "number" ||
    typeof ls.higher !== "number" ||
    typeof ls.lower !== "number"
  ) {
    return null;
  }
  return {
    higher_serving: { higher: hs.higher, lower: hs.lower },
    lower_serving: { higher: ls.higher, lower: ls.lower },
  };
}

export function HandicapPreviewPanel({
  ruleset,
  ratingsReview,
  initialCompareRow,
}: {
  ruleset: HandicapRuleSetDetailOut | null | undefined;
  ratingsReview: OrganiserRatingRowOut[];
  initialCompareRow?: OrganiserRatingRowOut | null;
}) {
  const gradeScale = useMemo(
    () =>
      ruleset?.grade_scale && ruleset.grade_scale.length > 0
        ? ruleset.grade_scale
        : DEFAULT_GRADE_SCALE,
    [ruleset?.grade_scale]
  );

  const gradeRank = useMemo(() => {
    const map = new Map<string, number>();
    gradeScale.forEach((g, idx) => map.set(g, idx));
    return map;
  }, [gradeScale]);

  const [catId, setCatId] = useState<PreviewCategory>("mens_singles");
  const [gradeSource, setGradeSource] = useState<"final" | "suggested">("final");
  const [gradesA, setGradesA] = useState<[string, string]>(["C", "E"]);
  const [gradesB, setGradesB] = useState<[string, string]>(["G", "H"]);
  const [labelsA, setLabelsA] = useState<[string, string]>(["Side A1", "Side A2"]);
  const [labelsB, setLabelsB] = useState<[string, string]>(["Side B1", "Side B2"]);

  const [pickerSlot, setPickerSlot] = useState<{
    side: "a" | "b";
    idx: 0 | 1;
  } | null>(null);
  const [pickerSearch, setPickerSearch] = useState("");

  const catDef = useMemo(
    () => PREVIEW_CATEGORIES.find((c) => c.id === catId) ?? PREVIEW_CATEGORIES[0],
    [catId]
  );

  const rowGrade = (row: OrganiserRatingRowOut) => {
    if (gradeSource === "suggested") {
      return row.suggested_grade !== "TBC" ? row.suggested_grade : row.final_grade;
    }
    return row.final_grade !== "TBC" ? row.final_grade : row.suggested_grade;
  };

  // Sync when user clicks Compare on a row in RatingsReviewTable
  useEffect(() => {
    if (!initialCompareRow) return;
    if (initialCompareRow.category === "men") {
      setCatId("mens_singles");
    } else if (initialCompareRow.category === "women") {
      setCatId("womens_singles");
    } else if (initialCompareRow.category === "mixed") {
      setCatId("mixed_doubles");
    }
    const g =
      initialCompareRow.final_grade !== "TBC"
        ? initialCompareRow.final_grade
        : initialCompareRow.suggested_grade;
    setGradesA([g || "TBC", "E"]);
    setLabelsA([initialCompareRow.display_label, "Side A2"]);
  }, [initialCompareRow]);

  const pool = useMemo(
    () => ratingsReview.filter((r) => r.category === catDef.ratingCat),
    [ratingsReview, catDef.ratingCat]
  );

  const filteredPool = useMemo(() => {
    const q = pickerSearch.trim().toLowerCase();
    if (!q) return pool;
    return pool.filter(
      (r) =>
        r.display_label.toLowerCase().includes(q) ||
        r.final_grade.toLowerCase() === q ||
        r.suggested_grade.toLowerCase() === q
    );
  }, [pool, pickerSearch]);

  const stepGrade = (side: "a" | "b", idx: 0 | 1, delta: -1 | 1) => {
    const setter = side === "a" ? setGradesA : setGradesB;
    setter((prev) => {
      const current = prev[idx];
      const rank = gradeRank.get(current);
      if (rank === undefined) return prev;
      const nextIdx = Math.max(0, Math.min(gradeScale.length - 1, rank + delta));
      const next: [string, string] = [...prev] as [string, string];
      next[idx] = gradeScale[nextIdx];
      return next;
    });
  };

  const resolveCombined = (g1: string, g2: string): string => {
    if (!catDef.needsTwoPerSide) return g1;
    const r1 = gradeRank.get(g1);
    const r2 = gradeRank.get(g2);
    if (r1 === undefined || r2 === undefined || !ruleset) return "TBC";
    const key = r1 <= r2 ? `${g1}:${g2}` : `${g2}:${g1}`;
    return ruleset.doubles_combined_table[key] ?? "TBC";
  };

  const effA = resolveCombined(gradesA[0], gradesA[1]);
  const effB = resolveCombined(gradesB[0], gradesB[1]);

  const previewResult = useMemo(() => {
    if (!ruleset) return null;
    const rA = gradeRank.get(effA);
    const rB = gradeRank.get(effB);
    if (rA === undefined || rB === undefined) {
      return { status: "tbc" as const };
    }
    const useWomenTable =
      catDef.tableType === "table_2" ||
      (catDef.id === "mixed_doubles" && Boolean(ruleset.mixed_uses_women_table));
    const table = useWomenTable
      ? ruleset.women_table
      : ruleset.men_mixed_table;
    const higherSide = rA < rB ? "a" : rB < rA ? "b" : "level";
    const higherGrade = rA <= rB ? effA : effB;
    const lowerGrade = rA <= rB ? effB : effA;
    const rowKey = `${higherGrade}:${lowerGrade}`;
    const entry = asFormulaRow(table[rowKey]);
    return {
      status: "ok" as const,
      higherSide,
      higherGrade,
      lowerGrade,
      rowKey,
      entry,
    };
  }, [ruleset, effA, effB, gradeRank, catDef.tableType, catDef.id]);

  if (!ruleset) {
    return (
      <EmptyState
        title="No Handicap Ruleset Configured"
        message="Attach a HandicapRuleSet (e.g. Brookside Handicap 2026) to this edition to preview Table 1, Table 2, and Table 3 starting handicaps."
      />
    );
  }

  return (
    <View style={styles.container}>
      <Card style={styles.card}>
        <View style={styles.headerRow}>
          <View style={{ flex: 1 }}>
            <Text style={styles.title}>
              Live Point Calculation Preview ({ruleset.name} {ruleset.year})
            </Text>
            <Text style={styles.subtitle}>
              Compare two players or pairs using Final or Suggested grades, or
              test ±1 grade overrides instantly against Table 1 / Table 2 / Table 3.
            </Text>
          </View>
          <View style={styles.sourceToggle}>
            {(["final", "suggested"] as const).map((src) => {
              const active = gradeSource === src;
              return (
                <Pressable
                  key={src}
                  onPress={() => setGradeSource(src)}
                  style={[
                    styles.sourceBtn,
                    active && styles.sourceBtnActive,
                  ]}
                >
                  <Text
                    style={[
                      styles.sourceBtnText,
                      active && styles.sourceBtnTextActive,
                    ]}
                  >
                    {src === "final" ? "Final Grades" : "Suggested Grades"}
                  </Text>
                </Pressable>
              );
            })}
          </View>
        </View>

        {/* Event Pills */}
        <ScrollView
          horizontal
          showsHorizontalScrollIndicator={false}
          contentContainerStyle={styles.catRow}
        >
          {PREVIEW_CATEGORIES.map((c) => {
            const active = c.id === catId;
            return (
              <Pressable
                key={c.id}
                onPress={() => setCatId(c.id)}
                style={[
                  styles.catPill,
                  active && {
                    backgroundColor: BROOKSIDE_THEME.primary,
                    borderColor: BROOKSIDE_THEME.primary,
                  },
                ]}
              >
                <Text
                  style={[
                    styles.catPillText,
                    active && styles.catPillTextActive,
                  ]}
                >
                  {c.label}
                </Text>
              </Pressable>
            );
          })}
        </ScrollView>

        {catDef.id === "mixed_doubles" ? (
          <View style={styles.exemptionBox}>
            <Ionicons
              name="information-circle-outline"
              size={16}
              color="#92400E"
            />
            <Text style={styles.exemptionText}>
              {ruleset.mixed_uses_women_table
                ? "Historic Ruleset (2003–2005): Mixed Doubles matches use Table 2 (Women & Mixed) rather than Table 1."
                : "Mixed Doubles Exemption: standalone Mixed ratings map directly to Table 1 (Table 3 is never used for Mixed Doubles)."}
            </Text>
          </View>
        ) : null}

        {/* Side A & Side B Controls */}
        <View style={styles.sidesGrid}>
          {(["a", "b"] as const).map((side) => {
            const grades = side === "a" ? gradesA : gradesB;
            const labels = side === "a" ? labelsA : labelsB;
            const eff = side === "a" ? effA : effB;
            const slots: (0 | 1)[] = catDef.needsTwoPerSide ? [0, 1] : [0];

            return (
              <View key={side} style={styles.sideBox}>
                <View style={styles.sideBoxHeader}>
                  <Text style={styles.sideTitle}>Side {side.toUpperCase()}</Text>
                  <Badge
                    label={`Effective: ${eff}`}
                    variant={eff === "TBC" ? "amber" : "navy"}
                  />
                </View>

                {slots.map((idx) => (
                  <View key={idx} style={styles.slotBox}>
                    <Pressable
                      onPress={() => {
                        setPickerSearch("");
                        setPickerSlot({ side, idx });
                      }}
                      style={styles.pickPlayerBtn}
                    >
                      <Text style={styles.pickPlayerName} numberOfLines={1}>
                        {labels[idx]}
                      </Text>
                      <Ionicons
                        name="search"
                        size={14}
                        color={colors.textMuted}
                      />
                    </Pressable>

                    <View style={styles.stepperRow}>
                      <Pressable
                        onPress={() => stepGrade(side, idx, -1)}
                        style={styles.stepBtn}
                      >
                        <Text style={styles.stepBtnText}>Stronger (↑A*)</Text>
                      </Pressable>
                      <View
                        style={[
                          styles.gradeChip,
                          { backgroundColor: BROOKSIDE_THEME.accentSoft },
                        ]}
                      >
                        <Text
                          style={[
                            styles.gradeChipText,
                            { color: BROOKSIDE_THEME.badgeText },
                          ]}
                        >
                          {grades[idx]}
                        </Text>
                      </View>
                      <Pressable
                        onPress={() => stepGrade(side, idx, 1)}
                        style={styles.stepBtn}
                      >
                        <Text style={styles.stepBtnText}>Weaker (↓M)</Text>
                      </Pressable>
                    </View>
                  </View>
                ))}
              </View>
            );
          })}
        </View>

        {/* Result Box */}
        <View
          style={[
            styles.resultBox,
            {
              backgroundColor: BROOKSIDE_THEME.accentSoft,
              borderColor: `${BROOKSIDE_THEME.accent}44`,
            },
          ]}
        >
          <View style={styles.resultHeader}>
            <Text style={[styles.resultTitle, { color: BROOKSIDE_THEME.badgeText }]}>
              Starting Handicap Result
            </Text>
            <Badge
              label={formatHandicapTableLabel(
                catDef.id === "mixed_doubles" && ruleset.mixed_uses_women_table
                  ? "table_2"
                  : catDef.tableType,
                ruleset.mixed_uses_women_table
              )}
              variant="neutral"
            />
          </View>

          {previewResult?.status === "ok" && previewResult.entry ? (
            <>
              <Text style={styles.matchupLine}>
                {previewResult.higherSide === "level"
                  ? `Level Matchup: Grade ${previewResult.higherGrade} vs Grade ${previewResult.lowerGrade}`
                  : `Higher Side (${
                      previewResult.higherSide === "a" ? "Side A" : "Side B"
                    } · Grade ${previewResult.higherGrade}) vs Lower Side (Grade ${
                      previewResult.lowerGrade
                    }) — Row ${previewResult.rowKey}`}
              </Text>
              <View style={styles.scoreGrid}>
                <View style={styles.scoreCard}>
                  <Text style={styles.scoreLabel}>
                    Higher ({previewResult.higherGrade}) serves
                  </Text>
                  <Text
                    style={[
                      styles.scoreValue,
                      { color: BROOKSIDE_THEME.badgeText },
                    ]}
                  >
                    {formatHandicapPoints(previewResult.entry.higher_serving.higher)}{" "}
                    /{" "}
                    {formatHandicapPoints(previewResult.entry.higher_serving.lower)}
                  </Text>
                </View>
                <View style={styles.scoreCard}>
                  <Text style={styles.scoreLabel}>
                    Lower ({previewResult.lowerGrade}) serves
                  </Text>
                  <Text
                    style={[
                      styles.scoreValue,
                      { color: BROOKSIDE_THEME.badgeText },
                    ]}
                  >
                    {formatHandicapPoints(previewResult.entry.lower_serving.higher)}{" "}
                    /{" "}
                    {formatHandicapPoints(previewResult.entry.lower_serving.lower)}
                  </Text>
                </View>
              </View>
            </>
          ) : (
            <Text style={styles.tbcMsg}>
              One or both sides are TBC — pick grades or players to calculate
              starting points.
            </Text>
          )}
        </View>
      </Card>

      {/* Player / Grade Picker Modal */}
      <Modal
        visible={Boolean(pickerSlot)}
        transparent
        animationType="fade"
        onRequestClose={() => setPickerSlot(null)}
      >
        <Pressable
          style={styles.modalBackdrop}
          onPress={() => setPickerSlot(null)}
        >
          <Pressable style={styles.modalCard} onPress={() => {}}>
            <View style={styles.modalHeader}>
              <Text style={styles.modalTitle}>
                Pick Grade or Edition Entrant
              </Text>
              <Pressable onPress={() => setPickerSlot(null)} hitSlop={8}>
                <Ionicons name="close" size={20} color={colors.textSecondary} />
              </Pressable>
            </View>

            <Text style={styles.sectionLabel}>Direct Grade</Text>
            <View style={styles.gradeGrid}>
              {gradeScale.map((g) => (
                <Pressable
                  key={g}
                  onPress={() => {
                    if (!pickerSlot) return;
                    const setter =
                      pickerSlot.side === "a" ? setGradesA : setGradesB;
                    const lSetter =
                      pickerSlot.side === "a" ? setLabelsA : setLabelsB;
                    setter((prev) => {
                      const next: [string, string] = [...prev] as [string, string];
                      next[pickerSlot.idx] = g;
                      return next;
                    });
                    lSetter((prev) => {
                      const next: [string, string] = [...prev] as [string, string];
                      next[pickerSlot.idx] = `Manual Grade ${g}`;
                      return next;
                    });
                    setPickerSlot(null);
                  }}
                  style={styles.gradeGridCell}
                >
                  <Text style={styles.gradeGridText}>{g}</Text>
                </Pressable>
              ))}
            </View>

            <Text style={styles.sectionLabel}>
              Or Pick from Edition ({pool.length})
            </Text>
            <TextInput
              value={pickerSearch}
              onChangeText={setPickerSearch}
              placeholder="Filter player or pair..."
              placeholderTextColor={colors.textMuted}
              style={styles.searchInput}
            />
            <ScrollView style={{ maxHeight: 220 }}>
              {filteredPool.map((row) => {
                const g = rowGrade(row);
                return (
                  <Pressable
                    key={row.row_key}
                    onPress={() => {
                      if (!pickerSlot) return;
                      const setter =
                        pickerSlot.side === "a" ? setGradesA : setGradesB;
                      const lSetter =
                        pickerSlot.side === "a" ? setLabelsA : setLabelsB;
                      setter((prev) => {
                        const next: [string, string] = [...prev] as [
                          string,
                          string,
                        ];
                        next[pickerSlot.idx] = g;
                        return next;
                      });
                      lSetter((prev) => {
                        const next: [string, string] = [...prev] as [
                          string,
                          string,
                        ];
                        next[pickerSlot.idx] = row.display_label;
                        return next;
                      });
                      setPickerSlot(null);
                    }}
                    style={styles.poolRow}
                  >
                    <Text style={styles.poolName}>{row.display_label}</Text>
                    <Badge
                      label={g}
                      variant={g === "TBC" ? "amber" : "navy"}
                    />
                  </Pressable>
                );
              })}
            </ScrollView>
          </Pressable>
        </Pressable>
      </Modal>
    </View>
  );
}

const styles = StyleSheet.create({
  container: {
    gap: spacing.md,
  },
  card: {
    gap: spacing.md,
  },
  headerRow: {
    flexDirection: "row",
    flexWrap: "wrap",
    alignItems: "flex-start",
    justifyContent: "space-between",
    gap: spacing.md,
  },
  title: {
    fontSize: 18,
    fontWeight: "800",
    color: colors.text,
  },
  subtitle: {
    fontSize: 13,
    color: colors.textMuted,
    marginTop: 2,
  },
  sourceToggle: {
    flexDirection: "row",
    backgroundColor: colors.surfaceMuted,
    borderRadius: radii.md,
    borderWidth: 1,
    borderColor: colors.border,
    padding: 3,
  },
  sourceBtn: {
    paddingHorizontal: 10,
    paddingVertical: 6,
    borderRadius: radii.sm,
  },
  sourceBtnActive: {
    backgroundColor: colors.navy,
  },
  sourceBtnText: {
    fontSize: 12,
    fontWeight: "700",
    color: colors.textSecondary,
  },
  sourceBtnTextActive: {
    color: colors.white,
  },
  catRow: {
    gap: 6,
  },
  catPill: {
    paddingHorizontal: 12,
    paddingVertical: 7,
    borderRadius: radii.pill,
    borderWidth: 1,
    borderColor: colors.borderStrong,
    backgroundColor: colors.surfaceMuted,
  },
  catPillText: {
    fontSize: 13,
    fontWeight: "700",
    color: colors.textSecondary,
  },
  catPillTextActive: {
    color: colors.white,
  },
  exemptionBox: {
    flexDirection: "row",
    alignItems: "center",
    gap: 6,
    backgroundColor: colors.incompleteBg,
    borderColor: "#FDE68A",
    borderWidth: 1,
    borderRadius: radii.md,
    padding: spacing.sm,
  },
  exemptionText: {
    flex: 1,
    fontSize: 12,
    fontWeight: "600",
    color: "#92400E",
  },
  sidesGrid: {
    flexDirection: "row",
    flexWrap: "wrap",
    gap: spacing.md,
  },
  sideBox: {
    flex: 1,
    minWidth: 260,
    borderWidth: 1,
    borderColor: colors.border,
    borderRadius: radii.md,
    backgroundColor: colors.bg,
    padding: spacing.md,
    gap: spacing.sm,
  },
  sideBoxHeader: {
    flexDirection: "row",
    alignItems: "center",
    justifyContent: "space-between",
  },
  sideTitle: {
    fontSize: 14,
    fontWeight: "800",
    color: colors.text,
  },
  slotBox: {
    gap: 6,
  },
  pickPlayerBtn: {
    flexDirection: "row",
    alignItems: "center",
    justifyContent: "space-between",
    gap: 8,
    borderWidth: 1,
    borderColor: colors.borderStrong,
    borderRadius: radii.md,
    backgroundColor: colors.surface,
    paddingHorizontal: 10,
    paddingVertical: 8,
  },
  pickPlayerName: {
    flex: 1,
    fontSize: 13,
    fontWeight: "700",
    color: colors.text,
  },
  stepperRow: {
    flexDirection: "row",
    alignItems: "center",
    justifyContent: "space-between",
    gap: 6,
  },
  stepBtn: {
    flex: 1,
    paddingVertical: 6,
    paddingHorizontal: 8,
    borderRadius: radii.sm,
    borderWidth: 1,
    borderColor: colors.borderStrong,
    backgroundColor: colors.surface,
    alignItems: "center",
  },
  stepBtnText: {
    fontSize: 11,
    fontWeight: "700",
    color: colors.textSecondary,
  },
  gradeChip: {
    paddingHorizontal: 14,
    paddingVertical: 5,
    borderRadius: radii.sm,
  },
  gradeChipText: {
    fontSize: 15,
    fontWeight: "800",
  },
  resultBox: {
    borderWidth: 1,
    borderRadius: radii.lg,
    padding: spacing.md,
    gap: spacing.sm,
  },
  resultHeader: {
    flexDirection: "row",
    alignItems: "center",
    justifyContent: "space-between",
    gap: spacing.sm,
  },
  resultTitle: {
    fontSize: 14,
    fontWeight: "800",
    textTransform: "uppercase",
  },
  matchupLine: {
    fontSize: 13,
    fontWeight: "600",
    color: colors.textSecondary,
  },
  scoreGrid: {
    flexDirection: "row",
    flexWrap: "wrap",
    gap: spacing.sm,
  },
  scoreCard: {
    flex: 1,
    minWidth: 180,
    backgroundColor: colors.surface,
    borderRadius: radii.md,
    borderWidth: 1,
    borderColor: colors.border,
    padding: spacing.md,
    alignItems: "center",
    gap: 4,
  },
  scoreLabel: {
    fontSize: 12,
    fontWeight: "600",
    color: colors.textMuted,
  },
  scoreValue: {
    fontSize: 20,
    fontWeight: "800",
    fontVariant: ["tabular-nums"],
  },
  tbcMsg: {
    fontSize: 13,
    fontWeight: "600",
    color: colors.textMuted,
  },
  modalBackdrop: {
    flex: 1,
    backgroundColor: "rgba(15, 23, 42, 0.52)",
    justifyContent: "center",
    alignItems: "center",
    padding: spacing.lg,
  },
  modalCard: {
    width: "100%",
    maxWidth: 480,
    backgroundColor: colors.surface,
    borderRadius: radii.lg,
    padding: spacing.lg,
    gap: spacing.sm,
  },
  modalHeader: {
    flexDirection: "row",
    alignItems: "center",
    justifyContent: "space-between",
    gap: spacing.sm,
  },
  modalTitle: {
    fontSize: 16,
    fontWeight: "800",
    color: colors.text,
  },
  sectionLabel: {
    fontSize: 12,
    fontWeight: "700",
    color: colors.textMuted,
    textTransform: "uppercase",
    marginTop: 4,
  },
  gradeGrid: {
    flexDirection: "row",
    flexWrap: "wrap",
    gap: 6,
  },
  gradeGridCell: {
    paddingHorizontal: 12,
    paddingVertical: 8,
    borderRadius: radii.sm,
    borderWidth: 1,
    borderColor: colors.borderStrong,
    backgroundColor: colors.surfaceMuted,
  },
  gradeGridText: {
    fontSize: 14,
    fontWeight: "800",
    color: colors.text,
  },
  searchInput: {
    borderWidth: 1,
    borderColor: colors.borderStrong,
    borderRadius: radii.md,
    backgroundColor: colors.bg,
    paddingHorizontal: 10,
    paddingVertical: 8,
    fontSize: 13,
    color: colors.text,
  },
  poolRow: {
    flexDirection: "row",
    alignItems: "center",
    justifyContent: "space-between",
    paddingVertical: 8,
    borderBottomWidth: 1,
    borderBottomColor: colors.surfaceMuted,
  },
  poolName: {
    flex: 1,
    fontSize: 14,
    fontWeight: "600",
    color: colors.text,
  },
});
