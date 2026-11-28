import json

from django.core.management.base import BaseCommand

from competitions.importers.schemas import (
    CanonicalDrawImport,
    build_example_draw_import,
)


class Command(BaseCommand):
    help = (
        "Print the Pydantic v2 JSON Schema for CanonicalDrawImport plus a concise "
        "example payload ready to paste into an LLM alongside a draw screenshot/PDF."
    )

    def add_arguments(self, parser):
        parser.add_argument(
            "--schema-only",
            action="store_true",
            default=False,
            help="Print only the raw JSON Schema (no example wrapper).",
        )

    def handle(self, *args, **options):
        schema = CanonicalDrawImport.model_json_schema()
        if options["schema_only"]:
            self.stdout.write(json.dumps(schema, indent=2))
            return

        payload = {
            "schema": schema,
            "example": build_example_draw_import(),
        }
        self.stdout.write(json.dumps(payload, indent=2))
