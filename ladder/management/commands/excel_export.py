import os

from django.core.management.base import BaseCommand, CommandError

from ladder.models import Season
from ladder.services.excel_export import (
    SeasonExportData,
    build_season_excel_workbook,
    get_season_excel_filename,
)


class Export(SeasonExportData):
    def __init__(self, year, season_round):
        season = Season.objects.get(start_date__year=year, season_round=season_round)
        super().__init__(season)


class Command(BaseCommand):
    help = 'Exports XLSX, args: --year, --round and optional --dir (default command directory)'

    def add_arguments(self, parser):
        parser.add_argument(
            '--year',
            action='store',
            dest='year',
            default=False,
            help='Year of ladder',
        )
        parser.add_argument(
            '--round',
            action='store',
            dest='round',
            default=False,
            help='Round of ladder',
        )
        parser.add_argument(
            '--dir',
            action='store',
            dest='dir',
            default=os.path.dirname(os.path.realpath(__file__)),
            help='Directory for export',
        )

    def handle(self, *args, **options):
        folder = options['dir']
        if not folder or not os.path.isdir(folder) or not os.access(folder, os.W_OK):
            raise CommandError(f'Directory ({folder}) is not writeable')

        if options['year'] is False or options['year'] is None:
            raise CommandError('--year option not set')

        if options['round'] is False or options['round'] is None:
            raise CommandError('--round option not set')

        try:
            season = Season.objects.get(
                start_date__year=options['year'],
                season_round=options['round'],
            )
        except Season.DoesNotExist as exc:
            raise CommandError(
                f"Season not found for year={options['year']}, round={options['round']}"
            ) from exc

        wb = build_season_excel_workbook(season)
        filename = get_season_excel_filename(season)
        filepath = os.path.join(folder, filename)
        wb.save(filepath)

        self.stdout.write(f'Export complete to file: {filepath}')
