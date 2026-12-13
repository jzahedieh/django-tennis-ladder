import React, { useEffect, useMemo, useState } from "react";
import { Pressable, ScrollView, StyleSheet, Text, View } from "react-native";

import type { DrawEntrantOut, MatchOut, RoundOut } from "../../api/types";
import {
  type CompetitionTheme,
  formatOutcomePill,
  formatSetScores,
  formatShortDeadline,
} from "../../theme/competitionThemes";
import { cardShadow, colors, radii, spacing } from "../../theme/tokens";
import { Badge } from "../ui";

function shortRoundLabel(name: string, roundNumber: number): string {
  const low = name.toLowerCase();
  if (low.includes("quarter")) return "QF";
  if (low.includes("semi")) return "SF";
  if (low === "final" || low.includes("final")) return "Final";
  if (low.includes("round of 16") || low.includes("last 16")) return "R16";
  if (low.includes("round of 32") || low.includes("last 32")) return "R32";
  return `R${roundNumber}`;
}

export function DrawRoundsList({
  rounds,
  matches,
  entrantsById,
  theme,
  hasHandicap,
  currentLadderPlayerId,
  onSelectMatch,
}: {
  rounds: RoundOut[];
  matches: MatchOut[];
  entrantsById: ReadonlyMap<number, DrawEntrantOut>;
  theme: CompetitionTheme;
  hasHandicap: boolean;
  currentLadderPlayerId?: number | null;
  onSelectMatch: (match: MatchOut) => void;
}) {
  const sortedRounds = useMemo(
    () => [...rounds].sort((a, b) => a.round_number - b.round_number),
    [rounds]
  );

  const [selectedRound, setSelectedRound] = useState<number | "all">("all");
  const roundsKey = useMemo(
    () => rounds.map((r) => r.id).join(","),
    [rounds]
  );

  useEffect(() => {
    setSelectedRound("all");
  }, [roundsKey]);

  const entrantInvolvesUser = (entrant: DrawEntrantOut | undefined): boolean => {
    if (!entrant || !currentLadderPlayerId) return false;
    return entrant.members.some((m) => m.ladder_player_id === currentLadderPlayerId);
  };

  const visibleRounds = useMemo(() => {
    if (selectedRound === "all") return sortedRounds;
    return sortedRounds.filter((r) => r.round_number === selectedRound);
  }, [sortedRounds, selectedRound]);

  const matchesByRound = useMemo(() => {
    const map = new Map<number, MatchOut[]>();
    for (const m of matches) {
      const list = map.get(m.round_number);
      if (list) list.push(m);
      else map.set(m.round_number, [m]);
    }
    for (const list of map.values()) {
      list.sort((a, b) => a.position_in_round - b.position_in_round || a.id - b.id);
    }
    return map;
  }, [matches]);

  return (
    <View style={styles.wrap}>
      {/* Horizontal Round Selector Strip */}
      <ScrollView
        horizontal
        showsHorizontalScrollIndicator={false}
        contentContainerStyle={styles.stripContent}
      >
        <Pressable
          onPress={() => setSelectedRound("all")}
          style={[
            styles.roundChip,
            selectedRound === "all" && {
              backgroundColor: theme.primary,
              borderColor: theme.primary,
            },
          ]}
        >
          <Text
            style={[
              styles.roundChipTitle,
              selectedRound === "all" && styles.roundChipTitleActive,
            ]}
          >
            All Rounds
          </Text>
          <Text
            style={[
              styles.roundChipSub,
              selectedRound === "all" && styles.roundChipSubActive,
            ]}
          >
            {matches.length} matches
          </Text>
        </Pressable>

        {sortedRounds.map((r) => {
          const active = selectedRound === r.round_number;
          const deadline = formatShortDeadline(r.deadline_date);
          return (
            <Pressable
              key={r.id}
              onPress={() => setSelectedRound(r.round_number)}
              style={[
                styles.roundChip,
                active && {
                  backgroundColor: theme.primary,
                  borderColor: theme.primary,
                },
              ]}
            >
              <Text
                style={[
                  styles.roundChipTitle,
                  active && styles.roundChipTitleActive,
                ]}
              >
                {shortRoundLabel(r.name, r.round_number)}
              </Text>
              <Text
                style={[
                  styles.roundChipSub,
                  active && styles.roundChipSubActive,
                ]}
              >
                {deadline ? `by ${deadline}` : r.name}
              </Text>
            </Pressable>
          );
        })}
      </ScrollView>

      {/* Round Sections */}
      {visibleRounds.map((rnd) => {
        const roundMatches = matchesByRound.get(rnd.round_number) ?? [];
        const deadline = formatShortDeadline(rnd.deadline_date);

        return (
          <View key={rnd.id} style={styles.roundSection}>
            <View style={styles.roundHeader}>
              <Text style={styles.roundHeading}>{rnd.name}</Text>
              {deadline ? (
                <Text style={styles.roundDeadline}>Play by {deadline}</Text>
              ) : null}
            </View>

            {roundMatches.length === 0 ? (
              <Text style={styles.emptyRoundText}>No matches scheduled in this round.</Text>
            ) : (
              roundMatches.map((m) => {
                const entA = m.entrant_a_id ? entrantsById.get(m.entrant_a_id) : undefined;
                const entB = m.entrant_b_id ? entrantsById.get(m.entrant_b_id) : undefined;
                const aWon = Boolean(m.winner_id && m.entrant_a_id === m.winner_id);
                const bWon = Boolean(m.winner_id && m.entrant_b_id === m.winner_id);
                const involvesMe =
                  entrantInvolvesUser(entA) || entrantInvolvesUser(entB);
                const scoreText = formatSetScores(m.sets) || m.raw_score || "";
                const outcomePill = formatOutcomePill(m.outcome_type);

                return (
                  <Pressable
                    key={m.id}
                    onPress={() => onSelectMatch(m)}
                    style={({ pressed }) => [
                      styles.matchCard,
                      involvesMe && {
                        borderColor: theme.accent,
                        borderWidth: 1.5,
                      },
                      pressed && styles.pressed,
                    ]}
                  >
                    {[
                      { side: "a", ent: entA, isWin: aWon },
                      { side: "b", ent: entB, isWin: bWon },
                    ].map(({ side, ent, isWin }) => (
                      <View key={side} style={styles.entrantRow}>
                        <View style={styles.entrantLeft}>
                          {ent?.seed ? (
                            <View style={styles.seedPill}>
                              <Text style={styles.seedText}>[{ent.seed}]</Text>
                            </View>
                          ) : null}
                          <Text
                            style={[
                              styles.entrantName,
                              isWin && styles.entrantNameWin,
                              !ent && styles.entrantTbd,
                            ]}
                            numberOfLines={1}
                          >
                            {ent ? ent.display_label : "TBD"}
                          </Text>
                        </View>

                        <View style={styles.entrantRight}>
                          {isWin ? (
                            <View
                              style={[
                                styles.winDot,
                                { backgroundColor: theme.winGreen },
                              ]}
                            />
                          ) : null}
                          {hasHandicap && ent?.effective_grade ? (
                            <View
                              style={[
                                styles.gradeBadge,
                                { backgroundColor: theme.accentSoft },
                              ]}
                            >
                              <Text
                                style={[
                                  styles.gradeText,
                                  { color: theme.badgeText },
                                ]}
                              >
                                {ent.effective_grade}
                              </Text>
                            </View>
                          ) : null}
                        </View>
                      </View>
                    ))}

                    <View style={styles.matchFooter}>
                      <Text
                        style={[
                          styles.scoreText,
                          !scoreText && styles.scoreMuted,
                        ]}
                        numberOfLines={1}
                      >
                        {scoreText ||
                          (m.outcome_type === "bye"
                            ? "Bye"
                            : m.outcome_type === "unplayed"
                            ? "Match pending"
                            : "Tap for details")}
                      </Text>
                      <View style={styles.footerRight}>
                        {outcomePill ? (
                          <Badge
                            label={outcomePill.label}
                            variant={outcomePill.variant}
                          />
                        ) : null}
                        {hasHandicap ? (
                          <Text
                            style={[styles.hcHint, { color: theme.badgeText }]}
                          >
                            Handicap →
                          </Text>
                        ) : null}
                      </View>
                    </View>
                  </Pressable>
                );
              })
            )}
          </View>
        );
      })}
    </View>
  );
}

const styles = StyleSheet.create({
  wrap: {
    gap: spacing.md,
  },
  stripContent: {
    gap: spacing.sm,
    paddingVertical: 2,
  },
  roundChip: {
    backgroundColor: colors.surface,
    borderWidth: 1,
    borderColor: colors.border,
    borderRadius: radii.md,
    paddingHorizontal: spacing.md,
    paddingVertical: 7,
    minWidth: 74,
  },
  roundChipTitle: {
    fontSize: 13,
    fontWeight: "800",
    color: colors.text,
  },
  roundChipTitleActive: {
    color: colors.white,
  },
  roundChipSub: {
    fontSize: 11,
    fontWeight: "500",
    color: colors.textMuted,
    marginTop: 1,
  },
  roundChipSubActive: {
    color: "rgba(255, 255, 255, 0.82)",
  },
  roundSection: {
    gap: spacing.sm,
  },
  roundHeader: {
    flexDirection: "row",
    alignItems: "center",
    justifyContent: "space-between",
    paddingHorizontal: 2,
    marginTop: spacing.xs,
  },
  roundHeading: {
    fontSize: 15,
    fontWeight: "800",
    color: colors.text,
  },
  roundDeadline: {
    fontSize: 12,
    fontWeight: "600",
    color: colors.textMuted,
  },
  emptyRoundText: {
    fontSize: 13,
    color: colors.textMuted,
    fontStyle: "italic",
    paddingVertical: spacing.sm,
  },
  matchCard: {
    backgroundColor: colors.surface,
    borderRadius: radii.lg,
    borderWidth: 1,
    borderColor: colors.border,
    padding: spacing.md,
    gap: 6,
    ...cardShadow,
  },
  pressed: {
    opacity: 0.85,
  },
  entrantRow: {
    flexDirection: "row",
    alignItems: "center",
    justifyContent: "space-between",
    gap: spacing.sm,
  },
  entrantLeft: {
    flex: 1,
    flexDirection: "row",
    alignItems: "center",
    gap: 6,
    minWidth: 0,
  },
  seedPill: {
    backgroundColor: colors.incompleteBg,
    borderRadius: radii.sm,
    paddingHorizontal: 5,
    paddingVertical: 1,
  },
  seedText: {
    fontSize: 11,
    fontWeight: "800",
    color: colors.incompleteText,
  },
  entrantName: {
    fontSize: 15,
    fontWeight: "500",
    color: colors.textSecondary,
    flexShrink: 1,
  },
  entrantNameWin: {
    fontWeight: "800",
    color: colors.text,
  },
  entrantTbd: {
    fontStyle: "italic",
    color: colors.textMuted,
  },
  entrantRight: {
    flexDirection: "row",
    alignItems: "center",
    gap: 6,
  },
  winDot: {
    width: 7,
    height: 7,
    borderRadius: radii.pill,
  },
  gradeBadge: {
    paddingHorizontal: 7,
    paddingVertical: 2,
    borderRadius: radii.sm,
    minWidth: 26,
    alignItems: "center",
  },
  gradeText: {
    fontSize: 11,
    fontWeight: "800",
  },
  matchFooter: {
    flexDirection: "row",
    alignItems: "center",
    justifyContent: "space-between",
    gap: spacing.sm,
    borderTopWidth: 1,
    borderTopColor: colors.surfaceMuted,
    paddingTop: 6,
    marginTop: 2,
  },
  scoreText: {
    fontSize: 13,
    fontWeight: "700",
    color: "#166534",
    fontVariant: ["tabular-nums"],
    flex: 1,
  },
  scoreMuted: {
    color: colors.textMuted,
    fontWeight: "500",
  },
  footerRight: {
    flexDirection: "row",
    alignItems: "center",
    gap: spacing.sm,
  },
  hcHint: {
    fontSize: 12,
    fontWeight: "700",
  },
});
