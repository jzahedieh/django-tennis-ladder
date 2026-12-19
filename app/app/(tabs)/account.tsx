import { Ionicons } from "@expo/vector-icons";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import Constants from "expo-constants";
import { useRouter } from "expo-router";
import * as Updates from "expo-updates";
import React, { useEffect, useRef, useState } from "react";
import {
  AppState,
  Linking,
  Platform,
  Pressable,
  StyleSheet,
  Switch,
  Text,
  TextInput,
  View,
} from "react-native";

import { apiClient, extractApiError } from "../../src/api/client";
import { getAdminUrl } from "../../src/api/config";
import type { SubscriptionRef } from "../../src/api/types";
import { useAuth } from "../../src/auth/AuthContext";
import {
  canAccessBrooksideOrganiser,
  canAccessCompetitionOrganiser,
  canShowAnyCompetitionOrganiserWorkspace,
} from "../../src/auth/roles";
import { useCompetitions } from "../../src/competitions/CompetitionContext";
import { AdminLinkButton } from "../../src/components/AdminLinkButton";
import { WhatsAppLinkButton } from "../../src/components/WhatsAppLinkButton";
import {
  Badge,
  Button,
  Card,
  EmptyState,
  ErrorState,
  LoadingState,
  PageScroll,
  SectionHeader,
} from "../../src/components/ui";
import {
  DELETE_ACCOUNT_ROUTE,
  PRIVACY_ROUTE,
  SUPPORT_EMAIL,
  SUPPORT_MAILTO_URL,
  TERMS_ROUTE,
  openExternalUrl,
} from "../../src/constants/legal";
import { useAndroidAutofillKey } from "../../src/hooks/useAndroidAutofillKey";
import { useScreenQuery } from "../../src/hooks/useScreenQuery";
import {
  type NotificationState,
  disablePushNotificationsAsync,
  enablePushNotificationsAsync,
  getNotificationStateAsync,
  sendTestNotificationAsync,
  syncPushNotificationsForSessionAsync,
} from "../../src/notifications/pushNotifications";
import { colors, radii, spacing, useResponsive } from "../../src/theme/tokens";

export default function AccountScreen() {
  const router = useRouter();
  const queryClient = useQueryClient();
  const { user, isHydrating, logout, refreshUser } = useAuth();
  const { competitions, myCompetitorId, myCompetitorSlug } = useCompetitions();
  const myCompetitorKey =
    myCompetitorSlug ?? (myCompetitorId ? String(myCompetitorId) : null);
  const { isDesktop } = useResponsive();
  const adminUrl = getAdminUrl(user);
  const showOrganiserWorkspace = canShowAnyCompetitionOrganiserWorkspace(
    user,
    Platform.OS,
    isDesktop
  );
  const firstManageableComp = competitions.find((c) =>
    canAccessCompetitionOrganiser(user, c.competition_type)
  );
  const organiserTargetSlug = firstManageableComp
    ? firstManageableComp.competition_type === "handicap"
      ? "brookside"
      : encodeURIComponent(firstManageableComp.slug)
    : canAccessBrooksideOrganiser(user)
    ? "brookside"
    : "championships";
  const autofillKey = useAndroidAutofillKey();
  const newPasswordRef = useRef<React.ComponentRef<typeof TextInput>>(null);

  const [email, setEmail] = useState("");
  const [oldPassword, setOldPassword] = useState("");
  const [newPassword, setNewPassword] = useState("");
  const [unsubscribingId, setUnsubscribingId] = useState<number | null>(null);
  const [notice, setNotice] = useState<{
    type: "ok" | "err";
    text: string;
  } | null>(null);

  const { data, isLoading, error, refetch } = useScreenQuery({
    queryKey: ["account", user?.id ?? "anon"],
    enabled: Boolean(user),
    queryFn: async () => {
      const { data, error } = await apiClient.GET("/v1/account/");
      if (error || !data) {
        throw new Error(extractApiError(error, "Could not load account."));
      }
      return data;
    },
  });

  useEffect(() => {
    if (data?.email) {
      setEmail(data.email);
    }
  }, [data?.email]);

  const emailMutation = useMutation({
    mutationFn: async () => {
      const { data: res, error } = await apiClient.PATCH("/v1/account/email/", {
        body: { email: email.trim() },
      });
      if (error || !res) {
        throw new Error(extractApiError(error, "Could not update email."));
      }
      return res;
    },
    onSuccess: async () => {
      setNotice({
        type: "ok",
        text: "Email updated. Confirmation sent to your old and new addresses.",
      });
      await refreshUser();
      await queryClient.invalidateQueries({ queryKey: ["account"] });
    },
    onError: (err: Error) => {
      setNotice({ type: "err", text: err.message });
    },
  });

  const passwordMutation = useMutation({
    mutationFn: async () => {
      const { data: res, error } = await apiClient.POST(
        "/v1/account/password/",
        {
          body: {
            old_password: oldPassword,
            new_password: newPassword,
          },
        }
      );
      if (error || !res) {
        throw new Error(extractApiError(error, "Could not change password."));
      }
      return res;
    },
    onSuccess: (res) => {
      setOldPassword("");
      setNewPassword("");
      setNotice({ type: "ok", text: res.detail });
    },
    onError: (err: Error) => {
      setNotice({ type: "err", text: err.message });
    },
  });

  const unsubscribeMutation = useMutation({
    mutationFn: async (sub: SubscriptionRef) => {
      setUnsubscribingId(sub.ladder_id);
      const { data: res, error } = await apiClient.POST(
        "/v1/ladder/seasons/{year}/round/{season_round}/division/{division_id}/subscription/",
        {
          params: {
            path: {
              year: sub.year,
              season_round: sub.season_round,
              division_id: sub.division,
            },
          },
        }
      );
      if (error || !res) {
        throw new Error(extractApiError(error, "Could not unsubscribe."));
      }
      return res;
    },
    onSuccess: async (res) => {
      setNotice({ type: "ok", text: res.detail });
      await Promise.all([
        queryClient.invalidateQueries({ queryKey: ["account"] }),
        queryClient.invalidateQueries({ queryKey: ["division-detail"] }),
      ]);
    },
    onError: (err: Error) => {
      setNotice({ type: "err", text: err.message });
    },
    onSettled: () => {
      setUnsubscribingId(null);
    },
  });

  if (isHydrating || (user && isLoading)) {
    return (
      <PageScroll>
        <LoadingState label="Loading account..." />
      </PageScroll>
    );
  }

  if (!user) {
    return (
      <PageScroll>
        <EmptyState
          title="Highgate Competitions Account"
          message="Log in to enter results, subscribe to division updates, and manage your email or password."
          action={
            <View style={styles.guestBtns}>
              <Button label="Log In" onPress={() => router.push("/login")} />
              <Button
                label="First-Time Setup / Reset Password"
                variant="outline"
                onPress={() => router.push("/reset-password")}
              />
            </View>
          }
        />
        <AppUpdateCard />
        <SupportAndLegalCard />
      </PageScroll>
    );
  }

  if (error || !data) {
    return (
      <PageScroll>
        <ErrorState
          message={(error as Error)?.message || "Could not load account."}
          onRetry={() => void refetch()}
        />
        <AppUpdateCard />
        <SupportAndLegalCard />
      </PageScroll>
    );
  }

  return (
    <PageScroll>
      <Card>
        <View style={styles.topRow}>
          <View style={styles.identityCol}>
            <Text style={styles.eyebrow}>MY ACCOUNT</Text>
            <Text style={styles.name}>{data.player_name || data.email}</Text>
            <Text style={styles.emailSub}>{data.email}</Text>
          </View>
          <View style={styles.topActions}>
            {data.player_id ? (
              <Button
                label="My Profile"
                variant="secondary"
                size="sm"
                onPress={() => router.push(`/player/${data.player_slug || data.player_id}` as never)}
              />
            ) : null}
            {myCompetitorKey ? (
              <Button
                label="Competition Profile"
                variant="outline"
                size="sm"
                onPress={() => router.push(`/competitor/${myCompetitorKey}` as never)}
              />
            ) : null}
            {showOrganiserWorkspace ? (
              <Button
                label="Organiser Workspace"
                variant="primary"
                size="sm"
                onPress={() => router.push(`/organiser/${organiserTargetSlug}` as never)}
              />
            ) : null}
            {adminUrl ? <AdminLinkButton url={adminUrl} /> : null}
            <Button
              label="Log Out"
              variant="outline"
              size="sm"
              onPress={() => void logout()}
            />
          </View>
        </View>
      </Card>

      {notice ? (
        <Card
          style={[
            styles.noticeCard,
            notice.type === "err" ? styles.noticeErr : styles.noticeOk,
          ]}
        >
          <Text
            style={{
              fontWeight: "700",
              fontSize: 13,
              color:
                notice.type === "err" ? colors.danger : colors.courtGreen,
            }}
          >
            {notice.text}
          </Text>
        </Card>
      ) : null}

      {/* Divisions & Subscriptions */}
      <Card>
        <SectionHeader title="Current Ladder & Notifications" />
        {data.current_division ? (
          <View style={styles.divBox}>
            <Text style={styles.divTitle}>
              {data.current_division.season_name} · Division{" "}
              {data.current_division.division}
            </Text>
            <View style={styles.divActions}>
              <Button
                label="Open Division"
                variant="outline"
                size="sm"
                onPress={() =>
                  router.push(
                    `/${data.current_division!.year}/round/${data.current_division!.season_round}/division/${data.current_division!.division}`
                  )
                }
              />
              {data.whatsapp_invite_url ? (
                <WhatsAppLinkButton
                  url={data.whatsapp_invite_url}
                  variant="outline"
                />
              ) : null}
            </View>
          </View>
        ) : (
          <Text style={styles.mutedText}>
            Not enrolled in the current round ({data.current_season_name || "—"}).
          </Text>
        )}

        <Text style={styles.subHeading}>
          Active Division Subscriptions ({data.subscriptions.length})
        </Text>
        <Text style={styles.subCaption}>
          Subscribed divisions send email digests and push alerts when scores are entered.
        </Text>
        {data.subscriptions.length === 0 ? (
          <Text style={styles.mutedText}>
            No active subscriptions for open ladders.
          </Text>
        ) : (
          data.subscriptions.map((s) => (
            <View key={s.ladder_id} style={styles.subRow}>
              <Pressable
                onPress={() =>
                  router.push(
                    `/${s.year}/round/${s.season_round}/division/${s.division}`
                  )
                }
                style={{ flex: 1 }}
              >
                <Text style={styles.subTitle}>
                  {s.season_name} · Division {s.division}
                </Text>
              </Pressable>
              <Button
                label="Unsubscribe"
                variant="outline"
                size="sm"
                loading={unsubscribingId === s.ladder_id}
                onPress={() => unsubscribeMutation.mutate(s)}
              />
            </View>
          ))
        )}
      </Card>

      {/* Email Change */}
      <Card>
        <SectionHeader title="Email / Login Address" />
        <TextInput
          value={email}
          onChangeText={setEmail}
          autoCapitalize="none"
          autoCorrect={false}
          autoComplete="email"
          textContentType="emailAddress"
          importantForAutofill="yes"
          keyboardType="email-address"
          placeholder="you@example.com"
          style={styles.input}
        />
        <Button
          label="Update Email"
          variant="secondary"
          size="sm"
          loading={emailMutation.isPending}
          onPress={() => emailMutation.mutate()}
        />
      </Card>

      {/* Password Change */}
      <Card>
        <SectionHeader title="Change Password" />
        <View key={autofillKey} style={styles.passwordFieldsGroup}>
          <TextInput
            value={oldPassword}
            onChangeText={setOldPassword}
            secureTextEntry
            autoComplete="current-password"
            textContentType="password"
            importantForAutofill="yes"
            returnKeyType="next"
            onSubmitEditing={() => newPasswordRef.current?.focus()}
            placeholder="Current password"
            style={styles.input}
          />
          <TextInput
            ref={newPasswordRef}
            value={newPassword}
            onChangeText={setNewPassword}
            secureTextEntry
            autoComplete="new-password"
            textContentType="newPassword"
            importantForAutofill="yes"
            returnKeyType="go"
            placeholder="New password"
            style={styles.input}
          />
        </View>
        <Button
          label="Update Password"
          variant="secondary"
          size="sm"
          disabled={!oldPassword || !newPassword}
          loading={passwordMutation.isPending}
          onPress={() => passwordMutation.mutate()}
        />
      </Card>

      <PushNotificationsCard />
      <AppUpdateCard />
      <SupportAndLegalCard />
    </PageScroll>
  );
}

/** Push notification preference toggle and test push alert controls for native builds. */
function PushNotificationsCard() {
  const [notifState, setNotifState] = useState<NotificationState | null>(null);
  const [busyAction, setBusyAction] = useState<"toggle" | "test" | null>(null);
  const [status, setStatus] = useState<{
    tone: "neutral" | "ok" | "err";
    text: string;
  } | null>(null);

  useEffect(() => {
    if (Platform.OS === "web") return;
    let active = true;
    const loadState = async () => {
      const state = await getNotificationStateAsync();
      if (!active) return;
      if (
        !state.optedOut &&
        state.permissionStatus === "granted" &&
        state.isPhysicalDevice &&
        !state.registeredToken
      ) {
        const synced = await syncPushNotificationsForSessionAsync();
        if (active) {
          setNotifState(synced);
        }
        return;
      }
      setNotifState(state);
    };
    void loadState();
    const sub = AppState.addEventListener("change", (nextAppState) => {
      if (nextAppState === "active") {
        void loadState();
      }
    });
    return () => {
      active = false;
      sub.remove();
    };
  }, []);

  if (Platform.OS === "web") {
    return null;
  }

  const permissionStatus = notifState?.permissionStatus ?? "undetermined";
  const canAskAgain = notifState?.canAskAgain ?? true;
  const registeredToken = notifState?.registeredToken ?? null;
  const optedOut = notifState?.optedOut ?? false;
  const isPhysicalDevice = notifState?.isPhysicalDevice ?? true;
  const isBlocked = permissionStatus === "denied" && !canAskAgain;
  const isEnabled =
    !optedOut &&
    (Boolean(registeredToken) ||
      (permissionStatus === "granted" && !isPhysicalDevice));

  const badge =
    Boolean(registeredToken) && !optedOut
      ? ({ label: "On", variant: "green" } as const)
      : isEnabled && !registeredToken
      ? ({ label: "Local Only", variant: "blue" } as const)
      : isBlocked
      ? ({ label: "Blocked", variant: "danger" } as const)
      : ({ label: "Off", variant: "neutral" } as const);

  async function refreshState() {
    const fresh = await getNotificationStateAsync();
    setNotifState(fresh);
  }

  async function handleEnable() {
    setBusyAction("toggle");
    setStatus(null);
    try {
      const res = await enablePushNotificationsAsync();
      await refreshState();
      setStatus({
        tone: res.registeredOnServer
          ? "ok"
          : res.permissionStatus === "granted"
          ? "neutral"
          : "err",
        text: res.notice,
      });
    } catch (err) {
      setStatus({
        tone: "err",
        text:
          err instanceof Error
            ? err.message
            : "Could not enable push notifications.",
      });
    } finally {
      setBusyAction(null);
    }
  }

  async function handleDisable() {
    setBusyAction("toggle");
    setStatus(null);
    try {
      await disablePushNotificationsAsync();
      await refreshState();
      setStatus({
        tone: "neutral",
        text: "Push notifications disabled for this device.",
      });
    } catch (err) {
      setStatus({
        tone: "err",
        text:
          err instanceof Error
            ? err.message
            : "Could not disable push notifications.",
      });
    } finally {
      setBusyAction(null);
    }
  }

  async function handleSendTest() {
    setBusyAction("test");
    setStatus(null);
    try {
      const res = await sendTestNotificationAsync();
      await refreshState();
      setStatus({
        tone: res.sent ? "ok" : "err",
        text: res.notice,
      });
    } catch (err) {
      setStatus({
        tone: "err",
        text:
          err instanceof Error
            ? err.message
            : "Could not send test notification.",
      });
    } finally {
      setBusyAction(null);
    }
  }

  return (
    <Card>
      <SectionHeader
        title="Push Notifications"
        right={<Badge label={badge.label} variant={badge.variant} />}
      />

      <View style={styles.notifToggleRow}>
        <View style={styles.notifToggleTextCol}>
          <Text style={styles.notifToggleTitle}>Allow notifications</Text>
          <Text style={styles.notifToggleSub}>
            Ladder results for subscribed divisions and tournament draw &amp; match updates.
          </Text>
        </View>
        <Switch
          value={isEnabled}
          disabled={busyAction !== null || isBlocked}
          onValueChange={(next) => {
            void (next ? handleEnable() : handleDisable());
          }}
          trackColor={{ false: colors.borderStrong, true: colors.courtGreen }}
          thumbColor={colors.white}
        />
      </View>

      {isBlocked ? (
        <Text style={styles.notifBlockedText}>
          Notifications are currently disabled in system settings. Enable them in Settings to receive match and draw alerts.
        </Text>
      ) : null}

      {status ? (
        <Text
          style={[
            styles.updateStatus,
            styles.notifStatusSpacing,
            status.tone === "ok" && styles.updateStatusOk,
            status.tone === "err" && styles.updateStatusErr,
          ]}
        >
          {status.text}
        </Text>
      ) : null}

      <View style={styles.notifActions}>
        {isBlocked ? (
          <Button
            label="Open Device Settings"
            variant="secondary"
            size="sm"
            disabled={busyAction !== null}
            onPress={() => void Linking.openSettings()}
          />
        ) : null}
        <Button
          label="Send Test Notification"
          variant="outline"
          size="sm"
          loading={busyAction === "test"}
          disabled={!isEnabled || busyAction !== null}
          onPress={() => void handleSendTest()}
        />
      </View>
    </Card>
  );
}

const LEGAL_LINKS = [
  {
    key: "support",
    title: "Support & Feedback",
    subtitle: SUPPORT_EMAIL,
    action: { type: "external" as const, url: SUPPORT_MAILTO_URL },
    icon: "mail-outline" as const,
  },
  {
    key: "privacy",
    title: "Privacy Policy",
    subtitle: "highgate-ladder.co.uk/privacy",
    action: { type: "route" as const, href: PRIVACY_ROUTE },
    icon: "shield-checkmark-outline" as const,
  },
  {
    key: "terms",
    title: "Terms & Conditions",
    subtitle: "highgate-ladder.co.uk/terms",
    action: { type: "route" as const, href: TERMS_ROUTE },
    icon: "document-text-outline" as const,
  },
  {
    key: "delete-account",
    title: "Delete Account",
    subtitle: "highgate-ladder.co.uk/delete-account",
    action: { type: "route" as const, href: DELETE_ACCOUNT_ROUTE },
    icon: "trash-outline" as const,
  },
] as const;

function SupportAndLegalCard() {
  const router = useRouter();
  return (
    <Card>
      <SectionHeader title="Support & Legal" />
      <View style={styles.legalList}>
        {LEGAL_LINKS.map((item, idx) => (
          <Pressable
            key={item.key}
            onPress={() => {
              if (item.action.type === "external") {
                openExternalUrl(item.action.url);
              } else {
                router.push(item.action.href);
              }
            }}
            accessibilityRole="link"
            accessibilityLabel={`${item.title} (${item.subtitle})`}
            style={({ pressed }) => [
              styles.legalRow,
              idx === LEGAL_LINKS.length - 1 && styles.legalRowLast,
              pressed && styles.legalRowPressed,
            ]}
          >
            <View style={styles.legalIconWrap}>
              <Ionicons name={item.icon} size={18} color={colors.navy} />
            </View>
            <View style={styles.legalTextCol}>
              <Text style={styles.legalTitle}>{item.title}</Text>
              <Text style={styles.legalSub}>{item.subtitle}</Text>
            </View>
            <Ionicons
              name={
                item.action.type === "external"
                  ? "open-outline"
                  : "chevron-forward"
              }
              size={16}
              color={colors.textMuted}
            />
          </Pressable>
        ))}
      </View>
    </Card>
  );
}

/** Card for checking, downloading, and applying EAS OTA updates on native builds. */
function AppUpdateCard() {
  const {
    currentlyRunning,
    isUpdateAvailable,
    isUpdatePending,
    isChecking,
    isDownloading,
    isRestarting,
  } = Updates.useUpdates();
  const [isBusy, setIsBusy] = useState(false);
  const [status, setStatus] = useState<{
    tone: "neutral" | "ok" | "err";
    text: string;
  } | null>(null);

  if (Platform.OS === "web") {
    return null;
  }

  const busy = isBusy || isChecking || isDownloading || isRestarting;
  const appVersion = Constants.expoConfig?.version ?? "1.0.0";
  const buildDetails = [
    `v${appVersion}`,
    currentlyRunning.channel,
    currentlyRunning.updateId
      ? currentlyRunning.updateId.slice(0, 8)
      : currentlyRunning.isEmbeddedLaunch
      ? "embedded"
      : null,
  ]
    .filter(Boolean)
    .join(" · ");

  async function handleUpdatePress() {
    if (__DEV__ || !Updates.isEnabled) {
      setStatus({
        tone: "neutral",
        text: "OTA updates are only available in installed release builds.",
      });
      return;
    }

    setIsBusy(true);
    setStatus(null);
    try {
      if (isUpdatePending) {
        await Updates.reloadAsync();
        return;
      }

      const check = await Updates.checkForUpdateAsync();
      if (!check.isAvailable && !check.isRollBackToEmbedded) {
        setStatus({ tone: "ok", text: "You are on the latest version." });
        return;
      }

      setStatus({ tone: "neutral", text: "Downloading update..." });
      const fetched = await Updates.fetchUpdateAsync();
      if (fetched.isNew || fetched.isRollBackToEmbedded) {
        await Updates.reloadAsync();
        return;
      }

      setStatus({ tone: "ok", text: "You are on the latest version." });
    } catch (err) {
      const message =
        err instanceof Error ? err.message : "Could not check for updates.";
      setStatus({ tone: "err", text: message });
    } finally {
      setIsBusy(false);
    }
  }

  const buttonLabel = isUpdatePending
    ? "Restart to Update"
    : isUpdateAvailable
    ? "Download & Update App"
    : "Update App";

  return (
    <Card>
      <SectionHeader title="App Updates" subtitle={buildDetails} />
      {status ? (
        <Text
          style={[
            styles.updateStatus,
            status.tone === "ok" && styles.updateStatusOk,
            status.tone === "err" && styles.updateStatusErr,
          ]}
        >
          {status.text}
        </Text>
      ) : isUpdatePending ? (
        <Text style={[styles.updateStatus, styles.updateStatusOk]}>
          An update has been downloaded and is ready to install.
        </Text>
      ) : null}
      <Button
        label={buttonLabel}
        variant={isUpdatePending || isUpdateAvailable ? "primary" : "outline"}
        size="sm"
        loading={busy}
        onPress={() => void handleUpdatePress()}
      />
    </Card>
  );
}

const styles = StyleSheet.create({
  guestBtns: {
    gap: spacing.sm,
    width: "100%",
  },
  topRow: {
    flexDirection: "row",
    flexWrap: "wrap",
    alignItems: "center",
    justifyContent: "space-between",
    gap: spacing.md,
  },
  identityCol: {
    flex: 1,
    minWidth: 220,
  },
  eyebrow: {
    fontSize: 13,
    fontWeight: "700",
    color: colors.textMuted,
    letterSpacing: 0.8,
  },
  name: {
    fontSize: 24,
    fontWeight: "800",
    color: colors.text,
    marginTop: 2,
  },
  emailSub: {
    fontSize: 15,
    fontWeight: "500",
    color: colors.textMuted,
    marginTop: 2,
  },
  topActions: {
    flexDirection: "row",
    flexWrap: "wrap",
    alignItems: "center",
    flexShrink: 1,
    maxWidth: "100%",
    gap: spacing.sm,
  },
  noticeCard: {
    paddingVertical: spacing.md,
  },
  noticeOk: {
    backgroundColor: colors.courtGreenSoft,
    borderColor: "#86EFAC",
  },
  noticeErr: {
    backgroundColor: colors.dangerSoft,
    borderColor: "#FECACA",
  },
  divBox: {
    flexDirection: "row",
    flexWrap: "wrap",
    alignItems: "center",
    justifyContent: "space-between",
    gap: spacing.md,
    backgroundColor: colors.surfaceMuted,
    padding: spacing.md,
    borderRadius: radii.md,
    marginBottom: spacing.md,
  },
  divTitle: {
    fontSize: 16,
    fontWeight: "700",
    color: colors.navy,
    flex: 1,
    minWidth: 160,
  },
  divActions: {
    flexDirection: "row",
    flexWrap: "wrap",
    alignItems: "center",
    gap: spacing.sm,
  },
  subHeading: {
    fontSize: 15,
    fontWeight: "700",
    color: colors.textSecondary,
    marginTop: spacing.sm,
    marginBottom: 2,
  },
  subCaption: {
    fontSize: 13,
    fontWeight: "500",
    color: colors.textMuted,
    marginBottom: spacing.xs,
  },
  subRow: {
    flexDirection: "row",
    alignItems: "center",
    justifyContent: "space-between",
    paddingVertical: 9,
    borderBottomWidth: 1,
    borderBottomColor: colors.surfaceMuted,
  },
  subTitle: {
    fontSize: 15,
    fontWeight: "600",
    color: colors.text,
  },
  mutedText: {
    fontSize: 14,
    fontWeight: "500",
    color: colors.textMuted,
  },
  input: {
    borderWidth: 1,
    borderColor: colors.borderStrong,
    borderRadius: radii.md,
    paddingHorizontal: spacing.md,
    paddingVertical: 11,
    fontSize: 16,
    fontWeight: "500",
    color: colors.text,
    backgroundColor: colors.surface,
    marginBottom: spacing.md,
  },
  passwordFieldsGroup: {
    gap: 0,
  },
  updateStatus: {
    fontSize: 14,
    fontWeight: "600",
    color: colors.textSecondary,
    marginBottom: spacing.sm,
  },
  updateStatusOk: {
    color: colors.courtGreen,
  },
  updateStatusErr: {
    color: colors.danger,
  },
  notifStatusSpacing: {
    marginTop: spacing.sm,
    marginBottom: 0,
  },
  notifActions: {
    flexDirection: "row",
    flexWrap: "wrap",
    gap: spacing.sm,
    marginTop: spacing.md,
  },
  notifToggleRow: {
    flexDirection: "row",
    alignItems: "center",
    justifyContent: "space-between",
    gap: spacing.md,
  },
  notifToggleTextCol: {
    flex: 1,
    minWidth: 0,
  },
  notifToggleTitle: {
    fontSize: 15,
    fontWeight: "700",
    color: colors.text,
  },
  notifToggleSub: {
    fontSize: 13,
    fontWeight: "500",
    color: colors.textMuted,
    marginTop: 2,
    lineHeight: 18,
  },
  notifBlockedText: {
    fontSize: 13,
    fontWeight: "500",
    color: colors.danger,
    marginTop: spacing.sm,
    lineHeight: 18,
  },
  legalList: {
    gap: 2,
  },
  legalRow: {
    flexDirection: "row",
    alignItems: "center",
    gap: spacing.md,
    paddingVertical: spacing.sm,
    borderBottomWidth: 1,
    borderBottomColor: colors.surfaceMuted,
  },
  legalRowLast: {
    borderBottomWidth: 0,
    paddingBottom: 0,
  },
  legalRowPressed: {
    opacity: 0.72,
  },
  legalIconWrap: {
    width: 34,
    height: 34,
    borderRadius: radii.md,
    backgroundColor: colors.clubBlueSoft,
    alignItems: "center",
    justifyContent: "center",
  },
  legalTextCol: {
    flex: 1,
    minWidth: 0,
  },
  legalTitle: {
    fontSize: 15,
    fontWeight: "700",
    color: colors.text,
  },
  legalSub: {
    fontSize: 13,
    fontWeight: "500",
    color: colors.textMuted,
    marginTop: 1,
  },
});
