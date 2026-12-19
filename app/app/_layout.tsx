import {
  focusManager,
  QueryClient,
  QueryClientProvider,
  useQueryClient,
} from "@tanstack/react-query";
import { Stack, useRouter } from "expo-router";
import { StatusBar } from "expo-status-bar";
import React, { useEffect, useState } from "react";
import { AppState, Platform, StyleSheet, View } from "react-native";
import { GestureHandlerRootView } from "react-native-gesture-handler";
import { SafeAreaProvider } from "react-native-safe-area-context";

import {
  QUERY_STALE_TIME_MS,
  configureNativeFocusManager,
} from "../src/api/queryRefresh";

import { AuthProvider, useAuth } from "../src/auth/AuthContext";
import { CompetitionProvider, useCompetitions } from "../src/competitions/CompetitionContext";
import { CompetitionSwitcherModal } from "../src/components/competitions/CompetitionSwitcherModal";
import { DesktopNavBar } from "../src/components/DesktopNavBar";
import { MobileBottomNav, MobileTopBar } from "../src/components/MobileNavChrome";
import {
  configureForegroundNotificationHandler,
  subscribeToNotificationResponses,
  syncPushNotificationsForSessionAsync,
} from "../src/notifications/pushNotifications";
import { colors, useResponsive } from "../src/theme/tokens";

configureForegroundNotificationHandler();

let nativeFocusConfigured = false;
if (Platform.OS !== "web" && !nativeFocusConfigured) {
  nativeFocusConfigured = true;
  configureNativeFocusManager(AppState);
}

function RootShell() {
  const router = useRouter();
  const queryClient = useQueryClient();
  const { user } = useAuth();
  const { isDesktop } = useResponsive();
  const { activeTheme } = useCompetitions();

  useEffect(() => {
    return subscribeToNotificationResponses((href) => {
      void queryClient.invalidateQueries({ refetchType: "none" });
      focusManager.onFocus();
      router.push(href as never);
    });
  }, [queryClient, router]);

  useEffect(() => {
    if (Platform.OS === "web" || !user?.id) {
      return;
    }
    void syncPushNotificationsForSessionAsync().catch(() => {});
  }, [user?.id]);

  return (
    <View style={styles.root}>
      <StatusBar style={activeTheme.isDarkHeader ? "light" : "dark"} />
      {isDesktop ? <DesktopNavBar /> : <MobileTopBar />}
      <View style={styles.stackWrap}>
        <Stack
          screenOptions={{
            headerShown: false,
            contentStyle: { backgroundColor: colors.bg },
          }}
        >
          <Stack.Screen name="(tabs)" />
          <Stack.Screen name="list/index" options={{ title: "Previous Ladders" }} />
          <Stack.Screen name="current" options={{ title: "Current Ladder" }} />
          <Stack.Screen name="result/entry" options={{ title: "Enter Result" }} />
          <Stack.Screen
            name="[year]/round/[round]/index"
            options={{ title: "Season Overview" }}
          />
          <Stack.Screen
            name="[year]/round/[round]/division/[division]"
            options={{ title: "Division" }}
          />
          <Stack.Screen name="player/[id]" options={{ title: "Player Profile" }} />
          <Stack.Screen
            name="head_to_head/[playerId]/vs/[opponentId]"
            options={{ title: "Head-to-Head" }}
          />
          <Stack.Screen
            name="competitions/[...path]"
            options={{ title: "Competition" }}
          />
          <Stack.Screen
            name="competitor/[id]"
            options={{ title: "Competitor Profile" }}
          />
          <Stack.Screen
            name="organiser/brookside/index"
            options={{ title: "Brookside Organiser" }}
          />
          <Stack.Screen
            name="organiser/[slug]/index"
            options={{ title: "Organiser Workspace" }}
          />
          <Stack.Screen name="accounts/login" options={{ title: "Sign In" }} />
          <Stack.Screen name="login" options={{ title: "Sign In" }} />
          <Stack.Screen
            name="reset-password"
            options={{ title: "Set / Reset Password" }}
          />
          <Stack.Screen name="privacy" options={{ title: "Privacy Policy" }} />
          <Stack.Screen
            name="terms"
            options={{ title: "Terms & Conditions" }}
          />
          <Stack.Screen
            name="delete-account"
            options={{ title: "Delete Account" }}
          />
        </Stack>
      </View>
      {!isDesktop ? <MobileBottomNav /> : null}
      <CompetitionSwitcherModal />
    </View>
  );
}

export default function RootLayout() {
  const [queryClient] = useState(
    () =>
      new QueryClient({
        defaultOptions: {
          queries: {
            staleTime: QUERY_STALE_TIME_MS,
            retry: 1,
          },
        },
      })
  );

  return (
    <GestureHandlerRootView style={styles.root}>
      <SafeAreaProvider>
        <QueryClientProvider client={queryClient}>
          <AuthProvider>
            <CompetitionProvider>
              <RootShell />
            </CompetitionProvider>
          </AuthProvider>
        </QueryClientProvider>
      </SafeAreaProvider>
    </GestureHandlerRootView>
  );
}

const styles = StyleSheet.create({
  root: {
    flex: 1,
    backgroundColor: colors.bg,
  },
  stackWrap: {
    flex: 1,
    minHeight: 0,
    zIndex: 1,
  },
});
