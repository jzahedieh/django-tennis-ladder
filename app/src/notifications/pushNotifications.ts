import Constants from "expo-constants";
import * as Device from "expo-device";
import * as Notifications from "expo-notifications";
import * as SecureStore from "expo-secure-store";
import { Platform } from "react-native";

import { apiClient, extractApiError } from "../api/client";

const PUSH_TOKEN_STORAGE_KEY = "hg_expo_push_token";
const ANDROID_DEFAULT_CHANNEL_ID = "default";

let handlerConfigured = false;

export interface NotificationState {
  permissionStatus: Notifications.PermissionStatus | "unsupported";
  canAskAgain: boolean;
  registeredToken: string | null;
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

export async function getNotificationStateAsync(): Promise<NotificationState> {
  if (Platform.OS === "web") {
    return {
      permissionStatus: "unsupported",
      canAskAgain: false,
      registeredToken: null,
    };
  }
  const [perms, registeredToken] = await Promise.all([
    Notifications.getPermissionsAsync(),
    getStoredPushToken(),
  ]);
  return {
    permissionStatus: perms.status,
    canAskAgain: perms.canAskAgain,
    registeredToken,
  };
}

function blockedPermissionNotice(canAskAgain: boolean): string {
  return canAskAgain
    ? "Notification permission was not granted."
    : "Notifications are blocked in device settings. Open Settings to enable them.";
}

export async function enablePushNotificationsAsync(): Promise<EnablePushResult> {
  if (Platform.OS === "web") {
    throw new Error("Push notifications are only supported in native mobile builds.");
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

  const projectId =
    Constants.expoConfig?.extra?.eas?.projectId ??
    Constants.easConfig?.projectId;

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

export async function disablePushNotificationsAsync(): Promise<void> {
  if (Platform.OS === "web") {
    return;
  }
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

export function subscribeToNotificationResponses(
  onNavigate: (href: string) => void
): () => void {
  if (Platform.OS === "web") {
    return () => {};
  }
  const subscription = Notifications.addNotificationResponseReceivedListener(
    (response) => {
      const href = response.notification.request.content.data?.href;
      if (typeof href === "string" && href.startsWith("/")) {
        onNavigate(href);
      }
    }
  );
  return () => {
    subscription.remove();
  };
}
