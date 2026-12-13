import assert from "node:assert/strict";
import { createRequire } from "node:module";
import test from "node:test";

const require = createRequire(import.meta.url);
const { XML } = require("@expo/config-plugins");
const withAndroidAssetStatements = require("../withAndroidAssetStatements.js");

test("asset_statements string escapes quotes for AAPT and parses cleanly after unescaping", () => {
  const stringsDoc = withAndroidAssetStatements.applyAssetStatementsToStrings({
    resources: { string: [] },
  });
  const xmlText = XML.format(stringsDoc);

  const match = xmlText.match(
    /<string name="asset_statements" translatable="false">([\s\S]*?)<\/string>/
  );
  assert.ok(match, `Expected asset_statements resource in XML:\n${xmlText}`);

  const xmlBody = match[1];
  assert.match(xmlBody, /\\"/, "Expected backslash-escaped quotes in strings.xml");
  assert.equal(
    /(^|[^\\])"/.test(xmlBody),
    false,
    `Found unescaped quote in strings.xml body: ${xmlBody}`
  );

  // Simulate AAPT unescaping \" -> " and \\ -> \
  const runtimeString = xmlBody.replace(/\\"/g, '"').replace(/\\\\/g, "\\");
  assert.deepEqual(JSON.parse(runtimeString), [
    { include: "https://highgate-ladder.co.uk/.well-known/assetlinks.json" },
    { include: "https://www.highgate-ladder.co.uk/.well-known/assetlinks.json" },
  ]);
});

test("withAndroidAssetStatements updates strings.xml and AndroidManifest.xml idempotently", () => {
  let stringsDoc: { resources: { string?: unknown[] } } = {
    resources: { string: [] },
  };
  stringsDoc = withAndroidAssetStatements.applyAssetStatementsToStrings(stringsDoc);
  stringsDoc = withAndroidAssetStatements.applyAssetStatementsToStrings(stringsDoc);
  assert.equal(stringsDoc.resources.string?.length, 1);

  let manifestDoc: Record<string, unknown> = {
    manifest: {
      application: [{ $: { "android:name": ".MainApplication" } }],
    },
  };
  manifestDoc =
    withAndroidAssetStatements.applyAssetStatementsToManifest(manifestDoc);
  manifestDoc =
    withAndroidAssetStatements.applyAssetStatementsToManifest(manifestDoc);

  const app = (
    manifestDoc.manifest as {
      application: {
        "meta-data"?: { $: Record<string, string> }[];
      }[];
    }
  ).application[0];
  const metaData = app["meta-data"] ?? [];
  assert.equal(metaData.length, 1);
  assert.deepEqual(metaData[0].$, {
    "android:name": "asset_statements",
    "android:resource": "@string/asset_statements",
  });
});
