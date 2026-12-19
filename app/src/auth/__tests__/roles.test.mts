import assert from "node:assert/strict";
import { describe, it } from "node:test";

import {
  canAccessAnyCompetitionOrganiser,
  canAccessBrooksideOrganiser,
  canAccessChampionshipOrganiser,
  canAccessCompetitionOrganiser,
  canDownloadCompetitionExport,
  canDownloadLadderExport,
  canOrganiserEditCompetitionMatch,
  canShowAnyCompetitionOrganiserWorkspace,
  canShowBrooksideOrganiserWorkspace,
  canShowCompetitionOrganiserWorkspace,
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

describe("championship_organiser & competition organiser role helpers", () => {
  const champOrganiser = {
    is_staff: false,
    is_superuser: false,
    roles: ["player", "championship_organiser"],
  };
  const brooksideOrganiser = {
    is_staff: false,
    is_superuser: false,
    roles: ["player", "brookside_organiser"],
  };
  const staffUser = {
    is_staff: true,
    is_superuser: false,
    roles: [],
  };

  it("isolates championship_organiser vs brookside_organiser per competition type", () => {
    assert.equal(canAccessChampionshipOrganiser(champOrganiser), true);
    assert.equal(canAccessBrooksideOrganiser(champOrganiser), false);
    assert.equal(canAccessCompetitionOrganiser(champOrganiser, "championship"), true);
    assert.equal(canAccessCompetitionOrganiser(champOrganiser, "handicap"), false);
    assert.equal(canAccessCompetitionOrganiser(champOrganiser, "open"), false);

    assert.equal(canAccessChampionshipOrganiser(brooksideOrganiser), false);
    assert.equal(canAccessCompetitionOrganiser(brooksideOrganiser, "handicap"), true);
    assert.equal(canAccessCompetitionOrganiser(brooksideOrganiser, "championship"), false);

    assert.equal(canAccessAnyCompetitionOrganiser(champOrganiser), true);
    assert.equal(canAccessAnyCompetitionOrganiser(brooksideOrganiser), true);
    assert.equal(canAccessCompetitionOrganiser(staffUser, "championship"), true);
    assert.equal(canAccessCompetitionOrganiser(staffUser, "handicap"), true);
  });

  it("shows management workspace strictly on desktop web and never on mobile", () => {
    assert.equal(
      canShowCompetitionOrganiserWorkspace(champOrganiser, "championship", "web", true),
      true
    );
    assert.equal(
      canShowCompetitionOrganiserWorkspace(champOrganiser, "handicap", "web", true),
      false
    );
    assert.equal(
      canShowCompetitionOrganiserWorkspace(champOrganiser, "championship", "web", false),
      false
    );
    assert.equal(
      canShowCompetitionOrganiserWorkspace(champOrganiser, "championship", "ios", false),
      false
    );
    assert.equal(
      canShowCompetitionOrganiserWorkspace(champOrganiser, "championship", "android", false),
      false
    );
    assert.equal(canShowAnyCompetitionOrganiserWorkspace(champOrganiser, "ios", false), false);
    assert.equal(canShowAnyCompetitionOrganiserWorkspace(champOrganiser, "web", true), true);
  });

  it("enables mobile/web inline match score entry for championship_organiser only on championship", () => {
    assert.equal(canOrganiserEditCompetitionMatch(champOrganiser, "championship"), true);
    assert.equal(canOrganiserEditCompetitionMatch(champOrganiser, "handicap"), false);
    assert.equal(canOrganiserEditCompetitionMatch(champOrganiser, "open"), false);
  });

  it("gates ladder and competition Excel downloads to web admins and authorised organisers", () => {
    const regularPlayer = {
      is_staff: false,
      is_superuser: false,
      roles: ["player"],
    };

    assert.equal(canDownloadLadderExport(null, "web"), false);
    assert.equal(canDownloadLadderExport(regularPlayer, "web"), false);
    assert.equal(canDownloadLadderExport(brooksideOrganiser, "web"), true);
    assert.equal(canDownloadLadderExport(champOrganiser, "web"), true);
    assert.equal(canDownloadLadderExport(staffUser, "web"), true);
    assert.equal(canDownloadLadderExport(staffUser, "ios"), false);
    assert.equal(canDownloadLadderExport(brooksideOrganiser, "android"), false);

    assert.equal(canDownloadCompetitionExport(null, "handicap", "web"), false);
    assert.equal(canDownloadCompetitionExport(regularPlayer, "handicap", "web"), false);
    assert.equal(canDownloadCompetitionExport(brooksideOrganiser, "handicap", "web"), true);
    assert.equal(canDownloadCompetitionExport(brooksideOrganiser, "championship", "web"), false);
    assert.equal(canDownloadCompetitionExport(champOrganiser, "championship", "web"), true);
    assert.equal(canDownloadCompetitionExport(champOrganiser, "handicap", "web"), false);
    assert.equal(canDownloadCompetitionExport(staffUser, "handicap", "web"), true);
    assert.equal(canDownloadCompetitionExport(staffUser, "championship", "web"), true);
    assert.equal(canDownloadCompetitionExport(staffUser, "handicap", "ios"), false);
    assert.equal(canDownloadCompetitionExport(champOrganiser, "championship", "android"), false);
  });
});
