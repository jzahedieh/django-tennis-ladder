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

/**
 * Add Android Digital Asset Links `asset_statements` string resource and
 * `<meta-data>` entry so Google Password Manager / Credential Manager can
 * verify two-way domain association with highgate-ladder.co.uk.
 */
function withAndroidAssetStatements(config) {
  config = withStringsXml(config, (modConfig) => {
    modConfig.modResults = AndroidConfig.Strings.setStringItem(
      [
        {
          $: { name: "asset_statements", translatable: "false" },
          _: ASSET_STATEMENTS_JSON,
        },
      ],
      modConfig.modResults
    );
    return modConfig;
  });

  config = withAndroidManifest(config, (modConfig) => {
    const mainApplication = AndroidConfig.Manifest.getMainApplicationOrThrow(
      modConfig.modResults
    );
    AndroidConfig.Manifest.addMetaDataItemToMainApplication(
      mainApplication,
      "asset_statements",
      "@string/asset_statements",
      "resource"
    );
    return modConfig;
  });

  return config;
}

module.exports = withAndroidAssetStatements;
