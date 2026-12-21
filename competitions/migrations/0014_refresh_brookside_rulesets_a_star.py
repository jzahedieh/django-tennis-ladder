from django.db import migrations

from competitions.services.brookside_2026_tables import get_brookside_2026_tables
from competitions.services.brookside_historic_tables import (
    get_brookside_2003_tables,
    get_brookside_2004_tables,
)


def refresh_existing_brookside_rulesets(apps, schema_editor):
    HandicapRuleSet = apps.get_model("competitions", "HandicapRuleSet")
    for tables in (
        get_brookside_2026_tables(),
        get_brookside_2004_tables(),
        get_brookside_2003_tables(),
    ):
        HandicapRuleSet.objects.filter(
            name=tables["name"],
            year=tables["year"],
        ).update(
            men_mixed_table_json=tables["men_mixed_table_json"],
            women_table_json=tables["women_table_json"],
            doubles_combined_table_json=tables["doubles_combined_table_json"],
            mixed_uses_women_table=bool(tables.get("mixed_uses_women_table", False)),
            notes=tables.get("notes", ""),
        )


class Migration(migrations.Migration):

    dependencies = [
        ("competitions", "0013_alter_editionrating_grade_and_more"),
    ]

    operations = [
        migrations.RunPython(
            refresh_existing_brookside_rulesets,
            reverse_code=migrations.RunPython.noop,
        ),
    ]
