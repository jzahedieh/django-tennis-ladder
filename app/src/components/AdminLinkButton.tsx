import { Ionicons } from "@expo/vector-icons";
import React from "react";
import {
  Linking,
  Platform,
  Pressable,
  StyleProp,
  StyleSheet,
  Text,
  View,
  ViewStyle,
} from "react-native";

import { colors, radii, spacing } from "../theme/tokens";

export type AdminLinkVariant = "button" | "dropdownItem" | "headerIcon";

/** Cross-platform link opening the Django Admin panel in a new browser tab (web) or system browser (native). */
export function AdminLinkButton({
  url,
  variant = "button",
  label = "Admin",
  onNavigate,
  iconColor,
  isDarkHeader = false,
  style,
}: {
  url: string;
  variant?: AdminLinkVariant;
  label?: string;
  onNavigate?: () => void;
  iconColor?: string;
  isDarkHeader?: boolean;
  style?: StyleProp<ViewStyle>;
}) {
  let content: React.ReactNode;
  let containerStyle: StyleProp<ViewStyle>;

  if (variant === "headerIcon") {
    containerStyle = [
      styles.headerIconBtn,
      isDarkHeader && styles.headerIconBtnDark,
      style,
    ];
    content = (
      <Ionicons
        name="shield-checkmark-outline"
        size={19}
        color={iconColor ?? colors.navyDark}
      />
    );
  } else if (variant === "dropdownItem") {
    containerStyle = [styles.dropdownItem, style];
    content = (
      <>
        <Text style={styles.dropdownItemText}>{label}</Text>
        <Ionicons name="open-outline" size={14} color={colors.textMuted} />
      </>
    );
  } else {
    containerStyle = [styles.button, style];
    content = (
      <>
        <Ionicons name="shield-checkmark-outline" size={15} color={colors.navy} />
        <Text style={styles.buttonText}>{label}</Text>
        <Ionicons name="open-outline" size={13} color={colors.navy} />
      </>
    );
  }

  if (Platform.OS === "web") {
    return (
      <a
        href={url}
        target="_blank"
        rel="noopener noreferrer"
        aria-label="Open Django Admin"
        title={variant === "headerIcon" ? label : undefined}
        onClick={onNavigate}
        style={{
          textDecoration: "none",
          display: variant === "dropdownItem" ? "block" : "inline-flex",
        }}
      >
        <View style={containerStyle}>{content}</View>
      </a>
    );
  }

  return (
    <Pressable
      onPress={() => {
        onNavigate?.();
        void Linking.openURL(url).catch(() => {});
      }}
      accessibilityRole="link"
      accessibilityLabel="Open Django Admin"
      hitSlop={variant === "headerIcon" ? 4 : undefined}
      style={({ pressed }) => [
        containerStyle,
        pressed &&
          (variant === "dropdownItem"
            ? styles.dropdownItemPressed
            : styles.pressed),
      ]}
    >
      {content}
    </Pressable>
  );
}

const styles = StyleSheet.create({
  button: {
    flexDirection: "row",
    alignItems: "center",
    justifyContent: "center",
    gap: 6,
    minHeight: 36,
    paddingHorizontal: spacing.md,
    paddingVertical: 7,
    borderRadius: radii.md,
    borderWidth: 1,
    backgroundColor: colors.clubBlueSoft,
    borderColor: colors.clubBlue,
  },
  buttonText: {
    fontSize: 14,
    fontWeight: "700",
    color: colors.navy,
  },
  dropdownItem: {
    flexDirection: "row",
    alignItems: "center",
    justifyContent: "space-between",
    gap: spacing.sm,
    paddingHorizontal: spacing.md,
    paddingVertical: 9,
  },
  dropdownItemPressed: {
    backgroundColor: colors.surfaceMuted,
  },
  dropdownItemText: {
    fontSize: 15,
    fontWeight: "600",
    color: colors.text,
  },
  headerIconBtn: {
    width: 38,
    height: 38,
    borderRadius: radii.md,
    alignItems: "center",
    justifyContent: "center",
    flexShrink: 0,
    backgroundColor: "rgba(255, 255, 255, 0.35)",
  },
  headerIconBtnDark: {
    backgroundColor: "rgba(255, 255, 255, 0.16)",
  },
  pressed: {
    opacity: 0.78,
  },
});
