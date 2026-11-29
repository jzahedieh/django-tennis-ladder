import json
from pathlib import Path

from django.core.management.base import BaseCommand, CommandError
from pydantic import ValidationError

from competitions.services.identities import (
    IdentitiesManifestIn,
    apply_identities_manifest,
)


class Command(BaseCommand):
    help = "Idempotently apply a portable identities.json mapping file."

    def add_arguments(self, parser):
        parser.add_argument(
            "--file",
            dest="file_path",
            required=True,
            help="Path to identities.json.",
        )
        parser.add_argument(
            "--dry-run",
            action="store_true",
            default=False,
            help="Preview changes inside a rolled-back transaction.",
        )

    def handle(self, *args, **options):
        path = Path(options["file_path"])
        if not path.exists():
            raise CommandError(f"Identities file not found: {path}")

        try:
            manifest = IdentitiesManifestIn.model_validate_json(
                path.read_text(encoding="utf-8")
            )
        except (ValidationError, ValueError) as exc:
            raise CommandError(f"Invalid identities JSON in {path}: {exc}") from exc

        res = apply_identities_manifest(manifest, dry_run=bool(options["dry_run"]))
        mode = "DRY-RUN (rolled back)" if res["dry_run"] else "APPLIED"
        self.stdout.write(
            self.style.SUCCESS(
                f"Identities [{mode}]: {json.dumps(res['stats'], sort_keys=True)}"
            )
        )
        if res["warnings"]:
            self.stdout.write(
                self.style.WARNING(f"Warnings ({len(res['warnings'])}):")
            )
            for w in res["warnings"]:
                self.stdout.write(f"  - {w}")
