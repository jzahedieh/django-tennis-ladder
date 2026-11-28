import json
from pathlib import Path

from django.core.management.base import BaseCommand, CommandError

from competitions.models import HandicapRuleSet
from competitions.services.brookside_2026_tables import (
    BROOKSIDE_2026_NAME,
    BROOKSIDE_2026_YEAR,
    get_brookside_2026_tables,
)


class Command(BaseCommand):
    help = "Idempotently seed the 2026 Brookside Handicap ruleset (Tables 1, 2, and 3)."

    def add_arguments(self, parser):
        parser.add_argument(
            "--file",
            dest="file_path",
            default=None,
            help="Optional JSON file overriding the built-in 2026 Brookside tables.",
        )
        parser.add_argument(
            "--name",
            default=None,
            help=f"Override ruleset name (default: '{BROOKSIDE_2026_NAME}').",
        )
        parser.add_argument(
            "--year",
            type=int,
            default=None,
            help=f"Override ruleset year (default: {BROOKSIDE_2026_YEAR}).",
        )

    def handle(self, *args, **options):
        if options["file_path"]:
            path = Path(options["file_path"])
            if not path.exists():
                raise CommandError(f"Ruleset file not found: {path}")
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
            except json.JSONDecodeError as exc:
                raise CommandError(f"Invalid JSON in {path}: {exc}") from exc
        else:
            data = get_brookside_2026_tables()

        name = options["name"] or data.get("name") or BROOKSIDE_2026_NAME
        year = options["year"] or int(data.get("year") or BROOKSIDE_2026_YEAR)

        for key in (
            "men_mixed_table_json",
            "women_table_json",
            "doubles_combined_table_json",
        ):
            if key not in data or not isinstance(data[key], dict):
                raise CommandError(f"Ruleset payload missing dict field '{key}'.")

        ruleset, created = HandicapRuleSet.objects.update_or_create(
            name=name,
            year=year,
            defaults={
                "men_mixed_table_json": data["men_mixed_table_json"],
                "women_table_json": data["women_table_json"],
                "doubles_combined_table_json": data["doubles_combined_table_json"],
                "notes": data.get("notes", ""),
            },
        )
        verb = "Created" if created else "Updated"
        self.stdout.write(
            self.style.SUCCESS(
                f"{verb} HandicapRuleSet #{ruleset.id}: {ruleset.name} ({ruleset.year}) "
                f"[T1={len(ruleset.men_mixed_table_json)}, "
                f"T2={len(ruleset.women_table_json)}, "
                f"T3={len(ruleset.doubles_combined_table_json)}]"
            )
        )
