import json
from pathlib import Path

from django.core.management.base import BaseCommand, CommandError

from competitions.importers.pipeline import run_import
from competitions.importers.providers import get_provider, list_providers


class Command(BaseCommand):
    help = "Import a competition draw (or edition) using a registered provider."

    def add_arguments(self, parser):
        parser.add_argument(
            "--provider",
            required=True,
            choices=list_providers(),
            help="Import provider name (e.g. 'json', 'gsheets').",
        )
        parser.add_argument(
            "--file",
            dest="file_path",
            required=True,
            help="Path to the input file (.json or .xlsx).",
        )
        parser.add_argument(
            "--dry-run",
            action="store_true",
            default=False,
            help="Run full pipeline inside a rolled-back transaction and print stats/warnings.",
        )
        parser.add_argument("--competition-slug", default=None)
        parser.add_argument("--competition-name", default=None)
        parser.add_argument("--year", type=int, default=None)
        parser.add_argument("--draw-name", default=None)
        parser.add_argument("--draw-slug", default=None)
        parser.add_argument("--gender-category", default=None)
        parser.add_argument("--is-doubles", action="store_true", default=None)
        parser.add_argument("--is-plate", action="store_true", default=None)
        parser.add_argument("--parent-draw-slug", default=None)
        parser.add_argument("--sheet-name", default=None)
        parser.add_argument("--rankings-file", default=None)

    def handle(self, *args, **options):
        path = Path(options["file_path"])
        if not path.exists():
            raise CommandError(f"Input file not found: {path}")

        provider = get_provider(options["provider"])
        provider_kwargs = {
            k: options[k]
            for k in (
                "competition_slug",
                "competition_name",
                "year",
                "draw_name",
                "draw_slug",
                "gender_category",
                "is_doubles",
                "is_plate",
                "parent_draw_slug",
                "sheet_name",
                "rankings_file",
            )
            if options.get(k) is not None
        }

        try:
            canonical = provider.load(path, **provider_kwargs)
            result = run_import(
                canonical,
                provider_name=provider.name,
                source_ref=str(path),
                dry_run=bool(options["dry_run"]),
            )
        except Exception as exc:
            raise CommandError(f"Import failed: {exc}") from exc

        mode = "DRY-RUN (rolled back)" if result.dry_run else f"ImportRun #{result.import_run_id}"
        self.stdout.write(
            self.style.SUCCESS(
                f"Import succeeded [{mode}] hash={result.payload_hash[:12]}"
            )
        )
        self.stdout.write("Stats: " + json.dumps(result.stats, sort_keys=True))
        if result.warnings:
            self.stdout.write(
                self.style.WARNING(f"Warnings ({len(result.warnings)}):")
            )
            for w in result.warnings:
                self.stdout.write(f"  - {w}")
        if result.unresolved_identities:
            self.stdout.write(
                self.style.WARNING(
                    f"Unresolved identities ({len(result.unresolved_identities)}):"
                )
            )
            for item in result.unresolved_identities:
                self.stdout.write(f"  - {item['raw_name']}")
