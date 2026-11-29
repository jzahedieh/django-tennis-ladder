import json

from django.conf import settings
from django.core.management.base import BaseCommand
from django.db import transaction

from competitions.models import (
    Competition,
    CompetitionEdition,
    Competitor,
    CompetitorAlias,
    Draw,
    DrawEntrant,
    DrawEntrantMember,
    EditionRating,
    HandicapRuleSet,
    ImportRun,
    Round,
    TournamentMatch,
    UnresolvedIdentity,
)


def _current_counts() -> dict[str, int]:
    return {
        "competitions": Competition.objects.count(),
        "editions": CompetitionEdition.objects.count(),
        "draws": Draw.objects.count(),
        "rounds": Round.objects.count(),
        "entrants": DrawEntrant.objects.count(),
        "entrant_members": DrawEntrantMember.objects.count(),
        "matches": TournamentMatch.objects.count(),
        "ratings": EditionRating.objects.count(),
        "competitors": Competitor.objects.count(),
        "aliases": CompetitorAlias.objects.count(),
        "import_runs": ImportRun.objects.count(),
        "unresolved_identities": UnresolvedIdentity.objects.count(),
        "handicap_rulesets": HandicapRuleSet.objects.count(),
    }


class Command(BaseCommand):
    help = (
        "Safely wipe all competitions_* tables (preserving ladder_* and, by default, "
        "HandicapRuleSet). Guarded by DEBUG=True/--force and requires --confirm."
    )

    def add_arguments(self, parser):
        parser.add_argument(
            "--force",
            action="store_true",
            default=False,
            help="Allow running even when settings.DEBUG is False.",
        )
        parser.add_argument(
            "--confirm",
            action="store_true",
            default=False,
            help="Required to actually delete competitions data (otherwise prints counts only).",
        )
        parser.add_argument(
            "--include-rulesets",
            action="store_true",
            default=False,
            help="Also delete HandicapRuleSet rows (preserved by default).",
        )

    def handle(self, *args, **options):
        if not settings.DEBUG and not options["force"]:
            self.stdout.write(
                self.style.WARNING(
                    "Refusing to run reset_competitions because settings.DEBUG is False. "
                    "Pass --force if you truly intend to wipe competitions data."
                )
            )
            return

        before = _current_counts()
        if not options["confirm"]:
            self.stdout.write(
                self.style.WARNING(
                    "Dry preview (no rows deleted — pass --confirm to execute wipe):"
                )
            )
            self.stdout.write(json.dumps(before, indent=2, sort_keys=True))
            return

        with transaction.atomic():
            Draw.objects.update(champion_entrant=None, runner_up_entrant=None)
            TournamentMatch.objects.all().delete()
            Round.objects.all().delete()
            DrawEntrantMember.objects.all().delete()
            DrawEntrant.objects.all().delete()
            Draw.objects.all().delete()
            EditionRating.objects.all().delete()
            UnresolvedIdentity.objects.all().delete()
            ImportRun.objects.all().delete()
            CompetitorAlias.objects.all().delete()
            Competitor.objects.all().delete()
            CompetitionEdition.objects.all().delete()
            Competition.objects.all().delete()
            if options["include_rulesets"]:
                HandicapRuleSet.objects.all().delete()

        after = _current_counts()
        self.stdout.write(
            self.style.SUCCESS(
                "Cleared competitions tables (ladder tables untouched)."
            )
        )
        self.stdout.write("Before: " + json.dumps(before, sort_keys=True))
        self.stdout.write("After:  " + json.dumps(after, sort_keys=True))
