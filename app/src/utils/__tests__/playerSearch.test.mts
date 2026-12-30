import assert from "node:assert/strict";
import { describe, it } from "node:test";

import {
  buildPlayerProfileHref,
  mapPlayerSearchOptions,
} from "../playerSearch.ts";

describe("playerSearch", () => {
  it("builds unified /player/ hrefs from slugs or numeric IDs", () => {
    assert.equal(
      buildPlayerProfileHref("alice-henderson"),
      "/player/alice-henderson"
    );
    assert.equal(buildPlayerProfileHref(42), "/player/42");
    assert.equal(
      buildPlayerProfileHref("  jane d  "),
      "/player/jane%20d"
    );
  });

  it("normalizes unified player search options with optional subtext and slug fallbacks", () => {
    const mapped = mapPlayerSearchOptions([
      {
        id: 99,
        slug: "alice-henderson",
        label: "Alice Henderson",
        subtext: "5 rounds · 3 draws · active 2024–2026",
      },
      {
        id: 100,
        slug: "   ",
        label: "Bob J.",
        subtext: "",
      },
    ]);

    assert.deepEqual(mapped, [
      {
        key: "player-99",
        label: "Alice Henderson",
        subtext: "5 rounds · 3 draws · active 2024–2026",
        href: "/player/alice-henderson",
      },
      {
        key: "player-100",
        label: "Bob J.",
        subtext: undefined,
        href: "/player/100",
      },
    ]);
  });
});
