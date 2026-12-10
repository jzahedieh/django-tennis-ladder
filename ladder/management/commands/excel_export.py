import os

from django.core.management.base import BaseCommand, CommandError
from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill
from openpyxl.utils import get_column_letter

from ladder.models import Ladder, League, Result, Season


class Export:
    def __init__(self, year, season_round):
        season = Season.objects.get(start_date__year=year, season_round=season_round)
        ladders = (
            Ladder.objects.filter(season=season)
            .order_by('division')
            .prefetch_related('league_set__player')
        )
        results = Result.objects.filter(ladder__season=season)
        league = League.objects.filter(ladder__season=season)

        results_dict = {}
        results_by_match = {}
        for result in results:
            results_dict.setdefault(result.player_id, []).append(result)
            results_by_match[(result.ladder_id, result.player_id, result.opponent_id)] = result

        self.season = season
        self.ladders = ladders
        self.results = results_dict
        self.results_by_match = results_by_match
        self.league = league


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

    @staticmethod
    def _write_cell(ws, row, col, value, font=None, fill=None):
        cell = ws.cell(row=row, column=col, value=value)
        if font is not None:
            cell.font = font
        if fill is not None:
            cell.fill = fill
        return cell

    def handle(self, *args, **options):
        folder = options['dir']
        if not folder or not os.path.isdir(folder) or not os.access(folder, os.W_OK):
            raise CommandError(f'Directory ({folder}) is not writeable')

        if options['year'] is False or options['year'] is None:
            raise CommandError('--year option not set')

        if options['round'] is False or options['round'] is None:
            raise CommandError('--round option not set')

        try:
            export = Export(options['year'], options['round'])
        except Season.DoesNotExist as exc:
            raise CommandError(
                f"Season not found for year={options['year']}, round={options['round']}"
            ) from exc

        wb = Workbook()
        ws = wb.active
        ws.title = 'Sheet1'

        # Preserve legacy spreadsheet fonts (14pt body, 20pt header) and gray40 fill
        font_body = Font(name='Times New Roman', size=14, bold=True)
        font_header = Font(name='Times New Roman', size=20, bold=True)
        grey_box_fill = PatternFill(
            fill_type='solid',
            start_color='969696',
            end_color='969696',
        )

        # Preserve legacy column widths
        ws.column_dimensions['A'].width = 5
        ws.column_dimensions['B'].width = 16
        ws.column_dimensions['C'].width = 26
        for col_idx in range(4, 26):
            ws.column_dimensions[get_column_letter(col_idx)].width = 6

        # Season header row (Excel Row 2)
        current_row = 2
        ws.row_dimensions[current_row].height = 30
        self._write_cell(ws, current_row, 2, 'ROUND', font=font_header)
        self._write_cell(ws, current_row, 3, str(export.season.season_round), font=font_header)
        season_dates = (
            f"{export.season.start_date.strftime('%b')} - "
            f"{export.season.end_date.strftime('%d %B %Y')}"
        )
        self._write_cell(ws, current_row, 6, season_dates, font=font_header)

        for ladder in export.ladders:
            # Division title row (1 blank separator row before each division)
            current_row += 2
            ws.row_dimensions[current_row].height = 22.5
            self._write_cell(ws, current_row, 6, 'DIVISION', font=font_body)
            self._write_cell(ws, current_row, 9, str(ladder.division), font=font_body)
            self._write_cell(ws, current_row, 15, 'LAST ROUND', font=font_body)

            # Division table header row
            current_row += 1
            header_row = current_row
            ws.row_dimensions[header_row].height = 22.5
            self._write_cell(ws, header_row, 2, 'NAME', font=font_body)

            leagues = list(ladder.league_set.all())
            num_players = len(leagues)

            for idx, league in enumerate(leagues, start=1):
                player_row = header_row + idx
                ws.row_dimensions[player_row].height = 22.5
                self._write_cell(ws, player_row, 1, idx, font=font_body)
                self._write_cell(ws, player_row, 2, league.player.first_name, font=font_body)
                self._write_cell(ws, player_row, 3, league.player.last_name, font=font_body)
                self._write_cell(ws, header_row, 3 + idx, idx, font=font_body)

            div_col = 4 + num_players
            pld_col = 5 + num_players
            won_col = 6 + num_players
            total_col = 7 + num_players
            stats_col = 8 + num_players

            self._write_cell(ws, header_row, div_col, 'Div', font=font_body)
            self._write_cell(ws, header_row, pld_col, 'PLD', font=font_body)
            self._write_cell(ws, header_row, won_col, 'WON', font=font_body)
            self._write_cell(ws, header_row, total_col, 'TOTAL', font=font_body)

            if stats_col >= 26:
                for col_idx in range(26, stats_col + 1):
                    ws.column_dimensions[get_column_letter(col_idx)].width = 6

            if num_players > 0:
                first_player_row = header_row + 1
                last_opponent_col = get_column_letter(3 + num_players)
                pld_col_letter = get_column_letter(pld_col)
                won_col_letter = get_column_letter(won_col)

                for player_idx, league in enumerate(leagues):
                    current_row += 1
                    for opp_idx, opponent in enumerate(leagues):
                        opp_col = 4 + opp_idx
                        if opp_idx == player_idx:
                            self._write_cell(ws, current_row, opp_col, None, fill=grey_box_fill)
                        else:
                            result = export.results_by_match.get(
                                (ladder.id, league.player_id, opponent.player_id)
                            )
                            if result is not None:
                                self._write_cell(
                                    ws,
                                    current_row,
                                    opp_col,
                                    result.result,
                                    font=font_body,
                                )

                    score_range = f'D{current_row}:{last_opponent_col}{current_row}'
                    self._write_cell(ws, current_row, div_col, ladder.division, font=font_body)
                    self._write_cell(
                        ws,
                        current_row,
                        pld_col,
                        f'=COUNT({score_range})',
                        font=font_body,
                    )
                    self._write_cell(
                        ws,
                        current_row,
                        won_col,
                        f'=COUNTIF({score_range},9)',
                        font=font_body,
                    )
                    self._write_cell(
                        ws,
                        current_row,
                        total_col,
                        f'=SUM({score_range}) + {pld_col_letter}{current_row} + ({won_col_letter}{current_row}*2)',
                        font=font_body,
                    )

                last_player_row = current_row
                grid_range = f'D{first_player_row}:{last_opponent_col}{last_player_row}'
                self._write_cell(
                    ws,
                    first_player_row,
                    stats_col,
                    f'=COUNTIF({grid_range},9)',
                    font=font_body,
                )
                self._write_cell(
                    ws,
                    first_player_row + 1,
                    stats_col,
                    f'=COUNT({grid_range})',
                    font=font_body,
                )

        filename = (
            f"ladder{export.season.start_date.strftime('%b')}-"
            f"{export.season.end_date.strftime('%b%Y')}Results.xlsx"
        )
        filepath = os.path.join(folder, filename)
        wb.save(filepath)

        self.stdout.write(f'Export complete to file: {filepath}')
