import assert from "node:assert/strict";
import { describe, it } from "node:test";

import { canAccessBrooksideOrganiser } from "../roles.ts";

describe("canAccessBrooksideOrganiser", () => {
  it("denies null, undefined, and regular ladder players", () => {
    assert.equal(canAccessBrooksideOrganiser(null), false);
    assert.equal(canAccessBrooksideOrganiser(undefined), false);
    assert.equal(
      canAccessBrooksideOrganiser({
        is_staff: false,
        is_superuser: false,
        roles: ["player"],
      }),
      false
    );
  });

  it("allows brookside_organiser group members without staff flags", () => {
    assert.equal(
      canAccessBrooksideOrganiser({
        is_staff: false,
        is_superuser: false,
        roles: ["player", "brookside_organiser"],
      }),
      true
    );
  });

  it("allows admin role, staff, and superusers", () => {
    assert.equal(
      canAccessBrooksideOrganiser({
        is_staff: false,
        is_superuser: false,
        roles: ["admin"],
      }),
      true
    );
    assert.equal(
      canAccessBrooksideOrganiser({
        is_staff: true,
        is_superuser: false,
        roles: [],
      }),
      true
    );
    assert.equal(
      canAccessBrooksideOrganiser({
        is_staff: false,
        is_superuser: true,
        roles: [],
      }),
      true
    );
  });
});
