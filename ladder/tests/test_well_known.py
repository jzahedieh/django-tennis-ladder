from django.test import TestCase, override_settings


class WellKnownEndpointsTests(TestCase):
    @override_settings(ANDROID_SHA256_CERT_FINGERPRINTS=[])
    def test_assetlinks_returns_404_when_unconfigured(self):
        response = self.client.get("/.well-known/assetlinks.json")
        self.assertEqual(response.status_code, 404)

    @override_settings(
        MOBILE_APP_PACKAGE_NAME="uk.co.highgateladder.competitions",
        ANDROID_SHA256_CERT_FINGERPRINTS=["AA:BB:CC:DD"],
    )
    def test_assetlinks_returns_json_when_configured(self):
        response = self.client.get("/.well-known/assetlinks.json")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response["Content-Type"], "application/json")
        self.assertEqual(
            response.json(),
            [
                {
                    "relation": ["delegate_permission/common.get_login_creds"],
                    "target": {
                        "namespace": "web",
                        "site": "https://highgate-ladder.co.uk",
                    },
                },
                {
                    "relation": ["delegate_permission/common.get_login_creds"],
                    "target": {
                        "namespace": "web",
                        "site": "https://www.highgate-ladder.co.uk",
                    },
                },
                {
                    "relation": [
                        "delegate_permission/common.handle_all_urls",
                        "delegate_permission/common.get_login_creds",
                    ],
                    "target": {
                        "namespace": "android_app",
                        "package_name": "uk.co.highgateladder.competitions",
                        "sha256_cert_fingerprints": ["AA:BB:CC:DD"],
                    },
                },
            ],
        )

    @override_settings(APPLE_TEAM_ID="")
    def test_aasa_returns_404_when_unconfigured(self):
        response = self.client.get("/.well-known/apple-app-site-association")
        self.assertEqual(response.status_code, 404)

    @override_settings(
        MOBILE_APP_PACKAGE_NAME="uk.co.highgateladder.competitions",
        APPLE_TEAM_ID="TEAM123456",
    )
    def test_aasa_returns_json_when_configured(self):
        response = self.client.get("/.well-known/apple-app-site-association")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response["Content-Type"], "application/json")
        self.assertEqual(
            response.json(),
            {
                "webcredentials": {
                    "apps": ["TEAM123456.uk.co.highgateladder.competitions"],
                }
            },
        )

    @override_settings(
        MOBILE_APP_PACKAGE_NAME="uk.co.highgateladder.competitions",
        ANDROID_SHA256_CERT_FINGERPRINTS=["AA:BB:CC:DD"],
        APPLE_TEAM_ID="TEAM123456",
    )
    def test_well_known_endpoints_support_head_requests(self):
        assetlinks_head = self.client.head("/.well-known/assetlinks.json")
        self.assertEqual(assetlinks_head.status_code, 200)
        self.assertEqual(assetlinks_head["Content-Type"], "application/json")

        aasa_head = self.client.head("/.well-known/apple-app-site-association")
        self.assertEqual(aasa_head.status_code, 200)
        self.assertEqual(aasa_head["Content-Type"], "application/json")
