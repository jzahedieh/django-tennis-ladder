import Constants from "expo-constants";
import * as Device from "expo-device";
import * as Notifications from "expo-notifications";
import * as SecureStore from "expo-secure-store";
import { Platform } from "react-native";

import { apiClient, extractApiError } from "../api/client";

const PUSH_TOKEN_STORAGE_KEY = "hg_expo_push_token";
const PUSH_OPT_OUT_STORAGE_KEY = "hg_push_opted_out";
const PUSH_AUTO_PROMPTED_STORAGE_KEY = "hg_push_auto_prompted";
const ANDROID_DEFAULT_CHANNEL_ID = "default";

let handlerConfigured = false;
let inFlightSessionSync: Promise<NotificationState> | null = null;

export interface NotificationState {
  permissionStatus: Notifications.PermissionStatus | "unsupported";
  canAskAgain: boolean;
  registeredToken: string | null;
  optedOut: boolean;
  isPhysicalDevice: boolean;
}

export interface EnablePushResult {
  permissionStatus: Notifications.PermissionStatus;
  canAskAgain: boolean;
  token: string | null;
  registeredOnServer: boolean;
  notice: string;
}

export interface LocalTestNotificationResult {
  permissionStatus: Notifications.PermissionStatus;
  canAskAgain: boolean;
  sent: boolean;
  notice: string;
}

export function configureForegroundNotificationHandler(): void {
  if (Platform.OS === "web" || handlerConfigured) {
    return;
  }
  handlerConfigured = true;
  Notifications.setNotificationHandler({
    handleNotification: async () => ({
      shouldShowBanner: true,
      shouldShowList: true,
      shouldPlaySound: true,
      shouldSetBadge: false,
    }),
  });
}

export async function ensureAndroidNotificationChannelAsync(): Promise<void> {
  if (Platform.OS !== "android") {
    return;
  }
  await Notifications.setNotificationChannelAsync(ANDROID_DEFAULT_CHANNEL_ID, {
    name: "General",
    importance: Notifications.AndroidImportance.DEFAULT,
    vibrationPattern: [0, 250, 250, 250],
    lightColor: "#47704C",
  });
}

export async function getStoredPushToken(): Promise<string | null> {
  if (Platform.OS === "web") {
    return null;
  }
  return SecureStore.getItemAsync(PUSH_TOKEN_STORAGE_KEY);
}

export async function setStoredPushToken(token: string): Promise<void> {
  if (Platform.OS === "web") {
    return;
  }
  await SecureStore.setItemAsync(PUSH_TOKEN_STORAGE_KEY, token);
}

export async function clearStoredPushToken(): Promise<void> {
  if (Platform.OS === "web") {
    return;
  }
  await SecureStore.deleteItemAsync(PUSH_TOKEN_STORAGE_KEY);
}

export async function getPushOptedOut(): Promise<boolean> {
  if (Platform.OS === "web") {
    return false;
  }
  return (await SecureStore.getItemAsync(PUSH_OPT_OUT_STORAGE_KEY)) === "1";
}

export async function setPushOptedOut(optedOut: boolean): Promise<void> {
  if (Platform.OS === "web") {
    return;
  }
  if (optedOut) {
    await SecureStore.setItemAsync(PUSH_OPT_OUT_STORAGE_KEY, "1");
  } else {
    await SecureStore.deleteItemAsync(PUSH_OPT_OUT_STORAGE_KEY);
  }
}

export async function getPushAutoPrompted(): Promise<boolean> {
  if (Platform.OS === "web") {
    return false;
  }
  return (
    (await SecureStore.getItemAsync(PUSH_AUTO_PROMPTED_STORAGE_KEY)) === "1"
  );
}

export async function markPushAutoPrompted(): Promise<void> {
  if (Platform.OS === "web") {
    return;
  }
  await SecureStore.setItemAsync(PUSH_AUTO_PROMPTED_STORAGE_KEY, "1");
}

async function readNotificationStateAsync(): Promise<NotificationState> {
  if (Platform.OS === "web") {
    return {
      permissionStatus: "unsupported",
      canAskAgain: false,
      registeredToken: null,
      optedOut: false,
      isPhysicalDevice: false,
    };
  }
  const [perms, registeredToken, optedOut] = await Promise.all([
    Notifications.getPermissionsAsync(),
    getStoredPushToken(),
    getPushOptedOut(),
  ]);
  return {
    permissionStatus: perms.status,
    canAskAgain: perms.canAskAgain,
    registeredToken,
    optedOut,
    isPhysicalDevice: Boolean(Device.isDevice),
  };
}

export async function getNotificationStateAsync(): Promise<NotificationState> {
  if (inFlightSessionSync) {
    try {
      await inFlightSessionSync;
    } catch {
      // Fall through to read local state cleanly.
    }
  }
  return readNotificationStateAsync();
}

function blockedPermissionNotice(canAskAgain: boolean): string {
  return canAskAgain
    ? "Notification permission was not granted."
    : "Notifications are blocked in device settings. Open Settings to enable them.";
}

function resolveEasProjectId(): string | undefined {
  return (
    Constants.expoConfig?.extra?.eas?.projectId ?? Constants.easConfig?.projectId
  );
}

export async function syncPushNotificationsForSessionAsync(): Promise<NotificationState> {
  if (Platform.OS === "web") {
    return readNotificationStateAsync();
  }
  if (inFlightSessionSync) {
    return inFlightSessionSync;
  }

  inFlightSessionSync = (async () => {
    try {
      await ensureAndroidNotificationChannelAsync();

      if (await getPushOptedOut()) {
        return readNotificationStateAsync();
      }

      let perms = await Notifications.getPermissionsAsync();
      if (
        perms.status !== "granted" &&
        (perms.status === "undetermined" || perms.canAskAgain) &&
        !(await getPushAutoPrompted())
      ) {
        await markPushAutoPrompted();
        perms = await Notifications.requestPermissionsAsync();
      }

      if (perms.status !== "granted") {
        await clearStoredPushToken();
        return readNotificationStateAsync();
      }

      const projectId = resolveEasProjectId();
      if (Device.isDevice && projectId) {
        try {
          const tokenRes = await Notifications.getExpoPushTokenAsync({
            projectId,
          });
          const token = tokenRes.data;
          const platform = Platform.OS === "ios" ? "ios" : "android";
          const { error } = await apiClient.POST("/v1/account/devices/", {
            body: {
              expo_push_token: token,
              platform,
            },
          });
          if (!error) {
            await setStoredPushToken(token);
          }
        } catch {
          // Leave existing local state untouched if token/network registration fails.
        }
      }

      return readNotificationStateAsync();
    } finally {
      inFlightSessionSync = null;
    }
  })();

  return inFlightSessionSync;
}

export async function enablePushNotificationsAsync(): Promise<EnablePushResult> {
  if (Platform.OS === "web") {
    throw new Error(
      "Push notifications are only supported in native mobile builds."
    );
  }

  await ensureAndroidNotificationChannelAsync();
  await setPushOptedOut(false);
  await markPushAutoPrompted();

  let perms = await Notifications.getPermissionsAsync();
  if (perms.status !== "granted") {
    perms = await Notifications.requestPermissionsAsync();
  }

  if (perms.status !== "granted") {
    return {
      permissionStatus: perms.status,
      canAskAgain: perms.canAskAgain,
      token: null,
      registeredOnServer: false,
      notice: blockedPermissionNotice(perms.canAskAgain),
    };
  }

  if (!Device.isDevice) {
    return {
      permissionStatus: perms.status,
      canAskAgain: perms.canAskAgain,
      token: null,
      registeredOnServer: false,
      notice:
        "Local notifications enabled. Remote Expo push tokens require a physical device.",
    };
  }

  const projectId = resolveEasProjectId();
  if (!projectId) {
    return {
      permissionStatus: perms.status,
      canAskAgain: perms.canAskAgain,
      token: null,
      registeredOnServer: false,
      notice:
        "Permission granted for local notifications, but no EAS projectId is configured.",
    };
  }

  let token: string;
  try {
    const tokenRes = await Notifications.getExpoPushTokenAsync({ projectId });
    token = tokenRes.data;
  } catch (err) {
    const msg =
      err instanceof Error ? err.message : "Could not retrieve Expo push token.";
    return {
      permissionStatus: perms.status,
      canAskAgain: perms.canAskAgain,
      token: null,
      registeredOnServer: false,
      notice: `Permission granted for local notifications, but could not obtain remote push token: ${msg}`,
    };
  }

  const platform = Platform.OS === "ios" ? "ios" : "android";
  const { error } = await apiClient.POST("/v1/account/devices/", {
    body: {
      expo_push_token: token,
      platform,
    },
  });

  if (error) {
    throw new Error(
      extractApiError(error, "Could not register device for notifications.")
    );
  }

  await setStoredPushToken(token);
  return {
    permissionStatus: perms.status,
    canAskAgain: perms.canAskAgain,
    token,
    registeredOnServer: true,
    notice: "Push notifications enabled for this device.",
  };
}

async function unregisterStoredDeviceTokenAsync(): Promise<void> {
  const token = await getStoredPushToken();
  if (token) {
    try {
      await apiClient.DELETE("/v1/account/devices/", {
        body: { expo_push_token: token },
      });
    } catch {
      // Clear local push state regardless of network failure.
    }
  }
  await clearStoredPushToken();
}

export async function disablePushNotificationsAsync(): Promise<void> {
  if (Platform.OS === "web") {
    return;
  }
  await setPushOptedOut(true);
  await unregisterStoredDeviceTokenAsync();
}

export async function unregisterPushOnLogoutAsync(): Promise<void> {
  if (Platform.OS === "web") {
    return;
  }
  await unregisterStoredDeviceTokenAsync();
}

export async function sendLocalTestNotificationAsync(): Promise<LocalTestNotificationResult> {
  if (Platform.OS === "web") {
    throw new Error("Local test notifications are only supported on native builds.");
  }

  await ensureAndroidNotificationChannelAsync();

  let perms = await Notifications.getPermissionsAsync();
  if (perms.status !== "granted") {
    perms = await Notifications.requestPermissionsAsync();
  }

  if (perms.status !== "granted") {
    return {
      permissionStatus: perms.status,
      canAskAgain: perms.canAskAgain,
      sent: false,
      notice: blockedPermissionNotice(perms.canAskAgain),
    };
  }

  await Notifications.scheduleNotificationAsync({
    content: {
      title: "Highgate Competitions",
      body: "Test notification — alerts are working on this device.",
      data: { href: "/account" },
    },
    trigger: null,
  });

  return {
    permissionStatus: perms.status,
    canAskAgain: perms.canAskAgain,
    sent: true,
    notice: "Test notification sent.",
  };
}

export async function sendTestNotificationAsync(): Promise<LocalTestNotificationResult> {
  if (Platform.OS === "web") {
    throw new Error("Test notifications are only supported on native builds.");
  }

  await ensureAndroidNotificationChannelAsync();

  const registeredToken = await getStoredPushToken();
  if (registeredToken) {
    const perms = await Notifications.getPermissionsAsync();
    if (perms.status !== "granted") {
      return {
        permissionStatus: perms.status,
        canAskAgain: perms.canAskAgain,
        sent: false,
        notice: blockedPermissionNotice(perms.canAskAgain),
      };
    }

    const { data, error } = await apiClient.POST(
      "/v1/account/devices/test-push/",
      {
        body: { expo_push_token: registeredToken },
      }
    );
    if (error) {
      throw new Error(
        extractApiError(error, "Could not send test push notification.")
      );
    }
    return {
      permissionStatus: perms.status,
      canAskAgain: perms.canAskAgain,
      sent: true,
      notice: data?.detail || "Test push notification sent.",
    };
  }

  return sendLocalTestNotificationAsync();
}

export function subscribeToNotificationResponses(
  onNavigate: (href: string) => void
): () => void {
  if (Platform.OS === "web") {
    return () => {};
  }
  const handledIds = new Set<string>();

  const handleResponse = (
    response: Notifications.NotificationResponse | null | undefined
  ) => {
    if (!response) return;
    const reqId = response.notification.request.identifier;
    if (reqId) {
      if (handledIds.has(reqId)) return;
      handledIds.add(reqId);
    }
    const href = response.notification.request.content.data?.href;
    if (typeof href === "string" && href.startsWith("/")) {
      onNavigate(href);
    }
  };

  try {
    handleResponse(Notifications.getLastNotificationResponse());
  } catch {
    // Ignore if unavailable during cold start.
  }

  const subscription = Notifications.addNotificationResponseReceivedListener(
    (response) => {
      handleResponse(response);
    }
  );
  return () => {
    subscription.remove();
  };
}
