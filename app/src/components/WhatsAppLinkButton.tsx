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

export function WhatsAppLinkButton({
  url,
  label = "WhatsApp",
  variant = "outline",
  style,
}: {
  url: string;
  label?: string;
  variant?: "outline" | "darkGhost";
  style?: StyleProp<ViewStyle>;
}) {
  const isDarkGhost = variant === "darkGhost";
  const iconColor = isDarkGhost ? "#86EFAC" : colors.courtGreen;
  const textStyle = isDarkGhost ? styles.textDarkGhost : styles.textOutline;
  const boxStyle = [
    styles.btn,
    isDarkGhost ? styles.btnDarkGhost : styles.btnOutline,
    style,
  ];

  const inner = (
    <>
      <Ionicons name="logo-whatsapp" size={15} color={iconColor} />
      <Text style={[styles.text, textStyle]}>{label}</Text>
    </>
  );

  if (Platform.OS === "web") {
    return (
      <a
        href={url}
        target="_blank"
        rel="noopener noreferrer"
        aria-label={`Open division ${label} group chat`}
        style={{ textDecoration: "none", display: "inline-flex" }}
      >
        <View style={boxStyle}>{inner}</View>
      </a>
    );
  }

  return (
    <Pressable
      onPress={() => void Linking.openURL(url)}
      accessibilityRole="link"
      accessibilityLabel={`Open division ${label} group chat`}
      style={({ pressed }) => [boxStyle, pressed && { opacity: 0.85 }]}
    >
      {inner}
    </Pressable>
  );
}

const styles = StyleSheet.create({
  btn: {
    flexDirection: "row",
    alignItems: "center",
    justifyContent: "center",
    gap: 6,
    minHeight: 36,
    paddingHorizontal: spacing.md,
    paddingVertical: 7,
    borderRadius: radii.md,
    borderWidth: 1,
  },
  btnOutline: {
    backgroundColor: colors.surface,
    borderColor: colors.borderStrong,
  },
  btnDarkGhost: {
    backgroundColor: "rgba(255, 255, 255, 0.08)",
    borderColor: "rgba(255, 255, 255, 0.28)",
  },
  text: {
    fontSize: 14,
    fontWeight: "700",
  },
  textOutline: {
    color: colors.navy,
  },
  textDarkGhost: {
    color: "#F1F5F9",
  },
});
