import io

from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill
from openpyxl.utils import get_column_letter

from ladder.models import Ladder, League, Result, Season


class SeasonExportData:
    def __init__(self, season: Season):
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


def _write_cell(ws, row, col, value, font=None, fill=None):
    cell = ws.cell(row=row, column=col, value=value)
    if font is not None:
        cell.font = font
    if fill is not None:
        cell.fill = fill
    return cell


def get_season_excel_filename(season: Season) -> str:
    return (
        f"ladder{season.start_date.strftime('%b')}-"
        f"{season.end_date.strftime('%b%Y')}Results.xlsx"
    )


def build_season_excel_workbook(season: Season) -> Workbook:
    export = SeasonExportData(season)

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
    _write_cell(ws, current_row, 2, 'ROUND', font=font_header)
    _write_cell(ws, current_row, 3, str(export.season.season_round), font=font_header)
    season_dates = (
        f"{export.season.start_date.strftime('%b')} - "
        f"{export.season.end_date.strftime('%d %B %Y')}"
    )
    _write_cell(ws, current_row, 6, season_dates, font=font_header)

    for ladder in export.ladders:
        # Division title row (1 blank separator row before each division)
        current_row += 2
        ws.row_dimensions[current_row].height = 22.5
        _write_cell(ws, current_row, 6, 'DIVISION', font=font_body)
        _write_cell(ws, current_row, 9, str(ladder.division), font=font_body)
        _write_cell(ws, current_row, 15, 'LAST ROUND', font=font_body)

        # Division table header row
        current_row += 1
        header_row = current_row
        ws.row_dimensions[header_row].height = 22.5
        _write_cell(ws, header_row, 2, 'NAME', font=font_body)

        leagues = list(ladder.league_set.all())
        num_players = len(leagues)

        for idx, league in enumerate(leagues, start=1):
            player_row = header_row + idx
            ws.row_dimensions[player_row].height = 22.5
            _write_cell(ws, player_row, 1, idx, font=font_body)
            if league.player.is_anonymized:
                first_name = league.player.anonymized_label or 'Former Member'
                last_name = ''
            else:
                first_name = league.player.first_name
                last_name = league.player.last_name
            _write_cell(ws, player_row, 2, first_name, font=font_body)
            _write_cell(ws, player_row, 3, last_name, font=font_body)
            _write_cell(ws, header_row, 3 + idx, idx, font=font_body)

        div_col = 4 + num_players
        pld_col = 5 + num_players
        won_col = 6 + num_players
        total_col = 7 + num_players
        stats_col = 8 + num_players

        _write_cell(ws, header_row, div_col, 'Div', font=font_body)
        _write_cell(ws, header_row, pld_col, 'PLD', font=font_body)
        _write_cell(ws, header_row, won_col, 'WON', font=font_body)
        _write_cell(ws, header_row, total_col, 'TOTAL', font=font_body)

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
                        _write_cell(ws, current_row, opp_col, None, fill=grey_box_fill)
                    else:
                        result = export.results_by_match.get(
                            (ladder.id, league.player_id, opponent.player_id)
                        )
                        if result is not None:
                            _write_cell(
                                ws,
                                current_row,
                                opp_col,
                                result.result,
                                font=font_body,
                            )

                score_range = f'D{current_row}:{last_opponent_col}{current_row}'
                _write_cell(ws, current_row, div_col, ladder.division, font=font_body)
                _write_cell(
                    ws,
                    current_row,
                    pld_col,
                    f'=COUNT({score_range})',
                    font=font_body,
                )
                _write_cell(
                    ws,
                    current_row,
                    won_col,
                    f'=COUNTIF({score_range},9)',
                    font=font_body,
                )
                _write_cell(
                    ws,
                    current_row,
                    total_col,
                    f'=SUM({score_range}) + {pld_col_letter}{current_row} + ({won_col_letter}{current_row}*2)',
                    font=font_body,
                )

            last_player_row = current_row
            grid_range = f'D{first_player_row}:{last_opponent_col}{last_player_row}'
            _write_cell(
                ws,
                first_player_row,
                stats_col,
                f'=COUNTIF({grid_range},9)',
                font=font_body,
            )
            _write_cell(
                ws,
                first_player_row + 1,
                stats_col,
                f'=COUNT({grid_range})',
                font=font_body,
            )

    return wb


def render_season_excel_bytes(season: Season) -> tuple[bytes, str]:
    wb = build_season_excel_workbook(season)
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue(), get_season_excel_filename(season)
