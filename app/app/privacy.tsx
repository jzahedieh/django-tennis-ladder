import { useRouter } from "expo-router";
import React from "react";
import { StyleSheet, Text, View } from "react-native";

import {
  LegalBulletList,
  LegalDocumentCard,
  LegalDocumentLayout,
  LegalParagraph,
  LegalSection,
} from "../src/components/LegalDocumentLayout";
import {
  DELETE_ACCOUNT_ROUTE,
  SUPPORT_EMAIL,
  SUPPORT_MAILTO_URL,
  TERMS_ROUTE,
  openExternalUrl,
} from "../src/constants/legal";
import { colors, radii, spacing } from "../src/theme/tokens";

export default function PrivacyPolicyScreen() {
  const router = useRouter();

  return (
    <LegalDocumentLayout
      title="Privacy Policy"
      actions={[
        {
          key: "terms",
          label: "Terms & Conditions",
          onPress: () => router.push(TERMS_ROUTE),
        },
        {
          key: "delete",
          label: "Delete Account",
          variant: "danger",
          onPress: () => router.push(DELETE_ACCOUNT_ROUTE),
        },
      ]}
    >
      <LegalDocumentCard>
        <LegalSection title="1. Who We Are">
          <LegalParagraph>
            Highgate Ladder Tracker (highgate-ladder.co.uk) and the{" "}
            <Text style={styles.bold}>
              Highgate Competitions / Ladder Tracker
            </Text>{" "}
            mobile and web apps are volunteer-run services operated for members of{" "}
            <Text style={styles.bold}>
              Highgate Cricket &amp; Lawn Tennis Club (Highgate CLTC)
            </Text>{" "}
            to organise club singles ladders, annual club competitions, division
            tables, and historical statistics.
          </LegalParagraph>
          <LegalParagraph>
            For any privacy questions or data requests, contact the club ladder
            administrators at{" "}
            <Text
              style={styles.link}
              onPress={() => openExternalUrl(SUPPORT_MAILTO_URL)}
            >
              {SUPPORT_EMAIL}
            </Text>
            .
          </LegalParagraph>
        </LegalSection>

        <LegalSection title="2. Information We Collect">
          <LegalBulletList
            items={[
              <>
                <Text style={styles.bold}>Account &amp; Profile Details:</Text>{" "}
                your name, email address (used as your login identifier), and
                securely hashed password. Passwords are stored using salted
                hashing and are never stored in plain text.
              </>,
              <>
                <Text style={styles.bold}>
                  Match &amp; Competition Activity:
                </Text>{" "}
                division assignments, singles ladder match scores, who entered
                or updated a score, tournament draws, and competition match
                results.
              </>,
              <>
                <Text style={styles.bold}>
                  Communication Preferences &amp; Device Tokens:
                </Text>{" "}
                division email notification subscriptions and, if you opt in on
                the mobile app, push notification device tokens (
                <Text style={styles.mono}>DevicePushToken</Text>) so we can
                deliver round and match alerts.
              </>,
              <>
                <Text style={styles.bold}>Session &amp; Security Data:</Text>{" "}
                secure session storage/cookies and hashed refresh tokens for
                keeping you signed in across the web and mobile apps, plus
                standard server access logs for security and troubleshooting.
              </>,
            ]}
          />
        </LegalSection>

        <LegalSection title="3. How Your Name Is Displayed">
          <LegalBulletList
            items={[
              <>
                <Text style={styles.bold}>Public visitors (not signed in):</Text>{" "}
                player names are masked as{" "}
                <Text style={styles.mono}>FirstName L.</Text> (first name and
                surname initial) across division grids, match lists,
                leaderboards, search results, and competition draws so full
                surnames are not exposed publicly.
              </>,
              <>
                <Text style={styles.bold}>Signed-in club members:</Text> full
                names are displayed so club players can identify division
                opponents and tournament partners.
              </>,
              <>
                <Text style={styles.bold}>Administrators:</Text> volunteer club
                administrators can view and manage account details to keep
                ladder divisions in sync with club membership.
              </>,
            ]}
          />
        </LegalSection>

        <LegalSection title="4. Third-Party Services & Data Sharing">
          <LegalParagraph>
            We do <Text style={styles.bold}>not</Text> sell your personal data,
            run third-party advertising, use tracking SDKs for ad targeting, or
            process financial payments through the service. Data is shared only
            with essential technical providers needed to operate the service:
          </LegalParagraph>
          <LegalBulletList
            items={[
              <>
                <Text style={styles.bold}>
                  Web hosting &amp; database infrastructure
                </Text>{" "}
                hosting the Django API and club database.
              </>,
              <>
                <Text style={styles.bold}>Transactional email delivery</Text>{" "}
                for account updates, password resets, and division email
                digests.
              </>,
              <>
                <Text style={styles.bold}>
                  Expo Push / Over-the-Air Updates &amp; Google Firebase Cloud
                  Messaging (FCM)
                </Text>{" "}
                to deliver optional Android/iOS push notifications and
                compatible app updates.
              </>,
            ]}
          />
        </LegalSection>

        <LegalSection title="5. Data Retention & Historical Club Records">
          <LegalParagraph>
            We keep your account details for as long as you participate in club
            ladders or competitions. Because division tables, head-to-head
            histories, and tournament brackets involve other club players,
            historical match scores and fixtures form part of the club&apos;s
            sporting archive.
          </LegalParagraph>
          <LegalParagraph>
            When you request account deletion, we permanently delete your login
            credentials, email address, active sessions/refresh tokens, push
            notification tokens, and email subscriptions, while historical match
            records are preserved in anonymized form under the label{" "}
            <Text style={styles.bold}>&quot;Former Member&quot;</Text> with all
            links to your personal identity removed.
          </LegalParagraph>
        </LegalSection>

        <LegalSection title="6. Children's Privacy">
          <LegalParagraph>
            This service is intended for Highgate CLTC ladder and adult/eligible
            tournament participants. We do not knowingly allow unsupervised
            sign-ups by children under 13 without club/parental oversight. If
            you believe a child&apos;s details should be removed or anonymized,
            please contact{" "}
            <Text
              style={styles.link}
              onPress={() => openExternalUrl(SUPPORT_MAILTO_URL)}
            >
              {SUPPORT_EMAIL}
            </Text>
            .
          </LegalParagraph>
        </LegalSection>

        <LegalSection title="7. Your UK GDPR Rights">
          <LegalParagraph>
            Under UK data protection law (UK GDPR), you have the right to:
          </LegalParagraph>
          <LegalBulletList
            items={[
              "Request access to the personal data we hold about you.",
              "Request correction of inaccurate details (such as your name or email address).",
              <>
                Request erasure and anonymization of your account via our{" "}
                <Text
                  style={styles.link}
                  onPress={() => router.push(DELETE_ACCOUNT_ROUTE)}
                >
                  Account Deletion page
                </Text>
                .
              </>,
              "Unsubscribe from division emails using any email unsubscribe link or disable push notifications in the app/device settings.",
              <>
                Lodge a complaint with the UK Information Commissioner&apos;s
                Office (ICO) at{" "}
                <Text
                  style={styles.link}
                  onPress={() => openExternalUrl("https://ico.org.uk")}
                >
                  ico.org.uk
                </Text>{" "}
                if you have unresolved concerns.
              </>,
            ]}
          />
        </LegalSection>

        <View style={styles.callout}>
          <Text style={styles.calloutText}>
            Need to update your details or delete your account? Visit the{" "}
            <Text
              style={styles.link}
              onPress={() => router.push(DELETE_ACCOUNT_ROUTE)}
            >
              Account Deletion page
            </Text>{" "}
            or email{" "}
            <Text
              style={styles.link}
              onPress={() => openExternalUrl(SUPPORT_MAILTO_URL)}
            >
              {SUPPORT_EMAIL}
            </Text>
            .
          </Text>
        </View>
      </LegalDocumentCard>
    </LegalDocumentLayout>
  );
}

const styles = StyleSheet.create({
  bold: {
    fontWeight: "700",
    color: colors.text,
  },
  mono: {
    fontWeight: "600",
    color: colors.navy,
  },
  link: {
    fontWeight: "700",
    color: colors.linkBlue,
  },
  callout: {
    backgroundColor: colors.surfaceMuted,
    borderWidth: 1,
    borderColor: colors.border,
    borderRadius: radii.md,
    padding: spacing.md,
  },
  calloutText: {
    fontSize: 14,
    lineHeight: 20,
    color: colors.textSecondary,
  },
});
