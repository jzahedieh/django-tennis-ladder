import { Ionicons } from "@expo/vector-icons";
import { useQuery } from "@tanstack/react-query";
import { useRouter } from "expo-router";
import React from "react";
import {
  ActivityIndicator,
  Modal,
  Pressable,
  ScrollView,
  StyleSheet,
  Text,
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
  MatchOut,
  RoundOut,
} from "../../api/types";
import {
  type CompetitionTheme,
  formatHandicapPoints,
  formatOutcomePill,
  formatSetScores,
  formatShortDeadline,
} from "../../theme/competitionThemes";
import { colors, radii, spacing, useResponsive } from "../../theme/tokens";
import { formatDate } from "../../utils/dates";
import { Badge } from "../ui";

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
  round,
  entrantA,
  entrantB,
  theme,
  onClose,
  onJumpToFormula,
}: {
  match: MatchOut | null;
  edition: CompetitionEditionSummaryOut;
  draw: DrawDetailMetaOut;
  round: RoundOut | undefined;
  entrantA: DrawEntrantOut | undefined;
  entrantB: DrawEntrantOut | undefined;
  theme: CompetitionTheme;
  onClose: () => void;
  onJumpToFormula: (tableUsed: string, rowKey: string) => void;
}) {
  const router = useRouter();
  const insets = useSafeAreaInsets();
  const { isDesktop } = useResponsive();

  const snapshot = match ? asHandicapSnapshot(match.handicap_snapshot) : null;
  const shouldFetchHandicap = Boolean(
    match &&
      edition.has_handicap_ruleset &&
      !snapshot &&
      entrantA &&
      entrantB &&
      !entrantA.is_bye &&
      !entrantB.is_bye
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

  return (
    <Modal
      visible={Boolean(match)}
      transparent
      statusBarTranslucent
      navigationBarTranslucent
      animationType={isDesktop ? "fade" : "slide"}
      onRequestClose={onClose}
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
            style={styles.body}
            contentContainerStyle={styles.bodyContent}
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
            </View>

            {/* Brookside Court-Side Starting Handicap Card */}
            {edition.has_handicap_ruleset &&
            entrantA &&
            entrantB &&
            !entrantA.is_bye &&
            !entrantB.is_bye ? (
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
                      label={
                        hc.table_used === "table_2" ? "Table 2 (Women)" : "Table 1"
                      }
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
                      Mixed Doubles Exemption: Mixed pairs use their standalone
                      Mixed rating directly in Table 1 (Table 3 is never applied).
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
    </Modal>
  );
}

const styles = StyleSheet.create({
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
    maxHeight: 540,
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
});
