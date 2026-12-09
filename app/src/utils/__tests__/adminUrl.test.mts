import assert from "node:assert/strict";
import { describe, it } from "node:test";

import {
  deriveWebBaseUrl,
  resolveAdminUrl,
  resolveUserAdminUrl,
} from "../adminUrl.ts";

describe("adminUrl", () => {
  it("derives production and local Django web origins from API base URLs", () => {
    assert.equal(
      deriveWebBaseUrl("https://api.highgate-ladder.co.uk"),
      "https://highgate-ladder.co.uk"
    );
    assert.equal(
      deriveWebBaseUrl("HTTPS://API.highgate-ladder.co.uk/"),
      "https://highgate-ladder.co.uk"
    );
    assert.equal(
      deriveWebBaseUrl("http://localhost:8000"),
      "http://localhost:8000"
    );
    assert.equal(
      deriveWebBaseUrl("http://192.168.1.42:8000/"),
      "http://192.168.1.42:8000"
    );
    assert.equal(
      deriveWebBaseUrl("http://api.localhost:8000"),
      "http://localhost:8000"
    );
    assert.equal(
      deriveWebBaseUrl("https://myapi.example.com"),
      "https://myapi.example.com"
    );
    assert.equal(deriveWebBaseUrl("   "), "");
  });

  it("prefers explicit configured web URL overrides", () => {
    assert.equal(
      deriveWebBaseUrl(
        "https://api.highgate-ladder.co.uk",
        "https://custom.highgate-ladder.co.uk/"
      ),
      "https://custom.highgate-ladder.co.uk"
    );
  });

  it("resolves relative, custom, and absolute admin URLs while rejecting unsafe schemes", () => {
    assert.equal(
      resolveAdminUrl("/admin/", "https://highgate-ladder.co.uk"),
      "https://highgate-ladder.co.uk/admin/"
    );
    assert.equal(
      resolveAdminUrl("/secret-admin/", "https://highgate-ladder.co.uk/"),
      "https://highgate-ladder.co.uk/secret-admin/"
    );
    assert.equal(
      resolveAdminUrl("secret-admin/", "http://localhost:8000"),
      "http://localhost:8000/secret-admin/"
    );
    assert.equal(
      resolveAdminUrl(
        "https://admin.highgate-ladder.co.uk/portal/",
        "https://highgate-ladder.co.uk"
      ),
      "https://admin.highgate-ladder.co.uk/portal/"
    );

    assert.equal(resolveAdminUrl("//evil.com/admin", "https://highgate-ladder.co.uk"), null);
    assert.equal(resolveAdminUrl("javascript:alert(1)", "https://highgate-ladder.co.uk"), null);
    assert.equal(resolveAdminUrl("data:text/html,hi", "https://highgate-ladder.co.uk"), null);
    assert.equal(resolveAdminUrl(null, "https://highgate-ladder.co.uk"), null);
    assert.equal(resolveAdminUrl("   ", "https://highgate-ladder.co.uk"), null);
    assert.equal(resolveAdminUrl("/admin/", ""), null);
  });

  it("gates resolved admin URL on staff or superuser status and admin_url presence", () => {
    const webBase = "https://highgate-ladder.co.uk";

    assert.equal(resolveUserAdminUrl(null, webBase), null);
    assert.equal(resolveUserAdminUrl(undefined, webBase), null);
    assert.equal(
      resolveUserAdminUrl(
        { is_staff: false, is_superuser: false, admin_url: "/admin/" },
        webBase
      ),
      null
    );
    assert.equal(
      resolveUserAdminUrl(
        { is_staff: true, is_superuser: false, admin_url: null },
        webBase
      ),
      null
    );
    assert.equal(
      resolveUserAdminUrl(
        { is_staff: true, is_superuser: false, admin_url: "/custom-admin/" },
        webBase
      ),
      "https://highgate-ladder.co.uk/custom-admin/"
    );
    assert.equal(
      resolveUserAdminUrl(
        { is_staff: false, is_superuser: true, admin_url: "/admin/" },
        webBase
      ),
      "https://highgate-ladder.co.uk/admin/"
    );
  });
});
