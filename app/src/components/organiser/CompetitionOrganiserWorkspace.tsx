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

import { apiClient, extractApiError } from "../../api/client";
import { getWebBaseUrl } from "../../api/config";
import type { EditionRulesConfigSchema } from "../../api/types";
import { useAuth } from "../../auth/AuthContext";
import {
  canAccessAnyCompetitionOrganiser,
  canAccessCompetitionOrganiser,
} from "../../auth/roles";
import { useCompetitions } from "../../competitions/CompetitionContext";
import {
  DEUCE_RULE_OPTIONS,
  LATE_ROUND_FROM_OPTIONS,
  THIRD_SET_FORMAT_OPTIONS,
} from "../../competitions/competitionRules";
import { openExternalUrl } from "../../constants/legal";
import { getCompetitionTheme } from "../../theme/competitionThemes";
import { colors, radii, spacing } from "../../theme/tokens";
import {
  Badge,
  Button,
  Card,
  EmptyState,
  ErrorState,
  LoadingState,
  PageScroll,
} from "../ui";
import { DrawBuilderPanel } from "./DrawBuilderPanel";
import { EntriesImportPanel } from "./EntriesImportPanel";
import { HandicapPreviewPanel } from "./HandicapPreviewPanel";
import { MatchesSheetPanel } from "./MatchesSheetPanel";
import { RatingsReviewTable } from "./RatingsReviewTable";

type WorkspaceTab = "ratings" | "entries" | "draws" | "matches" | "preview";

const STATUS_OPTIONS = ["upcoming", "active", "completed", "archived"] as const;

function resolveInitialTab(
  paramTab?: string | null,
  isHandicap = true
): WorkspaceTab {
  if (paramTab === "queue" || paramTab === "matches") return "matches";
  if (paramTab === "entries" || paramTab === "draws") return paramTab;
  if (isHandicap && (paramTab === "ratings" || paramTab === "preview")) {
    return paramTab;
  }
  return isHandicap ? "ratings" : "entries";
}

function paramStr(v: string | string[] | undefined): string | null {
  const s = Array.isArray(v) ? v[0] : v;
  return s && s.trim() ? s.trim() : null;
}

export function CompetitionOrganiserWorkspace({
  competitionSlug,
}: {
  competitionSlug: string;
}) {
  if (Platform.OS !== "web") {
    return <OrganiserWebOnlyNotice competitionSlug={competitionSlug} />;
  }
  return <CompetitionOrganiserWebWorkspace competitionSlug={competitionSlug} />;
}

function OrganiserWebOnlyNotice({
  competitionSlug,
}: {
  competitionSlug: string;
}) {
  const router = useRouter();
  const params = useLocalSearchParams<{ year?: string }>();
  const { competitions } = useCompetitions();
  const compMeta = competitions.find((c) => c.slug === competitionSlug) ?? null;
  const compName = compMeta?.name ?? competitionSlug;
  const routeSlug =
    compMeta?.competition_type === "handicap"
      ? "brookside"
      : encodeURIComponent(competitionSlug);
  const yearParam = paramStr(params.year);
  const year = yearParam && /^\d{4}$/.test(yearParam) ? yearParam : null;
  const webUrl = `${getWebBaseUrl()}/organiser/${routeSlug}${
    year ? `?year=${year}` : ""
  }`;

  return (
    <PageScroll>
      <EmptyState
        title="Desktop Web Organiser Workspace"
        message={`Full ${compName} tournament setup (CSV import, seeding, partner draws, brackets, and rules) is available on the desktop website. On mobile, you can record or edit match results directly by tapping any match in ${compName} Draws.`}
        action={
          <View style={styles.nativeFallbackActions}>
            <Button
              label={`Open ${compName} Draws`}
              onPress={() =>
                router.replace(
                  `/competitions/${encodeURIComponent(competitionSlug)}` as never
                )
              }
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

function CompetitionOrganiserWebWorkspace({
  competitionSlug,
}: {
  competitionSlug: string;
}) {
  const router = useRouter();
  const queryClient = useQueryClient();
  const { user, isHydrating } = useAuth();
  const { competitions } = useCompetitions();
  const params = useLocalSearchParams<{ year?: string; tab?: string }>();
  const hasAnyRole = canAccessAnyCompetitionOrganiser(user);

  const paramYearStr = paramStr(params.year);
  const paramYear =
    paramYearStr && /^\d{4}$/.test(paramYearStr) ? Number(paramYearStr) : null;
  const paramTab = paramStr(params.tab);

  const organiserCompsQuery = useQuery({
    queryKey: ["organiser-competitions", user?.id ?? "anon"],
    enabled: Boolean(user && hasAnyRole),
    queryFn: async () => {
      const { data, error } = await apiClient.GET(
        "/v1/competitions/organiser/competitions/"
      );
      if (error || !data) {
        throw new Error(
          extractApiError(error, "Could not load organiser competitions.")
        );
      }
      return data.competitions;
    },
  });

  const manageableComps = organiserCompsQuery.data ?? [];
  const contextCompMeta = useMemo(
    () => competitions.find((c) => c.slug === competitionSlug) ?? null,
    [competitions, competitionSlug]
  );
  const manageableCompMeta = useMemo(
    () => manageableComps.find((c) => c.slug === competitionSlug) ?? null,
    [manageableComps, competitionSlug]
  );

  const resolvedCompType =
    manageableCompMeta?.competition_type ??
    contextCompMeta?.competition_type ??
    (competitionSlug === "brookside" ? "handicap" : null);
  const resolvedCompName =
    manageableCompMeta?.name ?? contextCompMeta?.name ?? competitionSlug;
  const resolvedAccentColor =
    manageableCompMeta?.accent_color ?? contextCompMeta?.accent_color;
  const theme = getCompetitionTheme(
    competitionSlug,
    resolvedCompType,
    resolvedAccentColor
  );

  const isKnownAuthorized =
    Boolean(manageableCompMeta) ||
    (resolvedCompType !== null &&
      canAccessCompetitionOrganiser(user, resolvedCompType));

  const initialIsHandicap = resolvedCompType !== "championship";
  const [selectedYear, setSelectedYear] = useState<number | null>(paramYear);
  const [activeTab, setActiveTab] = useState<WorkspaceTab>(() =>
    resolveInitialTab(paramTab, initialIsHandicap)
  );
  const [ratingsFocusCat, setRatingsFocusCat] = useState<
    "men" | "women" | "mixed" | undefined
  >(undefined);
  const [compModalOpen, setCompModalOpen] = useState(false);
  const [yearModalOpen, setYearModalOpen] = useState(false);
  const [editionModalOpen, setEditionModalOpen] = useState(false);
  const [newEditionOpen, setNewEditionOpen] = useState(false);
  const [newYearText, setNewYearText] = useState(
    String(new Date().getFullYear() + 1)
  );
  const [newNameText, setNewNameText] = useState("");
  const [newRulesetId, setNewRulesetId] = useState<number | null>(null);
  const [copyRulesFromPrevious, setCopyRulesFromPrevious] = useState(true);
  const [newStartDate, setNewStartDate] = useState("");
  const [newEndDate, setNewEndDate] = useState("");
  const [newFinalsDate, setNewFinalsDate] = useState("");
  const [startDateDraft, setStartDateDraft] = useState("");
  const [endDateDraft, setEndDateDraft] = useState("");
  const [finalsDateDraft, setFinalsDateDraft] = useState("");
  const [editionNotesDraft, setEditionNotesDraft] = useState("");
  const [thirdSetFormatDraft, setThirdSetFormatDraft] = useState<
    "full_set_tb7" | "match_tb10" | "match_tb10_optional"
  >("full_set_tb7");
  const [lateRoundFromDraft, setLateRoundFromDraft] = useState<
    "qf" | "sf" | "final" | null
  >(null);
  const [deuceRuleDraft, setDeuceRuleDraft] = useState<
    "advantage" | "sudden_death"
  >("advantage");
  const [surfaceDraft, setSurfaceDraft] = useState("");
  const [ballsDraft, setBallsDraft] = useState("");
  const [guidanceDraft, setGuidanceDraft] = useState("");
  const [notice, setNotice] = useState<{
    type: "ok" | "err";
    text: string;
  } | null>(null);

  const editionsQuery = useQuery({
    queryKey: ["organiser-editions", competitionSlug, user?.id ?? "anon"],
    enabled: Boolean(user && isKnownAuthorized && competitionSlug),
    queryFn: async () => {
      const { data, error } = await apiClient.GET(
        "/v1/competitions/organiser/competitions/{competition_slug}/editions/",
        {
          params: { path: { competition_slug: competitionSlug } },
        }
      );
      if (error || !data) {
        throw new Error(
          extractApiError(
            error,
            `Could not load ${resolvedCompName} editions.`
          )
        );
      }
      return data;
    },
  });

  const editions = editionsQuery.data?.editions ?? [];
  const rulesets = editionsQuery.data?.rulesets ?? [];
  const effectiveCompType =
    editionsQuery.data?.competition_type ?? resolvedCompType;
  const effectiveCompName =
    editionsQuery.data?.competition_name ?? resolvedCompName;

  useEffect(() => {
    setSelectedYear(paramYear);
    setNotice(null);
    setRatingsFocusCat(undefined);
    setActiveTab(
      resolveInitialTab(paramTab, effectiveCompType !== "championship")
    );
  }, [competitionSlug, paramYear, paramTab, effectiveCompType]);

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
      "organiser-workspace",
      competitionSlug,
      selectedYear ?? 0,
      user?.id ?? "anon",
    ],
    enabled: Boolean(user && isKnownAuthorized && selectedYear),
    queryFn: async () => {
      if (!selectedYear) throw new Error("No edition selected.");
      const { data, error } = await apiClient.GET(
        "/v1/competitions/organiser/competitions/{competition_slug}/{year}/workspace/",
        {
          params: {
            path: { competition_slug: competitionSlug, year: selectedYear },
          },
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
  const isHandicap =
    workspace?.edition !== undefined
      ? workspace.edition.competition_type === "handicap" ||
        workspace.edition.has_handicap_ruleset
      : effectiveCompType === "handicap";

  useEffect(() => {
    if (!isHandicap && (activeTab === "ratings" || activeTab === "preview")) {
      setActiveTab("entries");
    }
  }, [isHandicap, activeTab]);

  useEffect(() => {
    if (workspace?.edition) {
      const ed = workspace.edition;
      setEditionNotesDraft(ed.notes || "");
      setStartDateDraft(ed.start_date || "");
      setEndDateDraft(ed.end_date || "");
      setFinalsDateDraft(ed.finals_date || "");
      const rc = ed.rules_config;
      const tsf = rc?.third_set_format;
      setThirdSetFormatDraft(
        tsf === "match_tb10" || tsf === "match_tb10_optional"
          ? tsf
          : "full_set_tb7"
      );
      const lrf = rc?.late_round_from;
      setLateRoundFromDraft(
        lrf === "qf" || lrf === "sf" || lrf === "final" ? lrf : null
      );
      setDeuceRuleDraft(
        rc?.deuce_rule === "sudden_death" ? "sudden_death" : "advantage"
      );
      setSurfaceDraft(rc?.default_surface || "");
      setBallsDraft(rc?.balls_policy || "");
      setGuidanceDraft(rc?.match_guidance || "");
    }
  }, [workspace?.edition]);

  const refreshWorkspace = () => {
    void queryClient.invalidateQueries({
      queryKey: ["organiser-workspace", competitionSlug, selectedYear ?? 0],
    });
    void queryClient.invalidateQueries({
      queryKey: ["organiser-editions", competitionSlug],
    });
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
      rules_config?: EditionRulesConfigSchema | null;
    }) => {
      if (!selectedYear) throw new Error("No edition selected.");
      const { data, error } = await apiClient.PATCH(
        "/v1/competitions/organiser/competitions/{competition_slug}/{year}/",
        {
          params: {
            path: { competition_slug: competitionSlug, year: selectedYear },
          },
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
        "/v1/competitions/organiser/competitions/{competition_slug}/editions/",
        {
          params: { path: { competition_slug: competitionSlug } },
          body: {
            year: yr,
            name: newNameText.trim() || null,
            start_date: newStartDate.trim() || null,
            end_date: newEndDate.trim() || null,
            finals_date: newFinalsDate.trim() || null,
            status: "upcoming",
            is_public: false,
            handicap_ruleset_id: isHandicap ? newRulesetId : null,
            notes: "",
            copy_rules_from_previous: !isHandicap && copyRulesFromPrevious,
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
        text: `Created draft ${effectiveCompName} ${res.year} edition.`,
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

  if (isHydrating || (user && hasAnyRole && organiserCompsQuery.isLoading && !isKnownAuthorized)) {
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
          message={`Sign in with an organiser or admin account to access the ${effectiveCompName} Organiser workspace.`}
          action={
            <Button label="Log In" onPress={() => router.push("/login")} />
          }
        />
      </PageScroll>
    );
  }

  if (!isKnownAuthorized) {
    const requiredRoleHint =
      resolvedCompType === "championship"
        ? "championship_organiser or admin"
        : resolvedCompType === "handicap"
        ? "brookside_organiser or admin"
        : "organiser or admin";
    return (
      <PageScroll>
        <EmptyState
          title="Organiser Access Required"
          message={`This workspace is restricted to users with the ${requiredRoleHint} role.`}
          action={
            manageableComps.length > 0 ? (
              <Button
                label={`Open ${manageableComps[0].name} Organiser`}
                onPress={() => {
                  const target =
                    manageableComps[0].competition_type === "handicap"
                      ? "brookside"
                      : encodeURIComponent(manageableComps[0].slug);
                  router.replace(`/organiser/${target}` as never);
                }}
              />
            ) : (
              <Button
                label="Back to Competitions"
                variant="secondary"
                onPress={() => router.push("/" as never)}
              />
            )
          }
        />
      </PageScroll>
    );
  }

  const tabs: Array<{
    id: WorkspaceTab;
    label: string;
    badgeCount?: number;
  }> = isHandicap
    ? [
        { id: "ratings", label: "Ratings" },
        { id: "entries", label: "Import" },
        { id: "draws", label: "Draw" },
        {
          id: "matches",
          label: "Matches",
          badgeCount: matchesGapCount,
        },
        { id: "preview", label: "Calc" },
      ]
    : [
        { id: "entries", label: "Import" },
        { id: "draws", label: "Draw" },
        {
          id: "matches",
          label: "Matches",
          badgeCount: matchesGapCount,
        },
      ];

  return (
    <PageScroll>
      {/* Compact Single-Row Top Toolbar */}
      <Card
        style={[
          styles.toolbarCard,
          { borderTopWidth: 3, borderTopColor: theme.accent },
        ]}
      >
        <View style={styles.toolbarRow}>
          <View style={styles.toolbarLeft}>
            {manageableComps.length > 1 ? (
              <Pressable
                onPress={() => setCompModalOpen(true)}
                style={styles.compSwitchBtn}
                accessibilityLabel="Switch organiser competition"
              >
                <Text style={styles.compSwitchText}>
                  {effectiveCompName}
                </Text>
                <Ionicons
                  name="swap-horizontal"
                  size={13}
                  color={colors.textSecondary}
                />
              </Pressable>
            ) : null}

            <Pressable
              onPress={() => setYearModalOpen(true)}
              style={[styles.yearPill, { backgroundColor: theme.primary }]}
            >
              <Text style={styles.yearPillText}>
                {effectiveCompName} {selectedYear ?? "—"}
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
              {tabs.map((t) => {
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
                        backgroundColor: theme.accent,
                        borderColor: theme.accent,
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
        <LoadingState
          label={`Loading ${effectiveCompName} organiser workspace...`}
        />
      ) : editionsQuery.error ? (
        <ErrorState
          message={(editionsQuery.error as Error).message}
          onRetry={() => void editionsQuery.refetch()}
        />
      ) : editions.length === 0 ? (
        <EmptyState
          title={`No ${effectiveCompName} Editions Yet`}
          message="Create a draft edition to start importing entries and building draws."
          action={
            <Button
              label="+ Create Draft Edition"
              onPress={() => setNewEditionOpen(true)}
            />
          }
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
          {isHandicap && activeTab === "ratings" ? (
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
              competitionSlug={workspace.edition.competition_slug}
              competitionName={effectiveCompName}
              hasHandicap={isHandicap}
              theme={theme}
              year={workspace.edition.year}
              draws={workspace.draws}
              onWorkspaceChanged={refreshWorkspace}
            />
          ) : activeTab === "draws" ? (
            <DrawBuilderPanel
              year={workspace.edition.year}
              competitionSlug={workspace.edition.competition_slug}
              hasHandicap={isHandicap}
              theme={theme}
              edition={workspace.edition}
              draws={workspace.draws}
              onWorkspaceChanged={refreshWorkspace}
              onOpenMixedRatings={
                isHandicap
                  ? () => {
                      setRatingsFocusCat("mixed");
                      setActiveTab("ratings");
                    }
                  : undefined
              }
            />
          ) : activeTab === "matches" ? (
            <MatchesSheetPanel
              competitionSlug={workspace.edition.competition_slug}
              competitionName={effectiveCompName}
              hasHandicap={isHandicap}
              theme={theme}
              year={workspace.edition.year}
              matchesQueue={workspace.matches_queue}
              draws={workspace.draws}
              onWorkspaceChanged={refreshWorkspace}
            />
          ) : isHandicap ? (
            <HandicapPreviewPanel
              ruleset={workspace.handicap_ruleset}
              ratingsReview={workspace.ratings_review}
            />
          ) : null}
        </>
      )}

      {/* Competition Switcher Modal */}
      <Modal
        visible={compModalOpen}
        transparent
        animationType="fade"
        onRequestClose={() => setCompModalOpen(false)}
      >
        <Pressable
          style={styles.modalBackdrop}
          onPress={() => setCompModalOpen(false)}
        >
          <Pressable style={styles.modalCard} onPress={() => {}}>
            <View style={styles.modalHeader}>
              <Text style={styles.modalTitle}>Switch Competition Workspace</Text>
              <Pressable onPress={() => setCompModalOpen(false)} hitSlop={8}>
                <Ionicons name="close" size={20} color={colors.textSecondary} />
              </Pressable>
            </View>
            <View style={{ gap: spacing.xs }}>
              {manageableComps.map((comp) => {
                const selected = comp.slug === competitionSlug;
                const cTheme = getCompetitionTheme(
                  comp.slug,
                  comp.competition_type,
                  comp.accent_color
                );
                const targetSlug =
                  comp.competition_type === "handicap"
                    ? "brookside"
                    : encodeURIComponent(comp.slug);
                return (
                  <Pressable
                    key={comp.id}
                    onPress={() => {
                      setCompModalOpen(false);
                      if (!selected) {
                        router.replace(`/organiser/${targetSlug}` as never);
                      }
                    }}
                    style={[
                      styles.editionOption,
                      selected && {
                        backgroundColor: cTheme.accentSoft,
                        borderColor: cTheme.accent,
                      },
                    ]}
                  >
                    <View style={styles.editionOptionTop}>
                      <Text style={styles.editionOptionYear}>{comp.name}</Text>
                      <Badge
                        label={
                          comp.competition_type === "handicap"
                            ? "Handicap"
                            : "Championship"
                        }
                        variant="blue"
                      />
                    </View>
                  </Pressable>
                );
              })}
            </View>
          </Pressable>
        </Pressable>
      </Modal>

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
              <Text style={styles.modalTitle}>
                Select {effectiveCompName} Edition
              </Text>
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
                        backgroundColor: theme.accentSoft,
                        borderColor: theme.accent,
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
                        {isHandicap ? `${ed.ratings_count} ratings · ` : ""}
                        {ed.draws_count} draws ·{" "}
                        {gaps > 0
                          ? `${
                              ed.tbc_entrants_count > 0
                                ? `${ed.tbc_entrants_count} TBC, `
                                : ""
                            }${ed.unplayed_matches_count} unplayed, ${
                              ed.missing_scores_count
                            } no-score`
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
          <Pressable
            style={[styles.modalCard, { maxWidth: 520, maxHeight: "90%" }]}
            onPress={() => {}}
          >
            <View style={styles.modalHeader}>
              <Text style={styles.modalTitle}>
                {workspace?.edition?.name ?? "Edition Settings"}
              </Text>
              <Pressable onPress={() => setEditionModalOpen(false)} hitSlop={8}>
                <Ionicons name="close" size={20} color={colors.textSecondary} />
              </Pressable>
            </View>

            <ScrollView style={{ maxHeight: 560 }}>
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
                            updateEditionMutation.mutate({
                              start_date: v || null,
                            });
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
                            updateEditionMutation.mutate({
                              end_date: v || null,
                            });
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
                            updateEditionMutation.mutate({
                              finals_date: v || null,
                            });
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

                  {!isHandicap ? (
                    <View style={styles.rulesSection}>
                      <Text style={styles.rulesHeading}>
                        Match Rules &amp; Format
                      </Text>

                      <Text style={styles.settingLabel}>3rd Set Rule</Text>
                      <View style={styles.settingGroup}>
                        {THIRD_SET_FORMAT_OPTIONS.map((opt) => {
                          const active = thirdSetFormatDraft === opt.id;
                          return (
                            <Pressable
                              key={opt.id}
                              onPress={() => {
                                setThirdSetFormatDraft(opt.id);
                                if (opt.id === "full_set_tb7") {
                                  setLateRoundFromDraft(null);
                                }
                              }}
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
                                {opt.label}
                              </Text>
                            </Pressable>
                          );
                        })}
                      </View>

                      {thirdSetFormatDraft !== "full_set_tb7" ? (
                        <>
                          <Text style={styles.settingLabel}>
                            Full 3rd Set From
                          </Text>
                          <View style={styles.settingGroup}>
                            {LATE_ROUND_FROM_OPTIONS.map((opt) => {
                              const active = lateRoundFromDraft === opt.id;
                              return (
                                <Pressable
                                  key={opt.id ?? "all"}
                                  onPress={() => setLateRoundFromDraft(opt.id)}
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
                                    {opt.label}
                                  </Text>
                                </Pressable>
                              );
                            })}
                          </View>
                        </>
                      ) : null}

                      <Text style={styles.settingLabel}>Deuce Rule</Text>
                      <View style={styles.settingGroup}>
                        {DEUCE_RULE_OPTIONS.map((opt) => {
                          const active = deuceRuleDraft === opt.id;
                          return (
                            <Pressable
                              key={opt.id}
                              onPress={() => setDeuceRuleDraft(opt.id)}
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
                                {opt.label}
                              </Text>
                            </Pressable>
                          );
                        })}
                      </View>

                      <Text style={styles.settingLabel}>Default Surface</Text>
                      <TextInput
                        value={surfaceDraft}
                        onChangeText={setSurfaceDraft}
                        placeholder="e.g. Hard courts default (clay/astro if all agree)"
                        placeholderTextColor={colors.textMuted}
                        style={styles.notesInput}
                      />

                      <Text style={styles.settingLabel}>Match Balls</Text>
                      <TextInput
                        value={ballsDraft}
                        onChangeText={setBallsDraft}
                        placeholder="e.g. Players bring own balls (umpires on Finals Day)"
                        placeholderTextColor={colors.textMuted}
                        style={styles.notesInput}
                      />

                      <Text style={styles.settingLabel}>Match Guidance</Text>
                      <TextInput
                        value={guidanceDraft}
                        onChangeText={setGuidanceDraft}
                        multiline
                        numberOfLines={3}
                        placeholder="Warm-up, line calls, injury/deadline guidance..."
                        placeholderTextColor={colors.textMuted}
                        style={[styles.notesInput, { minHeight: 68 }]}
                      />

                      <Button
                        label="Save Match Rules"
                        size="sm"
                        loading={updateEditionMutation.isPending}
                        onPress={() =>
                          updateEditionMutation.mutate({
                            rules_config: {
                              third_set_format: thirdSetFormatDraft,
                              late_round_from:
                                thirdSetFormatDraft === "full_set_tb7"
                                  ? null
                                  : lateRoundFromDraft,
                              deuce_rule: deuceRuleDraft,
                              default_surface: surfaceDraft.trim(),
                              balls_policy: ballsDraft.trim(),
                              match_guidance: guidanceDraft.trim(),
                            },
                          })
                        }
                      />
                    </View>
                  ) : null}
                </View>
              ) : null}
            </ScrollView>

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
              <Text style={styles.modalTitle}>
                Create Draft {effectiveCompName} Edition
              </Text>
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
                placeholder={`${effectiveCompName} ${newYearText || "2027"}`}
                style={styles.notesInput}
              />

              <Text style={styles.settingLabel}>
                Tournament Dates (optional)
              </Text>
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

              {isHandicap && rulesets.length > 0 ? (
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
              ) : !isHandicap ? (
                <Pressable
                  onPress={() => setCopyRulesFromPrevious((prev) => !prev)}
                  style={styles.copyRulesToggle}
                >
                  <Ionicons
                    name={
                      copyRulesFromPrevious ? "checkbox" : "square-outline"
                    }
                    size={18}
                    color={
                      copyRulesFromPrevious ? theme.primary : colors.textMuted
                    }
                  />
                  <Text style={styles.copyRulesText}>
                    Copy match rules from previous year
                  </Text>
                </Pressable>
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
  compSwitchBtn: {
    flexDirection: "row",
    alignItems: "center",
    gap: 4,
    paddingHorizontal: 9,
    paddingVertical: 5,
    borderRadius: radii.sm,
    borderWidth: 1,
    borderColor: colors.borderStrong,
    backgroundColor: colors.surfaceMuted,
  },
  compSwitchText: {
    fontSize: 12,
    fontWeight: "700",
    color: colors.textSecondary,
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
  rulesSection: {
    borderTopWidth: 1,
    borderTopColor: colors.border,
    paddingTop: spacing.sm,
    marginTop: spacing.xs,
    gap: spacing.xs + 2,
  },
  rulesHeading: {
    fontSize: 14,
    fontWeight: "800",
    color: colors.text,
  },
  copyRulesToggle: {
    flexDirection: "row",
    alignItems: "center",
    gap: 8,
    paddingVertical: 4,
  },
  copyRulesText: {
    fontSize: 13,
    fontWeight: "700",
    color: colors.text,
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
