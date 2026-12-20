import { Ionicons } from "@expo/vector-icons";
import { useMutation, useQuery } from "@tanstack/react-query";
import { useRouter } from "expo-router";
import React, { useEffect, useState } from "react";
import {
  ActivityIndicator,
  KeyboardAvoidingView,
  Modal,
  Platform,
  Pressable,
  ScrollView,
  StyleSheet,
  Text,
  TextInput,
  View,
} from "react-native";
import { useSafeAreaInsets } from "react-native-safe-area-context";

import { apiClient, extractApiError } from "../../api/client";
import type {
  CompetitionEditionSummaryOut,
  DoublesSideDerivation,
  DrawDetailMetaOut,
  DrawEntrantOut,
  HandicapCalcOut,
  HandicapRuleSetSummaryOut,
  MatchOut,
  OrganiserMatchUpdateIn,
  RoundOut,
} from "../../api/types";
import {
  formatCompactMatchSchedule,
} from "../../competitions/finalsSchedule";
import {
  formatMatchRulesLine,
} from "../../competitions/competitionRules";
import {
  ORGANISER_MATCH_OUTCOMES,
  type OrganiserMatchOutcome,
  buildClearMatchPayload,
  buildOrganiserMatchPayload,
  formatOrganiserSaveNotice,
  getMatchEditEligibility,
  getTodayIsoDate,
  resolveEditableOutcome,
} from "../../competitions/organiserMatchResult";
import {
  type CompetitionTheme,
  formatHandicapPoints,
  formatHandicapTableLabel,
  formatOutcomePill,
  formatSetScores,
  formatShortDeadline,
} from "../../theme/competitionThemes";
import { colors, radii, spacing, useResponsive } from "../../theme/tokens";
import { formatDate } from "../../utils/dates";
import { Badge, Button } from "../ui";

const OUTCOME_LABELS: Record<OrganiserMatchOutcome, string> = {
  completed: "Completed",
  walkover: "Walkover",
  retired: "Retired",
  default: "Default",
};

function EntrantDetailBlock({
  entrant,
  isWinner,
  hasHandicap,
  theme,
  onNavigateCompetitor,
}: {
  entrant: DrawEntrantOut | undefined;
  isWinner: boolean;
  hasHandicap: boolean;
  theme: CompetitionTheme;
  onNavigateCompetitor: (competitorKey: string | number) => void;
}) {
  if (!entrant) {
    return (
      <View style={styles.entrantRow}>
        <Text style={styles.tbdText}>TBD (awaiting feeder match)</Text>
      </View>
    );
  }

  return (
    <View style={[styles.entrantRow, isWinner && styles.entrantRowWinner]}>
      <View style={styles.entrantInfo}>
        <View style={styles.entrantNameRow}>
          {entrant.seed ? (
            <Badge label={`Seed ${entrant.seed}`} variant="amber" />
          ) : null}
          {entrant.members.length > 0 ? (
            <View style={styles.memberLinks}>
              {entrant.members.map((m, idx) => (
                <React.Fragment key={`${m.slot}-${m.display_name}`}>
                  {idx > 0 ? <Text style={styles.amp}> &amp; </Text> : null}
                  {m.competitor_id !== null && m.competitor_id !== undefined ? (
                    <Pressable
                      onPress={() => onNavigateCompetitor(m.competitor_slug || m.competitor_id!)}
                    >
                      <Text
                        style={[
                          styles.memberName,
                          styles.memberLink,
                          isWinner && styles.memberNameWin,
                        ]}
                      >
                        {m.display_name}
                      </Text>
                    </Pressable>
                  ) : (
                    <Text
                      style={[
                        styles.memberName,
                        isWinner && styles.memberNameWin,
                      ]}
                    >
                      {m.display_name}
                    </Text>
                  )}
                </React.Fragment>
              ))}
            </View>
          ) : (
            <Text style={[styles.memberName, isWinner && styles.memberNameWin]}>
              {entrant.display_label}
            </Text>
          )}
        </View>
        {isWinner ? (
          <Text style={[styles.winnerLabel, { color: theme.winGreen }]}>
            ✓ Winner
          </Text>
        ) : null}
      </View>

      {hasHandicap && entrant.effective_grade ? (
        <View
          style={[styles.gradePill, { backgroundColor: theme.accentSoft }]}
        >
          <Text style={[styles.gradePillText, { color: theme.badgeText }]}>
            Grade {entrant.effective_grade}
          </Text>
        </View>
      ) : null}
    </View>
  );
}

function asHandicapSnapshot(
  raw: Record<string, unknown> | null | undefined
): HandicapCalcOut | null {
  if (!raw || typeof raw !== "object") return null;
  if (typeof raw.status !== "string" || typeof raw.table_used !== "string") {
    return null;
  }
  return raw as unknown as HandicapCalcOut;
}

function asDerivationSide(
  raw: unknown
): DoublesSideDerivation | null {
  if (!raw || typeof raw !== "object") return null;
  const rec = raw as Record<string, unknown>;
  if (!Array.isArray(rec.input_grades) || typeof rec.combined_grade !== "string") {
    return null;
  }
  return {
    input_grades: rec.input_grades.map((g) => String(g)),
    combined_grade: rec.combined_grade,
    used_table_3: Boolean(rec.used_table_3),
  };
}

export function MatchDetailSheet({
  match,
  edition,
  draw,
  handicapRuleset,
  round,
  entrantA,
  entrantB,
  theme,
  canEditResult = false,
  onMatchUpdated,
  onClose,
  onJumpToFormula,
}: {
  match: MatchOut | null;
  edition: CompetitionEditionSummaryOut;
  draw: DrawDetailMetaOut;
  handicapRuleset?: HandicapRuleSetSummaryOut | null;
  round: RoundOut | undefined;
  entrantA: DrawEntrantOut | undefined;
  entrantB: DrawEntrantOut | undefined;
  theme: CompetitionTheme;
  canEditResult?: boolean;
  onMatchUpdated?: () => void | Promise<void>;
  onClose: () => void;
  onJumpToFormula: (tableUsed: string, rowKey: string) => void;
}) {
  const router = useRouter();
  const insets = useSafeAreaInsets();
  const { isDesktop } = useResponsive();

  const eligibility = match
    ? getMatchEditEligibility(match, entrantA, entrantB)
    : "awaiting_entrants";

  const [isEditing, setIsEditing] = useState(false);
  const [winnerId, setWinnerId] = useState<number | null>(null);
  const [outcomeType, setOutcomeType] =
    useState<OrganiserMatchOutcome>("completed");
  const [rawScore, setRawScore] = useState("");
  const [playedAt, setPlayedAt] = useState("");
  const [confirmClear, setConfirmClear] = useState(false);
  const [feedback, setFeedback] = useState<{
    tone: "ok" | "warn" | "err";
    text: string;
  } | null>(null);

  const matchId = match?.id ?? null;
  useEffect(() => {
    if (!match) {
      setIsEditing(false);
      setConfirmClear(false);
      setFeedback(null);
      return;
    }
    setFeedback(null);
    setConfirmClear(false);
    setWinnerId(match.winner_id ?? null);
    setOutcomeType(resolveEditableOutcome(match.outcome_type));
    setRawScore(match.raw_score || "");
    setPlayedAt(match.played_at || "");
    setIsEditing(
      Boolean(
        canEditResult &&
          eligibility === "editable" &&
          !match.winner_id &&
          match.outcome_type === "unplayed"
      )
    );
    // Reset form only when switching matches so post-save refetches keep feedback visible.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [matchId]);

  useEffect(() => {
    if (
      canEditResult &&
      match &&
      eligibility === "editable" &&
      !match.winner_id &&
      match.outcome_type === "unplayed"
    ) {
      setIsEditing(true);
    }
    // Auto-open only if organiser permissions finish hydrating while an unplayed match is open.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [canEditResult]);

  const matchMutation = useMutation({
    mutationFn: async ({
      targetMatchId,
      body,
      mode,
    }: {
      targetMatchId: number;
      body: OrganiserMatchUpdateIn;
      mode: "save" | "clear";
    }) => {
      const { data, error } = await apiClient.PATCH(
        "/v1/competitions/organiser/matches/{match_id}/",
        {
          params: { path: { match_id: targetMatchId } },
          body,
        }
      );
      if (error || !data) {
        throw new Error(extractApiError(error, "Could not save match result."));
      }
      return { res: data, mode };
    },
    onSuccess: async ({ res, mode }) => {
      setConfirmClear(false);
      if (mode === "clear") {
        setWinnerId(null);
        setOutcomeType("completed");
        setRawScore("");
        setPlayedAt("");
        setIsEditing(true);
        setFeedback({
          tone: "ok",
          text: "Result cleared. Match reset to unplayed.",
        });
      } else {
        setFeedback(formatOrganiserSaveNotice(res));
        setIsEditing(false);
      }
      if (onMatchUpdated) {
        await onMatchUpdated();
      }
    },
    onError: (err: Error) => {
      setConfirmClear(false);
      setFeedback({ tone: "err", text: err.message });
    },
  });

  const snapshot = match ? asHandicapSnapshot(match.handicap_snapshot) : null;
  const shouldFetchHandicap = Boolean(
    match &&
      edition.has_handicap_ruleset &&
      !snapshot &&
      entrantA &&
      entrantB &&
      !entrantA.is_bye &&
      !entrantB.is_bye &&
      !entrantA.is_pending_feeder &&
      !entrantB.is_pending_feeder
  );

  const expectedMembers = draw.is_doubles ? 2 : 1;
  const compIdsA =
    entrantA?.members
      .map((m) => m.competitor_id)
      .filter((id): id is number => id !== null && id !== undefined) ?? [];
  const compIdsB =
    entrantB?.members
      .map((m) => m.competitor_id)
      .filter((id): id is number => id !== null && id !== undefined) ?? [];
  const canUseCompetitorIds =
    compIdsA.length === expectedMembers && compIdsB.length === expectedMembers;

  const hcCategory =
    draw.gender_category === "women"
      ? "women"
      : draw.gender_category === "mixed"
      ? "mixed"
      : "men";

  const handicapQuery = useQuery({
    queryKey: [
      "match-handicap",
      edition.competition_slug,
      edition.year,
      match?.id,
      canUseCompetitorIds ? `${compIdsA.join(",")}:${compIdsB.join(",")}` : `${entrantA?.effective_grade}:${entrantB?.effective_grade}`,
    ],
    enabled: shouldFetchHandicap,
    queryFn: async () => {
      const query: Record<string, string | boolean> = {
        category: hcCategory,
        is_doubles: draw.is_doubles,
      };
      if (canUseCompetitorIds) {
        query.side_a_competitors = compIdsA.join(",");
        query.side_b_competitors = compIdsB.join(",");
      } else {
        query.side_a_grades = entrantA?.effective_grade || "TBC";
        query.side_b_grades = entrantB?.effective_grade || "TBC";
      }
      const { data, error } = await apiClient.GET(
        "/v1/competitions/{slug}/{year}/handicap-calc/",
        {
          params: {
            path: { slug: edition.competition_slug, year: edition.year },
            query: query as never,
          },
        }
      );
      if (error || !data) {
        throw new Error(extractApiError(error, "Could not compute handicap."));
      }
      return data;
    },
  });

  if (!match) return null;

  const hc = snapshot ?? handicapQuery.data ?? null;
  const matchRulesLine =
    !edition.has_handicap_ruleset && edition.rules_config
      ? formatMatchRulesLine(match.third_set_format, edition.rules_config)
      : null;
  const finalsScheduleLine = formatCompactMatchSchedule(match);
  const usesMatchTb10 =
    match.third_set_format === "match_tb10" ||
    match.third_set_format === "match_tb10_optional";
  const aWon = Boolean(match.winner_id && match.entrant_a_id === match.winner_id);
  const bWon = Boolean(match.winner_id && match.entrant_b_id === match.winner_id);
  const formattedSets = formatSetScores(match.sets);
  const outcomePill = formatOutcomePill(match.outcome_type);

  const derivA = asDerivationSide(hc?.doubles_derivation?.side_a);
  const derivB = asDerivationSide(hc?.doubles_derivation?.side_b);
  const hasTable3Derivation = Boolean(
    derivA?.used_table_3 || derivB?.used_table_3
  );

  const handleOpenCompetitor = (competitorKey: string | number) => {
    onClose();
    router.push(`/competitor/${competitorKey}` as never);
  };

  const higherSideName =
    hc?.higher_side === "a"
      ? entrantA?.display_label
      : hc?.higher_side === "b"
      ? entrantB?.display_label
      : "Level";

  const isAlreadyDecided = Boolean(
    match.winner_id || match.outcome_type !== "unplayed"
  );
  const needsScoreEntry = Boolean(
    match.winner_id &&
      match.outcome_type === "completed" &&
      !(match.raw_score || "").trim()
  );

  const seedFormFromMatch = () => {
    setWinnerId(match.winner_id ?? null);
    setOutcomeType(resolveEditableOutcome(match.outcome_type));
    setRawScore(match.raw_score || "");
    setPlayedAt(match.played_at || "");
    setConfirmClear(false);
    setFeedback(null);
  };

  const handleStartEdit = () => {
    seedFormFromMatch();
    setIsEditing(true);
  };

  const handleCancelEdit = () => {
    seedFormFromMatch();
    setIsEditing(false);
  };

  const handleSave = () => {
    setFeedback(null);
    setConfirmClear(false);
    try {
      const body = buildOrganiserMatchPayload({
        winnerId,
        outcomeType,
        rawScore,
        playedAt,
      });
      matchMutation.mutate({ targetMatchId: match.id, body, mode: "save" });
    } catch (err) {
      setFeedback({
        tone: "err",
        text: err instanceof Error ? err.message : "Could not save match result.",
      });
    }
  };

  const handleClear = () => {
    if (!confirmClear) {
      setConfirmClear(true);
      return;
    }
    setFeedback(null);
    matchMutation.mutate({
      targetMatchId: match.id,
      body: buildClearMatchPayload(),
      mode: "clear",
    });
  };

  const renderFeedbackBanner = () =>
    feedback ? (
      <View
        style={[
          styles.feedbackBanner,
          feedback.tone === "err"
            ? styles.feedbackErr
            : feedback.tone === "warn"
            ? styles.feedbackWarn
            : styles.feedbackOk,
        ]}
      >
        <Text
          style={[
            styles.feedbackText,
            feedback.tone === "err"
              ? styles.feedbackTextErr
              : feedback.tone === "warn"
              ? styles.feedbackTextWarn
              : styles.feedbackTextOk,
          ]}
        >
          {feedback.text}
        </Text>
      </View>
    ) : null;

  return (
    <Modal
      visible={Boolean(match)}
      transparent
      statusBarTranslucent
      navigationBarTranslucent
      animationType={isDesktop ? "fade" : "slide"}
      onRequestClose={onClose}
    >
      <KeyboardAvoidingView
        behavior={
          Platform.OS === "ios"
            ? "padding"
            : Platform.OS === "android"
            ? "height"
            : undefined
        }
        style={styles.keyboardAvoid}
      >
        <Pressable
          style={[
            styles.backdrop,
            isDesktop && styles.backdropDesktop,
            isDesktop
              ? {
                  paddingTop: Math.max(spacing.lg, insets.top + spacing.md),
                  paddingBottom: Math.max(spacing.lg, insets.bottom + spacing.md),
                  paddingLeft: Math.max(spacing.lg, insets.left + spacing.md),
                  paddingRight: Math.max(spacing.lg, insets.right + spacing.md),
                }
              : { paddingTop: insets.top + spacing.md },
          ]}
          onPress={onClose}
        >
          <Pressable
            style={[
              styles.sheet,
              isDesktop && styles.sheetDesktop,
              !isDesktop && {
                paddingBottom: insets.bottom,
                paddingLeft: insets.left,
                paddingRight: insets.right,
              },
            ]}
            onPress={() => {}}
          >
            {!isDesktop ? <View style={styles.handle} /> : null}

            <View style={styles.header}>
              <View style={{ flex: 1 }}>
                <Text style={[styles.eyebrow, { color: theme.badgeText }]}>
                  {edition.name} · {draw.name}
                </Text>
                <Text style={styles.title}>
                  {round?.name ?? `Round ${match.round_number}`}
                </Text>
                {match.played_at ? (
                  <Text style={styles.subMeta}>
                    Played {formatDate(match.played_at)}
                  </Text>
                ) : round?.deadline_date ? (
                  <Text style={styles.subMeta}>
                    Deadline: {formatShortDeadline(round.deadline_date)}
                  </Text>
                ) : null}
              </View>
              <Pressable
                onPress={onClose}
                hitSlop={10}
                style={styles.closeBtn}
                accessibilityLabel="Close match details"
              >
                <Ionicons name="close" size={20} color={colors.textSecondary} />
              </Pressable>
            </View>

            <ScrollView
              style={[styles.body, isDesktop && styles.bodyDesktop]}
              contentContainerStyle={styles.bodyContent}
              keyboardShouldPersistTaps="handled"
            >
              {/* Entrants + Score Box */}
              <View style={styles.matchBox}>
                <EntrantDetailBlock
                  entrant={entrantA}
                  isWinner={aWon}
                  hasHandicap={edition.has_handicap_ruleset}
                  theme={theme}
                  onNavigateCompetitor={handleOpenCompetitor}
                />
                <View style={styles.vsDivider} />
                <EntrantDetailBlock
                  entrant={entrantB}
                  isWinner={bWon}
                  hasHandicap={edition.has_handicap_ruleset}
                  theme={theme}
                  onNavigateCompetitor={handleOpenCompetitor}
                />

                <View style={styles.resultStrip}>
                  <View style={{ flex: 1 }}>
                    <Text style={styles.resultLabel}>Result</Text>
                    <Text style={styles.resultValue}>
                      {formattedSets ||
                        match.raw_score ||
                        (match.outcome_type === "bye"
                          ? "Bye (Automatic advance)"
                          : "Scheduled / Not yet played")}
                    </Text>
                    {formattedSets &&
                    match.raw_score &&
                    match.raw_score !== formattedSets ? (
                      <Text style={styles.rawScoreHint}>
                        Sheet entry: {match.raw_score}
                      </Text>
                    ) : null}
                  </View>
                  {outcomePill ? (
                    <Badge label={outcomePill.label} variant={outcomePill.variant} />
                  ) : null}
                </View>

                {finalsScheduleLine ? (
                  <View style={styles.finalsScheduleStrip}>
                    <Ionicons
                      name="time-outline"
                      size={14}
                      color={theme.badgeText}
                    />
                    <Text style={[styles.finalsScheduleText, { color: theme.badgeText }]}>
                      Finals Day · {finalsScheduleLine}
                    </Text>
                  </View>
                ) : null}

                {matchRulesLine ? (
                  <View
                    style={[
                      styles.matchRulesStrip,
                      {
                        backgroundColor: theme.accentSoft,
                        borderColor: `${theme.accent}33`,
                      },
                    ]}
                  >
                    <Ionicons
                      name="tennisball-outline"
                      size={14}
                      color={theme.badgeText}
                    />
                    <Text
                      style={[styles.matchRulesText, { color: theme.badgeText }]}
                    >
                      {matchRulesLine}
                    </Text>
                  </View>
                ) : null}
              </View>

              {/* Inline Organiser Result Entry */}
              {canEditResult ? (
                eligibility === "awaiting_entrants" ||
                eligibility === "awaiting_feeder" ? (
                  <View style={styles.organiserInfoBox}>
                    <Ionicons
                      name="time-outline"
                      size={16}
                      color={colors.textMuted}
                    />
                    <Text style={styles.organiserInfoText}>
                      Both sides must be decided before a result can be recorded.
                    </Text>
                  </View>
                ) : eligibility === "editable" && !isEditing ? (
                  <View style={styles.organiserCollapsedWrap}>
                    {renderFeedbackBanner()}
                    <Button
                      label={
                        needsScoreEntry
                          ? "Add Score / Edit Result"
                          : "Edit Result"
                      }
                      variant="outline"
                      size="sm"
                      onPress={handleStartEdit}
                    />
                  </View>
                ) : eligibility === "editable" && isEditing && entrantA && entrantB ? (
                  <View style={styles.organiserCard}>
                    <View style={styles.organiserHeader}>
                      <Text style={styles.organiserTitle}>
                        {isAlreadyDecided ? "Edit Result" : "Record Result"}
                      </Text>
                      <Badge label="Organiser" variant="amber" />
                    </View>

                    {renderFeedbackBanner()}

                    <View style={styles.fieldGroup}>
                      <Text style={styles.fieldLabel}>Winner</Text>
                      {[entrantA, entrantB].map((ent) => {
                        const selected = winnerId === ent.id;
                        return (
                          <Pressable
                            key={ent.id}
                            disabled={matchMutation.isPending}
                            onPress={() => {
                              setWinnerId(ent.id);
                              setConfirmClear(false);
                            }}
                            style={[
                              styles.winnerOption,
                              selected && {
                                borderColor: theme.accent,
                                backgroundColor: theme.accentSoft,
                              },
                            ]}
                          >
                            <View style={{ flex: 1 }}>
                              <Text
                                style={[
                                  styles.winnerOptionName,
                                  selected && { color: theme.badgeText },
                                ]}
                              >
                                {ent.display_label}
                              </Text>
                              {ent.effective_grade ? (
                                <Text style={styles.winnerOptionGrade}>
                                  Grade {ent.effective_grade}
                                </Text>
                              ) : null}
                            </View>
                            <Ionicons
                              name={
                                selected
                                  ? "checkmark-circle"
                                  : "ellipse-outline"
                              }
                              size={20}
                              color={
                                selected ? theme.accent : colors.textMuted
                              }
                            />
                          </Pressable>
                        );
                      })}
                    </View>

                    <View style={styles.fieldGroup}>
                      <Text style={styles.fieldLabel}>Outcome</Text>
                      <View style={styles.outcomeRow}>
                        {ORGANISER_MATCH_OUTCOMES.map((opt) => {
                          const active = outcomeType === opt;
                          return (
                            <Pressable
                              key={opt}
                              disabled={matchMutation.isPending}
                              onPress={() => {
                                setOutcomeType(opt);
                                setConfirmClear(false);
                              }}
                              style={[
                                styles.outcomePill,
                                active && {
                                  backgroundColor: theme.primary,
                                  borderColor: theme.primary,
                                },
                              ]}
                            >
                              <Text
                                style={[
                                  styles.outcomePillText,
                                  active && styles.outcomePillTextActive,
                                ]}
                              >
                                {OUTCOME_LABELS[opt]}
                              </Text>
                            </Pressable>
                          );
                        })}
                      </View>
                    </View>

                    {outcomeType === "completed" || outcomeType === "retired" ? (
                      <View style={styles.fieldGroup}>
                        <Text style={styles.fieldLabel}>
                          {outcomeType === "retired"
                            ? "Score at Retirement (optional)"
                            : "Score"}
                        </Text>
                        <TextInput
                          value={rawScore}
                          onChangeText={(txt) => {
                            setRawScore(txt);
                            setConfirmClear(false);
                          }}
                          editable={!matchMutation.isPending}
                          autoCapitalize="none"
                          autoCorrect={false}
                          placeholder={
                            outcomeType === "retired"
                              ? "e.g. 6-4 2-1 (optional)"
                              : usesMatchTb10
                              ? "e.g. 6-4 3-6 10-7"
                              : "e.g. 6-4 6-3"
                          }
                          placeholderTextColor={colors.textMuted}
                          style={styles.textInput}
                        />
                        {outcomeType === "completed" ? (
                          <Text style={styles.fieldHint}>
                            {usesMatchTb10
                              ? "Winner's score first (e.g. 6-4 6-3 or 6-4 3-6 10-7)"
                              : edition.has_handicap_ruleset
                              ? "Winner's score first (e.g. 6-4 6-3 or 6-4 3-6 2-0)"
                              : "Winner's score first (e.g. 6-4 6-3 or 6-4 3-6 6-4)"}
                          </Text>
                        ) : null}
                      </View>
                    ) : null}

                    <View style={styles.fieldGroup}>
                      <Text style={styles.fieldLabel}>Played Date (optional)</Text>
                      <View style={styles.dateRow}>
                        <TextInput
                          value={playedAt}
                          onChangeText={(txt) => {
                            setPlayedAt(txt);
                            setConfirmClear(false);
                          }}
                          editable={!matchMutation.isPending}
                          placeholder="YYYY-MM-DD"
                          placeholderTextColor={colors.textMuted}
                          autoCapitalize="none"
                          autoCorrect={false}
                          style={[styles.textInput, styles.dateInput]}
                        />
                        <Pressable
                          disabled={matchMutation.isPending}
                          onPress={() => {
                            setPlayedAt(getTodayIsoDate());
                            setConfirmClear(false);
                          }}
                          style={styles.todayBtn}
                        >
                          <Text style={styles.todayBtnText}>Today</Text>
                        </Pressable>
                        {playedAt.trim().length > 0 ? (
                          <Pressable
                            disabled={matchMutation.isPending}
                            onPress={() => {
                              setPlayedAt("");
                              setConfirmClear(false);
                            }}
                            hitSlop={8}
                            accessibilityLabel="Clear played date"
                          >
                            <Ionicons
                              name="close-circle"
                              size={20}
                              color={colors.textMuted}
                            />
                          </Pressable>
                        ) : null}
                      </View>
                    </View>

                    <View style={styles.organiserActions}>
                      <Button
                        label="Save Result"
                        disabled={winnerId === null || matchMutation.isPending}
                        loading={matchMutation.isPending}
                        onPress={handleSave}
                      />
                      {isAlreadyDecided ? (
                        <View style={styles.secondaryActionsRow}>
                          <Button
                            label="Cancel"
                            variant="outline"
                            size="sm"
                            disabled={matchMutation.isPending}
                            onPress={handleCancelEdit}
                            style={{ flex: 1 }}
                          />
                          <Button
                            label={confirmClear ? "Confirm Clear" : "Clear Result"}
                            variant={confirmClear ? "danger" : "outline"}
                            size="sm"
                            disabled={matchMutation.isPending}
                            onPress={handleClear}
                            style={{ flex: 1 }}
                          />
                        </View>
                      ) : null}
                    </View>
                  </View>
                ) : null
              ) : null}

              {/* Brookside Court-Side Starting Handicap Card */}
              {edition.has_handicap_ruleset &&
              entrantA &&
              entrantB &&
              !entrantA.is_bye &&
              !entrantB.is_bye &&
              !entrantA.is_pending_feeder &&
              !entrantB.is_pending_feeder ? (
              <View
                style={[
                  styles.handicapCard,
                  {
                    backgroundColor: theme.accentSoft,
                    borderColor: `${theme.accent}44`,
                  },
                ]}
              >
                <View style={styles.hcHeaderRow}>
                  <Text style={[styles.hcTitle, { color: theme.badgeText }]}>
                    Court-Side Starting Score
                  </Text>
                  {hc?.table_used ? (
                    <Badge
                      label={formatHandicapTableLabel(
                        hc.table_used,
                        hc.mixed_uses_women_table ??
                          handicapRuleset?.mixed_uses_women_table
                      )}
                      variant="neutral"
                    />
                  ) : null}
                </View>

                {draw.gender_category === "mixed" ? (
                  <View style={styles.exemptionNote}>
                    <Ionicons
                      name="information-circle-outline"
                      size={16}
                      color="#92400E"
                    />
                    <Text style={styles.exemptionText}>
                      {(hc?.mixed_uses_women_table ??
                        handicapRuleset?.mixed_uses_women_table)
                        ? "Historic Ruleset (2003–2005): Mixed Doubles matches use Table 2 (Women & Mixed) rather than Table 1."
                        : "Mixed Doubles Exemption: Mixed pairs use their standalone Mixed rating directly in Table 1 (Table 3 is never applied)."}
                    </Text>
                  </View>
                ) : null}

                {handicapQuery.isLoading ? (
                  <View style={styles.hcLoading}>
                    <ActivityIndicator size="small" color={theme.accent} />
                    <Text style={styles.hcLoadingText}>
                      Calculating court handicap...
                    </Text>
                  </View>
                ) : handicapQuery.error ? (
                  <Text style={styles.tbcText}>
                    {(handicapQuery.error as Error).message}
                  </Text>
                ) : hc ? (
                  <>
                    {hasTable3Derivation ? (
                      <View style={styles.derivationBox}>
                        <Text style={styles.derivationTitle}>
                          Table 3 Doubles Grade Derivation
                        </Text>
                        {derivA?.used_table_3 ? (
                          <Text style={styles.derivationLine}>
                            {entrantA.display_label}:{" "}
                            <Text style={styles.derivationBold}>
                              {derivA.input_grades.join(" + ")} →{" "}
                              {derivA.combined_grade}
                            </Text>
                          </Text>
                        ) : null}
                        {derivB?.used_table_3 ? (
                          <Text style={styles.derivationLine}>
                            {entrantB.display_label}:{" "}
                            <Text style={styles.derivationBold}>
                              {derivB.input_grades.join(" + ")} →{" "}
                              {derivB.combined_grade}
                            </Text>
                          </Text>
                        ) : null}
                      </View>
                    ) : null}

                    {hc.status === "ok" &&
                    hc.higher_serving &&
                    hc.lower_serving &&
                    hc.higher_grade &&
                    hc.lower_grade ? (
                      <>
                        {higherSideName && higherSideName !== "Level" ? (
                          <Text style={styles.higherCaption}>
                            Higher-rated side: {higherSideName} (Grade{" "}
                            {hc.higher_grade}) vs Grade {hc.lower_grade}
                          </Text>
                        ) : (
                          <Text style={styles.higherCaption}>
                            Level matchup: Grade {hc.higher_grade} vs Grade{" "}
                            {hc.lower_grade}
                          </Text>
                        )}

                        <View style={styles.scoreGrid}>
                          <View style={styles.scoreCol}>
                            <Text style={styles.srvLabel}>
                              Higher ({hc.higher_grade}) serves
                            </Text>
                            <Text
                              style={[
                                styles.srvValue,
                                { color: theme.badgeText },
                              ]}
                            >
                              {formatHandicapPoints(hc.higher_serving.higher)} /{" "}
                              {formatHandicapPoints(hc.higher_serving.lower)}
                            </Text>
                          </View>
                          <View style={styles.scoreCol}>
                            <Text style={styles.srvLabel}>
                              Lower ({hc.lower_grade}) serves
                            </Text>
                            <Text
                              style={[
                                styles.srvValue,
                                { color: theme.badgeText },
                              ]}
                            >
                              {formatHandicapPoints(hc.lower_serving.higher)} /{" "}
                              {formatHandicapPoints(hc.lower_serving.lower)}
                            </Text>
                          </View>
                        </View>

                        <Pressable
                          onPress={() => {
                            const rowKey = `${hc.higher_grade}:${hc.lower_grade}`;
                            onClose();
                            onJumpToFormula(hc.table_used, rowKey);
                          }}
                          style={[
                            styles.formulaBtn,
                            { backgroundColor: theme.accent },
                          ]}
                        >
                          <Text style={styles.formulaBtnText}>
                            View Row {hc.higher_grade}:{hc.lower_grade} in Formula
                            Table →
                          </Text>
                        </Pressable>
                      </>
                    ) : (
                      <View style={styles.tbcBanner}>
                        <Text style={styles.tbcText}>
                          {hc.reason ||
                            "One or both sides have a TBC / unrated grade — confirm with the tournament organiser before play."}
                        </Text>
                      </View>
                    )}
                  </>
                ) : null}
              </View>
            ) : null}
          </ScrollView>
        </Pressable>
      </Pressable>
      </KeyboardAvoidingView>
    </Modal>
  );
}

const styles = StyleSheet.create({
  keyboardAvoid: {
    flex: 1,
  },
  backdrop: {
    flex: 1,
    backgroundColor: "rgba(15, 23, 42, 0.52)",
    justifyContent: "flex-end",
  },
  backdropDesktop: {
    justifyContent: "center",
    alignItems: "center",
    padding: spacing.lg,
  },
  sheet: {
    width: "100%",
    maxHeight: "88%",
    backgroundColor: colors.surface,
    borderTopLeftRadius: 22,
    borderTopRightRadius: 22,
  },
  sheetDesktop: {
    maxWidth: 520,
    borderRadius: radii.lg,
  },
  handle: {
    width: 38,
    height: 4,
    borderRadius: radii.pill,
    backgroundColor: colors.borderStrong,
    alignSelf: "center",
    marginTop: spacing.sm,
  },
  header: {
    flexDirection: "row",
    alignItems: "flex-start",
    justifyContent: "space-between",
    gap: spacing.md,
    paddingHorizontal: spacing.lg,
    paddingTop: spacing.md,
    paddingBottom: spacing.md,
    borderBottomWidth: 1,
    borderBottomColor: colors.border,
  },
  eyebrow: {
    fontSize: 11,
    fontWeight: "800",
    letterSpacing: 0.7,
    textTransform: "uppercase",
  },
  title: {
    fontSize: 20,
    fontWeight: "800",
    color: colors.text,
    marginTop: 2,
  },
  subMeta: {
    fontSize: 13,
    fontWeight: "500",
    color: colors.textMuted,
    marginTop: 2,
  },
  closeBtn: {
    padding: 6,
    borderRadius: radii.pill,
    backgroundColor: colors.surfaceMuted,
  },
  body: {
    flexShrink: 1,
  },
  bodyDesktop: {
    maxHeight: 560,
  },
  bodyContent: {
    padding: spacing.lg,
    gap: spacing.md,
    paddingBottom: spacing.xl,
  },
  matchBox: {
    backgroundColor: colors.bg,
    borderRadius: radii.lg,
    borderWidth: 1,
    borderColor: colors.border,
    padding: spacing.md,
    gap: spacing.sm,
  },
  entrantRow: {
    flexDirection: "row",
    alignItems: "center",
    justifyContent: "space-between",
    gap: spacing.sm,
    paddingVertical: 4,
  },
  entrantRowWinner: {
    backgroundColor: "rgba(33, 120, 68, 0.06)",
    borderRadius: radii.sm,
    paddingHorizontal: 6,
  },
  entrantInfo: {
    flex: 1,
    gap: 2,
  },
  entrantNameRow: {
    flexDirection: "row",
    flexWrap: "wrap",
    alignItems: "center",
    gap: 6,
  },
  memberLinks: {
    flexDirection: "row",
    flexWrap: "wrap",
    alignItems: "center",
  },
  memberName: {
    fontSize: 15,
    fontWeight: "600",
    color: colors.textSecondary,
  },
  memberLink: {
    color: colors.linkBlue,
  },
  memberNameWin: {
    fontWeight: "800",
    color: colors.text,
  },
  amp: {
    fontSize: 14,
    color: colors.textMuted,
  },
  winnerLabel: {
    fontSize: 12,
    fontWeight: "800",
  },
  tbdText: {
    fontSize: 14,
    fontStyle: "italic",
    color: colors.textMuted,
  },
  gradePill: {
    paddingHorizontal: 8,
    paddingVertical: 3,
    borderRadius: radii.sm,
  },
  gradePillText: {
    fontSize: 12,
    fontWeight: "800",
  },
  vsDivider: {
    height: 1,
    backgroundColor: colors.border,
  },
  resultStrip: {
    flexDirection: "row",
    alignItems: "center",
    justifyContent: "space-between",
    borderTopWidth: 1,
    borderTopColor: colors.borderStrong,
    paddingTop: spacing.sm,
    marginTop: 2,
    gap: spacing.sm,
  },
  resultLabel: {
    fontSize: 11,
    fontWeight: "700",
    color: colors.textMuted,
    textTransform: "uppercase",
    letterSpacing: 0.5,
  },
  resultValue: {
    fontSize: 15,
    fontWeight: "800",
    color: colors.text,
    marginTop: 2,
    fontVariant: ["tabular-nums"],
  },
  rawScoreHint: {
    fontSize: 12,
    color: colors.textMuted,
    marginTop: 2,
  },
  matchRulesStrip: {
    flexDirection: "row",
    alignItems: "center",
    gap: 6,
    borderWidth: 1,
    borderRadius: radii.md,
    paddingHorizontal: spacing.sm,
    paddingVertical: 6,
    marginTop: 2,
  },
  matchRulesText: {
    flex: 1,
    fontSize: 12,
    fontWeight: "600",
    lineHeight: 16,
  },
  handicapCard: {
    borderRadius: radii.lg,
    borderWidth: 1,
    padding: spacing.md,
    gap: spacing.sm,
  },
  hcHeaderRow: {
    flexDirection: "row",
    alignItems: "center",
    justifyContent: "space-between",
    gap: spacing.sm,
  },
  hcTitle: {
    fontSize: 14,
    fontWeight: "800",
    textTransform: "uppercase",
    letterSpacing: 0.4,
  },
  exemptionNote: {
    flexDirection: "row",
    alignItems: "flex-start",
    gap: 6,
    backgroundColor: colors.incompleteBg,
    borderRadius: radii.md,
    padding: spacing.sm,
    borderWidth: 1,
    borderColor: "#FDE68A",
  },
  exemptionText: {
    flex: 1,
    fontSize: 12,
    fontWeight: "600",
    color: "#92400E",
  },
  derivationBox: {
    backgroundColor: colors.surface,
    borderRadius: radii.md,
    padding: spacing.sm,
    gap: 3,
    borderWidth: 1,
    borderColor: colors.border,
  },
  derivationTitle: {
    fontSize: 11,
    fontWeight: "800",
    color: colors.textMuted,
    textTransform: "uppercase",
  },
  derivationLine: {
    fontSize: 13,
    color: colors.textSecondary,
  },
  derivationBold: {
    fontWeight: "800",
    color: colors.text,
  },
  higherCaption: {
    fontSize: 12,
    fontWeight: "600",
    color: colors.textSecondary,
  },
  scoreGrid: {
    flexDirection: "row",
    gap: spacing.sm,
  },
  scoreCol: {
    flex: 1,
    backgroundColor: colors.surface,
    borderRadius: radii.md,
    padding: spacing.md,
    alignItems: "center",
    borderWidth: 1,
    borderColor: colors.border,
  },
  srvLabel: {
    fontSize: 12,
    fontWeight: "600",
    color: colors.textMuted,
    textAlign: "center",
  },
  srvValue: {
    fontSize: 18,
    fontWeight: "800",
    marginTop: 4,
    fontVariant: ["tabular-nums"],
  },
  formulaBtn: {
    borderRadius: radii.md,
    paddingVertical: 11,
    paddingHorizontal: spacing.md,
    alignItems: "center",
    marginTop: 2,
  },
  formulaBtnText: {
    fontSize: 13,
    fontWeight: "800",
    color: colors.white,
  },
  hcLoading: {
    flexDirection: "row",
    alignItems: "center",
    gap: spacing.sm,
    paddingVertical: spacing.sm,
  },
  hcLoadingText: {
    fontSize: 13,
    color: colors.textMuted,
  },
  tbcBanner: {
    backgroundColor: colors.incompleteBg,
    borderRadius: radii.md,
    padding: spacing.sm,
  },
  tbcText: {
    fontSize: 13,
    fontWeight: "600",
    color: "#92400E",
  },
  organiserInfoBox: {
    flexDirection: "row",
    alignItems: "center",
    gap: 8,
    paddingHorizontal: spacing.md,
    paddingVertical: spacing.sm,
    borderRadius: radii.md,
    backgroundColor: colors.surfaceMuted,
    borderWidth: 1,
    borderColor: colors.border,
  },
  organiserInfoText: {
    flex: 1,
    fontSize: 12,
    fontWeight: "600",
    color: colors.textMuted,
  },
  organiserCollapsedWrap: {
    gap: spacing.sm,
  },
  organiserCard: {
    backgroundColor: colors.surface,
    borderRadius: radii.lg,
    borderWidth: 1,
    borderColor: colors.borderStrong,
    padding: spacing.md,
    gap: spacing.md,
  },
  organiserHeader: {
    flexDirection: "row",
    alignItems: "center",
    justifyContent: "space-between",
    gap: spacing.sm,
  },
  organiserTitle: {
    fontSize: 15,
    fontWeight: "800",
    color: colors.text,
  },
  feedbackBanner: {
    borderRadius: radii.md,
    borderWidth: 1,
    paddingHorizontal: spacing.sm + 2,
    paddingVertical: spacing.sm,
  },
  feedbackOk: {
    backgroundColor: colors.winBg,
    borderColor: "#BBF7D0",
  },
  feedbackWarn: {
    backgroundColor: colors.incompleteBg,
    borderColor: "#FDE68A",
  },
  feedbackErr: {
    backgroundColor: colors.dangerSoft,
    borderColor: "#FECACA",
  },
  feedbackText: {
    fontSize: 13,
    fontWeight: "700",
  },
  feedbackTextOk: {
    color: colors.winText,
  },
  feedbackTextWarn: {
    color: "#92400E",
  },
  feedbackTextErr: {
    color: colors.danger,
  },
  fieldGroup: {
    gap: 6,
  },
  fieldLabel: {
    fontSize: 12,
    fontWeight: "700",
    color: colors.textSecondary,
    textTransform: "uppercase",
    letterSpacing: 0.4,
  },
  fieldHint: {
    fontSize: 12,
    color: colors.textMuted,
    fontWeight: "500",
  },
  winnerOption: {
    flexDirection: "row",
    alignItems: "center",
    gap: spacing.sm,
    paddingHorizontal: spacing.md,
    paddingVertical: spacing.sm + 2,
    borderRadius: radii.md,
    borderWidth: 1.5,
    borderColor: colors.borderStrong,
    backgroundColor: colors.bg,
  },
  winnerOptionName: {
    fontSize: 14,
    fontWeight: "700",
    color: colors.text,
  },
  winnerOptionGrade: {
    fontSize: 12,
    fontWeight: "600",
    color: colors.textMuted,
    marginTop: 1,
  },
  outcomeRow: {
    flexDirection: "row",
    flexWrap: "wrap",
    gap: 6,
  },
  outcomePill: {
    paddingHorizontal: 11,
    paddingVertical: 7,
    borderRadius: radii.md,
    borderWidth: 1,
    borderColor: colors.borderStrong,
    backgroundColor: colors.surfaceMuted,
  },
  outcomePillText: {
    fontSize: 12,
    fontWeight: "700",
    color: colors.textSecondary,
  },
  outcomePillTextActive: {
    color: colors.white,
    fontWeight: "800",
  },
  textInput: {
    borderWidth: 1,
    borderColor: colors.borderStrong,
    borderRadius: radii.md,
    backgroundColor: colors.bg,
    paddingHorizontal: spacing.md,
    paddingVertical: spacing.sm + 2,
    fontSize: 15,
    fontWeight: "600",
    color: colors.text,
  },
  dateRow: {
    flexDirection: "row",
    alignItems: "center",
    gap: spacing.sm,
  },
  dateInput: {
    flex: 1,
    fontVariant: ["tabular-nums"],
  },
  todayBtn: {
    paddingHorizontal: 12,
    paddingVertical: 9,
    borderRadius: radii.md,
    borderWidth: 1,
    borderColor: colors.borderStrong,
    backgroundColor: colors.surfaceMuted,
  },
  todayBtnText: {
    fontSize: 12,
    fontWeight: "700",
    color: colors.navy,
  },
  organiserActions: {
    gap: spacing.sm,
    paddingTop: 2,
  },
  secondaryActionsRow: {
    flexDirection: "row",
    gap: spacing.sm,
  },
  finalsScheduleStrip: {
    flexDirection: "row",
    alignItems: "center",
    gap: 6,
    paddingHorizontal: spacing.md,
    paddingVertical: 8,
    borderTopWidth: 1,
    borderTopColor: colors.border,
    backgroundColor: colors.bg,
  },
  finalsScheduleText: {
    flex: 1,
    fontSize: 12,
    fontWeight: "700",
  },
});
