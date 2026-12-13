import { Ionicons } from "@expo/vector-icons";
import { useGlobalSearchParams, usePathname, useRouter } from "expo-router";
import React from "react";
import { Image, Pressable, StyleSheet, Text, View } from "react-native";
import { SafeAreaView } from "react-native-safe-area-context";

import { getAdminUrl } from "../api/config";
import { useAuth } from "../auth/AuthContext";
import { useCompetitions } from "../competitions/CompetitionContext";
import { colors, radii, spacing } from "../theme/tokens";
import { AdminLinkButton } from "./AdminLinkButton";
import { PlayerSearchBar } from "./PlayerSearchBar";

const ROOT_TAB_PATHS = new Set([
  "/",
  "/index",
  "/ladder",
  "/enter",
  "/stats",
  "/account",
]);

interface MobileTabDef {
  key: string;
  label: string;
  href: string;
  icon: keyof typeof Ionicons.glyphMap;
  iconActive: keyof typeof Ionicons.glyphMap;
  accessibilityLabel?: string;
  disabled?: boolean;
  isActive: (pathname: string) => boolean;
}

const MOBILE_TABS: MobileTabDef[] = [
  {
    key: "home",
    label: "Home",
    href: "/",
    icon: "home-outline",
    iconActive: "home",
    isActive: (p) => p === "/" || p === "" || p === "/index",
  },
  {
    key: "ladder",
    label: "Ladder",
    href: "/ladder",
    icon: "grid-outline",
    iconActive: "grid",
    isActive: (p) =>
      p.startsWith("/ladder") ||
      p.startsWith("/current") ||
      p.startsWith("/list") ||
      /^\/\d{4}\/round/.test(p),
  },
  {
    key: "enter",
    label: "Enter",
    href: "/enter",
    icon: "add-circle-outline",
    iconActive: "add-circle",
    accessibilityLabel: "Enter Score",
    isActive: (p) => p.startsWith("/enter") || p.startsWith("/result/entry"),
  },
  {
    key: "stats",
    label: "Stats",
    href: "/stats",
    icon: "bar-chart-outline",
    iconActive: "bar-chart",
    isActive: (p) => p.startsWith("/stats"),
  },
  {
    key: "account",
    label: "Account",
    href: "/account",
    icon: "person-outline",
    iconActive: "person",
    isActive: (p) =>
      p.startsWith("/account") ||
      p.startsWith("/login") ||
      p.startsWith("/accounts") ||
      p.startsWith("/reset-password"),
  },
];

export function MobileTopBar() {
  const router = useRouter();
  const pathname = usePathname();
  const { user } = useAuth();
  const adminUrl = getAdminUrl(user);
  const { hasActiveEdition, activeTheme, openSwitcher } = useCompetitions();
  const showBack = !ROOT_TAB_PATHS.has(pathname || "/") && router.canGoBack();
  const headerBg = activeTheme.headerBg;
  const headerBorder = activeTheme.headerBorder;
  const iconColor = activeTheme.headerText;

  return (
    <SafeAreaView
      edges={["top", "left", "right"]}
      style={[
        styles.topSafe,
        { backgroundColor: headerBg, borderBottomColor: headerBorder },
      ]}
    >
      <View style={styles.topRow}>
        {showBack ? (
          <Pressable
            onPress={() => router.back()}
            style={({ pressed }) => [
              styles.backBtn,
              pressed && styles.pressedFade,
            ]}
            hitSlop={8}
            accessibilityLabel="Go back"
          >
            <Ionicons name="arrow-back" size={24} color={iconColor} />
          </Pressable>
        ) : null}

        <Pressable
          onPress={openSwitcher}
          style={({ pressed }) => [
            styles.logoSwitcherBtn,
            activeTheme.isDarkHeader && styles.logoSwitcherBtnDark,
            pressed && styles.pressedFade,
          ]}
          hitSlop={4}
          accessibilityRole="button"
          accessibilityLabel="Switch competition"
        >
          <Image
            source={require("../../assets/highgate-logo.png")}
            style={styles.logo}
            resizeMode="contain"
          />
          {hasActiveEdition ? <View style={styles.activeDot} /> : null}
          <Ionicons
            name="chevron-down"
            size={14}
            color={iconColor}
            style={{ marginLeft: 1 }}
          />
        </Pressable>

        <View style={styles.searchWrap}>
          <PlayerSearchBar compact />
        </View>

        {adminUrl ? (
          <AdminLinkButton
            url={adminUrl}
            variant="headerIcon"
            iconColor={iconColor}
            isDarkHeader={activeTheme.isDarkHeader}
          />
        ) : null}
      </View>
    </SafeAreaView>
  );
}

export function MobileBottomNav() {
  const router = useRouter();
  const pathname = usePathname() || "/";
  const searchParams = useGlobalSearchParams<{ tab?: string }>();
  const { activeTheme, currentCompetitionSlug } = useCompetitions();
  const isCompetitionView = currentCompetitionSlug !== null;
  const activeTabParam = Array.isArray(searchParams.tab)
    ? searchParams.tab[0]
    : searchParams.tab;
  const compYearMatch = /^\/competitions\/[^/]+\/(\d{4})(?:\/|$)/.exec(pathname);
  const currentCompYear = compYearMatch ? compYearMatch[1] : null;
  const hasDrawSegment = /^\/competitions\/[^/]+\/\d{4}\/[^/?#]+/.test(pathname);
  const isCompStatsActive = /^\/competitions\/[^/]+\/stats(?:\/|$)/.test(
    pathname
  );
  const isCompEnterActive = /^\/competitions\/[^/]+\/enter(?:\/|$)/.test(
    pathname
  );
  const isDrawsActive = activeTabParam === "draws" || hasDrawSegment;
  const compBasePath = currentCompYear
    ? `/competitions/${currentCompetitionSlug}/${currentCompYear}`
    : `/competitions/${currentCompetitionSlug}`;

  const tabs: MobileTabDef[] = isCompetitionView
    ? [
        {
          key: "comp-overview",
          label: "Overview",
          href: currentCompYear ? compBasePath : `${compBasePath}?tab=overview`,
          icon: "home-outline",
          iconActive: "home",
          isActive: (p) =>
            p.startsWith("/competitions/") &&
            !isDrawsActive &&
            !isCompStatsActive &&
            !isCompEnterActive &&
            activeTabParam !== "rules",
        },
        {
          key: "comp-draws",
          label: "Draws",
          href: `${compBasePath}?tab=draws`,
          icon: "git-branch-outline",
          iconActive: "git-branch",
          isActive: (p) =>
            p.startsWith("/competitions/") &&
            isDrawsActive &&
            !isCompStatsActive &&
            !isCompEnterActive,
        },
        {
          key: "comp-enter",
          label: "Enter",
          href: `/competitions/${encodeURIComponent(currentCompetitionSlug)}/enter`,
          icon: "add-circle-outline",
          iconActive: "add-circle",
          accessibilityLabel: "Enter Result",
          isActive: () => isCompEnterActive,
        },
        {
          key: "comp-stats",
          label: "Stats",
          href: `/competitions/${encodeURIComponent(currentCompetitionSlug)}/stats`,
          icon: "bar-chart-outline",
          iconActive: "bar-chart",
          isActive: () => isCompStatsActive,
        },
        {
          key: "account",
          label: "Account",
          href: "/account",
          icon: "person-outline",
          iconActive: "person",
          isActive: (p) =>
            p.startsWith("/account") ||
            p.startsWith("/login") ||
            p.startsWith("/accounts") ||
            p.startsWith("/reset-password"),
        },
      ]
    : MOBILE_TABS;

  const activeAccent = isCompetitionView ? activeTheme.accent : colors.navy;

  return (
    <SafeAreaView edges={["bottom", "left", "right"]} style={styles.bottomSafe}>
      <View style={styles.bottomBar}>
        {tabs.map((tab) => {
          const active = !tab.disabled && tab.isActive(pathname);
          const color = active ? activeAccent : colors.textMuted;
          return (
            <Pressable
              key={tab.key}
              disabled={tab.disabled}
              onPress={() => {
                if (!tab.disabled && tab.href) {
                  router.navigate(tab.href as never);
                }
              }}
              style={({ pressed }) => [
                styles.tabBtn,
                tab.disabled && styles.tabBtnDisabled,
                pressed && !tab.disabled && styles.pressedFade,
              ]}
              accessibilityRole="tab"
              accessibilityLabel={tab.accessibilityLabel ?? tab.label}
              accessibilityState={{ selected: active, disabled: Boolean(tab.disabled) }}
            >
              <Ionicons
                name={active ? tab.iconActive : tab.icon}
                size={22}
                color={color}
              />
              <Text
                style={[
                  styles.tabLabel,
                  { color },
                  active && styles.tabLabelActive,
                ]}
                numberOfLines={1}
              >
                {tab.label}
              </Text>
            </Pressable>
          );
        })}
      </View>
    </SafeAreaView>
  );
}

const styles = StyleSheet.create({
  topSafe: {
    backgroundColor: colors.clubBlue,
    borderBottomWidth: 1,
    borderBottomColor: "#8EA4CE",
    zIndex: 1000,
    elevation: 10,
    overflow: "visible",
  },
  topRow: {
    flexDirection: "row",
    alignItems: "center",
    paddingHorizontal: spacing.md,
    paddingVertical: spacing.sm,
    gap: spacing.sm,
    overflow: "visible",
  },
  backBtn: {
    width: 34,
    height: 34,
    borderRadius: radii.pill,
    alignItems: "center",
    justifyContent: "center",
  },
  logoSwitcherBtn: {
    flexShrink: 0,
    flexDirection: "row",
    alignItems: "center",
    gap: 3,
    paddingVertical: 4,
    paddingHorizontal: 8,
    borderRadius: radii.md,
    backgroundColor: "rgba(255, 255, 255, 0.35)",
  },
  logoSwitcherBtnDark: {
    backgroundColor: "rgba(255, 255, 255, 0.16)",
  },
  activeDot: {
    width: 7,
    height: 7,
    borderRadius: radii.pill,
    backgroundColor: "#F59E0B",
    marginLeft: 1,
  },
  logo: {
    width: 30,
    height: 26,
  },
  searchWrap: {
    flex: 1,
    overflow: "visible",
  },
  bottomSafe: {
    backgroundColor: colors.surface,
    borderTopWidth: 1,
    borderTopColor: colors.border,
    zIndex: 50,
  },
  bottomBar: {
    flexDirection: "row",
    alignItems: "center",
    justifyContent: "space-around",
    height: 62,
    paddingHorizontal: spacing.xs,
  },
  tabBtn: {
    flex: 1,
    alignItems: "center",
    justifyContent: "center",
    paddingVertical: 6,
    gap: 2,
  },
  tabBtnDisabled: {
    opacity: 0.35,
  },
  tabLabel: {
    fontSize: 12,
    fontWeight: "700",
  },
  tabLabelActive: {
    fontWeight: "800",
  },
  pressedFade: {
    opacity: 0.72,
  },
});
