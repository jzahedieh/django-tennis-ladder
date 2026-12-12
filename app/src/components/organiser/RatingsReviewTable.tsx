import { Ionicons } from "@expo/vector-icons";
import { useMutation } from "@tanstack/react-query";
import React, { useEffect, useMemo, useState } from "react";
import {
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
  OrganiserRatingRowOut,
} from "../../api/types";
import { BROOKSIDE_THEME } from "../../theme/competitionThemes";
import { colors, radii, spacing } from "../../theme/tokens";
import { Badge, Button, Card, EmptyState } from "../ui";

const DEFAULT_GRADE_SCALE = [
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
];

type CategoryFilter = "all" | "men" | "women" | "mixed";
type StatusFilter = "all" | "needs_grade" | "overridden" | "low_new" | "woman_a";

const TEAM_OPTIONS: readonly { label: string; value: number | null }[] = [
  { label: "?", value: null },
  { label: "T1", value: 1 },
  { label: "T2", value: 2 },
  { label: "T3", value: 3 },
  { label: "T4", value: 4 },
  { label: "T5", value: 5 },
  { label: "T6", value: 6 },
  { label: "Soc", value: 0 },
];

function confidenceBadge(conf: string): {
  label: string;
  variant: "green" | "amber" | "danger";
} {
  if (conf === "high") return { label: "High", variant: "green" };
  if (conf === "medium") return { label: "Medium", variant: "amber" };
  return { label: "Low / New Player", variant: "danger" };
}

function formatShortTimestamp(iso: string | null | undefined): string {
  if (!iso) return "";
  const match = /^(\d{4}-\d{2}-\d{2})/.exec(iso);
  return match ? match[1] : iso;
}

export function RatingsReviewTable({
  year,
  rows,
  gradeScale,
  initialCategory,
  onWorkspaceChanged,
  onJumpToCompare,
  onOpenAddEntry,
}: {
  year: number;
  rows: OrganiserRatingRowOut[];
  gradeScale?: string[];
  initialCategory?: CategoryFilter;
  onWorkspaceChanged: () => void;
  onJumpToCompare: (row: OrganiserRatingRowOut) => void;
  onOpenAddEntry: () => void;
}) {
  const scale = gradeScale && gradeScale.length > 0 ? gradeScale : DEFAULT_GRADE_SCALE;
  const allGrades = useMemo(() => [...scale, "TBC"], [scale]);

  const [catFilter, setCatFilter] = useState<CategoryFilter>(
    initialCategory ?? "all"
  );
  useEffect(() => {
    if (initialCategory) {
      setCatFilter(initialCategory);
    }
  }, [initialCategory]);
  const [statusFilter, setStatusFilter] = useState<StatusFilter>("all");
  const [search, setSearch] = useState("");
  const [expandedKeys, setExpandedKeys] = useState<Record<string, boolean>>({});
  const [draftGrades, setDraftGrades] = useState<Record<string, string>>({});
  const [draftReasons, setDraftReasons] = useState<Record<string, string>>({});
  const [gradePickerRow, setGradePickerRow] =
    useState<OrganiserRatingRowOut | null>(null);
  const [confirmDeleteId, setConfirmDeleteId] = useState<number | null>(null);
  const [notice, setNotice] = useState<{
    type: "ok" | "err";
    text: string;
  } | null>(null);

  useEffect(() => {
    setDraftGrades({});
    setDraftReasons({});
    setConfirmDeleteId(null);
  }, [year, rows]);

  const countsByCat = useMemo(() => {
    const counts = { all: rows.length, men: 0, women: 0, mixed: 0 };
    for (const r of rows) {
      if (r.category === "men") counts.men += 1;
      else if (r.category === "women") counts.women += 1;
      else if (r.category === "mixed") counts.mixed += 1;
    }
    return counts;
  }, [rows]);

  const filteredRows = useMemo(() => {
    const q = search.trim().toLowerCase();
    return rows.filter((r) => {
      if (catFilter !== "all" && r.category !== catFilter) return false;
      if (statusFilter === "needs_grade" && r.final_grade !== "TBC") return false;
      if (statusFilter === "overridden" && !r.is_overridden) return false;
      if (
        statusFilter === "low_new" &&
        r.confidence !== "low" &&
        !r.is_new_player
      ) {
        return false;
      }
      if (statusFilter === "woman_a" && !r.woman_a_override_indicator) {
        return false;
      }
      if (!q) return true;
      const divStr = r.signals.ladder_division
        ? `div ${r.signals.ladder_division}`
        : "";
      return (
        r.display_label.toLowerCase().includes(q) ||
        r.final_grade.toLowerCase() === q ||
        r.suggested_grade.toLowerCase() === q ||
        r.override_reason.toLowerCase().includes(q) ||
        divStr.includes(q)
      );
    });
  }, [rows, catFilter, statusFilter, search]);

  const saveRatingMutation = useMutation({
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
        text: `Saved ${vars.row.display_label}: Grade ${res.final_grade}${
          res.updated_entrants_count > 0
            ? ` (synced ${res.updated_entrants_count} draw entrant${
                res.updated_entrants_count === 1 ? "" : "s"
              })`
            : ""
        }.`,
      });
      onWorkspaceChanged();
    },
    onError: (err: Error) => {
      setNotice({ type: "err", text: err.message });
    },
  });

  const bulkApplyMutation = useMutation({
    mutationFn: async () => {
      const { data, error } = await apiClient.POST(
        "/v1/competitions/organiser/brookside/{year}/ratings/apply-suggestions/",
        {
          params: { path: { year } },
          body: {
            confidence_levels: ["high"],
            overwrite_existing: false,
            categories:
              catFilter === "all" ? ["men", "women", "mixed"] : [catFilter],
          },
        }
      );
      if (error || !data) {
        throw new Error(
          extractApiError(error, "Could not apply rating suggestions.")
        );
      }
      return data;
    },
    onSuccess: (res) => {
      setNotice({
        type: "ok",
        text: `Applied ${res.applied_count} high-confidence suggestion${
          res.applied_count === 1 ? "" : "s"
        } (${res.skipped_count} skipped, ${res.updated_entrants_count} draw entrants synced).`,
      });
      onWorkspaceChanged();
    },
    onError: (err: Error) => {
      setNotice({ type: "err", text: err.message });
    },
  });

  const updateCompetitorMetaMutation = useMutation({
    mutationFn: async ({
      competitorId,
      teamTier,
      clearTeam,
      gender,
    }: {
      competitorId: number;
      teamTier?: number | null;
      clearTeam?: boolean;
      gender?: string;
    }) => {
      const body: Record<string, unknown> = {};
      if (clearTeam) {
        body.clear_club_team_tier = true;
      } else if (teamTier !== undefined) {
        body.club_team_tier = teamTier;
      }
      if (gender !== undefined) {
        body.gender = gender;
      }
      const { data, error } = await apiClient.PATCH(
        "/v1/competitions/organiser/competitors/{competitor_id}/",
        {
          params: { path: { competitor_id: competitorId } },
          body: body as never,
        }
      );
      if (error || !data) {
        throw new Error(
          extractApiError(error, "Could not update player metadata.")
        );
      }
      return data;
    },
    onSuccess: (res) => {
      const teamLbl =
        res.club_team_tier === null
          ? "Team ?"
          : res.club_team_tier === 0
          ? "Social"
          : `Team ${res.club_team_tier}`;
      const genderLbl =
        res.gender === "men"
          ? "Men"
          : res.gender === "women"
          ? "Women"
          : "Gender ?";
      setNotice({
        type: "ok",
        text: `Updated ${res.display_name} (${teamLbl} · ${genderLbl}).`,
      });
      onWorkspaceChanged();
    },
    onError: (err: Error) => {
      setNotice({ type: "err", text: err.message });
    },
  });

  const deleteRatingMutation = useMutation({
    mutationFn: async (ratingId: number) => {
      const { data, error } = await apiClient.DELETE(
        "/v1/competitions/organiser/brookside/{year}/ratings/{rating_id}/",
        {
          params: { path: { year, rating_id: ratingId } },
        }
      );
      if (error || !data) {
        throw new Error(extractApiError(error, "Could not remove rating."));
      }
      return data;
    },
    onSuccess: () => {
      setConfirmDeleteId(null);
      setNotice({ type: "ok", text: "Removed rating from edition." });
      onWorkspaceChanged();
    },
    onError: (err: Error) => {
      setNotice({ type: "err", text: err.message });
    },
  });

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

      <Card style={styles.toolbarCard}>
        <View style={styles.toolbarTop}>
          <View style={styles.pillRow}>
            {(
              [
                { id: "all", label: `All (${countsByCat.all})` },
                { id: "men", label: `Men (${countsByCat.men})` },
                { id: "women", label: `Women (${countsByCat.women})` },
                { id: "mixed", label: `Mixed (${countsByCat.mixed})` },
              ] as const
            ).map((c) => {
              const active = catFilter === c.id;
              return (
                <Pressable
                  key={c.id}
                  onPress={() => setCatFilter(c.id)}
                  style={[
                    styles.filterPill,
                    active && {
                      backgroundColor: BROOKSIDE_THEME.primary,
                      borderColor: BROOKSIDE_THEME.primary,
                    },
                  ]}
                >
                  <Text
                    style={[
                      styles.filterPillText,
                      active && styles.filterPillTextActive,
                    ]}
                  >
                    {c.label}
                  </Text>
                </Pressable>
              );
            })}
          </View>

          <View style={styles.toolbarActions}>
            <Button
              label="Accept High-Confidence"
              variant="secondary"
              size="sm"
              loading={bulkApplyMutation.isPending}
              onPress={() => bulkApplyMutation.mutate()}
            />
            <Button
              label="+ Late Entry"
              variant="outline"
              size="sm"
              onPress={onOpenAddEntry}
            />
          </View>
        </View>

        <View style={styles.toolbarBottom}>
          <View style={styles.searchBox}>
            <Ionicons name="search" size={16} color={colors.textMuted} />
            <TextInput
              value={search}
              onChangeText={setSearch}
              placeholder="Filter player, grade (e.g. C), ladder div (e.g. div 3), or note..."
              placeholderTextColor={colors.textMuted}
              autoCapitalize="none"
              autoCorrect={false}
              style={styles.searchInput}
            />
            {search.length > 0 ? (
              <Pressable onPress={() => setSearch("")} hitSlop={8}>
                <Ionicons name="close-circle" size={16} color={colors.textMuted} />
              </Pressable>
            ) : null}
          </View>

          <View style={styles.pillRow}>
            {(
              [
                { id: "all", label: "All Status" },
                { id: "needs_grade", label: "Needs Grade (TBC)" },
                { id: "low_new", label: "Low / New Player" },
                { id: "overridden", label: "Overridden" },
                { id: "woman_a", label: "Woman = A" },
              ] as const
            ).map((s) => {
              const active = statusFilter === s.id;
              return (
                <Pressable
                  key={s.id}
                  onPress={() => setStatusFilter(s.id)}
                  style={[
                    styles.subPill,
                    active && {
                      backgroundColor: BROOKSIDE_THEME.accentSoft,
                      borderColor: BROOKSIDE_THEME.accent,
                    },
                  ]}
                >
                  <Text
                    style={[
                      styles.subPillText,
                      active && { color: BROOKSIDE_THEME.badgeText },
                    ]}
                  >
                    {s.label}
                  </Text>
                </Pressable>
              );
            })}
          </View>
        </View>
      </Card>

      {filteredRows.length === 0 ? (
        <EmptyState
          title="No Matching Ratings"
          message={
            rows.length === 0
              ? `No ratings or draw entrants yet for Brookside ${year}. Import a ClubSolution CSV or add a late entry to get started.`
              : "No rows match your current filters."
          }
          action={
            rows.length === 0 ? (
              <Button label="+ Add Late Entry / Import" onPress={onOpenAddEntry} />
            ) : undefined
          }
        />
      ) : (
        <View style={styles.list}>
          {filteredRows.map((row) => {
            const currentGrade = draftGrades[row.row_key] ?? row.final_grade;
            const currentReason =
              draftReasons[row.row_key] ?? row.override_reason;
            const isDirty =
              currentGrade !== row.final_grade ||
              currentReason !== row.override_reason;
            const isExpanded = Boolean(expandedKeys[row.row_key]);
            const conf = confidenceBadge(row.confidence);
            const canAcceptSuggestion =
              row.suggested_grade !== "TBC" &&
              currentGrade !== row.suggested_grade;

            return (
              <Card
                key={row.row_key}
                style={[
                  styles.rowCard,
                  row.final_grade === "TBC" && styles.rowCardTbc,
                ]}
              >
                <View style={styles.rowMain}>
                  {/* Left: Identity + Confidence + Signals */}
                  <View style={styles.rowInfo}>
                    <View style={styles.nameLine}>
                      <Badge
                        label={
                          row.category === "men"
                            ? "Men"
                            : row.category === "women"
                            ? "Women"
                            : "Mixed"
                        }
                        variant={
                          row.category === "women"
                            ? "blue"
                            : row.category === "mixed"
                            ? "amber"
                            : "navy"
                        }
                      />
                      <Text style={styles.playerName}>{row.display_label}</Text>
                      {row.is_new_player ? (
                        <Badge label="New" variant="amber" />
                      ) : null}
                      {row.woman_a_override_indicator ? (
                        <Badge label="Woman = A Override" variant="danger" />
                      ) : null}
                      {row.is_overridden ? (
                        <Badge label="Overridden" variant="blue" />
                      ) : null}
                    </View>

                    {/* Suggestion & Formula line */}
                    <View style={styles.suggRow}>
                      <View
                        style={[
                          styles.suggChip,
                          {
                            backgroundColor:
                              row.suggested_grade === "TBC"
                                ? colors.surfaceMuted
                                : BROOKSIDE_THEME.accentSoft,
                          },
                        ]}
                      >
                        <Text
                          style={[
                            styles.suggChipText,
                            {
                              color:
                                row.suggested_grade === "TBC"
                                  ? colors.textMuted
                                  : BROOKSIDE_THEME.badgeText,
                            },
                          ]}
                        >
                          Suggested: {row.suggested_grade}
                          {row.suggested_index !== null &&
                          row.suggested_index !== undefined
                            ? ` (${row.suggested_index.toFixed(2)})`
                            : ""}
                        </Text>
                      </View>
                      <Badge label={conf.label} variant={conf.variant} />
                      <Pressable
                        onPress={() =>
                          setExpandedKeys((prev) => ({
                            ...prev,
                            [row.row_key]: !prev[row.row_key],
                          }))
                        }
                        style={styles.whyBtn}
                      >
                        <Text style={styles.whyBtnText}>
                          {isExpanded ? "Hide formula ▴" : "Formula & hints ▾"}
                        </Text>
                      </Pressable>
                    </View>

                    {/* Underlying Signals */}
                    {row.category !== "mixed" && row.competitor ? (
                      <View style={styles.signalsStrip}>
                        <Text style={styles.signalItem}>
                          <Text style={styles.signalLabel}>Ladder: </Text>
                          {row.signals.ladder_division
                            ? `Div ${row.signals.ladder_division}`
                            : "None"}
                          {row.signals.ladder_matches_recent > 0
                            ? ` (${
                                row.signals.ladder_win_rate !== null &&
                                row.signals.ladder_win_rate !== undefined
                                  ? `${row.signals.ladder_win_rate.toFixed(0)}% · `
                                  : ""
                              }${row.signals.ladder_matches_recent}m)`
                            : ""}
                          {row.signals.ladder_div_delta !== null &&
                          row.signals.ladder_div_delta !== undefined &&
                          row.signals.ladder_div_delta !== 0
                            ? ` · Δ ${
                                row.signals.ladder_div_delta < 0
                                  ? `↑${-row.signals.ladder_div_delta}`
                                  : `↓${row.signals.ladder_div_delta}`
                              }`
                            : ""}
                        </Text>

                        <Text style={styles.signalItem}>
                          <Text style={styles.signalLabel}>Prior: </Text>
                          {row.signals.prior_brookside_grade
                            ? `${row.signals.prior_brookside_grade} (${row.signals.prior_brookside_year})`
                            : "None"}
                          {row.signals.prior_brookside_finish
                            ? ` · ${row.signals.prior_brookside_finish}`
                            : ""}
                          {row.signals.prior_champs_finish
                            ? ` · Champs: ${row.signals.prior_champs_finish}`
                            : ""}
                        </Text>

                        {/* Inline Club Team & Gender Selectors */}
                        <View style={styles.teamPickerRow}>
                          <Text style={styles.signalLabel}>Club Team:</Text>
                          {TEAM_OPTIONS.map((opt) => {
                            const selected =
                              row.competitor!.club_team_tier === opt.value;
                            return (
                              <Pressable
                                key={String(opt.value)}
                                onPress={() =>
                                  updateCompetitorMetaMutation.mutate({
                                    competitorId: row.competitor!.id,
                                    teamTier: opt.value ?? undefined,
                                    clearTeam: opt.value === null,
                                  })
                                }
                                style={[
                                  styles.miniChip,
                                  selected && styles.miniChipActive,
                                ]}
                              >
                                <Text
                                  style={[
                                    styles.miniChipText,
                                    selected && styles.miniChipTextActive,
                                  ]}
                                >
                                  {opt.label}
                                </Text>
                              </Pressable>
                            );
                          })}
                          <Text style={[styles.signalLabel, { marginLeft: 8 }]}>
                            Gender:
                          </Text>
                          {(["men", "women"] as const).map((gOpt) => {
                            const selected = row.competitor!.gender === gOpt;
                            return (
                              <Pressable
                                key={gOpt}
                                onPress={() =>
                                  updateCompetitorMetaMutation.mutate({
                                    competitorId: row.competitor!.id,
                                    gender: gOpt,
                                  })
                                }
                                style={[
                                  styles.miniChip,
                                  selected && styles.miniChipActive,
                                ]}
                              >
                                <Text
                                  style={[
                                    styles.miniChipText,
                                    selected && styles.miniChipTextActive,
                                  ]}
                                >
                                  {gOpt === "men" ? "Men" : "Women"}
                                </Text>
                              </Pressable>
                            );
                          })}
                        </View>
                      </View>
                    ) : row.category === "mixed" ? (
                      <View style={styles.signalsStrip}>
                        {[row.competitor_a, row.competitor_b]
                          .filter(Boolean)
                          .map((partner) => (
                            <View key={partner!.id} style={styles.mixedPartnerRow}>
                              <Text style={styles.signalItem}>
                                {partner!.display_name}:
                              </Text>
                              {(["men", "women"] as const).map((gOpt) => {
                                const selected = partner!.gender === gOpt;
                                return (
                                  <Pressable
                                    key={gOpt}
                                    onPress={() =>
                                      updateCompetitorMetaMutation.mutate({
                                        competitorId: partner!.id,
                                        gender: gOpt,
                                      })
                                    }
                                    style={[
                                      styles.miniChip,
                                      selected && styles.miniChipActive,
                                    ]}
                                  >
                                    <Text
                                      style={[
                                        styles.miniChipText,
                                        selected && styles.miniChipTextActive,
                                      ]}
                                    >
                                      {gOpt === "men" ? "M" : "W"}
                                    </Text>
                                  </Pressable>
                                );
                              })}
                            </View>
                          ))}
                        {row.signals.prior_brookside_grade ? (
                          <Text style={styles.signalItem}>
                            <Text style={styles.signalLabel}>Prior Mixed: </Text>
                            {row.signals.prior_brookside_grade} (
                            {row.signals.prior_brookside_year})
                          </Text>
                        ) : null}
                      </View>
                    ) : null}

                    {isExpanded ? (
                      <View style={styles.formulaBox}>
                        <Text style={styles.formulaText}>
                          {row.formula_summary}
                        </Text>
                        {row.adjustment_hints.map((h, i) => (
                          <Text key={i} style={styles.hintText}>
                            • {h}
                          </Text>
                        ))}
                      </View>
                    ) : null}
                  </View>

                  {/* Right: Inline Grade + Override Reason + Actions */}
                  <View style={styles.editCol}>
                    <View style={styles.gradeControlRow}>
                      <Pressable
                        onPress={() => setGradePickerRow(row)}
                        style={[
                          styles.gradeBtn,
                          currentGrade === "TBC"
                            ? styles.gradeBtnTbc
                            : {
                                backgroundColor: BROOKSIDE_THEME.accentSoft,
                                borderColor: BROOKSIDE_THEME.accent,
                              },
                        ]}
                      >
                        <Text style={styles.gradeBtnLabel}>Final</Text>
                        <Text
                          style={[
                            styles.gradeBtnVal,
                            {
                              color:
                                currentGrade === "TBC"
                                  ? colors.danger
                                  : BROOKSIDE_THEME.badgeText,
                            },
                          ]}
                        >
                          {currentGrade}
                        </Text>
                        <Ionicons
                          name="chevron-down"
                          size={14}
                          color={colors.textMuted}
                        />
                      </Pressable>

                      {canAcceptSuggestion ? (
                        <Pressable
                          onPress={() => {
                            setDraftGrades((prev) => ({
                              ...prev,
                              [row.row_key]: row.suggested_grade,
                            }));
                            saveRatingMutation.mutate({
                              row,
                              grade: row.suggested_grade,
                              overrideReason: currentReason,
                            });
                          }}
                          style={styles.acceptBtn}
                        >
                          <Text style={styles.acceptBtnText}>
                            Accept {row.suggested_grade}
                          </Text>
                        </Pressable>
                      ) : null}
                    </View>

                    <TextInput
                      value={currentReason}
                      onChangeText={(val) =>
                        setDraftReasons((prev) => ({
                          ...prev,
                          [row.row_key]: val,
                        }))
                      }
                      placeholder="Override reason / coach note..."
                      placeholderTextColor={colors.textMuted}
                      style={styles.reasonInput}
                    />

                    <View style={styles.actionRow}>
                      <Button
                        label={isDirty || row.rating_id === null ? "Save" : "Saved"}
                        size="sm"
                        variant={
                          isDirty || row.rating_id === null
                            ? "primary"
                            : "outline"
                        }
                        loading={
                          saveRatingMutation.isPending &&
                          saveRatingMutation.variables?.row.row_key === row.row_key
                        }
                        onPress={() =>
                          saveRatingMutation.mutate({
                            row,
                            grade: currentGrade,
                            overrideReason: currentReason,
                          })
                        }
                      />
                      <Button
                        label="Compare"
                        size="sm"
                        variant="outline"
                        onPress={() => onJumpToCompare(row)}
                      />
                      {row.rating_id !== null ? (
                        confirmDeleteId === row.rating_id ? (
                          <Button
                            label="Confirm Remove"
                            size="sm"
                            variant="danger"
                            loading={deleteRatingMutation.isPending}
                            onPress={() =>
                              deleteRatingMutation.mutate(row.rating_id!)
                            }
                          />
                        ) : (
                          <Pressable
                            onPress={() => setConfirmDeleteId(row.rating_id ?? null)}
                            style={styles.trashBtn}
                            accessibilityLabel="Remove rating"
                          >
                            <Ionicons
                              name="trash-outline"
                              size={16}
                              color={colors.danger}
                            />
                          </Pressable>
                        )
                      ) : null}
                    </View>

                    {row.overridden_by ? (
                      <Text style={styles.auditText}>
                        Updated by {row.overridden_by}
                        {row.overridden_at
                          ? ` · ${formatShortTimestamp(row.overridden_at)}`
                          : ""}
                      </Text>
                    ) : null}
                  </View>
                </View>
              </Card>
            );
          })}
        </View>
      )}

      {/* Grade Picker Modal */}
      <Modal
        visible={Boolean(gradePickerRow)}
        transparent
        animationType="fade"
        onRequestClose={() => setGradePickerRow(null)}
      >
        <Pressable
          style={styles.modalBackdrop}
          onPress={() => setGradePickerRow(null)}
        >
          <Pressable style={styles.modalCard} onPress={() => {}}>
            <View style={styles.modalHeader}>
              <Text style={styles.modalTitle}>
                Set Final Grade — {gradePickerRow?.display_label}
              </Text>
              <Pressable onPress={() => setGradePickerRow(null)} hitSlop={8}>
                <Ionicons name="close" size={20} color={colors.textSecondary} />
              </Pressable>
            </View>
            <ScrollView style={{ maxHeight: 340 }}>
              <View style={styles.gradeGrid}>
                {allGrades.map((g) => {
                  const row = gradePickerRow;
                  const active =
                    row &&
                    (draftGrades[row.row_key] ?? row.final_grade) === g;
                  return (
                    <Pressable
                      key={g}
                      onPress={() => {
                        if (!row) return;
                        setDraftGrades((prev) => ({
                          ...prev,
                          [row.row_key]: g,
                        }));
                        setGradePickerRow(null);
                      }}
                      style={[
                        styles.gradeGridCell,
                        active && {
                          backgroundColor: BROOKSIDE_THEME.accent,
                          borderColor: BROOKSIDE_THEME.accent,
                        },
                      ]}
                    >
                      <Text
                        style={[
                          styles.gradeGridText,
                          active && { color: colors.white },
                        ]}
                      >
                        {g}
                      </Text>
                    </Pressable>
                  );
                })}
              </View>
            </ScrollView>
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
  toolbarCard: {
    gap: spacing.md,
    padding: spacing.md,
  },
  toolbarTop: {
    flexDirection: "row",
    flexWrap: "wrap",
    alignItems: "center",
    justifyContent: "space-between",
    gap: spacing.sm,
  },
  toolbarActions: {
    flexDirection: "row",
    flexWrap: "wrap",
    gap: spacing.sm,
  },
  toolbarBottom: {
    gap: spacing.sm,
  },
  pillRow: {
    flexDirection: "row",
    flexWrap: "wrap",
    gap: spacing.xs,
  },
  filterPill: {
    paddingHorizontal: 12,
    paddingVertical: 6,
    borderRadius: radii.pill,
    borderWidth: 1,
    borderColor: colors.border,
    backgroundColor: colors.surfaceMuted,
  },
  filterPillText: {
    fontSize: 13,
    fontWeight: "700",
    color: colors.textSecondary,
  },
  filterPillTextActive: {
    color: colors.white,
  },
  subPill: {
    paddingHorizontal: 10,
    paddingVertical: 5,
    borderRadius: radii.md,
    borderWidth: 1,
    borderColor: colors.border,
    backgroundColor: colors.surface,
  },
  subPillText: {
    fontSize: 12,
    fontWeight: "700",
    color: colors.textMuted,
  },
  searchBox: {
    flexDirection: "row",
    alignItems: "center",
    gap: spacing.sm,
    borderWidth: 1,
    borderColor: colors.borderStrong,
    borderRadius: radii.md,
    backgroundColor: colors.bg,
    paddingHorizontal: spacing.md,
    paddingVertical: 7,
  },
  searchInput: {
    flex: 1,
    fontSize: 14,
    color: colors.text,
  },
  list: {
    gap: spacing.sm,
  },
  rowCard: {
    padding: spacing.md,
  },
  rowCardTbc: {
    borderColor: "#FDE68A",
    borderLeftWidth: 4,
    borderLeftColor: "#D97706",
  },
  rowMain: {
    flexDirection: "row",
    flexWrap: "wrap",
    justifyContent: "space-between",
    gap: spacing.md,
  },
  rowInfo: {
    flex: 1,
    minWidth: 280,
    gap: 8,
  },
  nameLine: {
    flexDirection: "row",
    flexWrap: "wrap",
    alignItems: "center",
    gap: 6,
  },
  playerName: {
    fontSize: 16,
    fontWeight: "800",
    color: colors.text,
  },
  suggRow: {
    flexDirection: "row",
    flexWrap: "wrap",
    alignItems: "center",
    gap: 8,
  },
  suggChip: {
    paddingHorizontal: 9,
    paddingVertical: 4,
    borderRadius: radii.sm,
  },
  suggChipText: {
    fontSize: 13,
    fontWeight: "800",
    fontVariant: ["tabular-nums"],
  },
  whyBtn: {
    paddingHorizontal: 6,
    paddingVertical: 3,
  },
  whyBtnText: {
    fontSize: 12,
    fontWeight: "700",
    color: colors.linkBlue,
  },
  signalsStrip: {
    gap: 5,
  },
  signalItem: {
    fontSize: 13,
    fontWeight: "500",
    color: colors.textSecondary,
  },
  signalLabel: {
    fontWeight: "700",
    color: colors.textMuted,
    fontSize: 12,
  },
  teamPickerRow: {
    flexDirection: "row",
    flexWrap: "wrap",
    alignItems: "center",
    gap: 4,
    marginTop: 2,
  },
  mixedPartnerRow: {
    flexDirection: "row",
    alignItems: "center",
    gap: 5,
  },
  miniChip: {
    paddingHorizontal: 7,
    paddingVertical: 3,
    borderRadius: radii.sm,
    borderWidth: 1,
    borderColor: colors.borderStrong,
    backgroundColor: colors.bg,
  },
  miniChipActive: {
    backgroundColor: colors.navy,
    borderColor: colors.navy,
  },
  miniChipText: {
    fontSize: 11,
    fontWeight: "700",
    color: colors.textSecondary,
  },
  miniChipTextActive: {
    color: colors.white,
  },
  formulaBox: {
    backgroundColor: colors.surfaceMuted,
    borderRadius: radii.md,
    padding: spacing.sm,
    gap: 3,
  },
  formulaText: {
    fontSize: 12,
    fontWeight: "700",
    color: colors.text,
    fontVariant: ["tabular-nums"],
  },
  hintText: {
    fontSize: 12,
    fontWeight: "500",
    color: colors.textSecondary,
  },
  editCol: {
    width: 310,
    maxWidth: "100%",
    gap: 8,
  },
  gradeControlRow: {
    flexDirection: "row",
    alignItems: "center",
    gap: 8,
  },
  gradeBtn: {
    flexDirection: "row",
    alignItems: "center",
    gap: 6,
    borderWidth: 1,
    borderRadius: radii.md,
    paddingHorizontal: 10,
    paddingVertical: 6,
  },
  gradeBtnTbc: {
    backgroundColor: colors.incompleteBg,
    borderColor: "#F59E0B",
  },
  gradeBtnLabel: {
    fontSize: 11,
    fontWeight: "700",
    color: colors.textMuted,
    textTransform: "uppercase",
  },
  gradeBtnVal: {
    fontSize: 16,
    fontWeight: "800",
  },
  acceptBtn: {
    paddingHorizontal: 10,
    paddingVertical: 7,
    borderRadius: radii.md,
    backgroundColor: colors.courtGreenSoft,
    borderWidth: 1,
    borderColor: "#A7F3D0",
  },
  acceptBtnText: {
    fontSize: 12,
    fontWeight: "800",
    color: colors.courtGreen,
  },
  reasonInput: {
    borderWidth: 1,
    borderColor: colors.borderStrong,
    borderRadius: radii.md,
    backgroundColor: colors.bg,
    paddingHorizontal: 10,
    paddingVertical: 7,
    fontSize: 13,
    color: colors.text,
  },
  actionRow: {
    flexDirection: "row",
    alignItems: "center",
    gap: 8,
  },
  trashBtn: {
    padding: 8,
    borderRadius: radii.md,
    borderWidth: 1,
    borderColor: "#FECACA",
    backgroundColor: colors.dangerSoft,
  },
  auditText: {
    fontSize: 11,
    fontWeight: "500",
    color: colors.textMuted,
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
    maxWidth: 420,
    backgroundColor: colors.surface,
    borderRadius: radii.lg,
    padding: spacing.lg,
  },
  modalHeader: {
    flexDirection: "row",
    alignItems: "center",
    justifyContent: "space-between",
    gap: spacing.sm,
    marginBottom: spacing.md,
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
});
