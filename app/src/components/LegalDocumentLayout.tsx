import React from "react";
import { StyleSheet, Text, View } from "react-native";

import { Button, Card, PageScroll } from "./ui";
import { colors, spacing } from "../theme/tokens";

export interface LegalNavAction {
  key: string;
  label: string;
  onPress: () => void;
  variant?: "outline" | "danger" | "secondary";
}

export function LegalDocumentLayout({
  title,
  subtitle = "Highgate Cricket & Lawn Tennis Club – Highgate Ladder & Competitions",
  actions = [],
  children,
}: {
  title: string;
  subtitle?: string;
  actions?: LegalNavAction[];
  children: React.ReactNode;
}) {
  return (
    <PageScroll>
      <View style={styles.wrap}>
        <View style={styles.headerRow}>
          <View style={styles.headerTextCol}>
            <Text style={styles.title}>{title}</Text>
            <Text style={styles.subtitle}>{subtitle}</Text>
          </View>
          {actions.length > 0 ? (
            <View style={styles.actionsRow}>
              {actions.map((action) => (
                <Button
                  key={action.key}
                  label={action.label}
                  variant={action.variant ?? "outline"}
                  size="sm"
                  onPress={action.onPress}
                />
              ))}
            </View>
          ) : null}
        </View>

        {children}
      </View>
    </PageScroll>
  );
}

export function LegalDocumentCard({
  lastUpdated = "Last updated: December 2026",
  children,
}: {
  lastUpdated?: string;
  children: React.ReactNode;
}) {
  return (
    <Card style={styles.docCard}>
      {lastUpdated ? <Text style={styles.updated}>{lastUpdated}</Text> : null}
      <View style={styles.docBody}>{children}</View>
    </Card>
  );
}

export function LegalSection({
  title,
  children,
}: {
  title: string;
  children: React.ReactNode;
}) {
  return (
    <View style={styles.section}>
      <Text style={styles.sectionTitle}>{title}</Text>
      <View style={styles.sectionBody}>{children}</View>
    </View>
  );
}

export function LegalParagraph({ children }: { children: React.ReactNode }) {
  return <Text style={styles.paragraph}>{children}</Text>;
}

export function LegalBulletList({ items }: { items: React.ReactNode[] }) {
  return (
    <View style={styles.list}>
      {items.map((item, idx) => (
        <View key={idx} style={styles.listRow}>
          <Text style={styles.bullet}>•</Text>
          <Text style={styles.listText}>{item}</Text>
        </View>
      ))}
    </View>
  );
}

const styles = StyleSheet.create({
  wrap: {
    width: "100%",
    maxWidth: 820,
    alignSelf: "center",
    gap: spacing.lg,
  },
  headerRow: {
    flexDirection: "row",
    flexWrap: "wrap",
    alignItems: "center",
    justifyContent: "space-between",
    gap: spacing.md,
  },
  headerTextCol: {
    flex: 1,
    minWidth: 240,
  },
  title: {
    fontSize: 28,
    fontWeight: "800",
    color: colors.text,
  },
  subtitle: {
    fontSize: 15,
    fontWeight: "500",
    color: colors.textMuted,
    marginTop: 4,
  },
  actionsRow: {
    flexDirection: "row",
    flexWrap: "wrap",
    alignItems: "center",
    gap: spacing.sm,
  },
  docCard: {
    padding: spacing.xl,
  },
  updated: {
    fontSize: 13,
    fontWeight: "600",
    color: colors.textMuted,
    marginBottom: spacing.md,
  },
  docBody: {
    gap: spacing.lg,
  },
  section: {
    gap: spacing.sm,
  },
  sectionTitle: {
    fontSize: 18,
    fontWeight: "800",
    color: colors.navy,
  },
  sectionBody: {
    gap: spacing.sm,
  },
  paragraph: {
    fontSize: 15,
    lineHeight: 22,
    fontWeight: "400",
    color: colors.textSecondary,
  },
  list: {
    gap: spacing.xs,
  },
  listRow: {
    flexDirection: "row",
    alignItems: "flex-start",
    gap: spacing.sm,
  },
  bullet: {
    fontSize: 15,
    lineHeight: 22,
    fontWeight: "700",
    color: colors.navy,
  },
  listText: {
    flex: 1,
    fontSize: 15,
    lineHeight: 22,
    fontWeight: "400",
    color: colors.textSecondary,
  },
});
