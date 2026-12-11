import { useRouter } from "expo-router";
import React from "react";
import { StyleSheet, Text } from "react-native";

import {
  LegalBulletList,
  LegalDocumentCard,
  LegalDocumentLayout,
  LegalParagraph,
  LegalSection,
} from "../src/components/LegalDocumentLayout";
import {
  DELETE_ACCOUNT_ROUTE,
  PRIVACY_ROUTE,
  SUPPORT_EMAIL,
  SUPPORT_MAILTO_URL,
  openExternalUrl,
} from "../src/constants/legal";
import { colors } from "../src/theme/tokens";

export default function TermsScreen() {
  const router = useRouter();

  return (
    <LegalDocumentLayout
      title="Terms & Conditions"
      actions={[
        {
          key: "privacy",
          label: "Privacy Policy",
          onPress: () => router.push(PRIVACY_ROUTE),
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
        <LegalSection title="1. About This Service">
          <LegalParagraph>
            Highgate Ladder Tracker (highgate-ladder.co.uk) and the{" "}
            <Text style={styles.bold}>
              Highgate Competitions / Ladder Tracker
            </Text>{" "}
            mobile and web apps are non-commercial, volunteer-run tools provided
            for members of{" "}
            <Text style={styles.bold}>
              Highgate Cricket &amp; Lawn Tennis Club (Highgate CLTC)
            </Text>
            . By creating or using an account, or submitting match scores, you
            agree to these Terms &amp; Conditions.
          </LegalParagraph>
        </LegalSection>

        <LegalSection title="2. Club Membership & Account Security">
          <LegalBulletList
            items={[
              "Player accounts are provisioned for current or past club ladder and tournament participants and kept aligned with the club membership list.",
              <>
                You are responsible for keeping your password confidential and
                updating your email address via{" "}
                <Text
                  style={styles.link}
                  onPress={() => router.push("/account")}
                >
                  My Account
                </Text>{" "}
                if it changes.
              </>,
              <>
                If you suspect unauthorised access to your account, please
                notify{" "}
                <Text
                  style={styles.link}
                  onPress={() => openExternalUrl(SUPPORT_MAILTO_URL)}
                >
                  {SUPPORT_EMAIL}
                </Text>{" "}
                promptly.
              </>,
            ]}
          />
        </LegalSection>

        <LegalSection title="3. Match Reporting & Fair Play">
          <LegalBulletList
            items={[
              "Members must only submit accurate scores for matches genuinely played within the relevant ladder round or tournament draw.",
              "Club ladder administrators may amend or remove erroneous results, adjust divisions, or resolve scheduling disputes at their discretion in accordance with club rules.",
            ]}
          />
        </LegalSection>

        <LegalSection title="4. Acceptable Use">
          <LegalParagraph>You agree not to:</LegalParagraph>
          <LegalBulletList
            items={[
              "Scrape, harvest, or bulk-collect member names, contact details, or division information from the website or API.",
              "Share private division WhatsApp invite links or fellow members' contact information outside Highgate CLTC.",
              "Attempt to disrupt, bypass authentication on, or overload the website, API, or database.",
            ]}
          />
        </LegalSection>

        <LegalSection title="5. Privacy & Account Deletion">
          <LegalParagraph>
            How we handle personal data is described in our{" "}
            <Text
              style={styles.link}
              onPress={() => router.push(PRIVACY_ROUTE)}
            >
              Privacy Policy
            </Text>
            . You may request permanent deactivation of your account and
            anonymization of your historical sporting records to{" "}
            <Text style={styles.bold}>&quot;Former Member&quot;</Text> at any
            time on our{" "}
            <Text
              style={styles.link}
              onPress={() => router.push(DELETE_ACCOUNT_ROUTE)}
            >
              Account Deletion page
            </Text>
            .
          </LegalParagraph>
        </LegalSection>

        <LegalSection title="6. Service Availability & Liability">
          <LegalParagraph>
            Because this service is maintained by volunteers for the club
            community, it is provided on an &quot;as-is&quot; and best-effort
            basis without guarantees of uninterrupted uptime. To the fullest
            extent permitted by law, Highgate CLTC and its volunteer maintainers
            are not liable for any indirect loss or inconvenience arising from
            temporary outages, scheduling changes, or data correction errors.
          </LegalParagraph>
        </LegalSection>

        <LegalSection title="7. Governing Law & Contact">
          <LegalParagraph>
            These Terms &amp; Conditions are governed by the laws of England and
            Wales. Questions or feedback can be sent to{" "}
            <Text
              style={styles.link}
              onPress={() => openExternalUrl(SUPPORT_MAILTO_URL)}
            >
              {SUPPORT_EMAIL}
            </Text>
            .
          </LegalParagraph>
        </LegalSection>
      </LegalDocumentCard>
    </LegalDocumentLayout>
  );
}

const styles = StyleSheet.create({
  bold: {
    fontWeight: "700",
    color: colors.text,
  },
  link: {
    fontWeight: "700",
    color: colors.linkBlue,
  },
});
