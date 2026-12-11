import { Linking } from "react-native";

export const SUPPORT_EMAIL = "feedback@highgate-ladder.co.uk";
export const SUPPORT_MAILTO_URL = `mailto:${SUPPORT_EMAIL}`;

export const PRIVACY_POLICY_URL = "https://highgate-ladder.co.uk/privacy";
export const TERMS_URL = "https://highgate-ladder.co.uk/terms";
export const ACCOUNT_DELETION_URL = "https://highgate-ladder.co.uk/delete-account";

export const PRIVACY_ROUTE = "/privacy" as const;
export const TERMS_ROUTE = "/terms" as const;
export const DELETE_ACCOUNT_ROUTE = "/delete-account" as const;

export function openExternalUrl(url: string): void {
  void Linking.openURL(url).catch(() => {});
}
