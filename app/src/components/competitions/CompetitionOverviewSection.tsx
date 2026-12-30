import { Ionicons } from "@expo/vector-icons";
import { useRouter } from "expo-router";
import React, { useMemo, useState } from "react";
import { Platform, Pressable, StyleSheet, Text, View } from "react-native";

import {
  buildCompetitionEditionExportPath,
  downloadAuthenticatedExcel,
} from "../../api/downloads";
import type {
  DrawSummaryOut,
  EditionDetailOut,
  EntrantBriefOut,
} from "../../api/types";
import { useAuth } from "../../auth/AuthContext";
import {
  canDownloadCompetitionExport,
  canShowCompetitionOrganiserWorkspace,
} from "../../auth/roles";
import { type CompetitionTheme, sortDraws } from "../../theme/competitionThemes";
import { colors, radii, spacing, useResponsive } from "../../theme/tokens";
import { formatDate, formatDateRange } from "../../utils/dates";
import { Badge, Button, Card, SectionHeader } from "../ui";

function EntrantNamesLinks({
  entrant,
  bold,
  onPressPlayer,
}: {
  entrant: EntrantBriefOut;
  bold?: boolean;
  onPressPlayer: (playerKey: string | number) => void;
}) {
  if (entrant.members.length === 0) {
    return (
      <Text
        style={[styles.honourName, bold && styles.honourNameBold]}
        numberOfLines={1}
      >
        {entrant.display_label}
      </Text>
    );
  }

  return (
    <View style={styles.memberLinksWrap}>
      {entrant.members.map((m, idx) => (
        <React.Fragment key={`${m.slot}-${m.display_name}`}>
          {idx > 0 ? <Text style={styles.ampText}> &amp; </Text> : null}
          {m.player_id !== null && m.player_id !== undefined ? (
            <Pressable onPress={() => onPressPlayer(m.player_slug || m.player_id!)}>
              <Text
                style={[
                  styles.honourName,
                  styles.honourNameLink,
                  bold && styles.honourNameBold,
                ]}
                numberOfLines={1}
              >
                {m.display_name}
              </Text>
            </Pressable>
          ) : (
            <Text
              style={[styles.honourName, bold && styles.honourNameBold]}
              numberOfLines={1}
            >
              {m.display_name}
            </Text>
          )}
        </React.Fragment>
      ))}
    </View>
  );
}

function statusVariant(
  status: string
): "green" | "navy" | "neutral" | "blue" {
  switch (status) {
    case "active":
      return "green";
    case "completed":
      return "navy";
    case "upcoming":
      return "blue";
    default:
      return "neutral";
  }
}

export function CompetitionOverviewSection({
  edition,
  theme,
  onOpenDraw,
  onOpenFinals,
  onOpenRules,
}: {
  edition: EditionDetailOut;
  theme: CompetitionTheme;
  onOpenDraw: (drawSlug: string) => void;
  onOpenFinals?: () => void;
  onOpenRules?: () => void;
}) {
  const router = useRouter();
  const { user } = useAuth();
  const { isDesktop } = useResponsive();
  const showOrganiserWorkspace = canShowCompetitionOrganiserWorkspace(
    user,
    edition.competition_type,
    Platform.OS,
    isDesktop
  );
  const showExcelExport = canDownloadCompetitionExport(
    user,
    edition.competition_type,
    Platform.OS
  );
  const [exportingExcel, setExportingExcel] = useState(false);
  const [exportError, setExportError] = useState<string | null>(null);

  const handleExportExcel = async () => {
    if (exportingExcel) return;
    setExportError(null);
    setExportingExcel(true);
    try {
      await downloadAuthenticatedExcel(
        buildCompetitionEditionExportPath(
          edition.competition_slug,
          edition.year
        ),
        `${edition.competition_slug}-${edition.year}.xlsx`
      );
    } catch (err) {
      setExportError(
        (err as Error)?.message || "Could not download Excel export."
      );
    } finally {
      setExportingExcel(false);
    }
  };

  const orderedDraws = useMemo(
    () => sortDraws(edition.draws),
    [edition.draws]
  );

  const totalMatches = orderedDraws.reduce(
    (sum, d) => sum + (d.matches_count || 0),
    0
  );
  const isRollOfHonourOnly = orderedDraws.length > 0 && totalMatches === 0;
  const plateCountsByParent = new Map<string, number>();
  for (const d of orderedDraws) {
    if (d.is_plate && d.parent_draw_slug) {
      plateCountsByParent.set(
        d.parent_draw_slug,
        (plateCountsByParent.get(d.parent_draw_slug) ?? 0) + 1
      );
    }
  }

  const renderDrawCard = (draw: DrawSummaryOut) => {
    const hasMatches = draw.matches_count > 0;
    const hasLinkedPlate = !draw.is_plate && plateCountsByParent.has(draw.slug);
    const isDraftOrUpcoming =
      !edition.is_public || edition.status === "upcoming";

    return (
      <Card key={draw.id} style={styles.drawCard}>
        <View style={styles.drawCardTop}>
          <View style={{ flex: 1, gap: 4 }}>
            <View style={styles.drawTitleRow}>
              <Text style={styles.drawName}>{draw.name}</Text>
              {draw.is_plate ? (
                <Badge label="Plate" variant="amber" />
              ) : null}
              {hasLinkedPlate ? (
                <Badge label="+ Plate" variant="blue" />
              ) : null}
            </View>
            <Text style={styles.drawMeta}>
              {draw.is_doubles ? "Doubles" : "Singles"} ·{" "}
              {draw.draw_size ? `${draw.draw_size}-draw` : draw.draw_format} ·{" "}
              {hasMatches
                ? `${draw.matches_count} match${draw.matches_count === 1 ? "" : "es"}`
                : isDraftOrUpcoming
                ? "Draw pending"
                : "Roll of Honour Archive"}
            </Text>
          </View>

          {hasMatches ? (
            <Pressable
              onPress={() => onOpenDraw(draw.slug)}
              style={[
                styles.viewDrawBtn,
                { backgroundColor: theme.accentSoft, borderColor: theme.accent },
              ]}
            >
              <Text style={[styles.viewDrawBtnText, { color: theme.badgeText }]}>
                View Draw →
              </Text>
            </Pressable>
          ) : isDraftOrUpcoming ? (
            <Badge label="Not Drawn Yet" variant="amber" />
          ) : (
            <Badge label="Roll of Honour" variant="neutral" />
          )}
        </View>

        {draw.champion || draw.runner_up ? (
          <View style={styles.honourBox}>
            {draw.champion ? (
              <View style={styles.honourRow}>
                <View style={styles.honourPillChamp}>
                  <Text style={styles.honourPillText}>🏆 Champion</Text>
                </View>
                <View style={{ flex: 1 }}>
                  <EntrantNamesLinks
                    entrant={draw.champion}
                    bold
                    onPressPlayer={(pid) => router.push(`/player/${pid}?tab=competitions` as never)}
                  />
                </View>
                {draw.champion.effective_grade ? (
                  <View
                    style={[
                      styles.gradeChip,
                      { backgroundColor: theme.accentSoft },
                    ]}
                  >
                    <Text
                      style={[styles.gradeChipText, { color: theme.badgeText }]}
                    >
                      {draw.champion.effective_grade}
                    </Text>
                  </View>
                ) : draw.champion.seed ? (
                  <Badge label={`Seed ${draw.champion.seed}`} variant="amber" />
                ) : null}
              </View>
            ) : null}

            {draw.runner_up ? (
              <View style={styles.honourRow}>
                <View style={styles.honourPillRu}>
                  <Text style={styles.honourPillRuText}>🥈 Runner-Up</Text>
                </View>
                <View style={{ flex: 1 }}>
                  <EntrantNamesLinks
                    entrant={draw.runner_up}
                    onPressPlayer={(pid) => router.push(`/player/${pid}?tab=competitions` as never)}
                  />
                </View>
                {draw.runner_up.effective_grade ? (
                  <View
                    style={[
                      styles.gradeChip,
                      { backgroundColor: theme.accentSoft },
                    ]}
                  >
                    <Text
                      style={[styles.gradeChipText, { color: theme.badgeText }]}
                    >
                      {draw.runner_up.effective_grade}
                    </Text>
                  </View>
                ) : draw.runner_up.seed ? (
                  <Badge label={`Seed ${draw.runner_up.seed}`} variant="neutral" />
                ) : null}
              </View>
            ) : null}
          </View>
        ) : (
          <Text style={styles.pendingText}>
            {!edition.is_public
              ? "Unpublished draft — hidden from club members until published."
              : edition.status === "upcoming"
              ? "Upcoming tournament — draw not yet completed."
              : edition.status === "active"
              ? "Draw in progress — champion & runner-up decided on Finals Day."
              : "No champion or runner-up recorded."}
          </Text>
        )}
      </Card>
    );
  };

  return (
    <View style={styles.container}>
      {/* Hero Edition Card */}
      <Card
        style={[
          styles.heroCard,
          { borderTopWidth: 4, borderTopColor: theme.accent },
        ]}
      >
        <SectionHeader
          title={edition.name}
          subtitle={
            formatDateRange(edition.start_date, edition.end_date) ||
            `${edition.year} Edition`
          }
          right={
            <Badge
              label={
                !edition.is_public
                  ? "Unpublished Draft"
                  : edition.status.charAt(0).toUpperCase() +
                    edition.status.slice(1)
              }
              variant={
                !edition.is_public ? "danger" : statusVariant(edition.status)
              }
            />
          }
        />

        <View style={styles.kpiRow}>
          <Badge
            label={`${orderedDraws.length} Draw${orderedDraws.length === 1 ? "" : "s"}`}
          />
          {totalMatches > 0 ? (
            <Badge label={`${totalMatches} Matches`} variant="green" />
          ) : edition.is_public && edition.status !== "upcoming" ? (
            <Badge label="Roll of Honour Archive" variant="amber" />
          ) : null}
          {edition.end_date ? (
            <Badge
              label={`Finals Day · ${formatDate(edition.end_date)}`}
              variant="blue"
            />
          ) : null}
        </View>

        <View style={styles.heroActions}>
          {edition.has_finals_schedule && onOpenFinals ? (
            <Button
              label="Finals Day Order of Play →"
              size="sm"
              onPress={onOpenFinals}
              style={{ backgroundColor: theme.primary, borderColor: theme.primary }}
            />
          ) : null}
          {edition.is_public && edition.status === "active" && user ? (
            <Button
              label="Enter Result"
              size="sm"
              variant="primary"
              onPress={() =>
                router.push(
                  `/competitions/${encodeURIComponent(
                    edition.competition_slug
                  )}/enter` as never
                )
              }
            />
          ) : null}
          {orderedDraws.length > 0 && !isRollOfHonourOnly ? (
            <Button
              label="Browse Draws →"
              size="sm"
              onPress={() =>
                onOpenDraw(
                  (orderedDraws.find((d) => d.matches_count > 0) ?? orderedDraws[0])
                    .slug
                )
              }
              style={{ backgroundColor: theme.accent, borderColor: theme.accent }}
            />
          ) : null}
          {edition.has_handicap_ruleset && onOpenRules ? (
            <Button
              label="Ratings & Handicap Calc →"
              size="sm"
              variant="outline"
              onPress={onOpenRules}
            />
          ) : edition.rules_config && onOpenRules ? (
            <Button
              label="Rules & Format →"
              size="sm"
              variant="outline"
              onPress={onOpenRules}
            />
          ) : null}
          {showOrganiserWorkspace ? (
            <Button
              label="Organiser Workspace →"
              size="sm"
              variant="secondary"
              onPress={() => {
                const targetSlug =
                  edition.competition_type === "handicap"
                    ? "brookside"
                    : encodeURIComponent(edition.competition_slug);
                router.push(`/organiser/${targetSlug}?year=${edition.year}` as never);
              }}
            />
          ) : null}
          {showExcelExport ? (
            <Button
              label={exportingExcel ? "Exporting..." : "Export Excel"}
              size="sm"
              variant="outline"
              disabled={exportingExcel}
              onPress={() => void handleExportExcel()}
            />
          ) : null}
        </View>
        {exportError ? (
          <View style={styles.exportErrorBox}>
            <Text style={styles.exportErrorText}>{exportError}</Text>
            <Pressable onPress={() => setExportError(null)} hitSlop={8}>
              <Text style={styles.exportErrorDismiss}>Dismiss</Text>
            </Pressable>
          </View>
        ) : null}
      </Card>

      {edition.notes ? (
        <Card
          style={[
            styles.notesNotice,
            {
              backgroundColor: theme.accentSoft,
              borderColor: `${theme.accent}44`,
            },
          ]}
        >
          <Ionicons
            name="information-circle-outline"
            size={20}
            color={theme.badgeText}
          />
          <Text style={styles.notesNoticeText}>{edition.notes}</Text>
        </Card>
      ) : null}

      {isRollOfHonourOnly ? (
        <Card style={styles.archiveNotice}>
          <Ionicons name="trophy-outline" size={20} color={theme.badgeText} />
          <Text style={styles.archiveNoticeText}>
            Historical Roll of Honour edition — champions and runners-up are
            preserved below; match-by-match bracket sheets were not digitized for{" "}
            {edition.year}.
          </Text>
        </Card>
      ) : null}

      {edition.has_finals_schedule && onOpenFinals ? (
        <Card
          style={[
            styles.finalsCallout,
            {
              backgroundColor: theme.accentSoft,
              borderColor: theme.accent,
            },
          ]}
        >
          <View style={styles.finalsCalloutRow}>
            <View style={{ flex: 1, minWidth: 180, gap: 2 }}>
              <View style={styles.finalsCalloutTitleRow}>
                <Ionicons name="calendar-outline" size={16} color={theme.badgeText} />
                <Text style={[styles.finalsCalloutEyebrow, { color: theme.badgeText }]}>
                  FINALS DAY ORDER OF PLAY
                </Text>
              </View>
              <Text style={styles.finalsCalloutTitle}>
                {edition.finals_scheduled_count} final
                {edition.finals_scheduled_count === 1 ? "" : "s"} scheduled
                {edition.end_date ? ` · ${formatDate(edition.end_date)}` : ""}
              </Text>
              {edition.finals_day_notes ? (
                <Text style={styles.finalsCalloutSub} numberOfLines={2}>
                  {edition.finals_day_notes}
                </Text>
              ) : null}
            </View>
            <Button
              label="View Schedule →"
              size="sm"
              onPress={onOpenFinals}
              style={{ backgroundColor: theme.accent, borderColor: theme.accent }}
            />
          </View>
        </Card>
      ) : null}

      {/* Draws & Roll of Honour List */}
      <View style={styles.sectionBlock}>
        <Text style={styles.sectionTitle}>
          {isRollOfHonourOnly ? "Roll of Honour" : "Draws & Roll of Honour"}
        </Text>
        {orderedDraws.length === 0 ? (
          <Card>
            <Text style={styles.pendingText}>
              No draws published for {edition.name} yet.
            </Text>
          </Card>
        ) : (
          orderedDraws.map(renderDrawCard)
        )}
      </View>
    </View>
  );
}

const styles = StyleSheet.create({
  container: {
    gap: spacing.lg,
  },
  heroCard: {
    gap: spacing.sm,
  },
  kpiRow: {
    flexDirection: "row",
    flexWrap: "wrap",
    gap: spacing.sm,
  },
  heroActions: {
    flexDirection: "row",
    flexWrap: "wrap",
    gap: spacing.sm,
    marginTop: spacing.xs,
  },
  archiveNotice: {
    flexDirection: "row",
    alignItems: "center",
    gap: spacing.md,
    backgroundColor: colors.incompleteBg,
    borderColor: "#FDE68A",
    paddingVertical: spacing.md,
  },
  archiveNoticeText: {
    flex: 1,
    fontSize: 13,
    fontWeight: "600",
    color: "#92400E",
  },
  notesNotice: {
    flexDirection: "row",
    alignItems: "center",
    gap: spacing.md,
    paddingVertical: spacing.md,
  },
  notesNoticeText: {
    flex: 1,
    fontSize: 13,
    fontWeight: "600",
    color: colors.textSecondary,
  },
  sectionBlock: {
    gap: spacing.md,
  },
  sectionTitle: {
    fontSize: 18,
    fontWeight: "800",
    color: colors.text,
  },
  drawCard: {
    gap: spacing.md,
  },
  drawCardTop: {
    flexDirection: "row",
    alignItems: "flex-start",
    justifyContent: "space-between",
    gap: spacing.md,
  },
  drawTitleRow: {
    flexDirection: "row",
    alignItems: "center",
    flexWrap: "wrap",
    gap: spacing.xs,
  },
  drawName: {
    fontSize: 17,
    fontWeight: "800",
    color: colors.text,
  },
  drawMeta: {
    fontSize: 13,
    fontWeight: "500",
    color: colors.textMuted,
  },
  viewDrawBtn: {
    borderWidth: 1,
    borderRadius: radii.md,
    paddingHorizontal: spacing.md,
    paddingVertical: 7,
  },
  viewDrawBtnText: {
    fontSize: 13,
    fontWeight: "800",
  },
  honourBox: {
    backgroundColor: colors.bg,
    borderRadius: radii.md,
    borderWidth: 1,
    borderColor: colors.border,
    padding: spacing.md,
    gap: spacing.sm,
  },
  honourRow: {
    flexDirection: "row",
    alignItems: "center",
    gap: spacing.sm,
  },
  honourPillChamp: {
    backgroundColor: "#FEF3C7",
    borderRadius: radii.sm,
    paddingHorizontal: 8,
    paddingVertical: 3,
    minWidth: 102,
  },
  honourPillText: {
    fontSize: 12,
    fontWeight: "800",
    color: "#92400E",
  },
  honourPillRu: {
    backgroundColor: colors.surfaceMuted,
    borderRadius: radii.sm,
    paddingHorizontal: 8,
    paddingVertical: 3,
    minWidth: 102,
  },
  honourPillRuText: {
    fontSize: 12,
    fontWeight: "700",
    color: colors.textSecondary,
  },
  memberLinksWrap: {
    flexDirection: "row",
    flexWrap: "wrap",
    alignItems: "center",
  },
  honourName: {
    fontSize: 14,
    fontWeight: "600",
    color: colors.text,
  },
  honourNameLink: {
    color: colors.linkBlue,
  },
  honourNameBold: {
    fontWeight: "800",
  },
  ampText: {
    fontSize: 14,
    fontWeight: "500",
    color: colors.textMuted,
  },
  gradeChip: {
    paddingHorizontal: 8,
    paddingVertical: 3,
    borderRadius: radii.sm,
  },
  gradeChipText: {
    fontSize: 12,
    fontWeight: "800",
  },
  pendingText: {
    fontSize: 13,
    fontWeight: "500",
    color: colors.textMuted,
  },
  finalsCallout: {
    borderLeftWidth: 4,
    paddingVertical: spacing.md,
  },
  finalsCalloutRow: {
    flexDirection: "row",
    flexWrap: "wrap",
    alignItems: "center",
    justifyContent: "space-between",
    gap: spacing.md,
  },
  finalsCalloutTitleRow: {
    flexDirection: "row",
    alignItems: "center",
    gap: 6,
  },
  finalsCalloutEyebrow: {
    fontSize: 11,
    fontWeight: "800",
    letterSpacing: 0.7,
  },
  finalsCalloutTitle: {
    fontSize: 16,
    fontWeight: "800",
    color: colors.text,
  },
  finalsCalloutSub: {
    fontSize: 13,
    fontWeight: "500",
    color: colors.textSecondary,
  },
  exportErrorBox: {
    flexDirection: "row",
    alignItems: "center",
    justifyContent: "space-between",
    gap: spacing.sm,
    marginTop: spacing.sm,
    paddingHorizontal: spacing.md,
    paddingVertical: spacing.xs + 2,
    borderRadius: radii.sm,
    backgroundColor: colors.dangerSoft,
    borderWidth: 1,
    borderColor: colors.danger,
  },
  exportErrorText: {
    flex: 1,
    fontSize: 13,
    fontWeight: "600",
    color: colors.danger,
  },
  exportErrorDismiss: {
    fontSize: 12,
    fontWeight: "700",
    color: colors.danger,
  },
});
