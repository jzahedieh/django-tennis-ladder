const {
  AndroidConfig,
  withAndroidManifest,
  withStringsXml,
} = require("expo/config-plugins");

const ASSET_STATEMENTS_JSON = JSON.stringify([
  {
    include: "https://highgate-ladder.co.uk/.well-known/assetlinks.json",
  },
  {
    include: "https://www.highgate-ladder.co.uk/.well-known/assetlinks.json",
  },
]);

// AAPT/AAPT2 strips unescaped double quotes in strings.xml; escape \ and " so
// getString(R.string.asset_statements) yields valid JSON at runtime.
const ASSET_STATEMENTS_ANDROID_STRING = ASSET_STATEMENTS_JSON
  .replace(/\\/g, "\\\\")
  .replace(/"/g, '\\"');

function applyAssetStatementsToStrings(stringsXml) {
  return AndroidConfig.Strings.setStringItem(
    [
      {
        $: { name: "asset_statements", translatable: "false" },
        _: ASSET_STATEMENTS_ANDROID_STRING,
      },
    ],
    stringsXml
  );
}

function applyAssetStatementsToManifest(androidManifest) {
  const mainApplication =
    AndroidConfig.Manifest.getMainApplicationOrThrow(androidManifest);
  AndroidConfig.Manifest.addMetaDataItemToMainApplication(
    mainApplication,
    "asset_statements",
    "@string/asset_statements",
    "resource"
  );
  return androidManifest;
}

/**
 * Add Android Digital Asset Links `asset_statements` string resource and
 * `<meta-data>` entry so Google Password Manager / Credential Manager can
 * verify two-way domain association with highgate-ladder.co.uk.
 */
function withAndroidAssetStatements(config) {
  config = withStringsXml(config, (modConfig) => {
    modConfig.modResults = applyAssetStatementsToStrings(modConfig.modResults);
    return modConfig;
  });

  config = withAndroidManifest(config, (modConfig) => {
    modConfig.modResults = applyAssetStatementsToManifest(modConfig.modResults);
    return modConfig;
  });

  return config;
}

withAndroidAssetStatements.ASSET_STATEMENTS_JSON = ASSET_STATEMENTS_JSON;
withAndroidAssetStatements.ASSET_STATEMENTS_ANDROID_STRING =
  ASSET_STATEMENTS_ANDROID_STRING;
withAndroidAssetStatements.applyAssetStatementsToStrings =
  applyAssetStatementsToStrings;
withAndroidAssetStatements.applyAssetStatementsToManifest =
  applyAssetStatementsToManifest;

module.exports = withAndroidAssetStatements;
