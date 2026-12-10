import datetime
import io
import os
import tempfile
from contextlib import redirect_stdout

from django.contrib.auth.models import User
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import TestCase
from openpyxl import load_workbook
from openpyxl.utils import get_column_letter

from ladder.models import Ladder, LadderSubscription, League, Player, Result, Season


class ExcelExportImportCommandsTest(TestCase):
    def _assert_font(self, cell, expected_size):
        self.assertEqual(cell.font.name, 'Times New Roman')
        self.assertEqual(cell.font.size, expected_size)
        self.assertTrue(cell.font.bold)

    def test_export_fixture_season_structure_styles_and_formulas(self):
        season = Season.objects.get(start_date__year=2014, season_round=1)
        ladders = list(
            Ladder.objects.filter(season=season)
            .order_by('division')
            .prefetch_related('league_set__player')
        )
        results_by_match = {
            (r.ladder_id, r.player_id, r.opponent_id): r.result
            for r in Result.objects.filter(ladder__season=season)
        }

        with tempfile.TemporaryDirectory() as tmpdir:
            stdout = io.StringIO()
            call_command(
                'excel_export',
                year='2014',
                round='1',
                dir=tmpdir,
                stdout=stdout,
            )

            expected_path = os.path.join(tmpdir, 'ladderJan-Apr2014Results.xlsx')
            self.assertTrue(os.path.exists(expected_path))
            self.assertIn(f'Export complete to file: {expected_path}', stdout.getvalue())

            wb = load_workbook(expected_path, data_only=False)
            self.assertEqual(wb.sheetnames, ['Sheet1'])
            ws = wb['Sheet1']

            # Column widths
            self.assertEqual(ws.column_dimensions['A'].width, 5)
            self.assertEqual(ws.column_dimensions['B'].width, 16)
            self.assertEqual(ws.column_dimensions['C'].width, 26)
            for col_idx in range(4, 26):
                self.assertEqual(ws.column_dimensions[get_column_letter(col_idx)].width, 6)

            # Season header row
            self.assertEqual(ws.row_dimensions[2].height, 30)
            self.assertEqual(ws['B2'].value, 'ROUND')
            self.assertEqual(ws['C2'].value, '1')
            self.assertEqual(ws['F2'].value, 'Jan - 30 April 2014')
            self._assert_font(ws['B2'], 20)
            self._assert_font(ws['C2'], 20)
            self._assert_font(ws['F2'], 20)

            current_row = 2
            for ladder in ladders:
                current_row += 2
                self.assertEqual(ws.row_dimensions[current_row].height, 22.5)
                self.assertEqual(ws.cell(row=current_row, column=6).value, 'DIVISION')
                self.assertEqual(ws.cell(row=current_row, column=9).value, str(ladder.division))
                self.assertEqual(ws.cell(row=current_row, column=15).value, 'LAST ROUND')
                self._assert_font(ws.cell(row=current_row, column=6), 14)
                self._assert_font(ws.cell(row=current_row, column=9), 14)
                self._assert_font(ws.cell(row=current_row, column=15), 14)

                current_row += 1
                header_row = current_row
                self.assertEqual(ws.row_dimensions[header_row].height, 22.5)
                self.assertEqual(ws.cell(row=header_row, column=2).value, 'NAME')
                self._assert_font(ws.cell(row=header_row, column=2), 14)

                leagues = list(ladder.league_set.all())
                num_players = len(leagues)
                for idx in range(1, num_players + 1):
                    col_header = ws.cell(row=header_row, column=3 + idx)
                    self.assertEqual(col_header.value, idx)
                    self._assert_font(col_header, 14)

                div_col = 4 + num_players
                pld_col = 5 + num_players
                won_col = 6 + num_players
                total_col = 7 + num_players
                stats_col = 8 + num_players

                self.assertEqual(ws.cell(row=header_row, column=div_col).value, 'Div')
                self.assertEqual(ws.cell(row=header_row, column=pld_col).value, 'PLD')
                self.assertEqual(ws.cell(row=header_row, column=won_col).value, 'WON')
                self.assertEqual(ws.cell(row=header_row, column=total_col).value, 'TOTAL')

                first_player_row = header_row + 1
                last_opp_letter = get_column_letter(3 + num_players)
                pld_letter = get_column_letter(pld_col)
                won_letter = get_column_letter(won_col)

                for p_idx, league in enumerate(leagues):
                    current_row += 1
                    self.assertEqual(ws.row_dimensions[current_row].height, 22.5)
                    self.assertEqual(ws.cell(row=current_row, column=1).value, p_idx + 1)
                    self.assertEqual(ws.cell(row=current_row, column=2).value, league.player.first_name)
                    self.assertEqual(ws.cell(row=current_row, column=3).value, league.player.last_name)
                    self._assert_font(ws.cell(row=current_row, column=1), 14)
                    self._assert_font(ws.cell(row=current_row, column=2), 14)
                    self._assert_font(ws.cell(row=current_row, column=3), 14)

                    for o_idx, opponent in enumerate(leagues):
                        cell = ws.cell(row=current_row, column=4 + o_idx)
                        if o_idx == p_idx:
                            self.assertIsNone(cell.value)
                            self.assertEqual(cell.fill.fill_type, 'solid')
                            self.assertEqual(cell.fill.start_color.rgb, '00969696')
                        else:
                            expected_score = results_by_match.get(
                                (ladder.id, league.player_id, opponent.player_id)
                            )
                            self.assertEqual(cell.value, expected_score)
                            if expected_score is not None:
                                self._assert_font(cell, 14)

                    score_range = f'D{current_row}:{last_opp_letter}{current_row}'
                    self.assertEqual(ws.cell(row=current_row, column=div_col).value, ladder.division)
                    self.assertEqual(ws.cell(row=current_row, column=pld_col).value, f'=COUNT({score_range})')
                    self.assertEqual(ws.cell(row=current_row, column=won_col).value, f'=COUNTIF({score_range},9)')
                    self.assertEqual(
                        ws.cell(row=current_row, column=total_col).value,
                        f'=SUM({score_range}) + {pld_letter}{current_row} + ({won_letter}{current_row}*2)',
                    )

                last_player_row = current_row
                grid_range = f'D{first_player_row}:{last_opp_letter}{last_player_row}'
                self.assertEqual(
                    ws.cell(row=first_player_row, column=stats_col).value,
                    f'=COUNTIF({grid_range},9)',
                )
                self.assertEqual(
                    ws.cell(row=first_player_row + 1, column=stats_col).value,
                    f'=COUNT({grid_range})',
                )

    def test_export_formula_coordinates_and_edge_cases(self):
        season = Season.objects.create(
            name='Edge Case 2026',
            start_date=datetime.date(2026, 5, 1),
            end_date=datetime.date(2026, 8, 31),
            season_round=2,
            is_draft=False,
        )
        div1 = Ladder.objects.create(season=season, division=1, ladder_type='First to 9')
        empty_div = Ladder.objects.create(season=season, division=2, ladder_type='First to 9')

        p1 = Player.objects.create(first_name='Alice', last_name='Able')
        p2 = Player.objects.create(first_name='Bob', last_name='Baker')
        p3 = Player.objects.create(first_name='Cara', last_name='Clark')
        League.objects.create(ladder=div1, player=p1, sort_order=10)
        League.objects.create(ladder=div1, player=p2, sort_order=20)
        League.objects.create(ladder=div1, player=p3, sort_order=30)

        match_date = datetime.date(2026, 6, 15)
        # Win (9-4) between p1 and p2; incomplete (5-5) between p1 and p3; p2 vs p3 unplayed
        Result.objects.create(ladder=div1, player=p1, opponent=p2, result=9, date_added=match_date)
        Result.objects.create(ladder=div1, player=p2, opponent=p1, result=4, date_added=match_date)
        Result.objects.create(
            ladder=div1,
            player=p1,
            opponent=p3,
            result=5,
            incomplete_reason=Result.IncompleteReason.TIME,
            date_added=match_date,
        )
        Result.objects.create(
            ladder=div1,
            player=p3,
            opponent=p1,
            result=5,
            incomplete_reason=Result.IncompleteReason.TIME,
            date_added=match_date,
        )

        with tempfile.TemporaryDirectory() as tmpdir:
            call_command('excel_export', year='2026', round='2', dir=tmpdir, stdout=io.StringIO())
            wb = load_workbook(os.path.join(tmpdir, 'ladderMay-Aug2026Results.xlsx'), data_only=False)
            ws = wb['Sheet1']

            self.assertEqual(ws['D6'].fill.fill_type, 'solid')
            self.assertEqual(ws['E6'].value, 9)
            self.assertEqual(ws['F6'].value, 5)
            self.assertEqual(ws['G6'].value, 1)
            self.assertEqual(ws['H6'].value, '=COUNT(D6:F6)')
            self.assertEqual(ws['I6'].value, '=COUNTIF(D6:F6,9)')
            self.assertEqual(ws['J6'].value, '=SUM(D6:F6) + H6 + (I6*2)')
            self.assertEqual(ws['K6'].value, '=COUNTIF(D6:F8,9)')
            self.assertEqual(ws['K7'].value, '=COUNT(D6:F8)')

            # Unplayed match between p2 (row 7) and p3 (col F) stays blank
            self.assertIsNone(ws['F7'].value)
            self.assertIsNone(ws['E8'].value)

            # Empty division 2 starts at row 10 with headers on row 11 and no inverted summary formulas
            self.assertEqual(ws['F10'].value, 'DIVISION')
            self.assertEqual(ws['I10'].value, str(empty_div.division))
            self.assertEqual(ws['B11'].value, 'NAME')
            self.assertEqual(ws['D11'].value, 'Div')
            self.assertEqual(ws['E11'].value, 'PLD')
            self.assertEqual(ws['F11'].value, 'WON')
            self.assertEqual(ws['G11'].value, 'TOTAL')
            self.assertIsNone(ws['H12'].value)
            self.assertIsNone(ws['H13'].value)

        # Wide division (25 players) crossing column Z into AA+
        wide_season = Season.objects.create(
            name='Wide 2026',
            start_date=datetime.date(2026, 9, 1),
            end_date=datetime.date(2026, 11, 30),
            season_round=3,
            is_draft=False,
        )
        wide_div = Ladder.objects.create(season=wide_season, division=1, ladder_type='First to 9')
        for idx in range(1, 26):
            player = Player.objects.create(first_name=f'Wide{idx}', last_name='Player')
            League.objects.create(ladder=wide_div, player=player, sort_order=idx * 10)

        with tempfile.TemporaryDirectory() as tmpdir:
            call_command('excel_export', year='2026', round='3', dir=tmpdir, stdout=io.StringIO())
            wb = load_workbook(os.path.join(tmpdir, 'ladderSep-Nov2026Results.xlsx'), data_only=False)
            ws = wb['Sheet1']

            self.assertEqual(ws['AB5'].value, 25)
            self.assertEqual(ws['AC5'].value, 'Div')
            self.assertEqual(ws['AD5'].value, 'PLD')
            self.assertEqual(ws['AE5'].value, 'WON')
            self.assertEqual(ws['AF5'].value, 'TOTAL')
            self.assertEqual(ws['AD6'].value, '=COUNT(D6:AB6)')
            self.assertEqual(ws['AE6'].value, '=COUNTIF(D6:AB6,9)')
            self.assertEqual(ws['AF6'].value, '=SUM(D6:AB6) + AD6 + (AE6*2)')
            self.assertEqual(ws['AG6'].value, '=COUNTIF(D6:AB30,9)')
            self.assertEqual(ws['AG7'].value, '=COUNT(D6:AB30)')
            for col_idx in range(26, 34):
                self.assertEqual(ws.column_dimensions[get_column_letter(col_idx)].width, 6)

    def test_export_import_roundtrip_with_test_fixtures(self):
        source_season = Season.objects.get(start_date__year=2014, season_round=1)
        source_ladders = list(
            Ladder.objects.filter(season=source_season)
            .order_by('division')
            .prefetch_related('league_set__player')
        )

        # Link one fixture player to a User while leaving remaining players unlinked (user=None)
        linked_player = source_ladders[0].league_set.first().player
        linked_user = User.objects.create_user(username='fixture_linked', email='linked@example.com')
        linked_player.user = linked_user
        linked_player.save()

        initial_player_count = Player.objects.count()
        target_season = Season.objects.create(
            name='Roundtrip 2027',
            start_date=datetime.date(2027, 1, 1),
            end_date=datetime.date(2027, 4, 30),
            season_round=1,
            is_draft=True,
        )

        with tempfile.TemporaryDirectory() as tmpdir:
            call_command('excel_export', year='2014', round='1', dir=tmpdir, stdout=io.StringIO())
            exported_file = os.path.join(tmpdir, 'ladderJan-Apr2014Results.xlsx')

            with redirect_stdout(io.StringIO()):
                call_command('excel_import', season=str(target_season.pk), file=exported_file)

        self.assertEqual(Player.objects.count(), initial_player_count)

        imported_ladders = list(
            Ladder.objects.filter(season=target_season)
            .order_by('division')
            .prefetch_related('league_set__player')
        )
        self.assertEqual(
            [l.division for l in imported_ladders],
            [l.division for l in source_ladders],
        )

        for src_ladder, dst_ladder in zip(source_ladders, imported_ladders):
            src_players = [lg.player_id for lg in src_ladder.league_set.all()]
            dst_leagues = list(dst_ladder.league_set.all())
            self.assertEqual([lg.player_id for lg in dst_leagues], src_players)
            self.assertEqual(
                [lg.sort_order for lg in dst_leagues],
                [idx * 10 for idx in range(1, len(src_players) + 1)],
            )

        subs = list(LadderSubscription.objects.filter(ladder__season=target_season))
        self.assertEqual(len(subs), 1)
        self.assertEqual(subs[0].user, linked_user)
        self.assertEqual(subs[0].ladder.division, source_ladders[0].division)

    def test_export_validation_errors(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            with self.assertRaisesMessage(CommandError, '--year option not set'):
                call_command('excel_export', round='1', dir=tmpdir)

            with self.assertRaisesMessage(CommandError, '--round option not set'):
                call_command('excel_export', year='2014', dir=tmpdir)

            missing_dir = os.path.join(tmpdir, 'does_not_exist')
            with self.assertRaisesMessage(CommandError, 'is not writeable'):
                call_command('excel_export', year='2014', round='1', dir=missing_dir)

            if os.geteuid() != 0:
                ro_dir = os.path.join(tmpdir, 'readonly')
                os.mkdir(ro_dir)
                os.chmod(ro_dir, 0o555)
                try:
                    with self.assertRaisesMessage(CommandError, 'is not writeable'):
                        call_command('excel_export', year='2014', round='1', dir=ro_dir)
                finally:
                    os.chmod(ro_dir, 0o755)

            with self.assertRaisesMessage(CommandError, 'Season not found'):
                call_command('excel_export', year='1999', round='99', dir=tmpdir)
