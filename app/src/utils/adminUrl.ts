export interface AdminUrlUserLike {
  is_staff?: boolean | null;
  is_superuser?: boolean | null;
  admin_url?: string | null;
}

/**
 * Derive the Django web origin where `/<ADMIN_URL>/` is served from the API base URL
 * (or an explicit web origin override). Strips a leading `api.` subdomain because
 * `api.highgate-ladder.co.uk` only proxies `/v1/` while Django Admin lives on the apex host.
 */
export function deriveWebBaseUrl(
  apiBaseUrl: string,
  configuredWebUrl?: string | null
): string {
  const configured = configuredWebUrl?.trim();
  if (configured) {
    return configured.replace(/\/+$/, "");
  }

  const trimmed = apiBaseUrl.trim().replace(/\/+$/, "");
  if (!trimmed) {
    return "";
  }

  const match = /^(https?:\/\/)([^/?#]+)/i.exec(trimmed);
  if (match) {
    const [, scheme, authority] = match;
    const strippedAuthority = authority.replace(/^api\./i, "");
    return `${scheme.toLowerCase()}${strippedAuthority}`;
  }

  return trimmed;
}

/**
 * Resolve a server-provided admin path or HTTP(S) URL against the Django web origin,
 * rejecting non-HTTP(S) schemes and protocol-relative URLs.
 */
export function resolveAdminUrl(
  adminPathOrUrl: string | null | undefined,
  webBaseUrl: string
): string | null {
  const raw = adminPathOrUrl?.trim();
  if (!raw) {
    return null;
  }

  if (/^https?:\/\//i.test(raw)) {
    return raw;
  }

  if (raw.startsWith("//") || /^[a-z][a-z0-9+.-]*:/i.test(raw)) {
    return null;
  }

  const base = webBaseUrl.trim().replace(/\/+$/, "");
  if (!base) {
    return null;
  }

  const path = raw.startsWith("/") ? raw : `/${raw}`;
  return `${base}${path}`;
}

/** Return the resolved Django Admin URL only when the user is staff or superuser. */
export function resolveUserAdminUrl(
  user: AdminUrlUserLike | null | undefined,
  webBaseUrl: string
): string | null {
  if (!user || (!user.is_staff && !user.is_superuser)) {
    return null;
  }
  return resolveAdminUrl(user.admin_url, webBaseUrl);
}
