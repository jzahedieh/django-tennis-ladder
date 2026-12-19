import { Ionicons } from "@expo/vector-icons";
import { useScreenQuery } from "../../src/hooks/useScreenQuery";
import { useLocalSearchParams, useRouter } from "expo-router";
import React from "react";
import { Pressable, StyleSheet, Text, View } from "react-native";

import { apiClient, extractApiError } from "../../src/api/client";
import { useAuth } from "../../src/auth/AuthContext";
import {
  Badge,
  Button,
  Card,
  EmptyState,
  ErrorState,
  LoadingState,
  PageScroll,
  SectionHeader,
} from "../../src/components/ui";
import {
  BROOKSIDE_THEME,
  getCompetitionTheme,
  getSafeInitials,
} from "../../src/theme/competitionThemes";
import { cardShadow, colors, radii, spacing } from "../../src/theme/tokens";

function paramStr(v: string | string[] | undefined): string {
  const s = Array.isArray(v) ? v[0] : v;
  return (s || "").trim();
}

export default function CompetitorProfileScreen() {
  const router = useRouter();
  const { user } = useAuth();
  const params = useLocalSearchParams<{ id: string }>();
  const competitorKey = paramStr(params.id);

  const { data, isLoading, error, refetch } = useScreenQuery({
    queryKey: ["competitor-profile", competitorKey, user?.id ?? "anon"],
    enabled: Boolean(competitorKey),
    queryFn: async () => {
      const { data, error } = await apiClient.GET(
        "/v1/competitions/competitors/{competitor_id}/",
        {
          params: { path: { competitor_id: competitorKey } },
        }
      );
      if (error || !data) {
        throw new Error(extractApiError(error, "Competitor not found."));
      }
      return data;
    },
  });

  if (isLoading) {
    return (
      <PageScroll>
        <LoadingState label="Loading competitor profile..." />
      </PageScroll>
    );
  }

  if (error || !data) {
    return (
      <PageScroll>
        <ErrorState
          message={(error as Error)?.message || "Could not load competitor."}
          onRetry={() => void refetch()}
        />
      </PageScroll>
    );
  }

  const {
    competitor,
    stats,
    titles,
    finals,
    ratings_history,
    doubles_partnerships,
    tournament_history,
  } = data;

  const initials = getSafeInitials(
    competitor.display_name,
    competitor.is_anonymized
  );
  const runnersUpCount = Math.max(0, stats.finals - stats.titles);

  return (
    <PageScroll>
      {/* Header Card */}
      <Card style={styles.headerCard}>
        <View style={styles.headerTopRow}>
          <View
            style={[
              styles.avatar,
              competitor.is_anonymized && styles.avatarMuted,
            ]}
          >
            {competitor.is_anonymized ? (
              <Ionicons
                name="person-outline"
                size={24}
                color={colors.textMuted}
              />
            ) : (
              <Text style={styles.avatarText}>{initials}</Text>
            )}
          </View>

          <View style={styles.headerMetaCol}>
            <View style={styles.nameLine}>
              <Text style={styles.playerName}>{competitor.display_name}</Text>
              {competitor.is_anonymized ? (
                <Badge label="Anonymized" variant="neutral" />
              ) : null}
            </View>
            <Text style={styles.subLine}>
              {stats.draws_entered} draw{stats.draws_entered === 1 ? "" : "s"} ·{" "}
              {stats.matches_played} match
              {stats.matches_played === 1 ? "" : "es"}
              {titles.length > 0
                ? ` · 🏆 ${titles.length} title${titles.length === 1 ? "" : "s"}`
                : ""}
            </Text>
          </View>
        </View>

        {competitor.ladder_player_id !== null &&
        competitor.ladder_player_id !== undefined ? (
          <Button
            label="View Singles Ladder Profile →"
            variant="secondary"
            size="sm"
            onPress={() =>
              router.push(`/player/${competitor.ladder_player_slug || competitor.ladder_player_id!}` as never)
            }
            style={{ alignSelf: "flex-start" }}
          />
        ) : null}
      </Card>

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

      {/* Honours (Titles & Finals) */}
      {finals.length > 0 ? (
        <Card style={styles.sectionCard}>
          <SectionHeader
            title="Honours"
            subtitle={`${titles.length} title${titles.length === 1 ? "" : "s"} · ${finals.length} final${finals.length === 1 ? "" : "s"}`}
          />
          {finals.map((h, idx) => (
            <Pressable
              key={`${h.competition_slug}-${h.year}-${h.draw_slug}-${idx}`}
              onPress={() =>
                router.push(
                  `/competitions/${h.competition_slug}/${h.year}/${h.draw_slug}` as never
                )
              }
              style={[
                styles.listRow,
                idx === finals.length - 1 && styles.listRowLast,
              ]}
            >
              <View style={{ flex: 1 }}>
                <Text style={styles.rowTitle}>
                  {h.result === "champion" ? "🏆" : "🥈"} {h.year}{" "}
                  {h.competition_name} · {h.draw_name}
                </Text>
                {h.partner ? (
                  <Text style={styles.rowSub}>
                    Partner: {h.partner.display_name}
                  </Text>
                ) : null}
              </View>
              <Badge
                label={h.result === "champion" ? "Champion" : "Runner-Up"}
                variant={h.result === "champion" ? "amber" : "neutral"}
              />
            </Pressable>
          ))}
        </Card>
      ) : null}

      {/* Brookside Ratings History */}
      {ratings_history.length > 0 ? (
        <Card style={styles.sectionCard}>
          <SectionHeader title="Brookside Rating History" />
          {ratings_history.map((r, idx) => (
            <View
              key={`${r.year}-${r.category}-${r.partner?.id ?? "s"}-${idx}`}
              style={[
                styles.listRow,
                idx === ratings_history.length - 1 && styles.listRowLast,
              ]}
            >
              <View style={{ flex: 1 }}>
                <Text style={styles.rowTitle}>
                  {r.year} ·{" "}
                  {r.category.charAt(0).toUpperCase() + r.category.slice(1)}
                </Text>
                {r.partner ? (
                  <Pressable
                    onPress={() =>
                      router.push(`/competitor/${r.partner!.slug || r.partner!.id}` as never)
                    }
                  >
                    <Text style={styles.partnerLink}>
                      with {r.partner.display_name}
                    </Text>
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
          ))}
        </Card>
      ) : null}

      {/* Doubles Partnerships */}
      {doubles_partnerships.length > 0 ? (
        <Card style={styles.sectionCard}>
          <SectionHeader title="Doubles Partnerships" />
          {doubles_partnerships.map((p, idx) => (
            <View
              key={p.pair_key}
              style={[
                styles.listRow,
                idx === doubles_partnerships.length - 1 && styles.listRowLast,
              ]}
            >
              <Pressable
                onPress={() =>
                  router.push(`/competitor/${p.partner.slug || p.partner.id}` as never)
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
        </Card>
      ) : null}

      {/* Tournament History */}
      {tournament_history.length > 0 ? (
        <Card style={styles.sectionCard}>
          <SectionHeader
            title="Tournament History"
            subtitle={`${tournament_history.length} draw${tournament_history.length === 1 ? "" : "s"}`}
          />
          {tournament_history.map((item, idx) => {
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
                  idx === tournament_history.length - 1 && styles.listRowLast,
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
        </Card>
      ) : (
        <EmptyState
          title="No Tournament Matches Yet"
          message="No completed tournament draws are recorded for this competitor."
        />
      )}
    </PageScroll>
  );
}

const styles = StyleSheet.create({
  headerCard: {
    gap: spacing.md,
    padding: spacing.md,
  },
  headerTopRow: {
    flexDirection: "row",
    alignItems: "center",
    gap: spacing.md,
  },
  avatar: {
    width: 54,
    height: 54,
    borderRadius: radii.pill,
    backgroundColor: colors.navy,
    alignItems: "center",
    justifyContent: "center",
    flexShrink: 0,
  },
  avatarMuted: {
    backgroundColor: colors.surfaceMuted,
    borderWidth: 1,
    borderColor: colors.borderStrong,
  },
  avatarText: {
    fontSize: 19,
    fontWeight: "800",
    color: colors.white,
  },
  headerMetaCol: {
    flex: 1,
    minWidth: 0,
    gap: 3,
  },
  nameLine: {
    flexDirection: "row",
    alignItems: "center",
    flexWrap: "wrap",
    gap: spacing.sm,
  },
  playerName: {
    fontSize: 22,
    fontWeight: "800",
    color: colors.text,
  },
  subLine: {
    fontSize: 13,
    fontWeight: "500",
    color: colors.textMuted,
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
