import { Ionicons } from "@expo/vector-icons";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useRouter } from "expo-router";
import React, { useEffect, useMemo, useState } from "react";
import {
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
import { useScreenQuery } from "../../hooks/useScreenQuery";
import type {
  CompetitionDrawStatusOut,
  CompetitionEnteredMatchOut,
  CompetitionPlayableMatchOut,
  DoublesSideDerivation,
  HandicapCalcOut,
} from "../../api/types";
import { useAuth } from "../../auth/AuthContext";
import { useCompetitions } from "../../competitions/CompetitionContext";
import { formatMatchRulesLine } from "../../competitions/competitionRules";
import {
  BROOKSIDE_DECIDER_LOSER_GAMES,
  MATCH_TB10_LOSER_POINTS,
  type PlayerOutcomeChoice,
  STANDARD_LOSER_GAMES,
  type ScoreFormState,
  type ScoringFormat,
  applyMatchOutcomeChange,
  applySetWinnerChange,
  buildPlayerSubmitPayload,
  createDefaultScoreForm,
  formatBrooksideDeciderLabel,
  formatMatchTb10Label,
  formatScoreFormPreview,
  formatStandardSetLabel,
  hydrateScoreFormFromEnteredMatch,
  needsThirdSet,
  resolveEffectiveThirdSetFormat,
} from "../../competitions/competitionScoreEntry";
import {
  type CompetitionTheme,
  formatHandicapPoints,
  formatHandicapTableLabel,
  formatShortDeadline,
  getCompetitionTheme,
} from "../../theme/competitionThemes";
import { colors, radii, spacing } from "../../theme/tokens";
import {
  Badge,
  Button,
  Card,
  EmptyState,
  ErrorState,
  LoadingState,
  OutcomeBadge,
  PageScroll,
  SectionHeader,
} from "../ui";

function asDerivationSide(raw: unknown): DoublesSideDerivation | null {
  if (!raw || typeof raw !== "object") return null;
  const rec = raw as Record<string, unknown>;
  if (
    !Array.isArray(rec.input_grades) ||
    typeof rec.combined_grade !== "string"
  ) {
    return null;
  }
  return {
    input_grades: rec.input_grades.map((g) => String(g)),
    combined_grade: rec.combined_grade,
    used_table_3: Boolean(rec.used_table_3),
  };
}

function InlineMatchHandicapBox({
  match,
  hc,
  theme,
}: {
  match: CompetitionPlayableMatchOut;
  hc: HandicapCalcOut;
  theme: CompetitionTheme;
}) {
  const derivA = asDerivationSide(hc.doubles_derivation?.side_a);
  const derivB = asDerivationSide(hc.doubles_derivation?.side_b);
  const hasTable3 = Boolean(derivA?.used_table_3 || derivB?.used_table_3);
  const myDeriv = match.my_side === "a" ? derivA : derivB;
  const oppDeriv = match.my_side === "a" ? derivB : derivA;

  const higherCaption =
    hc.higher_side === "level"
      ? `Level matchup: Grade ${hc.higher_grade} vs Grade ${hc.lower_grade}`
      : hc.higher_side === match.my_side
      ? `${match.is_doubles ? "Your pair" : "You"} higher rated (Grade ${
          hc.higher_grade
        }) vs Grade ${hc.lower_grade}`
      : `${match.opponent_label} higher rated (Grade ${hc.higher_grade}) vs Grade ${hc.lower_grade}`;

  return (
    <View
      style={[
        styles.hcBox,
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
        <Badge
          label={formatHandicapTableLabel(
            hc.table_used,
            hc.mixed_uses_women_table
          )}
          variant="neutral"
        />
      </View>

      {hasTable3 ? (
        <View style={styles.hcDerivBox}>
          {myDeriv?.used_table_3 ? (
            <Text style={styles.hcDerivLine}>
              {match.is_doubles ? "Your pair" : "You"}:{" "}
              <Text style={styles.hcDerivBold}>
                {myDeriv.input_grades.join(" + ")} → {myDeriv.combined_grade}
              </Text>
            </Text>
          ) : null}
          {oppDeriv?.used_table_3 ? (
            <Text style={styles.hcDerivLine}>
              {match.opponent_label}:{" "}
              <Text style={styles.hcDerivBold}>
                {oppDeriv.input_grades.join(" + ")} → {oppDeriv.combined_grade}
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
          <Text style={styles.hcCaption}>{higherCaption}</Text>
          <View style={styles.hcGrid}>
            <View style={styles.hcCol}>
              <Text style={styles.hcSrvLabel}>
                Higher ({hc.higher_grade}) serves
              </Text>
              <Text style={[styles.hcSrvVal, { color: theme.badgeText }]}>
                {formatHandicapPoints(hc.higher_serving.higher)} /{" "}
                {formatHandicapPoints(hc.higher_serving.lower)}
              </Text>
            </View>
            <View style={styles.hcCol}>
              <Text style={styles.hcSrvLabel}>
                Lower ({hc.lower_grade}) serves
              </Text>
              <Text style={[styles.hcSrvVal, { color: theme.badgeText }]}>
                {formatHandicapPoints(hc.lower_serving.higher)} /{" "}
                {formatHandicapPoints(hc.lower_serving.lower)}
              </Text>
            </View>
          </View>
        </>
      ) : (
        <Text style={styles.hcTbcText}>
          {hc.reason ||
            "One or both sides have a TBC grade — confirm handicap with the organiser before play."}
        </Text>
      )}
    </View>
  );
}

function StructuredScoreEditor({
  form,
  onChange,
  scoringFormat,
  isDoubles,
  oppLabel,
  theme,
  disabled,
}: {
  form: ScoreFormState;
  onChange: (next: ScoreFormState) => void;
  scoringFormat: ScoringFormat;
  isDoubles: boolean;
  oppLabel: string;
  theme: CompetitionTheme;
  disabled?: boolean;
}) {
  const meLabel = isDoubles ? "We Won" : "I Won";
  const oppShortLabel = isDoubles ? "Opponents Won" : "I Lost";
  const isSpecial = form.outcome === "retired" || form.outcome === "walkover";
  const showThirdSet = needsThirdSet(form);
  const matchWinner = form.outcome === "lost" ? "opp" : "me";
  const previewText = formatScoreFormPreview(form, scoringFormat);

  const renderStandardSetCard = (setNum: 1 | 2 | 3) => {
    const isSet3 = setNum === 3;
    const winner =
      setNum === 1
        ? form.set1Winner
        : setNum === 2
        ? form.set2Winner
        : matchWinner;
    const loserGames =
      setNum === 1
        ? form.set1LoserGames
        : setNum === 2
        ? form.set2LoserGames
        : form.set3StdLoserGames;
    const tbValue =
      setNum === 1 ? form.set1Tb : setNum === 2 ? form.set2Tb : form.set3StdTb;

    const setLoserGames = (g: number) => {
      if (setNum === 1) {
        onChange({
          ...form,
          set1LoserGames: g,
          set1Tb: g === 6 ? form.set1Tb : "",
        });
      } else if (setNum === 2) {
        onChange({
          ...form,
          set2LoserGames: g,
          set2Tb: g === 6 ? form.set2Tb : "",
        });
      } else {
        onChange({
          ...form,
          set3StdLoserGames: g,
          set3StdTb: g === 6 ? form.set3StdTb : "",
        });
      }
    };

    const setTbText = (txt: string) => {
      if (setNum === 1) onChange({ ...form, set1Tb: txt });
      else if (setNum === 2) onChange({ ...form, set2Tb: txt });
      else onChange({ ...form, set3StdTb: txt });
    };

    return (
      <View key={`std-set-${setNum}`} style={styles.setCard}>
        <View style={styles.setHeaderRow}>
          <Text style={styles.setTitle}>
            {isSet3 ? "Set 3 (Decider)" : `Set ${setNum}`}
          </Text>
          {isSet3 ? (
            <Badge
              label={winner === "me" ? `${meLabel} Set 3` : `${oppLabel} Won Set 3`}
              variant={winner === "me" ? "green" : "neutral"}
            />
          ) : (
            <View style={styles.setWinnerToggle}>
              {(
                [
                  ["me", isDoubles ? "We Won" : "You Won"],
                  ["opp", "Opp Won"],
                ] as const
              ).map(([side, lbl]) => {
                const active = winner === side;
                return (
                  <Pressable
                    key={side}
                    disabled={disabled}
                    onPress={() =>
                      onChange(applySetWinnerChange(form, setNum, side))
                    }
                    style={[
                      styles.miniSegBtn,
                      active && {
                        backgroundColor: theme.primary,
                        borderColor: theme.primary,
                      },
                    ]}
                  >
                    <Text
                      style={[
                        styles.miniSegText,
                        active && styles.miniSegTextActive,
                      ]}
                    >
                      {lbl}
                    </Text>
                  </Pressable>
                );
              })}
            </View>
          )}
        </View>

        {isSet3 && scoringFormat !== "match_tb10_optional" ? (
          <Text style={styles.setSubNote}>
            Standard 3rd set with 7-point tiebreak at 6–6
          </Text>
        ) : null}

        <View style={styles.gamesPillGrid}>
          {STANDARD_LOSER_GAMES.map((g) => {
            const active = loserGames === g;
            return (
              <Pressable
                key={`s${setNum}-g-${g}`}
                disabled={disabled}
                onPress={() => setLoserGames(g)}
                style={[
                  styles.scorePill,
                  active && styles.scorePillActive,
                ]}
              >
                <Text
                  style={[
                    styles.scorePillText,
                    active && styles.scorePillTextActive,
                  ]}
                >
                  {formatStandardSetLabel(g)}
                </Text>
              </Pressable>
            );
          })}
        </View>

        {loserGames === 6 ? (
          <View style={styles.tbRow}>
            <Text style={styles.tbLabel}>Tiebreak loser points (optional)</Text>
            <TextInput
              value={tbValue}
              onChangeText={setTbText}
              editable={!disabled}
              keyboardType="number-pad"
              placeholder="e.g. 4"
              placeholderTextColor={colors.textMuted}
              maxLength={2}
              style={styles.tbInput}
            />
          </View>
        ) : null}
      </View>
    );
  };

  return (
    <View style={{ gap: spacing.md }}>
      {/* Outcome */}
      <View style={styles.stepBlock}>
        <Text style={styles.stepLabel}>2. Match Outcome</Text>
        <View style={styles.segRow}>
          <Pressable
            disabled={disabled}
            onPress={() => onChange(applyMatchOutcomeChange(form, "won"))}
            style={[
              styles.segBtn,
              form.outcome === "won" && styles.segBtnActive,
            ]}
          >
            <Text
              style={[
                styles.segText,
                form.outcome === "won" && styles.segTextActive,
              ]}
            >
              {meLabel}
            </Text>
          </Pressable>
          <Pressable
            disabled={disabled}
            onPress={() => onChange(applyMatchOutcomeChange(form, "lost"))}
            style={[
              styles.segBtn,
              form.outcome === "lost" && styles.segBtnActive,
            ]}
          >
            <Text
              style={[
                styles.segText,
                form.outcome === "lost" && styles.segTextActive,
              ]}
            >
              {isDoubles ? "We Lost" : "I Lost"}
            </Text>
          </Pressable>
          <Pressable
            disabled={disabled}
            onPress={() =>
              onChange(
                applyMatchOutcomeChange(
                  form,
                  isSpecial ? form.outcome : "retired"
                )
              )
            }
            style={[styles.segBtn, isSpecial && styles.segBtnActive]}
          >
            <Text style={[styles.segText, isSpecial && styles.segTextActive]}>
              Ret. / W/O
            </Text>
          </Pressable>
        </View>

        {isSpecial ? (
          <View style={styles.subOptions}>
            <Text style={styles.subPrompt}>Reason</Text>
            <View style={styles.segRow}>
              <Pressable
                disabled={disabled}
                onPress={() =>
                  onChange(applyMatchOutcomeChange(form, "retired"))
                }
                style={[
                  styles.segBtn,
                  form.outcome === "retired" && styles.segBtnActive,
                ]}
              >
                <Text
                  style={[
                    styles.segText,
                    form.outcome === "retired" && styles.segTextActive,
                  ]}
                >
                  Injury / Retirement
                </Text>
              </Pressable>
              <Pressable
                disabled={disabled}
                onPress={() =>
                  onChange(applyMatchOutcomeChange(form, "walkover"))
                }
                style={[
                  styles.segBtn,
                  form.outcome === "walkover" && styles.segBtnActive,
                ]}
              >
                <Text
                  style={[
                    styles.segText,
                    form.outcome === "walkover" && styles.segTextActive,
                  ]}
                >
                  Walkover
                </Text>
              </Pressable>
            </View>

            <Text style={styles.subPrompt}>Match Winner</Text>
            <View style={styles.segRow}>
              <Pressable
                disabled={disabled}
                onPress={() => onChange({ ...form, specialWinner: "me" })}
                style={[
                  styles.segBtn,
                  form.specialWinner === "me" && styles.segBtnActive,
                ]}
              >
                <Text
                  style={[
                    styles.segText,
                    form.specialWinner === "me" && styles.segTextActive,
                  ]}
                >
                  {meLabel}
                </Text>
              </Pressable>
              <Pressable
                disabled={disabled}
                onPress={() => onChange({ ...form, specialWinner: "opp" })}
                style={[
                  styles.segBtn,
                  form.specialWinner === "opp" && styles.segBtnActive,
                ]}
              >
                <Text
                  style={[
                    styles.segText,
                    form.specialWinner === "opp" && styles.segTextActive,
                  ]}
                >
                  {oppLabel ? `${oppLabel} Won` : oppShortLabel}
                </Text>
              </Pressable>
            </View>
          </View>
        ) : null}
      </View>

      {/* Score */}
      <View style={styles.stepBlock}>
        <Text style={styles.stepLabel}>
          {form.outcome === "walkover"
            ? "3. Walkover Details"
            : form.outcome === "retired"
            ? "3. Score at Retirement (Optional)"
            : "3. Set Scores"}
        </Text>

        {form.outcome === "walkover" ? (
          <View style={styles.infoNoteBox}>
            <Text style={styles.infoNoteText}>
              No set scores are needed for a walkover.
            </Text>
          </View>
        ) : form.outcome === "retired" ? (
          <View style={{ gap: spacing.sm }}>
            {form.retiredSets.map((rs, idx) => (
              <View key={`ret-set-${idx}`} style={styles.retSetRow}>
                <Text style={styles.retSetTitle}>Set {idx + 1}</Text>
                <View style={styles.retCounterCol}>
                  <Text style={styles.retCounterLabel}>
                    {isDoubles ? "Us" : "You"}
                  </Text>
                  <View style={styles.retStepper}>
                    <Pressable
                      disabled={disabled}
                      onPress={() => {
                        const next = [...form.retiredSets];
                        next[idx] = { ...rs, myGames: Math.max(0, rs.myGames - 1) };
                        onChange({ ...form, retiredSets: next });
                      }}
                      style={styles.stepBtnSmall}
                    >
                      <Text style={styles.stepBtnSmallText}>−</Text>
                    </Pressable>
                    <Text style={styles.retCountVal}>{rs.myGames}</Text>
                    <Pressable
                      disabled={disabled}
                      onPress={() => {
                        const next = [...form.retiredSets];
                        next[idx] = { ...rs, myGames: Math.min(30, rs.myGames + 1) };
                        onChange({ ...form, retiredSets: next });
                      }}
                      style={styles.stepBtnSmall}
                    >
                      <Text style={styles.stepBtnSmallText}>+</Text>
                    </Pressable>
                  </View>
                </View>

                <View style={styles.retCounterCol}>
                  <Text style={styles.retCounterLabel}>Opp</Text>
                  <View style={styles.retStepper}>
                    <Pressable
                      disabled={disabled}
                      onPress={() => {
                        const next = [...form.retiredSets];
                        next[idx] = { ...rs, oppGames: Math.max(0, rs.oppGames - 1) };
                        onChange({ ...form, retiredSets: next });
                      }}
                      style={styles.stepBtnSmall}
                    >
                      <Text style={styles.stepBtnSmallText}>−</Text>
                    </Pressable>
                    <Text style={styles.retCountVal}>{rs.oppGames}</Text>
                    <Pressable
                      disabled={disabled}
                      onPress={() => {
                        const next = [...form.retiredSets];
                        next[idx] = { ...rs, oppGames: Math.min(30, rs.oppGames + 1) };
                        onChange({ ...form, retiredSets: next });
                      }}
                      style={styles.stepBtnSmall}
                    >
                      <Text style={styles.stepBtnSmallText}>+</Text>
                    </Pressable>
                  </View>
                </View>

                <Pressable
                  disabled={disabled}
                  onPress={() => {
                    onChange({
                      ...form,
                      retiredSets: form.retiredSets.filter((_, i) => i !== idx),
                    });
                  }}
                  hitSlop={8}
                  accessibilityLabel={`Remove Set ${idx + 1}`}
                >
                  <Ionicons name="trash-outline" size={18} color={colors.danger} />
                </Pressable>
              </View>
            ))}

            {form.retiredSets.length < 3 ? (
              <Button
                label={
                  form.retiredSets.length === 0
                    ? "+ Add Partial Set Score"
                    : `+ Add Set ${form.retiredSets.length + 1}`
                }
                variant="outline"
                size="sm"
                disabled={disabled}
                onPress={() =>
                  onChange({
                    ...form,
                    retiredSets: [
                      ...form.retiredSets,
                      { myGames: 0, oppGames: 0, tb: null },
                    ],
                  })
                }
              />
            ) : null}
          </View>
        ) : (
          <View style={{ gap: spacing.sm }}>
            {renderStandardSetCard(1)}
            {renderStandardSetCard(2)}

            {showThirdSet ? (
              scoringFormat === "handicap_win_by_two" ? (
                <View style={styles.setCard}>
                  <View style={styles.setHeaderRow}>
                    <Text style={styles.setTitle}>Set 3 (Decider)</Text>
                    <Badge
                      label={
                        matchWinner === "me"
                          ? `${meLabel} Set 3`
                          : `${oppLabel} Won Set 3`
                      }
                      variant={matchWinner === "me" ? "green" : "neutral"}
                    />
                  </View>
                  <Text style={styles.setSubNote}>
                    Brookside 3rd set: play until 2 clear games (2–0, 3–1, 4–2, …)
                  </Text>

                  <View style={styles.gamesPillGrid}>
                    {BROOKSIDE_DECIDER_LOSER_GAMES.map((g) => {
                      const active = form.set3DeciderLoserGames === g;
                      return (
                        <Pressable
                          key={`decider-${g}`}
                          disabled={disabled}
                          onPress={() =>
                            onChange({ ...form, set3DeciderLoserGames: g })
                          }
                          style={[
                            styles.scorePill,
                            active && styles.scorePillActive,
                          ]}
                        >
                          <Text
                            style={[
                              styles.scorePillText,
                              active && styles.scorePillTextActive,
                            ]}
                          >
                            {formatBrooksideDeciderLabel(g)}
                          </Text>
                        </Pressable>
                      );
                    })}
                  </View>

                  <View style={styles.deciderStepperRow}>
                    <Text style={styles.deciderStepperLabel}>
                      Longer set (11–9+):
                    </Text>
                    <View style={styles.retStepper}>
                      <Pressable
                        disabled={disabled || form.set3DeciderLoserGames <= 0}
                        onPress={() =>
                          onChange({
                            ...form,
                            set3DeciderLoserGames: Math.max(
                              0,
                              form.set3DeciderLoserGames - 1
                            ),
                          })
                        }
                        style={styles.stepBtnSmall}
                      >
                        <Text style={styles.stepBtnSmallText}>−</Text>
                      </Pressable>
                      <Text style={styles.deciderCustomVal}>
                        {formatBrooksideDeciderLabel(form.set3DeciderLoserGames)}
                      </Text>
                      <Pressable
                        disabled={disabled || form.set3DeciderLoserGames >= 48}
                        onPress={() =>
                          onChange({
                            ...form,
                            set3DeciderLoserGames: Math.min(
                              48,
                              form.set3DeciderLoserGames + 1
                            ),
                          })
                        }
                        style={styles.stepBtnSmall}
                      >
                        <Text style={styles.stepBtnSmallText}>+</Text>
                      </Pressable>
                    </View>
                  </View>
                </View>
              ) : (
                <>
                  {scoringFormat === "match_tb10_optional" ? (
                    <View style={styles.optionalSet3Bar}>
                      <Text style={styles.optionalSet3Label}>
                        3rd Set Played As:
                      </Text>
                      <View style={styles.setWinnerToggle}>
                        {(
                          [
                            ["match_tb10", "10-pt Tie-Break"],
                            ["full_set", "Full 3rd Set"],
                          ] as const
                        ).map(([modeOpt, modeLabel]) => {
                          const active = form.set3Mode === modeOpt;
                          return (
                            <Pressable
                              key={modeOpt}
                              disabled={disabled}
                              onPress={() =>
                                onChange({ ...form, set3Mode: modeOpt })
                              }
                              style={[
                                styles.miniSegBtn,
                                active && {
                                  backgroundColor: theme.primary,
                                  borderColor: theme.primary,
                                },
                              ]}
                            >
                              <Text
                                style={[
                                  styles.miniSegText,
                                  active && styles.miniSegTextActive,
                                ]}
                              >
                                {modeLabel}
                              </Text>
                            </Pressable>
                          );
                        })}
                      </View>
                    </View>
                  ) : null}

                  {scoringFormat === "match_tb10" ||
                  (scoringFormat === "match_tb10_optional" &&
                    form.set3Mode === "match_tb10") ? (
                    <View style={styles.setCard}>
                      <View style={styles.setHeaderRow}>
                        <Text style={styles.setTitle}>
                          Set 3 (10-pt Tie-Break)
                        </Text>
                        <Badge
                          label={
                            matchWinner === "me"
                              ? `${meLabel} Match TB`
                              : `${oppLabel} Won Match TB`
                          }
                          variant={matchWinner === "me" ? "green" : "neutral"}
                        />
                      </View>
                      <Text style={styles.setSubNote}>
                        10-point championship tie-break (first to 10, win by 2)
                      </Text>

                      <View style={styles.gamesPillGrid}>
                        {MATCH_TB10_LOSER_POINTS.map((pts) => {
                          const active = form.set3Tb10LoserPoints === pts;
                          return (
                            <Pressable
                              key={`tb10-${pts}`}
                              disabled={disabled}
                              onPress={() =>
                                onChange({
                                  ...form,
                                  set3Tb10LoserPoints: pts,
                                })
                              }
                              style={[
                                styles.scorePill,
                                active && styles.scorePillActive,
                              ]}
                            >
                              <Text
                                style={[
                                  styles.scorePillText,
                                  active && styles.scorePillTextActive,
                                ]}
                              >
                                {formatMatchTb10Label(pts)}
                              </Text>
                            </Pressable>
                          );
                        })}
                      </View>

                      <View style={styles.deciderStepperRow}>
                        <Text style={styles.deciderStepperLabel}>
                          Extended tie-break (11–9+):
                        </Text>
                        <View style={styles.retStepper}>
                          <Pressable
                            disabled={
                              disabled || form.set3Tb10LoserPoints <= 0
                            }
                            onPress={() =>
                              onChange({
                                ...form,
                                set3Tb10LoserPoints: Math.max(
                                  0,
                                  form.set3Tb10LoserPoints - 1
                                ),
                              })
                            }
                            style={styles.stepBtnSmall}
                          >
                            <Text style={styles.stepBtnSmallText}>−</Text>
                          </Pressable>
                          <Text style={styles.deciderCustomVal}>
                            {formatMatchTb10Label(form.set3Tb10LoserPoints)}
                          </Text>
                          <Pressable
                            disabled={
                              disabled || form.set3Tb10LoserPoints >= 97
                            }
                            onPress={() =>
                              onChange({
                                ...form,
                                set3Tb10LoserPoints: Math.min(
                                  97,
                                  form.set3Tb10LoserPoints + 1
                                ),
                              })
                            }
                            style={styles.stepBtnSmall}
                          >
                            <Text style={styles.stepBtnSmallText}>+</Text>
                          </Pressable>
                        </View>
                      </View>
                    </View>
                  ) : (
                    renderStandardSetCard(3)
                  )}
                </>
              )
            ) : null}
          </View>
        )}

        <View style={styles.previewStrip}>
          <Text style={styles.previewLabel}>Score Preview</Text>
          <Text style={styles.previewValue}>{previewText}</Text>
        </View>
      </View>
    </View>
  );
}

function statusBadgeProps(st: CompetitionDrawStatusOut): {
  label: string;
  variant: "blue" | "amber" | "green" | "neutral" | "gold" | "silver";
} {
  switch (st.status) {
    case "champion":
      return { label: "🏆 Champion", variant: "gold" };
    case "runner_up":
      return { label: "🥈 Runner-Up", variant: "silver" };
    case "awaiting_opponent":
      return { label: "Through", variant: "blue" };
    case "awaiting_plate_draw":
      return st.plate_opt_out
        ? { label: "Plate Opted Out", variant: "neutral" }
        : { label: "Plate Queue", variant: "amber" };
    case "in_plate":
      return { label: "In Plate", variant: "blue" };
    case "knocked_out":
      return { label: "Knocked Out", variant: "neutral" };
    default:
      return { label: "Pending", variant: "neutral" };
  }
}

export function CompetitionEnterResultScreen({ slug }: { slug: string }) {
  const router = useRouter();
  const insets = useSafeAreaInsets();
  const queryClient = useQueryClient();
  const { user, isHydrating } = useAuth();
  const { competitions } = useCompetitions();

  const compMeta = useMemo(
    () => competitions.find((c) => c.slug === slug) ?? null,
    [competitions, slug]
  );

  const [selectedMatchId, setSelectedMatchId] = useState<number | null>(null);
  const [form, setForm] = useState<ScoreFormState>(() =>
    createDefaultScoreForm("won")
  );
  const [feedback, setFeedback] = useState<{
    type: "success" | "error";
    text: string;
  } | null>(null);

  const [editingMatch, setEditingMatch] =
    useState<CompetitionEnteredMatchOut | null>(null);
  const [editForm, setEditForm] = useState<ScoreFormState>(() =>
    createDefaultScoreForm("won")
  );
  const [editError, setEditError] = useState<string | null>(null);
  const [deletingMatch, setDeletingMatch] =
    useState<CompetitionEnteredMatchOut | null>(null);

  const { data, isLoading, error, refetch } = useScreenQuery({
    queryKey: ["competition-result-entry", slug, user?.id ?? "anon"],
    enabled: Boolean(user && slug),
    queryFn: async () => {
      const { data, error } = await apiClient.GET(
        "/v1/competitions/{slug}/results/entry/",
        { params: { path: { slug } } }
      );
      if (error || !data) {
        throw new Error(
          extractApiError(error, "Could not load competition result entry.")
        );
      }
      return data;
    },
  });

  const theme = getCompetitionTheme(
    slug,
    data?.competition_type ?? compMeta?.competition_type,
    data?.accent_color ?? compMeta?.accent_color
  );

  const playableMatches = data?.playable_matches ?? [];
  const defaultScoringFormat: ScoringFormat = resolveEffectiveThirdSetFormat(
    null,
    data?.scoring_format
  );

  useEffect(() => {
    if (playableMatches.length === 1) {
      const onlyId = playableMatches[0].match_id;
      if (selectedMatchId !== onlyId) {
        setSelectedMatchId(onlyId);
        setForm(createDefaultScoreForm("won"));
      }
    } else if (
      selectedMatchId !== null &&
      !playableMatches.some((m) => m.match_id === selectedMatchId)
    ) {
      setSelectedMatchId(null);
    }
  }, [playableMatches, selectedMatchId]);

  const selectedMatch = useMemo(
    () =>
      playableMatches.find((m) => m.match_id === selectedMatchId) ?? null,
    [playableMatches, selectedMatchId]
  );

  const selectedScoringFormat = resolveEffectiveThirdSetFormat(
    selectedMatch?.third_set_format,
    defaultScoringFormat
  );
  const editScoringFormat = resolveEffectiveThirdSetFormat(
    editingMatch?.third_set_format,
    defaultScoringFormat
  );

  const invalidateCompetitionCaches = async () => {
    await Promise.all([
      queryClient.invalidateQueries({ queryKey: ["competition-result-entry"] }),
      queryClient.invalidateQueries({ queryKey: ["competition-draw"] }),
      queryClient.invalidateQueries({ queryKey: ["competition-edition"] }),
      queryClient.invalidateQueries({ queryKey: ["competition-stats"] }),
      queryClient.invalidateQueries({ queryKey: ["competitor-profile"] }),
      queryClient.invalidateQueries({
        queryKey: ["organiser-brookside-workspace"],
      }),
      queryClient.invalidateQueries({
        queryKey: ["organiser-brookside-editions"],
      }),
      queryClient.invalidateQueries({ queryKey: ["organiser-workspace"] }),
      queryClient.invalidateQueries({ queryKey: ["organiser-editions"] }),
      queryClient.invalidateQueries({ queryKey: ["organiser-matches-sheet"] }),
      queryClient.invalidateQueries({ queryKey: ["organiser-plate-preview"] }),
    ]);
  };

  const submitMutation = useMutation({
    mutationFn: async () => {
      if (!selectedMatch) {
        throw new Error("Please select a match first.");
      }
      const body = buildPlayerSubmitPayload(form, selectedScoringFormat);
      const { data: res, error } = await apiClient.POST(
        "/v1/competitions/{slug}/results/entry/{match_id}/",
        {
          params: { path: { slug, match_id: selectedMatch.match_id } },
          body,
        }
      );
      if (error || !res) {
        throw new Error(extractApiError(error, "Failed to save match result."));
      }
      return res;
    },
    onSuccess: async (res) => {
      setSelectedMatchId(null);
      setForm(createDefaultScoreForm("won"));
      setFeedback({ type: "success", text: res.detail });
      await invalidateCompetitionCaches();
    },
    onError: (err: Error) => {
      setFeedback({ type: "error", text: err.message });
    },
  });

  const editMutation = useMutation({
    mutationFn: async () => {
      if (!editingMatch) throw new Error("No match selected.");
      const body = buildPlayerSubmitPayload(editForm, editScoringFormat);
      const { data: res, error } = await apiClient.PUT(
        "/v1/competitions/{slug}/results/entry/{match_id}/",
        {
          params: { path: { slug, match_id: editingMatch.match_id } },
          body,
        }
      );
      if (error || !res) {
        throw new Error(extractApiError(error, "Could not update match result."));
      }
      return res;
    },
    onSuccess: async (res) => {
      setEditingMatch(null);
      setEditError(null);
      setFeedback({ type: "success", text: res.detail });
      await invalidateCompetitionCaches();
    },
    onError: (err: Error) => {
      setEditError(err.message);
    },
  });

  const deleteMutation = useMutation({
    mutationFn: async (matchId: number) => {
      const { data: res, error } = await apiClient.DELETE(
        "/v1/competitions/{slug}/results/entry/{match_id}/",
        { params: { path: { slug, match_id: matchId } } }
      );
      if (error || !res) {
        throw new Error(extractApiError(error, "Could not delete match result."));
      }
      return res;
    },
    onSuccess: async (res) => {
      setDeletingMatch(null);
      setFeedback({ type: "success", text: res.detail });
      await invalidateCompetitionCaches();
    },
    onError: (err: Error) => {
      setDeletingMatch(null);
      setFeedback({ type: "error", text: err.message });
    },
  });

  const plateOptOutMutation = useMutation({
    mutationFn: async ({
      entrantId,
      optOut,
    }: {
      entrantId: number;
      optOut: boolean;
    }) => {
      const { data: res, error } = await apiClient.POST(
        "/v1/competitions/{slug}/results/plate-opt-out/{entrant_id}/",
        {
          params: { path: { slug, entrant_id: entrantId } },
          body: { opt_out: optOut },
        }
      );
      if (error || !res) {
        throw new Error(extractApiError(error, "Could not update Plate status."));
      }
      return res;
    },
    onSuccess: async (res) => {
      setFeedback({ type: "success", text: res.detail });
      await invalidateCompetitionCaches();
    },
    onError: (err: Error) => {
      setFeedback({ type: "error", text: err.message });
    },
  });

  const openEditModal = (m: CompetitionEnteredMatchOut) => {
    setEditError(null);
    setEditingMatch(m);
    const matchFmt = resolveEffectiveThirdSetFormat(
      m.third_set_format,
      defaultScoringFormat
    );
    setEditForm(hydrateScoreFormFromEnteredMatch(m, matchFmt));
  };

  if (isHydrating || (user && isLoading)) {
    return (
      <PageScroll>
        <LoadingState label="Loading tournament result entry..." />
      </PageScroll>
    );
  }

  if (!user) {
    return (
      <PageScroll>
        <EmptyState
          title="Sign in to enter a tournament result"
          message="Log in with your club account to record match scores, check starting handicaps, and manage Plate availability."
          action={
            <Button label="Log In" onPress={() => router.push("/login")} />
          }
        />
      </PageScroll>
    );
  }

  if (error || !data) {
    return (
      <PageScroll>
        <ErrorState
          message={
            (error as Error)?.message || "Unable to load competition result entry."
          }
          onRetry={() => void refetch()}
        />
      </PageScroll>
    );
  }

  const edition = data.edition;
  const drawsHref = edition
    ? `/competitions/${encodeURIComponent(slug)}/${edition.year}?tab=draws`
    : `/competitions/${encodeURIComponent(slug)}?tab=draws`;
  const rulesHref = edition
    ? `/competitions/${encodeURIComponent(slug)}/${edition.year}?tab=rules`
    : `/competitions/${encodeURIComponent(slug)}?tab=rules`;

  const otherStatuses = data.draw_statuses.filter((s) => s.status !== "ready");

  return (
    <PageScroll>
      {/* Header */}
      <Card
        style={{
          borderTopWidth: 4,
          borderTopColor: theme.accent,
        }}
      >
        <View style={styles.headerRow}>
          <View style={{ flex: 1, minWidth: 200 }}>
            <Text style={styles.title}>Enter Result</Text>
            <Text style={styles.subtitle}>
              {edition
                ? `${edition.name} · ${playableMatches.length} ready · ${data.entered_matches.length} played`
                : data.competition_name}
            </Text>
          </View>
          <View style={styles.headerActions}>
            <Button
              label="View Draws →"
              variant="outline"
              size="sm"
              onPress={() => router.push(drawsHref as never)}
            />
            {edition?.has_handicap_ruleset ? (
              <Button
                label="Ratings & Rules"
                variant="outline"
                size="sm"
                onPress={() => router.push(rulesHref as never)}
              />
            ) : edition?.rules_config ? (
              <Button
                label="Rules & Format"
                variant="outline"
                size="sm"
                onPress={() => router.push(rulesHref as never)}
              />
            ) : null}
          </View>
        </View>
      </Card>

      {feedback ? (
        <Card
          style={[
            styles.banner,
            feedback.type === "error" ? styles.bannerErr : styles.bannerOk,
          ]}
        >
          <Text
            style={[
              styles.bannerText,
              {
                color:
                  feedback.type === "error" ? colors.danger : colors.courtGreen,
              },
            ]}
          >
            {feedback.text}
          </Text>
        </Card>
      ) : null}

      {!data.is_open || !edition ? (
        <EmptyState
          title="Result Entry Closed"
          message={
            data.closed_reason ||
            "Result entry is only open while a tournament is live."
          }
          action={
            <Button
              label="Browse Tournament"
              variant="outline"
              onPress={() =>
                router.push(`/competitions/${encodeURIComponent(slug)}` as never)
              }
            />
          }
        />
      ) : !data.has_competitor_profile ? (
        <EmptyState
          title="No Tournament Entry Found"
          message={`Your account is not linked to an entry in ${edition.name}. If you entered and expect to see your matches, please contact the tournament organiser.`}
        />
      ) : (
        <>
          {/* 1. Record Match */}
          <Card>
            <SectionHeader
              title="Record Match"
              right={
                <Badge
                  label={`${playableMatches.length} ready`}
                  variant={playableMatches.length > 0 ? "blue" : "neutral"}
                />
              }
            />

            {playableMatches.length === 0 ? (
              <Text style={styles.emptyText}>
                You have no matches ready to record right now. See your
                tournament status and entered matches below.
              </Text>
            ) : (
              <View style={{ gap: spacing.lg }}>
                <View>
                  <Text style={styles.stepLabel}>
                    1. Which match did you play?
                  </Text>
                  <View style={styles.matchList}>
                    {playableMatches.map((m) => {
                      const selected = selectedMatchId === m.match_id;
                      const deadline = formatShortDeadline(m.deadline_date);
                      return (
                        <Pressable
                          key={m.match_id}
                          onPress={() => {
                            setSelectedMatchId(m.match_id);
                            setForm(createDefaultScoreForm("won"));
                            setFeedback(null);
                          }}
                          style={[
                            styles.matchCard,
                            selected && {
                              borderColor: theme.accent,
                              backgroundColor: theme.accentSoft,
                            },
                          ]}
                        >
                          <View style={styles.matchCardTop}>
                            <View style={styles.matchTagRow}>
                              <Badge label={m.draw_name} variant="navy" />
                              <Badge label={m.round_name} variant="blue" />
                              {m.is_plate ? (
                                <Badge label="Plate" variant="amber" />
                              ) : null}
                            </View>
                            {deadline ? (
                              <Text style={styles.deadlineText}>
                                by {deadline}
                              </Text>
                            ) : null}
                          </View>

                          <View style={styles.matchCardBody}>
                            <View style={{ flex: 1, gap: 2 }}>
                              <Text style={styles.matchOppName}>
                                vs {m.opponent_label}
                                {m.opponent_grade
                                  ? ` (Grade ${m.opponent_grade})`
                                  : ""}
                              </Text>
                              {m.partner_name ? (
                                <Text style={styles.matchMeta}>
                                  Partner: {m.partner_name}
                                  {m.my_grade ? ` (Team ${m.my_grade})` : ""}
                                </Text>
                              ) : m.my_grade ? (
                                <Text style={styles.matchMeta}>
                                  Your grade: {m.my_grade}
                                </Text>
                              ) : null}
                            </View>
                            <View style={styles.oppLinksCol}>
                              {m.opponent_members
                                .filter((mem) => mem.competitor_id !== null)
                                .map((mem) => (
                                  <Pressable
                                    key={`${m.match_id}-${mem.slot}`}
                                    onPress={(e) => {
                                      e.stopPropagation();
                                      router.push(
                                        `/competitor/${
                                          mem.competitor_slug ||
                                          mem.competitor_id
                                        }` as never
                                      );
                                    }}
                                  >
                                    <Badge
                                      label={
                                        m.opponent_members.length > 1
                                          ? `${mem.display_name.split(" ")[0]} ↗`
                                          : "Profile ↗"
                                      }
                                    />
                                  </Pressable>
                                ))}
                            </View>
                          </View>

                          {m.handicap ? (
                            <InlineMatchHandicapBox
                              match={m}
                              hc={m.handicap}
                              theme={theme}
                            />
                          ) : !edition.has_handicap_ruleset &&
                            (edition.rules_config || m.third_set_format) ? (
                            (() => {
                              const line = formatMatchRulesLine(
                                m.third_set_format,
                                edition.rules_config
                              );
                              return line ? (
                                <View
                                  style={[
                                    styles.matchRuleStrip,
                                    {
                                      backgroundColor: theme.accentSoft,
                                      borderColor: `${theme.accent}33`,
                                    },
                                  ]}
                                >
                                  <Ionicons
                                    name="tennisball-outline"
                                    size={13}
                                    color={theme.badgeText}
                                  />
                                  <Text
                                    style={[
                                      styles.matchRuleStripText,
                                      { color: theme.badgeText },
                                    ]}
                                  >
                                    {line}
                                  </Text>
                                </View>
                              ) : null;
                            })()
                          ) : null}
                        </Pressable>
                      );
                    })}
                  </View>
                </View>

                {selectedMatch ? (
                  <>
                    <StructuredScoreEditor
                      form={form}
                      onChange={setForm}
                      scoringFormat={selectedScoringFormat}
                      isDoubles={selectedMatch.is_doubles}
                      oppLabel={selectedMatch.opponent_label}
                      theme={theme}
                      disabled={submitMutation.isPending}
                    />

                    <Button
                      label="Submit Match Result"
                      disabled={!selectedMatch || submitMutation.isPending}
                      loading={submitMutation.isPending}
                      onPress={() => submitMutation.mutate()}
                    />
                  </>
                ) : (
                  <Text style={styles.pickPromptText}>
                    Tap one of your matches above to enter its result.
                  </Text>
                )}
              </View>
            )}
          </Card>

          {/* 2. Your Tournament Status */}
          {otherStatuses.length > 0 ? (
            <Card>
              <SectionHeader
                title="Your Tournament Status"
                subtitle={`${otherStatuses.length} draw${
                  otherStatuses.length === 1 ? "" : "s"
                }`}
              />
              <View style={{ gap: spacing.sm }}>
                {otherStatuses.map((st) => {
                  const badge = statusBadgeProps(st);
                  return (
                    <View
                      key={`${st.draw_id}-${st.status}`}
                      style={styles.statusRow}
                    >
                      <View style={styles.statusTop}>
                        <Text style={styles.statusDrawName}>{st.draw_name}</Text>
                        <Badge label={badge.label} variant={badge.variant} />
                      </View>
                      <Text style={styles.statusSummary}>{st.summary}</Text>
                      {st.status === "awaiting_plate_draw" &&
                      st.opponent_label ? (
                        <Text style={styles.statusSubMeta}>
                          Lost {st.reached_round_name} vs {st.opponent_label}
                          {st.score_display ? ` (${st.score_display})` : ""}
                        </Text>
                      ) : st.status === "knocked_out" && st.score_display ? (
                        <Text style={styles.statusSubMeta}>
                          Score: {st.score_display}
                        </Text>
                      ) : null}

                      <View style={styles.statusActions}>
                        {st.can_toggle_plate_opt_out &&
                        st.main_entrant_id !== null &&
                        st.main_entrant_id !== undefined ? (
                          <Button
                            label={
                              st.plate_opt_out
                                ? "Opt Back Into Plate"
                                : "Opt Out of Plate"
                            }
                            variant={st.plate_opt_out ? "secondary" : "outline"}
                            size="sm"
                            loading={
                              plateOptOutMutation.isPending &&
                              plateOptOutMutation.variables?.entrantId ===
                                st.main_entrant_id
                            }
                            onPress={() =>
                              plateOptOutMutation.mutate({
                                entrantId: st.main_entrant_id!,
                                optOut: !st.plate_opt_out,
                              })
                            }
                          />
                        ) : null}
                        <Button
                          label="View Draw →"
                          variant="outline"
                          size="sm"
                          onPress={() =>
                            router.push(
                              `/competitions/${encodeURIComponent(slug)}/${
                                edition.year
                              }/${encodeURIComponent(st.draw_slug)}` as never
                            )
                          }
                        />
                      </View>
                    </View>
                  );
                })}
              </View>
            </Card>
          ) : null}

          {/* 3. Your Entered Matches */}
          <Card>
            <SectionHeader
              title="Your Entered Matches"
              subtitle={`${data.entered_matches.length} recorded in ${edition.name}`}
            />
            {data.entered_matches.length === 0 ? (
              <Text style={styles.emptyText}>No matches recorded yet.</Text>
            ) : (
              data.entered_matches.map((m) => (
                <View key={m.match_id} style={styles.enteredRow}>
                  <OutcomeBadge code={m.did_win ? "W" : "L"} />
                  <View style={{ flex: 1, gap: 2 }}>
                    <Text style={styles.enteredDrawMeta}>
                      {m.draw_name} · {m.round_name}
                    </Text>
                    <Text style={styles.enteredOpp}>vs {m.opponent_label}</Text>
                    <Text style={styles.enteredMeta}>
                      {m.score_display}
                      {m.played_at ? ` · ${m.played_at}` : ""}
                    </Text>
                    {!m.can_edit && m.lock_reason ? (
                      <Text style={styles.lockReasonText}>{m.lock_reason}</Text>
                    ) : null}
                  </View>
                  {m.can_edit ? (
                    <View style={styles.rowActions}>
                      <Button
                        label="Edit"
                        variant="outline"
                        size="sm"
                        onPress={() => openEditModal(m)}
                      />
                      <Button
                        label="Delete"
                        variant="danger"
                        size="sm"
                        onPress={() => setDeletingMatch(m)}
                      />
                    </View>
                  ) : (
                    <Badge label="Locked" variant="neutral" />
                  )}
                </View>
              ))
            )}
          </Card>
        </>
      )}

      {/* Edit Modal */}
      <Modal
        visible={Boolean(editingMatch)}
        transparent
        statusBarTranslucent
        navigationBarTranslucent
        animationType="fade"
        onRequestClose={() => setEditingMatch(null)}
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
          <View
            style={[
              styles.modalBackdrop,
              {
                paddingTop: Math.max(spacing.lg, insets.top + spacing.md),
                paddingBottom: Math.max(spacing.lg, insets.bottom + spacing.md),
                paddingLeft: Math.max(spacing.lg, insets.left + spacing.md),
                paddingRight: Math.max(spacing.lg, insets.right + spacing.md),
              },
            ]}
          >
            <Card style={[styles.modalCard, styles.editModalCard]}>
              <ScrollView
                showsVerticalScrollIndicator={false}
                keyboardShouldPersistTaps="handled"
                contentContainerStyle={styles.modalScrollContent}
              >
                <Text style={styles.modalTitle}>
                  Edit {editingMatch?.draw_name} ({editingMatch?.round_name})
                </Text>
                <Text style={styles.modalSub}>
                  vs {editingMatch?.opponent_label}
                </Text>

                {editError ? (
                  <View style={[styles.banner, styles.bannerErr]}>
                    <Text style={[styles.bannerText, { color: colors.danger }]}>
                      {editError}
                    </Text>
                  </View>
                ) : null}

                {editingMatch ? (
                  <StructuredScoreEditor
                    form={editForm}
                    onChange={setEditForm}
                    scoringFormat={editScoringFormat}
                    isDoubles={editingMatch.is_doubles}
                    oppLabel={editingMatch.opponent_label}
                    theme={theme}
                    disabled={editMutation.isPending}
                  />
                ) : null}

                <View style={styles.modalActions}>
                  <Button
                    label="Cancel"
                    variant="outline"
                    size="sm"
                    disabled={editMutation.isPending}
                    onPress={() => setEditingMatch(null)}
                  />
                  <Button
                    label="Save Changes"
                    size="sm"
                    loading={editMutation.isPending}
                    onPress={() => {
                      setEditError(null);
                      editMutation.mutate();
                    }}
                  />
                </View>
              </ScrollView>
            </Card>
          </View>
        </KeyboardAvoidingView>
      </Modal>

      {/* Delete Confirmation Modal */}
      <Modal
        visible={Boolean(deletingMatch)}
        transparent
        statusBarTranslucent
        navigationBarTranslucent
        animationType="fade"
        onRequestClose={() => setDeletingMatch(null)}
      >
        <View
          style={[
            styles.modalBackdrop,
            {
              paddingTop: Math.max(spacing.lg, insets.top + spacing.md),
              paddingBottom: Math.max(spacing.lg, insets.bottom + spacing.md),
              paddingLeft: Math.max(spacing.lg, insets.left + spacing.md),
              paddingRight: Math.max(spacing.lg, insets.right + spacing.md),
            },
          ]}
        >
          <Card style={styles.modalCard}>
            <Text style={styles.modalTitle}>Delete Match Result?</Text>
            <Text style={styles.modalBody}>
              This will clear the result for{" "}
              <Text style={{ fontWeight: "700" }}>
                {deletingMatch?.draw_name} ({deletingMatch?.round_name}) vs{" "}
                {deletingMatch?.opponent_label}
              </Text>
              , remove the winner from the next unplayed round, and reset any
              pending Plate slot.
            </Text>
            <View style={styles.modalActions}>
              <Button
                label="Cancel"
                variant="outline"
                size="sm"
                onPress={() => setDeletingMatch(null)}
              />
              <Button
                label="Delete Result"
                variant="danger"
                size="sm"
                loading={deleteMutation.isPending}
                onPress={() =>
                  deletingMatch && deleteMutation.mutate(deletingMatch.match_id)
                }
              />
            </View>
          </Card>
        </View>
      </Modal>
    </PageScroll>
  );
}

const styles = StyleSheet.create({
  keyboardAvoid: {
    flex: 1,
  },
  headerRow: {
    flexDirection: "row",
    flexWrap: "wrap",
    alignItems: "center",
    justifyContent: "space-between",
    gap: spacing.md,
  },
  title: {
    fontSize: 22,
    fontWeight: "800",
    color: colors.text,
  },
  subtitle: {
    fontSize: 14,
    color: colors.textMuted,
    fontWeight: "500",
    marginTop: 2,
  },
  headerActions: {
    flexDirection: "row",
    flexWrap: "wrap",
    gap: spacing.sm,
  },
  banner: {
    padding: spacing.md,
  },
  bannerOk: {
    backgroundColor: colors.winBg,
    borderColor: "#BBF7D0",
  },
  bannerErr: {
    backgroundColor: colors.dangerSoft,
    borderColor: "#FECACA",
  },
  bannerText: {
    fontSize: 14,
    fontWeight: "600",
  },
  emptyText: {
    fontSize: 14,
    color: colors.textMuted,
  },
  pickPromptText: {
    fontSize: 13,
    fontWeight: "600",
    color: colors.textMuted,
    textAlign: "center",
    paddingVertical: spacing.sm,
  },
  stepBlock: {
    gap: spacing.xs + 2,
  },
  stepLabel: {
    fontSize: 14,
    fontWeight: "700",
    color: colors.text,
    marginBottom: spacing.xs,
  },
  matchList: {
    gap: spacing.sm,
  },
  matchCard: {
    padding: spacing.md,
    borderRadius: radii.md,
    borderWidth: 1.5,
    borderColor: colors.borderStrong,
    backgroundColor: colors.surface,
    gap: spacing.sm,
  },
  matchCardTop: {
    flexDirection: "row",
    alignItems: "center",
    justifyContent: "space-between",
    gap: spacing.sm,
    flexWrap: "wrap",
  },
  matchTagRow: {
    flexDirection: "row",
    alignItems: "center",
    flexWrap: "wrap",
    gap: 5,
  },
  deadlineText: {
    fontSize: 12,
    fontWeight: "700",
    color: colors.textMuted,
  },
  matchCardBody: {
    flexDirection: "row",
    alignItems: "center",
    justifyContent: "space-between",
    gap: spacing.sm,
  },
  matchOppName: {
    fontSize: 15,
    fontWeight: "700",
    color: colors.text,
  },
  matchMeta: {
    fontSize: 12,
    fontWeight: "500",
    color: colors.textMuted,
  },
  oppLinksCol: {
    flexDirection: "row",
    flexWrap: "wrap",
    gap: 5,
  },
  hcBox: {
    borderRadius: radii.md,
    borderWidth: 1,
    padding: spacing.sm + 2,
    gap: 6,
  },
  hcHeaderRow: {
    flexDirection: "row",
    alignItems: "center",
    justifyContent: "space-between",
    gap: spacing.sm,
  },
  hcTitle: {
    fontSize: 11,
    fontWeight: "800",
    textTransform: "uppercase",
    letterSpacing: 0.5,
  },
  hcDerivBox: {
    backgroundColor: colors.surface,
    borderRadius: radii.sm,
    padding: spacing.xs + 2,
    borderWidth: 1,
    borderColor: colors.border,
    gap: 2,
  },
  hcDerivLine: {
    fontSize: 12,
    color: colors.textSecondary,
  },
  hcDerivBold: {
    fontWeight: "800",
    color: colors.text,
  },
  hcCaption: {
    fontSize: 12,
    fontWeight: "600",
    color: colors.textSecondary,
  },
  hcGrid: {
    flexDirection: "row",
    gap: spacing.sm,
  },
  hcCol: {
    flex: 1,
    backgroundColor: colors.surface,
    borderRadius: radii.sm,
    paddingVertical: spacing.xs + 2,
    paddingHorizontal: spacing.sm,
    alignItems: "center",
    borderWidth: 1,
    borderColor: colors.border,
  },
  hcSrvLabel: {
    fontSize: 11,
    fontWeight: "600",
    color: colors.textMuted,
    textAlign: "center",
  },
  hcSrvVal: {
    fontSize: 16,
    fontWeight: "800",
    marginTop: 2,
    fontVariant: ["tabular-nums"],
  },
  hcTbcText: {
    fontSize: 12,
    fontWeight: "600",
    color: "#92400E",
  },
  matchRuleStrip: {
    flexDirection: "row",
    alignItems: "center",
    gap: 6,
    borderWidth: 1,
    borderRadius: radii.sm,
    paddingHorizontal: spacing.sm,
    paddingVertical: 5,
  },
  matchRuleStripText: {
    flex: 1,
    fontSize: 12,
    fontWeight: "600",
    lineHeight: 16,
  },
  optionalSet3Bar: {
    flexDirection: "row",
    alignItems: "center",
    justifyContent: "space-between",
    flexWrap: "wrap",
    gap: spacing.sm,
    paddingHorizontal: spacing.sm,
    paddingVertical: 6,
    borderRadius: radii.md,
    borderWidth: 1,
    borderColor: colors.border,
    backgroundColor: colors.surfaceMuted,
  },
  optionalSet3Label: {
    fontSize: 12,
    fontWeight: "700",
    color: colors.textSecondary,
  },
  segRow: {
    flexDirection: "row",
    gap: spacing.sm,
    flexWrap: "wrap",
  },
  segBtn: {
    flex: 1,
    minWidth: 96,
    paddingVertical: 11,
    paddingHorizontal: spacing.sm,
    borderRadius: radii.md,
    borderWidth: 1,
    borderColor: colors.borderStrong,
    backgroundColor: colors.surface,
    alignItems: "center",
  },
  segBtnActive: {
    backgroundColor: colors.navy,
    borderColor: colors.navy,
  },
  segText: {
    fontSize: 14,
    fontWeight: "700",
    color: colors.text,
  },
  segTextActive: {
    color: colors.white,
  },
  subOptions: {
    marginTop: spacing.sm,
    gap: spacing.sm,
  },
  subPrompt: {
    fontSize: 13,
    fontWeight: "600",
    color: colors.textMuted,
  },
  setCard: {
    borderWidth: 1,
    borderColor: colors.border,
    borderRadius: radii.md,
    backgroundColor: colors.bg,
    padding: spacing.md,
    gap: spacing.sm,
  },
  setHeaderRow: {
    flexDirection: "row",
    alignItems: "center",
    justifyContent: "space-between",
    gap: spacing.sm,
    flexWrap: "wrap",
  },
  setTitle: {
    fontSize: 14,
    fontWeight: "800",
    color: colors.text,
  },
  setSubNote: {
    fontSize: 12,
    fontWeight: "500",
    color: colors.textMuted,
  },
  setWinnerToggle: {
    flexDirection: "row",
    gap: 6,
  },
  miniSegBtn: {
    paddingHorizontal: 10,
    paddingVertical: 5,
    borderRadius: radii.sm,
    borderWidth: 1,
    borderColor: colors.borderStrong,
    backgroundColor: colors.surface,
  },
  miniSegText: {
    fontSize: 12,
    fontWeight: "700",
    color: colors.textSecondary,
  },
  miniSegTextActive: {
    color: colors.white,
    fontWeight: "800",
  },
  gamesPillGrid: {
    flexDirection: "row",
    flexWrap: "wrap",
    gap: spacing.xs + 2,
  },
  scorePill: {
    minWidth: 50,
    paddingHorizontal: 10,
    paddingVertical: 9,
    borderRadius: radii.md,
    borderWidth: 1,
    borderColor: colors.borderStrong,
    backgroundColor: colors.surface,
    alignItems: "center",
  },
  scorePillActive: {
    backgroundColor: colors.courtGreen,
    borderColor: colors.courtGreen,
  },
  scorePillText: {
    fontSize: 14,
    fontWeight: "800",
    color: colors.text,
    fontVariant: ["tabular-nums"],
  },
  scorePillTextActive: {
    color: colors.white,
  },
  tbRow: {
    flexDirection: "row",
    alignItems: "center",
    justifyContent: "space-between",
    gap: spacing.sm,
    paddingTop: 2,
  },
  tbLabel: {
    fontSize: 12,
    fontWeight: "600",
    color: colors.textSecondary,
  },
  tbInput: {
    width: 72,
    borderWidth: 1,
    borderColor: colors.borderStrong,
    borderRadius: radii.sm,
    backgroundColor: colors.surface,
    paddingHorizontal: 10,
    paddingVertical: 6,
    fontSize: 14,
    fontWeight: "700",
    color: colors.text,
    textAlign: "center",
    fontVariant: ["tabular-nums"],
  },
  deciderStepperRow: {
    flexDirection: "row",
    alignItems: "center",
    justifyContent: "space-between",
    gap: spacing.sm,
    paddingTop: 2,
  },
  deciderStepperLabel: {
    fontSize: 12,
    fontWeight: "600",
    color: colors.textSecondary,
  },
  deciderCustomVal: {
    minWidth: 56,
    textAlign: "center",
    fontSize: 14,
    fontWeight: "800",
    color: colors.text,
    fontVariant: ["tabular-nums"],
  },
  retSetRow: {
    flexDirection: "row",
    alignItems: "center",
    gap: spacing.sm,
    borderWidth: 1,
    borderColor: colors.border,
    borderRadius: radii.md,
    backgroundColor: colors.bg,
    padding: spacing.sm + 2,
  },
  retSetTitle: {
    fontSize: 13,
    fontWeight: "800",
    color: colors.text,
    minWidth: 42,
  },
  retCounterCol: {
    flex: 1,
    alignItems: "center",
    gap: 4,
  },
  retCounterLabel: {
    fontSize: 11,
    fontWeight: "700",
    color: colors.textMuted,
    textTransform: "uppercase",
  },
  retStepper: {
    flexDirection: "row",
    alignItems: "center",
    gap: 6,
  },
  stepBtnSmall: {
    width: 32,
    height: 32,
    borderRadius: radii.sm,
    borderWidth: 1,
    borderColor: colors.borderStrong,
    backgroundColor: colors.surface,
    alignItems: "center",
    justifyContent: "center",
  },
  stepBtnSmallText: {
    fontSize: 16,
    fontWeight: "800",
    color: colors.text,
  },
  retCountVal: {
    minWidth: 22,
    textAlign: "center",
    fontSize: 15,
    fontWeight: "800",
    color: colors.text,
    fontVariant: ["tabular-nums"],
  },
  infoNoteBox: {
    borderRadius: radii.md,
    backgroundColor: colors.surfaceMuted,
    borderWidth: 1,
    borderColor: colors.border,
    padding: spacing.md,
  },
  infoNoteText: {
    fontSize: 13,
    fontWeight: "600",
    color: colors.textMuted,
  },
  previewStrip: {
    flexDirection: "row",
    alignItems: "center",
    justifyContent: "space-between",
    gap: spacing.sm,
    borderRadius: radii.md,
    backgroundColor: colors.surfaceMuted,
    borderWidth: 1,
    borderColor: colors.border,
    paddingHorizontal: spacing.md,
    paddingVertical: spacing.sm + 2,
    marginTop: spacing.xs,
  },
  previewLabel: {
    fontSize: 12,
    fontWeight: "700",
    color: colors.textMuted,
    textTransform: "uppercase",
  },
  previewValue: {
    fontSize: 15,
    fontWeight: "800",
    color: colors.text,
    fontVariant: ["tabular-nums"],
  },
  statusRow: {
    borderWidth: 1,
    borderColor: colors.border,
    borderRadius: radii.md,
    backgroundColor: colors.bg,
    padding: spacing.md,
    gap: 6,
  },
  statusTop: {
    flexDirection: "row",
    alignItems: "center",
    justifyContent: "space-between",
    gap: spacing.sm,
  },
  statusDrawName: {
    fontSize: 15,
    fontWeight: "800",
    color: colors.text,
    flex: 1,
  },
  statusSummary: {
    fontSize: 13,
    fontWeight: "600",
    color: colors.textSecondary,
  },
  statusSubMeta: {
    fontSize: 12,
    color: colors.textMuted,
    fontWeight: "500",
  },
  statusActions: {
    flexDirection: "row",
    flexWrap: "wrap",
    gap: spacing.sm,
    marginTop: 4,
  },
  enteredRow: {
    flexDirection: "row",
    alignItems: "center",
    gap: spacing.sm,
    paddingVertical: spacing.sm,
    borderBottomWidth: 1,
    borderBottomColor: colors.border,
  },
  enteredDrawMeta: {
    fontSize: 11,
    fontWeight: "700",
    color: colors.textMuted,
    textTransform: "uppercase",
  },
  enteredOpp: {
    fontSize: 14,
    fontWeight: "700",
    color: colors.text,
  },
  enteredMeta: {
    fontSize: 12,
    color: colors.textMuted,
    fontVariant: ["tabular-nums"],
  },
  lockReasonText: {
    fontSize: 11,
    color: colors.textMuted,
    fontStyle: "italic",
  },
  rowActions: {
    flexDirection: "row",
    gap: spacing.xs,
  },
  modalBackdrop: {
    flex: 1,
    backgroundColor: "rgba(15, 23, 42, 0.45)",
    justifyContent: "center",
    alignItems: "center",
    padding: spacing.lg,
  },
  modalCard: {
    width: "100%",
    maxWidth: 440,
    gap: spacing.md,
  },
  editModalCard: {
    maxHeight: "90%",
  },
  modalScrollContent: {
    gap: spacing.md,
  },
  modalTitle: {
    fontSize: 18,
    fontWeight: "800",
    color: colors.text,
  },
  modalSub: {
    fontSize: 14,
    fontWeight: "600",
    color: colors.textMuted,
    marginTop: -spacing.sm,
  },
  modalBody: {
    fontSize: 14,
    color: colors.textSecondary,
    lineHeight: 20,
  },
  modalActions: {
    flexDirection: "row",
    justifyContent: "flex-end",
    gap: spacing.sm,
    marginTop: spacing.xs,
  },
});
