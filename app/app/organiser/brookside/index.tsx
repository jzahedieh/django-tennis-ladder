import { Ionicons } from "@expo/vector-icons";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useLocalSearchParams, useRouter } from "expo-router";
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

import { apiClient, extractApiError } from "../../../src/api/client";
import type { OrganiserRatingRowOut } from "../../../src/api/types";
import { useAuth } from "../../../src/auth/AuthContext";
import { canAccessBrooksideOrganiser } from "../../../src/auth/roles";
import { DrawBuilderPanel } from "../../../src/components/organiser/DrawBuilderPanel";
import { EntriesImportPanel } from "../../../src/components/organiser/EntriesImportPanel";
import {
  FillInBlanksQueue,
  type QueueSubTab,
} from "../../../src/components/organiser/FillInBlanksQueue";
import { HandicapPreviewPanel } from "../../../src/components/organiser/HandicapPreviewPanel";
import { RatingsReviewTable } from "../../../src/components/organiser/RatingsReviewTable";
import {
  Badge,
  Button,
  Card,
  EmptyState,
  ErrorState,
  LoadingState,
  PageScroll,
} from "../../../src/components/ui";
import { BROOKSIDE_THEME } from "../../../src/theme/competitionThemes";
import { colors, radii, spacing } from "../../../src/theme/tokens";

type WorkspaceTab = "ratings" | "queue" | "entries" | "draws" | "preview";

const STATUS_OPTIONS = ["upcoming", "active", "completed", "archived"] as const;

function paramStr(v: string | string[] | undefined): string | null {
  const s = Array.isArray(v) ? v[0] : v;
  return s && s.trim() ? s.trim() : null;
}

export default function BrooksideOrganiserScreen() {
  const router = useRouter();
  const queryClient = useQueryClient();
  const { user, isHydrating } = useAuth();
  const params = useLocalSearchParams<{ year?: string; tab?: string }>();
  const isOrganiser = canAccessBrooksideOrganiser(user);

  const paramYearStr = paramStr(params.year);
  const paramYear = paramYearStr && /^\d{4}$/.test(paramYearStr)
    ? Number(paramYearStr)
    : null;
  const paramTab = paramStr(params.tab) as WorkspaceTab | null;

  const [selectedYear, setSelectedYear] = useState<number | null>(paramYear);
  const [activeTab, setActiveTab] = useState<WorkspaceTab>(
    paramTab &&
      ["ratings", "queue", "entries", "draws", "preview"].includes(paramTab)
      ? paramTab
      : "ratings"
  );
  const [queueSubTab, setQueueSubTab] = useState<QueueSubTab>("tbc");
  const [ratingsFocusCat, setRatingsFocusCat] = useState<
    "all" | "men" | "women" | "mixed" | undefined
  >(undefined);
  const [compareRow, setCompareRow] = useState<OrganiserRatingRowOut | null>(null);
  const [yearModalOpen, setYearModalOpen] = useState(false);
  const [newEditionOpen, setNewEditionOpen] = useState(false);
  const [newYearText, setNewYearText] = useState(
    String(new Date().getFullYear() + 1)
  );
  const [newNameText, setNewNameText] = useState("");
  const [newRulesetId, setNewRulesetId] = useState<number | null>(null);
  const [editionNotesDraft, setEditionNotesDraft] = useState("");
  const [notice, setNotice] = useState<{
    type: "ok" | "err";
    text: string;
  } | null>(null);

  const editionsQuery = useQuery({
    queryKey: ["organiser-brookside-editions", user?.id ?? "anon"],
    enabled: Boolean(isOrganiser),
    queryFn: async () => {
      const { data, error } = await apiClient.GET(
        "/v1/competitions/organiser/brookside/editions/"
      );
      if (error || !data) {
        throw new Error(
          extractApiError(error, "Could not load Brookside editions.")
        );
      }
      return data;
    },
  });

  const editions = editionsQuery.data?.editions ?? [];
  const rulesets = editionsQuery.data?.rulesets ?? [];

  useEffect(() => {
    if (rulesets.length > 0 && newRulesetId === null) {
      setNewRulesetId(rulesets[0].id);
    }
  }, [rulesets, newRulesetId]);

  useEffect(() => {
    if (editions.length === 0) return;
    if (paramYear && editions.some((e) => e.year === paramYear)) {
      setSelectedYear(paramYear);
      return;
    }
    if (selectedYear && editions.some((e) => e.year === selectedYear)) {
      return;
    }
    const activeEd =
      editions.find((e) => e.status === "upcoming") ??
      editions.find((e) => e.status === "active") ??
      editions[0];
    if (activeEd) {
      setSelectedYear(activeEd.year);
    }
  }, [editions, paramYear, selectedYear]);

  const workspaceQuery = useQuery({
    queryKey: [
      "organiser-brookside-workspace",
      selectedYear ?? 0,
      user?.id ?? "anon",
    ],
    enabled: Boolean(isOrganiser && selectedYear),
    queryFn: async () => {
      if (!selectedYear) throw new Error("No edition selected.");
      const { data, error } = await apiClient.GET(
        "/v1/competitions/organiser/brookside/{year}/workspace/",
        {
          params: { path: { year: selectedYear } },
        }
      );
      if (error || !data) {
        throw new Error(
          extractApiError(error, "Could not load organiser workspace.")
        );
      }
      return data;
    },
  });

  const workspace = workspaceQuery.data ?? null;

  useEffect(() => {
    if (workspace?.edition) {
      setEditionNotesDraft(workspace.edition.notes || "");
    }
  }, [workspace?.edition]);

  const refreshWorkspace = () => {
    void queryClient.invalidateQueries({
      queryKey: ["organiser-brookside-workspace", selectedYear ?? 0],
    });
    void queryClient.invalidateQueries({
      queryKey: ["organiser-brookside-editions"],
    });
    void queryClient.invalidateQueries({
      queryKey: ["competitions-list"],
    });
  };

  const updateEditionMutation = useMutation({
    mutationFn: async (body: {
      is_public?: boolean;
      status?: string;
      notes?: string;
      handicap_ruleset_id?: number | null;
    }) => {
      if (!selectedYear) throw new Error("No edition selected.");
      const { data, error } = await apiClient.PATCH(
        "/v1/competitions/organiser/brookside/{year}/",
        {
          params: { path: { year: selectedYear } },
          body,
        }
      );
      if (error || !data) {
        throw new Error(extractApiError(error, "Could not update edition."));
      }
      return data;
    },
    onSuccess: () => {
      setNotice({ type: "ok", text: "Edition settings updated." });
      refreshWorkspace();
    },
    onError: (err: Error) => {
      setNotice({ type: "err", text: err.message });
    },
  });

  const createEditionMutation = useMutation({
    mutationFn: async () => {
      const yr = Number(newYearText.trim());
      if (!Number.isInteger(yr) || yr < 1900 || yr > 2100) {
        throw new Error("Enter a valid 4-digit year.");
      }
      const { data, error } = await apiClient.POST(
        "/v1/competitions/organiser/brookside/editions/",
        {
          body: {
            year: yr,
            name: newNameText.trim() || null,
            status: "upcoming",
            is_public: false,
            handicap_ruleset_id: newRulesetId,
            notes: "",
          },
        }
      );
      if (error || !data) {
        throw new Error(extractApiError(error, "Could not create edition."));
      }
      return { year: yr };
    },
    onSuccess: (res) => {
      setNewEditionOpen(false);
      setNewNameText("");
      setSelectedYear(res.year);
      setNotice({
        type: "ok",
        text: `Created draft Brookside ${res.year} edition.`,
      });
      refreshWorkspace();
    },
    onError: (err: Error) => {
      setNotice({ type: "err", text: err.message });
    },
  });

  const selectedHealth = useMemo(
    () => editions.find((e) => e.year === selectedYear) ?? null,
    [editions, selectedYear]
  );

  if (isHydrating) {
    return (
      <PageScroll>
        <LoadingState label="Checking organiser permissions..." />
      </PageScroll>
    );
  }

  if (!user) {
    return (
      <PageScroll>
        <EmptyState
          title="Organiser Sign-In Required"
          message="Sign in with a brookside_organiser or admin account to access the Brookside Organiser workspace."
          action={
            <Button label="Log In" onPress={() => router.push("/login")} />
          }
        />
      </PageScroll>
    );
  }

  if (!isOrganiser) {
    return (
      <PageScroll>
        <EmptyState
          title="Organiser Access Required"
          message="This workspace is restricted to users with the brookside_organiser or admin role."
          action={
            <Button
              label="Back to Competitions"
              variant="secondary"
              onPress={() => router.push("/" as never)}
            />
          }
        />
      </PageScroll>
    );
  }

  return (
    <PageScroll>
      {/* Top Organiser Banner */}
      <Card
        style={[
          styles.headerCard,
          { borderTopWidth: 4, borderTopColor: BROOKSIDE_THEME.accent },
        ]}
      >
        <View style={styles.headerTopRow}>
          <View style={styles.headerTitleCol}>
            <View style={styles.titleLine}>
              <Badge label="ORGANISER WORKSPACE" variant="amber" />
              {workspace?.edition ? (
                <Badge
                  label={workspace.edition.is_public ? "Public" : "Draft"}
                  variant={workspace.edition.is_public ? "green" : "danger"}
                />
              ) : null}
            </View>
            <Text style={styles.pageTitle}>
              {workspace?.edition?.name ?? "Brookside Organiser"}
            </Text>
            <Text style={styles.pageSub}>
              Handicap rating suggestions, ClubSolution CSV import, and
              fill-in-the-blanks triage
            </Text>
          </View>

          <View style={styles.headerControls}>
            {selectedYear ? (
              <Pressable
                onPress={() => setYearModalOpen(true)}
                style={[
                  styles.yearPill,
                  { backgroundColor: BROOKSIDE_THEME.primary },
                ]}
              >
                <Text style={styles.yearPillText}>
                  Brookside {selectedYear}
                </Text>
                <Ionicons name="chevron-down" size={15} color={colors.white} />
              </Pressable>
            ) : null}
            <Button
              label="+ New Edition"
              size="sm"
              variant="outline"
              onPress={() => setNewEditionOpen(true)}
            />
            {workspace?.edition ? (
              <Button
                label="View Public Page →"
                size="sm"
                variant="secondary"
                onPress={() =>
                  router.push(
                    `/competitions/${encodeURIComponent(
                      workspace.edition.competition_slug
                    )}/${workspace.edition.year}` as never
                  )
                }
              />
            ) : null}
          </View>
        </View>

        {/* Quick Edition Metadata Controls */}
        {workspace?.edition ? (
          <View style={styles.editionSettingsBar}>
            <View style={styles.settingGroup}>
              <Text style={styles.settingLabel}>Visibility:</Text>
              <Pressable
                onPress={() =>
                  updateEditionMutation.mutate({
                    is_public: !workspace.edition.is_public,
                  })
                }
                style={[
                  styles.togglePill,
                  workspace.edition.is_public
                    ? styles.togglePublic
                    : styles.toggleDraft,
                ]}
              >
                <Text style={styles.togglePillText}>
                  {workspace.edition.is_public
                    ? "Public (click to make Draft)"
                    : "Draft only (click to Publish)"}
                </Text>
              </Pressable>
            </View>

            <View style={styles.settingGroup}>
              <Text style={styles.settingLabel}>Status:</Text>
              {STATUS_OPTIONS.map((st) => {
                const active = workspace.edition.status === st;
                return (
                  <Pressable
                    key={st}
                    onPress={() =>
                      updateEditionMutation.mutate({ status: st })
                    }
                    style={[
                      styles.statusChip,
                      active && styles.statusChipActive,
                    ]}
                  >
                    <Text
                      style={[
                        styles.statusChipText,
                        active && styles.statusChipTextActive,
                      ]}
                    >
                      {st}
                    </Text>
                  </Pressable>
                );
              })}
            </View>

            <View style={styles.notesRow}>
              <TextInput
                value={editionNotesDraft}
                onChangeText={setEditionNotesDraft}
                placeholder="Edition notes (shown on overview banner)..."
                placeholderTextColor={colors.textMuted}
                style={styles.notesInput}
              />
              <Button
                label="Save Notes"
                size="sm"
                variant="outline"
                loading={updateEditionMutation.isPending}
                onPress={() =>
                  updateEditionMutation.mutate({ notes: editionNotesDraft })
                }
              />
            </View>
          </View>
        ) : null}
      </Card>

      {notice ? (
        <Card
          style={[
            styles.noticeCard,
            notice.type === "err" ? styles.noticeErr : styles.noticeOk,
          ]}
        >
          <Text
            style={[
              styles.noticeText,
              {
                color:
                  notice.type === "err" ? colors.danger : colors.courtGreen,
              },
            ]}
          >
            {notice.text}
          </Text>
          <Pressable onPress={() => setNotice(null)} hitSlop={8}>
            <Ionicons name="close" size={16} color={colors.textMuted} />
          </Pressable>
        </Card>
      ) : null}

      {editionsQuery.isLoading || (selectedYear && workspaceQuery.isLoading) ? (
        <LoadingState label="Loading Brookside organiser workspace..." />
      ) : editionsQuery.error ? (
        <ErrorState
          message={(editionsQuery.error as Error).message}
          onRetry={() => void editionsQuery.refetch()}
        />
      ) : workspaceQuery.error || !workspace ? (
        <ErrorState
          message={
            (workspaceQuery.error as Error)?.message ||
            "Could not load organiser workspace."
          }
          onRetry={() => void workspaceQuery.refetch()}
        />
      ) : (
        <>
          {/* Clickable Health KPI Strip */}
          <View style={styles.kpiGrid}>
            <Pressable
              onPress={() => setActiveTab("ratings")}
              style={styles.kpiCard}
            >
              <Text style={styles.kpiValue}>
                {workspace.counts.rated_count} /{" "}
                {workspace.counts.total_ratings_rows}
              </Text>
              <Text style={styles.kpiLabel}>
                Rated ({workspace.counts.overridden_count} overridden)
              </Text>
            </Pressable>

            <Pressable
              onPress={() => {
                setQueueSubTab("tbc");
                setActiveTab("queue");
              }}
              style={[
                styles.kpiCard,
                workspace.counts.tbc_or_unrated_entrants > 0 &&
                  styles.kpiCardWarn,
              ]}
            >
              <Text style={styles.kpiValue}>
                {workspace.counts.tbc_or_unrated_entrants}
              </Text>
              <Text style={styles.kpiLabel}>TBC / Unrated Entrants</Text>
            </Pressable>

            <Pressable
              onPress={() => {
                setQueueSubTab("low_new");
                setActiveTab("queue");
              }}
              style={[
                styles.kpiCard,
                workspace.counts.low_or_new_players > 0 && styles.kpiCardWarn,
              ]}
            >
              <Text style={styles.kpiValue}>
                {workspace.counts.low_or_new_players}
              </Text>
              <Text style={styles.kpiLabel}>Low / New Players</Text>
            </Pressable>

            <Pressable
              onPress={() => {
                setQueueSubTab("matches");
                setActiveTab("queue");
              }}
              style={[
                styles.kpiCard,
                workspace.counts.unrecorded_matches +
                  workspace.counts.missing_score_matches >
                  0 && styles.kpiCardWarn,
              ]}
            >
              <Text style={styles.kpiValue}>
                {workspace.counts.unrecorded_matches} /{" "}
                {workspace.counts.missing_score_matches}
              </Text>
              <Text style={styles.kpiLabel}>
                Unplayed / Missing Scores
              </Text>
            </Pressable>

            <Pressable
              onPress={() => {
                setQueueSubTab("team");
                setActiveTab("queue");
              }}
              style={[
                styles.kpiCard,
                workspace.counts.missing_club_team > 0 && styles.kpiCardWarn,
              ]}
            >
              <Text style={styles.kpiValue}>
                {workspace.counts.missing_club_team}
              </Text>
              <Text style={styles.kpiLabel}>Team &amp; Gender Gaps</Text>
            </Pressable>
          </View>

          {/* Main Workspace Tabs */}
          <View style={styles.mainTabBar}>
            {(
              [
                { id: "ratings", label: "Ratings Review" },
                { id: "queue", label: "Fill-in-the-Blanks" },
                { id: "entries", label: "Entries & CSV" },
                { id: "draws", label: "Draw & Pairs" },
                { id: "preview", label: "Point Calc Preview" },
              ] as const
            ).map((t) => {
              const active = activeTab === t.id;
              return (
                <Pressable
                  key={t.id}
                  onPress={() => {
                    if (t.id !== "ratings") {
                      setRatingsFocusCat(undefined);
                    }
                    setActiveTab(t.id);
                  }}
                  style={[
                    styles.mainTabBtn,
                    active && {
                      backgroundColor: BROOKSIDE_THEME.accent,
                      borderColor: BROOKSIDE_THEME.accent,
                    },
                  ]}
                >
                  <Text
                    style={[
                      styles.mainTabText,
                      active && styles.mainTabTextActive,
                    ]}
                  >
                    {t.label}
                  </Text>
                </Pressable>
              );
            })}
          </View>

          {activeTab === "ratings" ? (
            <RatingsReviewTable
              year={workspace.edition.year}
              rows={workspace.ratings_review}
              gradeScale={workspace.handicap_ruleset?.grade_scale}
              initialCategory={ratingsFocusCat}
              onWorkspaceChanged={refreshWorkspace}
              onJumpToCompare={(row) => {
                setCompareRow(row);
                setActiveTab("preview");
              }}
              onOpenAddEntry={() => setActiveTab("entries")}
            />
          ) : activeTab === "queue" ? (
            <FillInBlanksQueue
              year={workspace.edition.year}
              initialSubTab={queueSubTab}
              ratingsReview={workspace.ratings_review}
              tbcEntrants={workspace.tbc_entrants}
              matchesQueue={workspace.matches_queue}
              missingTeamCompetitors={workspace.missing_team_competitors}
              draws={workspace.draws}
              gradeScale={workspace.handicap_ruleset?.grade_scale}
              onWorkspaceChanged={refreshWorkspace}
            />
          ) : activeTab === "entries" ? (
            <EntriesImportPanel
              year={workspace.edition.year}
              draws={workspace.draws}
              onWorkspaceChanged={refreshWorkspace}
            />
          ) : activeTab === "draws" ? (
            <DrawBuilderPanel
              year={workspace.edition.year}
              competitionSlug={workspace.edition.competition_slug}
              draws={workspace.draws}
              onWorkspaceChanged={refreshWorkspace}
              onOpenMixedRatings={() => {
                setRatingsFocusCat("mixed");
                setActiveTab("ratings");
              }}
            />
          ) : (
            <HandicapPreviewPanel
              ruleset={workspace.handicap_ruleset}
              ratingsReview={workspace.ratings_review}
              initialCompareRow={compareRow}
            />
          )}
        </>
      )}

      {/* Edition Year Switcher Modal */}
      <Modal
        visible={yearModalOpen}
        transparent
        animationType="fade"
        onRequestClose={() => setYearModalOpen(false)}
      >
        <Pressable
          style={styles.modalBackdrop}
          onPress={() => setYearModalOpen(false)}
        >
          <Pressable style={styles.modalCard} onPress={() => {}}>
            <View style={styles.modalHeader}>
              <Text style={styles.modalTitle}>Select Brookside Edition</Text>
              <Pressable onPress={() => setYearModalOpen(false)} hitSlop={8}>
                <Ionicons name="close" size={20} color={colors.textSecondary} />
              </Pressable>
            </View>
            <ScrollView style={{ maxHeight: 420 }}>
              {editions.map((ed) => {
                const selected = ed.year === selectedHealth?.year;
                const gaps =
                  ed.tbc_entrants_count +
                  ed.unplayed_matches_count +
                  ed.missing_scores_count;
                return (
                  <Pressable
                    key={ed.id}
                    onPress={() => {
                      setSelectedYear(ed.year);
                      setYearModalOpen(false);
                    }}
                    style={[
                      styles.editionOption,
                      selected && {
                        backgroundColor: BROOKSIDE_THEME.accentSoft,
                        borderColor: BROOKSIDE_THEME.accent,
                      },
                    ]}
                  >
                    <View style={{ flex: 1 }}>
                      <View style={styles.editionOptionTop}>
                        <Text style={styles.editionOptionYear}>{ed.year}</Text>
                        {!ed.is_public ? (
                          <Badge label="Draft" variant="danger" />
                        ) : null}
                        <Badge
                          label={ed.status}
                          variant={
                            ed.status === "active"
                              ? "green"
                              : ed.status === "upcoming"
                              ? "blue"
                              : "neutral"
                          }
                        />
                      </View>
                      <Text style={styles.editionOptionMeta}>
                        {ed.ratings_count} ratings · {ed.draws_count} draws ·{" "}
                        {gaps > 0
                          ? `${ed.tbc_entrants_count} TBC, ${ed.unplayed_matches_count} unplayed, ${ed.missing_scores_count} no-score`
                          : "Complete"}
                      </Text>
                    </View>
                  </Pressable>
                );
              })}
            </ScrollView>
          </Pressable>
        </Pressable>
      </Modal>

      {/* New Edition Modal */}
      <Modal
        visible={newEditionOpen}
        transparent
        animationType="fade"
        onRequestClose={() => setNewEditionOpen(false)}
      >
        <Pressable
          style={styles.modalBackdrop}
          onPress={() => setNewEditionOpen(false)}
        >
          <Pressable style={styles.modalCard} onPress={() => {}}>
            <View style={styles.modalHeader}>
              <Text style={styles.modalTitle}>Create Draft Brookside Edition</Text>
              <Pressable onPress={() => setNewEditionOpen(false)} hitSlop={8}>
                <Ionicons name="close" size={20} color={colors.textSecondary} />
              </Pressable>
            </View>

            <View style={styles.modalForm}>
              <Text style={styles.settingLabel}>Edition Year</Text>
              <TextInput
                value={newYearText}
                onChangeText={setNewYearText}
                keyboardType="numeric"
                placeholder="2027"
                style={styles.notesInput}
              />

              <Text style={styles.settingLabel}>Name (optional)</Text>
              <TextInput
                value={newNameText}
                onChangeText={setNewNameText}
                placeholder={`Brookside ${newYearText || "2027"}`}
                style={styles.notesInput}
              />

              {rulesets.length > 0 ? (
                <>
                  <Text style={styles.settingLabel}>Handicap Ruleset</Text>
                  <View style={styles.settingGroup}>
                    {rulesets.map((rs) => {
                      const active = newRulesetId === rs.id;
                      return (
                        <Pressable
                          key={rs.id}
                          onPress={() => setNewRulesetId(rs.id)}
                          style={[
                            styles.statusChip,
                            active && styles.statusChipActive,
                          ]}
                        >
                          <Text
                            style={[
                              styles.statusChipText,
                              active && styles.statusChipTextActive,
                            ]}
                          >
                            {rs.name} ({rs.year})
                          </Text>
                        </Pressable>
                      );
                    })}
                  </View>
                </>
              ) : null}

              <Button
                label="Create Draft Edition"
                loading={createEditionMutation.isPending}
                onPress={() => createEditionMutation.mutate()}
              />
            </View>
          </Pressable>
        </Pressable>
      </Modal>
    </PageScroll>
  );
}

const styles = StyleSheet.create({
  headerCard: {
    gap: spacing.md,
  },
  headerTopRow: {
    flexDirection: "row",
    flexWrap: "wrap",
    alignItems: "flex-start",
    justifyContent: "space-between",
    gap: spacing.md,
  },
  headerTitleCol: {
    flex: 1,
    minWidth: 240,
    gap: 4,
  },
  titleLine: {
    flexDirection: "row",
    flexWrap: "wrap",
    gap: 6,
  },
  pageTitle: {
    fontSize: 22,
    fontWeight: "800",
    color: colors.text,
  },
  pageSub: {
    fontSize: 13,
    fontWeight: "500",
    color: colors.textMuted,
  },
  headerControls: {
    flexDirection: "row",
    flexWrap: "wrap",
    alignItems: "center",
    gap: spacing.sm,
  },
  yearPill: {
    flexDirection: "row",
    alignItems: "center",
    gap: 6,
    paddingHorizontal: 14,
    paddingVertical: 8,
    borderRadius: radii.pill,
  },
  yearPillText: {
    fontSize: 14,
    fontWeight: "800",
    color: colors.white,
  },
  editionSettingsBar: {
    borderTopWidth: 1,
    borderTopColor: colors.border,
    paddingTop: spacing.md,
    gap: spacing.sm,
  },
  settingGroup: {
    flexDirection: "row",
    flexWrap: "wrap",
    alignItems: "center",
    gap: 6,
  },
  settingLabel: {
    fontSize: 12,
    fontWeight: "700",
    color: colors.textMuted,
    textTransform: "uppercase",
  },
  togglePill: {
    paddingHorizontal: 10,
    paddingVertical: 5,
    borderRadius: radii.sm,
    borderWidth: 1,
  },
  togglePublic: {
    backgroundColor: colors.winBg,
    borderColor: "#BBF7D0",
  },
  toggleDraft: {
    backgroundColor: colors.incompleteBg,
    borderColor: "#FDE68A",
  },
  togglePillText: {
    fontSize: 12,
    fontWeight: "800",
    color: colors.text,
  },
  statusChip: {
    paddingHorizontal: 10,
    paddingVertical: 4,
    borderRadius: radii.sm,
    borderWidth: 1,
    borderColor: colors.borderStrong,
    backgroundColor: colors.surfaceMuted,
  },
  statusChipActive: {
    backgroundColor: colors.navy,
    borderColor: colors.navy,
  },
  statusChipText: {
    fontSize: 12,
    fontWeight: "700",
    color: colors.textSecondary,
    textTransform: "capitalize",
  },
  statusChipTextActive: {
    color: colors.white,
  },
  notesRow: {
    flexDirection: "row",
    flexWrap: "wrap",
    alignItems: "center",
    gap: spacing.sm,
  },
  notesInput: {
    flex: 1,
    minWidth: 220,
    borderWidth: 1,
    borderColor: colors.borderStrong,
    borderRadius: radii.md,
    backgroundColor: colors.bg,
    paddingHorizontal: 10,
    paddingVertical: 7,
    fontSize: 13,
    color: colors.text,
  },
  noticeCard: {
    flexDirection: "row",
    alignItems: "center",
    justifyContent: "space-between",
    gap: spacing.sm,
    paddingVertical: spacing.sm,
  },
  noticeOk: {
    backgroundColor: colors.winBg,
    borderColor: "#BBF7D0",
  },
  noticeErr: {
    backgroundColor: colors.dangerSoft,
    borderColor: "#FECACA",
  },
  noticeText: {
    flex: 1,
    fontSize: 13,
    fontWeight: "700",
  },
  kpiGrid: {
    flexDirection: "row",
    flexWrap: "wrap",
    gap: spacing.sm,
  },
  kpiCard: {
    flex: 1,
    minWidth: 150,
    backgroundColor: colors.surface,
    borderRadius: radii.md,
    borderWidth: 1,
    borderColor: colors.border,
    padding: spacing.md,
    gap: 2,
  },
  kpiCardWarn: {
    borderColor: "#FCD34D",
    backgroundColor: "#FFFBEB",
  },
  kpiValue: {
    fontSize: 20,
    fontWeight: "800",
    color: colors.text,
    fontVariant: ["tabular-nums"],
  },
  kpiLabel: {
    fontSize: 12,
    fontWeight: "700",
    color: colors.textMuted,
  },
  mainTabBar: {
    flexDirection: "row",
    flexWrap: "wrap",
    gap: spacing.xs,
  },
  mainTabBtn: {
    flex: 1,
    minWidth: 135,
    paddingVertical: 10,
    paddingHorizontal: spacing.md,
    borderRadius: radii.md,
    borderWidth: 1,
    borderColor: colors.borderStrong,
    backgroundColor: colors.surface,
    alignItems: "center",
  },
  mainTabText: {
    fontSize: 14,
    fontWeight: "700",
    color: colors.textSecondary,
  },
  mainTabTextActive: {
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
    maxWidth: 460,
    backgroundColor: colors.surface,
    borderRadius: radii.lg,
    padding: spacing.lg,
    gap: spacing.md,
  },
  modalHeader: {
    flexDirection: "row",
    alignItems: "center",
    justifyContent: "space-between",
  },
  modalTitle: {
    fontSize: 17,
    fontWeight: "800",
    color: colors.text,
  },
  modalForm: {
    gap: spacing.sm,
  },
  editionOption: {
    padding: spacing.md,
    borderRadius: radii.md,
    borderWidth: 1,
    borderColor: colors.border,
    marginBottom: spacing.xs,
  },
  editionOptionTop: {
    flexDirection: "row",
    alignItems: "center",
    gap: 6,
  },
  editionOptionYear: {
    fontSize: 17,
    fontWeight: "800",
    color: colors.text,
  },
  editionOptionMeta: {
    fontSize: 12,
    fontWeight: "500",
    color: colors.textMuted,
    marginTop: 2,
  },
});
