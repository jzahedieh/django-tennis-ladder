import { Ionicons } from "@expo/vector-icons";
import { useScreenQuery } from "../../src/hooks/useScreenQuery";
import { useRouter } from "expo-router";
import React, { useState } from "react";
import { Pressable, StyleSheet, Text, View } from "react-native";

import { apiClient, extractApiError } from "../../src/api/client";
import { useAuth } from "../../src/auth/AuthContext";
import { useCompetitions } from "../../src/competitions/CompetitionContext";
import { H2HSheet, type H2HTarget } from "../../src/components/H2HSheet";
import { SeasonProgressChart } from "../../src/components/SeasonProgressChart";
import { WhatsAppLinkButton } from "../../src/components/WhatsAppLinkButton";
import {
  Badge,
  Button,
  Card,
  ErrorState,
  LoadingState,
  PageScroll,
  RecentResultsList,
  SectionHeader,
  podiumMedalMeta,
} from "../../src/components/ui";
import { getCompetitionTheme } from "../../src/theme/competitionThemes";
import { colors, radii, spacing, useResponsive } from "../../src/theme/tokens";
import { formatDate, formatDateRange } from "../../src/utils/dates";

export default function HomeScreen() {
  const router = useRouter();
  const { user } = useAuth();
  const { isDesktop } = useResponsive();
  const {
    competitions,
    activeEditions,
    hasActiveEdition,
    isBannerDismissed,
    dismissBanner,
  } = useCompetitions();
  const [h2hTarget, setH2HTarget] = useState<H2HTarget | null>(null);
  const [resultsLimit, setResultsLimit] = useState(15);

  const { data, isLoading, error, refetch } = useScreenQuery({
    queryKey: ["current-overview", user?.id ?? "anon"],
    queryFn: async () => {
      const { data, error } = await apiClient.GET(
        "/v1/ladder/seasons/current/overview"
      );
      if (error || !data) {
        throw new Error(extractApiError(error, "Failed to load current round."));
      }
      return data;
    },
  });

  if (isLoading) {
    return (
      <PageScroll>
        <LoadingState label="Loading Highgate Ladder..." />
      </PageScroll>
    );
  }

  if (error || !data) {
    return (
      <PageScroll>
        <ErrorState
          message={(error as Error)?.message || "Could not load overview."}
          onRetry={() => void refetch()}
        />
      </PageScroll>
    );
  }

  const { season, stats, leaders, progress, recent_results, my_division } = data;
  const myMedal = podiumMedalMeta(my_division?.podium_place);
  const visibleResults = recent_results.slice(0, resultsLimit);
  const visibleActiveEditions = hasActiveEdition
    ? activeEditions.filter((ed) => !isBannerDismissed(ed.id))
    : [];

  return (
    <PageScroll>
      {/* Active Tournament Banners (shown for every active competition edition) */}
      {visibleActiveEditions.map((ed) => {
        const compMeta = competitions.find((c) => c.slug === ed.competition_slug);
        const activeCompTheme = getCompetitionTheme(
          ed.competition_slug,
          ed.competition_type,
          compMeta?.accent_color
        );
        return (
          <Card
            key={ed.id}
            style={[
              styles.activeCompBanner,
              {
                backgroundColor: activeCompTheme.accentSoft,
                borderColor: activeCompTheme.accent,
              },
            ]}
          >
            <View style={styles.activeCompRow}>
              <View style={{ flex: 1, minWidth: 180 }}>
                <View style={styles.activeCompEyebrowRow}>
                  <View
                    style={[
                      styles.activeLiveDot,
                      { backgroundColor: activeCompTheme.accent },
                    ]}
                  />
                  <Text
                    style={[
                      styles.activeCompEyebrow,
                      { color: activeCompTheme.badgeText },
                    ]}
                  >
                    {ed.is_public
                      ? "ACTIVE TOURNAMENT"
                      : "ACTIVE TOURNAMENT (DRAFT)"}
                  </Text>
                </View>
                <Text style={styles.activeCompTitle}>
                  {ed.name} is underway
                </Text>
                <Text style={styles.activeCompSub}>
                  {ed.end_date
                    ? `Finals Day: ${formatDate(ed.end_date)}`
                    : formatDateRange(ed.start_date, ed.end_date) ||
                      (ed.competition_type === "handicap"
                        ? "View draws, fixtures & handicaps"
                        : "View draws, fixtures & format")}
                </Text>
              </View>
              <View style={styles.activeCompActions}>
                <Pressable
                  onPress={() =>
                    router.push(
                      `/competitions/${ed.competition_slug}/${ed.year}?tab=draws` as never
                    )
                  }
                  style={[
                    styles.activeCompBtn,
                    { backgroundColor: activeCompTheme.accent },
                  ]}
                >
                  <Text style={styles.activeCompBtnText}>Open Draws →</Text>
                </Pressable>
                <Pressable
                  onPress={() => dismissBanner(ed.id)}
                  hitSlop={10}
                  style={styles.dismissBtn}
                  accessibilityLabel={`Dismiss ${ed.name} banner`}
                >
                  <Ionicons name="close" size={18} color={colors.textSecondary} />
                </Pressable>
              </View>
            </View>
          </Card>
        );
      })}

      {/* My Division Hero when signed in and enrolled */}
      {my_division ? (
        <Card style={styles.myDivCard}>
          <View style={styles.myDivRow}>
            <View style={{ flex: 1, minWidth: 200 }}>
              <Text style={styles.myDivEyebrow}>
                {my_division.is_closed
                  ? "YOUR LAST DIVISION"
                  : "YOUR ACTIVE DIVISION"}
              </Text>
              <Text style={styles.myDivTitle}>
                Division {my_division.division} · {season.name}
              </Text>
              <Text style={styles.myDivMeta}>
                {myMedal ? `${myMedal.emoji} ` : ""}
                Rank #{my_division.rank_in_division} of{" "}
                {my_division.division_size} · {my_division.total_points} pts ·{" "}
                {my_division.matches_played}/{my_division.total_opponents} played
              </Text>
            </View>
            <View style={styles.myDivActions}>
              {!my_division.is_closed ? (
                <Button
                  label="Enter Score"
                  size="sm"
                  onPress={() => router.push("/enter")}
                />
              ) : null}
              <Button
                label="View Table"
                size="sm"
                variant="outline"
                onPress={() =>
                  router.push(
                    `/${season.year}/round/${season.season_round}/division/${my_division.division}`
                  )
                }
              />
              {my_division.whatsapp_invite_url ? (
                <WhatsAppLinkButton
                  url={my_division.whatsapp_invite_url}
                  variant="darkGhost"
                />
              ) : null}
            </View>
          </View>
        </Card>
      ) : !user ? (
        <Card style={styles.guestBanner}>
          <View style={styles.myDivRow}>
            <View style={{ flex: 1, minWidth: 200 }}>
              <Text style={styles.guestTitle}>Highgate CLTC Ladder</Text>
              <Text style={styles.guestSub}>
                Sign in to record match results, track your division, and view
                full player names.
              </Text>
            </View>
            <Button
              label="Log In"
              variant="secondary"
              size="sm"
              onPress={() => router.push("/login")}
            />
          </View>
        </Card>
      ) : null}

      {/* Season Progress Hero */}
      <Card>
        <SectionHeader
          title={`${season.name} Progress`}
          subtitle={formatDateRange(season.start_date, season.end_date)}
          right={
            <Pressable
              onPress={() => router.push(`/stats?season=${season.id}`)}
            >
              <Badge label="Round Stats →" variant="blue" />
            </Pressable>
          }
        />

        <View style={styles.kpiRow}>
          <Badge label={`${stats.divisions} Divisions`} />
          <Badge label={`${stats.player_count} Players`} />
          <Badge
            label={`${stats.results_count} / ${stats.total_games_count} Matches (${stats.percentage_played}%)`}
            variant="green"
          />
          {season.is_closed ? <Badge label="Round Closed" variant="amber" /> : null}
        </View>

        <SeasonProgressChart progress={progress} />
      </Card>

      {/* Recent Results + Leaders two-column on desktop, stacked on mobile */}
      <View style={[styles.splitGrid, isDesktop && styles.splitGridDesktop]}>
        <Card style={isDesktop ? styles.colResults : undefined}>
          <SectionHeader
            title="Recent Results"
            right={
              <Badge
                label={
                  recent_results.length > 0
                    ? `Last ${recent_results.length} match${recent_results.length === 1 ? "" : "es"}`
                    : "0 matches"
                }
              />
            }
          />
          {visibleResults.length === 0 ? (
            <Text style={styles.emptyMsg}>No matches recorded in this round yet.</Text>
          ) : (
            <RecentResultsList
              matches={visibleResults}
              showDivisionBadge
              onSelectH2H={setH2HTarget}
            />
          )}

          {recent_results.length > resultsLimit ? (
            <Button
              label="Show More Results"
              variant="outline"
              size="sm"
              onPress={() => setResultsLimit((prev) => prev + 15)}
              style={{ marginTop: spacing.md }}
            />
          ) : null}
        </Card>

        <Card style={isDesktop ? styles.colLeaders : undefined}>
          <SectionHeader
            title="Division Leaders"
            right={
              <Pressable onPress={() => router.push("/ladder")}>
                <Text style={styles.linkText}>All Grids →</Text>
              </Pressable>
            }
          />
          <View style={styles.list}>
            {leaders.map((leader) => (
              <View key={leader.division} style={styles.leaderRow}>
                <Pressable
                  onPress={() =>
                    router.push(
                      `/${season.year}/round/${season.season_round}/division/${leader.division}`
                    )
                  }
                  style={styles.divPill}
                >
                  <Text style={styles.divPillText}>Div {leader.division}</Text>
                </Pressable>
                <Pressable
                  disabled={!leader.player_id}
                  onPress={() => {
                    if (leader.player_id) {
                      router.push(`/player/${leader.player_slug || leader.player_id}` as never);
                    }
                  }}
                  style={{ flex: 1 }}
                >
                  <Text
                    style={[
                      styles.leaderName,
                      !leader.player_id && styles.mutedName,
                    ]}
                    numberOfLines={1}
                  >
                    {leader.player}
                  </Text>
                </Pressable>
                <Text style={styles.leaderPts}>{String(leader.total)} pts</Text>
                <Text style={styles.leaderPct}>{leader.played.toFixed(0)}%</Text>
              </View>
            ))}
          </View>
        </Card>
      </View>

      <H2HSheet target={h2hTarget} onClose={() => setH2HTarget(null)} />
    </PageScroll>
  );
}

const styles = StyleSheet.create({
  myDivCard: {
    backgroundColor: colors.navy,
    borderColor: colors.navyDark,
  },
  myDivRow: {
    flexDirection: "row",
    flexWrap: "wrap",
    alignItems: "center",
    justifyContent: "space-between",
    gap: spacing.md,
  },
  myDivEyebrow: {
    fontSize: 13,
    fontWeight: "700",
    color: colors.clubBlue,
    letterSpacing: 0.8,
  },
  myDivTitle: {
    fontSize: 20,
    fontWeight: "800",
    color: colors.white,
    marginTop: 2,
  },
  myDivMeta: {
    fontSize: 15,
    fontWeight: "500",
    color: "#E2E8F0",
    marginTop: 4,
  },
  myDivActions: {
    flexDirection: "row",
    flexWrap: "wrap",
    alignItems: "center",
    gap: spacing.sm,
  },
  guestBanner: {
    backgroundColor: colors.clubBlueSoft,
    borderColor: colors.clubBlue,
  },
  guestTitle: {
    fontSize: 18,
    fontWeight: "800",
    color: colors.navyDark,
  },
  guestSub: {
    fontSize: 15,
    fontWeight: "500",
    color: colors.textSecondary,
    marginTop: 2,
  },
  kpiRow: {
    flexDirection: "row",
    flexWrap: "wrap",
    gap: spacing.sm,
    marginBottom: spacing.md,
  },
  splitGrid: {
    gap: spacing.lg,
  },
  splitGridDesktop: {
    flexDirection: "row",
    alignItems: "flex-start",
  },
  colResults: {
    flex: 6,
  },
  colLeaders: {
    flex: 5,
  },
  linkText: {
    fontSize: 15,
    fontWeight: "700",
    color: colors.navy,
  },
  list: {
    gap: 2,
  },
  leaderRow: {
    flexDirection: "row",
    alignItems: "center",
    gap: spacing.md,
    paddingVertical: 10,
    borderBottomWidth: 1,
    borderBottomColor: colors.surfaceMuted,
  },
  divPill: {
    backgroundColor: colors.surfaceMuted,
    paddingHorizontal: 10,
    paddingVertical: 5,
    borderRadius: radii.sm,
    minWidth: 64,
    alignItems: "center",
  },
  divPillText: {
    fontSize: 14,
    fontWeight: "700",
    color: colors.navy,
  },
  leaderName: {
    fontSize: 16,
    fontWeight: "700",
    color: colors.text,
  },
  mutedName: {
    color: colors.textMuted,
    fontWeight: "500",
  },
  leaderPts: {
    fontSize: 15,
    fontWeight: "700",
    color: colors.navy,
    fontVariant: ["tabular-nums"],
  },
  leaderPct: {
    fontSize: 14,
    fontWeight: "600",
    color: colors.textMuted,
    width: 44,
    textAlign: "right",
    fontVariant: ["tabular-nums"],
  },
  emptyMsg: {
    fontSize: 15,
    fontWeight: "500",
    color: colors.textMuted,
    paddingVertical: spacing.lg,
    textAlign: "center",
  },
  activeCompBanner: {
    borderLeftWidth: 4,
    paddingVertical: spacing.md,
  },
  activeCompRow: {
    flexDirection: "row",
    flexWrap: "wrap",
    alignItems: "center",
    justifyContent: "space-between",
    gap: spacing.sm,
  },
  activeCompEyebrowRow: {
    flexDirection: "row",
    alignItems: "center",
    gap: 6,
  },
  activeLiveDot: {
    width: 7,
    height: 7,
    borderRadius: radii.pill,
  },
  activeCompEyebrow: {
    fontSize: 11,
    fontWeight: "800",
    letterSpacing: 0.7,
  },
  activeCompTitle: {
    fontSize: 17,
    fontWeight: "800",
    color: colors.text,
    marginTop: 2,
  },
  activeCompSub: {
    fontSize: 13,
    fontWeight: "500",
    color: colors.textSecondary,
    marginTop: 2,
  },
  activeCompActions: {
    flexDirection: "row",
    alignItems: "center",
    gap: spacing.xs,
  },
  activeCompBtn: {
    paddingHorizontal: spacing.md,
    paddingVertical: 8,
    borderRadius: radii.md,
  },
  activeCompBtnText: {
    fontSize: 13,
    fontWeight: "800",
    color: colors.white,
  },
  dismissBtn: {
    padding: 6,
    borderRadius: radii.pill,
  },
});
