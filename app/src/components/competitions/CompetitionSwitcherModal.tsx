import { Ionicons } from "@expo/vector-icons";
import { useRouter } from "expo-router";
import React from "react";
import {
  ActivityIndicator,
  Modal,
  Platform,
  Pressable,
  ScrollView,
  StyleSheet,
  Text,
  View,
} from "react-native";
import { useSafeAreaInsets } from "react-native-safe-area-context";

import { useAuth } from "../../auth/AuthContext";
import { canShowBrooksideOrganiserWorkspace } from "../../auth/roles";
import { useCompetitions } from "../../competitions/CompetitionContext";
import {
  BROOKSIDE_THEME,
  LADDER_THEME,
  getCompetitionTheme,
} from "../../theme/competitionThemes";
import { colors, radii, spacing, useResponsive } from "../../theme/tokens";

export function CompetitionSwitcherModal() {
  const router = useRouter();
  const insets = useSafeAreaInsets();
  const { isDesktop } = useResponsive();
  const { user } = useAuth();
  const showOrganiserWorkspace = canShowBrooksideOrganiserWorkspace(
    user,
    Platform.OS,
    isDesktop
  );
  const {
    competitions,
    isLoading,
    currentCompetitionSlug,
    switcherOpen,
    closeSwitcher,
  } = useCompetitions();

  if (!switcherOpen) return null;

  const isLadderActive = currentCompetitionSlug === null;

  const handleSelectLadder = () => {
    closeSwitcher();
    router.navigate("/" as never);
  };

  const handleSelectCompetition = (slug: string) => {
    closeSwitcher();
    router.navigate(`/competitions/${slug}` as never);
  };

  const handleSelectOrganiser = () => {
    closeSwitcher();
    router.navigate("/organiser/brookside" as never);
  };

  return (
    <Modal
      visible={switcherOpen}
      transparent
      statusBarTranslucent
      navigationBarTranslucent
      animationType={isDesktop ? "fade" : "slide"}
      onRequestClose={closeSwitcher}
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
        onPress={closeSwitcher}
      >
        <Pressable
          style={[
            styles.sheet,
            isDesktop && styles.sheetDesktop,
            !isDesktop && {
              paddingBottom: Math.max(spacing.xl, insets.bottom + spacing.md),
              paddingLeft: insets.left,
              paddingRight: insets.right,
            },
          ]}
          onPress={() => {}}
        >
          {!isDesktop ? <View style={styles.handle} /> : null}
          <View style={styles.header}>
            <View>
              <Text style={styles.eyebrow}>HIGHGATE CLTC</Text>
              <Text style={styles.title}>Switch Competition</Text>
            </View>
            <Pressable
              onPress={closeSwitcher}
              hitSlop={10}
              style={styles.closeBtn}
              accessibilityLabel="Close competition switcher"
            >
              <Ionicons name="close" size={20} color={colors.textSecondary} />
            </Pressable>
          </View>

          <ScrollView
            style={styles.listScroll}
            contentContainerStyle={styles.listContent}
          >
            {/* Existing Singles Ladder */}
            <Pressable
              onPress={handleSelectLadder}
              style={({ pressed }) => [
                styles.optionCard,
                isLadderActive && {
                  borderColor: LADDER_THEME.headerBorder,
                  backgroundColor: LADDER_THEME.accentSoft,
                },
                pressed && styles.pressed,
              ]}
            >
              <View
                style={[
                  styles.dot,
                  {
                    backgroundColor: LADDER_THEME.headerBg,
                    borderColor: LADDER_THEME.headerBorder,
                  },
                ]}
              />
              <View style={styles.optionBody}>
                <Text style={styles.optionTitle}>Singles Ladder</Text>
                <Text style={styles.optionSub}>
                  Club singles divisions, match results & career stats
                </Text>
              </View>
              {isLadderActive ? (
                <Ionicons
                  name="checkmark-circle"
                  size={22}
                  color={LADDER_THEME.accent}
                />
              ) : (
                <Ionicons
                  name="chevron-forward"
                  size={18}
                  color={colors.textMuted}
                />
              )}
            </Pressable>

            {isLoading && competitions.length === 0 ? (
              <View style={styles.loadingRow}>
                <ActivityIndicator size="small" color={colors.navy} />
                <Text style={styles.loadingText}>
                  Loading club tournaments...
                </Text>
              </View>
            ) : (
              competitions.map((comp) => {
                const theme = getCompetitionTheme(
                  comp.slug,
                  comp.competition_type,
                  comp.accent_color
                );
                const selected = currentCompetitionSlug === comp.slug;
                const publicEditions = comp.editions.filter((e) => e.is_public);
                const draftCount = comp.editions.length - publicEditions.length;
                const activeEdition = publicEditions.find(
                  (e) => e.status === "active"
                );
                const rangeSource =
                  publicEditions.length > 0 ? publicEditions : comp.editions;
                const years = rangeSource.map((e) => e.year);
                const yearRange =
                  years.length > 1
                    ? `${Math.min(...years)}–${Math.max(...years)}`
                    : years.length === 1
                    ? String(years[0])
                    : "Archive";

                return (
                  <Pressable
                    key={comp.id}
                    onPress={() => handleSelectCompetition(comp.slug)}
                    style={({ pressed }) => [
                      styles.optionCard,
                      selected && {
                        borderColor: theme.accent,
                        backgroundColor: theme.accentSoft,
                      },
                      pressed && styles.pressed,
                    ]}
                  >
                    <View
                      style={[
                        styles.dot,
                        {
                          backgroundColor: theme.headerBg,
                          borderColor: theme.headerBorder,
                        },
                      ]}
                    />
                    <View style={styles.optionBody}>
                      <View style={styles.titleRow}>
                        <Text style={styles.optionTitle}>{comp.name}</Text>
                        {activeEdition ? (
                          <View
                            style={[
                              styles.activePill,
                              { backgroundColor: theme.accentSoft },
                            ]}
                          >
                            <View
                              style={[
                                styles.liveDot,
                                { backgroundColor: theme.accent },
                              ]}
                            />
                            <Text
                              style={[
                                styles.activePillText,
                                { color: theme.badgeText },
                              ]}
                            >
                              {activeEdition.year} Active
                            </Text>
                          </View>
                        ) : publicEditions.length === 0 && draftCount > 0 ? (
                          <View
                            style={[
                              styles.activePill,
                              { backgroundColor: colors.dangerSoft },
                            ]}
                          >
                            <Text
                              style={[
                                styles.activePillText,
                                { color: colors.danger },
                              ]}
                            >
                              Unpublished Draft
                            </Text>
                          </View>
                        ) : null}
                      </View>
                      <Text style={styles.optionSub}>
                        {yearRange} · {publicEditions.length} edition
                        {publicEditions.length === 1 ? "" : "s"}
                        {draftCount > 0
                          ? ` · ${draftCount} unpublished draft${draftCount === 1 ? "" : "s"}`
                          : ""}
                        {comp.competition_type === "handicap"
                          ? " · Ratings & Handicap Calculator"
                          : ""}
                      </Text>
                    </View>
                    {selected ? (
                      <Ionicons
                        name="checkmark-circle"
                        size={22}
                        color={theme.accent}
                      />
                    ) : (
                      <Ionicons
                        name="chevron-forward"
                        size={18}
                        color={colors.textMuted}
                      />
                    )}
                  </Pressable>
                );
              })
            )}

            {showOrganiserWorkspace ? (
              <Pressable
                onPress={handleSelectOrganiser}
                style={({ pressed }) => [
                  styles.optionCard,
                  {
                    borderColor: BROOKSIDE_THEME.accent,
                    backgroundColor: BROOKSIDE_THEME.accentSoft,
                  },
                  pressed && styles.pressed,
                ]}
              >
                <View
                  style={[
                    styles.dot,
                    {
                      backgroundColor: BROOKSIDE_THEME.accent,
                      borderColor: BROOKSIDE_THEME.headerBorder,
                    },
                  ]}
                />
                <View style={styles.optionBody}>
                  <View style={styles.titleRow}>
                    <Text style={styles.optionTitle}>
                      Brookside Organiser Workspace
                    </Text>
                  </View>
                  <Text style={styles.optionSub}>
                    Ratings engine, ClubSolution CSV, Fill-in-the-Blanks &amp; editions
                  </Text>
                </View>
                <Ionicons
                  name="construct-outline"
                  size={20}
                  color={BROOKSIDE_THEME.accent}
                />
              </Pressable>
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
    maxHeight: "80%",
    backgroundColor: colors.surface,
    borderTopLeftRadius: 22,
    borderTopRightRadius: 22,
    paddingBottom: spacing.xl,
  },
  sheetDesktop: {
    maxWidth: 460,
    borderRadius: radii.lg,
    paddingBottom: spacing.lg,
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
    alignItems: "center",
    justifyContent: "space-between",
    paddingHorizontal: spacing.lg,
    paddingTop: spacing.md,
    paddingBottom: spacing.md,
    borderBottomWidth: 1,
    borderBottomColor: colors.border,
  },
  eyebrow: {
    fontSize: 11,
    fontWeight: "700",
    color: colors.textMuted,
    letterSpacing: 0.9,
  },
  title: {
    fontSize: 19,
    fontWeight: "800",
    color: colors.text,
    marginTop: 2,
  },
  closeBtn: {
    padding: 6,
    borderRadius: radii.pill,
    backgroundColor: colors.surfaceMuted,
  },
  listScroll: {
    maxHeight: 420,
  },
  listContent: {
    padding: spacing.lg,
    gap: spacing.sm,
  },
  optionCard: {
    flexDirection: "row",
    alignItems: "center",
    gap: spacing.md,
    backgroundColor: colors.surface,
    borderWidth: 1.5,
    borderColor: colors.border,
    borderRadius: radii.lg,
    padding: spacing.md,
  },
  pressed: {
    opacity: 0.85,
  },
  dot: {
    width: 14,
    height: 14,
    borderRadius: radii.pill,
    borderWidth: 1,
    flexShrink: 0,
  },
  optionBody: {
    flex: 1,
    minWidth: 0,
    gap: 2,
  },
  titleRow: {
    flexDirection: "row",
    alignItems: "center",
    flexWrap: "wrap",
    gap: spacing.xs,
  },
  optionTitle: {
    fontSize: 16,
    fontWeight: "800",
    color: colors.text,
  },
  optionSub: {
    fontSize: 13,
    fontWeight: "500",
    color: colors.textMuted,
  },
  activePill: {
    flexDirection: "row",
    alignItems: "center",
    gap: 5,
    paddingHorizontal: 8,
    paddingVertical: 2,
    borderRadius: radii.pill,
  },
  liveDot: {
    width: 6,
    height: 6,
    borderRadius: radii.pill,
  },
  activePillText: {
    fontSize: 11,
    fontWeight: "800",
  },
  loadingRow: {
    flexDirection: "row",
    alignItems: "center",
    justifyContent: "center",
    gap: spacing.sm,
    paddingVertical: spacing.lg,
  },
  loadingText: {
    fontSize: 14,
    color: colors.textMuted,
    fontWeight: "500",
  },
});
