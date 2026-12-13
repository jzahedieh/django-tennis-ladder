import { Ionicons } from "@expo/vector-icons";
import React from "react";
import { StyleSheet, Text, View } from "react-native";

import type { EditionDetailOut } from "../../api/types";
import {
  formatDeuceRuleLabel,
  formatLateRoundFromLabel,
  formatThirdSetFormatLabel,
} from "../../competitions/competitionRules";
import type { CompetitionTheme } from "../../theme/competitionThemes";
import { colors, radii, spacing } from "../../theme/tokens";
import { Badge, Card, SectionHeader } from "../ui";

function RuleRow({
  label,
  value,
  badge,
}: {
  label: string;
  value: string;
  badge?: string;
}) {
  return (
    <View style={styles.ruleRow}>
      <Text style={styles.ruleLabel}>{label}</Text>
      <View style={styles.ruleValueWrap}>
        <Text style={styles.ruleValue}>{value}</Text>
        {badge ? <Badge label={badge} variant="blue" /> : null}
      </View>
    </View>
  );
}

export function ChampionshipRulesSection({
  edition,
  theme,
}: {
  edition: EditionDetailOut;
  theme: CompetitionTheme;
}) {
  const rules = edition.rules_config;
  const thirdSetFormat = rules?.third_set_format ?? "full_set_tb7";
  const lateRoundFrom = rules?.late_round_from ?? null;
  const hasLateRoundSwitch = Boolean(
    lateRoundFrom && thirdSetFormat !== "full_set_tb7"
  );
  const defaultSurface = rules?.default_surface?.trim() || "";
  const ballsPolicy = rules?.balls_policy?.trim() || "";
  const matchGuidance = rules?.match_guidance?.trim() || "";

  return (
    <View style={styles.container}>
      {/* Match Format Card */}
      <Card
        style={[
          styles.card,
          { borderTopWidth: 3, borderTopColor: theme.accent },
        ]}
      >
        <SectionHeader
          title="Match Format & Scoring"
          subtitle={`${edition.name} match rules`}
        />
        <View style={styles.rowsWrap}>
          <RuleRow
            label="Match Structure"
            value="Best of 3 sets (standard 7-point tie-break at 6–6 in sets)"
          />
          <RuleRow
            label={hasLateRoundSwitch ? "Early Rounds (3rd Set)" : "3rd Set Rule"}
            value={formatThirdSetFormatLabel(thirdSetFormat)}
          />
          {hasLateRoundSwitch ? (
            <RuleRow
              label={formatLateRoundFromLabel(lateRoundFrom)}
              value="Mandatory full 3rd set (7-point tie-break at 6–6)"
              badge="Late Rounds"
            />
          ) : null}
          <RuleRow
            label="Deuce Rule"
            value={formatDeuceRuleLabel(rules?.deuce_rule)}
          />
        </View>
      </Card>

      {/* Court Surface & Balls */}
      {defaultSurface || ballsPolicy ? (
        <Card style={styles.card}>
          <SectionHeader title="Court Surface & Match Balls" />
          <View style={styles.rowsWrap}>
            {defaultSurface ? (
              <RuleRow label="Default Court Surface" value={defaultSurface} />
            ) : null}
            {ballsPolicy ? (
              <RuleRow label="Match Balls" value={ballsPolicy} />
            ) : null}
          </View>
        </Card>
      ) : null}

      {/* Plate Draw */}
      <Card style={styles.card}>
        <SectionHeader title="Plate Draw" />
        <View style={styles.plateInfoRow}>
          <Ionicons
            name="information-circle-outline"
            size={18}
            color={theme.badgeText}
          />
          <Text style={styles.guidanceText}>
            Players and doubles pairs who lose their first match (either in Round
            1, or in Round 2 after a Round 1 BYE) are entered into the Plate
            automatically. Doubles pairings stay together, and players can opt
            out via the Enter Result screen before the Plate draw is generated.
          </Text>
        </View>
      </Card>

      {/* Match Guidance */}
      {matchGuidance ? (
        <Card
          style={[
            styles.card,
            {
              backgroundColor: theme.accentSoft,
              borderColor: `${theme.accent}44`,
            },
          ]}
        >
          <SectionHeader title="Match Guidance & Disputes" />
          <Text style={styles.guidanceText}>{matchGuidance}</Text>
        </Card>
      ) : null}
    </View>
  );
}

const styles = StyleSheet.create({
  container: {
    gap: spacing.lg,
  },
  card: {
    gap: spacing.md,
  },
  rowsWrap: {
    gap: spacing.sm,
  },
  ruleRow: {
    borderWidth: 1,
    borderColor: colors.border,
    borderRadius: radii.md,
    backgroundColor: colors.bg,
    paddingHorizontal: spacing.md,
    paddingVertical: spacing.sm + 2,
    gap: 4,
  },
  ruleLabel: {
    fontSize: 11,
    fontWeight: "800",
    color: colors.textMuted,
    textTransform: "uppercase",
    letterSpacing: 0.5,
  },
  ruleValueWrap: {
    flexDirection: "row",
    flexWrap: "wrap",
    alignItems: "center",
    justifyContent: "space-between",
    gap: spacing.sm,
  },
  ruleValue: {
    flex: 1,
    fontSize: 14,
    fontWeight: "700",
    color: colors.text,
    lineHeight: 20,
  },
  plateInfoRow: {
    flexDirection: "row",
    alignItems: "flex-start",
    gap: spacing.sm,
  },
  guidanceText: {
    flex: 1,
    fontSize: 13,
    fontWeight: "600",
    color: colors.textSecondary,
    lineHeight: 20,
  },
});
