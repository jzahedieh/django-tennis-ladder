import { Ionicons } from "@expo/vector-icons";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useRouter } from "expo-router";
import React, { useEffect, useState } from "react";
import { Pressable, StyleSheet, Text, TextInput, View } from "react-native";

import { apiClient, extractApiError } from "../src/api/client";
import { useAuth } from "../src/auth/AuthContext";
import {
  LegalBulletList,
  LegalDocumentLayout,
} from "../src/components/LegalDocumentLayout";
import { Button, Card, SectionHeader } from "../src/components/ui";
import {
  PRIVACY_ROUTE,
  SUPPORT_EMAIL,
  SUPPORT_MAILTO_URL,
  TERMS_ROUTE,
  openExternalUrl,
} from "../src/constants/legal";
import { colors, radii, spacing, useResponsive } from "../src/theme/tokens";

function formatShortDate(iso: string | null | undefined): string | null {
  if (!iso) return null;
  const dt = new Date(iso);
  if (Number.isNaN(dt.getTime())) return null;
  return dt.toLocaleDateString("en-GB", {
    day: "numeric",
    month: "short",
    year: "numeric",
  });
}

export default function DeleteAccountScreen() {
  const router = useRouter();
  const queryClient = useQueryClient();
  const { user } = useAuth();
  const { isDesktop } = useResponsive();

  const canonicalUserEmail =
    user && (user.email.includes("@") ? user.email.trim() : "");
  const hasLockedEmail = Boolean(canonicalUserEmail);

  const [email, setEmail] = useState(canonicalUserEmail || "");
  const [fullName, setFullName] = useState("");
  const [reason, setReason] = useState("");
  const [confirm, setConfirm] = useState(false);
  const [statusMsg, setStatusMsg] = useState<{
    type: "ok" | "err";
    text: string;
  } | null>(null);

  useEffect(() => {
    if (!user) return;
    if (canonicalUserEmail) {
      setEmail(canonicalUserEmail);
    }
    const derivedName = (
      user.player_name ||
      `${user.first_name} ${user.last_name}`.trim()
    ).trim();
    if (derivedName) {
      setFullName((prev) => prev || derivedName);
    }
  }, [user, canonicalUserEmail]);

  const { data: pendingStatus } = useQuery({
    queryKey: ["account-deletion-status", user?.id ?? null],
    enabled: Boolean(user),
    queryFn: async () => {
      const { data, error } = await apiClient.GET(
        "/v1/account/deletion-request/"
      );
      if (error || !data) {
        return null;
      }
      return data;
    },
  });

  const submitMutation = useMutation({
    mutationFn: async () => {
      const trimmedEmail = (
        hasLockedEmail && canonicalUserEmail ? canonicalUserEmail : email
      ).trim();
      if (!trimmedEmail) {
        throw new Error("Please enter your account email address.");
      }
      if (!confirm) {
        throw new Error(
          "Please tick the confirmation box to submit a deletion request."
        );
      }

      const { data, error } = await apiClient.POST(
        "/v1/account/deletion-request/",
        {
          body: {
            email: trimmedEmail,
            full_name: fullName.trim(),
            reason: reason.trim(),
            confirm,
            website: "",
          },
        }
      );
      if (error || !data) {
        throw new Error(
          extractApiError(error, "Could not submit your deletion request.")
        );
      }
      return data;
    },
    onSuccess: async (data) => {
      setStatusMsg({ type: "ok", text: data.detail });
      setReason("");
      setConfirm(false);
      await queryClient.invalidateQueries({
        queryKey: ["account-deletion-status"],
      });
    },
    onError: (err) => {
      setStatusMsg({ type: "err", text: (err as Error).message });
    },
  });

  const pendingDateLabel = formatShortDate(pendingStatus?.requested_at);

  return (
    <LegalDocumentLayout
      title="Delete Your Account"
      subtitle="Highgate Ladder & Highgate Competitions (Highgate CLTC)"
      actions={[
        {
          key: "privacy",
          label: "Privacy Policy",
          onPress: () => router.push(PRIVACY_ROUTE),
        },
        {
          key: "terms",
          label: "Terms",
          onPress: () => router.push(TERMS_ROUTE),
        },
      ]}
    >
      {statusMsg ? (
        <Card
          style={[
            styles.bannerCard,
            statusMsg.type === "err" ? styles.bannerErr : styles.bannerOk,
          ]}
        >
          <Text
            style={[
              styles.bannerTitle,
              {
                color:
                  statusMsg.type === "err" ? colors.danger : colors.courtGreen,
              },
            ]}
          >
            {statusMsg.type === "err"
              ? "Unable to Submit Request"
              : "Deletion Request Received"}
          </Text>
          <Text style={styles.bannerBody}>
            {statusMsg.text} Requests are typically completed within 7 days (and
            at most 30 days).
          </Text>
        </Card>
      ) : null}

      {pendingStatus?.has_pending_request ? (
        <Card style={[styles.bannerCard, styles.bannerInfo]}>
          <Text style={[styles.bannerTitle, { color: colors.navy }]}>
            Pending Deletion Request Already Queued
          </Text>
          <Text style={styles.bannerBody}>
            Your account already has a pending deletion request (#
            {pendingStatus.request_id}
            {pendingDateLabel ? `, submitted ${pendingDateLabel}` : ""}). Our
            volunteer administrators will complete it shortly.
          </Text>
        </Card>
      ) : null}

      <Card>
        <SectionHeader title="What Happens When Your Account Is Deleted" />
        <View style={[styles.summaryGrid, isDesktop && styles.summaryGridRow]}>
          <View style={styles.summaryCol}>
            <Text style={[styles.summaryColTitle, { color: colors.danger }]}>
              Permanently Deleted
            </Text>
            <LegalBulletList
              items={[
                "Your login account and password credentials",
                "Your email address and personal profile details",
                "Active web & mobile refresh tokens",
                "Push notification device tokens",
                "Division email notification subscriptions",
              ]}
            />
          </View>

          <View style={styles.summaryCol}>
            <Text style={[styles.summaryColTitle, { color: colors.navy }]}>
              Retained in Anonymized Form
            </Text>
            <LegalBulletList
              items={[
                <>
                  Historical match scores, division standings, and competition
                  draws remain visible as{" "}
                  <Text style={styles.bold}>&quot;Former Member&quot;</Text> with
                  all links to your identity removed so other players&apos;
                  match histories and club records remain accurate.
                </>,
                "Processed promptly by club administrators — typically within 7 days (at most 30 days under UK GDPR).",
              ]}
            />
          </View>
        </View>
      </Card>

      <Card>
        <SectionHeader title="Submit an Account Deletion Request" />

        <Text style={styles.label}>Account Email</Text>
        <TextInput
          value={email}
          onChangeText={setEmail}
          editable={!hasLockedEmail}
          autoCapitalize="none"
          autoCorrect={false}
          keyboardType="email-address"
          placeholder="you@example.com"
          style={[styles.input, hasLockedEmail && styles.inputReadonly]}
        />
        <Text style={styles.helperText}>
          Enter the email address associated with your Highgate Ladder login.
        </Text>

        <Text style={styles.label}>Full Name (optional)</Text>
        <TextInput
          value={fullName}
          onChangeText={setFullName}
          placeholder="First and last name"
          style={styles.input}
        />

        <Text style={styles.label}>Additional details (optional)</Text>
        <TextInput
          value={reason}
          onChangeText={setReason}
          multiline
          numberOfLines={3}
          placeholder="Optional note for the ladder administrators..."
          style={[styles.input, styles.textArea]}
        />

        <Pressable
          onPress={() => setConfirm((prev) => !prev)}
          accessibilityRole="checkbox"
          accessibilityState={{ checked: confirm }}
          style={styles.checkboxRow}
        >
          <Ionicons
            name={confirm ? "checkbox" : "square-outline"}
            size={22}
            color={confirm ? colors.danger : colors.textMuted}
          />
          <Text style={styles.checkboxLabel}>
            I understand that my login account will be permanently deactivated
            and my historical match records will be anonymized as &quot;Former
            Member&quot;.
          </Text>
        </Pressable>

        <Button
          label="Submit Deletion Request"
          variant="danger"
          loading={submitMutation.isPending}
          onPress={() => submitMutation.mutate()}
        />

        <View style={styles.footerDivider} />
        <Text style={styles.fallbackText}>
          Prefer to contact us directly? Email{" "}
          <Text
            style={styles.link}
            onPress={() => openExternalUrl(SUPPORT_MAILTO_URL)}
          >
            {SUPPORT_EMAIL}
          </Text>{" "}
          from the email address registered to your account.
        </Text>
      </Card>
    </LegalDocumentLayout>
  );
}

const styles = StyleSheet.create({
  bannerCard: {
    gap: 4,
  },
  bannerOk: {
    backgroundColor: colors.courtGreenSoft,
    borderColor: "#86EFAC",
  },
  bannerErr: {
    backgroundColor: colors.dangerSoft,
    borderColor: "#FECACA",
  },
  bannerInfo: {
    backgroundColor: colors.clubBlueSoft,
    borderColor: colors.clubBlue,
  },
  bannerTitle: {
    fontSize: 16,
    fontWeight: "800",
  },
  bannerBody: {
    fontSize: 14,
    lineHeight: 20,
    color: colors.textSecondary,
  },
  summaryGrid: {
    gap: spacing.lg,
  },
  summaryGridRow: {
    flexDirection: "row",
  },
  summaryCol: {
    flex: 1,
    gap: spacing.xs,
  },
  summaryColTitle: {
    fontSize: 15,
    fontWeight: "800",
  },
  bold: {
    fontWeight: "700",
    color: colors.text,
  },
  label: {
    fontSize: 14,
    fontWeight: "700",
    color: colors.textSecondary,
    marginTop: spacing.xs,
    marginBottom: 4,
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
  },
  inputReadonly: {
    backgroundColor: colors.surfaceMuted,
    color: colors.textMuted,
  },
  textArea: {
    minHeight: 84,
    textAlignVertical: "top",
    marginBottom: spacing.xs,
  },
  helperText: {
    fontSize: 13,
    color: colors.textMuted,
    marginTop: 4,
    marginBottom: spacing.sm,
  },
  checkboxRow: {
    flexDirection: "row",
    alignItems: "flex-start",
    gap: spacing.sm,
    marginTop: spacing.md,
    marginBottom: spacing.lg,
  },
  checkboxLabel: {
    flex: 1,
    fontSize: 14,
    lineHeight: 20,
    color: colors.textSecondary,
  },
  footerDivider: {
    height: 1,
    backgroundColor: colors.border,
    marginVertical: spacing.lg,
  },
  fallbackText: {
    fontSize: 13,
    lineHeight: 19,
    color: colors.textMuted,
  },
  link: {
    fontWeight: "700",
    color: colors.linkBlue,
  },
});
