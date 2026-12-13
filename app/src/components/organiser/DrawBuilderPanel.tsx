import { Ionicons } from "@expo/vector-icons";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useRouter } from "expo-router";
import React, { useEffect, useMemo, useState } from "react";
import {
  Platform,
  Pressable,
  ScrollView,
  StyleSheet,
  Text,
  TextInput,
  View,
} from "react-native";

import { apiClient, extractApiError } from "../../api/client";
import type {
  CompetitionEditionSummaryOut,
  OrganiserDrawEntrantOptionOut,
  OrganiserDrawMetaOut,
  OrganiserPlateCandidateOut,
  OrganiserRoundOut,
} from "../../api/types";
import {
  BROOKSIDE_THEME,
  type CompetitionTheme,
} from "../../theme/competitionThemes";
import { colors, radii, spacing } from "../../theme/tokens";
import { Badge, Button, Card, EmptyState, LoadingState } from "../ui";

const DECIDED_OUTCOMES = new Set([
  "completed",
  "walkover",
  "retired",
  "default",
]);

function pickDefaultDrawSlug(draws: OrganiserDrawMetaOut[]): string {
  const mixed = draws.find((d) => d.slug === "mixed-doubles");
  if (mixed) return mixed.slug;
  const doubles = draws.find((d) => d.is_doubles);
  if (doubles) return doubles.slug;
  return draws[0]?.slug ?? "";
}

function nextPowerOfTwo(n: number): number {
  if (n <= 2) return 2;
  let size = 2;
  while (size < n) size *= 2;
  return size;
}

export function DrawBuilderPanel({
  year,
  competitionSlug,
  hasHandicap = true,
  theme = BROOKSIDE_THEME,
  edition,
  draws,
  onWorkspaceChanged,
  onOpenMixedRatings,
}: {
  year: number;
  competitionSlug: string;
  hasHandicap?: boolean;
  theme?: CompetitionTheme;
  edition: CompetitionEditionSummaryOut;
  draws: OrganiserDrawMetaOut[];
  onWorkspaceChanged: () => void;
  onOpenMixedRatings?: () => void;
}) {
  const router = useRouter();
  const queryClient = useQueryClient();
  const [selectedDrawSlug, setSelectedDrawSlug] = useState<string>(() =>
    pickDefaultDrawSlug(draws)
  );
  const [selectedUnpairedIds, setSelectedUnpairedIds] = useState<number[]>([]);
  const [ignoreUnpaired, setIgnoreUnpaired] = useState<boolean>(false);
  const [plateSelectionOverrides, setPlateSelectionOverrides] = useState<
    Record<string, boolean>
  >({});
  const [roundDateDrafts, setRoundDateDrafts] = useState<
    Record<number, string>
  >({});
  const [seedDrafts, setSeedDrafts] = useState<Record<number, string>>({});
  const [notice, setNotice] = useState<{
    type: "ok" | "err";
    text: string;
  } | null>(null);

  useEffect(() => {
    setSelectedUnpairedIds([]);
    setIgnoreUnpaired(false);
    setPlateSelectionOverrides({});
    setRoundDateDrafts({});
    setSeedDrafts({});
    if (draws.length > 0 && !draws.some((d) => d.slug === selectedDrawSlug)) {
      setSelectedDrawSlug(pickDefaultDrawSlug(draws));
    }
  }, [competitionSlug, year, draws, selectedDrawSlug]);

  const drawQuery = useQuery({
    queryKey: ["organiser-draw-builder", competitionSlug, year, selectedDrawSlug],
    enabled: Boolean(selectedDrawSlug),
    queryFn: async () => {
      const { data, error } = await apiClient.GET(
        "/v1/competitions/organiser/competitions/{competition_slug}/{year}/draws/{draw_slug}/matches/",
        {
          params: {
            path: {
              competition_slug: competitionSlug,
              year,
              draw_slug: selectedDrawSlug,
            },
          },
        }
      );
      if (error || !data) {
        throw new Error(extractApiError(error, "Could not load draw data."));
      }
      return data;
    },
  });

  const drawMeta = drawQuery.data?.draw;
  const rounds: OrganiserRoundOut[] = drawQuery.data?.rounds ?? [];
  const entrants = drawQuery.data?.entrants ?? [];
  const matches = drawQuery.data?.matches ?? [];

  const hasMatches = matches.length > 0;

  const platePreviewQuery = useQuery({
    queryKey: ["organiser-plate-preview", competitionSlug, year, selectedDrawSlug],
    enabled: Boolean(drawMeta && !drawMeta.is_plate && hasMatches),
    queryFn: async () => {
      const { data, error } = await apiClient.GET(
        "/v1/competitions/organiser/competitions/{competition_slug}/{year}/draws/{draw_slug}/plate-preview/",
        {
          params: {
            path: {
              competition_slug: competitionSlug,
              year,
              draw_slug: selectedDrawSlug,
            },
          },
        }
      );
      if (error || !data) {
        throw new Error(
          extractApiError(error, "Could not load Plate draw preview.")
        );
      }
      return data;
    },
  });

  const nonByeEntrants = useMemo(
    () => entrants.filter((e) => !e.is_bye),
    [entrants]
  );
  const pairedEntrants = useMemo(
    () => nonByeEntrants.filter((e) => e.members.length >= 2),
    [nonByeEntrants]
  );
  const unpairedEntrants = useMemo(
    () => nonByeEntrants.filter((e) => e.members.length === 1),
    [nonByeEntrants]
  );

  const mixedPools = useMemo(() => {
    const men: OrganiserDrawEntrantOptionOut[] = [];
    const women: OrganiserDrawEntrantOptionOut[] = [];
    const unknown: OrganiserDrawEntrantOptionOut[] = [];
    for (const ent of unpairedEntrants) {
      const g = ent.members[0]?.gender ?? "";
      if (g === "men") men.push(ent);
      else if (g === "women") women.push(ent);
      else unknown.push(ent);
    }
    return { men, women, unknown };
  }, [unpairedEntrants]);

  const hasPlayedMatches = useMemo(
    () =>
      matches.some(
        (m) =>
          DECIDED_OUTCOMES.has(m.outcome_type) ||
          (m.winner_id !== null &&
            m.winner_id !== undefined &&
            m.outcome_type !== "bye")
      ),
    [matches]
  );

  const updateRoundMutation = useMutation({
    mutationFn: async ({
      roundId,
      deadlineDate,
      applyToAll,
    }: {
      roundId: number;
      deadlineDate: string;
      applyToAll?: boolean;
    }) => {
      const trimmed = deadlineDate.trim();
      const { data, error } = await apiClient.PATCH(
        "/v1/competitions/organiser/rounds/{round_id}/",
        {
          params: { path: { round_id: roundId } },
          body: trimmed
            ? {
                deadline_date: trimmed,
                clear_deadline_date: false,
                apply_to_same_round_name: Boolean(applyToAll),
              }
            : {
                clear_deadline_date: true,
                apply_to_same_round_name: Boolean(applyToAll),
              },
        }
      );
      if (error || !data) {
        throw new Error(
          extractApiError(error, "Could not update round deadline.")
        );
      }
      return data;
    },
    onSuccess: (res) => {
      const n = res.updated_round_ids.length;
      const dateTxt = res.round.deadline_date || "cleared";
      setNotice({
        type: "ok",
        text:
          n > 1
            ? `${res.round.name} play-by date (${dateTxt}) applied to ${n} draws.`
            : `${res.round.name} play-by date set to ${dateTxt}.`,
      });
      void drawQuery.refetch();
      void queryClient.invalidateQueries({ queryKey: ["competition-draw"] });
      onWorkspaceChanged();
    },
    onError: (err: Error) => {
      setNotice({ type: "err", text: err.message });
    },
  });

  const generatePlateMutation = useMutation({
    mutationFn: async (forceReset: boolean) => {
      const excluded = (platePreviewQuery.data?.candidates ?? [])
        .filter(
          (c) => !(plateSelectionOverrides[c.slot_key] ?? c.default_included)
        )
        .map((c) => c.slot_key);
      const { data, error } = await apiClient.POST(
        "/v1/competitions/organiser/competitions/{competition_slug}/{year}/draws/{draw_slug}/generate-plate/",
        {
          params: {
            path: {
              competition_slug: competitionSlug,
              year,
              draw_slug: selectedDrawSlug,
            },
          },
          body: {
            excluded_slot_keys: excluded,
            force_reset: forceReset,
          },
        }
      );
      if (error || !data) {
        throw new Error(
          extractApiError(error, "Could not generate Plate draw.")
        );
      }
      return data;
    },
    onSuccess: (res) => {
      setNotice({
        type: "ok",
        text: `Generated ${res.plate_draw_name} (${res.draw_size}-draw: ${res.confirmed_count} confirmed, ${res.conditional_count} pending feeder(s) in R1, ${res.byes_count} BYEs).`,
      });
      void queryClient.invalidateQueries({
        queryKey: ["organiser-plate-preview", competitionSlug, year, selectedDrawSlug],
      });
      onWorkspaceChanged();
      setSelectedDrawSlug(res.plate_draw_slug);
    },
    onError: (err: Error) => {
      setNotice({ type: "err", text: err.message });
    },
  });

  const randomPairMutation = useMutation({
    mutationFn: async (resetExisting: boolean) => {
      const { data, error } = await apiClient.POST(
        "/v1/competitions/organiser/competitions/{competition_slug}/{year}/draws/{draw_slug}/pair-random/",
        {
          params: {
            path: {
              competition_slug: competitionSlug,
              year,
              draw_slug: selectedDrawSlug,
            },
          },
          body: { reset_existing_pairs: resetExisting },
        }
      );
      if (error || !data) {
        throw new Error(extractApiError(error, "Could not pair entrants."));
      }
      return data;
    },
    onSuccess: (res) => {
      setSelectedUnpairedIds([]);
      const msg =
        hasHandicap && drawMeta?.gender_category === "mixed"
          ? `Paired ${res.pairs_created} Mixed team(s) (${res.mixed_ratings_created} Mixed rating row(s) created, ${res.unpaired_remaining} unpaired, ${res.unresolved_gender_count} unresolved gender).`
          : `Paired ${res.pairs_created} doubles team(s) (${res.unpaired_remaining} unpaired remaining).`;
      setNotice({ type: "ok", text: msg });
      void drawQuery.refetch();
      onWorkspaceChanged();
    },
    onError: (err: Error) => {
      setNotice({ type: "err", text: err.message });
    },
  });

  const manualPairMutation = useMutation({
    mutationFn: async ([idA, idB]: [number, number]) => {
      const { data, error } = await apiClient.POST(
        "/v1/competitions/organiser/competitions/{competition_slug}/{year}/draws/{draw_slug}/pair-manual/",
        {
          params: {
            path: {
              competition_slug: competitionSlug,
              year,
              draw_slug: selectedDrawSlug,
            },
          },
          body: { entrant_a_id: idA, entrant_b_id: idB },
        }
      );
      if (error || !data) {
        throw new Error(extractApiError(error, "Could not pair selected players."));
      }
      return data;
    },
    onSuccess: (res) => {
      setSelectedUnpairedIds([]);
      setNotice({
        type: "ok",
        text: `Paired ${res.display_label}${
          hasHandicap && res.effective_grade ? ` (Grade ${res.effective_grade})` : ""
        }.`,
      });
      void drawQuery.refetch();
      onWorkspaceChanged();
    },
    onError: (err: Error) => {
      setNotice({ type: "err", text: err.message });
    },
  });

  const unpairMutation = useMutation({
    mutationFn: async (entrantId: number) => {
      const { data, error } = await apiClient.POST(
        "/v1/competitions/organiser/competitions/{competition_slug}/{year}/draws/{draw_slug}/entrants/{entrant_id}/unpair/",
        {
          params: {
            path: {
              competition_slug: competitionSlug,
              year,
              draw_slug: selectedDrawSlug,
              entrant_id: entrantId,
            },
          },
        }
      );
      if (error || !data) {
        throw new Error(extractApiError(error, "Could not unpair entrant."));
      }
      return data;
    },
    onSuccess: () => {
      setNotice({ type: "ok", text: "Unpaired doubles team back into pool." });
      void drawQuery.refetch();
      onWorkspaceChanged();
    },
    onError: (err: Error) => {
      setNotice({ type: "err", text: err.message });
    },
  });

  const updateGenderMutation = useMutation({
    mutationFn: async ({
      competitorId,
      gender,
    }: {
      competitorId: number;
      gender: "men" | "women";
    }) => {
      const { data, error } = await apiClient.PATCH(
        "/v1/competitions/organiser/competitors/{competitor_id}/",
        {
          params: { path: { competitor_id: competitorId } },
          body: { gender } as never,
        }
      );
      if (error || !data) {
        throw new Error(extractApiError(error, "Could not update gender."));
      }
      return data;
    },
    onSuccess: (res) => {
      setNotice({
        type: "ok",
        text: `Set ${res.display_name} to ${res.gender === "women" ? "Women" : "Men"}.`,
      });
      void drawQuery.refetch();
      onWorkspaceChanged();
    },
    onError: (err: Error) => {
      setNotice({ type: "err", text: err.message });
    },
  });

  const updateEntrantSeedMutation = useMutation({
    mutationFn: async ({
      entrantId,
      rawSeed,
    }: {
      entrantId: number;
      rawSeed: string;
    }) => {
      const trimmed = rawSeed.trim();
      let body: { seed?: number | null; clear_seed: boolean };
      if (!trimmed) {
        body = { clear_seed: true };
      } else {
        const parsed = Number(trimmed);
        if (!Number.isInteger(parsed) || parsed < 1) {
          throw new Error("Seed must be a positive whole number (or leave blank to clear).");
        }
        body = { seed: parsed, clear_seed: false };
      }
      const { data, error } = await apiClient.PATCH(
        "/v1/competitions/organiser/entrants/{entrant_id}/",
        {
          params: { path: { entrant_id: entrantId } },
          body: body as never,
        }
      );
      if (error || !data) {
        throw new Error(extractApiError(error, "Could not update entrant seed."));
      }
      return data;
    },
    onSuccess: (res) => {
      setSeedDrafts((prev) => {
        const next = { ...prev };
        delete next[res.entrant_id ?? -1];
        return next;
      });
      setNotice({
        type: "ok",
        text: res.seed
          ? `Set ${res.display_label} as Seed ${res.seed}.`
          : `Cleared seed for ${res.display_label}.`,
      });
      void drawQuery.refetch();
      onWorkspaceChanged();
    },
    onError: (err: Error) => {
      setNotice({ type: "err", text: err.message });
    },
  });

  const generateBracketMutation = useMutation({
    mutationFn: async (forceReset: boolean) => {
      const { data, error } = await apiClient.POST(
        "/v1/competitions/organiser/competitions/{competition_slug}/{year}/draws/{draw_slug}/generate-bracket/",
        {
          params: {
            path: {
              competition_slug: competitionSlug,
              year,
              draw_slug: selectedDrawSlug,
            },
          },
          body: {
            force_reset: forceReset,
            ignore_unpaired: ignoreUnpaired,
          },
        }
      );
      if (error || !data) {
        throw new Error(extractApiError(error, "Could not generate bracket."));
      }
      return data;
    },
    onSuccess: (res) => {
      setNotice({
        type: "ok",
        text: `Generated ${res.draw_size}-draw knockout bracket (${res.entrants_placed} entrants, ${res.byes_count} BYEs, ${res.matches_created} matches across ${res.rounds_created} rounds).`,
      });
      void drawQuery.refetch();
      onWorkspaceChanged();
    },
    onError: (err: Error) => {
      setNotice({ type: "err", text: err.message });
    },
  });

  const toggleSelectUnpaired = (entId: number) => {
    setSelectedUnpairedIds((prev) => {
      if (prev.includes(entId)) return prev.filter((id) => id !== entId);
      if (prev.length >= 2) return [prev[1], entId];
      return [...prev, entId];
    });
  };

  if (draws.length === 0) {
    return (
      <EmptyState
        title="No Draws Created Yet"
        message={`Import signups or add late entries to create draws for ${edition.competition_name || edition.name} ${year} first.`}
      />
    );
  }

  const readyEntrants = [
    ...(drawMeta?.is_doubles ? pairedEntrants : nonByeEntrants),
  ].sort(
    (a, b) =>
      (a.seed ?? 1e9) - (b.seed ?? 1e9) ||
      a.display_label.localeCompare(b.display_label)
  );
  const seededCount = readyEntrants.filter(
    (e) => e.seed !== null && e.seed !== undefined
  ).length;
  const readyEntrantsCount = readyEntrants.length;
  const bracketSize = nextPowerOfTwo(readyEntrantsCount);
  const byesNeeded = Math.max(0, bracketSize - readyEntrantsCount);

  return (
    <View style={styles.container}>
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

      {/* Draw Selector Pills */}
      <ScrollView
        horizontal
        showsHorizontalScrollIndicator={false}
        contentContainerStyle={styles.drawScrollRow}
      >
        {draws.map((d) => {
          const active = d.slug === selectedDrawSlug;
          return (
            <Pressable
              key={d.id}
              onPress={() => {
                setSelectedDrawSlug(d.slug);
                setSelectedUnpairedIds([]);
                setNotice(null);
              }}
              style={[
                styles.drawPill,
                active && {
                  backgroundColor: theme.primary,
                  borderColor: theme.primary,
                },
              ]}
            >
              <Text
                style={[styles.drawPillText, active && styles.drawPillTextActive]}
              >
                {d.name} ({d.entrants_count})
              </Text>
            </Pressable>
          );
        })}
      </ScrollView>

      {drawQuery.isLoading || !drawMeta ? (
        <LoadingState label="Loading draw entrants..." />
      ) : (
        <>
          {drawMeta.is_plate && drawMeta.parent_draw_slug ? (
            <View style={styles.parentNavRow}>
              <Badge label="PLATE DRAW" variant="amber" />
              <Pressable
                onPress={() => setSelectedDrawSlug(drawMeta.parent_draw_slug!)}
                style={styles.backToMainBtn}
              >
                <Text style={styles.backToMainText}>
                  ← Open Main Draw ({drawMeta.parent_draw_slug})
                </Text>
              </Pressable>
            </View>
          ) : null}

          {/* Doubles & Mixed Partner Pairing Card (Main draws only) */}
          {drawMeta.is_doubles && !drawMeta.is_plate ? (
            <Card style={styles.panelCard}>
              <View style={styles.headerRow}>
                <View style={{ flex: 1, gap: 4 }}>
                  <View
                    style={{
                      flexDirection: "row",
                      flexWrap: "wrap",
                      alignItems: "center",
                      gap: 8,
                    }}
                  >
                    <Text style={styles.panelTitle}>
                      {hasHandicap
                        ? `Partner Draw — ${drawMeta.name}`
                        : `Doubles Pairs — ${drawMeta.name}`}
                    </Text>
                    {!hasHandicap ? (
                      <Badge
                        label={
                          drawMeta.gender_category === "mixed"
                            ? "Mixed Doubles (Man + Woman)"
                            : drawMeta.gender_category === "women"
                            ? "Same-Sex · Women's Doubles"
                            : "Same-Sex · Men's Doubles"
                        }
                        variant={
                          drawMeta.gender_category === "mixed" ? "blue" : "navy"
                        }
                      />
                    ) : null}
                  </View>
                  <Text style={styles.panelSub}>
                    {hasHandicap
                      ? "Brookside entrants sign up as individuals. Run a random partner draw (or tap two players to pair manually). For Mixed Doubles, pairing creates the Mixed pair rows so you can set or adjust their combined Mixed ratings."
                      : "Chosen doubles pairs are preserved automatically. If any solo players entered, pair two manually below or randomly pair solos without disturbing existing pairs."}
                  </Text>
                </View>
              </View>

              <View style={styles.kpiRow}>
                <Badge
                  label={`${pairedEntrants.length} Paired Teams`}
                  variant="green"
                />
                <Badge
                  label={`${unpairedEntrants.length} Unpaired Players`}
                  variant={unpairedEntrants.length > 0 ? "amber" : "neutral"}
                />
                {drawMeta.gender_category === "mixed" ? (
                  <>
                    <Badge
                      label={`${mixedPools.men.length} Unpaired Men`}
                      variant="navy"
                    />
                    <Badge
                      label={`${mixedPools.women.length} Unpaired Women`}
                      variant="blue"
                    />
                    {mixedPools.unknown.length > 0 ? (
                      <Badge
                        label={`${mixedPools.unknown.length} Need Gender`}
                        variant="danger"
                      />
                    ) : null}
                  </>
                ) : null}
              </View>

              {hasMatches ? (
                <View style={styles.warnBanner}>
                  <Text style={styles.warnText}>
                    Bracket matches already exist for this draw. Reset the
                    unplayed bracket below before changing partner pairings.
                  </Text>
                </View>
              ) : null}

              <View style={styles.actionRow}>
                {hasHandicap || unpairedEntrants.length >= 2 ? (
                  <Button
                    label={
                      hasHandicap
                        ? "Random Partner Draw"
                        : "Randomly Pair Solos"
                    }
                    size="sm"
                    disabled={hasMatches || unpairedEntrants.length < 2}
                    loading={randomPairMutation.isPending}
                    onPress={() => randomPairMutation.mutate(false)}
                  />
                ) : null}
                {hasHandicap && pairedEntrants.length > 0 && !hasMatches ? (
                  <Button
                    label="Redraw All Pairs"
                    size="sm"
                    variant="outline"
                    loading={randomPairMutation.isPending}
                    onPress={() => randomPairMutation.mutate(true)}
                  />
                ) : null}
                {selectedUnpairedIds.length === 2 && !hasMatches ? (
                  <Button
                    label="Pair Selected (2) Together"
                    size="sm"
                    variant="secondary"
                    loading={manualPairMutation.isPending}
                    onPress={() =>
                      manualPairMutation.mutate([
                        selectedUnpairedIds[0],
                        selectedUnpairedIds[1],
                      ])
                    }
                  />
                ) : null}
                {hasHandicap &&
                onOpenMixedRatings &&
                drawMeta.gender_category === "mixed" &&
                pairedEntrants.length > 0 ? (
                  <Button
                    label="Review & Set Mixed Ratings →"
                    size="sm"
                    variant="secondary"
                    onPress={onOpenMixedRatings}
                  />
                ) : null}
              </View>

              {/* Unpaired Players Pool */}
              {unpairedEntrants.length > 0 ? (
                <View style={styles.sectionBlock}>
                  <Text style={styles.sectionHeading}>
                    Unpaired Entrants (tap 2 to pair manually)
                  </Text>

                  {drawMeta.gender_category === "mixed" ? (
                    <View style={styles.mixedPoolsWrap}>
                      {mixedPools.unknown.length > 0 ? (
                        <View style={styles.subPool}>
                          <Text style={styles.subPoolTitleWarn}>
                            Unresolved Gender ({mixedPools.unknown.length}) — set
                            Men/Women to include in Mixed Random Draw
                          </Text>
                          <View style={styles.poolGrid}>
                            {mixedPools.unknown.map((ent) => {
                              const m = ent.members[0];
                              return (
                                <View key={ent.id} style={styles.unknownGenderCard}>
                                  <Text style={styles.poolCardName}>
                                    {ent.display_label}
                                  </Text>
                                  {m?.competitor_id ? (
                                    <View style={styles.genderRow}>
                                      {(["men", "women"] as const).map((gOpt) => (
                                        <Pressable
                                          key={gOpt}
                                          onPress={() =>
                                            updateGenderMutation.mutate({
                                              competitorId: m.competitor_id!,
                                              gender: gOpt,
                                            })
                                          }
                                          style={styles.miniPill}
                                        >
                                          <Text style={styles.miniPillText}>
                                            {gOpt === "men" ? "Men" : "Women"}
                                          </Text>
                                        </Pressable>
                                      ))}
                                    </View>
                                  ) : null}
                                </View>
                              );
                            })}
                          </View>
                        </View>
                      ) : null}

                      {[
                        { label: "Men Pool", list: mixedPools.men },
                        { label: "Women Pool", list: mixedPools.women },
                      ].map((group) =>
                        group.list.length > 0 ? (
                          <View key={group.label} style={styles.subPool}>
                            <Text style={styles.subPoolTitle}>
                              {group.label} ({group.list.length})
                            </Text>
                            <View style={styles.poolGrid}>
                              {group.list.map((ent) => {
                                const selected = selectedUnpairedIds.includes(
                                  ent.id
                                );
                                const grade =
                                  ent.members[0]?.individual_grade || "TBC";
                                return (
                                  <Pressable
                                    key={ent.id}
                                    disabled={hasMatches}
                                    onPress={() => toggleSelectUnpaired(ent.id)}
                                    style={[
                                      styles.poolChip,
                                      selected && styles.poolChipSelected,
                                    ]}
                                  >
                                    <Text
                                      style={[
                                        styles.poolChipText,
                                        selected && styles.poolChipTextSelected,
                                      ]}
                                    >
                                      {ent.display_label}
                                      {hasHandicap ? ` (${grade})` : ""}
                                    </Text>
                                  </Pressable>
                                );
                              })}
                            </View>
                          </View>
                        ) : null
                      )}
                    </View>
                  ) : (
                    <View style={styles.poolGrid}>
                      {unpairedEntrants.map((ent) => {
                        const selected = selectedUnpairedIds.includes(ent.id);
                        const grade = ent.members[0]?.individual_grade || "TBC";
                        return (
                          <Pressable
                            key={ent.id}
                            disabled={hasMatches}
                            onPress={() => toggleSelectUnpaired(ent.id)}
                            style={[
                              styles.poolChip,
                              selected && styles.poolChipSelected,
                            ]}
                          >
                            <Text
                              style={[
                                styles.poolChipText,
                                selected && styles.poolChipTextSelected,
                              ]}
                            >
                              {ent.display_label}
                              {hasHandicap ? ` (${grade})` : ""}
                            </Text>
                          </Pressable>
                        );
                      })}
                    </View>
                  )}
                </View>
              ) : null}

              {/* Paired Teams Table / List */}
              {pairedEntrants.length > 0 ? (
                <View style={styles.sectionBlock}>
                  <Text style={styles.sectionHeading}>
                    Paired Teams ({pairedEntrants.length})
                  </Text>
                  {Platform.OS === "web" ? (
                    <div style={{ overflowX: "auto", width: "100%", border: "1px solid #E2E8F0", borderRadius: 6 }}>
                      <table style={{ width: "100%", borderCollapse: "collapse", fontSize: 12, fontFamily: "system-ui, -apple-system, sans-serif" }}>
                        <thead>
                          <tr style={{ backgroundColor: "#F1F5F9", borderBottom: "2px solid #CBD5E1" }}>
                            <th style={{ textAlign: "left", padding: "6px 8px", fontSize: 11, fontWeight: 800, color: "#475569", textTransform: "uppercase" }}>Pair</th>
                            <th style={{ textAlign: "left", padding: "6px 8px", fontSize: 11, fontWeight: 800, color: "#475569", textTransform: "uppercase" }}>
                              {hasHandicap ? "Players (Indiv. Grades)" : "Players"}
                            </th>
                            {hasHandicap ? (
                              <th style={{ textAlign: "center", padding: "6px 8px", fontSize: 11, fontWeight: 800, color: "#475569", textTransform: "uppercase", width: 84 }}>Team Grade</th>
                            ) : null}
                            {!hasMatches ? <th style={{ width: 68 }} /> : null}
                          </tr>
                        </thead>
                        <tbody>
                          {pairedEntrants.map((ent, idx) => (
                            <tr
                              key={ent.id}
                              style={{
                                backgroundColor: idx % 2 === 1 ? "#F8FAFC" : "#FFFFFF",
                                borderBottom: "1px solid #E2E8F0",
                              }}
                            >
                              <td style={{ padding: "5px 8px", fontWeight: 700, color: "#0F172A" }}>
                                {ent.display_label}
                              </td>
                              <td style={{ padding: "5px 8px", color: "#475569" }}>
                                {ent.members
                                  .map((m) =>
                                    hasHandicap
                                      ? `${m.display_name} (${
                                          m.individual_grade || "TBC"
                                        })`
                                      : m.display_name
                                  )
                                  .join(" + ")}
                              </td>
                              {hasHandicap ? (
                                <td style={{ padding: "5px 8px", textAlign: "center" }}>
                                  <span
                                    style={{
                                      display: "inline-block",
                                      padding: "2px 8px",
                                      borderRadius: 4,
                                      fontWeight: 800,
                                      fontSize: 12,
                                      backgroundColor:
                                        ent.effective_grade && ent.effective_grade !== "TBC"
                                          ? "#DCFCE7"
                                          : "#FEF3C7",
                                      color:
                                        ent.effective_grade && ent.effective_grade !== "TBC"
                                          ? "#166534"
                                          : "#92400E",
                                    }}
                                  >
                                    {ent.effective_grade || "TBC"}
                                  </span>
                                </td>
                              ) : null}
                              {!hasMatches ? (
                                <td style={{ padding: "5px 8px", textAlign: "right" }}>
                                  <button
                                    type="button"
                                    disabled={unpairMutation.isPending}
                                    onClick={() => unpairMutation.mutate(ent.id)}
                                    style={{
                                      fontSize: 11,
                                      fontWeight: 700,
                                      padding: "2px 7px",
                                      borderRadius: 4,
                                      border: "1px solid #CBD5E1",
                                      backgroundColor: "#FFFFFF",
                                      color: "#334155",
                                      cursor: "pointer",
                                    }}
                                  >
                                    Unpair
                                  </button>
                                </td>
                              ) : null}
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </div>
                  ) : (
                    <View style={styles.list}>
                      {pairedEntrants.map((ent) => (
                        <View key={ent.id} style={styles.pairedRow}>
                          <Text style={styles.pairedTitle}>
                            {ent.display_label}
                            {hasHandicap
                              ? ` (${ent.effective_grade || "TBC"})`
                              : ""}
                          </Text>
                        </View>
                      ))}
                    </View>
                  )}
                </View>
              ) : null}
            </Card>
          ) : null}

          {/* Entrants & Seeding Card (Main draws) */}
          {!drawMeta.is_plate && readyEntrants.length > 0 ? (
            <Card style={styles.panelCard}>
              <View style={styles.headerRow}>
                <View style={{ flex: 1, gap: 4 }}>
                  <Text style={styles.panelTitle}>
                    Entrants &amp; Seeding — {drawMeta.name}
                  </Text>
                  <Text style={styles.panelSub}>
                    {hasMatches
                      ? "Seeds are locked while bracket matches exist. Reset the unplayed bracket below to edit seeds."
                      : "Assign optional seed numbers (1, 2, 3, …) before generating the bracket. Seeded entrants are placed in standard knockout positions and receive Round 1 BYEs first."}
                  </Text>
                </View>
                <Badge
                  label={`${seededCount} Seeded`}
                  variant={seededCount > 0 ? "amber" : "neutral"}
                />
              </View>

              {Platform.OS === "web" ? (
                <div style={{ ...compactTableBoxStyle, maxHeight: 320, overflowY: "auto" }}>
                  <table style={compactTableStyle}>
                    <thead>
                      <tr style={compactTheadRowStyle}>
                        <th style={{ ...compactThStyle, width: hasMatches ? 84 : 184 }}>
                          Seed
                        </th>
                        <th style={compactThStyle}>Entrant</th>
                        {hasHandicap ? (
                          <th style={{ ...compactThStyle, width: 76, textAlign: "center" }}>
                            Grade
                          </th>
                        ) : null}
                      </tr>
                    </thead>
                    <tbody>
                      {readyEntrants.map((ent, idx) => {
                        const savedSeedStr =
                          ent.seed !== null && ent.seed !== undefined
                            ? String(ent.seed)
                            : "";
                        const draftVal = seedDrafts[ent.id] ?? savedSeedStr;
                        const isDirty = draftVal.trim() !== savedSeedStr;
                        return (
                          <tr
                            key={ent.id}
                            style={{
                              backgroundColor:
                                idx % 2 === 1 ? "#F8FAFC" : "#FFFFFF",
                              borderBottom: "1px solid #E2E8F0",
                            }}
                          >
                            <td style={compactTdStyle}>
                              {hasMatches ? (
                                ent.seed ? (
                                  <span
                                    style={{
                                      display: "inline-block",
                                      padding: "2px 7px",
                                      borderRadius: 4,
                                      fontSize: 11,
                                      fontWeight: 800,
                                      backgroundColor: "#FEF3C7",
                                      color: "#92400E",
                                    }}
                                  >
                                    Seed {ent.seed}
                                  </span>
                                ) : (
                                  <span style={{ color: "#94A3B8" }}>—</span>
                                )
                              ) : (
                                <div
                                  style={{
                                    display: "flex",
                                    alignItems: "center",
                                    gap: 5,
                                  }}
                                >
                                  <input
                                    type="number"
                                    min={1}
                                    value={draftVal}
                                    placeholder="—"
                                    disabled={updateEntrantSeedMutation.isPending}
                                    onChange={(e) =>
                                      setSeedDrafts((prev) => ({
                                        ...prev,
                                        [ent.id]: e.target.value,
                                      }))
                                    }
                                    onKeyDown={(e) => {
                                      if (e.key === "Enter") {
                                        updateEntrantSeedMutation.mutate({
                                          entrantId: ent.id,
                                          rawSeed: draftVal,
                                        });
                                      }
                                    }}
                                    style={{
                                      boxSizing: "border-box",
                                      width: 58,
                                      fontSize: 12,
                                      fontWeight: 700,
                                      padding: "3px 6px",
                                      borderRadius: 4,
                                      border: "1px solid #CBD5E1",
                                      backgroundColor: "#FFFFFF",
                                      color: "#0F172A",
                                    }}
                                  />
                                  {isDirty ? (
                                    <button
                                      type="button"
                                      disabled={updateEntrantSeedMutation.isPending}
                                      onClick={() =>
                                        updateEntrantSeedMutation.mutate({
                                          entrantId: ent.id,
                                          rawSeed: draftVal,
                                        })
                                      }
                                      style={{
                                        ...miniTableBtnStyle,
                                        backgroundColor: theme.primary,
                                        borderColor: theme.primary,
                                        color: "#FFFFFF",
                                        cursor: "pointer",
                                      }}
                                    >
                                      Save
                                    </button>
                                  ) : null}
                                  {ent.seed !== null && ent.seed !== undefined ? (
                                    <button
                                      type="button"
                                      disabled={updateEntrantSeedMutation.isPending}
                                      onClick={() =>
                                        updateEntrantSeedMutation.mutate({
                                          entrantId: ent.id,
                                          rawSeed: "",
                                        })
                                      }
                                      style={{
                                        ...miniTableBtnStyle,
                                        cursor: "pointer",
                                      }}
                                    >
                                      Clear
                                    </button>
                                  ) : null}
                                </div>
                              )}
                            </td>
                            <td
                              style={{
                                ...compactTdStyle,
                                fontWeight: 700,
                                color: "#0F172A",
                              }}
                            >
                              {ent.display_label}
                            </td>
                            {hasHandicap ? (
                              <td
                                style={{
                                  ...compactTdStyle,
                                  textAlign: "center",
                                  fontWeight: 700,
                                  color: "#475569",
                                }}
                              >
                                {ent.effective_grade || "TBC"}
                              </td>
                            ) : null}
                          </tr>
                        );
                      })}
                    </tbody>
                  </table>
                </div>
              ) : (
                <View style={styles.list}>
                  {readyEntrants.map((ent) => (
                    <View key={ent.id} style={styles.pairedRow}>
                      <Text style={styles.pairedTitle}>{ent.display_label}</Text>
                      {ent.seed ? (
                        <Badge label={`Seed ${ent.seed}`} variant="amber" />
                      ) : null}
                    </View>
                  ))}
                </View>
              )}
            </Card>
          ) : null}

          {/* Knockout Bracket Generator Card */}
          <Card style={styles.panelCard}>
            <Text style={styles.panelTitle}>
              Knockout Bracket — {drawMeta.name}
            </Text>
            <Text style={styles.panelSub}>
              {seededCount > 0
                ? `Places ${readyEntrantsCount} ready entrant(s) (${seededCount} seeded in standard bracket slots with top-seed BYE priority) into a ${
                    readyEntrantsCount >= 2 ? `${bracketSize}-slot ` : ""
                  }knockout tree, balances remaining BYEs, and auto-advances BYE winners into Round 2.`
                : `Randomly places ${readyEntrantsCount} ready entrant(s) into a ${
                    readyEntrantsCount >= 2 ? `${bracketSize}-slot ` : ""
                  }knockout tree, spreads BYEs across halves, and auto-advances BYE winners into Round 2.`}
            </Text>

            <View style={styles.kpiRow}>
              <Badge
                label={`${readyEntrantsCount} Ready Entrants`}
                variant="navy"
              />
              {seededCount > 0 ? (
                <Badge label={`${seededCount} Seeded`} variant="amber" />
              ) : null}
              <Badge
                label={
                  readyEntrantsCount >= 2
                    ? `${bracketSize}-Draw (${byesNeeded} BYEs)`
                    : "Need ≥ 2 Ready"
                }
                variant="blue"
              />
              <Badge
                label={`${matches.length} Matches Created`}
                variant={matches.length > 0 ? "green" : "neutral"}
              />
            </View>

            {drawMeta.is_doubles && unpairedEntrants.length > 0 ? (
              <Pressable
                onPress={() => setIgnoreUnpaired((prev) => !prev)}
                style={styles.toggleRow}
              >
                <Ionicons
                  name={ignoreUnpaired ? "checkbox" : "square-outline"}
                  size={18}
                  color={colors.navy}
                />
                <Text style={styles.toggleText}>
                  Ignore {unpairedEntrants.length} unpaired player(s) and generate
                  bracket from paired teams only
                </Text>
              </Pressable>
            ) : null}

            <View style={styles.actionRow}>
              {!hasMatches ? (
                <Button
                  label="Generate Knockout Bracket"
                  size="sm"
                  disabled={readyEntrantsCount < 2}
                  loading={generateBracketMutation.isPending}
                  onPress={() => generateBracketMutation.mutate(false)}
                />
              ) : !hasPlayedMatches ? (
                <Button
                  label="Regenerate Unplayed Bracket"
                  size="sm"
                  variant="outline"
                  disabled={readyEntrantsCount < 2}
                  loading={generateBracketMutation.isPending}
                  onPress={() => generateBracketMutation.mutate(true)}
                />
              ) : (
                <Badge
                  label="Played results recorded — bracket locked"
                  variant="amber"
                />
              )}

              {hasMatches ? (
                <Button
                  label="View Bracket on Public Page →"
                  size="sm"
                  variant="secondary"
                  onPress={() =>
                    router.push(
                      `/competitions/${encodeURIComponent(
                        competitionSlug
                      )}/${year}/${encodeURIComponent(drawMeta.slug)}` as never
                    )
                  }
                />
              ) : null}
            </View>

            {/* Round Play-By Dates Schedule Table */}
            {rounds.length > 0 ? (
              <View style={styles.sectionBlock}>
                <View style={styles.scheduleHeaderRow}>
                  <Text style={styles.sectionHeading}>
                    Round Play-By Dates
                  </Text>
                  {edition.start_date ||
                  edition.end_date ||
                  edition.finals_date ? (
                    <Text style={styles.windowHint}>
                      Window: {edition.start_date || "?"} →{" "}
                      {edition.end_date || "?"}
                      {edition.finals_date
                        ? ` · Finals: ${edition.finals_date}`
                        : ""}
                    </Text>
                  ) : null}
                </View>

                {Platform.OS === "web" ? (
                  <div style={compactTableBoxStyle}>
                    <table style={compactTableStyle}>
                      <thead>
                        <tr style={compactTheadRowStyle}>
                          <th style={compactThStyle}>Round</th>
                          <th style={{ ...compactThStyle, width: 72, textAlign: "center" }}>
                            Matches
                          </th>
                          <th style={{ ...compactThStyle, width: 158 }}>
                            Play By
                          </th>
                          <th style={{ ...compactThStyle, width: 150 }} />
                        </tr>
                      </thead>
                      <tbody>
                        {rounds.map((r, idx) => {
                          const dateVal =
                            roundDateDrafts[r.id] ?? r.deadline_date ?? "";
                          return (
                            <tr
                              key={r.id}
                              style={{
                                backgroundColor:
                                  idx % 2 === 1 ? "#F8FAFC" : "#FFFFFF",
                                borderBottom: "1px solid #E2E8F0",
                              }}
                            >
                              <td style={{ ...compactTdStyle, fontWeight: 700, color: "#0F172A" }}>
                                {r.name}
                              </td>
                              <td style={{ ...compactTdStyle, textAlign: "center", color: "#475569" }}>
                                {r.matches_count}
                              </td>
                              <td style={compactTdStyle}>
                                <input
                                  type="date"
                                  value={dateVal}
                                  disabled={updateRoundMutation.isPending}
                                  onChange={(e) => {
                                    const v = e.target.value;
                                    setRoundDateDrafts((prev) => ({
                                      ...prev,
                                      [r.id]: v,
                                    }));
                                    updateRoundMutation.mutate({
                                      roundId: r.id,
                                      deadlineDate: v,
                                    });
                                  }}
                                  style={scheduleDateInputStyle}
                                />
                              </td>
                              <td style={{ ...compactTdStyle, textAlign: "right" }}>
                                <button
                                  type="button"
                                  disabled={
                                    !dateVal || updateRoundMutation.isPending
                                  }
                                  onClick={() =>
                                    updateRoundMutation.mutate({
                                      roundId: r.id,
                                      deadlineDate: dateVal,
                                      applyToAll: true,
                                    })
                                  }
                                  style={{
                                    ...miniTableBtnStyle,
                                    opacity: !dateVal ? 0.45 : 1,
                                    cursor: !dateVal ? "default" : "pointer",
                                  }}
                                >
                                  Apply to all{" "}
                                  {drawMeta.is_plate ? "Plate" : "Main"}
                                </button>
                              </td>
                            </tr>
                          );
                        })}
                      </tbody>
                    </table>
                  </div>
                ) : (
                  <View style={styles.list}>
                    {rounds.map((r) => {
                      const dateVal =
                        roundDateDrafts[r.id] ?? r.deadline_date ?? "";
                      return (
                        <View key={r.id} style={styles.pairedRow}>
                          <Text style={styles.pairedTitle}>{r.name}</Text>
                          <TextInput
                            value={dateVal}
                            onChangeText={(txt) =>
                              setRoundDateDrafts((prev) => ({
                                ...prev,
                                [r.id]: txt,
                              }))
                            }
                            onBlur={() =>
                              updateRoundMutation.mutate({
                                roundId: r.id,
                                deadlineDate: dateVal,
                              })
                            }
                            placeholder="YYYY-MM-DD"
                            style={styles.nativeDateInput}
                          />
                        </View>
                      );
                    })}
                  </View>
                )}
              </View>
            ) : null}
          </Card>

          {/* Plate Draw Builder Card (Main draws with bracket matches) */}
          {!drawMeta.is_plate && hasMatches ? (
            <Card style={styles.panelCard}>
              <View style={styles.headerRow}>
                <View style={{ flex: 1, gap: 3 }}>
                  <Text style={styles.panelTitle}>
                    Plate Draw — {drawMeta.name} Plate
                  </Text>
                  <Text style={styles.panelSub}>
                    Auto-builds Plate from Main R1 losers plus R1 BYE recipients
                    if they lose their R2 first match. Unplayed feeders show as{" "}
                    “X or Y” or “X (if loses R2)” in Plate Round 1 and resolve
                    live when Main results come in.
                  </Text>
                </View>
              </View>

              {platePreviewQuery.isLoading ? (
                <LoadingState label="Checking Plate qualifiers & feeder matches..." />
              ) : platePreviewQuery.error ? (
                <Text style={{ color: colors.danger, fontSize: 13 }}>
                  {(platePreviewQuery.error as Error).message}
                </Text>
              ) : platePreviewQuery.data ? (() => {
                const pv = platePreviewQuery.data;
                const includedCount = pv.candidates.filter(
                  (c: OrganiserPlateCandidateOut) =>
                    plateSelectionOverrides[c.slot_key] ?? c.default_included
                ).length;
                return (
                  <>
                    <View style={styles.kpiRow}>
                      <Badge
                        label={`${pv.confirmed_count} Confirmed`}
                        variant="green"
                      />
                      {pv.conditional_either_count > 0 ? (
                        <Badge
                          label={`${pv.conditional_either_count} "X or Y"`}
                          variant="amber"
                        />
                      ) : null}
                      {pv.conditional_single_count > 0 ? (
                        <Badge
                          label={`${pv.conditional_single_count} "If Loses R2"`}
                          variant="blue"
                        />
                      ) : null}
                      <Badge
                        label={
                          pv.projected_draw_size >= 2
                            ? `${pv.projected_draw_size}-Draw (${pv.projected_byes_count} BYEs)`
                            : "Need ≥ 2 Entrants"
                        }
                        variant="navy"
                      />
                    </View>

                    {pv.conditional_exceeds_r1_slots ? (
                      <View style={styles.warnBanner}>
                        <Text style={styles.warnText}>
                          More conditional feeder slots (
                          {pv.conditional_either_count +
                            pv.conditional_single_count}
                          ) than active Plate Round 1 slots ({pv.active_r1_slots}
                          ). Wait for more Main R1 results or uncheck dropouts so
                          conditional slots don’t sit on R1 BYEs.
                        </Text>
                      </View>
                    ) : null}

                    {Platform.OS === "web" && pv.candidates.length > 0 ? (
                      <div style={{ ...compactTableBoxStyle, maxHeight: 340, overflowY: "auto" }}>
                        <table style={compactTableStyle}>
                          <thead>
                            <tr style={compactTheadRowStyle}>
                              <th style={{ ...compactThStyle, width: 34, textAlign: "center" }}>
                                In
                              </th>
                              <th style={compactThStyle}>Plate Entrant / Slot</th>
                              <th style={compactThStyle}>Main Draw Source</th>
                              {hasHandicap ? (
                                <th style={{ ...compactThStyle, width: 58, textAlign: "center" }}>
                                  Grade
                                </th>
                              ) : null}
                              <th style={{ ...compactThStyle, width: 108 }}>
                                Status
                              </th>
                            </tr>
                          </thead>
                          <tbody>
                            {pv.candidates.map((c, idx) => {
                              const included =
                                plateSelectionOverrides[c.slot_key] ??
                                c.default_included;
                              const isWo = c.main_outcome_type === "walkover";
                              const badgeBg =
                                c.kind === "confirmed"
                                  ? "#DCFCE7"
                                  : c.kind === "conditional_single"
                                  ? "#DBEAFE"
                                  : "#FEF3C7";
                              const badgeFg =
                                c.kind === "confirmed"
                                  ? "#166534"
                                  : c.kind === "conditional_single"
                                  ? "#1E40AF"
                                  : "#92400E";
                              const statusTxt =
                                c.kind === "confirmed"
                                  ? "Confirmed"
                                  : c.kind === "conditional_single"
                                  ? "If loses R2"
                                  : "Pending match";
                              return (
                                <tr
                                  key={c.slot_key}
                                  style={{
                                    backgroundColor:
                                      idx % 2 === 1 ? "#F8FAFC" : "#FFFFFF",
                                    borderBottom: "1px solid #E2E8F0",
                                    opacity: included ? 1 : 0.45,
                                  }}
                                >
                                  <td style={{ ...compactTdStyle, textAlign: "center" }}>
                                    <input
                                      type="checkbox"
                                      checked={included}
                                      onChange={(e) =>
                                        setPlateSelectionOverrides((prev) => ({
                                          ...prev,
                                          [c.slot_key]: e.target.checked,
                                        }))
                                      }
                                    />
                                  </td>
                                  <td style={{ ...compactTdStyle, fontWeight: 700, color: "#0F172A" }}>
                                    {c.display_label}
                                  </td>
                                  <td style={{ ...compactTdStyle, color: "#475569" }}>
                                    {c.detail}
                                    {c.plate_opt_out ? (
                                      <span
                                        style={{
                                          marginLeft: 6,
                                          fontSize: 10,
                                          fontWeight: 800,
                                          padding: "1px 5px",
                                          borderRadius: 4,
                                          backgroundColor: "#FEE2E2",
                                          color: "#991B1B",
                                        }}
                                      >
                                        Opted out
                                      </span>
                                    ) : null}
                                    {isWo ? (
                                      <span
                                        style={{
                                          marginLeft: 6,
                                          fontSize: 10,
                                          fontWeight: 800,
                                          padding: "1px 5px",
                                          borderRadius: 4,
                                          backgroundColor: "#FEF3C7",
                                          color: "#92400E",
                                        }}
                                      >
                                        WO
                                      </span>
                                    ) : null}
                                  </td>
                                  {hasHandicap ? (
                                    <td style={{ ...compactTdStyle, textAlign: "center", fontWeight: 700 }}>
                                      {c.effective_grade || "—"}
                                    </td>
                                  ) : null}
                                  <td style={compactTdStyle}>
                                    <span
                                      style={{
                                        display: "inline-block",
                                        padding: "2px 6px",
                                        borderRadius: 4,
                                        fontSize: 11,
                                        fontWeight: 700,
                                        backgroundColor: badgeBg,
                                        color: badgeFg,
                                        whiteSpace: "nowrap",
                                      }}
                                    >
                                      {statusTxt}
                                    </span>
                                  </td>
                                </tr>
                              );
                            })}
                          </tbody>
                        </table>
                      </div>
                    ) : null}

                    <View style={styles.actionRow}>
                      {!pv.existing_plate_slug ||
                      pv.existing_plate_matches_count === 0 ? (
                        <Button
                          label={`Generate Plate Draw (${includedCount})`}
                          size="sm"
                          disabled={includedCount < 2}
                          loading={generatePlateMutation.isPending}
                          onPress={() => generatePlateMutation.mutate(false)}
                        />
                      ) : !pv.existing_plate_has_played_matches ? (
                        <Button
                          label={`Regenerate Unplayed Plate (${includedCount})`}
                          size="sm"
                          variant="outline"
                          disabled={includedCount < 2}
                          loading={generatePlateMutation.isPending}
                          onPress={() => generatePlateMutation.mutate(true)}
                        />
                      ) : (
                        <Badge
                          label="Plate has played results — bracket locked"
                          variant="amber"
                        />
                      )}

                      {pv.existing_plate_slug ? (
                        <Button
                          label={`Open ${pv.existing_plate_name || "Plate Draw"} →`}
                          size="sm"
                          variant="secondary"
                          onPress={() =>
                            setSelectedDrawSlug(pv.existing_plate_slug!)
                          }
                        />
                      ) : null}
                    </View>
                  </>
                );
              })() : null}
            </Card>
          ) : null}

          {/* Plate Entrants & Feeder Status Table (when viewing a Plate draw) */}
          {drawMeta.is_plate && nonByeEntrants.length > 0 && Platform.OS === "web" ? (
            <Card style={styles.panelCard}>
              <Text style={styles.panelTitle}>
                Plate Entrants &amp; Feeders ({nonByeEntrants.length})
              </Text>
              <div style={compactTableBoxStyle}>
                <table style={compactTableStyle}>
                  <thead>
                    <tr style={compactTheadRowStyle}>
                      <th style={compactThStyle}>Plate Slot / Entrant</th>
                      {hasHandicap ? (
                        <th style={{ ...compactThStyle, width: 64, textAlign: "center" }}>
                          Grade
                        </th>
                      ) : null}
                      <th style={{ ...compactThStyle, width: 120 }}>Feeder</th>
                    </tr>
                  </thead>
                  <tbody>
                    {nonByeEntrants.map((ent, idx) => (
                      <tr
                        key={ent.id}
                        style={{
                          backgroundColor: idx % 2 === 1 ? "#F8FAFC" : "#FFFFFF",
                          borderBottom: "1px solid #E2E8F0",
                        }}
                      >
                        <td style={{ ...compactTdStyle, fontWeight: 700, color: "#0F172A" }}>
                          {ent.display_label}
                        </td>
                        {hasHandicap ? (
                          <td style={{ ...compactTdStyle, textAlign: "center", fontWeight: 700 }}>
                            {ent.effective_grade || "—"}
                          </td>
                        ) : null}
                        <td style={compactTdStyle}>
                          <span
                            style={{
                              display: "inline-block",
                              padding: "2px 6px",
                              borderRadius: 4,
                              fontSize: 11,
                              fontWeight: 700,
                              backgroundColor: ent.is_pending_feeder
                                ? "#FEF3C7"
                                : "#DCFCE7",
                              color: ent.is_pending_feeder
                                ? "#92400E"
                                : "#166534",
                            }}
                          >
                            {ent.is_pending_feeder ? "Pending Main" : "Confirmed"}
                          </span>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </Card>
          ) : null}
        </>
      )}
    </View>
  );
}

const styles = StyleSheet.create({
  container: {
    gap: spacing.md,
  },
  noticeCard: {
    flexDirection: "row",
    alignItems: "center",
    justifyContent: "space-between",
    gap: spacing.sm,
    paddingVertical: spacing.sm,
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
  drawScrollRow: {
    flexDirection: "row",
    gap: 8,
    paddingVertical: 2,
  },
  drawPill: {
    paddingHorizontal: 12,
    paddingVertical: 8,
    borderRadius: radii.md,
    borderWidth: 1,
    borderColor: colors.borderStrong,
    backgroundColor: colors.surface,
  },
  drawPillText: {
    fontSize: 13,
    fontWeight: "700",
    color: colors.textSecondary,
  },
  drawPillTextActive: {
    color: colors.white,
  },
  panelCard: {
    gap: spacing.sm,
    padding: spacing.md,
  },
  headerRow: {
    flexDirection: "row",
    justifyContent: "space-between",
    gap: spacing.sm,
  },
  panelTitle: {
    fontSize: 16,
    fontWeight: "800",
    color: colors.text,
  },
  panelSub: {
    fontSize: 13,
    color: colors.textMuted,
  },
  kpiRow: {
    flexDirection: "row",
    flexWrap: "wrap",
    gap: spacing.xs,
  },
  warnBanner: {
    padding: spacing.sm,
    borderRadius: radii.sm,
    backgroundColor: colors.incompleteBg,
    borderWidth: 1,
    borderColor: "#FDE68A",
  },
  warnText: {
    fontSize: 12,
    fontWeight: "700",
    color: "#92400E",
  },
  actionRow: {
    flexDirection: "row",
    flexWrap: "wrap",
    gap: spacing.sm,
    alignItems: "center",
  },
  sectionBlock: {
    gap: spacing.sm,
    borderTopWidth: 1,
    borderTopColor: colors.border,
    paddingTop: spacing.md,
  },
  sectionHeading: {
    fontSize: 14,
    fontWeight: "800",
    color: colors.text,
  },
  mixedPoolsWrap: {
    gap: spacing.md,
  },
  subPool: {
    gap: 6,
  },
  subPoolTitle: {
    fontSize: 12,
    fontWeight: "700",
    color: colors.textSecondary,
    textTransform: "uppercase",
  },
  subPoolTitleWarn: {
    fontSize: 12,
    fontWeight: "700",
    color: colors.incompleteText,
  },
  poolGrid: {
    flexDirection: "row",
    flexWrap: "wrap",
    gap: 8,
  },
  poolChip: {
    paddingHorizontal: 10,
    paddingVertical: 7,
    borderRadius: radii.sm,
    borderWidth: 1,
    borderColor: colors.borderStrong,
    backgroundColor: colors.surfaceMuted,
  },
  poolChipSelected: {
    backgroundColor: colors.navy,
    borderColor: colors.navy,
  },
  poolChipText: {
    fontSize: 12,
    fontWeight: "700",
    color: colors.text,
  },
  poolChipTextSelected: {
    color: colors.white,
  },
  unknownGenderCard: {
    padding: spacing.sm,
    borderRadius: radii.sm,
    borderWidth: 1,
    borderColor: "#FDE68A",
    backgroundColor: colors.incompleteBg,
    gap: 6,
  },
  poolCardName: {
    fontSize: 13,
    fontWeight: "700",
    color: colors.text,
  },
  genderRow: {
    flexDirection: "row",
    gap: 6,
  },
  miniPill: {
    paddingHorizontal: 9,
    paddingVertical: 5,
    borderRadius: radii.sm,
    borderWidth: 1,
    borderColor: colors.borderStrong,
    backgroundColor: colors.surface,
  },
  miniPillText: {
    fontSize: 12,
    fontWeight: "700",
    color: colors.navy,
  },
  list: {
    gap: spacing.xs,
  },
  pairedRow: {
    flexDirection: "row",
    flexWrap: "wrap",
    alignItems: "center",
    justifyContent: "space-between",
    gap: spacing.sm,
    padding: spacing.sm,
    borderRadius: radii.md,
    borderWidth: 1,
    borderColor: colors.border,
    backgroundColor: colors.bg,
  },
  badgeLine: {
    flexDirection: "row",
    flexWrap: "wrap",
    alignItems: "center",
    gap: 8,
  },
  pairedTitle: {
    fontSize: 14,
    fontWeight: "800",
    color: colors.text,
  },
  pairedSub: {
    fontSize: 12,
    color: colors.textMuted,
  },
  toggleRow: {
    flexDirection: "row",
    alignItems: "center",
    gap: 8,
  },
  toggleText: {
    fontSize: 13,
    fontWeight: "700",
    color: colors.text,
  },
  parentNavRow: {
    flexDirection: "row",
    alignItems: "center",
    gap: 8,
  },
  backToMainBtn: {
    paddingHorizontal: 10,
    paddingVertical: 5,
    borderRadius: radii.sm,
    borderWidth: 1,
    borderColor: colors.borderStrong,
    backgroundColor: colors.surface,
  },
  backToMainText: {
    fontSize: 12,
    fontWeight: "700",
    color: colors.navy,
  },
  scheduleHeaderRow: {
    flexDirection: "row",
    flexWrap: "wrap",
    alignItems: "center",
    justifyContent: "space-between",
    gap: 8,
  },
  windowHint: {
    fontSize: 12,
    fontWeight: "600",
    color: colors.textMuted,
  },
  nativeDateInput: {
    borderWidth: 1,
    borderColor: colors.borderStrong,
    borderRadius: radii.sm,
    paddingHorizontal: 8,
    paddingVertical: 4,
    fontSize: 12,
    minWidth: 112,
    backgroundColor: colors.surface,
    color: colors.text,
  },
});

const compactTableBoxStyle: React.CSSProperties = {
  overflowX: "auto",
  width: "100%",
  border: "1px solid #E2E8F0",
  borderRadius: 6,
};

const compactTableStyle: React.CSSProperties = {
  width: "100%",
  borderCollapse: "collapse",
  fontSize: 12,
  fontFamily: "system-ui, -apple-system, sans-serif",
};

const compactTheadRowStyle: React.CSSProperties = {
  backgroundColor: "#F1F5F9",
  borderBottom: "2px solid #CBD5E1",
};

const compactThStyle: React.CSSProperties = {
  textAlign: "left",
  padding: "6px 8px",
  fontSize: 11,
  fontWeight: 800,
  color: "#475569",
  textTransform: "uppercase",
  whiteSpace: "nowrap",
};

const compactTdStyle: React.CSSProperties = {
  padding: "4px 8px",
  verticalAlign: "middle",
};

const scheduleDateInputStyle: React.CSSProperties = {
  boxSizing: "border-box",
  width: "100%",
  fontSize: 12,
  fontWeight: 600,
  padding: "3px 6px",
  borderRadius: 4,
  border: "1px solid #CBD5E1",
  backgroundColor: "#FFFFFF",
  color: "#0F172A",
  fontFamily: "system-ui, -apple-system, sans-serif",
};

const miniTableBtnStyle: React.CSSProperties = {
  fontSize: 11,
  fontWeight: 700,
  padding: "3px 8px",
  borderRadius: 4,
  border: "1px solid #CBD5E1",
  backgroundColor: "#FFFFFF",
  color: "#1E293B",
  whiteSpace: "nowrap",
};
