import datetime
import json
from pathlib import Path
import tempfile

from django.contrib.auth.models import User
from django.test import TestCase, override_settings
import openpyxl

from api.auth import create_access_token
from ladder.models import Ladder, LadderSubscription, League, Player, Result, Season
from ladder.services.season_import import (
    DEFAULT_2003_R3_PLAYER_OVERRIDES,
    parse_historical_ladder_workbook,
)


class SeasonImportEndpointAndServiceTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        Result.objects.all().delete()
        League.objects.all().delete()
        LadderSubscription.objects.all().delete()
        Ladder.objects.all().delete()
        Season.objects.all().delete()
        Player.objects.all().delete()

        cls.regular_user = User.objects.create_user(
            username="regular@example.com",
            email="regular@example.com",
            password="Password123!",
        )
        cls.staff_user = User.objects.create_user(
            username="staff@example.com",
            email="staff@example.com",
            password="Password123!",
            is_staff=True,
        )
        cls.existing_ws_player = Player.objects.create(
            first_name="Max ",
            last_name="CAIRNS",
            user=cls.regular_user,
        )
        cls.existing_variant_player = Player.objects.create(
            first_name="Matthew",
            last_name="NIMMO",
        )

    def _sample_payload(self) -> dict:
        return {
            "name": "Round 3 2003",
            "start_date": "2003-09-01",
            "end_date": "2003-12-31",
            "season_round": 3,
            "is_draft": False,
            "ladder_type": "First to 9",
            "divisions": [
                {
                    "division": 1,
                    "ladder_type": "First to 9",
                    "players": [
                        {"position": 1, "first_name": "Max", "last_name": "CAIRNS"},
                        {
                            "position": 2,
                            "first_name": "Mathew",
                            "last_name": "NIMMO",
                            "match_first_name": "Matthew",
                            "match_last_name": "NIMMO",
                        },
                        {"position": 3, "first_name": "Pete", "last_name": "LEWIS"},
                    ],
                    "results": [
                        {"player_position": 1, "opponent_position": 2, "score": 9},
                        {"player_position": 2, "opponent_position": 1, "score": 5},
                        {"player_position": 1, "opponent_position": 3, "score": 9},
                        {"player_position": 3, "opponent_position": 1, "score": 2},
                    ],
                }
            ],
        }

    @override_settings(COMPETITIONS_IMPORT_API_KEY="secret-import-key")
    def test_endpoint_authentication(self):
        payload = self._sample_payload()
        url = "/v1/ladder/admin/import-season/?dry_run=true"

        unauth_resp = self.client.post(
            url, data=json.dumps(payload), content_type="application/json"
        )
        self.assertEqual(unauth_resp.status_code, 401)

        user_token, _ = create_access_token(self.regular_user)
        non_staff_resp = self.client.post(
            url,
            data=json.dumps(payload),
            content_type="application/json",
            HTTP_AUTHORIZATION=f"Bearer {user_token}",
        )
        self.assertEqual(non_staff_resp.status_code, 401)

        wrong_key_resp = self.client.post(
            url,
            data=json.dumps(payload),
            content_type="application/json",
            HTTP_X_API_KEY="wrong-key",
        )
        self.assertEqual(wrong_key_resp.status_code, 401)

        api_key_resp = self.client.post(
            url,
            data=json.dumps(payload),
            content_type="application/json",
            HTTP_X_API_KEY="secret-import-key",
        )
        self.assertEqual(api_key_resp.status_code, 200)

        staff_token, _ = create_access_token(self.staff_user)
        staff_resp = self.client.post(
            url,
            data=json.dumps(payload),
            content_type="application/json",
            HTTP_AUTHORIZATION=f"Bearer {staff_token}",
        )
        self.assertEqual(staff_resp.status_code, 200)

    @override_settings(COMPETITIONS_IMPORT_API_KEY="secret-import-key")
    def test_dry_run_rolls_back_all_changes(self):
        payload = self._sample_payload()
        resp = self.client.post(
            "/v1/ladder/admin/import-season/?dry_run=true",
            data=json.dumps(payload),
            content_type="application/json",
            HTTP_X_API_KEY="secret-import-key",
        )
        self.assertEqual(resp.status_code, 200)
        data = resp.json()
        self.assertTrue(data["dry_run"])
        self.assertIsNone(data["season_id"])
        self.assertTrue(data["season_created"])
        self.assertEqual(data["created_players"], ["Pete LEWIS"])
        self.assertEqual(
            data["matched_via_override"],
            [f"Mathew NIMMO -> Matthew NIMMO (id={self.existing_variant_player.id})"],
        )
        self.assertEqual(data["stats"]["ladders_created"], 1)
        self.assertEqual(data["stats"]["leagues_created"], 3)
        self.assertEqual(data["stats"]["results_created"], 4)

        self.assertEqual(Season.objects.count(), 0)
        self.assertEqual(Ladder.objects.count(), 0)
        self.assertEqual(League.objects.count(), 0)
        self.assertEqual(Result.objects.count(), 0)
        self.assertEqual(Player.objects.count(), 2)

    @override_settings(COMPETITIONS_IMPORT_API_KEY="secret-import-key")
    def test_live_import_matching_and_idempotency(self):
        payload = self._sample_payload()
        url = "/v1/ladder/admin/import-season/"

        first_resp = self.client.post(
            url,
            data=json.dumps(payload),
            content_type="application/json",
            HTTP_X_API_KEY="secret-import-key",
        )
        self.assertEqual(first_resp.status_code, 200)
        first = first_resp.json()
        self.assertFalse(first["dry_run"])
        self.assertIsNotNone(first["season_id"])
        self.assertTrue(first["season_created"])
        self.assertEqual(first["stats"]["ladders_created"], 1)
        self.assertEqual(first["stats"]["players_matched"], 2)
        self.assertEqual(first["stats"]["players_created"], 1)
        self.assertEqual(first["stats"]["leagues_created"], 3)
        self.assertEqual(first["stats"]["results_created"], 4)

        season = Season.objects.get(pk=first["season_id"])
        self.assertEqual(season.name, "Round 3 2003")
        self.assertEqual(season.start_date, datetime.date(2003, 9, 1))
        self.assertEqual(season.end_date, datetime.date(2003, 12, 31))
        self.assertEqual(season.season_round, 3)
        self.assertFalse(season.is_draft)

        ladder = Ladder.objects.get(season=season, division=1)
        self.assertEqual(ladder.ladder_type, "First to 9")

        pete = Player.objects.get(first_name="Pete", last_name="LEWIS")
        self.assertEqual(pete.slug, "pete-l")
        self.assertEqual(Player.objects.count(), 3)

        leagues = list(League.objects.filter(ladder=ladder).order_by("sort_order"))
        self.assertEqual(
            [(lg.player_id, lg.sort_order) for lg in leagues],
            [
                (self.existing_ws_player.id, 10),
                (self.existing_variant_player.id, 20),
                (pete.id, 30),
            ],
        )

        self.assertEqual(Result.objects.filter(ladder=ladder).count(), 4)
        self.assertTrue(
            all(
                r.date_added == datetime.date(2003, 12, 31)
                for r in Result.objects.filter(ladder=ladder)
            )
        )
        self.assertEqual(LadderSubscription.objects.count(), 0)

        # Second identical import must be completely idempotent
        second_resp = self.client.post(
            url,
            data=json.dumps(payload),
            content_type="application/json",
            HTTP_X_API_KEY="secret-import-key",
        )
        self.assertEqual(second_resp.status_code, 200)
        second = second_resp.json()
        self.assertFalse(second["season_created"])
        self.assertEqual(second["season_id"], season.id)
        self.assertEqual(second["created_players"], [])
        self.assertEqual(second["stats"]["ladders_created"], 0)
        self.assertEqual(second["stats"]["ladders_existing"], 1)
        self.assertEqual(second["stats"]["players_created"], 0)
        self.assertEqual(second["stats"]["players_matched"], 3)
        self.assertEqual(second["stats"]["leagues_created"], 0)
        self.assertEqual(second["stats"]["leagues_unchanged"], 3)
        self.assertEqual(second["stats"]["results_created"], 0)
        self.assertEqual(second["stats"]["results_unchanged"], 4)
        self.assertEqual(Player.objects.count(), 3)
        self.assertEqual(Result.objects.count(), 4)


class HistoricalWorkbookParserTests(TestCase):
    def test_parser_handles_row_typo_empty_row_non_numeric_one_sided_and_overrides(self):
        wb = openpyxl.Workbook()
        ws = wb.active
        ws.title = "LAD98_2"

        ws.append([None, "ROUND", 3, None, None, "AUG - 30 NOV 2003"])
        ws.append([None, None, None, None, None, None, None, "DIVISION", None, None, 3])
        ws.append([None, "NAME", None, 1, 2, 3, 4, "DIV", "PLD", "WON", "F", "A", "TOTAL"])
        # Row 1: Mathew NIMMO (override -> Matthew NIMMO), one-sided 5 against pos 2 (expects opp 9)
        ws.append([1, "Mathew", "NIMMO", " ", 5, None, None])
        # Row 2: Chris EVANS, non-numeric 'Leaving Club', missing reciprocal vs pos 1, one-sided 9 vs pos 3 (expects opp 0)
        ws.append([2, "Chris", "EVANS", None, "Leaving Club", 9, None])
        # Row 3: Duplicate row number 2 instead of 3 (like Nick HOARE)
        ws.append([2, "Nick", "HOARE", None, None, " ", None])
        # Row 4: Blank row with number 4 -> skipped
        ws.append([4, None, None])

        with tempfile.TemporaryDirectory() as tmp_dir:
            xlsx_path = Path(tmp_dir) / "test.xlsx"
            wb.save(xlsx_path)

            parsed, notes = parse_historical_ladder_workbook(
                xlsx_path,
                name="Round 3 2003",
                start_date=datetime.date(2003, 9, 1),
                end_date=datetime.date(2003, 12, 31),
                season_round=3,
                player_overrides=DEFAULT_2003_R3_PLAYER_OVERRIDES,
            )

        self.assertEqual(len(parsed.divisions), 1)
        div3 = parsed.divisions[0]
        self.assertEqual(div3.division, 3)
        self.assertEqual(len(div3.players), 3)
        self.assertEqual(
            [(p.position, p.first_name, p.last_name, p.match_first_name, p.match_last_name) for p in div3.players],
            [
                (1, "Mathew", "NIMMO", "Matthew", "NIMMO"),
                (2, "Chris", "EVANS", None, None),
                (3, "Nick", "HOARE", None, None),
            ],
        )

        scores = {(r.player_position, r.opponent_position): r.score for r in div3.results}
        self.assertEqual(
            scores,
            {
                (1, 2): 5,
                (2, 1): 9,  # inferred from 5 -> 9
                (2, 3): 9,
                (3, 2): 0,  # inferred from 9 -> 0
            },
        )
        self.assertTrue(any("corrected row number 2 -> 3" in n for n in notes))
        self.assertTrue(any("skipped empty row" in n for n in notes))
        self.assertTrue(any("ignored non-numeric cell" in n for n in notes))
