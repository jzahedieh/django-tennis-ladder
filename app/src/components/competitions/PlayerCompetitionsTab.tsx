import { useRouter } from "expo-router";
import React, { useEffect, useMemo, useState } from "react";
import { Pressable, StyleSheet, Text, View } from "react-native";

import type { PlayerCompetitionProfileOut } from "../../api/types";
import {
  type GroupedRatingRow,
  formatRatingCategoryLabel,
  groupBrooksideRatings,
  paginateItems,
} from "../../competitions/playerCompetitionProfile";
import {
  BROOKSIDE_THEME,
  getCompetitionTheme,
} from "../../theme/competitionThemes";
import { cardShadow, colors, radii, spacing } from "../../theme/tokens";
import { Badge, Button, Card, EmptyState, SectionHeader } from "../ui";

const HONOURS_PAGE_SIZE = 10;
const HISTORY_PAGE_SIZE = 10;
const RATINGS_PAGE_SIZE = 8;
const PARTNERSHIPS_PAGE_SIZE = 10;

function PaginationBar({
  start,
  end,
  total,
  page,
  totalPages,
  onPageChange,
}: {
  start: number;
  end: number;
  total: number;
  page: number;
  totalPages: number;
  onPageChange: (nextPage: number) => void;
}) {
  return (
    <View style={styles.pager}>
      <Text style={styles.pageStatus}>
        Showing {start + 1}–{end} of {total}
      </Text>
      <View style={styles.pagerBtns}>
        <Button
          label="« Prev"
          variant="outline"
          size="sm"
          disabled={page === 0}
          onPress={() => onPageChange(Math.max(0, page - 1))}
        />
        <Button
          label="Next »"
          variant="outline"
          size="sm"
          disabled={page >= totalPages - 1}
          onPress={() => onPageChange(Math.min(totalPages - 1, page + 1))}
        />
      </View>
    </View>
  );
}

export function PlayerCompetitionsTab({
  data,
}: {
  data: PlayerCompetitionProfileOut;
}) {
  const router = useRouter();
  const {
    player,
    stats,
    titles,
    finals,
    ratings_history,
    doubles_partnerships,
    tournament_history,
  } = data;

  const [honoursPage, setHonoursPage] = useState(0);
  const [historyPage, setHistoryPage] = useState(0);
  const [singlesRatingsPage, setSinglesRatingsPage] = useState(0);
  const [mixedRatingsPage, setMixedRatingsPage] = useState(0);
  const [partnershipsPage, setPartnershipsPage] = useState(0);

  useEffect(() => {
    setHonoursPage(0);
    setHistoryPage(0);
    setSinglesRatingsPage(0);
    setMixedRatingsPage(0);
    setPartnershipsPage(0);
  }, [player.id]);

  const groupedRatings = useMemo(
    () => groupBrooksideRatings(ratings_history),
    [ratings_history]
  );

  const honoursSlice = paginateItems(finals, honoursPage, HONOURS_PAGE_SIZE);
  const historySlice = paginateItems(
    tournament_history,
    historyPage,
    HISTORY_PAGE_SIZE
  );
  const singlesRatingsSlice = paginateItems(
    groupedRatings.singles,
    singlesRatingsPage,
    RATINGS_PAGE_SIZE
  );
  const mixedRatingsSlice = paginateItems(
    groupedRatings.mixed,
    mixedRatingsPage,
    RATINGS_PAGE_SIZE
  );
  const partnershipsSlice = paginateItems(
    doubles_partnerships,
    partnershipsPage,
    PARTNERSHIPS_PAGE_SIZE
  );

  const runnersUpCount = Math.max(0, stats.finals - stats.titles);

  const renderRatingRow = (r: GroupedRatingRow, idx: number, length: number) => (
    <View
      key={r.key}
      style={[styles.listRow, idx === length - 1 && styles.listRowLast]}
    >
      <View style={{ flex: 1 }}>
        <Text style={styles.rowTitle}>
          {r.yearLabel} · {formatRatingCategoryLabel(r.category)}
        </Text>
        {r.partner ? (
          <Pressable
            onPress={() =>
              router.push(
                `/player/${r.partner!.slug || r.partner!.id}?tab=competitions` as never
              )
            }
          >
            <Text style={styles.partnerLink}>with {r.partner.display_name}</Text>
          </Pressable>
        ) : null}
      </View>
      <View
        style={[
          styles.gradeBadge,
          r.grade === "TBC"
            ? styles.gradeBadgeTbc
            : { backgroundColor: BROOKSIDE_THEME.accentSoft },
        ]}
      >
        <Text
          style={[
            styles.gradeText,
            r.grade === "TBC"
              ? styles.gradeTextTbc
              : { color: BROOKSIDE_THEME.badgeText },
          ]}
        >
          {r.grade}
        </Text>
      </View>
    </View>
  );

  return (
    <View style={styles.container}>
      {/* KPI Strip */}
      <View style={styles.kpiRow}>
        <View style={styles.kpiBox}>
          <Text style={styles.kpiLabel}>DRAWS</Text>
          <Text style={styles.kpiValue}>{stats.draws_entered}</Text>
        </View>
        <View style={styles.kpiBox}>
          <Text style={styles.kpiLabel}>W – L</Text>
          <Text style={styles.kpiValue}>
            {stats.wins}–{stats.losses}
          </Text>
        </View>
        <View style={styles.kpiBox}>
          <Text style={styles.kpiLabel}>TITLES</Text>
          <Text style={styles.kpiValue}>{stats.titles}</Text>
        </View>
        <View style={styles.kpiBox}>
          <Text style={styles.kpiLabel}>FINALS</Text>
          <Text style={styles.kpiValue}>{stats.finals}</Text>
          {runnersUpCount > 0 ? (
            <Text style={styles.kpiSub}>{runnersUpCount} R/U</Text>
          ) : null}
        </View>
      </View>

      {/* 1. Honours (Titles & Finals) */}
      {finals.length > 0 ? (
        <Card style={styles.sectionCard}>
          <SectionHeader
            title="Honours"
            subtitle={`${titles.length} title${titles.length === 1 ? "" : "s"} · ${finals.length} final${finals.length === 1 ? "" : "s"}`}
          />
          {honoursSlice.items.map((h, idx) => (
            <Pressable
              key={`${h.competition_slug}-${h.year}-${h.draw_slug}-${idx}`}
              onPress={() =>
                router.push(
                  `/competitions/${h.competition_slug}/${h.year}/${h.draw_slug}` as never
                )
              }
              style={[
                styles.listRow,
                idx === honoursSlice.items.length - 1 && styles.listRowLast,
              ]}
            >
              <View style={{ flex: 1 }}>
                <Text style={styles.rowTitle}>
                  {h.result === "champion" ? "🏆" : "🥈"} {h.year}{" "}
                  {h.competition_name} · {h.draw_name}
                </Text>
                {h.partner ? (
                  <Pressable
                    onPress={() =>
                      router.push(
                        `/player/${h.partner!.slug || h.partner!.id}?tab=competitions` as never
                      )
                    }
                  >
                    <Text style={styles.partnerLink}>
                      Partner: {h.partner.display_name}
                    </Text>
                  </Pressable>
                ) : null}
              </View>
              <Badge
                label={h.result === "champion" ? "Champion" : "Runner-Up"}
                variant={h.result === "champion" ? "amber" : "neutral"}
              />
            </Pressable>
          ))}
          {honoursSlice.hasPagination ? (
            <PaginationBar
              start={honoursSlice.start}
              end={honoursSlice.end}
              total={honoursSlice.total}
              page={honoursSlice.page}
              totalPages={honoursSlice.totalPages}
              onPageChange={setHonoursPage}
            />
          ) : null}
        </Card>
      ) : null}

      {/* 2. Tournament History */}
      {tournament_history.length > 0 ? (
        <Card style={styles.sectionCard}>
          <SectionHeader
            title="Tournament History"
            subtitle={`${tournament_history.length} draw${tournament_history.length === 1 ? "" : "s"}`}
          />
          {historySlice.items.map((item, idx) => {
            const compTheme = getCompetitionTheme(item.competition_slug);
            return (
              <Pressable
                key={`${item.draw_id}-${idx}`}
                onPress={() =>
                  router.push(
                    `/competitions/${item.competition_slug}/${item.year}/${item.draw_slug}` as never
                  )
                }
                style={[
                  styles.listRow,
                  idx === historySlice.items.length - 1 && styles.listRowLast,
                ]}
              >
                <View style={{ flex: 1, gap: 2 }}>
                  <View style={styles.histTitleLine}>
                    <View
                      style={[
                        styles.compDot,
                        { backgroundColor: compTheme.accent },
                      ]}
                    />
                    <Text style={styles.rowTitle}>
                      {item.year} {item.competition_name} · {item.draw_name}
                    </Text>
                  </View>
                  <Text style={styles.rowSub}>
                    {[
                      item.effective_grade
                        ? `Grade ${item.effective_grade}`
                        : null,
                      item.partner ? `with ${item.partner.display_name}` : null,
                      `${item.wins}W–${item.losses}L`,
                    ]
                      .filter(Boolean)
                      .join(" · ")}
                  </Text>
                </View>

                {item.is_champion ? (
                  <Badge label="🏆 Champion" variant="amber" />
                ) : item.is_runner_up ? (
                  <Badge label="🥈 Runner-Up" variant="neutral" />
                ) : item.best_round ? (
                  <Badge label={item.best_round} variant="blue" />
                ) : null}
              </Pressable>
            );
          })}
          {historySlice.hasPagination ? (
            <PaginationBar
              start={historySlice.start}
              end={historySlice.end}
              total={historySlice.total}
              page={historySlice.page}
              totalPages={historySlice.totalPages}
              onPageChange={setHistoryPage}
            />
          ) : null}
        </Card>
      ) : (
        <EmptyState
          title="No Tournament Matches Yet"
          message="No completed tournament draws are recorded for this player."
        />
      )}

      {/* 3. Brookside Rating History (Singles first, Mixed after) */}
      {ratings_history.length > 0 ? (
        <Card style={styles.sectionCard}>
          <SectionHeader
            title="Brookside Rating History"
            subtitle={`${ratings_history.length} edition rating${ratings_history.length === 1 ? "" : "s"}`}
          />

          {groupedRatings.singles.length > 0 ? (
            <View>
              <Text style={styles.subsectionLabel}>SINGLES RATINGS</Text>
              {singlesRatingsSlice.items.map((r, idx) =>
                renderRatingRow(r, idx, singlesRatingsSlice.items.length)
              )}
              {singlesRatingsSlice.hasPagination ? (
                <PaginationBar
                  start={singlesRatingsSlice.start}
                  end={singlesRatingsSlice.end}
                  total={singlesRatingsSlice.total}
                  page={singlesRatingsSlice.page}
                  totalPages={singlesRatingsSlice.totalPages}
                  onPageChange={setSinglesRatingsPage}
                />
              ) : null}
            </View>
          ) : null}

          {groupedRatings.mixed.length > 0 ? (
            <View
              style={
                groupedRatings.singles.length > 0
                  ? styles.subsectionDivider
                  : undefined
              }
            >
              <Text style={styles.subsectionLabel}>MIXED RATINGS</Text>
              {mixedRatingsSlice.items.map((r, idx) =>
                renderRatingRow(r, idx, mixedRatingsSlice.items.length)
              )}
              {mixedRatingsSlice.hasPagination ? (
                <PaginationBar
                  start={mixedRatingsSlice.start}
                  end={mixedRatingsSlice.end}
                  total={mixedRatingsSlice.total}
                  page={mixedRatingsSlice.page}
                  totalPages={mixedRatingsSlice.totalPages}
                  onPageChange={setMixedRatingsPage}
                />
              ) : null}
            </View>
          ) : null}
        </Card>
      ) : null}

      {/* 4. Doubles Partnerships */}
      {doubles_partnerships.length > 0 ? (
        <Card style={styles.sectionCard}>
          <SectionHeader
            title="Doubles Partnerships"
            subtitle={`${doubles_partnerships.length} partner${doubles_partnerships.length === 1 ? "" : "s"}`}
          />
          {partnershipsSlice.items.map((p, idx) => (
            <View
              key={p.pair_key}
              style={[
                styles.listRow,
                idx === partnershipsSlice.items.length - 1 &&
                  styles.listRowLast,
              ]}
            >
              <Pressable
                onPress={() =>
                  router.push(
                    `/player/${p.partner.slug || p.partner.id}?tab=competitions` as never
                  )
                }
                style={{ flex: 1 }}
              >
                <Text style={styles.partnerLinkLarge}>
                  {p.partner.display_name}
                </Text>
                <Text style={styles.rowSub}>
                  {p.draws_together} draw{p.draws_together === 1 ? "" : "s"}{" "}
                  together · {p.wins}W–{p.losses}L
                </Text>
              </Pressable>
              {p.titles > 0 ? (
                <Badge label={`🏆 ${p.titles}`} variant="amber" />
              ) : p.finals > 0 ? (
                <Badge label={`${p.finals} Final`} variant="blue" />
              ) : null}
            </View>
          ))}
          {partnershipsSlice.hasPagination ? (
            <PaginationBar
              start={partnershipsSlice.start}
              end={partnershipsSlice.end}
              total={partnershipsSlice.total}
              page={partnershipsSlice.page}
              totalPages={partnershipsSlice.totalPages}
              onPageChange={setPartnershipsPage}
            />
          ) : null}
        </Card>
      ) : null}
    </View>
  );
}

const styles = StyleSheet.create({
  container: {
    gap: spacing.lg,
  },
  kpiRow: {
    flexDirection: "row",
    gap: spacing.sm,
  },
  kpiBox: {
    flex: 1,
    backgroundColor: colors.surface,
    borderWidth: 1,
    borderColor: colors.border,
    borderRadius: radii.md,
    paddingVertical: 10,
    paddingHorizontal: 6,
    alignItems: "center",
    ...cardShadow,
  },
  kpiLabel: {
    fontSize: 10,
    fontWeight: "700",
    color: colors.textMuted,
    letterSpacing: 0.4,
  },
  kpiValue: {
    fontSize: 19,
    fontWeight: "800",
    color: colors.text,
    marginTop: 2,
    fontVariant: ["tabular-nums"],
  },
  kpiSub: {
    fontSize: 11,
    fontWeight: "600",
    color: colors.textMuted,
  },
  sectionCard: {
    padding: spacing.md,
  },
  subsectionLabel: {
    fontSize: 11,
    fontWeight: "700",
    letterSpacing: 0.6,
    color: colors.textMuted,
    marginBottom: spacing.xs,
  },
  subsectionDivider: {
    marginTop: spacing.md,
    paddingTop: spacing.md,
    borderTopWidth: 1,
    borderTopColor: colors.border,
  },
  listRow: {
    flexDirection: "row",
    alignItems: "center",
    justifyContent: "space-between",
    gap: spacing.sm,
    paddingVertical: 10,
    borderBottomWidth: 1,
    borderBottomColor: colors.surfaceMuted,
  },
  listRowLast: {
    borderBottomWidth: 0,
    paddingBottom: 2,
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
    fontVariant: ["tabular-nums"],
  },
  pagerBtns: {
    flexDirection: "row",
    gap: spacing.xs,
  },
  histTitleLine: {
    flexDirection: "row",
    alignItems: "center",
    gap: 6,
  },
  compDot: {
    width: 8,
    height: 8,
    borderRadius: radii.pill,
  },
  rowTitle: {
    fontSize: 14,
    fontWeight: "700",
    color: colors.text,
    flexShrink: 1,
  },
  rowSub: {
    fontSize: 12,
    fontWeight: "500",
    color: colors.textMuted,
    marginTop: 2,
  },
  partnerLink: {
    fontSize: 13,
    fontWeight: "600",
    color: colors.linkBlue,
    marginTop: 2,
  },
  partnerLinkLarge: {
    fontSize: 15,
    fontWeight: "700",
    color: colors.linkBlue,
  },
  gradeBadge: {
    paddingHorizontal: 9,
    paddingVertical: 3,
    borderRadius: radii.sm,
    minWidth: 32,
    alignItems: "center",
  },
  gradeBadgeTbc: {
    backgroundColor: colors.incompleteBg,
  },
  gradeText: {
    fontSize: 12,
    fontWeight: "800",
  },
  gradeTextTbc: {
    color: colors.incompleteText,
  },
});
