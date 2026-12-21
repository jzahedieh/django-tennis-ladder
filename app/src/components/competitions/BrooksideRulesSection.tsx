import { Ionicons } from "@expo/vector-icons";
import { useQuery } from "@tanstack/react-query";
import { useRouter } from "expo-router";
import React, { useEffect, useMemo, useRef, useState } from "react";
import {
  ActivityIndicator,
  Modal,
  Pressable,
  ScrollView,
  StyleSheet,
  Text,
  TextInput,
  View,
} from "react-native";
import { useSafeAreaInsets } from "react-native-safe-area-context";

import { apiClient, extractApiError } from "../../api/client";
import type {
  DoublesSideDerivation,
  EditionDetailOut,
  FormulaPointsRow,
  RatingEntryOut,
} from "../../api/types";
import { useAuth } from "../../auth/AuthContext";
import {
  type CompetitionTheme,
  formatHandicapPoints,
  formatHandicapTableLabel,
} from "../../theme/competitionThemes";
import { colors, radii, spacing } from "../../theme/tokens";
import { Badge, Card, EmptyState, ErrorState, LoadingState } from "../ui";

type RulesSubTab = "rankings" | "calculator" | "formulas";
type FormulaTableId = "table1" | "table2" | "table3";
type CalcCategoryId =
  | "men_singles"
  | "women_singles"
  | "men_doubles"
  | "women_doubles"
  | "mixed_doubles";

const CALC_CATEGORIES: readonly {
  id: CalcCategoryId;
  label: string;
  category: "men" | "women" | "mixed";
  isDoubles: boolean;
  needsTwoPerSide: boolean;
}[] = [
  {
    id: "men_singles",
    label: "Men's Singles",
    category: "men",
    isDoubles: false,
    needsTwoPerSide: false,
  },
  {
    id: "women_singles",
    label: "Women's Singles",
    category: "women",
    isDoubles: false,
    needsTwoPerSide: false,
  },
  {
    id: "men_doubles",
    label: "Men's Doubles",
    category: "men",
    isDoubles: true,
    needsTwoPerSide: true,
  },
  {
    id: "women_doubles",
    label: "Women's Doubles",
    category: "women",
    isDoubles: true,
    needsTwoPerSide: true,
  },
  {
    id: "mixed_doubles",
    label: "Mixed Doubles",
    category: "mixed",
    isDoubles: true,
    needsTwoPerSide: false,
  },
];

const ROW_HEIGHT = 44;

function mapApiTableToId(tableUsed: string | null | undefined): FormulaTableId {
  if (tableUsed === "table_2" || tableUsed === "table2") return "table2";
  if (tableUsed === "table_3" || tableUsed === "table3") return "table3";
  return "table1";
}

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

function asDerivationSide(raw: unknown): DoublesSideDerivation | null {
  if (!raw || typeof raw !== "object") return null;
  const rec = raw as Record<string, unknown>;
  if (!Array.isArray(rec.input_grades) || typeof rec.combined_grade !== "string") {
    return null;
  }
  return {
    input_grades: rec.input_grades.map((g) => String(g)),
    combined_grade: rec.combined_grade,
    used_table_3: Boolean(rec.used_table_3),
  };
}

export function BrooksideRulesSection({
  edition,
  theme,
  initialSubTab = "rankings",
  highlightTable = null,
  highlightRowKey = null,
  deepLinkNonce = 0,
}: {
  edition: EditionDetailOut;
  theme: CompetitionTheme;
  initialSubTab?: RulesSubTab;
  highlightTable?: string | null;
  highlightRowKey?: string | null;
  deepLinkNonce?: number;
}) {
  const router = useRouter();
  const insets = useSafeAreaInsets();
  const { user } = useAuth();

  const [subTab, setSubTab] = useState<RulesSubTab>(initialSubTab);

  // Rankings state
  const [ratingsCat, setRatingsCat] = useState<"men" | "women" | "mixed">("men");
  const [ratingsSearch, setRatingsSearch] = useState("");

  // Calculator state
  const [calcCatId, setCalcCatId] = useState<CalcCategoryId>("men_singles");
  const [calcMode, setCalcMode] = useState<"grade" | "player">("grade");
  const [gradesA, setGradesA] = useState<[string, string]>(["C", "E"]);
  const [gradesB, setGradesB] = useState<[string, string]>(["G", "H"]);
  const [selectedEntriesA, setSelectedEntriesA] = useState<RatingEntryOut[]>([]);
  const [selectedEntriesB, setSelectedEntriesB] = useState<RatingEntryOut[]>([]);

  // Modal pickers for calculator
  const [gradePickerSlot, setGradePickerSlot] = useState<{
    side: "a" | "b";
    idx: 0 | 1;
  } | null>(null);
  const [entryPickerSlot, setEntryPickerSlot] = useState<{
    side: "a" | "b";
    idx: 0 | 1;
  } | null>(null);
  const [entryPickerQuery, setEntryPickerQuery] = useState("");

  // Formula tables state
  const [formulaTable, setFormulaTable] = useState<FormulaTableId>(
    mapApiTableToId(highlightTable)
  );
  const [gradeFilter, setGradeFilter] = useState<string>("ALL");
  const [activeHighlightRow, setActiveHighlightRow] = useState<string | null>(
    highlightRowKey
  );
  const formulaScrollRef = useRef<React.ComponentRef<typeof ScrollView> | null>(
    null
  );

  const ratingsQuery = useQuery({
    queryKey: [
      "competition-ratings",
      edition.competition_slug,
      edition.year,
      user?.id ?? "anon",
    ],
    queryFn: async () => {
      const { data, error } = await apiClient.GET(
        "/v1/competitions/{slug}/{year}/ratings/",
        {
          params: {
            path: { slug: edition.competition_slug, year: edition.year },
          },
        }
      );
      if (error || !data) {
        throw new Error(extractApiError(error, "Could not load ratings & rules."));
      }
      return data;
    },
  });

  // Sync deep-link requests from MatchDetailSheet or URL
  useEffect(() => {
    if (deepLinkNonce > 0) {
      setSubTab(initialSubTab);
      if (highlightTable) {
        setFormulaTable(mapApiTableToId(highlightTable));
      }
      if (highlightRowKey) {
        setGradeFilter("ALL");
        setActiveHighlightRow(highlightRowKey);
      }
    }
  }, [deepLinkNonce, initialSubTab, highlightTable, highlightRowKey]);

  const ruleset = ratingsQuery.data?.handicap_ruleset ?? null;
  const gradeScale = useMemo(
    () =>
      ruleset?.grade_scale && ruleset.grade_scale.length > 0
        ? ruleset.grade_scale
        : ["A*", "A", "B", "C", "D", "E", "F", "G", "H", "J", "K", "L", "M"],
    [ruleset?.grade_scale]
  );

  const gradeRank = useMemo(() => {
    const map = new Map<string, number>();
    gradeScale.forEach((g, idx) => map.set(g, idx));
    return map;
  }, [gradeScale]);

  const sortedFormulaKeys = useMemo(() => {
    if (!ruleset) return [] as string[];
    const sourceObj =
      formulaTable === "table2"
        ? ruleset.women_table
        : formulaTable === "table3"
        ? ruleset.doubles_combined_table
        : ruleset.men_mixed_table;
    const keys = Object.keys(sourceObj || {});
    keys.sort((k1, k2) => {
      const [h1, l1] = k1.split(":");
      const [h2, l2] = k2.split(":");
      const r1h = gradeRank.get(h1) ?? 999;
      const r2h = gradeRank.get(h2) ?? 999;
      if (r1h !== r2h) return r1h - r2h;
      const r1l = gradeRank.get(l1) ?? 999;
      const r2l = gradeRank.get(l2) ?? 999;
      return r1l - r2l;
    });
    if (gradeFilter === "ALL") return keys;
    return keys.filter((k) => {
      const [h, l] = k.split(":");
      return h === gradeFilter || l === gradeFilter;
    });
  }, [ruleset, formulaTable, gradeRank, gradeFilter]);

  // Auto-scroll highlighted formula row into view
  useEffect(() => {
    if (subTab !== "formulas" || !activeHighlightRow) return;
    const idx = sortedFormulaKeys.indexOf(activeHighlightRow);
    if (idx >= 0) {
      const targetY = Math.max(0, idx * ROW_HEIGHT - 88);
      const timer = setTimeout(() => {
        formulaScrollRef.current?.scrollTo({ y: targetY, animated: true });
      }, 90);
      return () => clearTimeout(timer);
    }
  }, [subTab, activeHighlightRow, sortedFormulaKeys]);

  const calcDef = useMemo(
    () =>
      CALC_CATEGORIES.find((c) => c.id === calcCatId) ?? CALC_CATEGORIES[0],
    [calcCatId]
  );

  // Reset player selections when category changes
  useEffect(() => {
    const ratings = ratingsQuery.data;
    if (!ratings) {
      setSelectedEntriesA([]);
      setSelectedEntriesB([]);
      return;
    }
    const pool =
      calcDef.category === "women"
        ? ratings.women
        : calcDef.category === "mixed"
        ? ratings.mixed
        : ratings.men;
    if (calcDef.needsTwoPerSide) {
      setSelectedEntriesA(pool.slice(0, 2));
      setSelectedEntriesB(pool.slice(2, 4));
    } else {
      setSelectedEntriesA(pool[0] ? [pool[0]] : []);
      setSelectedEntriesB(pool[1] ? [pool[1]] : []);
    }
  }, [calcDef, ratingsQuery.data]);

  const calcCompetitorIds = (
    entries: RatingEntryOut[]
  ): number[] | null => {
    if (calcDef.category === "mixed") {
      const first = entries[0];
      if (!first?.competitor_a?.id || !first?.competitor_b?.id) return null;
      return [first.competitor_a.id, first.competitor_b.id];
    }
    const expected = calcDef.needsTwoPerSide ? 2 : 1;
    if (entries.length !== expected) return null;
    const ids = entries
      .map((e) => e.competitor?.id)
      .filter((id): id is number => id !== null && id !== undefined);
    if (ids.length !== expected) return null;
    if (expected === 2 && ids[0] === ids[1]) return null;
    return ids;
  };

  const playerIdsA = useMemo(
    () => (calcMode === "player" ? calcCompetitorIds(selectedEntriesA) : null),
    [calcMode, selectedEntriesA, calcDef]
  );
  const playerIdsB = useMemo(
    () => (calcMode === "player" ? calcCompetitorIds(selectedEntriesB) : null),
    [calcMode, selectedEntriesB, calcDef]
  );

  const calcReady =
    Boolean(ruleset) &&
    (calcMode === "grade" || (playerIdsA !== null && playerIdsB !== null));

  const calcQuery = useQuery({
    queryKey: [
      "handicap-calc",
      edition.competition_slug,
      edition.year,
      calcDef.category,
      calcDef.isDoubles,
      calcMode,
      calcMode === "grade"
        ? `${gradesA[0]},${gradesA[1]}:${gradesB[0]},${gradesB[1]}`
        : `${playerIdsA?.join(",")}:${playerIdsB?.join(",")}`,
    ],
    enabled: calcReady,
    queryFn: async () => {
      const query: Record<string, string | boolean> = {
        category: calcDef.category,
        is_doubles: calcDef.isDoubles,
      };
      if (calcMode === "grade") {
        query.side_a_grades = calcDef.needsTwoPerSide
          ? `${gradesA[0]},${gradesA[1]}`
          : gradesA[0];
        query.side_b_grades = calcDef.needsTwoPerSide
          ? `${gradesB[0]},${gradesB[1]}`
          : gradesB[0];
      } else if (playerIdsA && playerIdsB) {
        query.side_a_competitors = playerIdsA.join(",");
        query.side_b_competitors = playerIdsB.join(",");
      }
      const { data, error } = await apiClient.GET(
        "/v1/competitions/{slug}/{year}/handicap-calc/",
        {
          params: {
            path: { slug: edition.competition_slug, year: edition.year },
            query: query as never,
          },
        }
      );
      if (error || !data) {
        throw new Error(extractApiError(error, "Could not compute handicap."));
      }
      return data;
    },
  });

  const handleJumpToFormula = (tableUsed: string, rowKey: string) => {
    setFormulaTable(mapApiTableToId(tableUsed));
    setGradeFilter("ALL");
    setActiveHighlightRow(rowKey);
    setSubTab("formulas");
  };

  if (ratingsQuery.isLoading) {
    return <LoadingState label="Loading ratings & handicap tables..." />;
  }

  if (ratingsQuery.error || !ratingsQuery.data) {
    return (
      <ErrorState
        message={(ratingsQuery.error as Error)?.message || "Could not load ratings."}
        onRetry={() => void ratingsQuery.refetch()}
      />
    );
  }

  const ratingsData = ratingsQuery.data;
  const activeRankingsList = ratingsData[ratingsCat] ?? [];
  const filteredRankings = activeRankingsList.filter((item) => {
    const q = ratingsSearch.trim().toLowerCase();
    if (!q) return true;
    return (
      item.display_label.toLowerCase().includes(q) ||
      item.grade.toLowerCase() === q
    );
  });

  const poolForCalcCategory =
    calcDef.category === "women"
      ? ratingsData.women
      : calcDef.category === "mixed"
      ? ratingsData.mixed
      : ratingsData.men;

  const filteredPickerEntries = poolForCalcCategory.filter((entry) => {
    const q = entryPickerQuery.trim().toLowerCase();
    if (!q) return true;
    return (
      entry.display_label.toLowerCase().includes(q) ||
      entry.grade.toLowerCase() === q
    );
  });

  const hc = calcQuery.data ?? null;
  const derivA = asDerivationSide(hc?.doubles_derivation?.side_a);
  const derivB = asDerivationSide(hc?.doubles_derivation?.side_b);
  const hasTable3Deriv = Boolean(derivA?.used_table_3 || derivB?.used_table_3);

  return (
    <View style={styles.container}>
      {/* Sub-view Segment Switcher */}
      <View style={styles.subTabBar}>
        {(
          [
            { id: "rankings", label: "Rankings" },
            { id: "calculator", label: "Calculator" },
            { id: "formulas", label: "Formula Tables" },
          ] as const
        ).map((tab) => {
          const active = subTab === tab.id;
          return (
            <Pressable
              key={tab.id}
              onPress={() => setSubTab(tab.id)}
              style={[
                styles.subTabBtn,
                active && {
                  backgroundColor: theme.accent,
                  borderColor: theme.accent,
                },
              ]}
            >
              <Text
                style={[styles.subTabText, active && styles.subTabTextActive]}
              >
                {tab.label}
              </Text>
            </Pressable>
          );
        })}
      </View>

      {/* 1. RANKINGS DIRECTORY */}
      {subTab === "rankings" ? (
        <Card style={styles.sectionCard}>
          <View style={styles.catRow}>
            {(
              [
                { id: "men", label: `Men (${ratingsData.men.length})` },
                { id: "women", label: `Women (${ratingsData.women.length})` },
                { id: "mixed", label: `Mixed (${ratingsData.mixed.length})` },
              ] as const
            ).map((c) => {
              const active = ratingsCat === c.id;
              return (
                <Pressable
                  key={c.id}
                  onPress={() => setRatingsCat(c.id)}
                  style={[
                    styles.catPill,
                    active && {
                      backgroundColor: theme.primary,
                      borderColor: theme.primary,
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
          </View>

          <View style={styles.searchBox}>
            <Ionicons name="search" size={16} color={colors.textMuted} />
            <TextInput
              value={ratingsSearch}
              onChangeText={setRatingsSearch}
              placeholder="Filter player or grade (e.g. A*, C)..."
              placeholderTextColor={colors.textMuted}
              autoCapitalize="none"
              autoCorrect={false}
              style={styles.searchInput}
            />
            {ratingsSearch.length > 0 ? (
              <Pressable onPress={() => setRatingsSearch("")} hitSlop={8}>
                <Ionicons
                  name="close-circle"
                  size={17}
                  color={colors.textMuted}
                />
              </Pressable>
            ) : null}
          </View>

          {filteredRankings.length === 0 ? (
            <EmptyState
              title="No matching ratings"
              message={
                activeRankingsList.length === 0
                  ? `No ${ratingsCat} ratings recorded for ${edition.name}.`
                  : "Try clearing or shortening your search filter."
              }
            />
          ) : (
            <View style={styles.rankingsList}>
              {filteredRankings.map((entry, idx) => {
                const isTbc = entry.grade === "TBC";
                const singleCompKey =
                  entry.competitor?.slug || entry.competitor?.id || null;

                return (
                  <View
                    key={entry.id}
                    style={[
                      styles.ratingRow,
                      idx === filteredRankings.length - 1 &&
                        styles.ratingRowLast,
                    ]}
                  >
                    {entry.category === "mixed" ? (
                      <View style={styles.mixedNamesWrap}>
                        {entry.competitor_a ? (
                          <Pressable
                            onPress={() =>
                              router.push(
                                `/competitor/${entry.competitor_a!.slug || entry.competitor_a!.id}` as never
                              )
                            }
                          >
                            <Text style={styles.ratingNameLink}>
                              {entry.competitor_a.display_name}
                            </Text>
                          </Pressable>
                        ) : null}
                        {entry.competitor_a && entry.competitor_b ? (
                          <Text style={styles.ampText}> &amp; </Text>
                        ) : null}
                        {entry.competitor_b ? (
                          <Pressable
                            onPress={() =>
                              router.push(
                                `/competitor/${entry.competitor_b!.slug || entry.competitor_b!.id}` as never
                              )
                            }
                          >
                            <Text style={styles.ratingNameLink}>
                              {entry.competitor_b.display_name}
                            </Text>
                          </Pressable>
                        ) : null}
                      </View>
                    ) : singleCompKey !== null ? (
                      <Pressable
                        onPress={() =>
                          router.push(`/competitor/${singleCompKey}` as never)
                        }
                        style={{ flex: 1 }}
                      >
                        <Text style={styles.ratingNameLink} numberOfLines={1}>
                          {entry.display_label}
                        </Text>
                      </Pressable>
                    ) : (
                      <Text style={styles.ratingName} numberOfLines={1}>
                        {entry.display_label}
                      </Text>
                    )}

                    <View
                      style={[
                        styles.gradeBadge,
                        isTbc
                          ? styles.gradeBadgeTbc
                          : { backgroundColor: theme.accentSoft },
                      ]}
                    >
                      <Text
                        style={[
                          styles.gradeBadgeText,
                          isTbc
                            ? styles.gradeBadgeTextTbc
                            : { color: theme.badgeText },
                        ]}
                      >
                        {entry.grade}
                      </Text>
                    </View>
                  </View>
                );
              })}
            </View>
          )}
        </Card>
      ) : null}

      {/* 2. HANDICAP CALCULATOR */}
      {subTab === "calculator" ? (
        !ruleset ? (
          <EmptyState
            title="Calculator Unavailable"
            message={`${edition.name} does not have a handicap ruleset attached.`}
          />
        ) : (
          <Card style={styles.sectionCard}>
            <Text style={styles.cardHeading}>Handicap Calculator</Text>
            <ScrollView
              horizontal
              showsHorizontalScrollIndicator={false}
              contentContainerStyle={styles.calcChipsRow}
            >
              {CALC_CATEGORIES.map((c) => {
                const active = c.id === calcCatId;
                return (
                  <Pressable
                    key={c.id}
                    onPress={() => setCalcCatId(c.id)}
                    style={[
                      styles.calcCatChip,
                      active && {
                        backgroundColor: theme.primary,
                        borderColor: theme.primary,
                      },
                    ]}
                  >
                    <Text
                      style={[
                        styles.calcCatText,
                        active && styles.calcCatTextActive,
                      ]}
                    >
                      {c.label}
                    </Text>
                  </Pressable>
                );
              })}
            </ScrollView>

            {/* Grade vs Player Mode Toggle */}
            <View style={styles.modeToggleRow}>
              <Text style={styles.modeLabel}>Lookup by:</Text>
              <View style={styles.segmentWrap}>
                {(
                  [
                    { id: "grade", label: "Grade" },
                    { id: "player", label: "Player / Pair" },
                  ] as const
                ).map((m) => {
                  const active = calcMode === m.id;
                  return (
                    <Pressable
                      key={m.id}
                      onPress={() => setCalcMode(m.id)}
                      style={[
                        styles.segmentBtn,
                        active && styles.segmentBtnActive,
                      ]}
                    >
                      <Text
                        style={[
                          styles.segmentText,
                          active && styles.segmentTextActive,
                        ]}
                      >
                        {m.label}
                      </Text>
                    </Pressable>
                  );
                })}
              </View>
            </View>

            {/* Side Inputs */}
            {calcMode === "grade" ? (
              <View style={styles.sidesGrid}>
                {(["a", "b"] as const).map((side) => {
                  const vals = side === "a" ? gradesA : gradesB;
                  return (
                    <View key={side} style={styles.sideBox}>
                      <Text style={styles.sideBoxLabel}>
                        Side {side.toUpperCase()}
                      </Text>
                      <Pressable
                        onPress={() => setGradePickerSlot({ side, idx: 0 })}
                        style={styles.pickerBtn}
                      >
                        <Text style={styles.pickerBtnVal}>
                          Grade {vals[0]}
                        </Text>
                        <Ionicons
                          name="chevron-down"
                          size={15}
                          color={colors.textMuted}
                        />
                      </Pressable>
                      {calcDef.needsTwoPerSide ? (
                        <Pressable
                          onPress={() => setGradePickerSlot({ side, idx: 1 })}
                          style={styles.pickerBtn}
                        >
                          <Text style={styles.pickerBtnVal}>
                            Partner {vals[1]}
                          </Text>
                          <Ionicons
                            name="chevron-down"
                            size={15}
                            color={colors.textMuted}
                          />
                        </Pressable>
                      ) : null}
                    </View>
                  );
                })}
              </View>
            ) : (
              <View style={styles.sidesGrid}>
                {(["a", "b"] as const).map((side) => {
                  const list = side === "a" ? selectedEntriesA : selectedEntriesB;
                  const first = list[0];
                  const second = list[1];
                  return (
                    <View key={side} style={styles.sideBox}>
                      <Text style={styles.sideBoxLabel}>
                        Side {side.toUpperCase()}
                      </Text>
                      <Pressable
                        onPress={() => {
                          setEntryPickerQuery("");
                          setEntryPickerSlot({ side, idx: 0 });
                        }}
                        style={styles.pickerBtn}
                      >
                        <Text style={styles.pickerBtnName} numberOfLines={1}>
                          {first
                            ? `${first.display_label} (${first.grade})`
                            : "Select..."}
                        </Text>
                        <Ionicons
                          name="chevron-down"
                          size={15}
                          color={colors.textMuted}
                        />
                      </Pressable>
                      {calcDef.needsTwoPerSide ? (
                        <Pressable
                          onPress={() => {
                            setEntryPickerQuery("");
                            setEntryPickerSlot({ side, idx: 1 });
                          }}
                          style={styles.pickerBtn}
                        >
                          <Text style={styles.pickerBtnName} numberOfLines={1}>
                            {second
                              ? `${second.display_label} (${second.grade})`
                              : "Select partner..."}
                          </Text>
                          <Ionicons
                            name="chevron-down"
                            size={15}
                            color={colors.textMuted}
                          />
                        </Pressable>
                      ) : null}
                    </View>
                  );
                })}
              </View>
            )}

            {calcMode === "player" && (!playerIdsA || !playerIdsB) ? (
              <View style={styles.tbcBox}>
                <Text style={styles.tbcText}>
                  {calcDef.needsTwoPerSide
                    ? "Choose 2 distinct players for each doubles pair to calculate."
                    : "Select an entrant on each side to calculate."}
                </Text>
              </View>
            ) : calcQuery.isLoading ? (
              <View style={styles.loadingRow}>
                <ActivityIndicator size="small" color={theme.accent} />
                <Text style={styles.loadingText}>Calculating handicap...</Text>
              </View>
            ) : calcQuery.error ? (
              <Text style={styles.errorText}>
                {(calcQuery.error as Error).message}
              </Text>
            ) : hc ? (
              <View
                style={[
                  styles.hcResultCard,
                  {
                    backgroundColor: theme.accentSoft,
                    borderColor: `${theme.accent}44`,
                  },
                ]}
              >
                {calcDef.category === "mixed" ? (
                  <View style={styles.exemptionBanner}>
                    <Ionicons
                      name="information-circle-outline"
                      size={16}
                      color="#92400E"
                    />
                    <Text style={styles.exemptionText}>
                      {ruleset.mixed_uses_women_table
                        ? "Historic Ruleset (2003–2005): Mixed Doubles matches use Table 2 (Women & Mixed) rather than Table 1."
                        : "Mixed Doubles Exemption: Mixed pairs use their standalone Mixed rating directly in Table 1 (Table 3 is never applied)."}
                    </Text>
                  </View>
                ) : null}

                {hasTable3Deriv ? (
                  <View style={styles.derivationBox}>
                    <Text style={styles.derivationTitle}>
                      Table 3 Combined Doubles Rating
                    </Text>
                    {derivA?.used_table_3 ? (
                      <Text style={styles.derivationText}>
                        Side A: {derivA.input_grades.join(" + ")} →{" "}
                        <Text style={{ fontWeight: "800" }}>
                          {derivA.combined_grade}
                        </Text>
                      </Text>
                    ) : null}
                    {derivB?.used_table_3 ? (
                      <Text style={styles.derivationText}>
                        Side B: {derivB.input_grades.join(" + ")} →{" "}
                        <Text style={{ fontWeight: "800" }}>
                          {derivB.combined_grade}
                        </Text>
                      </Text>
                    ) : null}
                  </View>
                ) : null}

                {hc.status === "ok" &&
                hc.higher_serving &&
                hc.lower_serving &&
                hc.higher_grade &&
                hc.lower_grade ? (
                  <>
                    <View style={styles.hcMetaRow}>
                      <Text style={[styles.hcResultTitle, { color: theme.badgeText }]}>
                        Court-Side Starting Score
                      </Text>
                      <Badge
                        label={formatHandicapTableLabel(
                          hc.table_used,
                          hc.mixed_uses_women_table ?? ruleset.mixed_uses_women_table
                        )}
                      />
                    </View>
                    <View style={styles.scoreGrid}>
                      <View style={styles.scoreCol}>
                        <Text style={styles.srvLabel}>
                          Higher ({hc.higher_grade}) serves
                        </Text>
                        <Text
                          style={[styles.srvVal, { color: theme.badgeText }]}
                        >
                          {formatHandicapPoints(hc.higher_serving.higher)} /{" "}
                          {formatHandicapPoints(hc.higher_serving.lower)}
                        </Text>
                      </View>
                      <View style={styles.scoreCol}>
                        <Text style={styles.srvLabel}>
                          Lower ({hc.lower_grade}) serves
                        </Text>
                        <Text
                          style={[styles.srvVal, { color: theme.badgeText }]}
                        >
                          {formatHandicapPoints(hc.lower_serving.higher)} /{" "}
                          {formatHandicapPoints(hc.lower_serving.lower)}
                        </Text>
                      </View>
                    </View>
                    <Pressable
                      onPress={() =>
                        handleJumpToFormula(
                          hc.table_used,
                          `${hc.higher_grade}:${hc.lower_grade}`
                        )
                      }
                      style={[
                        styles.jumpFormulaBtn,
                        { backgroundColor: theme.accent },
                      ]}
                    >
                      <Text style={styles.jumpFormulaText}>
                        View Row {hc.higher_grade}:{hc.lower_grade} in Formula
                        Table →
                      </Text>
                    </Pressable>
                  </>
                ) : (
                  <View style={styles.tbcBox}>
                    <Text style={styles.tbcText}>
                      {hc.reason ||
                        "One or both sides are TBC — confirm rating with the organiser before warm-up."}
                    </Text>
                  </View>
                )}
              </View>
            ) : null}
          </Card>
        )
      ) : null}

      {/* 3. OFFICIAL FORMULA TABLES (100% API-DRIVEN) */}
      {subTab === "formulas" ? (
        !ruleset ? (
          <EmptyState
            title="No Formula Tables"
            message={`${edition.name} does not include handicap formula tables.`}
          />
        ) : (
          <Card style={styles.sectionCard}>
            <View style={styles.formulaHeader}>
              <View style={{ flex: 1 }}>
                <Text style={styles.cardHeading}>{ruleset.name}</Text>
                <Text style={styles.formulaSub}>
                  Official {ruleset.year} ruleset loaded directly from API
                </Text>
              </View>
              {activeHighlightRow ? (
                <Pressable
                  onPress={() => setActiveHighlightRow(null)}
                  style={styles.clearHighlightBtn}
                >
                  <Text style={styles.clearHighlightText}>
                    Clear {activeHighlightRow}
                  </Text>
                </Pressable>
              ) : null}
            </View>

            {/* Table Selector */}
            <View style={styles.catRow}>
              {(
                [
                  {
                    id: "table1",
                    label: ruleset.mixed_uses_women_table
                      ? "Table 1 (Men)"
                      : "Table 1 (Men/Mix)",
                  },
                  {
                    id: "table2",
                    label: ruleset.mixed_uses_women_table
                      ? "Table 2 (Women/Mix)"
                      : "Table 2 (Women)",
                  },
                  { id: "table3", label: "Table 3 (Doubles)" },
                ] as const
              ).map((tb) => {
                const active = formulaTable === tb.id;
                return (
                  <Pressable
                    key={tb.id}
                    onPress={() => {
                      setFormulaTable(tb.id);
                      setActiveHighlightRow(null);
                    }}
                    style={[
                      styles.catPill,
                      active && {
                        backgroundColor: theme.accent,
                        borderColor: theme.accent,
                      },
                    ]}
                  >
                    <Text
                      style={[
                        styles.catPillText,
                        active && styles.catPillTextActive,
                      ]}
                    >
                      {tb.label}
                    </Text>
                  </Pressable>
                );
              })}
            </View>

            {formulaTable === "table3" ? (
              <View style={styles.exemptionBanner}>
                <Ionicons
                  name="warning-outline"
                  size={16}
                  color="#92400E"
                />
                <Text style={styles.exemptionText}>
                  {ruleset.mixed_uses_women_table
                    ? "Historic Ruleset (2003–2005): Mixed pairs combined their converted Mixed Ranks here and scored via Table 2 (Women & Mixed)."
                    : "Do NOT use Table 3 for Mixed Doubles — Mixed pairs carry a standalone Mixed rating used directly in Table 1."}
                </Text>
              </View>
            ) : null}

            {/* Quick Grade Filter */}
            <ScrollView
              horizontal
              showsHorizontalScrollIndicator={false}
              contentContainerStyle={styles.gradeFilterRow}
            >
              {["ALL", ...gradeScale].map((g) => {
                const active = gradeFilter === g;
                return (
                  <Pressable
                    key={g}
                    onPress={() => setGradeFilter(g)}
                    style={[
                      styles.gradeFilterChip,
                      active && {
                        backgroundColor: theme.primary,
                        borderColor: theme.primary,
                      },
                    ]}
                  >
                    <Text
                      style={[
                        styles.gradeFilterText,
                        active && styles.gradeFilterTextActive,
                      ]}
                    >
                      {g === "ALL" ? "All Grades" : g}
                    </Text>
                  </Pressable>
                );
              })}
            </ScrollView>

            {/* Table Header */}
            <View style={styles.tableWrap}>
              <View style={styles.tableHeadRow}>
                <Text style={[styles.thText, { flex: 1 }]}>
                  {formulaTable === "table3" ? "Pair Grades" : "Matchup"}
                </Text>
                {formulaTable === "table3" ? (
                  <Text style={[styles.thText, styles.thRight]}>
                    Combined Rating
                  </Text>
                ) : (
                  <>
                    <Text style={[styles.thText, styles.thNum]}>
                      Hi Serves
                    </Text>
                    <Text style={[styles.thText, styles.thNum]}>
                      Lo Serves
                    </Text>
                  </>
                )}
              </View>

              <ScrollView
                ref={formulaScrollRef}
                style={styles.tableScroll}
                nestedScrollEnabled
              >
                {sortedFormulaKeys.map((key) => {
                  const isHighlighted = activeHighlightRow === key;
                  if (formulaTable === "table3") {
                    const combined = ruleset.doubles_combined_table[key] ?? "—";
                    return (
                      <View
                        key={key}
                        style={[
                          styles.trRow,
                          isHighlighted && [
                            styles.trRowHighlighted,
                            { borderLeftColor: theme.accent },
                          ],
                        ]}
                      >
                        <Text style={[styles.tdMatchup, { flex: 1 }]}>
                          {key.replace(":", " + ")}
                        </Text>
                        <Text
                          style={[
                            styles.tdCombined,
                            { color: theme.badgeText },
                          ]}
                        >
                          {combined}
                        </Text>
                      </View>
                    );
                  }

                  const rawRow =
                    formulaTable === "table2"
                      ? ruleset.women_table[key]
                      : ruleset.men_mixed_table[key];
                  const row = asFormulaRow(rawRow);
                  if (!row) return null;

                  return (
                    <View
                      key={key}
                      style={[
                        styles.trRow,
                        isHighlighted && [
                          styles.trRowHighlighted,
                          { borderLeftColor: theme.accent },
                        ],
                      ]}
                    >
                      <Text style={[styles.tdMatchup, { flex: 1 }]}>
                        {key.replace(":", " vs ")}
                      </Text>
                      <Text style={[styles.tdNum, styles.thNum]}>
                        {formatHandicapPoints(row.higher_serving.higher)} /{" "}
                        {formatHandicapPoints(row.higher_serving.lower)}
                      </Text>
                      <Text style={[styles.tdNum, styles.thNum]}>
                        {formatHandicapPoints(row.lower_serving.higher)} /{" "}
                        {formatHandicapPoints(row.lower_serving.lower)}
                      </Text>
                    </View>
                  );
                })}
              </ScrollView>
            </View>
          </Card>
        )
      ) : null}

      {/* Grade Picker Modal */}
      <Modal
        visible={Boolean(gradePickerSlot)}
        transparent
        statusBarTranslucent
        navigationBarTranslucent
        animationType="fade"
        onRequestClose={() => setGradePickerSlot(null)}
      >
        <Pressable
          style={[
            styles.modalBackdrop,
            {
              paddingTop: Math.max(spacing.lg, insets.top + spacing.md),
              paddingBottom: Math.max(spacing.lg, insets.bottom + spacing.md),
              paddingLeft: Math.max(spacing.lg, insets.left + spacing.md),
              paddingRight: Math.max(spacing.lg, insets.right + spacing.md),
            },
          ]}
          onPress={() => setGradePickerSlot(null)}
        >
          <Pressable style={styles.modalCard} onPress={() => {}}>
            <View style={styles.modalHeader}>
              <Text style={styles.modalTitle}>Select Grade</Text>
              <Pressable onPress={() => setGradePickerSlot(null)}>
                <Ionicons name="close" size={20} color={colors.textSecondary} />
              </Pressable>
            </View>
            <View style={styles.gradeGrid}>
              {[...gradeScale, "TBC"].map((g) => (
                <Pressable
                  key={g}
                  onPress={() => {
                    if (!gradePickerSlot) return;
                    const setter =
                      gradePickerSlot.side === "a" ? setGradesA : setGradesB;
                    setter((prev) =>
                      gradePickerSlot.idx === 0
                        ? [g, prev[1]]
                        : [prev[0], g]
                    );
                    setGradePickerSlot(null);
                  }}
                  style={styles.gradeGridItem}
                >
                  <Text style={styles.gradeGridText}>{g}</Text>
                </Pressable>
              ))}
            </View>
          </Pressable>
        </Pressable>
      </Modal>

      {/* Player / Pair Picker Modal */}
      <Modal
        visible={Boolean(entryPickerSlot)}
        transparent
        statusBarTranslucent
        navigationBarTranslucent
        animationType="fade"
        onRequestClose={() => setEntryPickerSlot(null)}
      >
        <Pressable
          style={[
            styles.modalBackdrop,
            {
              paddingTop: Math.max(spacing.lg, insets.top + spacing.md),
              paddingBottom: Math.max(spacing.lg, insets.bottom + spacing.md),
              paddingLeft: Math.max(spacing.lg, insets.left + spacing.md),
              paddingRight: Math.max(spacing.lg, insets.right + spacing.md),
            },
          ]}
          onPress={() => setEntryPickerSlot(null)}
        >
          <Pressable style={styles.modalCard} onPress={() => {}}>
            <View style={styles.modalHeader}>
              <Text style={styles.modalTitle}>
                {calcDef.category === "mixed"
                  ? "Select Mixed Pair"
                  : "Select Player"}
              </Text>
              <Pressable onPress={() => setEntryPickerSlot(null)}>
                <Ionicons name="close" size={20} color={colors.textSecondary} />
              </Pressable>
            </View>

            <View style={[styles.searchBox, { marginBottom: spacing.sm }]}>
              <Ionicons name="search" size={16} color={colors.textMuted} />
              <TextInput
                value={entryPickerQuery}
                onChangeText={setEntryPickerQuery}
                placeholder="Search by name or grade..."
                placeholderTextColor={colors.textMuted}
                style={styles.searchInput}
              />
            </View>

            <ScrollView style={{ maxHeight: 340 }}>
              {filteredPickerEntries.map((entry) => (
                <Pressable
                  key={entry.id}
                  onPress={() => {
                    if (!entryPickerSlot) return;
                    const setter =
                      entryPickerSlot.side === "a"
                        ? setSelectedEntriesA
                        : setSelectedEntriesB;
                    setter((prev) => {
                      const next = [...prev];
                      next[entryPickerSlot.idx] = entry;
                      return next;
                    });
                    setEntryPickerSlot(null);
                  }}
                  style={styles.pickerOptionRow}
                >
                  <Text style={styles.pickerOptionName}>
                    {entry.display_label}
                  </Text>
                  <View
                    style={[
                      styles.gradeBadge,
                      entry.grade === "TBC"
                        ? styles.gradeBadgeTbc
                        : { backgroundColor: theme.accentSoft },
                    ]}
                  >
                    <Text
                      style={[
                        styles.gradeBadgeText,
                        entry.grade === "TBC"
                          ? styles.gradeBadgeTextTbc
                          : { color: theme.badgeText },
                      ]}
                    >
                      {entry.grade}
                    </Text>
                  </View>
                </Pressable>
              ))}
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
  subTabBar: {
    flexDirection: "row",
    gap: spacing.xs,
  },
  subTabBtn: {
    flex: 1,
    backgroundColor: colors.surface,
    borderWidth: 1,
    borderColor: colors.borderStrong,
    borderRadius: radii.md,
    paddingVertical: 9,
    alignItems: "center",
  },
  subTabText: {
    fontSize: 13,
    fontWeight: "700",
    color: colors.textSecondary,
  },
  subTabTextActive: {
    color: colors.white,
    fontWeight: "800",
  },
  sectionCard: {
    gap: spacing.md,
  },
  cardHeading: {
    fontSize: 17,
    fontWeight: "800",
    color: colors.text,
  },
  catRow: {
    flexDirection: "row",
    gap: spacing.xs,
  },
  catPill: {
    flex: 1,
    backgroundColor: colors.surfaceMuted,
    borderWidth: 1,
    borderColor: colors.border,
    borderRadius: radii.md,
    paddingVertical: 8,
    paddingHorizontal: 6,
    alignItems: "center",
  },
  catPillText: {
    fontSize: 12,
    fontWeight: "700",
    color: colors.textSecondary,
  },
  catPillTextActive: {
    color: colors.white,
    fontWeight: "800",
  },
  searchBox: {
    flexDirection: "row",
    alignItems: "center",
    gap: spacing.sm,
    borderWidth: 1,
    borderColor: colors.borderStrong,
    borderRadius: radii.md,
    paddingHorizontal: spacing.md,
    height: 40,
    backgroundColor: colors.surface,
  },
  searchInput: {
    flex: 1,
    fontSize: 14,
    color: colors.text,
    paddingVertical: 0,
  },
  rankingsList: {
    gap: 2,
  },
  ratingRow: {
    flexDirection: "row",
    alignItems: "center",
    justifyContent: "space-between",
    gap: spacing.sm,
    paddingVertical: 10,
    borderBottomWidth: 1,
    borderBottomColor: colors.surfaceMuted,
  },
  ratingRowLast: {
    borderBottomWidth: 0,
  },
  mixedNamesWrap: {
    flex: 1,
    flexDirection: "row",
    flexWrap: "wrap",
    alignItems: "center",
  },
  ratingName: {
    flex: 1,
    fontSize: 15,
    fontWeight: "600",
    color: colors.text,
  },
  ratingNameLink: {
    fontSize: 15,
    fontWeight: "700",
    color: colors.linkBlue,
  },
  ampText: {
    fontSize: 14,
    color: colors.textMuted,
  },
  gradeBadge: {
    paddingHorizontal: 9,
    paddingVertical: 3,
    borderRadius: radii.sm,
    minWidth: 32,
    alignItems: "center",
  },
  gradeBadgeText: {
    fontSize: 12,
    fontWeight: "800",
  },
  gradeBadgeTbc: {
    backgroundColor: colors.incompleteBg,
  },
  gradeBadgeTextTbc: {
    color: colors.incompleteText,
  },
  calcChipsRow: {
    gap: spacing.xs,
    paddingVertical: 2,
  },
  calcCatChip: {
    backgroundColor: colors.surfaceMuted,
    borderWidth: 1,
    borderColor: colors.border,
    borderRadius: radii.pill,
    paddingHorizontal: spacing.md,
    paddingVertical: 7,
  },
  calcCatText: {
    fontSize: 12,
    fontWeight: "700",
    color: colors.textSecondary,
  },
  calcCatTextActive: {
    color: colors.white,
  },
  modeToggleRow: {
    flexDirection: "row",
    alignItems: "center",
    justifyContent: "space-between",
    gap: spacing.sm,
  },
  modeLabel: {
    fontSize: 13,
    fontWeight: "700",
    color: colors.textMuted,
  },
  segmentWrap: {
    flexDirection: "row",
    backgroundColor: "#E2E8F0",
    borderRadius: radii.md,
    padding: 3,
    gap: 2,
  },
  segmentBtn: {
    paddingHorizontal: 12,
    paddingVertical: 5,
    borderRadius: radii.sm + 2,
  },
  segmentBtnActive: {
    backgroundColor: colors.surface,
  },
  segmentText: {
    fontSize: 12,
    fontWeight: "700",
    color: colors.textMuted,
  },
  segmentTextActive: {
    color: colors.text,
    fontWeight: "800",
  },
  sidesGrid: {
    flexDirection: "row",
    gap: spacing.sm,
  },
  sideBox: {
    flex: 1,
    gap: 6,
  },
  sideBoxLabel: {
    fontSize: 11,
    fontWeight: "800",
    color: colors.textMuted,
    letterSpacing: 0.5,
  },
  pickerBtn: {
    flexDirection: "row",
    alignItems: "center",
    justifyContent: "space-between",
    gap: 6,
    borderWidth: 1,
    borderColor: colors.borderStrong,
    borderRadius: radii.md,
    paddingHorizontal: spacing.sm + 2,
    paddingVertical: 10,
    backgroundColor: colors.bg,
  },
  pickerBtnVal: {
    fontSize: 14,
    fontWeight: "800",
    color: colors.text,
  },
  pickerBtnName: {
    flex: 1,
    fontSize: 13,
    fontWeight: "700",
    color: colors.text,
  },
  loadingRow: {
    flexDirection: "row",
    alignItems: "center",
    gap: spacing.sm,
    paddingVertical: spacing.sm,
  },
  loadingText: {
    fontSize: 13,
    color: colors.textMuted,
  },
  errorText: {
    fontSize: 13,
    fontWeight: "600",
    color: colors.danger,
  },
  hcResultCard: {
    borderRadius: radii.lg,
    borderWidth: 1,
    padding: spacing.md,
    gap: spacing.sm,
  },
  hcMetaRow: {
    flexDirection: "row",
    alignItems: "center",
    justifyContent: "space-between",
    gap: spacing.xs,
    flexWrap: "wrap",
  },
  hcResultTitle: {
    fontSize: 13,
    fontWeight: "800",
    textTransform: "uppercase",
    letterSpacing: 0.4,
  },
  exemptionBanner: {
    flexDirection: "row",
    alignItems: "flex-start",
    gap: 6,
    backgroundColor: colors.incompleteBg,
    borderWidth: 1,
    borderColor: "#FDE68A",
    borderRadius: radii.md,
    padding: spacing.sm,
  },
  exemptionText: {
    flex: 1,
    fontSize: 12,
    fontWeight: "600",
    color: "#92400E",
  },
  derivationBox: {
    backgroundColor: colors.surface,
    borderRadius: radii.md,
    borderWidth: 1,
    borderColor: colors.border,
    padding: spacing.sm,
    gap: 2,
  },
  derivationTitle: {
    fontSize: 11,
    fontWeight: "800",
    color: colors.textMuted,
    textTransform: "uppercase",
  },
  derivationText: {
    fontSize: 13,
    color: colors.textSecondary,
  },
  scoreGrid: {
    flexDirection: "row",
    gap: spacing.sm,
  },
  scoreCol: {
    flex: 1,
    backgroundColor: colors.surface,
    borderRadius: radii.md,
    padding: spacing.md,
    alignItems: "center",
    borderWidth: 1,
    borderColor: colors.border,
  },
  srvLabel: {
    fontSize: 12,
    fontWeight: "600",
    color: colors.textMuted,
    textAlign: "center",
  },
  srvVal: {
    fontSize: 18,
    fontWeight: "800",
    marginTop: 4,
    fontVariant: ["tabular-nums"],
  },
  jumpFormulaBtn: {
    borderRadius: radii.md,
    paddingVertical: 10,
    paddingHorizontal: spacing.md,
    alignItems: "center",
  },
  jumpFormulaText: {
    fontSize: 13,
    fontWeight: "800",
    color: colors.white,
  },
  tbcBox: {
    backgroundColor: colors.incompleteBg,
    borderRadius: radii.md,
    padding: spacing.md,
  },
  tbcText: {
    fontSize: 13,
    fontWeight: "600",
    color: "#92400E",
  },
  formulaHeader: {
    flexDirection: "row",
    alignItems: "flex-start",
    justifyContent: "space-between",
    gap: spacing.sm,
  },
  formulaSub: {
    fontSize: 12,
    fontWeight: "500",
    color: colors.textMuted,
    marginTop: 2,
  },
  clearHighlightBtn: {
    backgroundColor: colors.incompleteBg,
    borderRadius: radii.pill,
    paddingHorizontal: 10,
    paddingVertical: 4,
  },
  clearHighlightText: {
    fontSize: 11,
    fontWeight: "800",
    color: "#92400E",
  },
  gradeFilterRow: {
    gap: 6,
    paddingVertical: 2,
  },
  gradeFilterChip: {
    paddingHorizontal: 10,
    paddingVertical: 5,
    borderRadius: radii.pill,
    backgroundColor: colors.surfaceMuted,
    borderWidth: 1,
    borderColor: colors.border,
  },
  gradeFilterText: {
    fontSize: 12,
    fontWeight: "700",
    color: colors.textSecondary,
  },
  gradeFilterTextActive: {
    color: colors.white,
  },
  tableWrap: {
    borderWidth: 1,
    borderColor: colors.border,
    borderRadius: radii.md,
    overflow: "hidden",
  },
  tableHeadRow: {
    flexDirection: "row",
    alignItems: "center",
    backgroundColor: colors.surfaceMuted,
    paddingHorizontal: spacing.md,
    paddingVertical: 10,
    borderBottomWidth: 1,
    borderBottomColor: colors.border,
  },
  thText: {
    fontSize: 11,
    fontWeight: "800",
    color: colors.textMuted,
    textTransform: "uppercase",
    letterSpacing: 0.4,
  },
  thNum: {
    width: 96,
    textAlign: "right",
  },
  thRight: {
    textAlign: "right",
  },
  tableScroll: {
    maxHeight: 420,
  },
  trRow: {
    height: ROW_HEIGHT,
    flexDirection: "row",
    alignItems: "center",
    paddingHorizontal: spacing.md,
    borderBottomWidth: 1,
    borderBottomColor: colors.surfaceMuted,
  },
  trRowHighlighted: {
    backgroundColor: "#FEF3C7",
    borderLeftWidth: 4,
  },
  tdMatchup: {
    fontSize: 13,
    fontWeight: "700",
    color: colors.text,
  },
  tdNum: {
    fontSize: 13,
    fontWeight: "700",
    color: colors.textSecondary,
    fontVariant: ["tabular-nums"],
  },
  tdCombined: {
    fontSize: 15,
    fontWeight: "800",
    textAlign: "right",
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
    maxWidth: 420,
    backgroundColor: colors.surface,
    borderRadius: radii.lg,
    padding: spacing.lg,
  },
  modalHeader: {
    flexDirection: "row",
    alignItems: "center",
    justifyContent: "space-between",
    marginBottom: spacing.md,
  },
  modalTitle: {
    fontSize: 17,
    fontWeight: "800",
    color: colors.text,
  },
  gradeGrid: {
    flexDirection: "row",
    flexWrap: "wrap",
    gap: spacing.sm,
  },
  gradeGridItem: {
    width: "22%",
    paddingVertical: 12,
    borderRadius: radii.md,
    backgroundColor: colors.bg,
    borderWidth: 1,
    borderColor: colors.borderStrong,
    alignItems: "center",
  },
  gradeGridText: {
    fontSize: 16,
    fontWeight: "800",
    color: colors.text,
  },
  pickerOptionRow: {
    flexDirection: "row",
    alignItems: "center",
    justifyContent: "space-between",
    gap: spacing.sm,
    paddingVertical: 11,
    borderBottomWidth: 1,
    borderBottomColor: colors.surfaceMuted,
  },
  pickerOptionName: {
    flex: 1,
    fontSize: 14,
    fontWeight: "600",
    color: colors.text,
  },
});
