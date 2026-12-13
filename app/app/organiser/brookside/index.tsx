import { Ionicons } from "@expo/vector-icons";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useLocalSearchParams, useRouter } from "expo-router";
import React, { useEffect, useMemo, useState } from "react";
import {
  Modal,
  Platform,
  Pressable,
  ScrollView,
  StyleSheet,
  Text,
  TextInput,
  View,
} from "react-native";

import { apiClient, extractApiError } from "../../../src/api/client";
import { getWebBaseUrl } from "../../../src/api/config";
import { useAuth } from "../../../src/auth/AuthContext";
import { canAccessBrooksideOrganiser } from "../../../src/auth/roles";
import { DrawBuilderPanel } from "../../../src/components/organiser/DrawBuilderPanel";
import { EntriesImportPanel } from "../../../src/components/organiser/EntriesImportPanel";
import { HandicapPreviewPanel } from "../../../src/components/organiser/HandicapPreviewPanel";
import { MatchesSheetPanel } from "../../../src/components/organiser/MatchesSheetPanel";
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
import { openExternalUrl } from "../../../src/constants/legal";
import { BROOKSIDE_THEME } from "../../../src/theme/competitionThemes";
import { colors, radii, spacing } from "../../../src/theme/tokens";

type WorkspaceTab = "ratings" | "entries" | "draws" | "matches" | "preview";

const STATUS_OPTIONS = ["upcoming", "active", "completed", "archived"] as const;

function resolveInitialTab(paramTab?: string | null): WorkspaceTab {
  if (paramTab === "queue" || paramTab === "matches") return "matches";
  if (
    paramTab === "ratings" ||
    paramTab === "entries" ||
    paramTab === "draws" ||
    paramTab === "preview"
  ) {
    return paramTab;
  }
  return "ratings";
}

function paramStr(v: string | string[] | undefined): string | null {
  const s = Array.isArray(v) ? v[0] : v;
  return s && s.trim() ? s.trim() : null;
}

export default function BrooksideOrganiserScreen() {
  if (Platform.OS !== "web") {
    return <OrganiserWebOnlyNotice />;
  }
  return <BrooksideOrganiserWebWorkspace />;
}

function OrganiserWebOnlyNotice() {
  const router = useRouter();
  const params = useLocalSearchParams<{ year?: string }>();
  const yearParam = paramStr(params.year);
  const year = yearParam && /^\d{4}$/.test(yearParam) ? yearParam : null;
  const webUrl = `${getWebBaseUrl()}/organiser/brookside${
    year ? `?year=${year}` : ""
  }`;

  return (
    <PageScroll>
      <EmptyState
        title="Desktop Web Organiser Workspace"
        message="Full Brookside tournament setup (CSV import, ratings spreadsheet, partner draws, and brackets) is available on the desktop website. On mobile, you can record or edit match results directly by tapping any match in Brookside Draws."
        action={
          <View style={styles.nativeFallbackActions}>
            <Button
              label="Open Brookside Draws"
              onPress={() => router.replace("/competitions/brookside" as never)}
            />
            <Button
              label="Open on Web ↗"
              variant="outline"
              onPress={() => openExternalUrl(webUrl)}
            />
          </View>
        }
      />
    </PageScroll>
  );
}

function BrooksideOrganiserWebWorkspace() {
  const router = useRouter();
  const queryClient = useQueryClient();
  const { user, isHydrating } = useAuth();
  const params = useLocalSearchParams<{ year?: string; tab?: string }>();
  const isOrganiser = canAccessBrooksideOrganiser(user);

  const paramYearStr = paramStr(params.year);
  const paramYear = paramYearStr && /^\d{4}$/.test(paramYearStr)
    ? Number(paramYearStr)
    : null;
  const paramTab = paramStr(params.tab);

  const [selectedYear, setSelectedYear] = useState<number | null>(paramYear);
  const [activeTab, setActiveTab] = useState<WorkspaceTab>(() =>
    resolveInitialTab(paramTab)
  );
  const [ratingsFocusCat, setRatingsFocusCat] = useState<
    "men" | "women" | "mixed" | undefined
  >(undefined);
  const [yearModalOpen, setYearModalOpen] = useState(false);
  const [editionModalOpen, setEditionModalOpen] = useState(false);
  const [newEditionOpen, setNewEditionOpen] = useState(false);
  const [newYearText, setNewYearText] = useState(
    String(new Date().getFullYear() + 1)
  );
  const [newNameText, setNewNameText] = useState("");
  const [newRulesetId, setNewRulesetId] = useState<number | null>(null);
  const [newStartDate, setNewStartDate] = useState("");
  const [newEndDate, setNewEndDate] = useState("");
  const [newFinalsDate, setNewFinalsDate] = useState("");
  const [startDateDraft, setStartDateDraft] = useState("");
  const [endDateDraft, setEndDateDraft] = useState("");
  const [finalsDateDraft, setFinalsDateDraft] = useState("");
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
      setStartDateDraft(workspace.edition.start_date || "");
      setEndDateDraft(workspace.edition.end_date || "");
      setFinalsDateDraft(workspace.edition.finals_date || "");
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
      start_date?: string | null;
      end_date?: string | null;
      finals_date?: string | null;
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
            start_date: newStartDate.trim() || null,
            end_date: newEndDate.trim() || null,
            finals_date: newFinalsDate.trim() || null,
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
      setNewStartDate("");
      setNewEndDate("");
      setNewFinalsDate("");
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

  const matchesGapCount = useMemo(
    () =>
      workspace
        ? workspace.matches_queue.filter(
            (m) => !m.winner_id || !(m.raw_score ?? "").trim()
          ).length
        : 0,
    [workspace]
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
      {/* Compact Single-Row Top Toolbar */}
      <Card
        style={[
          styles.toolbarCard,
          { borderTopWidth: 3, borderTopColor: BROOKSIDE_THEME.accent },
        ]}
      >
        <View style={styles.toolbarRow}>
          <View style={styles.toolbarLeft}>
            <Pressable
              onPress={() => setYearModalOpen(true)}
              style={[
                styles.yearPill,
                { backgroundColor: BROOKSIDE_THEME.primary },
              ]}
            >
              <Text style={styles.yearPillText}>
                Brookside {selectedYear ?? "—"}
              </Text>
              <Ionicons name="chevron-down" size={14} color={colors.white} />
            </Pressable>

            {workspace?.edition ? (
              <Pressable
                onPress={() =>
                  updateEditionMutation.mutate({
                    is_public: !workspace.edition.is_public,
                  })
                }
                style={[
                  styles.visPill,
                  workspace.edition.is_public
                    ? styles.togglePublic
                    : styles.toggleDraft,
                ]}
              >
                <Text style={styles.visPillText}>
                  {workspace.edition.is_public ? "Public" : "Draft"}
                </Text>
              </Pressable>
            ) : null}

            <View style={styles.tabStrip}>
              {(
                [
                  { id: "ratings", label: "Ratings" },
                  { id: "entries", label: "Import" },
                  { id: "draws", label: "Draw" },
                  {
                    id: "matches",
                    label: "Matches",
                    badgeCount: matchesGapCount,
                  },
                  { id: "preview", label: "Calc" },
                ] as Array<{
                  id: WorkspaceTab;
                  label: string;
                  badgeCount?: number;
                }>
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
                      styles.tabPill,
                      active && {
                        backgroundColor: BROOKSIDE_THEME.accent,
                        borderColor: BROOKSIDE_THEME.accent,
                      },
                    ]}
                  >
                    <Text
                      style={[
                        styles.tabPillText,
                        active && styles.tabPillTextActive,
                      ]}
                    >
                      {t.label}
                    </Text>
                    {t.badgeCount && t.badgeCount > 0 ? (
                      <View
                        style={[
                          styles.tabBadge,
                          active && { backgroundColor: "rgba(255,255,255,0.22)" },
                        ]}
                      >
                        <Text
                          style={[
                            styles.tabBadgeText,
                            active && { color: colors.white },
                          ]}
                        >
                          {t.badgeCount}
                        </Text>
                      </View>
                    ) : null}
                  </Pressable>
                );
              })}
            </View>
          </View>

          <View style={styles.toolbarRight}>
            <Pressable
              onPress={() => setEditionModalOpen(true)}
              style={styles.iconActionBtn}
            >
              <Ionicons
                name="settings-outline"
                size={14}
                color={colors.textSecondary}
              />
              <Text style={styles.iconActionText}>Edition</Text>
            </Pressable>

            {workspace?.edition ? (
              <Pressable
                onPress={() =>
                  router.push(
                    `/competitions/${encodeURIComponent(
                      workspace.edition.competition_slug
                    )}/${workspace.edition.year}` as never
                  )
                }
                style={styles.iconActionBtn}
              >
                <Text style={styles.iconActionText}>Live →</Text>
              </Pressable>
            ) : null}
          </View>
        </View>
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
          {activeTab === "ratings" ? (
            <RatingsReviewTable
              year={workspace.edition.year}
              rows={workspace.ratings_review}
              missingTeamCompetitors={workspace.missing_team_competitors}
              tbcEntrants={workspace.tbc_entrants}
              gradeScale={workspace.handicap_ruleset?.grade_scale}
              initialCategory={ratingsFocusCat}
              onWorkspaceChanged={refreshWorkspace}
              onOpenImport={() => setActiveTab("entries")}
              onOpenDraw={() => setActiveTab("draws")}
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
              edition={workspace.edition}
              draws={workspace.draws}
              onWorkspaceChanged={refreshWorkspace}
              onOpenMixedRatings={() => {
                setRatingsFocusCat("mixed");
                setActiveTab("ratings");
              }}
            />
          ) : activeTab === "matches" ? (
            <MatchesSheetPanel
              year={workspace.edition.year}
              matchesQueue={workspace.matches_queue}
              draws={workspace.draws}
              onWorkspaceChanged={refreshWorkspace}
            />
          ) : (
            <HandicapPreviewPanel
              ruleset={workspace.handicap_ruleset}
              ratingsReview={workspace.ratings_review}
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

      {/* Edition Settings Modal */}
      <Modal
        visible={editionModalOpen}
        transparent
        animationType="fade"
        onRequestClose={() => setEditionModalOpen(false)}
      >
        <Pressable
          style={styles.modalBackdrop}
          onPress={() => setEditionModalOpen(false)}
        >
          <Pressable style={styles.modalCard} onPress={() => {}}>
            <View style={styles.modalHeader}>
              <Text style={styles.modalTitle}>
                {workspace?.edition?.name ?? "Edition Settings"}
              </Text>
              <Pressable onPress={() => setEditionModalOpen(false)} hitSlop={8}>
                <Ionicons name="close" size={20} color={colors.textSecondary} />
              </Pressable>
            </View>

            {workspace?.edition ? (
              <View style={styles.modalForm}>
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

                <Text style={styles.settingLabel}>Status</Text>
                <View style={styles.settingGroup}>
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

                <Text style={styles.settingLabel}>Tournament Dates</Text>
                {Platform.OS === "web" ? (
                  <View style={styles.datesRow}>
                    <View style={styles.dateCol}>
                      <Text style={styles.dateFieldLabel}>From</Text>
                      <input
                        type="date"
                        value={startDateDraft}
                        onChange={(e) => {
                          const v = e.target.value;
                          setStartDateDraft(v);
                          updateEditionMutation.mutate({ start_date: v || null });
                        }}
                        style={webDateInputStyle}
                      />
                    </View>
                    <View style={styles.dateCol}>
                      <Text style={styles.dateFieldLabel}>To</Text>
                      <input
                        type="date"
                        value={endDateDraft}
                        onChange={(e) => {
                          const v = e.target.value;
                          setEndDateDraft(v);
                          updateEditionMutation.mutate({ end_date: v || null });
                        }}
                        style={webDateInputStyle}
                      />
                    </View>
                    <View style={styles.dateCol}>
                      <Text style={styles.dateFieldLabel}>Finals Day</Text>
                      <input
                        type="date"
                        value={finalsDateDraft}
                        onChange={(e) => {
                          const v = e.target.value;
                          setFinalsDateDraft(v);
                          updateEditionMutation.mutate({ finals_date: v || null });
                        }}
                        style={webDateInputStyle}
                      />
                    </View>
                  </View>
                ) : (
                  <View style={styles.datesRow}>
                    <View style={styles.dateCol}>
                      <Text style={styles.dateFieldLabel}>From</Text>
                      <TextInput
                        value={startDateDraft}
                        onChangeText={setStartDateDraft}
                        placeholder="YYYY-MM-DD"
                        style={styles.notesInput}
                      />
                    </View>
                    <View style={styles.dateCol}>
                      <Text style={styles.dateFieldLabel}>To</Text>
                      <TextInput
                        value={endDateDraft}
                        onChangeText={setEndDateDraft}
                        placeholder="YYYY-MM-DD"
                        style={styles.notesInput}
                      />
                    </View>
                    <View style={styles.dateCol}>
                      <Text style={styles.dateFieldLabel}>Finals Day</Text>
                      <TextInput
                        value={finalsDateDraft}
                        onChangeText={setFinalsDateDraft}
                        placeholder="YYYY-MM-DD"
                        style={styles.notesInput}
                      />
                    </View>
                  </View>
                )}

                <Text style={styles.settingLabel}>Edition Notes</Text>
                <TextInput
                  value={editionNotesDraft}
                  onChangeText={setEditionNotesDraft}
                  placeholder="Shown on overview banner..."
                  placeholderTextColor={colors.textMuted}
                  style={styles.notesInput}
                />
                <Button
                  label="Save Notes & Dates"
                  size="sm"
                  variant="outline"
                  loading={updateEditionMutation.isPending}
                  onPress={() =>
                    updateEditionMutation.mutate({
                      notes: editionNotesDraft,
                      start_date: startDateDraft.trim() || null,
                      end_date: endDateDraft.trim() || null,
                      finals_date: finalsDateDraft.trim() || null,
                    })
                  }
                />
              </View>
            ) : null}

            <View style={styles.modalDivider}>
              <Button
                label="+ Create New Draft Edition"
                onPress={() => {
                  setEditionModalOpen(false);
                  setNewEditionOpen(true);
                }}
              />
            </View>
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

              <Text style={styles.settingLabel}>Tournament Dates (optional)</Text>
              <View style={styles.datesRow}>
                <View style={styles.dateCol}>
                  <Text style={styles.dateFieldLabel}>From</Text>
                  {Platform.OS === "web" ? (
                    <input
                      type="date"
                      value={newStartDate}
                      onChange={(e) => setNewStartDate(e.target.value)}
                      style={webDateInputStyle}
                    />
                  ) : (
                    <TextInput
                      value={newStartDate}
                      onChangeText={setNewStartDate}
                      placeholder="YYYY-MM-DD"
                      style={styles.notesInput}
                    />
                  )}
                </View>
                <View style={styles.dateCol}>
                  <Text style={styles.dateFieldLabel}>To</Text>
                  {Platform.OS === "web" ? (
                    <input
                      type="date"
                      value={newEndDate}
                      onChange={(e) => setNewEndDate(e.target.value)}
                      style={webDateInputStyle}
                    />
                  ) : (
                    <TextInput
                      value={newEndDate}
                      onChangeText={setNewEndDate}
                      placeholder="YYYY-MM-DD"
                      style={styles.notesInput}
                    />
                  )}
                </View>
                <View style={styles.dateCol}>
                  <Text style={styles.dateFieldLabel}>Finals Day</Text>
                  {Platform.OS === "web" ? (
                    <input
                      type="date"
                      value={newFinalsDate}
                      onChange={(e) => setNewFinalsDate(e.target.value)}
                      style={webDateInputStyle}
                    />
                  ) : (
                    <TextInput
                      value={newFinalsDate}
                      onChangeText={setNewFinalsDate}
                      placeholder="YYYY-MM-DD"
                      style={styles.notesInput}
                    />
                  )}
                </View>
              </View>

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
  toolbarCard: {
    paddingVertical: spacing.xs + 2,
    paddingHorizontal: spacing.sm + 2,
  },
  toolbarRow: {
    flexDirection: "row",
    flexWrap: "wrap",
    alignItems: "center",
    justifyContent: "space-between",
    gap: spacing.xs,
  },
  toolbarLeft: {
    flexDirection: "row",
    flexWrap: "wrap",
    alignItems: "center",
    gap: spacing.xs,
    flex: 1,
  },
  toolbarRight: {
    flexDirection: "row",
    alignItems: "center",
    gap: 6,
  },
  yearPill: {
    flexDirection: "row",
    alignItems: "center",
    gap: 5,
    paddingHorizontal: 11,
    paddingVertical: 6,
    borderRadius: radii.pill,
  },
  yearPillText: {
    fontSize: 13,
    fontWeight: "800",
    color: colors.white,
  },
  visPill: {
    paddingHorizontal: 9,
    paddingVertical: 5,
    borderRadius: radii.pill,
    borderWidth: 1,
  },
  visPillText: {
    fontSize: 11,
    fontWeight: "800",
    color: colors.text,
  },
  tabStrip: {
    flexDirection: "row",
    flexWrap: "wrap",
    alignItems: "center",
    gap: 5,
  },
  tabPill: {
    flexDirection: "row",
    alignItems: "center",
    gap: 5,
    paddingHorizontal: 11,
    paddingVertical: 5,
    borderRadius: radii.md,
    borderWidth: 1,
    borderColor: colors.borderStrong,
    backgroundColor: colors.surfaceMuted,
  },
  tabPillText: {
    fontSize: 12,
    fontWeight: "700",
    color: colors.textSecondary,
  },
  tabPillTextActive: {
    color: colors.white,
    fontWeight: "800",
  },
  tabBadge: {
    minWidth: 18,
    paddingHorizontal: 5,
    paddingVertical: 1,
    borderRadius: radii.pill,
    backgroundColor: "#FEF3C7",
    alignItems: "center",
  },
  tabBadgeText: {
    fontSize: 10,
    fontWeight: "800",
    color: "#92400E",
    fontVariant: ["tabular-nums"],
  },
  iconActionBtn: {
    flexDirection: "row",
    alignItems: "center",
    gap: 4,
    paddingHorizontal: 9,
    paddingVertical: 5,
    borderRadius: radii.sm,
    borderWidth: 1,
    borderColor: colors.borderStrong,
    backgroundColor: colors.surface,
  },
  iconActionText: {
    fontSize: 12,
    fontWeight: "700",
    color: colors.textSecondary,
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
  notesInput: {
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
    paddingVertical: spacing.xs + 2,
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
  modalDivider: {
    borderTopWidth: 1,
    borderTopColor: colors.border,
    paddingTop: spacing.sm,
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
  datesRow: {
    flexDirection: "row",
    flexWrap: "wrap",
    gap: 8,
  },
  dateCol: {
    flex: 1,
    minWidth: 118,
    gap: 3,
  },
  dateFieldLabel: {
    fontSize: 11,
    fontWeight: "700",
    color: colors.textSecondary,
  },
  nativeFallbackActions: {
    flexDirection: "row",
    flexWrap: "wrap",
    gap: spacing.sm,
  },
});

const webDateInputStyle: React.CSSProperties = {
  boxSizing: "border-box",
  width: "100%",
  fontSize: 12,
  fontWeight: 600,
  padding: "5px 7px",
  borderRadius: 6,
  border: "1px solid #CBD5E1",
  backgroundColor: "#F8FAFC",
  color: "#0F172A",
  fontFamily: "system-ui, -apple-system, sans-serif",
};
