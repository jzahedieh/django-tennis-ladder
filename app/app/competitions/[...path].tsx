import { Ionicons } from "@expo/vector-icons";
import { useScreenQuery } from "../../src/hooks/useScreenQuery";
import { useLocalSearchParams, useRouter } from "expo-router";
import React, { useCallback, useEffect, useMemo, useState } from "react";
import {
  Modal,
  Pressable,
  ScrollView,
  StyleSheet,
  Text,
  View,
} from "react-native";
import { useSafeAreaInsets } from "react-native-safe-area-context";

import { apiClient, extractApiError } from "../../src/api/client";
import { useAuth } from "../../src/auth/AuthContext";
import { useCompetitions } from "../../src/competitions/CompetitionContext";
import { BrooksideRulesSection } from "../../src/components/competitions/BrooksideRulesSection";
import { ChampionshipRulesSection } from "../../src/components/competitions/ChampionshipRulesSection";
import { CompetitionDrawsSection } from "../../src/components/competitions/CompetitionDrawsSection";
import { CompetitionEnterResultScreen } from "../../src/components/competitions/CompetitionEnterResultScreen";
import { CompetitionOverviewSection } from "../../src/components/competitions/CompetitionOverviewSection";
import { CompetitionStatsScreen } from "../../src/components/competitions/CompetitionStatsScreen";
import { FinalsOrderOfPlaySection } from "../../src/components/competitions/FinalsOrderOfPlaySection";
import {
  Badge,
  Card,
  EmptyState,
  ErrorState,
  LoadingState,
  PageScroll,
} from "../../src/components/ui";
import { getCompetitionTheme } from "../../src/theme/competitionThemes";
import { colors, radii, spacing } from "../../src/theme/tokens";

type HubTab = "overview" | "draws" | "finals" | "rules";

function paramStr(v: string | string[] | undefined): string | null {
  const s = Array.isArray(v) ? v[0] : v;
  return s && s.trim() ? s.trim() : null;
}

function parsePathSegments(raw: string | string[] | undefined): string[] {
  const arr = Array.isArray(raw) ? raw : raw ? [raw] : [];
  return arr
    .flatMap((seg) => seg.split("/"))
    .map((s) => s.trim())
    .filter(Boolean);
}

export default function CompetitionRouteScreen() {
  const params = useLocalSearchParams<{ path?: string | string[] }>();
  const pathSegments = useMemo(
    () => parsePathSegments(params.path),
    [params.path]
  );
  const slug = pathSegments[0] ? decodeURIComponent(pathSegments[0]) : "";
  const secondSegment = pathSegments[1]
    ? decodeURIComponent(pathSegments[1]).toLowerCase()
    : "";

  if (slug && secondSegment === "stats") {
    return <CompetitionStatsScreen slug={slug} />;
  }
  if (slug && secondSegment === "enter") {
    return <CompetitionEnterResultScreen slug={slug} />;
  }
  return <CompetitionEditionHubScreen />;
}

function CompetitionEditionHubScreen() {
  const router = useRouter();
  const insets = useSafeAreaInsets();
  const { user } = useAuth();
  const { competitions } = useCompetitions();
  const params = useLocalSearchParams<{
    path?: string | string[];
    year?: string;
    tab?: string;
    draw?: string;
    formulaTable?: string;
    highlightRow?: string;
  }>();

  const pathSegments = useMemo(
    () => parsePathSegments(params.path),
    [params.path]
  );

  const slug = pathSegments[0] ? decodeURIComponent(pathSegments[0]) : "";
  const rawPathYear = pathSegments[1] ? decodeURIComponent(pathSegments[1]) : null;
  const pathYearStr = rawPathYear && /^\d{4}$/.test(rawPathYear) ? rawPathYear : null;
  const rawPathThird = pathSegments[2] ? decodeURIComponent(pathSegments[2]) : null;
  const pathIsFinals = rawPathThird?.toLowerCase() === "finals";
  const pathDraw = pathIsFinals ? null : rawPathThird;

  const queryYearStr = paramStr(params.year);
  const paramYearStr = pathYearStr ?? queryYearStr;
  const paramYear = paramYearStr ? Number(paramYearStr) : null;
  const paramDraw = pathDraw ?? paramStr(params.draw);
  const paramTab = pathIsFinals ? "finals" : pathDraw ? "draws" : paramStr(params.tab);

  const compMeta = useMemo(
    () => competitions.find((c) => c.slug === slug) ?? null,
    [competitions, slug]
  );

  const availableEditions = useMemo(
    () =>
      [...(compMeta?.editions ?? [])].sort((a, b) => b.year - a.year),
    [compMeta?.editions]
  );

  const defaultYear = useMemo(() => {
    if (paramYear && availableEditions.some((e) => e.year === paramYear)) {
      return paramYear;
    }
    const activePub = availableEditions.find(
      (e) => e.is_public && e.status === "active"
    );
    if (activePub) return activePub.year;
    const latestPub = availableEditions.find((e) => e.is_public);
    if (latestPub) return latestPub.year;
    const activeEd = availableEditions.find((e) => e.status === "active");
    if (activeEd) return activeEd.year;
    return availableEditions[0]?.year ?? paramYear ?? null;
  }, [paramYear, availableEditions]);

  const [selectedYear, setSelectedYear] = useState<number | null>(defaultYear);
  const [yearPickerOpen, setYearPickerOpen] = useState(false);

  const [activeTab, setActiveTab] = useState<HubTab>(() => {
    if (paramTab === "draws" || paramDraw) return "draws";
    if (paramTab === "finals") return "finals";
    if (paramTab === "rules") return "rules";
    return "overview";
  });
  const [focusedDrawSlug, setFocusedDrawSlug] = useState<string | null>(
    paramDraw
  );

  // Formula table deep-link state
  const [rulesSubTab, setRulesSubTab] = useState<
    "rankings" | "calculator" | "formulas"
  >("rankings");
  const [highlightTable, setHighlightTable] = useState<string | null>(
    paramStr(params.formulaTable)
  );
  const [highlightRowKey, setHighlightRowKey] = useState<string | null>(
    paramStr(params.highlightRow)
  );
  const [deepLinkNonce, setDeepLinkNonce] = useState(0);

  const buildCompetitionUrl = useCallback(
    (
      year: number,
      tab: HubTab,
      drawSlug?: string | null,
      extraQuery?: { formulaTable?: string | null; highlightRow?: string | null }
    ) => {
      const encodedSlug = encodeURIComponent(slug);
      let base = `/competitions/${encodedSlug}/${year}`;
      const query = new URLSearchParams();

      if (tab === "draws") {
        if (drawSlug) {
          base = `${base}/${encodeURIComponent(drawSlug)}`;
        } else {
          query.set("tab", "draws");
        }
      } else if (tab === "finals") {
        base = `${base}/finals`;
      } else if (tab === "rules") {
        query.set("tab", "rules");
        if (extraQuery?.formulaTable) {
          query.set("formulaTable", extraQuery.formulaTable);
        }
        if (extraQuery?.highlightRow) {
          query.set("highlightRow", extraQuery.highlightRow);
        }
      }

      const qs = query.toString();
      return qs ? `${base}?${qs}` : base;
    },
    [slug]
  );

  const replaceUrl = useCallback(
    (
      year: number | null,
      tab: HubTab,
      drawSlug?: string | null,
      extraQuery?: { formulaTable?: string | null; highlightRow?: string | null }
    ) => {
      if (!slug || !year) return;
      router.replace(buildCompetitionUrl(year, tab, drawSlug, extraQuery) as never);
    },
    [slug, router, buildCompetitionUrl]
  );

  // Reset selected year & tabs when switching competitions or URL params
  useEffect(() => {
    setSelectedYear(defaultYear);
  }, [slug, defaultYear]);

  useEffect(() => {
    if (paramTab === "draws" || paramDraw) setActiveTab("draws");
    else if (paramTab === "finals") setActiveTab("finals");
    else if (paramTab === "rules") setActiveTab("rules");
    else setActiveTab("overview");
  }, [slug, paramTab, paramDraw]);

  useEffect(() => {
    setFocusedDrawSlug(paramDraw);
  }, [slug, paramDraw]);

  // Canonicalize URLs missing the year segment or using legacy ?year= / ?draw= query params
  useEffect(() => {
    if (!slug || !selectedYear) return;
    const needsCanonicalize =
      !pathYearStr ||
      Number(pathYearStr) !== selectedYear ||
      Boolean(queryYearStr) ||
      Boolean(paramStr(params.draw));
    if (!needsCanonicalize) return;

    replaceUrl(selectedYear, activeTab, focusedDrawSlug, {
      formulaTable: highlightTable,
      highlightRow: highlightRowKey,
    });
  }, [
    slug,
    selectedYear,
    pathYearStr,
    queryYearStr,
    params.draw,
    activeTab,
    focusedDrawSlug,
    highlightTable,
    highlightRowKey,
    replaceUrl,
  ]);

  const editionQuery = useScreenQuery({
    queryKey: [
      "competition-edition",
      slug,
      selectedYear,
      user?.id ?? "anon",
    ],
    enabled: Boolean(slug && selectedYear),
    queryFn: async () => {
      if (!selectedYear) throw new Error("No edition selected.");
      const { data, error } = await apiClient.GET(
        "/v1/competitions/{slug}/{year}/",
        {
          params: { path: { slug, year: selectedYear } },
        }
      );
      if (error || !data) {
        throw new Error(
          extractApiError(error, "Could not load competition edition.")
        );
      }
      return data;
    },
  });

  const theme = getCompetitionTheme(
    slug,
    editionQuery.data?.competition_type ?? compMeta?.competition_type,
    editionQuery.data?.accent_color ?? compMeta?.accent_color
  );

  const edition = editionQuery.data ?? null;
  const showFinalsTab = Boolean(edition?.has_finals_schedule);
  const showRulesTab = Boolean(
    edition?.has_handicap_ruleset || edition?.rules_config
  );

  // Guard against staying on "rules" or "finals" tab when switching editions
  useEffect(() => {
    if (edition && !showRulesTab && activeTab === "rules") {
      setActiveTab("overview");
      replaceUrl(selectedYear, "overview", null);
    }
    if (edition && !showFinalsTab && activeTab === "finals") {
      setActiveTab("overview");
      replaceUrl(selectedYear, "overview", null);
    }
  }, [edition, showRulesTab, showFinalsTab, activeTab, selectedYear, replaceUrl]);

  const handleSelectTab = (tab: HubTab) => {
    setActiveTab(tab);
    if (tab === "draws") {
      replaceUrl(selectedYear, "draws", focusedDrawSlug);
    } else if (tab === "finals") {
      setFocusedDrawSlug(null);
      replaceUrl(selectedYear, "finals", null);
    } else if (tab === "rules") {
      replaceUrl(selectedYear, "rules", null, {
        formulaTable: highlightTable,
        highlightRow: highlightRowKey,
      });
    } else {
      setFocusedDrawSlug(null);
      replaceUrl(selectedYear, "overview", null);
    }
  };

  const handleOpenDraw = (drawSlug: string) => {
    setFocusedDrawSlug(drawSlug);
    setActiveTab("draws");
    replaceUrl(selectedYear, "draws", drawSlug);
  };

  const handleDrawChange = useCallback(
    (drawSlug: string) => {
      if (activeTab !== "draws") return;
      if (pathDraw === drawSlug && focusedDrawSlug === drawSlug) return;
      setFocusedDrawSlug(drawSlug);
      replaceUrl(selectedYear, "draws", drawSlug);
    },
    [activeTab, pathDraw, focusedDrawSlug, selectedYear, replaceUrl]
  );

  const handleJumpToFormula = (tableUsed: string, rowKey: string) => {
    setRulesSubTab("formulas");
    setHighlightTable(tableUsed);
    setHighlightRowKey(rowKey);
    setDeepLinkNonce((n) => n + 1);
    setActiveTab("rules");
    replaceUrl(selectedYear, "rules", null, {
      formulaTable: tableUsed,
      highlightRow: rowKey,
    });
  };

  return (
    <PageScroll>
      {/* Top Competition Hub Banner + Year Picker Pill */}
      <Card style={styles.hubHeaderCard}>
        <View style={styles.hubHeaderRow}>
          <View style={styles.hubTitleCol}>
            <View style={styles.hubTitleLine}>
              <View
                style={[styles.accentBar, { backgroundColor: theme.accent }]}
              />
              <Text style={styles.hubTitle} numberOfLines={1}>
                {edition?.competition_name ?? compMeta?.name ?? theme.name}
              </Text>
            </View>
            {compMeta?.description ? (
              <Text style={styles.hubSub} numberOfLines={2}>
                {compMeta.description}
              </Text>
            ) : null}
          </View>

          {selectedYear ? (
            <Pressable
              onPress={() => setYearPickerOpen(true)}
              style={[
                styles.yearPill,
                { backgroundColor: theme.primary },
              ]}
              accessibilityLabel="Select edition year"
            >
              <Text style={styles.yearPillText}>
                {selectedYear}
                {edition && !edition.is_public ? " · Draft" : ""}
              </Text>
              <Ionicons name="chevron-down" size={14} color={colors.white} />
            </Pressable>
          ) : null}
        </View>

        {edition && !edition.is_public ? (
          <View style={styles.draftBanner}>
            <Ionicons name="eye-off-outline" size={15} color="#B91C1C" />
            <Text style={styles.draftBannerText}>
              Unpublished Draft — only visible to organisers and admins. Club
              members cannot see this edition until it is published.
            </Text>
          </View>
        ) : null}

        {/* Sub-Navigation Segment Bar */}
        {edition ? (
          <View style={styles.tabRow}>
            {(
              [
                { id: "overview", label: "Overview" },
                { id: "draws", label: "Draws" },
                ...(showFinalsTab
                  ? [{ id: "finals" as const, label: "Finals Day" }]
                  : []),
                ...(showRulesTab
                  ? [
                      {
                        id: "rules" as const,
                        label: edition?.has_handicap_ruleset
                          ? "Ratings & Rules"
                          : "Rules & Format",
                      },
                    ]
                  : []),
              ] as const
            ).map((t) => {
              const active = activeTab === t.id;
              return (
                <Pressable
                  key={t.id}
                  onPress={() => handleSelectTab(t.id)}
                  style={[
                    styles.tabBtn,
                    active && {
                      backgroundColor: theme.accent,
                      borderColor: theme.accent,
                    },
                  ]}
                >
                  <Text
                    style={[styles.tabText, active && styles.tabTextActive]}
                  >
                    {t.label}
                  </Text>
                </Pressable>
              );
            })}
          </View>
        ) : null}
      </Card>

      {/* Body States */}
      {!selectedYear && competitions.length === 0 ? (
        <LoadingState label="Loading competitions..." />
      ) : !selectedYear ? (
        <EmptyState
          title="No Editions Published"
          message="There are no visible editions for this competition yet."
        />
      ) : editionQuery.isLoading ? (
        <LoadingState label={`Loading ${selectedYear} edition...`} />
      ) : editionQuery.error || !edition ? (
        <ErrorState
          message={
            (editionQuery.error as Error)?.message ||
            "Could not load competition edition."
          }
          onRetry={() => void editionQuery.refetch()}
        />
      ) : activeTab === "overview" ? (
        <CompetitionOverviewSection
          edition={edition}
          theme={theme}
          onOpenDraw={handleOpenDraw}
          onOpenFinals={
            showFinalsTab ? () => handleSelectTab("finals") : undefined
          }
          onOpenRules={
            showRulesTab
              ? () => {
                  setRulesSubTab("calculator");
                  setDeepLinkNonce((n) => n + 1);
                  setActiveTab("rules");
                  replaceUrl(selectedYear, "rules");
                }
              : undefined
          }
        />
      ) : activeTab === "draws" ? (
        <CompetitionDrawsSection
          edition={edition}
          theme={theme}
          initialDrawSlug={focusedDrawSlug}
          onDrawChange={handleDrawChange}
          onJumpToFormula={handleJumpToFormula}
        />
      ) : activeTab === "finals" ? (
        <FinalsOrderOfPlaySection
          edition={edition}
          theme={theme}
          onOpenDraw={handleOpenDraw}
        />
      ) : edition.has_handicap_ruleset ? (
        <BrooksideRulesSection
          edition={edition}
          theme={theme}
          initialSubTab={rulesSubTab}
          highlightTable={highlightTable}
          highlightRowKey={highlightRowKey}
          deepLinkNonce={deepLinkNonce}
        />
      ) : (
        <ChampionshipRulesSection edition={edition} theme={theme} />
      )}

      {/* Year Picker Modal */}
      <Modal
        visible={yearPickerOpen}
        transparent
        statusBarTranslucent
        navigationBarTranslucent
        animationType="fade"
        onRequestClose={() => setYearPickerOpen(false)}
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
          onPress={() => setYearPickerOpen(false)}
        >
          <Pressable style={styles.modalCard} onPress={() => {}}>
            <View style={styles.modalHeader}>
              <Text style={styles.modalTitle}>Select Edition Year</Text>
              <Pressable onPress={() => setYearPickerOpen(false)} hitSlop={8}>
                <Ionicons name="close" size={20} color={colors.textSecondary} />
              </Pressable>
            </View>
            <ScrollView style={{ maxHeight: 360 }}>
              {availableEditions.map((ed) => {
                const selected = ed.year === selectedYear;
                const statusBadgeLabel = !ed.is_public
                  ? "Unpublished Draft"
                  : ed.status.charAt(0).toUpperCase() + ed.status.slice(1);
                const statusBadgeVariant = !ed.is_public
                  ? "danger"
                  : ed.status === "active"
                  ? "green"
                  : ed.status === "completed"
                  ? "navy"
                  : ed.status === "upcoming"
                  ? "blue"
                  : "neutral";

                return (
                  <Pressable
                    key={ed.id}
                    onPress={() => {
                      setSelectedYear(ed.year);
                      setFocusedDrawSlug(null);
                      setYearPickerOpen(false);
                      replaceUrl(ed.year, activeTab, null);
                    }}
                    style={[
                      styles.yearOptionRow,
                      selected && {
                        backgroundColor: theme.accentSoft,
                        borderColor: theme.accent,
                      },
                    ]}
                  >
                    <View style={{ flex: 1 }}>
                      <Text style={styles.yearOptionTitle}>{ed.year}</Text>
                      <Text style={styles.yearOptionSub}>{ed.name}</Text>
                    </View>
                    <Badge
                      label={statusBadgeLabel}
                      variant={statusBadgeVariant}
                    />
                  </Pressable>
                );
              })}
            </ScrollView>
          </Pressable>
        </Pressable>
      </Modal>
    </PageScroll>
  );
}

const styles = StyleSheet.create({
  hubHeaderCard: {
    gap: spacing.md,
    padding: spacing.md,
  },
  hubHeaderRow: {
    flexDirection: "row",
    alignItems: "center",
    justifyContent: "space-between",
    gap: spacing.md,
  },
  hubTitleCol: {
    flex: 1,
    minWidth: 0,
    gap: 4,
  },
  hubTitleLine: {
    flexDirection: "row",
    alignItems: "center",
    gap: spacing.sm,
  },
  accentBar: {
    width: 4,
    height: 22,
    borderRadius: radii.pill,
  },
  hubTitle: {
    fontSize: 22,
    fontWeight: "800",
    color: colors.text,
    flexShrink: 1,
  },
  hubSub: {
    fontSize: 13,
    fontWeight: "500",
    color: colors.textMuted,
  },
  yearPill: {
    flexDirection: "row",
    alignItems: "center",
    gap: 4,
    paddingHorizontal: 12,
    paddingVertical: 8,
    borderRadius: radii.pill,
  },
  yearPillText: {
    fontSize: 14,
    fontWeight: "800",
    color: colors.white,
    fontVariant: ["tabular-nums"],
  },
  tabRow: {
    flexDirection: "row",
    gap: spacing.xs,
  },
  draftBanner: {
    flexDirection: "row",
    alignItems: "center",
    gap: 8,
    paddingHorizontal: 10,
    paddingVertical: 7,
    borderRadius: radii.md,
    borderWidth: 1,
    borderColor: "#FECACA",
    backgroundColor: "#FEF2F2",
  },
  draftBannerText: {
    flex: 1,
    fontSize: 12,
    fontWeight: "700",
    color: "#991B1B",
  },
  tabBtn: {
    flex: 1,
    backgroundColor: colors.surfaceMuted,
    borderWidth: 1,
    borderColor: colors.border,
    borderRadius: radii.md,
    paddingVertical: 9,
    alignItems: "center",
  },
  tabText: {
    fontSize: 13,
    fontWeight: "700",
    color: colors.textSecondary,
  },
  tabTextActive: {
    color: colors.white,
    fontWeight: "800",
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
    maxWidth: 400,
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
  yearOptionRow: {
    flexDirection: "row",
    alignItems: "center",
    justifyContent: "space-between",
    gap: spacing.sm,
    padding: spacing.md,
    borderRadius: radii.md,
    borderWidth: 1,
    borderColor: colors.border,
    marginBottom: spacing.sm,
  },
  yearOptionTitle: {
    fontSize: 17,
    fontWeight: "800",
    color: colors.text,
    fontVariant: ["tabular-nums"],
  },
  yearOptionSub: {
    fontSize: 12,
    fontWeight: "500",
    color: colors.textMuted,
    marginTop: 1,
  },
});
