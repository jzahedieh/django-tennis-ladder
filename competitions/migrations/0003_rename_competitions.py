from django.db import migrations


def rename_competitions(apps, schema_editor):
    Competition = apps.get_model("competitions", "Competition")
    CompetitionEdition = apps.get_model("competitions", "CompetitionEdition")

    for comp in Competition.objects.filter(slug="brookside-handicap"):
        comp.name = "Brookside"
        comp.accent_color = "#8f3a24"
        comp.save(update_fields=["name", "accent_color"])

        for ed in CompetitionEdition.objects.filter(competition=comp):
            if ed.name.startswith("Brookside Handicap"):
                ed.name = "Brookside" + ed.name[len("Brookside Handicap") :]
                ed.save(update_fields=["name"])

    for comp in Competition.objects.filter(slug="summer-club-champs"):
        comp.name = "Summer Championships"
        comp.accent_color = "#184a2c"
        comp.save(update_fields=["name", "accent_color"])

        for ed in CompetitionEdition.objects.filter(competition=comp):
            new_name = None
            if ed.name.startswith("Summer Club Championships"):
                new_name = (
                    "Summer Championships"
                    + ed.name[len("Summer Club Championships") :]
                )
            elif ed.name.startswith("Summer Club Champs"):
                new_name = (
                    "Summer Championships" + ed.name[len("Summer Club Champs") :]
                )
            if new_name is not None and new_name != ed.name:
                ed.name = new_name
                ed.save(update_fields=["name"])


class Migration(migrations.Migration):

    dependencies = [
        ("competitions", "0002_competitionedition_notes"),
    ]

    operations = [
        migrations.RunPython(rename_competitions, migrations.RunPython.noop),
    ]
