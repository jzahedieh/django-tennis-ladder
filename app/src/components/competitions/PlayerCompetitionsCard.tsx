import { useScreenQuery } from "../../hooks/useScreenQuery";
import { useRouter } from "expo-router";
import React from "react";
import { Pressable, StyleSheet, Text, View } from "react-native";

import { apiClient } from "../../api/client";
import { useAuth } from "../../auth/AuthContext";
import { BROOKSIDE_THEME } from "../../theme/competitionThemes";
import { colors, radii, spacing } from "../../theme/tokens";
import { Badge, Card, SectionHeader } from "../ui";

export function PlayerCompetitionsCard({ playerId }: { playerId: number }) {
  const router = useRouter();
  const { user } = useAuth();

  const { data } = useScreenQuery({
    queryKey: ["competitor-by-ladder-player", playerId, user?.id ?? "anon"],
    enabled: playerId > 0,
    retry: false,
    queryFn: async () => {
      const { data, response } = await apiClient.GET(
        "/v1/competitions/by-ladder-player/{player_id}/",
        {
          params: { path: { player_id: playerId } },
        }
      );
      if (response.status === 404 || !data) {
        return null;
      }
      return data;
    },
  });

  if (!data) return null;

  const { competitor, stats, ratings_history, doubles_partnerships } = data;
  if (
    stats.draws_entered === 0 &&
    ratings_history.length === 0 &&
    stats.titles === 0
  ) {
    return null;
  }

  const recentRatings = ratings_history.slice(0, 4);
  const topPartners = doubles_partnerships.slice(0, 3);

  return (
    <Card style={styles.card}>
      <SectionHeader
        title="Club Competitions"
        subtitle="Summer Championships & Brookside"
        right={
          <Pressable
            onPress={() => router.push(`/competitor/${competitor.slug || competitor.id}` as never)}
          >
            <Text style={styles.fullProfileLink}>Full Profile →</Text>
          </Pressable>
        }
      />

      {/* Compact Stats Strip */}
      <View style={styles.badgesRow}>
        {stats.titles > 0 ? (
          <Badge
            label={`🏆 ${stats.titles} Title${stats.titles === 1 ? "" : "s"}`}
            variant="amber"
          />
        ) : null}
        {stats.finals > 0 ? (
          <Badge
            label={`${stats.finals} Final${stats.finals === 1 ? "" : "s"}`}
            variant="blue"
          />
        ) : null}
        <Badge
          label={`${stats.wins}W – ${stats.losses}L`}
          variant={stats.wins > stats.losses ? "green" : "neutral"}
        />
        <Badge
          label={`${stats.draws_entered} Draw${stats.draws_entered === 1 ? "" : "s"}`}
        />
      </View>

      {/* Brookside Ratings Pills */}
      {recentRatings.length > 0 ? (
        <View style={styles.block}>
          <Text style={styles.blockLabel}>Brookside Ratings</Text>
          <View style={styles.ratingsWrap}>
            {recentRatings.map((r, idx) => (
              <View
                key={`${r.year}-${r.category}-${r.partner?.id ?? "s"}-${idx}`}
                style={styles.ratingChip}
              >
                <Text style={styles.ratingChipText}>
                  {r.year}{" "}
                  {r.category.charAt(0).toUpperCase() + r.category.slice(1)}:{" "}
                  <Text style={styles.ratingGrade}>{r.grade}</Text>
                </Text>
              </View>
            ))}
          </View>
        </View>
      ) : null}

      {/* Doubles Partners */}
      {topPartners.length > 0 ? (
        <View style={styles.block}>
          <Text style={styles.blockLabel}>Doubles Partners</Text>
          <View style={styles.partnersList}>
            {topPartners.map((p) => (
              <View key={p.pair_key} style={styles.partnerRow}>
                <Pressable
                  onPress={() =>
                    router.push(`/competitor/${p.partner.slug || p.partner.id}` as never)
                  }
                  style={{ flex: 1 }}
                >
                  <Text style={styles.partnerName} numberOfLines={1}>
                    {p.partner.display_name}
                  </Text>
                </Pressable>
                <Text style={styles.partnerMeta}>
                  {p.wins}W–{p.losses}L · {p.draws_together} draw
                  {p.draws_together === 1 ? "" : "s"}
                  {p.titles > 0 ? ` · 🏆 ${p.titles}` : ""}
                </Text>
              </View>
            ))}
          </View>
        </View>
      ) : null}
    </Card>
  );
}

const styles = StyleSheet.create({
  card: {
    padding: spacing.md,
    gap: spacing.md,
    borderLeftWidth: 4,
    borderLeftColor: BROOKSIDE_THEME.accent,
  },
  fullProfileLink: {
    fontSize: 14,
    fontWeight: "700",
    color: colors.linkBlue,
  },
  badgesRow: {
    flexDirection: "row",
    flexWrap: "wrap",
    gap: spacing.xs,
  },
  block: {
    gap: 6,
    borderTopWidth: 1,
    borderTopColor: colors.surfaceMuted,
    paddingTop: spacing.sm,
  },
  blockLabel: {
    fontSize: 12,
    fontWeight: "700",
    color: colors.textMuted,
    textTransform: "uppercase",
    letterSpacing: 0.4,
  },
  ratingsWrap: {
    flexDirection: "row",
    flexWrap: "wrap",
    gap: 6,
  },
  ratingChip: {
    backgroundColor: BROOKSIDE_THEME.accentSoft,
    borderRadius: radii.sm,
    paddingHorizontal: 9,
    paddingVertical: 4,
  },
  ratingChipText: {
    fontSize: 12,
    fontWeight: "600",
    color: colors.textSecondary,
  },
  ratingGrade: {
    fontWeight: "800",
    color: BROOKSIDE_THEME.badgeText,
  },
  partnersList: {
    gap: 6,
  },
  partnerRow: {
    flexDirection: "row",
    alignItems: "center",
    justifyContent: "space-between",
    gap: spacing.sm,
  },
  partnerName: {
    fontSize: 14,
    fontWeight: "700",
    color: colors.linkBlue,
  },
  partnerMeta: {
    fontSize: 12,
    fontWeight: "600",
    color: colors.textMuted,
    fontVariant: ["tabular-nums"],
  },
});
