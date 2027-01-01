/** Return true when a request URL targets cookie-scoped auth endpoints (`/v1/auth/`). */
export function isAuthCookiePath(url: string): boolean {
  try {
    const pathname = new URL(url, "https://api.highgate-ladder.co.uk").pathname;
    return pathname === "/v1/auth" || pathname.startsWith("/v1/auth/");
  } catch {
    return url.includes("/v1/auth/");
  }
}

/**
 * Only send cookies / X-Client-Platform="web" on web requests to `/v1/auth/`
 * (where the refresh cookie lives with `Path=/v1/auth/`). Non-auth requests
 * stay credential-less so browsers accept `Access-Control-Allow-Origin: *`
 * from Cloudflare-cached public API responses and avoid OPTIONS preflights.
 */
export function shouldSendAuthCredentials(platform: string, url: string): boolean {
  return platform === "web" && isAuthCookiePath(url);
}

/**
 * Bypass the browser HTTP disk cache on authenticated web requests so a
 * previously cached anonymous (masked-surname) response for the same URL
 * is never reused after refresh/login completes.
 */
export function getFetchCacheMode(
  platform: string,
  hasToken: boolean
): RequestCache | undefined {
  return platform === "web" && hasToken ? "no-store" : undefined;
}
