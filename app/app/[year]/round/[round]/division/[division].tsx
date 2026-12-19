import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useLocalSearchParams, useRouter } from "expo-router";
import React, { useState } from "react";
import { Pressable, StyleSheet, Text, View } from "react-native";

import { apiClient, extractApiError } from "../../../../../src/api/client";
import { useAuth } from "../../../../../src/auth/AuthContext";
import { useScreenQuery } from "../../../../../src/hooks/useScreenQuery";
import { H2HSheet, type H2HTarget } from "../../../../../src/components/H2HSheet";
import { LadderCrossTable } from "../../../../../src/components/LadderCrossTable";
import { WhatsAppLinkButton } from "../../../../../src/components/WhatsAppLinkButton";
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
} from "../../../../../src/components/ui";
import { colors, radii, spacing, useResponsive } from "../../../../../src/theme/tokens";
import { formatDateRange } from "../../../../../src/utils/dates";

function paramNum(v: string | string[] | undefined): number {
  const s = Array.isArray(v) ? v[0] : v;
  return Number(s || 0);
}

export default function DivisionDetailScreen() {
  const router = useRouter();
  const queryClient = useQueryClient();
  const { user } = useAuth();
  const { isDesktop } = useResponsive();
  const params = useLocalSearchParams<{
    year: string;
    round: string;
    division: string;
  }>();

  const year = paramNum(params.year);
  const seasonRound = paramNum(params.round);
  const divisionId = paramNum(params.division);
  const [h2hTarget, setH2HTarget] = useState<H2HTarget | null>(null);
  const [subNotice, setSubNotice] = useState<string | null>(null);

  const queryKey = [
    "division-detail",
    year,
    seasonRound,
    divisionId,
    user?.id ?? "anon",
  ];

  const { data, isLoading, error, refetch } = useScreenQuery({
    queryKey,
    enabled: year > 0 && seasonRound > 0 && divisionId > 0,
    queryFn: async () => {
      const { data, error } = await apiClient.GET(
        "/v1/ladder/seasons/{year}/round/{season_round}/division/{division_id}/",
        {
          params: {
            path: {
              year,
              season_round: seasonRound,
              division_id: divisionId,
            },
          },
        }
      );
      if (error || !data) {
        throw new Error(extractApiError(error, "Division not found."));
      }
      return data;
    },
  });

  const subMutation = useMutation({
    mutationFn: async () => {
      const { data, error } = await apiClient.POST(
        "/v1/ladder/seasons/{year}/round/{season_round}/division/{division_id}/subscription/",
        {
          params: {
            path: {
              year,
              season_round: seasonRound,
              division_id: divisionId,
            },
          },
        }
      );
      if (error || !data) {
        throw new Error(extractApiError(error, "Could not update subscription."));
      }
      return data;
    },
    onSuccess: (res) => {
      setSubNotice(res.detail);
      void queryClient.invalidateQueries({ queryKey });
      void queryClient.invalidateQueries({ queryKey: ["account"] });
    },
  });

  if (isLoading) {
    return (
      <PageScroll>
        <LoadingState label="Loading division..." />
      </PageScroll>
    );
  }

  if (error || !data) {
    return (
      <PageScroll>
        <ErrorState
          message={(error as Error)?.message || "Could not load division."}
          onRetry={() => void refetch()}
        />
      </PageScroll>
    );
  }

  const { season, stats, grid, recent_results } = data;
  const dateRange = formatDateRange(season.start_date, season.end_date);

  const headerBody = (
    <View style={[styles.headerRow, !isDesktop && styles.headerRowMobile]}>
      <View style={isDesktop ? styles.headerLeftDesktop : undefined}>
        <Text style={isDesktop ? styles.titleDesktop : styles.titleMobile}>
          <Text
            onPress={() => router.push(`/${year}/round/${seasonRound}`)}
            style={styles.roundBreadcrumb}
          >
            {season.year} Round {season.season_round}
          </Text>
          {" - Division: "}
          {data.division}
        </Text>
        <Text style={isDesktop ? styles.subtitleDesktop : styles.subtitleMobile}>
          {dateRange}
        </Text>
      </View>

      {user ? (
        <View
          style={[
            styles.rightControls,
            !isDesktop && styles.rightControlsMobile,
          ]}
        >
          <View style={styles.navBtns}>
            <Button
              label={data.subscribed ? "Unsubscribe" : "Subscribe"}
              variant={data.subscribed ? "outline" : "outline"}
              size="sm"
              loading={subMutation.isPending}
              onPress={() => subMutation.mutate()}
            />
            {data.whatsapp_invite_url ? (
              <WhatsAppLinkButton
                url={data.whatsapp_invite_url}
                variant="outline"
              />
            ) : null}
          </View>
          {subNotice ? <Text style={styles.subNotice}>{subNotice}</Text> : null}
        </View>
      ) : null}
    </View>
  );

  return (
    <PageScroll desktopClean={isDesktop}>
      <View style={styles.desktopHeader}>{headerBody}</View>

      {/* Cross Table directly below header */}
      <LadderCrossTable grid={grid} onPressCell={setH2HTarget} />

      {/* Division Stats */}
      <Card>
        <SectionHeader
          title={`Division ${data.division} Stats`}
          subtitle={`${stats.total_matches_played} of ${stats.total_matches} matches played (${stats.matches_remaining} remaining)`}
          right={
            <Badge
              label={`${stats.perc_matches_played.toFixed(1)}%`}
              variant="green"
            />
          }
        />

        <View style={styles.progressTrack}>
          <View
            style={[
              styles.progressFill,
              { width: `${Math.min(100, stats.perc_matches_played)}%` },
            ]}
          />
        </View>

        <View style={styles.podiumBox}>
          <Text style={styles.kpiLabel}>
            {data.is_closed ? "FINAL PODIUM (TOP 3)" : "CURRENT TOP 3"}
          </Text>
          {stats.podium.length > 0 ? (
            <View style={styles.podiumList}>
              {stats.podium.map((entry, idx) => {
                const medal = podiumMedalMeta(entry.place);
                const recordParts = [
                  `${entry.won}W–${entry.lost}L`,
                  entry.retired > 0 ? `${entry.retired}R` : null,
                  entry.incomplete > 0 ? `${entry.incomplete}I` : null,
                ]
                  .filter(Boolean)
                  .join("–");
                return (
                  <Pressable
                    key={entry.player_id}
                    onPress={() =>
                      router.push(
                        `/player/${entry.player_slug || entry.player_id}` as never
                      )
                    }
                    style={[
                      styles.podiumRow,
                      idx === stats.podium.length - 1 && styles.podiumRowLast,
                    ]}
                  >
                    <Badge
                      label={medal ? `${medal.emoji} ${medal.ordinal}` : `#${entry.place}`}
                      variant={medal ? medal.variant : "neutral"}
                    />
                    <View style={{ flex: 1, minWidth: 0 }}>
                      <Text style={styles.podiumName} numberOfLines={1}>
                        {entry.player_name}
                      </Text>
                      <Text style={styles.podiumMeta} numberOfLines={1}>
                        Avg {entry.avg} · {recordParts}
                      </Text>
                    </View>
                    <Badge
                      label={`${entry.total} pts`}
                      variant={medal ? medal.variant : "neutral"}
                    />
                  </Pressable>
                );
              })}
            </View>
          ) : (
            <Text style={styles.kpiValue}>No matches yet</Text>
          )}
        </View>

        <View style={styles.kpiGrid}>
          <View style={styles.kpiBox}>
            <Text style={styles.kpiLabel}>AVG MATCH SCORE</Text>
            <Text style={styles.kpiValue}>{stats.avg_match_score ?? "—"}</Text>
            <Text style={styles.kpiSub}>
              {stats.avg_games_per_match
                ? `${stats.avg_games_per_match} games/match (${stats.total_games_played} total)`
                : "No completed matches"}
            </Text>
          </View>

          <View style={styles.kpiBox}>
            <Text style={styles.kpiLabel}>CLOSE MATCHES (9–7 / 9–8)</Text>
            <Text style={styles.kpiValue}>
              {stats.close_matches_count} ({stats.close_matches_pct.toFixed(0)}%)
            </Text>
            <Text style={styles.kpiSub}>Decided by 1–2 games</Text>
          </View>
        </View>
      </Card>

      {/* Latest Results */}
      <Card>
        <SectionHeader
          title="Latest Results"
          right={
            <Badge
              label={`${recent_results.length} match${recent_results.length === 1 ? "" : "es"}`}
            />
          }
        />
        {recent_results.length === 0 ? (
          <Text style={styles.emptyText}>
            No matches recorded yet for this division.
          </Text>
        ) : (
          <RecentResultsList
            matches={recent_results}
            onSelectH2H={setH2HTarget}
          />
        )}
      </Card>

      <H2HSheet target={h2hTarget} onClose={() => setH2HTarget(null)} />
    </PageScroll>
  );
}

const styles = StyleSheet.create({
  desktopHeader: {
    paddingBottom: spacing.xs,
  },
  headerRow: {
    flexDirection: "row",
    flexWrap: "wrap",
    alignItems: "flex-end",
    justifyContent: "space-between",
    gap: spacing.md,
  },
  headerRowMobile: {
    flexDirection: "column",
    alignItems: "stretch",
    gap: spacing.sm,
  },
  headerLeftDesktop: {
    flex: 1,
    minWidth: 260,
  },
  titleMobile: {
    fontSize: 22,
    fontWeight: "700",
    color: colors.text,
  },
  titleDesktop: {
    fontSize: 32,
    fontWeight: "700",
    color: colors.text,
    letterSpacing: -0.3,
  },
  roundBreadcrumb: {
    color: colors.text,
  },
  subtitleMobile: {
    fontSize: 15,
    fontWeight: "500",
    color: colors.textMuted,
    marginTop: 2,
  },
  subtitleDesktop: {
    fontSize: 17,
    fontWeight: "500",
    color: colors.textMuted,
    marginTop: 4,
  },
  rightControls: {
    alignItems: "flex-end",
    gap: spacing.xs,
  },
  rightControlsMobile: {
    alignItems: "flex-start",
  },
  navBtns: {
    flexDirection: "row",
    flexWrap: "wrap",
    gap: spacing.sm,
  },
  subNotice: {
    fontSize: 14,
    fontWeight: "700",
    color: colors.courtGreen,
  },
  progressTrack: {
    height: 8,
    backgroundColor: colors.surfaceMuted,
    borderRadius: radii.pill,
    overflow: "hidden",
    marginBottom: spacing.md,
  },
  progressFill: {
    height: "100%",
    backgroundColor: colors.courtGreen,
  },
  podiumBox: {
    backgroundColor: colors.surfaceMuted,
    borderRadius: radii.md,
    padding: spacing.md,
    marginBottom: spacing.md,
  },
  podiumList: {
    marginTop: spacing.xs,
  },
  podiumRow: {
    flexDirection: "row",
    alignItems: "center",
    gap: spacing.sm,
    paddingVertical: 8,
    borderBottomWidth: 1,
    borderBottomColor: colors.border,
  },
  podiumRowLast: {
    borderBottomWidth: 0,
    paddingBottom: 2,
  },
  podiumName: {
    fontSize: 16,
    fontWeight: "700",
    color: colors.linkBlue,
  },
  podiumMeta: {
    fontSize: 13,
    fontWeight: "500",
    color: colors.textMuted,
    marginTop: 1,
  },
  kpiGrid: {
    flexDirection: "row",
    flexWrap: "wrap",
    gap: spacing.md,
  },
  kpiBox: {
    flex: 1,
    minWidth: 180,
    backgroundColor: colors.surfaceMuted,
    borderRadius: radii.md,
    padding: spacing.md,
  },
  kpiLabel: {
    fontSize: 13,
    fontWeight: "700",
    color: colors.textMuted,
  },
  kpiValue: {
    fontSize: 19,
    fontWeight: "800",
    color: colors.navy,
    marginTop: 4,
  },
  kpiSub: {
    fontSize: 14,
    fontWeight: "500",
    color: colors.textSecondary,
    marginTop: 2,
  },
  emptyText: {
    fontSize: 15,
    fontWeight: "500",
    color: colors.textMuted,
    textAlign: "center",
    paddingVertical: spacing.lg,
  },
});
