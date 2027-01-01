import json
import tempfile
from pathlib import Path

from django.contrib.auth.models import User
from django.core.management import call_command
from django.test import TestCase, override_settings


class ExportOpenApiTests(TestCase):
    def test_export_openapi_command_outputs_valid_schema(self):
        with tempfile.TemporaryDirectory() as tmp_dir:
            out_file = Path(tmp_dir) / "openapi.json"
            call_command("export_openapi", output=str(out_file))

            self.assertTrue(out_file.exists())
            schema = json.loads(out_file.read_text(encoding="utf-8"))
            self.assertTrue(schema["openapi"].startswith("3.1"))

            paths = schema["paths"]
            self.assertIn("/v1/auth/login", paths)
            self.assertIn("/v1/ladder/seasons/current/overview", paths)
            self.assertIn("/v1/players/search/", paths)
            self.assertIn("/v1/account/", paths)


class SwaggerDocsGateTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.member = User.objects.create_user(
            username="member@example.com",
            email="member@example.com",
            password="Password123!",
        )
        cls.inactive_user = User.objects.create_user(
            username="inactive@example.com",
            email="inactive@example.com",
            password="Password123!",
            is_active=False,
        )

    @override_settings(DEBUG=False, ALLOWED_HOSTS=["testserver", "api.highgate-ladder.co.uk"])
    def test_anonymous_user_redirected_to_login_in_production(self):
        swagger_resp = self.client.get("/swagger", HTTP_HOST="api.highgate-ladder.co.uk")
        self.assertEqual(swagger_resp.status_code, 302)
        self.assertEqual(swagger_resp["Location"], "/v1/docs")

        docs_resp = self.client.get("/v1/docs", HTTP_HOST="api.highgate-ladder.co.uk")
        self.assertEqual(docs_resp.status_code, 302)
        self.assertEqual(docs_resp["Location"], "/accounts/login/?next=/v1/docs")

        schema_resp = self.client.get(
            "/v1/openapi.json", HTTP_HOST="api.highgate-ladder.co.uk"
        )
        self.assertEqual(schema_resp.status_code, 302)
        self.assertEqual(
            schema_resp["Location"], "/accounts/login/?next=/v1/openapi.json"
        )

    @override_settings(DEBUG=False, ALLOWED_HOSTS=["testserver", "api.highgate-ladder.co.uk"])
    def test_authenticated_member_can_access_swagger_and_schema(self):
        self.assertTrue(
            self.client.login(username="member@example.com", password="Password123!")
        )

        docs_resp = self.client.get("/v1/docs", HTTP_HOST="api.highgate-ladder.co.uk")
        self.assertEqual(docs_resp.status_code, 200)
        self.assertContains(docs_resp, "SwaggerUIBundle")

        schema_resp = self.client.get(
            "/v1/openapi.json", HTTP_HOST="api.highgate-ladder.co.uk"
        )
        self.assertEqual(schema_resp.status_code, 200)
        schema = json.loads(schema_resp.content)
        self.assertIn("/v1/auth/login", schema["paths"])

    @override_settings(DEBUG=False, ALLOWED_HOSTS=["testserver", "api.highgate-ladder.co.uk"])
    def test_inactive_user_cannot_access_swagger(self):
        self.client.force_login(self.inactive_user)
        docs_resp = self.client.get("/v1/docs", HTTP_HOST="api.highgate-ladder.co.uk")
        self.assertEqual(docs_resp.status_code, 302)
        self.assertEqual(docs_resp["Location"], "/accounts/login/?next=/v1/docs")

    @override_settings(DEBUG=False, ALLOWED_HOSTS=["testserver", "api.highgate-ladder.co.uk"])
    def test_login_page_and_post_flow_on_api_host(self):
        login_page = self.client.get(
            "/accounts/login/?next=/v1/docs", HTTP_HOST="api.highgate-ladder.co.uk"
        )
        self.assertEqual(login_page.status_code, 200)

        login_post = self.client.post(
            "/accounts/login/",
            {
                "username": "member@example.com",
                "password": "Password123!",
                "next": "/v1/docs",
            },
            HTTP_HOST="api.highgate-ladder.co.uk",
        )
        self.assertRedirects(
            login_post,
            "/v1/docs",
            fetch_redirect_response=False,
        )

        docs_resp = self.client.get("/v1/docs", HTTP_HOST="api.highgate-ladder.co.uk")
        self.assertEqual(docs_resp.status_code, 200)

    @override_settings(DEBUG=True)
    def test_debug_mode_allows_anonymous_docs(self):
        docs_resp = self.client.get("/v1/docs", REMOTE_ADDR="10.0.0.1")
        self.assertEqual(docs_resp.status_code, 200)
        schema_resp = self.client.get("/v1/openapi.json", REMOTE_ADDR="10.0.0.1")
        self.assertEqual(schema_resp.status_code, 200)
