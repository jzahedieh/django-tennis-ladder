import assert from "node:assert/strict";
import { describe, it } from "node:test";

import {
  buildProfileHref,
  mapCompetitorSearchOptions,
  mapLadderSearchOptions,
  resolvePlayerSearchMode,
} from "../playerSearch.ts";

describe("playerSearch", () => {
  it("selects competition mode on competition routes and when competition context is active", () => {
    assert.equal(
      resolvePlayerSearchMode("/competitions/brookside-handicap", null),
      "competition"
    );
    assert.equal(
      resolvePlayerSearchMode(
        "/competitions/brookside-handicap/2026/mens-singles",
        "brookside-handicap"
      ),
      "competition"
    );
    assert.equal(
      resolvePlayerSearchMode("/competitor/alice-henderson", null),
      "competition"
    );
    assert.equal(
      resolvePlayerSearchMode("/competitor/42", undefined),
      "competition"
    );
    assert.equal(
      resolvePlayerSearchMode("/account", "brookside-handicap"),
      "competition"
    );
  });

  it("selects ladder mode on ladder routes and shared routes without active competition context", () => {
    const ladderRoutes = [
      "/",
      "/ladder",
      "/current",
      "/list",
      "/stats",
      "/enter",
      "/result/entry",
      "/2026/round/1",
      "/player/alice-henderson",
      "/player/competitor-smith",
      "/head_to_head/a/vs/b",
      "/account",
      "/competitors",
    ];

    for (const pathname of ladderRoutes) {
      assert.equal(
        resolvePlayerSearchMode(pathname, null),
        "ladder",
        `Expected ladder mode for ${pathname}`
      );
    }
    assert.equal(resolvePlayerSearchMode("", "   "), "ladder");
    assert.equal(resolvePlayerSearchMode(undefined, undefined), "ladder");
  });

  it("builds competition and ladder profile hrefs from slugs or numeric IDs", () => {
    assert.equal(
      buildProfileHref("competition", "alice-henderson"),
      "/competitor/alice-henderson"
    );
    assert.equal(buildProfileHref("competition", 42), "/competitor/42");
    assert.equal(
      buildProfileHref("ladder", "alice-henderson"),
      "/player/alice-henderson"
    );
    assert.equal(buildProfileHref("ladder", 7), "/player/7");
  });

  it("normalizes competitor search options with /competitor/ targets and slug fallbacks", () => {
    const mapped = mapCompetitorSearchOptions([
      {
        id: 12,
        slug: "alice-henderson",
        display_name: "Alice Henderson",
        ladder_player_id: 99,
        ladder_player_slug: "alice-ladder",
      },
      {
        id: 34,
        slug: "   ",
        display_name: "Ayrton D.",
        ladder_player_id: null,
        ladder_player_slug: null,
      },
    ]);

    assert.deepEqual(mapped, [
      {
        key: "competition-12",
        label: "Alice Henderson",
        href: "/competitor/alice-henderson",
      },
      {
        key: "competition-34",
        label: "Ayrton D.",
        href: "/competitor/34",
      },
    ]);
  });

  it("normalizes ladder search options with /player/ targets, optional subtext, and slug fallbacks", () => {
    const mapped = mapLadderSearchOptions([
      {
        id: 99,
        slug: "alice-henderson",
        label: "Alice Henderson",
        subtext: "5 rounds · active 2024–2026",
      },
      {
        id: 100,
        slug: "",
        label: "Bob J.",
        subtext: "",
      },
    ]);

    assert.deepEqual(mapped, [
      {
        key: "ladder-99",
        label: "Alice Henderson",
        subtext: "5 rounds · active 2024–2026",
        href: "/player/alice-henderson",
      },
      {
        key: "ladder-100",
        label: "Bob J.",
        subtext: undefined,
        href: "/player/100",
      },
    ]);
  });
});
