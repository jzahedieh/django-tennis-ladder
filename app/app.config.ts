import type { ConfigContext, ExpoConfig } from "expo/config";

declare const __dirname: string;

const fs = require("fs") as { existsSync: (filePath: string) => boolean };
const path = require("path") as { resolve: (...paths: string[]) => string };

const localGoogleServicesPath = path.resolve(__dirname, "google-services.json");
const googleServicesFile =
  process.env.GOOGLE_SERVICES_JSON ||
  (fs.existsSync(localGoogleServicesPath) ? "./google-services.json" : undefined);

export default ({ config }: ConfigContext): ExpoConfig => ({
  ...config,
  owner: "jz-apps",
  name: "Highgate Competitions",
  slug: "highgate-competitions",
  scheme: "highgate",
  version: "1.1.0",
  orientation: "portrait",
  icon: "./assets/icon.png",
  userInterfaceStyle: "light",
  runtimeVersion: {
    policy: "appVersion",
  },
  updates: {
    url: "https://u.expo.dev/1b1a5f8a-4327-439c-a4dd-1f599f8b0cb9",
  },
  extra: {
    ...(config.extra ?? {}),
    eas: {
      projectId: "1b1a5f8a-4327-439c-a4dd-1f599f8b0cb9",
    },
  },
  plugins: [
    "expo-router",
    "expo-secure-store",
    "./plugins/withAndroidAssetStatements",
    [
      "expo-build-properties",
      {
        android: {
          compileSdkVersion: 37,
          targetSdkVersion: 36,
        },
      },
    ],
    [
      "expo-splash-screen",
      {
        image: "./assets/splash-icon.png",
        backgroundColor: "#47704C",
        imageWidth: 200,
      },
    ],
    [
      "expo-notifications",
      {
        icon: "./assets/notification-icon.png",
        color: "#47704C",
        defaultChannel: "default",
      },
    ],
  ],
  experiments: {
    typedRoutes: true,
  },
  ios: {
    supportsTablet: true,
    bundleIdentifier: "uk.co.highgateladder.competitions",
    associatedDomains: [
      "webcredentials:highgate-ladder.co.uk",
      "webcredentials:www.highgate-ladder.co.uk",
    ],
  },
  android: {
    package: "uk.co.highgateladder.competitions",
    ...(googleServicesFile ? { googleServicesFile } : {}),
    adaptiveIcon: {
      foregroundImage: "./assets/android-icon-foreground.png",
      backgroundColor: "#47704C",
    },
    blockedPermissions: [
      "android.permission.READ_MEDIA_IMAGES",
      "android.permission.READ_MEDIA_VIDEO",
      "android.permission.READ_EXTERNAL_STORAGE",
      "android.permission.WRITE_EXTERNAL_STORAGE",
    ],
  },
  web: {
    bundler: "metro",
    output: "single",
    favicon: "./assets/highgate-logo.png",
    name: "Highgate Competitions",
    shortName: "Highgate",
    display: "standalone",
    backgroundColor: "#F8FAFC",
    themeColor: "#1D3557",
  },
});
