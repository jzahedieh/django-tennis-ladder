import getpass
import json
import os
from pathlib import Path
import urllib.error
import urllib.parse
import urllib.request

from django.core.management.base import BaseCommand, CommandError
from pydantic import ValidationError

from competitions.importers.providers import CanonicalJSONProvider
from competitions.services.identities import IdentitiesManifestIn


def _request_json(
    url: str,
    *,
    method: str = "GET",
    payload: dict | None = None,
    headers: dict[str, str] | None = None,
) -> dict:
    req_headers = {"Accept": "application/json", **(headers or {})}
    data = None
    if payload is not None:
        data = json.dumps(payload).encode("utf-8")
        req_headers["Content-Type"] = "application/json"

    req = urllib.request.Request(url, data=data, headers=req_headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=120) as resp:
            raw = resp.read().decode("utf-8")
            return json.loads(raw) if raw else {}
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", errors="replace")
        raise CommandError(
            f"HTTP {exc.code} {method} {url}: {body}"
        ) from exc
    except urllib.error.URLError as exc:
        raise CommandError(
            f"Network error {method} {url}: {exc.reason}"
        ) from exc


class Command(BaseCommand):
    help = (
        "Push a local competition JSON bundle folder to a local or production server "
        "via /v1/competitions/admin/... using X-API-Key or Staff JWT."
    )

    def add_arguments(self, parser):
        parser.add_argument(
            "--api-url",
            required=True,
            help="Base API URL (e.g. https://api.highgate-ladder.co.uk or http://localhost:8000).",
        )
        parser.add_argument(
            "--dir",
            dest="bundle_dir",
            required=True,
            help="Directory containing edition *.json files.",
        )
        parser.add_argument(
            "--identities",
            dest="identities_path",
            default="",
            help="Optional path to identities.json (defaults to <dir>/identities.json if present).",
        )
        parser.add_argument(
            "--api-key",
            default="",
            help="Scoped import API key (defaults to COMPETITIONS_IMPORT_API_KEY env var).",
        )
        parser.add_argument(
            "--email",
            default="",
            help="Optional staff email for JWT login if --api-key is not provided.",
        )
        parser.add_argument(
            "--password",
            default="",
            help="Optional staff password for JWT login (prompted if --email given without --password).",
        )
        parser.add_argument(
            "--dry-run",
            action="store_true",
            default=False,
            help="Call ?dry_run=true on identities and each edition without committing.",
        )
        parser.add_argument(
            "--draft",
            action="store_true",
            default=False,
            help="Call ?force_draft=true so editions start with is_public=False.",
        )
        parser.add_argument(
            "--publish",
            action="store_true",
            default=False,
            help="After live import, PATCH each edition to is_public=True.",
        )

    def handle(self, *args, **options):
        base_url = options["api_url"].strip().rstrip("/")
        bundle_dir = Path(options["bundle_dir"])
        if not bundle_dir.is_dir():
            raise CommandError(f"Bundle directory not found: {bundle_dir}")

        if options["draft"] and options["publish"]:
            raise CommandError("Cannot combine --draft and --publish.")

        identities_arg = (options.get("identities_path") or "").strip()
        identities_file = (
            Path(identities_arg)
            if identities_arg
            else bundle_dir / "identities.json"
        )
        if identities_arg and not identities_file.exists():
            raise CommandError(f"Identities file not found: {identities_file}")

        api_key = (
            options.get("api_key")
            or os.environ.get("COMPETITIONS_IMPORT_API_KEY", "")
        ).strip()
        auth_headers: dict[str, str] = {}
        if api_key:
            auth_headers["X-API-Key"] = api_key
        else:
            email = (options.get("email") or "").strip()
            if not email:
                raise CommandError(
                    "Provide --api-key (or COMPETITIONS_IMPORT_API_KEY) OR --email for staff JWT login."
                )
            password = options.get("password") or getpass.getpass(
                f"Password for {email}: "
            )
            login_res = _request_json(
                f"{base_url}/v1/auth/login",
                method="POST",
                payload={"email": email, "password": password, "device_label": "cli"},
            )
            token = login_res.get("access_token")
            if not token:
                raise CommandError("Login succeeded without returning access_token.")
            auth_headers["Authorization"] = f"Bearer {token}"

        # Validate locally before hitting network
        identities_payload: dict | None = None
        if identities_file.exists():
            try:
                manifest = IdentitiesManifestIn.model_validate_json(
                    identities_file.read_text(encoding="utf-8")
                )
                identities_payload = manifest.model_dump(mode="json")
            except (ValidationError, ValueError) as exc:
                raise CommandError(f"Invalid identities JSON {identities_file}: {exc}") from exc

        provider = CanonicalJSONProvider()
        editions: list[tuple[Path, dict, object]] = []
        for path in sorted(bundle_dir.glob("*.json")):
            if path.resolve() == identities_file.resolve():
                continue
            if "unresolved" in path.name.lower():
                continue
            try:
                raw = json.loads(path.read_text(encoding="utf-8"))
                canonical = provider.load(raw)
            except (ValidationError, ValueError, TypeError) as exc:
                raise CommandError(f"Invalid bundle JSON {path}: {exc}") from exc
            editions.append((path, raw, canonical))

        if not editions:
            raise CommandError(f"No edition JSON bundles found in {bundle_dir}")

        editions.sort(
            key=lambda item: (item[2].edition.year, item[2].competition.slug, item[0].name)
        )

        dry_run = bool(options["dry_run"])
        force_draft = bool(options["draft"])

        if identities_payload is not None:
            q = urllib.parse.urlencode({"dry_run": str(dry_run).lower()})
            id_res = _request_json(
                f"{base_url}/v1/competitions/admin/identities/?{q}",
                method="POST",
                payload=identities_payload,
                headers=auth_headers,
            )
            self.stdout.write(
                self.style.SUCCESS(
                    f"Pushed identities (dry_run={dry_run}): {json.dumps(id_res.get('stats', {}), sort_keys=True)}"
                )
            )
            for w in id_res.get("warnings", []):
                self.stdout.write(self.style.WARNING(f"  - {w}"))

        if dry_run and identities_payload is not None:
            self.stdout.write(
                self.style.WARNING(
                    "Note: remote --dry-run rolls back identities before each edition request, "
                    "so edition unresolved counts below reflect pre-identities state."
                )
            )

        imported_editions: list[tuple[str, int]] = []
        for path, raw, canonical in editions:
            q = urllib.parse.urlencode(
                {
                    "dry_run": str(dry_run).lower(),
                    "force_draft": str(force_draft).lower(),
                }
            )
            res = _request_json(
                f"{base_url}/v1/competitions/admin/import/?{q}",
                method="POST",
                payload=raw,
                headers=auth_headers,
            )
            slug = res["competition_slug"]
            year = res["year"]
            imported_editions.append((slug, year))
            self.stdout.write(
                f"  {slug} {year} ({path.name}): "
                f"run_id={res.get('import_run_id')}, "
                f"stats={json.dumps(res.get('stats', {}), sort_keys=True)}, "
                f"warnings={len(res.get('warnings', []))}, "
                f"unresolved={len(res.get('unresolved_identities', []))}"
            )
            for w in res.get("warnings", [])[:8]:
                self.stdout.write(self.style.WARNING(f"    - {w}"))

        if not dry_run and options["publish"]:
            for slug, year in imported_editions:
                pub_res = _request_json(
                    f"{base_url}/v1/competitions/admin/editions/{urllib.parse.quote(slug)}/{year}/",
                    method="PATCH",
                    payload={"is_public": True},
                    headers=auth_headers,
                )
                self.stdout.write(
                    self.style.SUCCESS(
                        f"  Published {slug} {year} (is_public={pub_res.get('is_public')})"
                    )
                )

        self.stdout.write(
            self.style.SUCCESS(
                f"Push complete ({'DRY-RUN' if dry_run else 'LIVE'}): {len(imported_editions)} edition(s)."
            )
        )
