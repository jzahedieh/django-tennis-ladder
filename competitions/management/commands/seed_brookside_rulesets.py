import json
from pathlib import Path

from django.core.management.base import BaseCommand, CommandError

from competitions.models import HandicapRuleSet
from competitions.services.brookside_2026_tables import (
    BROOKSIDE_2026_NAME,
    BROOKSIDE_2026_YEAR,
    get_brookside_2026_tables,
)
from competitions.services.brookside_historic_tables import (
    get_brookside_2003_tables,
    get_brookside_2004_tables,
)


class Command(BaseCommand):
    help = (
        "Idempotently seed the official Brookside Handicap rulesets "
        "(2026 plus historic 2003 and 2004–2005 tables)."
    )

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

    def _upsert_ruleset(self, *, name: str, year: int, data: dict) -> None:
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
                "mixed_uses_women_table": bool(data.get("mixed_uses_women_table", False)),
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

    def handle(self, *args, **options):
        if options["file_path"]:
            path = Path(options["file_path"])
            if not path.exists():
                raise CommandError(f"Ruleset file not found: {path}")
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
            except json.JSONDecodeError as exc:
                raise CommandError(f"Invalid JSON in {path}: {exc}") from exc

            name = options["name"] or data.get("name") or BROOKSIDE_2026_NAME
            year = options["year"] or int(data.get("year") or BROOKSIDE_2026_YEAR)
            self._upsert_ruleset(name=name, year=year, data=data)
            return

        if options["name"] is not None or options["year"] is not None:
            data = get_brookside_2026_tables()
            name = options["name"] or BROOKSIDE_2026_NAME
            year = options["year"] or BROOKSIDE_2026_YEAR
            self._upsert_ruleset(name=name, year=year, data=data)
            return

        for tables in (
            get_brookside_2026_tables(),
            get_brookside_2004_tables(),
            get_brookside_2003_tables(),
        ):
            self._upsert_ruleset(
                name=tables["name"],
                year=tables["year"],
                data=tables,
            )
