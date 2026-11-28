import { Ionicons } from "@expo/vector-icons";
import { useQuery } from "@tanstack/react-query";
import { useLocalSearchParams } from "expo-router";
import React, { useEffect, useMemo, useState } from "react";
import {
  Modal,
  Pressable,
  ScrollView,
  StyleSheet,
  Text,
  View,
} from "react-native";

import { apiClient, extractApiError } from "../../../src/api/client";
import { useAuth } from "../../../src/auth/AuthContext";
import { useCompetitions } from "../../../src/competitions/CompetitionContext";
import { BrooksideRulesSection } from "../../../src/components/competitions/BrooksideRulesSection";
import { CompetitionDrawsSection } from "../../../src/components/competitions/CompetitionDrawsSection";
import { CompetitionOverviewSection } from "../../../src/components/competitions/CompetitionOverviewSection";
import {
  Badge,
  Card,
  EmptyState,
  ErrorState,
  LoadingState,
  PageScroll,
} from "../../../src/components/ui";
import { getCompetitionTheme } from "../../../src/theme/competitionThemes";
import { colors, radii, spacing } from "../../../src/theme/tokens";

type HubTab = "overview" | "draws" | "rules";

function paramStr(v: string | string[] | undefined): string | null {
  const s = Array.isArray(v) ? v[0] : v;
  return s && s.trim() ? s.trim() : null;
}

export default function CompetitionHubScreen() {
  const { user } = useAuth();
  const { competitions } = useCompetitions();
  const params = useLocalSearchParams<{
    slug: string;
    year?: string;
    tab?: string;
    draw?: string;
    formulaTable?: string;
    highlightRow?: string;
  }>();

  const slug = paramStr(params.slug) ?? "";
  const paramYearStr = paramStr(params.year);
  const paramYear = paramYearStr ? Number(paramYearStr) : null;
  const paramTab = paramStr(params.tab);
  const paramDraw = paramStr(params.draw);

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
    const activeEd = availableEditions.find((e) => e.status === "active");
    if (activeEd) return activeEd.year;
    return availableEditions[0]?.year ?? paramYear ?? null;
  }, [paramYear, availableEditions]);

  const [selectedYear, setSelectedYear] = useState<number | null>(defaultYear);
  const [yearPickerOpen, setYearPickerOpen] = useState(false);

  const [activeTab, setActiveTab] = useState<HubTab>(() => {
    if (paramTab === "draws") return "draws";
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

  // Reset selected year & tabs when switching competitions or URL query params
  useEffect(() => {
    setSelectedYear(defaultYear);
  }, [slug, defaultYear]);

  useEffect(() => {
    if (paramTab === "draws") setActiveTab("draws");
    else if (paramTab === "rules") setActiveTab("rules");
    else if (!paramTab) setActiveTab("overview");
  }, [slug, paramTab]);

  useEffect(() => {
    if (paramDraw) {
      setFocusedDrawSlug(paramDraw);
    }
  }, [paramDraw]);

  const editionQuery = useQuery({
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
  const showRulesTab = Boolean(edition?.has_handicap_ruleset);

  // Guard against staying on "rules" tab when switching to a non-handicap edition/competition
  useEffect(() => {
    if (edition && !edition.has_handicap_ruleset && activeTab === "rules") {
      setActiveTab("overview");
    }
  }, [edition, activeTab]);

  const handleOpenDraw = (drawSlug: string) => {
    setFocusedDrawSlug(drawSlug);
    setActiveTab("draws");
  };

  const handleJumpToFormula = (tableUsed: string, rowKey: string) => {
    setRulesSubTab("formulas");
    setHighlightTable(tableUsed);
    setHighlightRowKey(rowKey);
    setDeepLinkNonce((n) => n + 1);
    setActiveTab("rules");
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
              <Text style={styles.yearPillText}>{selectedYear}</Text>
              <Ionicons name="chevron-down" size={14} color={colors.white} />
            </Pressable>
          ) : null}
        </View>

        {/* Sub-Navigation Segment Bar */}
        {edition ? (
          <View style={styles.tabRow}>
            {(
              [
                { id: "overview", label: "Overview" },
                { id: "draws", label: "Draws" },
                ...(showRulesTab
                  ? [{ id: "rules" as const, label: "Ratings & Rules" }]
                  : []),
              ] as const
            ).map((t) => {
              const active = activeTab === t.id;
              return (
                <Pressable
                  key={t.id}
                  onPress={() => setActiveTab(t.id)}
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
          onOpenRules={
            showRulesTab
              ? () => {
                  setRulesSubTab("calculator");
                  setDeepLinkNonce((n) => n + 1);
                  setActiveTab("rules");
                }
              : undefined
          }
        />
      ) : activeTab === "draws" ? (
        <CompetitionDrawsSection
          edition={edition}
          theme={theme}
          initialDrawSlug={focusedDrawSlug}
          onJumpToFormula={handleJumpToFormula}
        />
      ) : (
        <BrooksideRulesSection
          edition={edition}
          theme={theme}
          initialSubTab={rulesSubTab}
          highlightTable={highlightTable}
          highlightRowKey={highlightRowKey}
          deepLinkNonce={deepLinkNonce}
        />
      )}

      {/* Year Picker Modal */}
      <Modal
        visible={yearPickerOpen}
        transparent
        animationType="fade"
        onRequestClose={() => setYearPickerOpen(false)}
      >
        <Pressable
          style={styles.modalBackdrop}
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
                const statusBadgeVariant =
                  ed.status === "active"
                    ? "green"
                    : ed.status === "completed"
                    ? "navy"
                    : "neutral";

                return (
                  <Pressable
                    key={ed.id}
                    onPress={() => {
                      setSelectedYear(ed.year);
                      setFocusedDrawSlug(null);
                      setYearPickerOpen(false);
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
                      label={
                        ed.status.charAt(0).toUpperCase() + ed.status.slice(1)
                      }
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
