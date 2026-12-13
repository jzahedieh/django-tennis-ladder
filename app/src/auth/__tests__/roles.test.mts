import assert from "node:assert/strict";
import { describe, it } from "node:test";

import {
  canAccessBrooksideOrganiser,
  canOrganiserEditCompetitionMatch,
  canShowBrooksideOrganiserWorkspace,
} from "../roles.ts";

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

describe("canShowBrooksideOrganiserWorkspace", () => {
  const organiserUser = {
    is_staff: false,
    is_superuser: false,
    roles: ["player", "brookside_organiser"],
  };

  it("allows desktop web for organisers and admins", () => {
    assert.equal(canShowBrooksideOrganiserWorkspace(organiserUser, "web", true), true);
    assert.equal(
      canShowBrooksideOrganiserWorkspace(
        { is_staff: true, is_superuser: false, roles: [] },
        "web",
        true
      ),
      true
    );
  });

  it("hides workspace on mobile web and native iOS/Android", () => {
    assert.equal(canShowBrooksideOrganiserWorkspace(organiserUser, "web", false), false);
    assert.equal(canShowBrooksideOrganiserWorkspace(organiserUser, "ios", true), false);
    assert.equal(canShowBrooksideOrganiserWorkspace(organiserUser, "ios", false), false);
    assert.equal(canShowBrooksideOrganiserWorkspace(organiserUser, "android", true), false);
    assert.equal(canShowBrooksideOrganiserWorkspace(organiserUser, "android", false), false);
  });

  it("denies regular players and null users even on desktop web", () => {
    assert.equal(canShowBrooksideOrganiserWorkspace(null, "web", true), false);
    assert.equal(
      canShowBrooksideOrganiserWorkspace(
        { is_staff: false, is_superuser: false, roles: ["player"] },
        "web",
        true
      ),
      false
    );
  });
});

describe("canOrganiserEditCompetitionMatch", () => {
  const organiserUser = {
    is_staff: false,
    is_superuser: false,
    roles: ["player", "brookside_organiser"],
  };

  it("allows staff and superusers on both handicap and open competitions", () => {
    assert.equal(
      canOrganiserEditCompetitionMatch(
        { is_staff: true, is_superuser: false, roles: [] },
        "handicap"
      ),
      true
    );
    assert.equal(
      canOrganiserEditCompetitionMatch(
        { is_staff: false, is_superuser: true, roles: [] },
        "open"
      ),
      true
    );
    assert.equal(
      canOrganiserEditCompetitionMatch(
        { is_staff: true, is_superuser: false, roles: [] },
        "championship"
      ),
      true
    );
  });

  it("allows brookside_organiser only on handicap competitions", () => {
    assert.equal(canOrganiserEditCompetitionMatch(organiserUser, "handicap"), true);
    assert.equal(canOrganiserEditCompetitionMatch(organiserUser, "open"), false);
    assert.equal(canOrganiserEditCompetitionMatch(organiserUser, "championship"), false);
    assert.equal(canOrganiserEditCompetitionMatch(organiserUser, null), false);
  });

  it("denies regular players and unauthenticated users", () => {
    assert.equal(canOrganiserEditCompetitionMatch(null, "handicap"), false);
    assert.equal(
      canOrganiserEditCompetitionMatch(
        { is_staff: false, is_superuser: false, roles: ["player"] },
        "handicap"
      ),
      false
    );
  });
});
