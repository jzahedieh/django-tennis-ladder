import { Ionicons } from "@expo/vector-icons";
import { useRouter } from "expo-router";
import React, { useMemo, useState } from "react";
import {
  Platform,
  Pressable,
  Share,
  StyleSheet,
  Text,
  View,
} from "react-native";

import { apiClient, extractApiError } from "../../api/client";
import { getApiBaseUrl } from "../../api/config";
import type {
  EditionDetailOut,
  EntrantMemberOut,
  FinalsScheduleMatchOut,
} from "../../api/types";
import { useAuth } from "../../auth/AuthContext";
import {
  buildLiveFinalsUrl,
  filterFinalsMatches,
  formatLongFinalsDate,
  groupFinalsMatches,
} from "../../competitions/finalsSchedule";
import { useScreenQuery } from "../../hooks/useScreenQuery";
import type { CompetitionTheme } from "../../theme/competitionThemes";
import { colors, radii, spacing } from "../../theme/tokens";
import {
  Badge,
  Button,
  Card,
  EmptyState,
  ErrorState,
  LoadingState,
  SectionHeader,
} from "../ui";

function MemberLinks({
  members,
  fallbackLabel,
  isWinner,
  isResolved,
  onOpenCompetitor,
}: {
  members: EntrantMemberOut[];
  fallbackLabel: string;
  isWinner: boolean;
  isResolved: boolean;
  onOpenCompetitor: (key: string | number) => void;
}) {
  if (!isResolved || members.length === 0) {
    return (
      <Text
        style={[
          styles.sideText,
          isWinner && styles.sideTextWinner,
          !isResolved && styles.sideTextPending,
        ]}
      >
        {fallbackLabel}
        {isWinner ? " ✓" : ""}
      </Text>
    );
  }

  return (
    <View style={styles.memberLinksWrap}>
      {members.map((m, idx) => (
        <React.Fragment key={`${m.slot}-${m.display_name}`}>
          {idx > 0 ? <Text style={styles.ampText}> &amp; </Text> : null}
          {m.competitor_id !== null && m.competitor_id !== undefined ? (
            <Pressable
              onPress={() => onOpenCompetitor(m.competitor_slug || m.competitor_id!)}
            >
              <Text
                style={[
                  styles.sideText,
                  styles.sideTextLink,
                  isWinner && styles.sideTextWinner,
                ]}
              >
                {m.display_name}
              </Text>
            </Pressable>
          ) : (
            <Text style={[styles.sideText, isWinner && styles.sideTextWinner]}>
              {m.display_name}
            </Text>
          )}
        </React.Fragment>
      ))}
      {isWinner ? <Text style={[styles.sideText, styles.sideTextWinner]}> ✓</Text> : null}
    </View>
  );
}

export function FinalsOrderOfPlaySection({
  edition,
  theme,
  onOpenDraw,
}: {
  edition: EditionDetailOut;
  theme: CompetitionTheme;
  onOpenDraw: (drawSlug: string) => void;
}) {
  const router = useRouter();
  const { user } = useAuth();
  const [scope, setScope] = useState<"all" | "main" | "plate">("all");
  const [selectedCourt, setSelectedCourt] = useState<string | null>(null);
  const [groupBy, setGroupBy] = useState<"time" | "court">("time");
  const [copiedMsg, setCopiedMsg] = useState<string | null>(null);

  const finalsQuery = useScreenQuery({
    queryKey: [
      "competition-finals",
      edition.competition_slug,
      edition.year,
      user?.id ?? "anon",
    ],
    queryFn: async () => {
      const { data, error } = await apiClient.GET(
        "/v1/competitions/{slug}/{year}/finals/",
        {
          params: {
            path: { slug: edition.competition_slug, year: edition.year },
          },
        }
      );
      if (error || !data) {
        throw new Error(
          extractApiError(error, "Could not load Finals Day Order of Play.")
        );
      }
      return data;
    },
  });

  const data = finalsQuery.data ?? null;
  const allMatches = useMemo(() => data?.matches ?? [], [data?.matches]);
  const hasMain = useMemo(() => allMatches.some((m) => !m.is_plate), [allMatches]);
  const hasPlate = useMemo(() => allMatches.some((m) => m.is_plate), [allMatches]);
  const courts = useMemo(() => data?.courts ?? [], [data?.courts]);

  const filteredMatches = useMemo(
    () => filterFinalsMatches(allMatches, { scope, court: selectedCourt }),
    [allMatches, scope, selectedCourt]
  );

  const grouped = useMemo(
    () => groupFinalsMatches(filteredMatches, groupBy),
    [filteredMatches, groupBy]
  );

  const handleShareLiveSchedule = async () => {
    const liveUrl = buildLiveFinalsUrl(
      getApiBaseUrl(),
      edition.competition_slug,
      edition.year,
      "initial"
    );
    if (Platform.OS === "web") {
      try {
        if (typeof navigator !== "undefined" && navigator.clipboard?.writeText) {
          await navigator.clipboard.writeText(liveUrl);
          setCopiedMsg("Live privacy-safe link copied!");
          setTimeout(() => setCopiedMsg(null), 2600);
          return;
        }
      } catch {
        // Fallback below
      }
      setCopiedMsg(liveUrl);
      return;
    }

    try {
      await Share.share({
        title: `${edition.name} — Finals Day Order of Play`,
        message: `${edition.name} Finals Day Order of Play (live schedule): ${liveUrl}`,
        url: liveUrl,
      });
    } catch {
      // User dismissed share sheet
    }
  };

  if (finalsQuery.isLoading) {
    return <LoadingState label="Loading Finals Day Order of Play..." />;
  }

  if (finalsQuery.error || !data) {
    return (
      <ErrorState
        message={
          (finalsQuery.error as Error)?.message ||
          "Could not load Finals Day Order of Play."
        }
        onRetry={() => void finalsQuery.refetch()}
      />
    );
  }

  const longDate = formatLongFinalsDate(data.finals_date);

  const renderMatchCard = (m: FinalsScheduleMatchOut) => {
    const aWon = m.winner_side === "a";
    const bWon = m.winner_side === "b";
    const timeText =
      m.scheduled_start_time ||
      (m.schedule_slot_order ? `#${m.schedule_slot_order}` : "TBC");
    const courtText = m.scheduled_court || "Court TBC";

    return (
      <Card
        key={m.match_id}
        style={[
          styles.matchCard,
          { borderLeftColor: m.is_plate ? "#D97706" : theme.primary },
        ]}
      >
        <View style={styles.matchRow}>
          <View style={styles.timeCol}>
            <Text style={[styles.timeText, { color: theme.primary }]}>
              {timeText}
            </Text>
            <View
              style={[
                styles.courtPill,
                { backgroundColor: theme.accentSoft, borderColor: `${theme.accent}44` },
              ]}
            >
              <Text style={[styles.courtText, { color: theme.badgeText }]}>
                {courtText}
              </Text>
            </View>
          </View>

          <View style={styles.infoCol}>
            <View style={styles.eventHeaderRow}>
              <View style={styles.eventTitleWrap}>
                <Text style={styles.eventName}>{m.draw_name}</Text>
                {m.is_plate ? <Badge label="Plate" variant="amber" /> : null}
                {m.is_decided && m.score_display ? (
                  <Badge label={m.score_display} variant="green" />
                ) : null}
              </View>
              <Pressable
                onPress={() => onOpenDraw(m.draw_slug)}
                style={styles.drawLinkBtn}
              >
                <Text style={[styles.drawLinkText, { color: theme.badgeText }]}>
                  View Draw →
                </Text>
              </Pressable>
            </View>

            <View style={styles.sideRow}>
              <View style={{ flex: 1 }}>
                <MemberLinks
                  members={m.entrant_a_members ?? []}
                  fallbackLabel={m.entrant_a_label}
                  isWinner={aWon}
                  isResolved={m.entrant_a_resolved}
                  onOpenCompetitor={(k) => router.push(`/competitor/${k}` as never)}
                />
              </View>
              {m.entrant_a_grade ? (
                <View style={[styles.chip, { backgroundColor: theme.accentSoft }]}>
                  <Text style={[styles.chipText, { color: theme.badgeText }]}>
                    {m.entrant_a_grade}
                  </Text>
                </View>
              ) : m.entrant_a_seed ? (
                <Badge label={`Seed ${m.entrant_a_seed}`} variant="amber" />
              ) : null}
            </View>

            <Text style={styles.vsText}>vs</Text>

            <View style={styles.sideRow}>
              <View style={{ flex: 1 }}>
                <MemberLinks
                  members={m.entrant_b_members ?? []}
                  fallbackLabel={m.entrant_b_label}
                  isWinner={bWon}
                  isResolved={m.entrant_b_resolved}
                  onOpenCompetitor={(k) => router.push(`/competitor/${k}` as never)}
                />
              </View>
              {m.entrant_b_grade ? (
                <View style={[styles.chip, { backgroundColor: theme.accentSoft }]}>
                  <Text style={[styles.chipText, { color: theme.badgeText }]}>
                    {m.entrant_b_grade}
                  </Text>
                </View>
              ) : m.entrant_b_seed ? (
                <Badge label={`Seed ${m.entrant_b_seed}`} variant="neutral" />
              ) : null}
            </View>

            {!m.is_decided && m.handicap_summary ? (
              <Text style={[styles.handicapText, { color: theme.badgeText }]}>
                {m.handicap_summary}
              </Text>
            ) : null}

            {m.schedule_note ? (
              <Text style={styles.noteText}>{m.schedule_note}</Text>
            ) : null}
          </View>
        </View>
      </Card>
    );
  };

  return (
    <View style={styles.container}>
      <Card
        style={[
          styles.heroCard,
          { borderTopWidth: 4, borderTopColor: theme.primary },
        ]}
      >
        <SectionHeader
          title="Finals Day Order of Play"
          subtitle={longDate || `${edition.name} Finals`}
          right={
            <Button
              label={copiedMsg ? "Copied ✓" : "Share Live Schedule"}
              size="sm"
              variant="outline"
              onPress={() => void handleShareLiveSchedule()}
            />
          }
        />

        <View style={styles.kpiRow}>
          <Badge
            label={`${data.scheduled_count} Final${data.scheduled_count === 1 ? "" : "s"} Scheduled`}
            variant="green"
          />
          {courts.length > 0 ? (
            <Badge
              label={`${courts.length} Court${courts.length === 1 ? "" : "s"}`}
              variant="blue"
            />
          ) : null}
          {!data.is_authenticated_view ? (
            <Badge label="Privacy-safe view" variant="neutral" />
          ) : null}
        </View>

        {copiedMsg && copiedMsg.startsWith("http") ? (
          <Text style={styles.copiedUrlText} selectable>
            {copiedMsg}
          </Text>
        ) : copiedMsg ? (
          <Text style={styles.copiedOkText}>{copiedMsg}</Text>
        ) : null}

        {data.finals_day_notes ? (
          <View
            style={[
              styles.notesBox,
              {
                backgroundColor: theme.accentSoft,
                borderColor: `${theme.accent}44`,
              },
            ]}
          >
            <Ionicons
              name="information-circle-outline"
              size={18}
              color={theme.badgeText}
            />
            <Text style={styles.notesText}>{data.finals_day_notes}</Text>
          </View>
        ) : null}
      </Card>

      {allMatches.length === 0 ? (
        <EmptyState
          title="Schedule Not Published Yet"
          message="Finals Day court assignments and start times will appear here once set by the tournament organiser."
        />
      ) : (
        <>
          <View style={styles.controlsBar}>
            {hasMain && hasPlate ? (
              <View style={styles.pillGroup}>
                {(
                  [
                    { id: "all", label: "All" },
                    { id: "main", label: "Main" },
                    { id: "plate", label: "Plate" },
                  ] as const
                ).map((opt) => {
                  const active = scope === opt.id;
                  return (
                    <Pressable
                      key={opt.id}
                      onPress={() => setScope(opt.id)}
                      style={[
                        styles.filterPill,
                        active && {
                          backgroundColor: theme.accent,
                          borderColor: theme.accent,
                        },
                      ]}
                    >
                      <Text
                        style={[
                          styles.filterPillText,
                          active && styles.filterPillTextActive,
                        ]}
                      >
                        {opt.label}
                      </Text>
                    </Pressable>
                  );
                })}
              </View>
            ) : null}

            {courts.length > 1 ? (
              <View style={styles.pillGroup}>
                <Pressable
                  onPress={() => setSelectedCourt(null)}
                  style={[
                    styles.filterPill,
                    selectedCourt === null && {
                      backgroundColor: theme.primary,
                      borderColor: theme.primary,
                    },
                  ]}
                >
                  <Text
                    style={[
                      styles.filterPillText,
                      selectedCourt === null && styles.filterPillTextActive,
                    ]}
                  >
                    All Courts
                  </Text>
                </Pressable>
                {courts.map((c) => {
                  const active = selectedCourt === c;
                  return (
                    <Pressable
                      key={c}
                      onPress={() => setSelectedCourt(active ? null : c)}
                      style={[
                        styles.filterPill,
                        active && {
                          backgroundColor: theme.primary,
                          borderColor: theme.primary,
                        },
                      ]}
                    >
                      <Text
                        style={[
                          styles.filterPillText,
                          active && styles.filterPillTextActive,
                        ]}
                      >
                        {c}
                      </Text>
                    </Pressable>
                  );
                })}
              </View>
            ) : null}

            <View style={styles.pillGroup}>
              {(
                [
                  { id: "time", label: "By Order / Time" },
                  { id: "court", label: "By Court" },
                ] as const
              ).map((g) => {
                const active = groupBy === g.id;
                return (
                  <Pressable
                    key={g.id}
                    onPress={() => setGroupBy(g.id)}
                    style={[
                      styles.filterPill,
                      active && styles.groupPillActive,
                    ]}
                  >
                    <Text
                      style={[
                        styles.filterPillText,
                        active && styles.filterPillTextActive,
                      ]}
                    >
                      {g.label}
                    </Text>
                  </Pressable>
                );
              })}
            </View>
          </View>

          {filteredMatches.length === 0 ? (
            <Card>
              <Text style={styles.emptyFiltered}>
                No finals match the selected filters.
              </Text>
            </Card>
          ) : (
            grouped.map((section) => (
              <View key={section.key} style={styles.groupBlock}>
                <Text style={styles.groupTitle}>{section.label}</Text>
                <View style={styles.groupList}>
                  {section.matches.map(renderMatchCard)}
                </View>
              </View>
            ))
          )}
        </>
      )}
    </View>
  );
}

const styles = StyleSheet.create({
  container: {
    gap: spacing.md,
  },
  heroCard: {
    gap: spacing.sm,
  },
  kpiRow: {
    flexDirection: "row",
    flexWrap: "wrap",
    gap: spacing.sm,
  },
  copiedOkText: {
    fontSize: 12,
    fontWeight: "700",
    color: colors.courtGreen,
  },
  copiedUrlText: {
    fontSize: 12,
    fontWeight: "500",
    color: colors.textSecondary,
  },
  notesBox: {
    flexDirection: "row",
    alignItems: "center",
    gap: spacing.sm,
    borderWidth: 1,
    borderRadius: radii.md,
    paddingHorizontal: spacing.md,
    paddingVertical: spacing.sm,
  },
  notesText: {
    flex: 1,
    fontSize: 13,
    fontWeight: "600",
    color: colors.textSecondary,
  },
  controlsBar: {
    flexDirection: "row",
    flexWrap: "wrap",
    alignItems: "center",
    justifyContent: "space-between",
    gap: spacing.sm,
  },
  pillGroup: {
    flexDirection: "row",
    flexWrap: "wrap",
    alignItems: "center",
    gap: 6,
  },
  filterPill: {
    paddingHorizontal: 10,
    paddingVertical: 6,
    borderRadius: radii.pill,
    borderWidth: 1,
    borderColor: colors.borderStrong,
    backgroundColor: colors.surface,
  },
  groupPillActive: {
    backgroundColor: colors.navy,
    borderColor: colors.navy,
  },
  filterPillText: {
    fontSize: 12,
    fontWeight: "700",
    color: colors.textSecondary,
  },
  filterPillTextActive: {
    color: colors.white,
  },
  groupBlock: {
    gap: spacing.sm,
  },
  groupTitle: {
    fontSize: 16,
    fontWeight: "800",
    color: colors.text,
    paddingHorizontal: 2,
  },
  groupList: {
    gap: spacing.sm,
  },
  matchCard: {
    borderLeftWidth: 4,
    padding: spacing.md,
  },
  matchRow: {
    flexDirection: "row",
    flexWrap: "wrap",
    gap: spacing.md,
    alignItems: "flex-start",
  },
  timeCol: {
    minWidth: 88,
    alignItems: "center",
    gap: 6,
  },
  timeText: {
    fontSize: 20,
    fontWeight: "800",
    fontVariant: ["tabular-nums"],
  },
  courtPill: {
    borderWidth: 1,
    borderRadius: radii.sm,
    paddingHorizontal: 8,
    paddingVertical: 3,
  },
  courtText: {
    fontSize: 12,
    fontWeight: "700",
  },
  infoCol: {
    flex: 1,
    minWidth: 210,
    gap: 5,
  },
  eventHeaderRow: {
    flexDirection: "row",
    flexWrap: "wrap",
    alignItems: "center",
    justifyContent: "space-between",
    gap: spacing.xs,
    marginBottom: 2,
  },
  eventTitleWrap: {
    flexDirection: "row",
    flexWrap: "wrap",
    alignItems: "center",
    gap: 6,
  },
  eventName: {
    fontSize: 13,
    fontWeight: "800",
    color: colors.textSecondary,
    textTransform: "uppercase",
    letterSpacing: 0.4,
  },
  drawLinkBtn: {
    paddingVertical: 2,
  },
  drawLinkText: {
    fontSize: 12,
    fontWeight: "700",
  },
  sideRow: {
    flexDirection: "row",
    alignItems: "center",
    gap: spacing.sm,
  },
  memberLinksWrap: {
    flexDirection: "row",
    flexWrap: "wrap",
    alignItems: "center",
  },
  sideText: {
    fontSize: 15,
    fontWeight: "700",
    color: colors.text,
  },
  sideTextLink: {
    color: colors.linkBlue,
  },
  sideTextWinner: {
    color: colors.courtGreen,
    fontWeight: "800",
  },
  sideTextPending: {
    color: colors.textMuted,
    fontWeight: "500",
  },
  ampText: {
    fontSize: 14,
    fontWeight: "500",
    color: colors.textMuted,
  },
  vsText: {
    fontSize: 11,
    fontWeight: "700",
    color: colors.textMuted,
    textTransform: "uppercase",
  },
  chip: {
    paddingHorizontal: 7,
    paddingVertical: 2,
    borderRadius: radii.sm,
  },
  chipText: {
    fontSize: 11,
    fontWeight: "800",
  },
  handicapText: {
    fontSize: 12,
    fontWeight: "600",
    marginTop: 2,
  },
  noteText: {
    fontSize: 12,
    fontStyle: "italic",
    color: colors.textMuted,
    marginTop: 2,
  },
  emptyFiltered: {
    fontSize: 13,
    color: colors.textMuted,
    textAlign: "center",
    paddingVertical: spacing.md,
  },
});
