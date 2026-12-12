import { Ionicons } from "@expo/vector-icons";
import { useMutation, useQuery } from "@tanstack/react-query";
import React, { useEffect, useMemo, useState } from "react";
import {
  ActivityIndicator,
  Modal,
  Pressable,
  ScrollView,
  StyleSheet,
  Text,
  TextInput,
  View,
} from "react-native";

import { apiClient, extractApiError } from "../../api/client";
import type {
  OrganiserCompetitorTeamItemOut,
  OrganiserDrawMetaOut,
  OrganiserEntrantQueueItemOut,
  OrganiserMatchQueueItemOut,
  OrganiserPeopleSearchOptionOut,
  OrganiserRatingRowOut,
} from "../../api/types";
import { BROOKSIDE_THEME } from "../../theme/competitionThemes";
import { colors, radii, spacing } from "../../theme/tokens";
import { Badge, Button, Card, EmptyState, LoadingState } from "../ui";

export type QueueSubTab = "tbc" | "low_new" | "matches" | "team";

const DEFAULT_GRADES = [
  "A",
  "B",
  "C",
  "D",
  "E",
  "F",
  "G",
  "H",
  "J",
  "K",
  "L",
  "M",
  "TBC",
];

const OUTCOME_OPTIONS: readonly { id: string; label: string }[] = [
  { id: "completed", label: "Completed" },
  { id: "walkover", label: "Walkover" },
  { id: "retired", label: "Retired" },
  { id: "default", label: "Default" },
];

const TEAM_TIERS: readonly { label: string; value: number }[] = [
  { label: "T1", value: 1 },
  { label: "T2", value: 2 },
  { label: "T3", value: 3 },
  { label: "T4", value: 4 },
  { label: "T5", value: 5 },
  { label: "T6", value: 6 },
  { label: "Social", value: 0 },
];

function formatIssueReason(reason: string): {
  label: string;
  variant: "amber" | "danger" | "blue" | "neutral";
} {
  switch (reason) {
    case "tbc_placeholder_member":
      return { label: "TBC Player", variant: "danger" };
    case "unlinked_member":
      return { label: "Unlinked Name", variant: "amber" };
    case "awaiting_partner":
      return { label: "Awaiting Partner", variant: "blue" };
    case "missing_mixed_rating":
      return { label: "Missing Mixed Rating", variant: "amber" };
    case "no_members":
      return { label: "No Members", variant: "danger" };
    default:
      return { label: "TBC Grade", variant: "blue" };
  }
}

export function FillInBlanksQueue({
  year,
  initialSubTab = "tbc",
  ratingsReview,
  tbcEntrants,
  matchesQueue,
  missingTeamCompetitors,
  draws,
  gradeScale,
  onWorkspaceChanged,
}: {
  year: number;
  initialSubTab?: QueueSubTab;
  ratingsReview: OrganiserRatingRowOut[];
  tbcEntrants: OrganiserEntrantQueueItemOut[];
  matchesQueue: OrganiserMatchQueueItemOut[];
  missingTeamCompetitors: OrganiserCompetitorTeamItemOut[];
  draws: OrganiserDrawMetaOut[];
  gradeScale?: string[];
  onWorkspaceChanged: () => void;
}) {
  const allGrades = useMemo(
    () => (gradeScale && gradeScale.length > 0 ? [...gradeScale, "TBC"] : DEFAULT_GRADES),
    [gradeScale]
  );

  const [subTab, setSubTab] = useState<QueueSubTab>(initialSubTab);
  useEffect(() => {
    setSubTab(initialSubTab);
  }, [initialSubTab]);

  const [notice, setNotice] = useState<{
    type: "ok" | "err";
    text: string;
  } | null>(null);

  // TBC Entrants edit state
  const [entrantGrades, setEntrantGrades] = useState<Record<number, string>>({});
  const [gradePickerEntrant, setGradePickerEntrant] =
    useState<OrganiserEntrantQueueItemOut | null>(null);
  const [replaceTarget, setReplaceTarget] = useState<{
    entrant: OrganiserEntrantQueueItemOut;
    slot: number;
  } | null>(null);
  const [personQuery, setPersonQuery] = useState("");
  const [newFirstName, setNewFirstName] = useState("");
  const [newLastName, setNewLastName] = useState("");
  const [newGender, setNewGender] = useState("");

  // Low/New review state
  const [lowGrades, setLowGrades] = useState<Record<string, string>>({});
  const [lowReasons, setLowReasons] = useState<Record<string, string>>({});
  const [gradePickerLowRow, setGradePickerLowRow] =
    useState<OrganiserRatingRowOut | null>(null);

  // Matches & Scores state
  const [matchFilter, setMatchFilter] = useState<
    "all_pending" | "unrecorded" | "missing_score" | "browse_draw"
  >("all_pending");
  const [selectedDrawSlug, setSelectedDrawSlug] = useState<string>(
    draws[0]?.slug ?? ""
  );
  const [matchDrafts, setMatchDrafts] = useState<
    Record<
      number,
      {
        winnerId: number | null;
        outcomeType: string;
        rawScore: string;
        playedAt: string;
        propagate: boolean;
      }
    >
  >({});

  useEffect(() => {
    setEntrantGrades({});
    setLowGrades({});
    setLowReasons({});
    setMatchDrafts({});
    if (draws.length > 0 && !draws.some((d) => d.slug === selectedDrawSlug)) {
      setSelectedDrawSlug(draws[0].slug);
    }
  }, [year, draws, selectedDrawSlug]);

  const lowNewRows = useMemo(
    () =>
      ratingsReview.filter((r) => r.confidence === "low" || r.is_new_player),
    [ratingsReview]
  );

  // People search query for TBC slot replacement
  const peopleSearchQuery = useQuery({
    queryKey: ["organiser-people-search", personQuery.trim()],
    enabled: Boolean(replaceTarget && personQuery.trim().length >= 2),
    queryFn: async () => {
      const { data, error } = await apiClient.GET(
        "/v1/competitions/organiser/people/search/",
        {
          params: { query: { q: personQuery.trim(), limit: 15 } },
        }
      );
      if (error || !data) {
        throw new Error(extractApiError(error, "Search failed."));
      }
      return data.options;
    },
  });

  // All matches in selected draw when browsing full draw
  const drawMatchesQuery = useQuery({
    queryKey: ["organiser-draw-matches", year, selectedDrawSlug],
    enabled: Boolean(
      subTab === "matches" && matchFilter === "browse_draw" && selectedDrawSlug
    ),
    queryFn: async () => {
      const { data, error } = await apiClient.GET(
        "/v1/competitions/organiser/brookside/{year}/draws/{draw_slug}/matches/",
        {
          params: { path: { year, draw_slug: selectedDrawSlug } },
        }
      );
      if (error || !data) {
        throw new Error(extractApiError(error, "Could not load draw matches."));
      }
      return data;
    },
  });

  const updateEntrantMutation = useMutation({
    mutationFn: async ({
      entrant,
      effectiveGrade,
      memberSlot,
    }: {
      entrant: OrganiserEntrantQueueItemOut;
      effectiveGrade?: string;
      memberSlot?: {
        slot: number;
        competitor_id?: number | null;
        ladder_player_id?: number | null;
        raw_name?: string;
      };
    }) => {
      const body: Record<string, unknown> = {
        also_save_edition_rating: true,
      };
      if (effectiveGrade !== undefined) {
        body.effective_grade = effectiveGrade;
      }
      if (memberSlot) {
        const merged = entrant.members
          .filter((m) => m.slot !== memberSlot.slot)
          .map((m) => ({
            slot: m.slot,
            competitor_id: m.competitor_id,
            raw_name: m.raw_name,
          }));
        merged.push({
          slot: memberSlot.slot,
          competitor_id: memberSlot.competitor_id ?? null,
          ...(memberSlot.ladder_player_id
            ? { ladder_player_id: memberSlot.ladder_player_id }
            : {}),
          raw_name: memberSlot.raw_name ?? "",
        });
        body.members = merged;
      }

      const { data, error } = await apiClient.PATCH(
        "/v1/competitions/organiser/entrants/{entrant_id}/",
        {
          params: { path: { entrant_id: entrant.entrant_id } },
          body: body as never,
        }
      );
      if (error || !data) {
        throw new Error(extractApiError(error, "Could not update entrant."));
      }
      return data;
    },
    onSuccess: (res) => {
      setReplaceTarget(null);
      setPersonQuery("");
      setNewFirstName("");
      setNewLastName("");
      setNewGender("");
      setNotice({
        type: "ok",
        text: `Updated ${res.display_label} (${res.effective_grade || "TBC"}).`,
      });
      onWorkspaceChanged();
    },
    onError: (err: Error) => {
      setNotice({ type: "err", text: err.message });
    },
  });

  const saveLowRowMutation = useMutation({
    mutationFn: async ({
      row,
      grade,
      overrideReason,
    }: {
      row: OrganiserRatingRowOut;
      grade: string;
      overrideReason: string;
    }) => {
      const { data, error } = await apiClient.PUT(
        "/v1/competitions/organiser/brookside/{year}/ratings/",
        {
          params: { path: { year } },
          body: {
            category: row.category,
            competitor_id:
              row.category === "mixed" ? null : row.competitor?.id ?? null,
            competitor_a_id:
              row.category === "mixed" ? row.competitor_a?.id ?? null : null,
            competitor_b_id:
              row.category === "mixed" ? row.competitor_b?.id ?? null : null,
            grade,
            suggested_grade: row.suggested_grade,
            override_reason: overrideReason,
            notes: row.notes || "",
            sync_draw_entrants: true,
          },
        }
      );
      if (error || !data) {
        throw new Error(extractApiError(error, "Could not save rating."));
      }
      return data;
    },
    onSuccess: (res, vars) => {
      setNotice({
        type: "ok",
        text: `Saved ${vars.row.display_label}: Grade ${res.final_grade}.`,
      });
      onWorkspaceChanged();
    },
    onError: (err: Error) => {
      setNotice({ type: "err", text: err.message });
    },
  });

  const updateCompetitorMutation = useMutation({
    mutationFn: async ({
      competitorId,
      teamTier,
      gender,
    }: {
      competitorId: number;
      teamTier?: number;
      gender?: string;
    }) => {
      const body: Record<string, unknown> = {};
      if (teamTier !== undefined) body.club_team_tier = teamTier;
      if (gender !== undefined) body.gender = gender;
      const { data, error } = await apiClient.PATCH(
        "/v1/competitions/organiser/competitors/{competitor_id}/",
        {
          params: { path: { competitor_id: competitorId } },
          body: body as never,
        }
      );
      if (error || !data) {
        throw new Error(extractApiError(error, "Could not update player."));
      }
      return data;
    },
    onSuccess: (res) => {
      setNotice({
        type: "ok",
        text: `Updated ${res.display_name}.`,
      });
      onWorkspaceChanged();
    },
    onError: (err: Error) => {
      setNotice({ type: "err", text: err.message });
    },
  });

  const updateMatchMutation = useMutation({
    mutationFn: async ({
      matchId,
      winnerId,
      outcomeType,
      rawScore,
      playedAt,
      propagate,
    }: {
      matchId: number;
      winnerId: number | null;
      outcomeType: string;
      rawScore: string;
      playedAt: string;
      propagate: boolean;
    }) => {
      const { data, error } = await apiClient.PATCH(
        "/v1/competitions/organiser/matches/{match_id}/",
        {
          params: { path: { match_id: matchId } },
          body: {
            winner_id: winnerId,
            clear_winner: winnerId === null,
            outcome_type: outcomeType,
            raw_score: rawScore,
            played_at: playedAt.trim() ? playedAt.trim() : null,
            clear_played_at: !playedAt.trim(),
            propagate_to_next_round: propagate,
          },
        }
      );
      if (error || !data) {
        throw new Error(extractApiError(error, "Could not update match."));
      }
      return data;
    },
    onSuccess: (res) => {
      const warnMsg =
        res.score_warnings.length > 0
          ? ` Warnings: ${res.score_warnings.join(" ")}`
          : "";
      const propMsg =
        res.propagated_match_ids.length > 0
          ? ` Advanced winner to ${res.propagated_match_ids.length} downstream match(es).`
          : "";
      setNotice({
        type: "ok",
        text: `Saved ${res.match.draw_name} (${res.match.round_name}).${propMsg}${warnMsg}`,
      });
      onWorkspaceChanged();
      if (matchFilter === "browse_draw") {
        void drawMatchesQuery.refetch();
      }
    },
    onError: (err: Error) => {
      setNotice({ type: "err", text: err.message });
    },
  });

  const visibleMatches = useMemo(() => {
    if (matchFilter === "browse_draw") {
      return drawMatchesQuery.data?.matches ?? [];
    }
    if (matchFilter === "unrecorded") {
      return matchesQueue.filter((m) => m.queue_reason === "unrecorded_winner");
    }
    if (matchFilter === "missing_score") {
      return matchesQueue.filter((m) => m.queue_reason === "missing_score");
    }
    return matchesQueue;
  }, [matchFilter, matchesQueue, drawMatchesQuery.data?.matches]);

  const getMatchDraft = (m: OrganiserMatchQueueItemOut) =>
    matchDrafts[m.match_id] ?? {
      winnerId: m.winner_id ?? null,
      outcomeType: m.outcome_type || "completed",
      rawScore: m.raw_score || "",
      playedAt: m.played_at || "",
      propagate: true,
    };

  const handleSelectReplacement = (opt: OrganiserPeopleSearchOptionOut) => {
    if (!replaceTarget) return;
    updateEntrantMutation.mutate({
      entrant: replaceTarget.entrant,
      memberSlot: {
        slot: replaceTarget.slot,
        competitor_id: opt.competitor_id,
        ladder_player_id: opt.ladder_player_id,
        raw_name: opt.display_name,
      },
    });
  };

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

      {/* 4 Fill-in-the-Blanks Queue Tabs */}
      <View style={styles.queueTabRow}>
        {(
          [
            {
              id: "tbc",
              label: `TBC / Unrated (${tbcEntrants.length})`,
            },
            {
              id: "low_new",
              label: `Low / New Players (${lowNewRows.length})`,
            },
            {
              id: "matches",
              label: `Matches & Scores (${matchesQueue.length})`,
            },
            {
              id: "team",
              label: `Team & Gender (${missingTeamCompetitors.length})`,
            },
          ] as const
        ).map((t) => {
          const active = subTab === t.id;
          return (
            <Pressable
              key={t.id}
              onPress={() => setSubTab(t.id)}
              style={[
                styles.queueTabBtn,
                active && {
                  backgroundColor: BROOKSIDE_THEME.accent,
                  borderColor: BROOKSIDE_THEME.accent,
                },
              ]}
            >
              <Text
                style={[
                  styles.queueTabText,
                  active && styles.queueTabTextActive,
                ]}
              >
                {t.label}
              </Text>
            </Pressable>
          );
        })}
      </View>

      {/* 1. TBC / UNRATED ENTRANTS */}
      {subTab === "tbc" ? (
        tbcEntrants.length === 0 ? (
          <EmptyState
            title="No TBC or Unrated Entrants"
            message={`Every draw entrant in Brookside ${year} has linked members and a concrete grade.`}
          />
        ) : (
          <View style={styles.list}>
            {tbcEntrants.map((ent) => {
              const selectedGrade =
                entrantGrades[ent.entrant_id] ??
                (ent.effective_grade || "TBC");
              const hasSuggested =
                Boolean(ent.suggested_effective_grade) &&
                ent.suggested_effective_grade !== "TBC";
              return (
                <Card key={ent.entrant_id} style={styles.itemCard}>
                  <View style={styles.itemHeader}>
                    <View style={{ flex: 1, gap: 4 }}>
                      <View style={styles.badgeLine}>
                        <Badge label={ent.draw_name} variant="navy" />
                        {ent.issue_reasons.map((reason) => {
                          const meta = formatIssueReason(reason);
                          return (
                            <Badge
                              key={reason}
                              label={meta.label}
                              variant={meta.variant}
                            />
                          );
                        })}
                      </View>
                      <Text style={styles.itemTitle}>{ent.display_label}</Text>
                    </View>

                    <View style={styles.gradeRight}>
                      <Pressable
                        onPress={() => setGradePickerEntrant(ent)}
                        style={styles.gradeSelectBtn}
                      >
                        <Text style={styles.gradeSelectVal}>
                          Grade: {selectedGrade}
                        </Text>
                        <Ionicons
                          name="chevron-down"
                          size={14}
                          color={colors.textMuted}
                        />
                      </Pressable>
                      {hasSuggested ? (
                        <Button
                          label={`Use ${ent.suggested_effective_grade}`}
                          size="sm"
                          variant="secondary"
                          loading={updateEntrantMutation.isPending}
                          onPress={() =>
                            updateEntrantMutation.mutate({
                              entrant: ent,
                              effectiveGrade: ent.suggested_effective_grade,
                            })
                          }
                        />
                      ) : null}
                      <Button
                        label="Save Grade"
                        size="sm"
                        variant="primary"
                        loading={updateEntrantMutation.isPending}
                        onPress={() =>
                          updateEntrantMutation.mutate({
                            entrant: ent,
                            effectiveGrade: selectedGrade,
                          })
                        }
                      />
                    </View>
                  </View>

                  <View style={styles.membersList}>
                    {ent.members.map((m) => (
                      <View key={m.slot} style={styles.memberRow}>
                        <Text style={styles.memberSlot}>Slot {m.slot}:</Text>
                        <Text
                          style={[
                            styles.memberName,
                            (m.is_tbc_placeholder || !m.competitor_id) &&
                              styles.memberNameWarn,
                          ]}
                        >
                          {m.display_name || m.raw_name || "Missing"}
                          {m.is_tbc_placeholder ? " (TBC placeholder)" : ""}
                          {!m.competitor_id ? " (unlinked)" : ""}
                        </Text>
                        {m.competitor_id && !m.is_tbc_placeholder ? (
                          <View style={{ flexDirection: "row", gap: 4 }}>
                            {(["men", "women"] as const).map((gOpt) => {
                              const activeG = m.gender === gOpt;
                              return (
                                <Pressable
                                  key={gOpt}
                                  onPress={() =>
                                    updateCompetitorMutation.mutate({
                                      competitorId: m.competitor_id!,
                                      gender: gOpt,
                                    })
                                  }
                                  style={[
                                    styles.miniPill,
                                    activeG && styles.miniPillActive,
                                  ]}
                                >
                                  <Text
                                    style={[
                                      styles.miniPillText,
                                      activeG && styles.miniPillTextActive,
                                    ]}
                                  >
                                    {gOpt === "men" ? "M" : "W"}
                                  </Text>
                                </Pressable>
                              );
                            })}
                          </View>
                        ) : null}
                        <Button
                          label="Replace / Link Player"
                          size="sm"
                          variant="outline"
                          onPress={() => {
                            setPersonQuery(
                              m.is_tbc_placeholder ? "" : m.raw_name
                            );
                            setReplaceTarget({ entrant: ent, slot: m.slot });
                          }}
                        />
                      </View>
                    ))}
                    {ent.is_doubles && !ent.members.some((m) => m.slot === 2) ? (
                      <View style={styles.memberRow}>
                        <Text style={styles.memberSlot}>Slot 2:</Text>
                        <Text style={[styles.memberName, styles.memberNameWarn]}>
                          Awaiting random partner draw
                        </Text>
                        <Button
                          label="+ Assign Partner"
                          size="sm"
                          variant="secondary"
                          onPress={() => {
                            setPersonQuery("");
                            setReplaceTarget({ entrant: ent, slot: 2 });
                          }}
                        />
                      </View>
                    ) : null}
                  </View>
                </Card>
              );
            })}
          </View>
        )
      ) : null}

      {/* 2. LOW / NEW PLAYERS */}
      {subTab === "low_new" ? (
        lowNewRows.length === 0 ? (
          <EmptyState
            title="No Low-Confidence or New Players"
            message={`All entrants in Brookside ${year} have prior Brookside ratings or sufficient Club Team / Ladder history.`}
          />
        ) : (
          <View style={styles.list}>
            {lowNewRows.map((row) => {
              const grade = lowGrades[row.row_key] ?? row.final_grade;
              const reason = lowReasons[row.row_key] ?? row.override_reason;
              return (
                <Card key={row.row_key} style={styles.itemCard}>
                  <View style={styles.itemHeader}>
                    <View style={{ flex: 1, gap: 4 }}>
                      <View style={styles.badgeLine}>
                        <Badge label={row.category.toUpperCase()} variant="navy" />
                        <Badge
                          label={
                            row.confidence === "low"
                              ? "Low Confidence"
                              : "New Player"
                          }
                          variant={row.confidence === "low" ? "danger" : "amber"}
                        />
                        {row.suggested_grade !== "TBC" ? (
                          <Badge
                            label={`Suggested ${row.suggested_grade}`}
                            variant="blue"
                          />
                        ) : null}
                      </View>
                      <Text style={styles.itemTitle}>{row.display_label}</Text>
                      <Text style={styles.formulaSub}>{row.formula_summary}</Text>
                      {row.adjustment_hints.map((h, i) => (
                        <Text key={i} style={styles.hintLine}>
                          • {h}
                        </Text>
                      ))}
                    </View>
                  </View>

                  {row.competitor ? (
                    <View style={styles.teamPillsRow}>
                      <Text style={styles.slotLabel}>Club Team:</Text>
                      {TEAM_TIERS.map((t) => {
                        const active =
                          row.competitor!.club_team_tier === t.value;
                        return (
                          <Pressable
                            key={t.value}
                            onPress={() =>
                              updateCompetitorMutation.mutate({
                                competitorId: row.competitor!.id,
                                teamTier: t.value,
                              })
                            }
                            style={[
                              styles.miniPill,
                              active && styles.miniPillActive,
                            ]}
                          >
                            <Text
                              style={[
                                styles.miniPillText,
                                active && styles.miniPillTextActive,
                              ]}
                            >
                              {t.label}
                            </Text>
                          </Pressable>
                        );
                      })}
                      <Text style={[styles.slotLabel, { marginLeft: 8 }]}>
                        Gender:
                      </Text>
                      {(["men", "women"] as const).map((gOpt) => {
                        const active = row.competitor!.gender === gOpt;
                        return (
                          <Pressable
                            key={gOpt}
                            onPress={() =>
                              updateCompetitorMutation.mutate({
                                competitorId: row.competitor!.id,
                                gender: gOpt,
                              })
                            }
                            style={[
                              styles.miniPill,
                              active && styles.miniPillActive,
                            ]}
                          >
                            <Text
                              style={[
                                styles.miniPillText,
                                active && styles.miniPillTextActive,
                              ]}
                            >
                              {gOpt === "men" ? "Men" : "Women"}
                            </Text>
                          </Pressable>
                        );
                      })}
                    </View>
                  ) : null}

                  <View style={styles.lowEditRow}>
                    <Pressable
                      onPress={() => setGradePickerLowRow(row)}
                      style={styles.gradeSelectBtn}
                    >
                      <Text style={styles.gradeSelectVal}>Final: {grade}</Text>
                      <Ionicons
                        name="chevron-down"
                        size={14}
                        color={colors.textMuted}
                      />
                    </Pressable>
                    <TextInput
                      value={reason}
                      onChangeText={(txt) =>
                        setLowReasons((prev) => ({
                          ...prev,
                          [row.row_key]: txt,
                        }))
                      }
                      placeholder="Coach note / word-of-mouth rationale..."
                      placeholderTextColor={colors.textMuted}
                      style={styles.inlineInput}
                    />
                    <Button
                      label="Save"
                      size="sm"
                      loading={saveLowRowMutation.isPending}
                      onPress={() =>
                        saveLowRowMutation.mutate({
                          row,
                          grade,
                          overrideReason: reason,
                        })
                      }
                    />
                  </View>
                </Card>
              );
            })}
          </View>
        )
      ) : null}

      {/* 3. MATCHES & SCORES */}
      {subTab === "matches" ? (
        <View style={styles.list}>
          <Card style={styles.filterBarCard}>
            <View style={styles.queueTabRow}>
              {(
                [
                  {
                    id: "all_pending",
                    label: `All Pending (${matchesQueue.length})`,
                  },
                  {
                    id: "unrecorded",
                    label: `Unrecorded Winners (${
                      matchesQueue.filter(
                        (m) => m.queue_reason === "unrecorded_winner"
                      ).length
                    })`,
                  },
                  {
                    id: "missing_score",
                    label: `Missing Scores (${
                      matchesQueue.filter(
                        (m) => m.queue_reason === "missing_score"
                      ).length
                    })`,
                  },
                  { id: "browse_draw", label: "Browse Draw Matches" },
                ] as const
              ).map((f) => {
                const active = matchFilter === f.id;
                return (
                  <Pressable
                    key={f.id}
                    onPress={() => setMatchFilter(f.id)}
                    style={[
                      styles.miniPill,
                      active && {
                        backgroundColor: BROOKSIDE_THEME.primary,
                        borderColor: BROOKSIDE_THEME.primary,
                      },
                    ]}
                  >
                    <Text
                      style={[
                        styles.miniPillText,
                        active && styles.miniPillTextActive,
                      ]}
                    >
                      {f.label}
                    </Text>
                  </Pressable>
                );
              })}
            </View>

            {matchFilter === "browse_draw" && draws.length > 0 ? (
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
                      onPress={() => setSelectedDrawSlug(d.slug)}
                      style={[
                        styles.miniPill,
                        active && styles.miniPillActive,
                      ]}
                    >
                      <Text
                        style={[
                          styles.miniPillText,
                          active && styles.miniPillTextActive,
                        ]}
                      >
                        {d.name} ({d.matches_count})
                      </Text>
                    </Pressable>
                  );
                })}
              </ScrollView>
            ) : null}
          </Card>

          {matchFilter === "browse_draw" && drawMatchesQuery.isLoading ? (
            <LoadingState label="Loading draw matches..." />
          ) : visibleMatches.length === 0 ? (
            <EmptyState
              title="No Matches to Fill In"
              message={`No matches in this filter for Brookside ${year}.`}
            />
          ) : (
            visibleMatches.map((m) => {
              const draft = getMatchDraft(m);
              return (
                <Card key={m.match_id} style={styles.itemCard}>
                  <View style={styles.badgeLine}>
                    <Badge label={m.draw_name} variant="navy" />
                    <Badge label={m.round_name} variant="neutral" />
                    <Badge
                      label={
                        m.queue_reason === "unrecorded_winner"
                          ? "Needs Winner"
                          : m.queue_reason === "missing_score"
                          ? "Missing Score"
                          : m.outcome_type
                      }
                      variant={
                        m.queue_reason === "unrecorded_winner"
                          ? "danger"
                          : m.queue_reason === "missing_score"
                          ? "amber"
                          : "green"
                      }
                    />
                    {m.awaiting_feeder ? (
                      <Badge label="Awaiting Feeder" variant="neutral" />
                    ) : null}
                  </View>

                  {/* Side A / Side B Winner Picker */}
                  <View style={styles.matchSidesRow}>
                    <Pressable
                      disabled={!m.entrant_a_id}
                      onPress={() =>
                        setMatchDrafts((prev) => ({
                          ...prev,
                          [m.match_id]: {
                            ...draft,
                            winnerId:
                              draft.winnerId === m.entrant_a_id
                                ? null
                                : m.entrant_a_id ?? null,
                          },
                        }))
                      }
                      style={[
                        styles.sideSelectBtn,
                        Boolean(
                          draft.winnerId && draft.winnerId === m.entrant_a_id
                        ) && styles.sideSelectBtnWinner,
                      ]}
                    >
                      <Text style={styles.sideLabel}>
                        Side A {m.entrant_a_grade ? `(${m.entrant_a_grade})` : ""}
                      </Text>
                      <Text style={styles.sideName} numberOfLines={2}>
                        {m.entrant_a_label}
                      </Text>
                      {draft.winnerId === m.entrant_a_id && m.entrant_a_id ? (
                        <Text style={styles.winnerTick}>✓ Winner</Text>
                      ) : null}
                    </Pressable>

                    <Text style={styles.vsWord}>vs</Text>

                    <Pressable
                      disabled={!m.entrant_b_id}
                      onPress={() =>
                        setMatchDrafts((prev) => ({
                          ...prev,
                          [m.match_id]: {
                            ...draft,
                            winnerId:
                              draft.winnerId === m.entrant_b_id
                                ? null
                                : m.entrant_b_id ?? null,
                          },
                        }))
                      }
                      style={[
                        styles.sideSelectBtn,
                        Boolean(
                          draft.winnerId && draft.winnerId === m.entrant_b_id
                        ) && styles.sideSelectBtnWinner,
                      ]}
                    >
                      <Text style={styles.sideLabel}>
                        Side B {m.entrant_b_grade ? `(${m.entrant_b_grade})` : ""}
                      </Text>
                      <Text style={styles.sideName} numberOfLines={2}>
                        {m.entrant_b_label}
                      </Text>
                      {draft.winnerId === m.entrant_b_id && m.entrant_b_id ? (
                        <Text style={styles.winnerTick}>✓ Winner</Text>
                      ) : null}
                    </Pressable>
                  </View>

                  {/* Outcome + Score + Date */}
                  <View style={styles.matchInputsRow}>
                    <View style={styles.outcomeRow}>
                      {OUTCOME_OPTIONS.map((o) => {
                        const active = draft.outcomeType === o.id;
                        return (
                          <Pressable
                            key={o.id}
                            onPress={() =>
                              setMatchDrafts((prev) => ({
                                ...prev,
                                [m.match_id]: { ...draft, outcomeType: o.id },
                              }))
                            }
                            style={[
                              styles.miniPill,
                              active && styles.miniPillActive,
                            ]}
                          >
                            <Text
                              style={[
                                styles.miniPillText,
                                active && styles.miniPillTextActive,
                              ]}
                            >
                              {o.label}
                            </Text>
                          </Pressable>
                        );
                      })}
                    </View>

                    <TextInput
                      value={draft.rawScore}
                      onChangeText={(txt) =>
                        setMatchDrafts((prev) => ({
                          ...prev,
                          [m.match_id]: { ...draft, rawScore: txt },
                        }))
                      }
                      placeholder="Score (e.g. 6-4 6-3)"
                      placeholderTextColor={colors.textMuted}
                      style={[styles.inlineInput, { minWidth: 165 }]}
                    />

                    <TextInput
                      value={draft.playedAt}
                      onChangeText={(txt) =>
                        setMatchDrafts((prev) => ({
                          ...prev,
                          [m.match_id]: { ...draft, playedAt: txt },
                        }))
                      }
                      placeholder="YYYY-MM-DD"
                      placeholderTextColor={colors.textMuted}
                      style={[styles.inlineInput, { width: 120, flex: 0 }]}
                    />

                    <Pressable
                      onPress={() =>
                        setMatchDrafts((prev) => ({
                          ...prev,
                          [m.match_id]: {
                            ...draft,
                            propagate: !draft.propagate,
                          },
                        }))
                      }
                      style={styles.propToggle}
                    >
                      <Ionicons
                        name={
                          draft.propagate
                            ? "checkbox"
                            : "square-outline"
                        }
                        size={18}
                        color={colors.navy}
                      />
                      <Text style={styles.propLabel}>Advance winner</Text>
                    </Pressable>

                    <Button
                      label="Save Result"
                      size="sm"
                      loading={
                        updateMatchMutation.isPending &&
                        updateMatchMutation.variables?.matchId === m.match_id
                      }
                      onPress={() =>
                        updateMatchMutation.mutate({
                          matchId: m.match_id,
                          winnerId: draft.winnerId,
                          outcomeType: draft.outcomeType,
                          rawScore: draft.rawScore,
                          playedAt: draft.playedAt,
                          propagate: draft.propagate,
                        })
                      }
                    />
                  </View>
                </Card>
              );
            })
          )}
        </View>
      ) : null}

      {/* 4. TEAM & GENDER */}
      {subTab === "team" ? (
        missingTeamCompetitors.length === 0 ? (
          <EmptyState
            title="All Teams & Genders Populated"
            message={`Every entrant in Brookside ${year} has both a Club Team tier and Men/Women gender recorded.`}
          />
        ) : (
          <View style={styles.list}>
            {missingTeamCompetitors.map((item) => (
              <Card key={item.competitor.id} style={styles.itemCard}>
                <View style={styles.teamRow}>
                  <View style={{ flex: 1, minWidth: 210, gap: 4 }}>
                    <View style={styles.badgeLine}>
                      <Badge
                        label={
                          item.competitor.gender === "women"
                            ? "Women"
                            : item.competitor.gender === "men"
                            ? "Men"
                            : "Gender ?"
                        }
                        variant={
                          item.competitor.gender === "women"
                            ? "blue"
                            : item.competitor.gender === "men"
                            ? "navy"
                            : "amber"
                        }
                      />
                      {item.current_rating ? (
                        <Badge
                          label={`Grade ${item.current_rating}`}
                          variant="neutral"
                        />
                      ) : null}
                      {item.ladder_division ? (
                        <Badge
                          label={`Ladder Div ${item.ladder_division}`}
                          variant="green"
                        />
                      ) : null}
                    </View>
                    <Text style={styles.itemTitle}>
                      {item.competitor.display_name}
                    </Text>
                  </View>

                  <View style={styles.teamActionsCol}>
                    <View style={styles.teamPillsRow}>
                      {TEAM_TIERS.map((t) => {
                        const activeT =
                          item.competitor.club_team_tier === t.value;
                        return (
                          <Pressable
                            key={t.value}
                            onPress={() =>
                              updateCompetitorMutation.mutate({
                                competitorId: item.competitor.id,
                                teamTier: t.value,
                              })
                            }
                            style={[
                              styles.teamAssignPill,
                              activeT && styles.miniPillActive,
                            ]}
                          >
                            <Text
                              style={[
                                styles.teamAssignText,
                                activeT && styles.miniPillTextActive,
                              ]}
                            >
                              {t.label}
                            </Text>
                          </Pressable>
                        );
                      })}
                    </View>
                    <View style={styles.teamPillsRow}>
                      <Text style={styles.slotLabel}>Gender:</Text>
                      {(["women", "men"] as const).map((g) => {
                        const activeG = item.competitor.gender === g;
                        return (
                          <Pressable
                            key={g}
                            onPress={() =>
                              updateCompetitorMutation.mutate({
                                competitorId: item.competitor.id,
                                gender: g,
                              })
                            }
                            style={[
                              styles.miniPill,
                              activeG && styles.miniPillActive,
                            ]}
                          >
                            <Text
                              style={[
                                styles.miniPillText,
                                activeG && styles.miniPillTextActive,
                              ]}
                            >
                              {g === "women" ? "Women" : "Men"}
                            </Text>
                          </Pressable>
                        );
                      })}
                    </View>
                  </View>
                </View>
              </Card>
            ))}
          </View>
        )
      ) : null}

      {/* Grade Picker Modal for TBC Entrants */}
      <Modal
        visible={Boolean(gradePickerEntrant)}
        transparent
        animationType="fade"
        onRequestClose={() => setGradePickerEntrant(null)}
      >
        <Pressable
          style={styles.modalBackdrop}
          onPress={() => setGradePickerEntrant(null)}
        >
          <Pressable style={styles.modalCard} onPress={() => {}}>
            <View style={styles.modalHeader}>
              <Text style={styles.modalTitle}>
                Set Effective Grade — {gradePickerEntrant?.display_label}
              </Text>
              <Pressable onPress={() => setGradePickerEntrant(null)} hitSlop={8}>
                <Ionicons name="close" size={20} color={colors.textSecondary} />
              </Pressable>
            </View>
            <View style={styles.gradeGrid}>
              {allGrades.map((g) => (
                <Pressable
                  key={g}
                  onPress={() => {
                    if (!gradePickerEntrant) return;
                    setEntrantGrades((prev) => ({
                      ...prev,
                      [gradePickerEntrant.entrant_id]: g,
                    }));
                    setGradePickerEntrant(null);
                  }}
                  style={styles.gradeGridCell}
                >
                  <Text style={styles.gradeGridText}>{g}</Text>
                </Pressable>
              ))}
            </View>
          </Pressable>
        </Pressable>
      </Modal>

      {/* Grade Picker Modal for Low / New Players */}
      <Modal
        visible={Boolean(gradePickerLowRow)}
        transparent
        animationType="fade"
        onRequestClose={() => setGradePickerLowRow(null)}
      >
        <Pressable
          style={styles.modalBackdrop}
          onPress={() => setGradePickerLowRow(null)}
        >
          <Pressable style={styles.modalCard} onPress={() => {}}>
            <View style={styles.modalHeader}>
              <Text style={styles.modalTitle}>
                Set Final Grade — {gradePickerLowRow?.display_label}
              </Text>
              <Pressable onPress={() => setGradePickerLowRow(null)} hitSlop={8}>
                <Ionicons name="close" size={20} color={colors.textSecondary} />
              </Pressable>
            </View>
            <View style={styles.gradeGrid}>
              {allGrades.map((g) => (
                <Pressable
                  key={g}
                  onPress={() => {
                    if (!gradePickerLowRow) return;
                    setLowGrades((prev) => ({
                      ...prev,
                      [gradePickerLowRow.row_key]: g,
                    }));
                    setGradePickerLowRow(null);
                  }}
                  style={styles.gradeGridCell}
                >
                  <Text style={styles.gradeGridText}>{g}</Text>
                </Pressable>
              ))}
            </View>
          </Pressable>
        </Pressable>
      </Modal>

      {/* Replace / Link Member Modal */}
      <Modal
        visible={Boolean(replaceTarget)}
        transparent
        animationType="fade"
        onRequestClose={() => setReplaceTarget(null)}
      >
        <Pressable
          style={styles.modalBackdrop}
          onPress={() => setReplaceTarget(null)}
        >
          <Pressable style={styles.modalCard} onPress={() => {}}>
            <View style={styles.modalHeader}>
              <Text style={styles.modalTitle}>
                Assign Player to Slot {replaceTarget?.slot}
              </Text>
              <Pressable onPress={() => setReplaceTarget(null)} hitSlop={8}>
                <Ionicons name="close" size={20} color={colors.textSecondary} />
              </Pressable>
            </View>

            <TextInput
              value={personQuery}
              onChangeText={setPersonQuery}
              placeholder="Search competitor or ladder player..."
              placeholderTextColor={colors.textMuted}
              style={styles.inlineInput}
              autoFocus
            />

            <ScrollView style={styles.searchResultsScroll}>
              {personQuery.trim().length < 2 ? (
                <Text style={styles.mutedHint}>
                  Type at least 2 characters to search club players.
                </Text>
              ) : peopleSearchQuery.isLoading ? (
                <ActivityIndicator size="small" color={colors.navy} />
              ) : (peopleSearchQuery.data ?? []).length === 0 ? (
                <Text style={styles.mutedHint}>
                  No existing player matched. Create a new competitor below.
                </Text>
              ) : (
                (peopleSearchQuery.data ?? []).map((opt) => (
                  <Pressable
                    key={`${opt.kind}-${opt.competitor_id ?? opt.ladder_player_id}`}
                    onPress={() => handleSelectReplacement(opt)}
                    style={styles.searchOptionRow}
                  >
                    <View style={{ flex: 1 }}>
                      <Text style={styles.searchOptionName}>
                        {opt.display_name}
                      </Text>
                      <Text style={styles.searchOptionSub}>
                        {opt.competitor_id
                          ? "Existing Competitor"
                          : "Ladder Player (will link)"}
                        {opt.latest_ladder_div
                          ? ` · Div ${opt.latest_ladder_div}`
                          : ""}
                      </Text>
                    </View>
                    <Ionicons
                      name="checkmark-circle-outline"
                      size={18}
                      color={colors.courtGreen}
                    />
                  </Pressable>
                ))
              )}
            </ScrollView>

            <View style={styles.newPersonBox}>
              <Text style={styles.newPersonTitle}>
                Or Create New Competitor
              </Text>
              <View style={styles.newPersonInputs}>
                <TextInput
                  value={newFirstName}
                  onChangeText={setNewFirstName}
                  placeholder="First name"
                  placeholderTextColor={colors.textMuted}
                  style={styles.inlineInput}
                />
                <TextInput
                  value={newLastName}
                  onChangeText={setNewLastName}
                  placeholder="Last name"
                  placeholderTextColor={colors.textMuted}
                  style={styles.inlineInput}
                />
              </View>
              <View style={styles.teamPillsRow}>
                <Text style={styles.slotLabel}>Gender:</Text>
                {(["men", "women"] as const).map((gOpt) => {
                  const activeG = newGender === gOpt;
                  return (
                    <Pressable
                      key={gOpt}
                      onPress={() => setNewGender(activeG ? "" : gOpt)}
                      style={[styles.miniPill, activeG && styles.miniPillActive]}
                    >
                      <Text
                        style={[
                          styles.miniPillText,
                          activeG && styles.miniPillTextActive,
                        ]}
                      >
                        {gOpt === "men" ? "Men" : "Women"}
                      </Text>
                    </Pressable>
                  );
                })}
              </View>
              <Button
                label="Create & Assign"
                size="sm"
                variant="secondary"
                disabled={!newFirstName.trim()}
                loading={updateEntrantMutation.isPending}
                onPress={async () => {
                  if (!replaceTarget) return;
                  const first = newFirstName.trim();
                  const last = newLastName.trim();
                  if (!first) return;
                  let compId: number | undefined;
                  if (newGender) {
                    const { data } = await apiClient.POST(
                      "/v1/competitions/organiser/competitors/",
                      {
                        body: {
                          first_name: first,
                          last_name: last,
                          gender: newGender,
                          coach_notes: "",
                        },
                      }
                    );
                    if (data?.id) {
                      compId = data.id;
                    }
                  }
                  updateEntrantMutation.mutate({
                    entrant: replaceTarget.entrant,
                    memberSlot: compId
                      ? {
                          slot: replaceTarget.slot,
                          competitor_id: compId,
                          raw_name: `${first} ${last}`.trim(),
                        }
                      : {
                          slot: replaceTarget.slot,
                          raw_name: `${first} ${last}`.trim(),
                        },
                  });
                }}
              />
            </View>
          </Pressable>
        </Pressable>
      </Modal>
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
  queueTabRow: {
    flexDirection: "row",
    flexWrap: "wrap",
    gap: spacing.xs,
  },
  queueTabBtn: {
    paddingHorizontal: 12,
    paddingVertical: 8,
    borderRadius: radii.md,
    borderWidth: 1,
    borderColor: colors.borderStrong,
    backgroundColor: colors.surface,
  },
  queueTabText: {
    fontSize: 13,
    fontWeight: "700",
    color: colors.textSecondary,
  },
  queueTabTextActive: {
    color: colors.white,
  },
  list: {
    gap: spacing.sm,
  },
  itemCard: {
    gap: spacing.md,
    padding: spacing.md,
  },
  itemHeader: {
    flexDirection: "row",
    flexWrap: "wrap",
    justifyContent: "space-between",
    gap: spacing.md,
  },
  badgeLine: {
    flexDirection: "row",
    flexWrap: "wrap",
    alignItems: "center",
    gap: 6,
  },
  itemTitle: {
    fontSize: 16,
    fontWeight: "800",
    color: colors.text,
  },
  formulaSub: {
    fontSize: 12,
    fontWeight: "600",
    color: colors.textSecondary,
  },
  hintLine: {
    fontSize: 12,
    color: colors.textMuted,
  },
  gradeRight: {
    flexDirection: "row",
    flexWrap: "wrap",
    alignItems: "center",
    gap: 8,
  },
  gradeSelectBtn: {
    flexDirection: "row",
    alignItems: "center",
    gap: 6,
    borderWidth: 1,
    borderColor: colors.borderStrong,
    borderRadius: radii.md,
    backgroundColor: colors.bg,
    paddingHorizontal: 10,
    paddingVertical: 7,
  },
  gradeSelectVal: {
    fontSize: 13,
    fontWeight: "800",
    color: colors.text,
  },
  membersList: {
    gap: 6,
    borderTopWidth: 1,
    borderTopColor: colors.border,
    paddingTop: spacing.sm,
  },
  memberRow: {
    flexDirection: "row",
    flexWrap: "wrap",
    alignItems: "center",
    gap: 8,
  },
  memberSlot: {
    fontSize: 12,
    fontWeight: "700",
    color: colors.textMuted,
  },
  memberName: {
    flex: 1,
    fontSize: 14,
    fontWeight: "600",
    color: colors.text,
  },
  memberNameWarn: {
    color: colors.danger,
    fontWeight: "700",
  },
  teamPillsRow: {
    flexDirection: "row",
    flexWrap: "wrap",
    alignItems: "center",
    gap: 6,
  },
  slotLabel: {
    fontSize: 12,
    fontWeight: "700",
    color: colors.textMuted,
  },
  miniPill: {
    paddingHorizontal: 10,
    paddingVertical: 5,
    borderRadius: radii.sm,
    borderWidth: 1,
    borderColor: colors.borderStrong,
    backgroundColor: colors.surfaceMuted,
  },
  miniPillActive: {
    backgroundColor: colors.navy,
    borderColor: colors.navy,
  },
  miniPillText: {
    fontSize: 12,
    fontWeight: "700",
    color: colors.textSecondary,
  },
  miniPillTextActive: {
    color: colors.white,
  },
  lowEditRow: {
    flexDirection: "row",
    flexWrap: "wrap",
    alignItems: "center",
    gap: 8,
  },
  inlineInput: {
    flex: 1,
    minWidth: 180,
    borderWidth: 1,
    borderColor: colors.borderStrong,
    borderRadius: radii.md,
    backgroundColor: colors.bg,
    paddingHorizontal: 10,
    paddingVertical: 7,
    fontSize: 13,
    color: colors.text,
  },
  filterBarCard: {
    padding: spacing.md,
    gap: spacing.sm,
  },
  drawScrollRow: {
    gap: 6,
  },
  matchSidesRow: {
    flexDirection: "row",
    flexWrap: "wrap",
    alignItems: "center",
    gap: spacing.sm,
  },
  sideSelectBtn: {
    flex: 1,
    minWidth: 200,
    padding: spacing.sm,
    borderRadius: radii.md,
    borderWidth: 1,
    borderColor: colors.borderStrong,
    backgroundColor: colors.bg,
    gap: 2,
  },
  sideSelectBtnWinner: {
    backgroundColor: colors.winBg,
    borderColor: "#16A34A",
  },
  sideLabel: {
    fontSize: 11,
    fontWeight: "700",
    color: colors.textMuted,
    textTransform: "uppercase",
  },
  sideName: {
    fontSize: 14,
    fontWeight: "800",
    color: colors.text,
  },
  winnerTick: {
    fontSize: 12,
    fontWeight: "800",
    color: colors.courtGreen,
  },
  vsWord: {
    fontSize: 12,
    fontWeight: "700",
    color: colors.textMuted,
  },
  matchInputsRow: {
    flexDirection: "row",
    flexWrap: "wrap",
    alignItems: "center",
    gap: spacing.sm,
  },
  outcomeRow: {
    flexDirection: "row",
    flexWrap: "wrap",
    gap: 4,
  },
  propToggle: {
    flexDirection: "row",
    alignItems: "center",
    gap: 4,
  },
  propLabel: {
    fontSize: 12,
    fontWeight: "700",
    color: colors.textSecondary,
  },
  teamRow: {
    flexDirection: "row",
    flexWrap: "wrap",
    alignItems: "center",
    justifyContent: "space-between",
    gap: spacing.md,
  },
  teamActionsCol: {
    gap: 6,
  },
  teamAssignPill: {
    paddingHorizontal: 11,
    paddingVertical: 7,
    borderRadius: radii.md,
    borderWidth: 1,
    borderColor: colors.clubBlue,
    backgroundColor: colors.clubBlueSoft,
  },
  teamAssignText: {
    fontSize: 12,
    fontWeight: "800",
    color: colors.navy,
  },
  modalBackdrop: {
    flex: 1,
    backgroundColor: "rgba(15, 23, 42, 0.52)",
    justifyContent: "center",
    alignItems: "center",
    padding: spacing.lg,
  },
  modalCard: {
    width: "100%",
    maxWidth: 480,
    backgroundColor: colors.surface,
    borderRadius: radii.lg,
    padding: spacing.lg,
    gap: spacing.md,
  },
  modalHeader: {
    flexDirection: "row",
    alignItems: "center",
    justifyContent: "space-between",
    gap: spacing.sm,
  },
  modalTitle: {
    flex: 1,
    fontSize: 16,
    fontWeight: "800",
    color: colors.text,
  },
  gradeGrid: {
    flexDirection: "row",
    flexWrap: "wrap",
    gap: spacing.sm,
  },
  gradeGridCell: {
    width: "22%",
    minWidth: 72,
    paddingVertical: 12,
    borderRadius: radii.md,
    borderWidth: 1,
    borderColor: colors.borderStrong,
    backgroundColor: colors.surfaceMuted,
    alignItems: "center",
  },
  gradeGridText: {
    fontSize: 16,
    fontWeight: "800",
    color: colors.text,
  },
  searchResultsScroll: {
    maxHeight: 200,
  },
  mutedHint: {
    fontSize: 13,
    color: colors.textMuted,
    paddingVertical: spacing.sm,
  },
  searchOptionRow: {
    flexDirection: "row",
    alignItems: "center",
    gap: spacing.sm,
    paddingVertical: 9,
    paddingHorizontal: spacing.sm,
    borderBottomWidth: 1,
    borderBottomColor: colors.surfaceMuted,
  },
  searchOptionName: {
    fontSize: 14,
    fontWeight: "700",
    color: colors.text,
  },
  searchOptionSub: {
    fontSize: 12,
    color: colors.textMuted,
  },
  newPersonBox: {
    borderTopWidth: 1,
    borderTopColor: colors.border,
    paddingTop: spacing.md,
    gap: spacing.sm,
  },
  newPersonTitle: {
    fontSize: 13,
    fontWeight: "800",
    color: colors.text,
  },
  newPersonInputs: {
    flexDirection: "row",
    flexWrap: "wrap",
    gap: spacing.sm,
  },
});
