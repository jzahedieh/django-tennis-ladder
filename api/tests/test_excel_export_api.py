import datetime
import io

from django.conf import settings
from django.contrib.auth.models import Group, User
from django.test import TestCase
from openpyxl import load_workbook

from api.auth import create_access_token
from competitions.permissions import (
    BROOKSIDE_ORGANISER_GROUP,
    CHAMPIONSHIP_ORGANISER_GROUP,
)
from ladder.models import Ladder, League, Player, Result, Season


class LadderExcelExportApiTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.player_user = User.objects.create_user(
            username="ladder_player@example.com",
            email="ladder_player@example.com",
            password="Password123!",
        )
        cls.staff_user = User.objects.create_user(
            username="ladder_staff@example.com",
            email="ladder_staff@example.com",
            password="Password123!",
            is_staff=True,
        )
        cls.super_user = User.objects.create_superuser(
            username="ladder_super@example.com",
            email="ladder_super@example.com",
            password="Password123!",
        )
        brookside_grp, _ = Group.objects.get_or_create(name=BROOKSIDE_ORGANISER_GROUP)
        champ_grp, _ = Group.objects.get_or_create(name=CHAMPIONSHIP_ORGANISER_GROUP)

        cls.brookside_org = User.objects.create_user(
            username="b_org@example.com",
            email="b_org@example.com",
            password="Password123!",
        )
        cls.brookside_org.groups.add(brookside_grp)

        cls.champ_org = User.objects.create_user(
            username="c_org@example.com",
            email="c_org@example.com",
            password="Password123!",
        )
        cls.champ_org.groups.add(champ_grp)

        cls.season = Season.objects.create(
            name="Export API Test 2026",
            start_date=datetime.date(2026, 5, 1),
            end_date=datetime.date(2026, 8, 31),
            season_round=2,
            is_draft=False,
        )
        cls.draft_season = Season.objects.create(
            name="Export Draft 2026",
            start_date=datetime.date(2026, 9, 1),
            end_date=datetime.date(2026, 11, 30),
            season_round=3,
            is_draft=True,
        )
        div = Ladder.objects.create(
            season=cls.season, division=1, ladder_type="First to 9"
        )
        p1 = Player.objects.create(first_name="Alice", last_name="Able")
        p2 = Player.objects.create(first_name="Bob", last_name="Baker")
        League.objects.create(ladder=div, player=p1, sort_order=10)
        League.objects.create(ladder=div, player=p2, sort_order=20)
        Result.objects.create(
            ladder=div,
            player=p1,
            opponent=p2,
            result=9,
            date_added=datetime.date(2026, 6, 1),
        )
        Result.objects.create(
            ladder=div,
            player=p2,
            opponent=p1,
            result=5,
            date_added=datetime.date(2026, 6, 1),
        )

    def _auth(self, user):
        token, _ = create_access_token(user)
        return {"HTTP_AUTHORIZATION": f"Bearer {token}"}

    def test_cors_defaults_include_apex_www_and_expose_content_disposition(self):
        self.assertIn("https://highgate-ladder.co.uk", settings.CORS_ALLOWED_ORIGINS)
        self.assertIn("https://www.highgate-ladder.co.uk", settings.CORS_ALLOWED_ORIGINS)
        self.assertIn("https://beta.highgate-ladder.co.uk", settings.CORS_ALLOWED_ORIGINS)
        self.assertIn("Content-Disposition", settings.CORS_EXPOSE_HEADERS)

    def test_export_permissions_and_draft_guard(self):
        pub_url = "/v1/ladder/seasons/2026/round/2/export/"
        draft_url = "/v1/ladder/seasons/2026/round/3/export/"

        self.assertEqual(self.client.get(pub_url).status_code, 401)
        self.assertEqual(
            self.client.get(pub_url, **self._auth(self.player_user)).status_code, 403
        )

        for allowed in (
            self.staff_user,
            self.super_user,
            self.brookside_org,
            self.champ_org,
        ):
            resp = self.client.get(pub_url, **self._auth(allowed))
            self.assertEqual(resp.status_code, 200)
            self.assertEqual(
                resp["Content-Type"],
                "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            )
            self.assertEqual(
                resp["Content-Disposition"],
                'attachment; filename="ladderMay-Aug2026Results.xlsx"',
            )
            wb = load_workbook(io.BytesIO(resp.content), data_only=False)
            self.assertEqual(wb.sheetnames, ["Sheet1"])
            ws = wb["Sheet1"]
            self.assertEqual(ws["B2"].value, "ROUND")
            self.assertEqual(ws["C2"].value, "2")
            self.assertEqual(ws["B6"].value, "Alice")
            self.assertEqual(ws["C6"].value, "Able")
            self.assertEqual(ws["E6"].value, 9)
            self.assertEqual(ws["G6"].value, "=COUNT(D6:E6)")
            self.assertEqual(ws["H6"].value, "=COUNTIF(D6:E6,9)")
            self.assertEqual(ws["I6"].value, "=SUM(D6:E6) + G6 + (H6*2)")

        # Draft seasons visible only to staff / superusers
        self.assertEqual(
            self.client.get(draft_url, **self._auth(self.brookside_org)).status_code,
            404,
        )
        self.assertEqual(
            self.client.get(draft_url, **self._auth(self.champ_org)).status_code,
            404,
        )
        self.assertEqual(
            self.client.get(draft_url, **self._auth(self.staff_user)).status_code,
            200,
        )
        self.assertEqual(
            self.client.get(draft_url, **self._auth(self.super_user)).status_code,
            200,
        )
