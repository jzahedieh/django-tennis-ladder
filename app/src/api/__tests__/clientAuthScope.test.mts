import assert from "node:assert/strict";
import { describe, it } from "node:test";

import {
  getFetchCacheMode,
  isAuthCookiePath,
  shouldSendAuthCredentials,
} from "../authScope.ts";

describe("authScope", () => {
  it("matches /v1/auth/ paths for refresh cookie scoping", () => {
    assert.equal(isAuthCookiePath("https://api.highgate-ladder.co.uk/v1/auth/login"), true);
    assert.equal(isAuthCookiePath("https://api.highgate-ladder.co.uk/v1/auth/refresh"), true);
    assert.equal(isAuthCookiePath("https://api.highgate-ladder.co.uk/v1/auth/logout"), true);
    assert.equal(isAuthCookiePath("/v1/auth/me"), true);
    assert.equal(
      isAuthCookiePath("https://api.highgate-ladder.co.uk/v1/ladder/seasons/2024/round/1/"),
      false
    );
    assert.equal(
      isAuthCookiePath("https://api.highgate-ladder.co.uk/v1/competitions/brookside/2024/"),
      false
    );
    assert.equal(
      isAuthCookiePath("https://api.highgate-ladder.co.uk/v1/ladder/seasons/?next=/v1/auth/login"),
      false
    );
  });

  it("sends credentials only on web /v1/auth/ requests", () => {
    assert.equal(
      shouldSendAuthCredentials("web", "https://api.highgate-ladder.co.uk/v1/auth/refresh"),
      true
    );
    assert.equal(
      shouldSendAuthCredentials("web", "https://api.highgate-ladder.co.uk/v1/ladder/seasons/"),
      false
    );
    assert.equal(
      shouldSendAuthCredentials("ios", "https://api.highgate-ladder.co.uk/v1/auth/refresh"),
      false
    );
    assert.equal(
      shouldSendAuthCredentials("android", "https://api.highgate-ladder.co.uk/v1/auth/login"),
      false
    );
  });

  it("forces no-store cache mode only on authenticated web requests", () => {
    assert.equal(getFetchCacheMode("web", true), "no-store");
    assert.equal(getFetchCacheMode("web", false), undefined);
    assert.equal(getFetchCacheMode("ios", true), undefined);
    assert.equal(getFetchCacheMode("android", true), undefined);
  });
});
