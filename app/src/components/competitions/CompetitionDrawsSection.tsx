import { useQueryClient } from "@tanstack/react-query";
import { useRouter } from "expo-router";
import React, { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Pressable, ScrollView, StyleSheet, Text, View } from "react-native";

import { apiClient, extractApiError } from "../../api/client";
import type {
  DrawEntrantOut,
  EditionDetailOut,
  MatchOut,
  RoundOut,
} from "../../api/types";
import { useAuth } from "../../auth/AuthContext";
import { canOrganiserEditCompetitionMatch } from "../../auth/roles";
import { useScreenQuery } from "../../hooks/useScreenQuery";
import { type CompetitionTheme, sortDraws } from "../../theme/competitionThemes";
import { colors, radii, spacing, useResponsive } from "../../theme/tokens";
import { Badge, Card, EmptyState, ErrorState, LoadingState } from "../ui";
import { DrawBracketCanvas } from "./DrawBracketCanvas";
import { DrawRoundsList } from "./DrawRoundsList";
import { MatchDetailSheet } from "./MatchDetailSheet";

export function CompetitionDrawsSection({
  edition,
  theme,
  initialDrawSlug,
  onDrawChange,
  onJumpToFormula,
}: {
  edition: EditionDetailOut;
  theme: CompetitionTheme;
  initialDrawSlug?: string | null;
  onDrawChange?: (drawSlug: string) => void;
  onJumpToFormula: (tableUsed: string, rowKey: string) => void;
}) {
  const router = useRouter();
  const queryClient = useQueryClient();
  const { user } = useAuth();
  const { isDesktop } = useResponsive();
  const canEditResult = canOrganiserEditCompetitionMatch(
    user,
    edition.competition_type
  );

  const orderedDraws = useMemo(
    () => sortDraws(edition.draws),
    [edition.draws]
  );

  const mainDraws = useMemo(
    () => orderedDraws.filter((d) => !d.is_plate),
    [orderedDraws]
  );

  const plateByParentSlug = useMemo(() => {
    const map = new Map<string, (typeof orderedDraws)[number]>();
    for (const d of orderedDraws) {
      if (d.is_plate && d.parent_draw_slug) {
        map.set(d.parent_draw_slug, d);
      }
    }
    return map;
  }, [orderedDraws]);

  const [selectedMainSlug, setSelectedMainSlug] = useState<string>(() => {
    if (initialDrawSlug) {
      const target = orderedDraws.find((d) => d.slug === initialDrawSlug);
      if (target) {
        return target.is_plate && target.parent_draw_slug
          ? target.parent_draw_slug
          : target.slug;
      }
    }
    return mainDraws[0]?.slug ?? orderedDraws[0]?.slug ?? "";
  });

  const [plateMode, setPlateMode] = useState<"main" | "plate">(() => {
    if (initialDrawSlug) {
      const target = orderedDraws.find((d) => d.slug === initialDrawSlug);
      if (target?.is_plate) return "plate";
    }
    return "main";
  });

  const [viewMode, setViewMode] = useState<"rounds" | "bracket">(
    isDesktop ? "bracket" : "rounds"
  );
  const [selectedMatchId, setSelectedMatchId] = useState<number | null>(null);

  const lastSyncedRef = useRef<{ editionId: number; initialDrawSlug: string | null }>({
    editionId: edition.id,
    initialDrawSlug: initialDrawSlug ?? null,
  });

  // Sync only when edition or initialDrawSlug changes (never override user chip clicks)
  useEffect(() => {
    const prev = lastSyncedRef.current;
    const editionChanged = prev.editionId !== edition.id;
    const initialChanged = prev.initialDrawSlug !== (initialDrawSlug ?? null);
    lastSyncedRef.current = {
      editionId: edition.id,
      initialDrawSlug: initialDrawSlug ?? null,
    };

    if ((editionChanged || initialChanged) && initialDrawSlug) {
      const target = orderedDraws.find((d) => d.slug === initialDrawSlug);
      if (target) {
        setSelectedMainSlug(
          target.is_plate && target.parent_draw_slug
            ? target.parent_draw_slug
            : target.slug
        );
        setPlateMode(target.is_plate ? "plate" : "main");
        return;
      }
    }
    if (editionChanged || !orderedDraws.some((d) => d.slug === selectedMainSlug)) {
      setSelectedMainSlug(mainDraws[0]?.slug ?? orderedDraws[0]?.slug ?? "");
      setPlateMode("main");
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [edition.id, orderedDraws, initialDrawSlug, mainDraws]);

  const linkedPlate = plateByParentSlug.get(selectedMainSlug) ?? null;
  const activeDrawSlug =
    plateMode === "plate" && linkedPlate ? linkedPlate.slug : selectedMainSlug;

  useEffect(() => {
    setSelectedMatchId(null);
  }, [edition.id, activeDrawSlug]);

  useEffect(() => {
    if (activeDrawSlug && orderedDraws.some((d) => d.slug === activeDrawSlug)) {
      onDrawChange?.(activeDrawSlug);
    }
  }, [activeDrawSlug, orderedDraws, onDrawChange]);

  const drawQuery = useScreenQuery({
    queryKey: [
      "competition-draw",
      edition.competition_slug,
      edition.year,
      activeDrawSlug,
      user?.id ?? "anon",
    ],
    enabled: Boolean(activeDrawSlug),
    queryFn: async () => {
      const { data, error } = await apiClient.GET(
        "/v1/competitions/{slug}/{year}/draws/{draw_slug}/",
        {
          params: {
            path: {
              slug: edition.competition_slug,
              year: edition.year,
              draw_slug: activeDrawSlug,
            },
          },
        }
      );
      if (error || !data) {
        throw new Error(extractApiError(error, "Could not load draw."));
      }
      return data;
    },
  });

  const entrantsById = useMemo(() => {
    const map = new Map<number, DrawEntrantOut>();
    for (const ent of drawQuery.data?.entrants ?? []) {
      map.set(ent.id, ent);
    }
    return map;
  }, [drawQuery.data?.entrants]);

  const roundsByNumber = useMemo(() => {
    const map = new Map<number, RoundOut>();
    for (const rnd of drawQuery.data?.rounds ?? []) {
      map.set(rnd.round_number, rnd);
    }
    return map;
  }, [drawQuery.data?.rounds]);

  const selectedMatch = useMemo(
    () =>
      selectedMatchId !== null
        ? drawQuery.data?.matches.find((m) => m.id === selectedMatchId) ?? null
        : null,
    [drawQuery.data?.matches, selectedMatchId]
  );

  const handleMatchUpdated = useCallback(async () => {
    await Promise.all([
      queryClient.invalidateQueries({ queryKey: ["competition-result-entry"] }),
      queryClient.invalidateQueries({ queryKey: ["competition-draw"] }),
      queryClient.invalidateQueries({ queryKey: ["competition-edition"] }),
      queryClient.invalidateQueries({ queryKey: ["competition-stats"] }),
      queryClient.invalidateQueries({ queryKey: ["player-competitions-profile"] }),
      queryClient.invalidateQueries({ queryKey: ["organiser-brookside-workspace"] }),
      queryClient.invalidateQueries({ queryKey: ["organiser-brookside-editions"] }),
      queryClient.invalidateQueries({ queryKey: ["organiser-workspace"] }),
      queryClient.invalidateQueries({ queryKey: ["organiser-editions"] }),
      queryClient.invalidateQueries({ queryKey: ["organiser-matches-sheet"] }),
      queryClient.invalidateQueries({ queryKey: ["organiser-plate-preview"] }),
    ]);
  }, [queryClient]);

  if (orderedDraws.length === 0) {
    return (
      <EmptyState
        title="No Draws Yet"
        message={`No draws have been published for ${edition.name}.`}
      />
    );
  }

  const renderEntrantLinks = (ent: DrawEntrantOut | undefined) => {
    if (!ent) return null;
    if (ent.members.length === 0) {
      return <Text style={styles.rohVal}>{ent.display_label}</Text>;
    }
    return (
      <View style={styles.rohMembersWrap}>
        {ent.members.map((m, idx) => (
          <React.Fragment key={`${m.slot}-${m.display_name}`}>
            {idx > 0 ? <Text style={styles.rohAmp}> &amp; </Text> : null}
            {m.player_id !== null && m.player_id !== undefined ? (
              <Pressable onPress={() => router.push(`/player/${m.player_slug || m.player_id!}?tab=competitions` as never)}>
                <Text style={[styles.rohVal, styles.rohLink]}>{m.display_name}</Text>
              </Pressable>
            ) : (
              <Text style={styles.rohVal}>{m.display_name}</Text>
            )}
          </React.Fragment>
        ))}
      </View>
    );
  };

  return (
    <View style={styles.container}>
      {/* Horizontal Event Chips */}
      <ScrollView
        horizontal
        showsHorizontalScrollIndicator={false}
        contentContainerStyle={styles.chipsContent}
      >
        {(mainDraws.length > 0 ? mainDraws : orderedDraws).map((d) => {
          const active = d.slug === selectedMainSlug;
          return (
            <Pressable
              key={d.id}
              onPress={() => {
                setSelectedMainSlug(d.slug);
                setPlateMode("main");
              }}
              style={[
                styles.eventChip,
                active && {
                  backgroundColor: theme.primary,
                  borderColor: theme.primary,
                },
              ]}
            >
              <Text
                style={[
                  styles.eventChipText,
                  active && styles.eventChipTextActive,
                ]}
              >
                {d.name}
              </Text>
            </Pressable>
          );
        })}
      </ScrollView>

      {/* Main / Plate + Rounds / 2D Bracket Controls */}
      <View style={styles.controlsRow}>
        {linkedPlate ? (
          <View style={styles.segmentWrap}>
            {(["main", "plate"] as const).map((mode) => {
              const active = plateMode === mode;
              return (
                <Pressable
                  key={mode}
                  onPress={() => setPlateMode(mode)}
                  style={[styles.segmentBtn, active && styles.segmentBtnActive]}
                >
                  <Text
                    style={[
                      styles.segmentText,
                      active && styles.segmentTextActive,
                    ]}
                  >
                    {mode === "main" ? "Main" : "Plate"}
                  </Text>
                </Pressable>
              );
            })}
          </View>
        ) : (
          <View />
        )}

        <View style={styles.segmentWrap}>
          {(
            [
              { id: "rounds", label: "Rounds" },
              { id: "bracket", label: "2D Bracket" },
            ] as const
          ).map((mode) => {
            const active = viewMode === mode.id;
            return (
              <Pressable
                key={mode.id}
                onPress={() => setViewMode(mode.id)}
                style={[styles.segmentBtn, active && styles.segmentBtnActive]}
              >
                <Text
                  style={[
                    styles.segmentText,
                    active && styles.segmentTextActive,
                  ]}
                >
                  {mode.label}
                </Text>
              </Pressable>
            );
          })}
        </View>
      </View>

      {/* Draw Content */}
      {drawQuery.isLoading ? (
        <LoadingState label="Loading draw..." />
      ) : drawQuery.error || !drawQuery.data ? (
        <ErrorState
          message={(drawQuery.error as Error)?.message || "Failed to load draw."}
          onRetry={() => void drawQuery.refetch()}
        />
      ) : drawQuery.data.matches.length === 0 ? (
        /* Graceful Roll-of-Honour-only state (0 matches) */
        <Card style={styles.rohCard}>
          <View style={styles.rohHeader}>
            <Text style={styles.rohTitle}>{drawQuery.data.draw.name}</Text>
            <Badge label="Roll of Honour Archive" variant="amber" />
          </View>
          <Text style={styles.rohSub}>
            Match-by-match bracket results are not recorded for this historical
            edition.
          </Text>
          {drawQuery.data.draw.champion_entrant_id ||
          drawQuery.data.draw.runner_up_entrant_id ? (
            <View style={styles.rohBox}>
              {drawQuery.data.draw.champion_entrant_id ? (
                <View style={styles.rohRow}>
                  <Text style={styles.rohLabel}>🏆 Champion</Text>
                  {renderEntrantLinks(
                    entrantsById.get(drawQuery.data.draw.champion_entrant_id)
                  )}
                </View>
              ) : null}
              {drawQuery.data.draw.runner_up_entrant_id ? (
                <View style={styles.rohRow}>
                  <Text style={styles.rohLabel}>🥈 Runner-Up</Text>
                  {renderEntrantLinks(
                    entrantsById.get(drawQuery.data.draw.runner_up_entrant_id)
                  )}
                </View>
              ) : null}
            </View>
          ) : null}
        </Card>
      ) : viewMode === "bracket" ? (
        <DrawBracketCanvas
          rounds={drawQuery.data.rounds}
          matches={drawQuery.data.matches}
          entrantsById={entrantsById}
          theme={theme}
          hasHandicap={drawQuery.data.edition.has_handicap_ruleset}
          currentLadderPlayerId={user?.player_id}
          onSelectMatch={(match) => setSelectedMatchId(match.id)}
        />
      ) : (
        <DrawRoundsList
          rounds={drawQuery.data.rounds}
          matches={drawQuery.data.matches}
          entrantsById={entrantsById}
          theme={theme}
          hasHandicap={drawQuery.data.edition.has_handicap_ruleset}
          currentLadderPlayerId={user?.player_id}
          onSelectMatch={(match) => setSelectedMatchId(match.id)}
        />
      )}

      {drawQuery.data ? (
        <MatchDetailSheet
          match={selectedMatch}
          edition={drawQuery.data.edition}
          draw={drawQuery.data.draw}
          handicapRuleset={drawQuery.data.handicap_ruleset}
          round={
            selectedMatch
              ? roundsByNumber.get(selectedMatch.round_number)
              : undefined
          }
          entrantA={
            selectedMatch?.entrant_a_id
              ? entrantsById.get(selectedMatch.entrant_a_id)
              : undefined
          }
          entrantB={
            selectedMatch?.entrant_b_id
              ? entrantsById.get(selectedMatch.entrant_b_id)
              : undefined
          }
          theme={theme}
          canEditResult={canEditResult}
          onMatchUpdated={handleMatchUpdated}
          onClose={() => setSelectedMatchId(null)}
          onJumpToFormula={onJumpToFormula}
        />
      ) : null}
    </View>
  );
}

const styles = StyleSheet.create({
  container: {
    gap: spacing.md,
  },
  chipsContent: {
    gap: spacing.sm,
    paddingVertical: 2,
  },
  eventChip: {
    paddingHorizontal: spacing.md,
    paddingVertical: 7,
    borderRadius: radii.pill,
    backgroundColor: colors.surface,
    borderWidth: 1,
    borderColor: colors.borderStrong,
  },
  eventChipText: {
    fontSize: 13,
    fontWeight: "700",
    color: colors.textSecondary,
  },
  eventChipTextActive: {
    color: colors.white,
  },
  controlsRow: {
    flexDirection: "row",
    alignItems: "center",
    justifyContent: "space-between",
    gap: spacing.sm,
  },
  segmentWrap: {
    flexDirection: "row",
    backgroundColor: "#E2E8F0",
    borderRadius: radii.md,
    padding: 3,
    gap: 2,
  },
  segmentBtn: {
    paddingHorizontal: 12,
    paddingVertical: 6,
    borderRadius: radii.sm + 2,
  },
  segmentBtnActive: {
    backgroundColor: colors.surface,
  },
  segmentText: {
    fontSize: 12,
    fontWeight: "700",
    color: colors.textMuted,
  },
  segmentTextActive: {
    color: colors.text,
    fontWeight: "800",
  },
  rohCard: {
    gap: spacing.md,
  },
  rohHeader: {
    flexDirection: "row",
    alignItems: "center",
    justifyContent: "space-between",
    flexWrap: "wrap",
    gap: spacing.sm,
  },
  rohTitle: {
    fontSize: 18,
    fontWeight: "800",
    color: colors.text,
  },
  rohSub: {
    fontSize: 14,
    color: colors.textMuted,
    fontWeight: "500",
  },
  rohBox: {
    backgroundColor: colors.bg,
    borderRadius: radii.md,
    borderWidth: 1,
    borderColor: colors.border,
    padding: spacing.md,
    gap: spacing.sm,
  },
  rohRow: {
    flexDirection: "row",
    alignItems: "center",
    justifyContent: "space-between",
    gap: spacing.sm,
  },
  rohLabel: {
    fontSize: 13,
    fontWeight: "700",
    color: colors.textSecondary,
  },
  rohMembersWrap: {
    flexDirection: "row",
    flexWrap: "wrap",
    alignItems: "center",
  },
  rohVal: {
    fontSize: 14,
    fontWeight: "800",
    color: colors.text,
  },
  rohLink: {
    color: colors.linkBlue,
  },
  rohAmp: {
    fontSize: 13,
    color: colors.textMuted,
  },
});
