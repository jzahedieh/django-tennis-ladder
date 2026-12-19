import assert from "node:assert/strict";
import { describe, it } from "node:test";

import {
  buildCompetitionEditionExportPath,
  buildLadderSeasonExportPath,
  parseContentDispositionFilename,
} from "../downloadUtils.ts";

describe("downloadUtils", () => {
  it("builds ladder and competition Excel export paths safely", () => {
    assert.equal(
      buildLadderSeasonExportPath(2026, 2),
      "/v1/ladder/seasons/2026/round/2/export/"
    );
    assert.equal(
      buildCompetitionEditionExportPath("brookside-handicap", 2026),
      "/v1/competitions/organiser/competitions/brookside-handicap/2026/export/"
    );
    assert.equal(
      buildCompetitionEditionExportPath("summer champs", 2026),
      "/v1/competitions/organiser/competitions/summer%20champs/2026/export/"
    );
  });

  it("parses Content-Disposition filenames and strips unsafe path segments", () => {
    assert.equal(
      parseContentDispositionFilename(
        'attachment; filename="ladderMay-Aug2026Results.xlsx"',
        "fallback.xlsx"
      ),
      "ladderMay-Aug2026Results.xlsx"
    );
    assert.equal(
      parseContentDispositionFilename(
        "attachment; filename=Brookside-2026.xlsx",
        "fallback.xlsx"
      ),
      "Brookside-2026.xlsx"
    );
    assert.equal(
      parseContentDispositionFilename(
        "attachment; filename=\"fallback-ascii.xlsx\"; filename*=UTF-8''Summer%20Champs%202026.xlsx",
        "fallback.xlsx"
      ),
      "Summer Champs 2026.xlsx"
    );
    assert.equal(
      parseContentDispositionFilename(
        'attachment; filename="../../evil/Brookside-2026.xlsx"',
        "fallback.xlsx"
      ),
      "Brookside-2026.xlsx"
    );
    assert.equal(
      parseContentDispositionFilename(null, "fallback.xlsx"),
      "fallback.xlsx"
    );
    assert.equal(
      parseContentDispositionFilename("attachment", "fallback.xlsx"),
      "fallback.xlsx"
    );
  });
});
