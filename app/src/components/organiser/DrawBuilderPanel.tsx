import { Ionicons } from "@expo/vector-icons";
import { useMutation, useQuery } from "@tanstack/react-query";
import { useRouter } from "expo-router";
import React, { useEffect, useMemo, useState } from "react";
import { Pressable, ScrollView, StyleSheet, Text, View } from "react-native";

import { apiClient, extractApiError } from "../../api/client";
import type {
  OrganiserDrawEntrantOptionOut,
  OrganiserDrawMetaOut,
} from "../../api/types";
import { BROOKSIDE_THEME } from "../../theme/competitionThemes";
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
  draws,
  onWorkspaceChanged,
  onOpenMixedRatings,
}: {
  year: number;
  competitionSlug: string;
  draws: OrganiserDrawMetaOut[];
  onWorkspaceChanged: () => void;
  onOpenMixedRatings: () => void;
}) {
  const router = useRouter();
  const [selectedDrawSlug, setSelectedDrawSlug] = useState<string>(() =>
    pickDefaultDrawSlug(draws)
  );
  const [selectedUnpairedIds, setSelectedUnpairedIds] = useState<number[]>([]);
  const [ignoreUnpaired, setIgnoreUnpaired] = useState<boolean>(false);
  const [notice, setNotice] = useState<{
    type: "ok" | "err";
    text: string;
  } | null>(null);

  useEffect(() => {
    setSelectedUnpairedIds([]);
    setIgnoreUnpaired(false);
    if (draws.length > 0 && !draws.some((d) => d.slug === selectedDrawSlug)) {
      setSelectedDrawSlug(pickDefaultDrawSlug(draws));
    }
  }, [year, draws, selectedDrawSlug]);

  const drawQuery = useQuery({
    queryKey: ["organiser-draw-builder", year, selectedDrawSlug],
    enabled: Boolean(selectedDrawSlug),
    queryFn: async () => {
      const { data, error } = await apiClient.GET(
        "/v1/competitions/organiser/brookside/{year}/draws/{draw_slug}/matches/",
        {
          params: { path: { year, draw_slug: selectedDrawSlug } },
        }
      );
      if (error || !data) {
        throw new Error(extractApiError(error, "Could not load draw data."));
      }
      return data;
    },
  });

  const drawMeta = drawQuery.data?.draw;
  const entrants = drawQuery.data?.entrants ?? [];
  const matches = drawQuery.data?.matches ?? [];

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

  const hasMatches = matches.length > 0;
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

  const randomPairMutation = useMutation({
    mutationFn: async (resetExisting: boolean) => {
      const { data, error } = await apiClient.POST(
        "/v1/competitions/organiser/brookside/{year}/draws/{draw_slug}/pair-random/",
        {
          params: { path: { year, draw_slug: selectedDrawSlug } },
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
        drawMeta?.gender_category === "mixed"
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
        "/v1/competitions/organiser/brookside/{year}/draws/{draw_slug}/pair-manual/",
        {
          params: { path: { year, draw_slug: selectedDrawSlug } },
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
          res.effective_grade ? ` (Grade ${res.effective_grade})` : ""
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
        "/v1/competitions/organiser/brookside/{year}/draws/{draw_slug}/entrants/{entrant_id}/unpair/",
        {
          params: {
            path: {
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

  const generateBracketMutation = useMutation({
    mutationFn: async (forceReset: boolean) => {
      const { data, error } = await apiClient.POST(
        "/v1/competitions/organiser/brookside/{year}/draws/{draw_slug}/generate-bracket/",
        {
          params: { path: { year, draw_slug: selectedDrawSlug } },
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
        message={`Import signups or add late entries to create draws for Brookside ${year} first.`}
      />
    );
  }

  const readyEntrantsCount = drawMeta?.is_doubles
    ? pairedEntrants.length
    : nonByeEntrants.length;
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
                  backgroundColor: BROOKSIDE_THEME.primary,
                  borderColor: BROOKSIDE_THEME.primary,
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
          {/* Doubles & Mixed Partner Pairing Card */}
          {drawMeta.is_doubles ? (
            <Card style={styles.panelCard}>
              <View style={styles.headerRow}>
                <View style={{ flex: 1, gap: 4 }}>
                  <Text style={styles.panelTitle}>
                    Partner Draw — {drawMeta.name}
                  </Text>
                  <Text style={styles.panelSub}>
                    Brookside entrants sign up as individuals. Run a random
                    partner draw (or tap two players to pair manually). For Mixed
                    Doubles, pairing creates the Mixed pair rows so you can set or
                    adjust their combined Mixed ratings.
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
                <Button
                  label="Random Partner Draw"
                  size="sm"
                  disabled={hasMatches || unpairedEntrants.length < 2}
                  loading={randomPairMutation.isPending}
                  onPress={() => randomPairMutation.mutate(false)}
                />
                {pairedEntrants.length > 0 && !hasMatches ? (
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
                {drawMeta.gender_category === "mixed" &&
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
                                      {ent.display_label} ({grade})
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
                              {ent.display_label} ({grade})
                            </Text>
                          </Pressable>
                        );
                      })}
                    </View>
                  )}
                </View>
              ) : null}

              {/* Paired Teams List */}
              {pairedEntrants.length > 0 ? (
                <View style={styles.sectionBlock}>
                  <Text style={styles.sectionHeading}>
                    Paired Teams ({pairedEntrants.length})
                  </Text>
                  <View style={styles.list}>
                    {pairedEntrants.map((ent) => (
                      <View key={ent.id} style={styles.pairedRow}>
                        <View style={{ flex: 1, gap: 4 }}>
                          <View style={styles.badgeLine}>
                            <Badge
                              label={
                                ent.effective_grade &&
                                ent.effective_grade !== "TBC"
                                  ? `Grade ${ent.effective_grade}`
                                  : "Grade TBC"
                              }
                              variant={
                                ent.effective_grade &&
                                ent.effective_grade !== "TBC"
                                  ? "green"
                                  : "amber"
                              }
                            />
                            <Text style={styles.pairedTitle}>
                              {ent.display_label}
                            </Text>
                          </View>
                          <Text style={styles.pairedSub}>
                            {ent.members
                              .map(
                                (m) =>
                                  `${m.display_name} (${
                                    m.individual_grade || "TBC"
                                  })`
                              )
                              .join("  +  ")}
                          </Text>
                        </View>
                        {!hasMatches ? (
                          <Button
                            label="Unpair"
                            size="sm"
                            variant="outline"
                            loading={unpairMutation.isPending}
                            onPress={() => unpairMutation.mutate(ent.id)}
                          />
                        ) : null}
                      </View>
                    ))}
                  </View>
                </View>
              ) : null}
            </Card>
          ) : null}

          {/* Knockout Bracket Generator Card */}
          <Card style={styles.panelCard}>
            <Text style={styles.panelTitle}>
              Knockout Bracket — {drawMeta.name}
            </Text>
            <Text style={styles.panelSub}>
              Randomly places {readyEntrantsCount} ready entrant(s) into a{" "}
              {readyEntrantsCount >= 2 ? `${bracketSize}-slot` : ""} knockout
              tree, spreads BYEs across halves, and auto-advances BYE winners into
              Round 2.
            </Text>

            <View style={styles.kpiRow}>
              <Badge
                label={`${readyEntrantsCount} Ready Entrants`}
                variant="navy"
              />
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
          </Card>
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
    gap: spacing.md,
  },
  headerRow: {
    flexDirection: "row",
    justifyContent: "space-between",
    gap: spacing.md,
  },
  panelTitle: {
    fontSize: 18,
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
});
