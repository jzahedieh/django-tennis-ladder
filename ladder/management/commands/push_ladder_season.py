import datetime
import getpass
import json
import os
from pathlib import Path
import subprocess
import tempfile
import urllib.error
import urllib.parse
import urllib.request

from django.core.management.base import BaseCommand, CommandError
from pydantic import ValidationError

from ladder.services.season_import import (
    DEFAULT_2003_R3_PLAYER_OVERRIDES,
    LadderSeasonImportIn,
    convert_xls_to_xlsx,
    import_ladder_season,
    parse_historical_ladder_workbook,
)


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
        "Convert a historical ladder workbook (.xls/.xlsx) or canonical JSON "
        "and import it locally or via /v1/ladder/admin/import-season/."
    )

    def add_arguments(self, parser):
        source_group = parser.add_mutually_exclusive_group(required=True)
        source_group.add_argument(
            "--xls",
            dest="xls_path",
            help="Path to a local .xls or .xlsx workbook.",
        )
        source_group.add_argument(
            "--from-git-ref",
            dest="from_git_ref",
            help="Git object spec (e.g. ba3a8bb:ladder_import_scripts/xls/files/lad3_2003res.xls).",
        )
        source_group.add_argument(
            "--json",
            dest="json_path",
            help="Path to a pre-generated canonical season JSON file.",
        )

        parser.add_argument(
            "--name",
            default="Round 3 2003",
            help="Season display name (default: 'Round 3 2003').",
        )
        parser.add_argument(
            "--start-date",
            default="2003-09-01",
            help="Season start date YYYY-MM-DD (default: 2003-09-01).",
        )
        parser.add_argument(
            "--end-date",
            default="2003-12-31",
            help="Season end date YYYY-MM-DD (default: 2003-12-31).",
        )
        parser.add_argument(
            "--round",
            dest="season_round",
            type=int,
            default=3,
            help="Season round number (default: 3).",
        )
        parser.add_argument(
            "--draft",
            action="store_true",
            default=False,
            help="Mark the imported season as is_draft=True.",
        )
        parser.add_argument(
            "--no-2003-r3-overrides",
            action="store_true",
            default=False,
            help="Disable DEFAULT_2003_R3_PLAYER_OVERRIDES when parsing workbook.",
        )

        parser.add_argument(
            "--write-json",
            default="",
            help="Optional path to write canonical JSON payload.",
        )
        parser.add_argument(
            "--local",
            action="store_true",
            default=False,
            help="Run import directly against the local Django database.",
        )
        parser.add_argument(
            "--api-url",
            default="",
            help="Base API URL (e.g. https://api.highgate-ladder.co.uk or http://localhost:8000).",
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
            help="Preview import changes without committing to database.",
        )

    def _load_from_workbook(self, options) -> tuple[LadderSeasonImportIn, list[str]]:
        try:
            start_date = datetime.date.fromisoformat(options["start_date"])
            end_date = datetime.date.fromisoformat(options["end_date"])
        except ValueError as exc:
            raise CommandError(f"Invalid date option: {exc}") from exc

        if end_date < start_date:
            raise CommandError("--end-date must be on or after --start-date.")

        apply_2003_r3_overrides = (
            not options["no_2003_r3_overrides"]
            and start_date.year == 2003
            and options["season_round"] == 3
        )
        overrides = DEFAULT_2003_R3_PLAYER_OVERRIDES if apply_2003_r3_overrides else None

        with tempfile.TemporaryDirectory() as tmp_dir_str:
            tmp_dir = Path(tmp_dir_str)
            if options.get("from_git_ref"):
                ref_spec = options["from_git_ref"].strip()
                if ":" not in ref_spec:
                    raise CommandError(
                        "--from-git-ref must be formatted as <ref>:<path>."
                    )
                git_path = ref_spec.split(":", 1)[1]
                filename = Path(git_path).name or "import.xls"
                src_path = tmp_dir / filename
                try:
                    raw_bytes = subprocess.check_output(["git", "show", ref_spec])
                except subprocess.CalledProcessError as exc:
                    raise CommandError(
                        f"Failed to read {ref_spec} from git: {exc}"
                    ) from exc
                src_path.write_bytes(raw_bytes)
            else:
                src_path = Path(options["xls_path"])
                if not src_path.is_file():
                    raise CommandError(f"Workbook file not found: {src_path}")

            suffix = src_path.suffix.lower()
            if suffix == ".xls":
                xlsx_path = convert_xls_to_xlsx(src_path, tmp_dir)
            elif suffix == ".xlsx":
                xlsx_path = src_path
            else:
                raise CommandError(
                    f"Unsupported workbook extension {suffix!r}; expected .xls or .xlsx."
                )

            return parse_historical_ladder_workbook(
                xlsx_path,
                name=options["name"],
                start_date=start_date,
                end_date=end_date,
                season_round=options["season_round"],
                is_draft=bool(options["draft"]),
                player_overrides=overrides,
            )

    def _build_auth_headers(self, options, base_url: str) -> dict[str, str]:
        api_key = (
            options.get("api_key")
            or os.environ.get("COMPETITIONS_IMPORT_API_KEY", "")
        ).strip()
        if api_key:
            return {"X-API-Key": api_key}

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
        return {"Authorization": f"Bearer {token}"}

    def handle(self, *args, **options):
        use_local = bool(options["local"])
        base_url = (options.get("api_url") or "").strip().rstrip("/")
        write_json_arg = (options.get("write_json") or "").strip()

        if use_local and base_url:
            raise CommandError("Cannot combine --local and --api-url.")
        if not use_local and not base_url and not write_json_arg:
            raise CommandError("Specify at least one of --local, --api-url, or --write-json.")

        parser_notes: list[str] = []
        if options.get("json_path"):
            json_file = Path(options["json_path"])
            if not json_file.is_file():
                raise CommandError(f"JSON file not found: {json_file}")
            try:
                canonical = LadderSeasonImportIn.model_validate_json(
                    json_file.read_text(encoding="utf-8")
                )
            except (ValidationError, ValueError) as exc:
                raise CommandError(f"Invalid season JSON {json_file}: {exc}") from exc
        else:
            try:
                canonical, parser_notes = self._load_from_workbook(options)
            except (ValidationError, ValueError, FileNotFoundError, subprocess.CalledProcessError) as exc:
                raise CommandError(f"Failed to parse workbook: {exc}") from exc

        if parser_notes:
            self.stdout.write(f"Parser notes ({len(parser_notes)}):")
            for note in parser_notes:
                self.stdout.write(f"  - {note}")

        if write_json_arg:
            out_path = Path(write_json_arg)
            out_path.parent.mkdir(parents=True, exist_ok=True)
            out_path.write_text(canonical.model_dump_json(indent=2) + "\n", encoding="utf-8")
            self.stdout.write(self.style.SUCCESS(f"Wrote canonical JSON to {out_path}"))

        dry_run = bool(options["dry_run"])
        if use_local:
            result = import_ladder_season(canonical, dry_run=dry_run)
        elif base_url:
            auth_headers = self._build_auth_headers(options, base_url)
            q = urllib.parse.urlencode({"dry_run": str(dry_run).lower()})
            result = _request_json(
                f"{base_url}/v1/ladder/admin/import-season/?{q}",
                method="POST",
                payload=canonical.model_dump(mode="json"),
                headers=auth_headers,
            )
        else:
            return

        self.stdout.write(
            self.style.SUCCESS(
                f"Import {'DRY-RUN' if result['dry_run'] else 'LIVE'} complete: "
                f"season_id={result['season_id']}, "
                f"season_name={result['season_name']!r}, "
                f"season_created={result['season_created']}"
            )
        )
        self.stdout.write(f"Stats: {json.dumps(result['stats'], sort_keys=True)}")
        self.stdout.write(
            f"Created players ({len(result['created_players'])}): {result['created_players']}"
        )
        self.stdout.write(
            f"Matched via override ({len(result['matched_via_override'])}): {result['matched_via_override']}"
        )
        if result["warnings"]:
            self.stdout.write(self.style.WARNING(f"Warnings ({len(result['warnings'])}):"))
            for warning in result["warnings"]:
                self.stdout.write(self.style.WARNING(f"  - {warning}"))
