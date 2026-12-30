import { useScreenQuery } from "../../hooks/useScreenQuery";
import { useRouter } from "expo-router";
import React, { useEffect, useState } from "react";
import {
  FlatList,
  Modal,
  Pressable,
  StyleSheet,
  Text,
  View,
} from "react-native";
import { useSafeAreaInsets } from "react-native-safe-area-context";

import { apiClient, extractApiError } from "../../api/client";
import type { CompetitionStatsOut } from "../../api/types";
import { useAuth } from "../../auth/AuthContext";
import { useCompetitions } from "../../competitions/CompetitionContext";
import { getCompetitionTheme } from "../../theme/competitionThemes";
import {
  cardShadow,
  colors,
  radii,
  spacing,
  useResponsive,
} from "../../theme/tokens";
import {
  Badge,
  Button,
  Card,
  ErrorState,
  LoadingState,
  PageScroll,
  SectionHeader,
} from "../ui";
import { CompetitionEditionsChart } from "./CompetitionEditionsChart";

type PickerOption = {
  key: string;
  label: string;
  sublabel?: string;
  onSelect: () => void;
};

const SINGLES_ONLY_EVENTS = new Set([
  "singles",
  "mens_singles",
  "womens_singles",
]);
const DOUBLES_ONLY_EVENTS = new Set([
  "doubles",
  "mens_doubles",
  "womens_doubles",
  "mixed_doubles",
]);

export function CompetitionStatsScreen({ slug }: { slug: string }) {
  const router = useRouter();
  const insets = useSafeAreaInsets();
  const { user } = useAuth();
  const { isDesktop } = useResponsive();
  const { competitions } = useCompetitions();

  const [period, setPeriod] = useState<"all" | "5y" | "3y">("all");
  const [selectedYear, setSelectedYear] = useState<number | undefined>(
    undefined
  );
  const [drawScope, setDrawScope] = useState<"all" | "main" | "plate">("all");
  const [selectedEvent, setSelectedEvent] = useState<string>("all");
  const [pickerModal, setPickerModal] = useState<"year" | "event" | null>(null);

  useEffect(() => {
    setPeriod("all");
    setSelectedYear(undefined);
    setDrawScope("all");
    setSelectedEvent("all");
    setPickerModal(null);
  }, [slug]);

  const { data, isLoading, error, refetch } = useScreenQuery<CompetitionStatsOut>({
    queryKey: [
      "competition-stats",
      slug,
      period,
      selectedYear ?? null,
      drawScope,
      selectedEvent,
      user?.id ?? "anon",
    ],
    enabled: Boolean(slug),
    queryFn: async () => {
      const { data, error } = await apiClient.GET(
        "/v1/competitions/{slug}/stats/",
        {
          params: {
            path: { slug },
            query: {
              period,
              year: selectedYear ?? null,
              draw_scope: drawScope,
              event: selectedEvent,
            },
          },
        }
      );
      if (error || !data) {
        throw new Error(
          extractApiError(error, "Could not load competition stats.")
        );
      }
      return data;
    },
  });

  const compMeta = competitions.find((c) => c.slug === slug) ?? null;
  const theme = getCompetitionTheme(
    slug,
    data?.competition.competition_type ?? compMeta?.competition_type,
    data?.competition.accent_color ?? compMeta?.accent_color
  );

  if (isLoading) {
    return (
      <PageScroll>
        <LoadingState label="Computing competition stats..." />
      </PageScroll>
    );
  }

  if (error || !data) {
    return (
      <PageScroll>
        <ErrorState
          message={
            (error as Error)?.message || "Could not load competition stats."
          }
          onRetry={() => void refetch()}
        />
      </PageScroll>
    );
  }

  const pageSize = data.page_size || 10;
  const filterResetKey = `${slug}:${data.filter.filter_type}:${data.filter.period ?? ""}:${data.filter.selected_year ?? ""}:${data.filter.draw_scope}:${data.filter.event}`;
  const selectedEventObj = data.available_events.find(
    (ev) => ev.value === data.filter.event
  );

  const yearOptions: PickerOption[] = [
    {
      key: "clear-year",
      label: "All Years (Clear Year Filter)",
      onSelect: () => {
        setSelectedYear(undefined);
      },
    },
    ...data.available_years.map((yr) => ({
      key: String(yr),
      label: String(yr),
      onSelect: () => {
        setSelectedYear(yr);
      },
    })),
  ];

  const eventOptions: PickerOption[] = data.available_events.map((ev) => ({
    key: ev.value,
    label: ev.label,
    sublabel: `${ev.draws_count} draw${ev.draws_count === 1 ? "" : "s"}`,
    onSelect: () => {
      setSelectedEvent(ev.value);
    },
  }));

  const halfColStyle = isDesktop ? styles.gridHalf : undefined;
  const mi = data.match_insights;
  const showMatchInsights =
    mi.scored_matches > 0 || mi.walkovers_count > 0 || mi.retirements_count > 0;
  const isSingleEdition =
    data.editions_history.length <= 1 || data.filter.selected_year !== null;
  const isHandicapCompetition =
    data.competition.competition_type === "handicap";

  const showPartnerships =
    !isHandicapCompetition && !SINGLES_ONLY_EVENTS.has(data.filter.event);
  const showRivalries = !DOUBLES_ONLY_EVENTS.has(data.filter.event);

  const appearancesBoard = {
    key: "most-appearances",
    render: (containerStyle?: object) => (
      <LeaderboardCard
        title={isSingleEdition ? "Most Active" : "Most Appearances"}
        badge={isSingleEdition ? "Single Edition" : "Loyalty"}
        rows={data.leaderboards.most_appearances}
        pageSize={pageSize}
        resetKey={filterResetKey}
        emptyMessage="No draw entries recorded for this filter."
        containerStyle={containerStyle}
        headerColumns={
          isSingleEdition ? (
            <View style={styles.tableHeader}>
              <Text style={[styles.th, styles.colRank]}>#</Text>
              <Text style={[styles.th, { flex: 1 }]}>Player</Text>
              <Text style={[styles.th, styles.colSm]}>Won</Text>
              <Text style={[styles.th, styles.colSm]}>Draws</Text>
              <Text style={[styles.th, styles.colVal]}>Played</Text>
            </View>
          ) : (
            <View style={styles.tableHeader}>
              <Text style={[styles.th, styles.colRank]}>#</Text>
              <Text style={[styles.th, { flex: 1 }]}>Player</Text>
              <Text style={[styles.th, styles.colMd]}>Matches</Text>
              <Text style={[styles.th, styles.colSm]}>Draws</Text>
              <Text style={[styles.th, styles.colVal]}>Editions</Text>
            </View>
          )
        }
        renderRow={(row, rank, isLast) => (
          <Pressable
            key={row.player_id}
            onPress={() =>
              router.push(`/player/${row.player_slug}?tab=competitions` as never)
            }
            style={[styles.tr, isLast && styles.trLast]}
          >
            <Text style={styles.rankCell}>{rank}</Text>
            <View style={{ flex: 1, minWidth: 0 }}>
              <Text style={styles.playerLink} numberOfLines={1}>
                {row.player_name}
              </Text>
              <Text style={styles.rowSub} numberOfLines={1}>
                {row.won}W–{row.lost}L
                {row.titles > 0 ? (
                  <Text style={styles.inlineTitleText}>
                    {" · 🏆 "}
                    {row.titles}
                  </Text>
                ) : null}
              </Text>
            </View>
            {isSingleEdition ? (
              <>
                <Text style={[styles.numMuted, styles.colSm]} numberOfLines={1}>
                  {row.won}
                </Text>
                <Text style={[styles.numMuted, styles.colSm]} numberOfLines={1}>
                  {row.draws_entered}
                </Text>
                <Text style={[styles.numBold, styles.colVal]} numberOfLines={1}>
                  {row.played}
                </Text>
              </>
            ) : (
              <>
                <Text style={[styles.numMuted, styles.colMd]} numberOfLines={1}>
                  {row.played}
                </Text>
                <Text style={[styles.numMuted, styles.colSm]} numberOfLines={1}>
                  {row.draws_entered}
                </Text>
                <Text style={[styles.numBold, styles.colVal]} numberOfLines={1}>
                  {row.editions_entered}
                </Text>
              </>
            )}
          </Pressable>
        )}
      />
    ),
  };

  const partnershipsBoard = {
    key: "top-partnerships",
    render: (containerStyle?: object) => (
      <LeaderboardCard
        title="Top Doubles Partnerships"
        badge="Doubles & Mixed"
        rows={data.leaderboards.top_partnerships}
        pageSize={pageSize}
        resetKey={filterResetKey}
        emptyMessage="No doubles partnerships recorded for this filter."
        containerStyle={containerStyle}
        headerColumns={
          <View style={styles.tableHeader}>
            <Text style={[styles.th, styles.colRank]}>#</Text>
            <Text style={[styles.th, { flex: 1 }]}>Pair</Text>
            <Text style={[styles.th, styles.colMd]}>W–L</Text>
            <Text style={[styles.th, styles.colVal]}>Wins</Text>
          </View>
        }
        renderRow={(row, rank, isLast) => (
          <View
            key={row.pair_key}
            style={[styles.tr, isLast && styles.trLast]}
          >
            <Text style={styles.rankCell}>{rank}</Text>
            <View style={{ flex: 1, minWidth: 0 }}>
              <View style={styles.pairLinksWrap}>
                <Pressable
                  onPress={() =>
                    router.push(`/player/${row.partner_a_slug}?tab=competitions` as never)
                  }
                >
                  <Text style={styles.playerLink} numberOfLines={1}>
                    {row.partner_a_name}
                  </Text>
                </Pressable>
                <Text style={styles.ampText}> &amp; </Text>
                <Pressable
                  onPress={() =>
                    router.push(`/player/${row.partner_b_slug}?tab=competitions` as never)
                  }
                >
                  <Text style={styles.playerLink} numberOfLines={1}>
                    {row.partner_b_name}
                  </Text>
                </Pressable>
              </View>
              <Text style={styles.rowSub} numberOfLines={1}>
                {row.draws_together} draw
                {row.draws_together === 1 ? "" : "s"}
                {row.played > 0 ? ` · ${row.win_rate_display}` : ""}
                {row.titles > 0 ? (
                  <Text style={styles.inlineTitleText}>
                    {" · 🏆 "}
                    {row.titles}
                  </Text>
                ) : null}
              </Text>
            </View>
            <Text style={[styles.numMuted, styles.colMd]} numberOfLines={1}>
              {row.won}–{row.lost}
            </Text>
            <Text style={[styles.numBold, styles.colVal]} numberOfLines={1}>
              {row.won}
            </Text>
          </View>
        )}
      />
    ),
  };

  const rivalriesBoard = {
    key: "top-rivalries",
    render: (containerStyle?: object) => (
      <LeaderboardCard
        title="Most Played Singles Rivalries"
        badge="Head-to-Head"
        rows={data.leaderboards.top_rivalries}
        pageSize={pageSize}
        resetKey={filterResetKey}
        emptyMessage="No repeat singles matchups (2+ matches) for this filter."
        containerStyle={containerStyle}
        headerColumns={
          <View style={styles.tableHeader}>
            <Text style={[styles.th, styles.colRank]}>#</Text>
            <Text style={[styles.th, { flex: 1 }]}>Rivalry</Text>
            <Text style={[styles.th, styles.colMd]}>Record</Text>
            <Text style={[styles.th, styles.colVal]}>Matches</Text>
          </View>
        }
        renderRow={(row, rank, isLast) => (
          <View
            key={`${row.player_a_id}-${row.player_b_id}`}
            style={[styles.tr, isLast && styles.trLast]}
          >
            <Text style={styles.rankCell}>{rank}</Text>
            <View style={{ flex: 1, minWidth: 0 }}>
              <View style={styles.pairLinksWrap}>
                <Pressable
                  onPress={() =>
                    router.push(
                      `/player/${row.player_a_slug}?tab=competitions` as never
                    )
                  }
                >
                  <Text style={styles.playerLink} numberOfLines={1}>
                    {row.player_a_name}
                  </Text>
                </Pressable>
                <Text style={styles.vsText}> vs </Text>
                <Pressable
                  onPress={() =>
                    router.push(
                      `/player/${row.player_b_slug}?tab=competitions` as never
                    )
                  }
                >
                  <Text style={styles.playerLink} numberOfLines={1}>
                    {row.player_b_name}
                  </Text>
                </Pressable>
              </View>
              <Text style={styles.rowSub} numberOfLines={1}>
                Last met {row.last_year}
                {row.finals_met > 0
                  ? ` · ${row.finals_met} final${row.finals_met === 1 ? "" : "s"}`
                  : ""}
              </Text>
            </View>
            <View style={styles.colMd}>
              <Badge
                label={`${row.player_a_wins}–${row.player_b_wins}`}
                variant="neutral"
              />
            </View>
            <Text style={[styles.numBold, styles.colVal]}>
              {row.matches_played}
            </Text>
          </View>
        )}
      />
    ),
  };

  const visibleBoards: {
    key: string;
    render: (containerStyle?: object) => React.ReactNode;
  }[] = [
    {
      key: "most-titles",
      render: (containerStyle) => (
        <LeaderboardCard
          title="Most Titles"
          badge={
            data.filter.draw_scope === "plate"
              ? "Plate Champions"
              : data.filter.draw_scope === "main"
              ? "Main Champions"
              : "Main & Plate"
          }
          rows={data.leaderboards.most_titles}
          pageSize={pageSize}
          resetKey={filterResetKey}
          emptyMessage="No champions recorded for this filter."
          containerStyle={containerStyle}
          headerColumns={
            <View style={styles.tableHeader}>
              <Text style={[styles.th, styles.colRank]}>#</Text>
              <Text style={[styles.th, { flex: 1 }]}>Player</Text>
              <Text style={[styles.th, styles.colSm]}>Finals</Text>
              <Text style={[styles.th, styles.colVal]}>Titles</Text>
            </View>
          }
          renderRow={(row, rank, isLast) => (
            <Pressable
              key={row.player_id}
              onPress={() =>
                router.push(`/player/${row.player_slug}?tab=competitions` as never)
              }
              style={[styles.tr, isLast && styles.trLast]}
            >
              <Text style={styles.rankCell}>{rank}</Text>
              <View style={{ flex: 1, minWidth: 0 }}>
                <Text style={styles.playerLink} numberOfLines={1}>
                  {row.player_name}
                </Text>
                {data.filter.draw_scope === "all" ? (
                  <View style={styles.badgesWrap}>
                    {row.main_titles > 0 ? (
                      <Badge
                        label={`🏆 ${row.main_titles} Main`}
                        variant="gold"
                      />
                    ) : null}
                    {row.plate_titles > 0 ? (
                      <Badge
                        label={`Plate ×${row.plate_titles}`}
                        variant="amber"
                      />
                    ) : null}
                  </View>
                ) : row.title_badges.length > 0 ? (
                  <View style={styles.badgesWrap}>
                    {row.title_badges.map((b) => (
                      <Badge
                        key={`${b.label}-${b.is_plate ? "p" : "m"}`}
                        label={b.label}
                        variant={b.is_plate ? "amber" : "gold"}
                      />
                    ))}
                  </View>
                ) : null}
              </View>
              <Text style={[styles.numMuted, styles.colSm]} numberOfLines={1}>
                {row.finals}
              </Text>
              <Text style={[styles.numBold, styles.colVal]} numberOfLines={1}>
                {row.titles}
              </Text>
            </Pressable>
          )}
        />
      ),
    },
    {
      key: "most-finals",
      render: (containerStyle) => (
        <LeaderboardCard
          title="Most Finals Reached"
          badge="Champions & Runners-Up"
          rows={data.leaderboards.most_finals}
          pageSize={pageSize}
          resetKey={filterResetKey}
          emptyMessage="No finals recorded for this filter."
          containerStyle={containerStyle}
          headerColumns={
            <View style={styles.tableHeader}>
              <Text style={[styles.th, styles.colRank]}>#</Text>
              <Text style={[styles.th, { flex: 1 }]}>Player</Text>
              <Text style={[styles.th, styles.colMd]}>Win %</Text>
              <Text style={[styles.th, styles.colVal]}>Finals</Text>
            </View>
          }
          renderRow={(row, rank, isLast) => (
            <Pressable
              key={row.player_id}
              onPress={() =>
                router.push(`/player/${row.player_slug}?tab=competitions` as never)
              }
              style={[styles.tr, isLast && styles.trLast]}
            >
              <Text style={styles.rankCell}>{rank}</Text>
              <View style={{ flex: 1, minWidth: 0 }}>
                <Text style={styles.playerLink} numberOfLines={1}>
                  {row.player_name}
                </Text>
                <View style={styles.badgesWrap}>
                  {row.titles > 0 ? (
                    <Badge label={`🏆 ${row.titles}`} variant="gold" />
                  ) : null}
                  {row.runners_up > 0 ? (
                    <Badge label={`🥈 ${row.runners_up}`} variant="silver" />
                  ) : null}
                </View>
              </View>
              <Text style={[styles.numMuted, styles.colMd]} numberOfLines={1}>
                {row.final_win_rate_display}
              </Text>
              <Text style={[styles.numBold, styles.colVal]} numberOfLines={1}>
                {row.finals}
              </Text>
            </Pressable>
          )}
        />
      ),
    },
    {
      key: "most-won",
      render: (containerStyle) => (
        <LeaderboardCard
          title="Most Matches Won"
          badge={data.filter.filter_label}
          rows={data.leaderboards.most_won}
          pageSize={pageSize}
          resetKey={filterResetKey}
          emptyMessage="No match wins recorded for this filter."
          containerStyle={containerStyle}
          headerColumns={
            <View style={styles.tableHeader}>
              <Text style={[styles.th, styles.colRank]}>#</Text>
              <Text style={[styles.th, { flex: 1 }]}>Player</Text>
              <Text style={[styles.th, styles.colSm]}>Played</Text>
              <Text style={[styles.th, styles.colMd]}>Win %</Text>
              <Text style={[styles.th, styles.colVal]}>Won</Text>
            </View>
          }
          renderRow={(row, rank, isLast) => (
            <Pressable
              key={row.player_id}
              onPress={() =>
                router.push(`/player/${row.player_slug}?tab=competitions` as never)
              }
              style={[styles.tr, isLast && styles.trLast]}
            >
              <Text style={styles.rankCell}>{rank}</Text>
              <Text style={[styles.playerLink, { flex: 1 }]} numberOfLines={1}>
                {row.player_name}
              </Text>
              <Text style={[styles.numMuted, styles.colSm]} numberOfLines={1}>
                {row.played}
              </Text>
              <Text style={[styles.numMuted, styles.colMd]} numberOfLines={1}>
                {row.win_rate_display}
              </Text>
              <Text style={[styles.numBold, styles.colVal]} numberOfLines={1}>
                {row.won}
              </Text>
            </Pressable>
          )}
        />
      ),
    },
    {
      key: "best-win-rate",
      render: (containerStyle) => (
        <LeaderboardCard
          title="Highest Win %"
          badge={`Min ${data.filter.min_matches} matches`}
          rows={data.leaderboards.best_win_rate}
          pageSize={pageSize}
          resetKey={filterResetKey}
          emptyMessage={`No players with at least ${data.filter.min_matches} matches for this filter.`}
          containerStyle={containerStyle}
          headerColumns={
            <View style={styles.tableHeader}>
              <Text style={[styles.th, styles.colRank]}>#</Text>
              <Text style={[styles.th, { flex: 1 }]}>Player</Text>
              <Text style={[styles.th, styles.colMd]}>W–L</Text>
              <Text style={[styles.th, styles.colSm]}>Played</Text>
              <Text style={[styles.th, styles.colVal]}>Win %</Text>
            </View>
          }
          renderRow={(row, rank, isLast) => (
            <Pressable
              key={row.player_id}
              onPress={() =>
                router.push(`/player/${row.player_slug}?tab=competitions` as never)
              }
              style={[styles.tr, isLast && styles.trLast]}
            >
              <Text style={styles.rankCell}>{rank}</Text>
              <Text style={[styles.playerLink, { flex: 1 }]} numberOfLines={1}>
                {row.player_name}
              </Text>
              <Text style={[styles.numMuted, styles.colMd]} numberOfLines={1}>
                {row.won}–{row.lost}
              </Text>
              <Text style={[styles.numMuted, styles.colSm]} numberOfLines={1}>
                {row.played}
              </Text>
              <Text style={[styles.numBold, styles.colVal]} numberOfLines={1}>
                {row.win_rate_display}
              </Text>
            </Pressable>
          )}
        />
      ),
    },
    ...(showPartnerships
      ? [
          partnershipsBoard,
          ...(showRivalries ? [rivalriesBoard] : []),
          appearancesBoard,
        ]
      : [
          appearancesBoard,
          ...(showRivalries ? [rivalriesBoard] : []),
        ]),
  ];

  return (
    <PageScroll>
      {/* Header & Filters */}
      <Card style={styles.compactCard}>
        <View style={styles.titleLine}>
          <View style={[styles.accentBar, { backgroundColor: theme.accent }]} />
          <Text style={styles.pageTitle}>
            {data.competition.name} Stats &amp; Leaderboards
          </Text>
        </View>
        <View style={styles.showingRow}>
          <Text style={styles.showingText}>Showing records for:</Text>
          <View
            style={[styles.themedFilterPill, { backgroundColor: theme.primary }]}
          >
            <Text style={styles.themedFilterPillText}>
              {data.filter.filter_label}
            </Text>
          </View>
        </View>

        {/* Time Period Chips */}
        <View style={styles.filterGroup}>
          {(
            [
              ["all", "All-Time"],
              ["5y", "Past 5 Years"],
              ["3y", "Past 3 Years"],
            ] as const
          ).map(([val, lbl]) => {
            const active =
              data.filter.filter_type === "period" &&
              data.filter.period === val;
            return (
              <Pressable
                key={val}
                onPress={() => {
                  setPeriod(val);
                  setSelectedYear(undefined);
                }}
                style={[
                  styles.filterChip,
                  active && { backgroundColor: theme.accent },
                ]}
              >
                <Text
                  style={[styles.filterText, active && styles.filterTextActive]}
                >
                  {lbl}
                </Text>
              </Pressable>
            );
          })}
        </View>

        {/* Draw Scope Chips (Main / Plate) */}
        {data.has_plate_draws ? (
          <View style={styles.filterGroup}>
            {(
              [
                ["all", "All Draws"],
                ["main", "Main Draws"],
                ["plate", "Plate Draws"],
              ] as const
            ).map(([val, lbl]) => {
              const active = data.filter.draw_scope === val;
              return (
                <Pressable
                  key={val}
                  onPress={() => setDrawScope(val)}
                  style={[
                    styles.filterChip,
                    active && { backgroundColor: theme.primary },
                  ]}
                >
                  <Text
                    style={[
                      styles.filterText,
                      active && styles.filterTextActive,
                    ]}
                  >
                    {lbl}
                  </Text>
                </Pressable>
              );
            })}
          </View>
        ) : null}

        {/* Dropdown Selectors: By Year & By Event */}
        <View style={styles.selectRow}>
          <Pressable
            onPress={() => setPickerModal("year")}
            style={[
              styles.selectBtn,
              data.filter.selected_year
                ? {
                    borderColor: theme.accent,
                    backgroundColor: theme.accentSoft,
                  }
                : undefined,
            ]}
          >
            <Text
              style={[
                styles.selectBtnText,
                data.filter.selected_year
                  ? { color: theme.badgeText, fontWeight: "700" }
                  : undefined,
              ]}
              numberOfLines={1}
            >
              {data.filter.selected_year
                ? `Year: ${data.filter.selected_year}`
                : "By Year..."}
            </Text>
            <Text style={styles.caret}>▾</Text>
          </Pressable>

          <Pressable
            onPress={() => setPickerModal("event")}
            style={[
              styles.selectBtn,
              data.filter.event !== "all"
                ? {
                    borderColor: theme.accent,
                    backgroundColor: theme.accentSoft,
                  }
                : undefined,
            ]}
          >
            <Text
              style={[
                styles.selectBtnText,
                data.filter.event !== "all"
                  ? { color: theme.badgeText, fontWeight: "700" }
                  : undefined,
              ]}
              numberOfLines={1}
            >
              {data.filter.event !== "all" && selectedEventObj
                ? selectedEventObj.label
                : "By Event..."}
            </Text>
            <Text style={styles.caret}>▾</Text>
          </Pressable>
        </View>
      </Card>

      {/* Period Summary KPI Strip */}
      <View style={styles.kpiGrid}>
        <KpiTile
          label="EDITIONS"
          value={data.summary.editions_count}
          isDesktop={isDesktop}
        />
        <KpiTile
          label="DRAWS"
          value={data.summary.draws_count}
          isDesktop={isDesktop}
        />
        <KpiTile
          label="MATCHES PLAYED"
          value={data.summary.matches_played}
          isDesktop={isDesktop}
        />
        <KpiTile
          label="PLAYERS"
          value={data.summary.active_players}
          isDesktop={isDesktop}
        />
      </View>

      {/* Match Insights Strip */}
      {showMatchInsights ? (
        <Card style={styles.compactCard}>
          <SectionHeader
            title="Match Insights"
            subtitle={
              mi.scored_matches > 0
                ? `Based on ${mi.scored_matches} match${mi.scored_matches === 1 ? "" : "es"} with set scores`
                : "Match completion & outcome breakdown"
            }
            right={
              <Badge
                label={`${mi.completed_matches} completed`}
                variant="neutral"
              />
            }
          />
          <View style={styles.insightsWrap}>
            {mi.scored_matches > 0 ? (
              <>
                <InsightPill
                  label="3-Set Battles"
                  value={`${mi.three_setters_count} (${mi.three_setters_pct}%)`}
                />
                <InsightPill
                  label="Tiebreaks"
                  value={String(mi.tiebreaks_count)}
                />
                <InsightPill
                  label="Straight-Set Wins"
                  value={`${mi.straight_sets_count} (${mi.straight_sets_pct}%)`}
                />
              </>
            ) : null}
            <InsightPill
              label="Walkovers"
              value={String(mi.walkovers_count)}
            />
            <InsightPill
              label="Retirements"
              value={String(mi.retirements_count)}
            />
          </View>
        </Card>
      ) : null}

      {/* Historical Growth Chart */}
      {data.editions_history.length > 1 ? (
        <CompetitionEditionsChart
          slug={slug}
          editions={data.editions_history}
          theme={theme}
        />
      ) : null}

      {/* Leaderboards Grid */}
      <View style={[styles.boardsGrid, isDesktop && styles.boardsGridDesktop]}>
        {visibleBoards.map((board, idx) => {
          const isLastOdd =
            isDesktop &&
            idx === visibleBoards.length - 1 &&
            visibleBoards.length % 2 === 1;
          return (
            <React.Fragment key={board.key}>
              {board.render(isLastOdd ? styles.gridFull : halfColStyle)}
            </React.Fragment>
          );
        })}
      </View>

      {/* Competition-Specific Deep-Dive Card */}
      {data.has_handicap_grades && data.grade_breakdown.length > 0 ? (
        <Card style={styles.compactCard}>
          <SectionHeader
            title="Handicap Performance by Grade"
            subtitle="Completed matches by entrant grade (A* strongest – M)"
            right={
              data.handicap_upsets_total > 0 ? (
                <Badge
                  label={`Upsets: ${data.handicap_upsets_pct}% (${data.handicap_upsets}/${data.handicap_upsets_total})`}
                  variant="amber"
                />
              ) : undefined
            }
          />
          <View style={styles.tableHeader}>
            <Text style={[styles.th, styles.colGrade]}>Grade</Text>
            <Text style={[styles.th, { flex: 1 }]}>Win Rate</Text>
            <Text style={[styles.th, styles.colSm]}>Win %</Text>
            <Text style={[styles.th, styles.colMd]}>W–L</Text>
            {isDesktop ? (
              <Text style={[styles.th, styles.colSm]}>Entries</Text>
            ) : null}
            <Text style={[styles.th, styles.colTitleBadge]}>Titles</Text>
          </View>
          {data.grade_breakdown.map((g, idx) => {
            const isLast = idx === data.grade_breakdown.length - 1;
            const barWidth = `${Math.min(100, Math.max(0, g.win_rate))}%` as `${number}%`;
            return (
              <View
                key={g.grade}
                style={[styles.tr, isLast && styles.trLast]}
              >
                <View style={styles.colGrade}>
                  <View
                    style={[
                      styles.gradeChip,
                      { backgroundColor: theme.accentSoft },
                    ]}
                  >
                    <Text
                      style={[
                        styles.gradeChipText,
                        { color: theme.badgeText },
                      ]}
                    >
                      {g.grade}
                    </Text>
                  </View>
                </View>
                <View style={styles.barTrackWrap}>
                  <View style={styles.barTrack}>
                    <View
                      style={[
                        styles.barFill,
                        { width: barWidth, backgroundColor: theme.accent },
                      ]}
                    />
                    <View style={styles.barMidline} />
                  </View>
                </View>
                <Text style={[styles.numBold, styles.colSm]} numberOfLines={1}>
                  {g.win_rate_display}
                </Text>
                <Text style={[styles.numMuted, styles.colMd]} numberOfLines={1}>
                  {g.won}–{g.lost}
                </Text>
                {isDesktop ? (
                  <Text
                    style={[styles.numMuted, styles.colSm]}
                    numberOfLines={1}
                  >
                    {g.entries}
                  </Text>
                ) : null}
                <View style={styles.colTitleBadge}>
                  {g.titles > 0 ? (
                    <Badge label={`🏆 ${g.titles}`} variant="gold" />
                  ) : (
                    <Text style={styles.numMuted}>—</Text>
                  )}
                </View>
              </View>
            );
          })}
        </Card>
      ) : data.has_seeds && data.seed_breakdown.length > 0 ? (
        <Card style={styles.compactCard}>
          <SectionHeader
            title="Seeding Performance (Main Draws)"
            subtitle="Main draws with recorded seeding"
            right={
              data.seed_upsets_total > 0 ? (
                <Badge
                  label={`Seed Upsets: ${data.seed_upsets_pct}% (${data.seed_upsets}/${data.seed_upsets_total})`}
                  variant="amber"
                />
              ) : undefined
            }
          />
          <View style={styles.tableHeader}>
            <Text style={[styles.th, styles.colBucket]}>Seed</Text>
            <Text style={[styles.th, { flex: 1 }]}>Win Rate</Text>
            <Text style={[styles.th, styles.colSm]}>Win %</Text>
            <Text style={[styles.th, styles.colMd]}>W–L</Text>
            {isDesktop ? (
              <Text style={[styles.th, styles.colSm]}>Finals</Text>
            ) : null}
            <Text style={[styles.th, styles.colTitleBadge]}>Titles</Text>
          </View>
          {data.seed_breakdown.map((sb, idx) => {
            const isLast = idx === data.seed_breakdown.length - 1;
            const barWidth = `${Math.min(100, Math.max(0, sb.win_rate))}%` as `${number}%`;
            return (
              <View
                key={sb.bucket}
                style={[styles.tr, isLast && styles.trLast]}
              >
                <Text style={[styles.bucketCell, styles.colBucket]} numberOfLines={1}>
                  {sb.bucket}
                </Text>
                <View style={styles.barTrackWrap}>
                  <View style={styles.barTrack}>
                    <View
                      style={[
                        styles.barFill,
                        { width: barWidth, backgroundColor: theme.accent },
                      ]}
                    />
                    <View style={styles.barMidline} />
                  </View>
                </View>
                <Text style={[styles.numBold, styles.colSm]} numberOfLines={1}>
                  {sb.win_rate_display}
                </Text>
                <Text style={[styles.numMuted, styles.colMd]} numberOfLines={1}>
                  {sb.won}–{sb.lost}
                </Text>
                {isDesktop ? (
                  <Text
                    style={[styles.numMuted, styles.colSm]}
                    numberOfLines={1}
                  >
                    {sb.finals}
                  </Text>
                ) : null}
                <View style={styles.colTitleBadge}>
                  {sb.titles > 0 ? (
                    <Badge label={`🏆 ${sb.titles}`} variant="gold" />
                  ) : (
                    <Text style={styles.numMuted}>—</Text>
                  )}
                </View>
              </View>
            );
          })}
        </Card>
      ) : null}

      {/* Year / Event Picker Modal */}
      <Modal
        visible={pickerModal !== null}
        transparent
        statusBarTranslucent
        navigationBarTranslucent
        animationType="fade"
        onRequestClose={() => setPickerModal(null)}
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
          onPress={() => setPickerModal(null)}
        >
          <Pressable style={styles.modalSheet} onPress={() => {}}>
            <View style={styles.modalHeader}>
              <Text style={styles.modalTitle}>
                {pickerModal === "year" ? "Filter by Year" : "Filter by Event"}
              </Text>
              <Pressable onPress={() => setPickerModal(null)}>
                <Text style={[styles.modalClose, { color: theme.badgeText }]}>
                  Done
                </Text>
              </Pressable>
            </View>
            <FlatList
              data={pickerModal === "year" ? yearOptions : eventOptions}
              keyExtractor={(item) => item.key}
              renderItem={({ item }) => (
                <Pressable
                  onPress={() => {
                    item.onSelect();
                    setPickerModal(null);
                  }}
                  style={styles.modalRow}
                >
                  <Text style={styles.modalRowText}>{item.label}</Text>
                  {item.sublabel ? (
                    <Text style={styles.modalRowSub}>{item.sublabel}</Text>
                  ) : null}
                </Pressable>
              )}
            />
          </Pressable>
        </Pressable>
      </Modal>
    </PageScroll>
  );
}

function KpiTile({
  label,
  value,
  isDesktop,
}: {
  label: string;
  value: number;
  isDesktop: boolean;
}) {
  return (
    <View
      style={[
        styles.kpiBox,
        isDesktop ? styles.kpiBoxDesktop : styles.kpiBoxMobile,
      ]}
    >
      <Text style={styles.kpiLabel}>{label}</Text>
      <Text style={styles.kpiVal}>{value}</Text>
    </View>
  );
}

function InsightPill({ label, value }: { label: string; value: string }) {
  return (
    <View style={styles.insightPill}>
      <Text style={styles.insightLabel}>{label}</Text>
      <Text style={styles.insightVal}>{value}</Text>
    </View>
  );
}

function LeaderboardCard<T>({
  title,
  subtitle,
  badge,
  rows,
  pageSize,
  resetKey,
  emptyMessage,
  headerColumns,
  renderRow,
  containerStyle,
}: {
  title: string;
  subtitle?: string;
  badge: string;
  rows: T[];
  pageSize: number;
  resetKey: string;
  emptyMessage: string;
  headerColumns: React.ReactNode;
  renderRow: (row: T, rank: number, isLast: boolean) => React.ReactNode;
  containerStyle?: object;
}) {
  const [page, setPage] = useState(0);

  useEffect(() => {
    setPage(0);
  }, [resetKey]);

  const total = rows.length;
  const totalPages = Math.max(1, Math.ceil(total / pageSize));
  const safePage = Math.min(page, totalPages - 1);
  const start = safePage * pageSize;
  const end = Math.min(start + pageSize, total);
  const pagedRows = rows.slice(start, end);

  return (
    <Card style={[styles.compactCard, containerStyle]}>
      <SectionHeader
        title={title}
        subtitle={subtitle}
        right={<Badge label={badge} variant="neutral" />}
      />

      {total === 0 ? (
        <Text style={styles.empty}>{emptyMessage}</Text>
      ) : (
        <>
          {headerColumns}
          {pagedRows.map((row, idx) =>
            renderRow(row, start + idx + 1, idx === pagedRows.length - 1)
          )}
        </>
      )}

      {total > pageSize ? (
        <View style={styles.pager}>
          <Text style={styles.pageStatus}>
            Showing {start + 1}–{end} of {total}
          </Text>
          <View style={styles.pagerBtns}>
            <Button
              label={`« Prev ${pageSize}`}
              variant="outline"
              size="sm"
              disabled={safePage === 0}
              onPress={() => setPage((p) => Math.max(0, p - 1))}
            />
            <Button
              label={`Next ${pageSize} »`}
              variant="outline"
              size="sm"
              disabled={safePage >= totalPages - 1}
              onPress={() => setPage((p) => Math.min(totalPages - 1, p + 1))}
            />
          </View>
        </View>
      ) : null}
    </Card>
  );
}

const styles = StyleSheet.create({
  compactCard: {
    padding: spacing.md,
  },
  titleLine: {
    flexDirection: "row",
    alignItems: "center",
    gap: spacing.sm,
  },
  accentBar: {
    width: 4,
    height: 24,
    borderRadius: radii.pill,
  },
  pageTitle: {
    fontSize: 22,
    fontWeight: "800",
    color: colors.text,
    flexShrink: 1,
  },
  showingRow: {
    flexDirection: "row",
    alignItems: "center",
    flexWrap: "wrap",
    gap: spacing.xs,
    marginTop: 6,
    marginBottom: spacing.md,
  },
  showingText: {
    fontSize: 14,
    fontWeight: "500",
    color: colors.textMuted,
  },
  themedFilterPill: {
    paddingHorizontal: 10,
    paddingVertical: 4,
    borderRadius: radii.pill,
  },
  themedFilterPillText: {
    fontSize: 12,
    fontWeight: "700",
    color: colors.white,
  },
  filterGroup: {
    flexDirection: "row",
    flexWrap: "wrap",
    gap: spacing.xs,
    marginBottom: spacing.sm,
  },
  filterChip: {
    paddingHorizontal: spacing.md,
    paddingVertical: 7,
    borderRadius: radii.md,
    backgroundColor: colors.surfaceMuted,
  },
  filterText: {
    fontSize: 14,
    fontWeight: "700",
    color: colors.textSecondary,
  },
  filterTextActive: {
    color: colors.white,
  },
  selectRow: {
    flexDirection: "row",
    gap: spacing.sm,
  },
  selectBtn: {
    flex: 1,
    flexDirection: "row",
    alignItems: "center",
    justifyContent: "space-between",
    borderWidth: 1,
    borderColor: colors.borderStrong,
    borderRadius: radii.md,
    paddingHorizontal: spacing.md,
    paddingVertical: 8,
    backgroundColor: colors.surface,
  },
  selectBtnText: {
    fontSize: 14,
    fontWeight: "600",
    color: colors.textSecondary,
    flexShrink: 1,
  },
  caret: {
    fontSize: 12,
    color: colors.textMuted,
    marginLeft: 6,
  },
  kpiGrid: {
    flexDirection: "row",
    flexWrap: "wrap",
    gap: spacing.sm,
  },
  kpiBox: {
    backgroundColor: colors.surface,
    borderWidth: 1,
    borderColor: colors.border,
    borderRadius: radii.md,
    paddingVertical: 10,
    paddingHorizontal: spacing.sm,
    alignItems: "center",
    ...cardShadow,
  },
  kpiBoxMobile: {
    flexBasis: "47%",
    flexGrow: 1,
  },
  kpiBoxDesktop: {
    flexBasis: "23%",
    flexGrow: 1,
  },
  kpiLabel: {
    fontSize: 11,
    fontWeight: "700",
    color: colors.textMuted,
    letterSpacing: 0.4,
    textAlign: "center",
  },
  kpiVal: {
    fontSize: 22,
    fontWeight: "800",
    color: colors.text,
    marginTop: 2,
    fontVariant: ["tabular-nums"],
  },
  insightsWrap: {
    flexDirection: "row",
    flexWrap: "wrap",
    gap: spacing.sm,
  },
  insightPill: {
    flexGrow: 1,
    minWidth: 135,
    backgroundColor: colors.bg,
    borderWidth: 1,
    borderColor: colors.border,
    borderRadius: radii.md,
    paddingHorizontal: spacing.md,
    paddingVertical: 8,
    gap: 2,
  },
  insightLabel: {
    fontSize: 11,
    fontWeight: "700",
    color: colors.textMuted,
    textTransform: "uppercase",
    letterSpacing: 0.3,
  },
  insightVal: {
    fontSize: 15,
    fontWeight: "800",
    color: colors.text,
    fontVariant: ["tabular-nums"],
  },
  boardsGrid: {
    gap: spacing.lg,
  },
  boardsGridDesktop: {
    flexDirection: "row",
    flexWrap: "wrap",
    alignItems: "flex-start",
  },
  gridHalf: {
    flexBasis: "48%",
    flexGrow: 1,
  },
  gridFull: {
    flexBasis: "100%",
  },
  tableHeader: {
    flexDirection: "row",
    alignItems: "center",
    gap: 6,
    paddingVertical: 6,
    borderBottomWidth: 1,
    borderBottomColor: colors.border,
  },
  th: {
    fontSize: 11,
    fontWeight: "700",
    color: colors.textMuted,
    textTransform: "uppercase",
  },
  tr: {
    flexDirection: "row",
    alignItems: "center",
    gap: 6,
    paddingVertical: 9,
    borderBottomWidth: 1,
    borderBottomColor: colors.surfaceMuted,
  },
  trLast: {
    borderBottomWidth: 0,
    paddingBottom: 2,
  },
  colRank: {
    width: 24,
    textAlign: "center",
  },
  colSm: {
    width: 54,
    textAlign: "center",
  },
  colMd: {
    width: 64,
    textAlign: "center",
    alignItems: "center",
  },
  colVal: {
    width: 58,
    textAlign: "right",
  },
  colGrade: {
    width: 44,
    alignItems: "flex-start",
  },
  colBucket: {
    width: 82,
  },
  colTitleBadge: {
    width: 66,
    alignItems: "flex-end",
  },
  rankCell: {
    width: 24,
    fontSize: 13,
    fontWeight: "700",
    color: colors.textMuted,
    textAlign: "center",
    fontVariant: ["tabular-nums"],
  },
  playerLink: {
    fontSize: 14,
    fontWeight: "700",
    color: colors.linkBlue,
  },
  pairLinksWrap: {
    flexDirection: "row",
    flexWrap: "wrap",
    alignItems: "center",
  },
  ampText: {
    fontSize: 13,
    fontWeight: "500",
    color: colors.textMuted,
  },
  vsText: {
    fontSize: 13,
    fontWeight: "400",
    color: colors.textMuted,
  },
  rowSub: {
    fontSize: 12,
    fontWeight: "500",
    color: colors.textMuted,
    marginTop: 2,
  },
  inlineTitleText: {
    fontSize: 12,
    fontWeight: "700",
    color: colors.goldText,
  },
  badgesWrap: {
    flexDirection: "row",
    flexWrap: "wrap",
    gap: 4,
    marginTop: 4,
  },
  numMuted: {
    fontSize: 13,
    fontWeight: "500",
    color: colors.textMuted,
    fontVariant: ["tabular-nums"],
  },
  numBold: {
    fontSize: 15,
    fontWeight: "800",
    color: colors.text,
    fontVariant: ["tabular-nums"],
  },
  gradeChip: {
    paddingHorizontal: 9,
    paddingVertical: 3,
    borderRadius: radii.sm,
    minWidth: 30,
    alignItems: "center",
  },
  gradeChipText: {
    fontSize: 12,
    fontWeight: "800",
  },
  bucketCell: {
    fontSize: 13,
    fontWeight: "700",
    color: colors.text,
  },
  barTrackWrap: {
    flex: 1,
    paddingHorizontal: 4,
  },
  barTrack: {
    height: 10,
    backgroundColor: colors.surfaceMuted,
    borderRadius: radii.pill,
    overflow: "hidden",
    position: "relative",
  },
  barFill: {
    height: "100%",
    borderRadius: radii.pill,
  },
  barMidline: {
    position: "absolute",
    left: "50%",
    top: 0,
    bottom: 0,
    width: 1,
    backgroundColor: colors.borderStrong,
  },
  empty: {
    fontSize: 14,
    fontWeight: "500",
    color: colors.textMuted,
    textAlign: "center",
    paddingVertical: spacing.lg,
  },
  pager: {
    flexDirection: "row",
    flexWrap: "wrap",
    alignItems: "center",
    justifyContent: "space-between",
    gap: spacing.sm,
    marginTop: spacing.md,
    paddingTop: spacing.sm,
    borderTopWidth: 1,
    borderTopColor: colors.surfaceMuted,
  },
  pageStatus: {
    fontSize: 12,
    fontWeight: "500",
    color: colors.textMuted,
  },
  pagerBtns: {
    flexDirection: "row",
    gap: spacing.xs,
  },
  modalBackdrop: {
    flex: 1,
    backgroundColor: "rgba(15, 23, 42, 0.45)",
    justifyContent: "center",
    padding: spacing.lg,
  },
  modalSheet: {
    backgroundColor: colors.surface,
    borderRadius: radii.lg,
    maxHeight: "70%",
    width: "100%",
    maxWidth: 420,
    alignSelf: "center",
    overflow: "hidden",
    ...cardShadow,
  },
  modalHeader: {
    flexDirection: "row",
    alignItems: "center",
    justifyContent: "space-between",
    paddingHorizontal: spacing.lg,
    paddingVertical: spacing.md,
    borderBottomWidth: 1,
    borderBottomColor: colors.border,
  },
  modalTitle: {
    fontSize: 17,
    fontWeight: "700",
    color: colors.text,
  },
  modalClose: {
    fontSize: 15,
    fontWeight: "700",
    color: colors.linkBlue,
  },
  modalRow: {
    flexDirection: "row",
    alignItems: "center",
    justifyContent: "space-between",
    paddingHorizontal: spacing.lg,
    paddingVertical: 13,
    borderBottomWidth: 1,
    borderBottomColor: colors.surfaceMuted,
  },
  modalRowText: {
    fontSize: 15,
    fontWeight: "600",
    color: colors.text,
  },
  modalRowSub: {
    fontSize: 12,
    fontWeight: "500",
    color: colors.textMuted,
  },
});
