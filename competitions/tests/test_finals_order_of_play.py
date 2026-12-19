import datetime
import io
import json

from django.contrib.auth.models import Group, User
from django.core.management import call_command
from django.test import TestCase, override_settings
from PIL import Image

from api.auth import create_access_token
from competitions.importers.schemas import CanonicalEditionMeta
from competitions.models import (
    Competition,
    CompetitionEdition,
    Competitor,
    Draw,
    DrawEntrant,
    DrawEntrantMember,
    EditionRating,
    HandicapRuleSet,
    Round,
    TournamentMatch,
)
from competitions.permissions import (
    BROOKSIDE_ORGANISER_GROUP,
    CHAMPIONSHIP_ORGANISER_GROUP,
)
from competitions.services.draw_builder import generate_knockout_bracket
from competitions.services.plate_builder import generate_plate_draw


def _auth_headers(user: User) -> dict:
    token, _ = create_access_token(user)
    return {"HTTP_AUTHORIZATION": f"Bearer {token}"}


class FinalsOrderOfPlayTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        call_command("seed_brookside_rulesets")
        cls.ruleset = HandicapRuleSet.objects.get(year=2026)

        brookside_grp, _ = Group.objects.get_or_create(name=BROOKSIDE_ORGANISER_GROUP)
        champs_grp, _ = Group.objects.get_or_create(name=CHAMPIONSHIP_ORGANISER_GROUP)

        cls.brookside_org = User.objects.create_user(
            username="finals_brookside_org",
            email="finals_brookside_org@example.com",
            password="Password123!",
        )
        cls.brookside_org.groups.add(brookside_grp)

        cls.champs_org = User.objects.create_user(
            username="finals_champs_org",
            email="finals_champs_org@example.com",
            password="Password123!",
        )
        cls.champs_org.groups.add(champs_grp)

        cls.member = User.objects.create_user(
            username="finals_member",
            email="finals_member@example.com",
            password="Password123!",
        )
        cls.staff = User.objects.create_user(
            username="finals_staff",
            email="finals_staff@example.com",
            password="Password123!",
            is_staff=True,
        )

        cls.comp = Competition.objects.create(
            name="Brookside Handicap",
            slug="brookside",
            competition_type=Competition.CompetitionType.HANDICAP,
        )
        cls.edition = CompetitionEdition.objects.create(
            competition=cls.comp,
            year=2026,
            slug="2026",
            name="Brookside 2026",
            start_date=datetime.date(2026, 4, 26),
            end_date=datetime.date(2026, 5, 17),
            status=CompetitionEdition.Status.ACTIVE,
            is_public=True,
            handicap_ruleset=cls.ruleset,
        )
        cls.draft_edition = CompetitionEdition.objects.create(
            competition=cls.comp,
            year=2027,
            slug="2027",
            name="Brookside 2027 Draft",
            start_date=datetime.date(2027, 4, 25),
            end_date=datetime.date(2027, 5, 16),
            status=CompetitionEdition.Status.UPCOMING,
            is_public=False,
            handicap_ruleset=cls.ruleset,
        )

        cls.alice = Competitor.objects.create(first_name="Alice", last_name="Henderson", gender="women")
        cls.ayrton = Competitor.objects.create(first_name="Ayrton", last_name="de Beauffort", gender="men")
        cls.bob = Competitor.objects.create(first_name="Bob", last_name="Vince-Brown", gender="men")
        cls.clara = Competitor.objects.create(first_name="Clara", last_name="Secretname", gender="women")
        cls.anon = Competitor.objects.create(
            first_name="Hidden",
            last_name="Formerperson",
            gender="men",
            is_anonymized=True,
            anonymized_label="Former Member",
        )
        cls.eric = Competitor.objects.create(first_name="Eric", last_name="Longsurname", gender="men")

        for comp_obj, cat, grade in [
            (cls.ayrton, EditionRating.Category.MEN, "B"),
            (cls.bob, EditionRating.Category.MEN, "E"),
            (cls.anon, EditionRating.Category.MEN, "D"),
            (cls.eric, EditionRating.Category.MEN, "F"),
            (cls.alice, EditionRating.Category.WOMEN, "C"),
            (cls.clara, EditionRating.Category.WOMEN, "D"),
        ]:
            EditionRating.objects.create(
                edition=cls.edition, category=cat, competitor=comp_obj, grade=grade
            )

        # Men's Singles (Main + Final played/pending)
        cls.ms_draw = Draw.objects.create(
            edition=cls.edition,
            name="Men's Singles",
            slug="mens-singles",
            gender_category=Draw.GenderCategory.MEN,
            is_doubles=False,
            draw_size=4,
        )
        cls.ms_e1 = cls._add_single_entrant(cls.ms_draw, cls.ayrton, "B")
        cls.ms_e2 = cls._add_single_entrant(cls.ms_draw, cls.bob, "E")
        cls.ms_e3 = cls._add_single_entrant(cls.ms_draw, cls.anon, "D")
        cls.ms_e4 = cls._add_single_entrant(cls.ms_draw, cls.eric, "F")
        cls.ms_sf_rnd = Round.objects.create(
            draw=cls.ms_draw, round_number=1, name="Semi-Finals"
        )
        cls.ms_f_rnd = Round.objects.create(
            draw=cls.ms_draw,
            round_number=2,
            name="Final",
            deadline_date=datetime.date(2026, 5, 17),
        )
        cls.ms_sf1 = TournamentMatch.objects.create(
            draw=cls.ms_draw,
            round=cls.ms_sf_rnd,
            position_in_round=1,
            source_key="r1-m1",
            entrant_a=cls.ms_e1,
            entrant_b=cls.ms_e2,
            winner=cls.ms_e1,
            outcome_type=TournamentMatch.OutcomeType.COMPLETED,
            raw_score="6-4 6-3",
        )
        cls.ms_sf2 = TournamentMatch.objects.create(
            draw=cls.ms_draw,
            round=cls.ms_sf_rnd,
            position_in_round=2,
            source_key="r1-m2",
            entrant_a=cls.ms_e3,
            entrant_b=cls.ms_e4,
            outcome_type=TournamentMatch.OutcomeType.UNPLAYED,
        )
        cls.ms_final = TournamentMatch.objects.create(
            draw=cls.ms_draw,
            round=cls.ms_f_rnd,
            position_in_round=1,
            source_key="r2-m1",
            entrant_a=cls.ms_e1,
            entrant_b=None,
            source_match_a=cls.ms_sf1,
            source_match_b=cls.ms_sf2,
            outcome_type=TournamentMatch.OutcomeType.UNPLAYED,
        )

        # Mixed Doubles (very long names for PNG wrapping check)
        cls.mx_draw = Draw.objects.create(
            edition=cls.edition,
            name="Mixed Doubles",
            slug="mixed-doubles",
            gender_category=Draw.GenderCategory.MIXED,
            is_doubles=True,
            draw_size=2,
        )
        cls.mx_e1 = cls._add_pair_entrant(cls.mx_draw, cls.alice, cls.ayrton, "C")
        cls.mx_e2 = cls._add_pair_entrant(cls.mx_draw, cls.clara, cls.bob, "D")
        cls.mx_f_rnd = Round.objects.create(
            draw=cls.mx_draw, round_number=1, name="Final"
        )
        cls.mx_final = TournamentMatch.objects.create(
            draw=cls.mx_draw,
            round=cls.mx_f_rnd,
            position_in_round=1,
            source_key="r1-m1",
            entrant_a=cls.mx_e1,
            entrant_b=cls.mx_e2,
            winner=cls.mx_e1,
            outcome_type=TournamentMatch.OutcomeType.COMPLETED,
            sets_json=[{"a": 6, "b": 4, "tb": None}, {"a": 7, "b": 6, "tb": 5}],
            raw_score="6-4 7-6(5)",
        )

        # Plate draw (final match unplayed)
        cls.plate_draw = Draw.objects.create(
            edition=cls.edition,
            name="Men's Singles Plate",
            slug="mens-singles-plate",
            gender_category=Draw.GenderCategory.MEN,
            is_doubles=False,
            is_plate=True,
            parent_draw=cls.ms_draw,
            draw_size=2,
        )
        cls.pl_e1 = cls._add_single_entrant(cls.plate_draw, cls.bob, "E")
        cls.pl_e2 = cls._add_single_entrant(cls.plate_draw, cls.eric, "F")
        cls.pl_f_rnd = Round.objects.create(
            draw=cls.plate_draw, round_number=1, name="Final"
        )
        cls.pl_final = TournamentMatch.objects.create(
            draw=cls.plate_draw,
            round=cls.pl_f_rnd,
            position_in_round=1,
            source_key="r1-m1",
            entrant_a=cls.pl_e1,
            entrant_b=cls.pl_e2,
            outcome_type=TournamentMatch.OutcomeType.UNPLAYED,
        )

        # Draft draw final for isolation/cross-edition tests
        cls.draft_draw = Draw.objects.create(
            edition=cls.draft_edition,
            name="Draft Singles",
            slug="draft-singles",
            gender_category=Draw.GenderCategory.MEN,
            is_doubles=False,
        )
        cls.draft_rnd = Round.objects.create(
            draw=cls.draft_draw, round_number=1, name="Final"
        )
        cls.draft_final = TournamentMatch.objects.create(
            draw=cls.draft_draw,
            round=cls.draft_rnd,
            position_in_round=1,
            source_key="r1-m1",
            outcome_type=TournamentMatch.OutcomeType.UNPLAYED,
        )

    @staticmethod
    def _add_single_entrant(draw: Draw, comp: Competitor, grade: str) -> DrawEntrant:
        ent = DrawEntrant.objects.create(
            draw=draw, raw_label=comp.full_display_name, effective_grade=grade
        )
        DrawEntrantMember.objects.create(
            entrant=ent, competitor=comp, slot=1, raw_name=comp.full_display_name
        )
        return ent

    @staticmethod
    def _add_pair_entrant(
        draw: Draw, c1: Competitor, c2: Competitor, grade: str
    ) -> DrawEntrant:
        ent = DrawEntrant.objects.create(
            draw=draw,
            raw_label=f"{c1.full_display_name} & {c2.full_display_name}",
            effective_grade=grade,
        )
        DrawEntrantMember.objects.create(
            entrant=ent, competitor=c1, slot=1, raw_name=c1.full_display_name
        )
        DrawEntrantMember.objects.create(
            entrant=ent, competitor=c2, slot=2, raw_name=c2.full_display_name
        )
        ent.recompute_pair_key(save=True)
        return ent

    def test_legacy_import_maps_finals_date_to_end_date(self):
        meta = CanonicalEditionMeta.model_validate(
            {
                "year": 2024,
                "name": "Legacy 2024",
                "finals_date": "2024-05-19",
            }
        )
        self.assertEqual(meta.end_date, datetime.date(2024, 5, 19))

        meta_with_both = CanonicalEditionMeta.model_validate(
            {
                "year": 2024,
                "end_date": "2024-05-20",
                "finals_date": "2024-05-19",
            }
        )
        self.assertEqual(meta_with_both.end_date, datetime.date(2024, 5, 20))

    def test_bracket_and_plate_default_to_end_date_and_preserve_schedule(self):
        ed = CompetitionEdition.objects.create(
            competition=self.comp,
            year=2031,
            slug="2031",
            name="Brookside 2031",
            end_date=datetime.date(2031, 5, 25),
            status=CompetitionEdition.Status.UPCOMING,
            is_public=False,
            handicap_ruleset=self.ruleset,
        )
        d = Draw.objects.create(
            edition=ed,
            name="Men's Singles",
            slug="mens-singles",
            gender_category=Draw.GenderCategory.MEN,
            is_doubles=False,
        )
        for c in (self.ayrton, self.bob, self.eric):
            self._add_single_entrant(d, c, "D")
        generate_knockout_bracket(d, seed=1)
        final_rnd = d.rounds.get(name="Final")
        self.assertEqual(final_rnd.deadline_date, datetime.date(2031, 5, 25))
        final_m = d.matches.get(round=final_rnd)
        final_m.scheduled_court = "Show Court"
        final_m.scheduled_start_time = datetime.time(14, 30)
        final_m.schedule_slot_order = 2
        final_m.schedule_note = "Umpired"
        final_m.save()

        # Regenerate unplayed bracket with force_reset=True -> schedule survives
        generate_knockout_bracket(d, seed=2, force_reset=True)
        rebuilt_final = d.matches.get(round__name="Final")
        self.assertEqual(rebuilt_final.scheduled_court, "Show Court")
        self.assertEqual(rebuilt_final.scheduled_start_time, datetime.time(14, 30))
        self.assertEqual(rebuilt_final.schedule_slot_order, 2)
        self.assertEqual(rebuilt_final.schedule_note, "Umpired")

        # Also verify Plate draw Final defaults to end_date
        for m in d.matches.filter(round__round_number=1, winner__isnull=True):
            m.winner = m.entrant_a
            m.outcome_type = TournamentMatch.OutcomeType.COMPLETED
            m.raw_score = "6-2 6-2"
            m.save()
        # Add another entrant draw to allow plate generation with >=2 confirmed/conditional
        d2 = Draw.objects.create(
            edition=ed,
            name="Women's Singles",
            slug="womens-singles",
            gender_category=Draw.GenderCategory.WOMEN,
            is_doubles=False,
        )
        c3 = Competitor.objects.create(first_name="Fay", last_name="One", gender="women")
        c4 = Competitor.objects.create(first_name="Gina", last_name="Two", gender="women")
        for c in (self.alice, self.clara, c3, c4):
            self._add_single_entrant(d2, c, "D")
        generate_knockout_bracket(d2, seed=1)
        generate_plate_draw(d2, seed=1)
        plate = Draw.objects.get(edition=ed, is_plate=True, parent_draw=d2)
        self.assertEqual(
            plate.rounds.get(name="Final").deadline_date,
            datetime.date(2031, 5, 25),
        )

    def test_organiser_permissions_validation_and_sorting(self):
        url = "/v1/competitions/organiser/competitions/brookside/2026/finals/"

        # Unauth -> 401
        self.assertEqual(self.client.get(url).status_code, 401)
        # Regular member -> 403
        self.assertEqual(
            self.client.get(url, **_auth_headers(self.member)).status_code, 403
        )
        # Championship organiser -> 403 on Brookside
        self.assertEqual(
            self.client.get(url, **_auth_headers(self.champs_org)).status_code, 403
        )

        # Brookside organiser -> 200
        get_resp = self.client.get(url, **_auth_headers(self.brookside_org))
        self.assertEqual(get_resp.status_code, 200)
        self.assertEqual(get_resp.json()["total_finals_count"], 3)

        # Cross-edition match_id -> 400
        bad_match = self.client.put(
            url,
            data=json.dumps({"slots": [{"match_id": self.draft_final.id, "scheduled_court": "Court 1"}]}),
            content_type="application/json",
            **_auth_headers(self.brookside_org),
        )
        self.assertEqual(bad_match.status_code, 400)

        # Malformed start time -> 400
        bad_time = self.client.put(
            url,
            data=json.dumps({"slots": [{"match_id": self.ms_final.id, "scheduled_start_time": "25:99"}]}),
            content_type="application/json",
            **_auth_headers(self.brookside_org),
        )
        self.assertEqual(bad_time.status_code, 400)

        # Save valid schedule with explicit slot order putting a "Followed by" slot between timed slots
        put_resp = self.client.put(
            url,
            data=json.dumps(
                {
                    "finals_day_notes": "Bar & BBQ from 12:30",
                    "slots": [
                        {
                            "match_id": self.mx_final.id,
                            "scheduled_court": "Court 10",
                            "scheduled_start_time": "14:00",
                            "schedule_slot_order": 3,
                            "schedule_note": "Trophy presentation after",
                        },
                        {
                            "match_id": self.ms_final.id,
                            "scheduled_court": "Court 2",
                            "scheduled_start_time": "13:00",
                            "schedule_slot_order": 1,
                            "schedule_note": "Umpired",
                        },
                        {
                            "match_id": self.pl_final.id,
                            "scheduled_court": "Court 2",
                            "scheduled_start_time": None,
                            "schedule_slot_order": 2,
                            "schedule_note": "Followed by",
                        },
                    ],
                }
            ),
            content_type="application/json",
            **_auth_headers(self.brookside_org),
        )
        self.assertEqual(put_resp.status_code, 200)
        saved = put_resp.json()
        self.assertEqual(saved["scheduled_count"], 3)
        self.assertEqual(
            [m["match_id"] for m in saved["matches"]],
            [self.ms_final.id, self.pl_final.id, self.mx_final.id],
        )
        # Natural court sorting puts Court 2 before Court 10
        self.assertEqual(saved["courts"], ["Court 2", "Court 10"])

        # Edition detail exposes has_finals_schedule + count
        ed_detail = self.client.get("/v1/competitions/brookside/2026/").json()
        self.assertTrue(ed_detail["has_finals_schedule"])
        self.assertEqual(ed_detail["finals_scheduled_count"], 3)
        self.assertEqual(ed_detail["finals_day_notes"], "Bar & BBQ from 12:30")

    def _schedule_sample(self, *, note: str = "Umpired", banner: str = "Bar from 12:30"):
        self.edition.finals_day_notes = banner
        self.edition.save(update_fields=["finals_day_notes"])
        self.ms_final.scheduled_court = "Court 1"
        self.ms_final.scheduled_start_time = datetime.time(13, 0)
        self.ms_final.schedule_slot_order = 1
        self.ms_final.schedule_note = note
        self.ms_final.save()
        self.mx_final.scheduled_court = "Show Court"
        self.mx_final.scheduled_start_time = datetime.time(15, 0)
        self.mx_final.schedule_slot_order = 2
        self.mx_final.schedule_note = "Followed by presentation"
        self.mx_final.save()

    def test_public_finals_privacy_and_export_bundle_zero_surnames(self):
        self._schedule_sample()
        forbidden = [
            "Henderson",
            "de Beauffort",
            "Beauffort",
            "Vince-Brown",
            "Secretname",
            "Hidden",
            "Formerperson",
            "Longsurname",
        ]

        # Unauthenticated public JSON masks surnames and preserves pending SF label
        anon_data = self.client.get("/v1/competitions/brookside/2026/finals/").json()
        anon_dump = json.dumps(anon_data)
        self.assertFalse(anon_data["is_authenticated_view"])
        for word in forbidden:
            self.assertNotIn(word, anon_dump, f"Unauth /finals/ leaked {word}")
        ms_row = anon_data["matches"][0]
        self.assertIn("Former Member", ms_row["entrant_b_label"])
        self.assertIn("Eric L.", ms_row["entrant_b_label"])
        self.assertTrue(ms_row["entrant_b_label"].startswith("Winner of "))

        # Authenticated public JSON shows full names EXCEPT anonymized
        auth_data = self.client.get(
            "/v1/competitions/brookside/2026/finals/", **_auth_headers(self.member)
        ).json()
        auth_dump = json.dumps(auth_data)
        self.assertTrue(auth_data["is_authenticated_view"])
        self.assertIn("Alice Henderson", auth_dump)
        self.assertIn("Ayrton de Beauffort", auth_dump)
        self.assertNotIn("Formerperson", auth_dump)
        self.assertNotIn("Hidden", auth_dump)

        # Draft edition -> 404 for anon/member, 200 for staff
        self.assertEqual(
            self.client.get("/v1/competitions/brookside/2027/finals/").status_code, 404
        )
        self.assertEqual(
            self.client.get(
                "/v1/competitions/brookside/2027/finals/", **_auth_headers(self.member)
            ).status_code,
            404,
        )
        self.assertEqual(
            self.client.get(
                "/v1/competitions/brookside/2027/finals/", **_auth_headers(self.staff)
            ).status_code,
            200,
        )

        # Export bundle in BOTH initial and first modes NEVER leaks any surname
        for mode in ("initial", "first"):
            exp_resp = self.client.get(
                f"/v1/competitions/organiser/competitions/brookside/2026/finals/export/?names={mode}",
                HTTP_ORIGIN="https://evil.example.com",
                **_auth_headers(self.brookside_org),
            )
            self.assertEqual(exp_resp.status_code, 200)
            bundle = exp_resp.json()
            for field in (
                "live_email_html",
                "static_email_html",
                "plain_text_email",
                "whatsapp_text",
                "iframe_embed_html",
            ):
                val = bundle[field]
                self.assertTrue(val, f"{field} should be non-empty")
                for word in forbidden:
                    self.assertNotIn(word, val, f"Export {field} ({mode}) leaked {word}")
            # Untrusted origin ignored
            self.assertNotIn("evil.example.com", bundle["app_finals_url"])
            self.assertIn("highgate-ladder.co.uk", bundle["app_finals_url"])
            if mode == "first":
                self.assertIn("Alice & Ayrton", bundle["whatsapp_text"])
                self.assertNotIn("Alice H.", bundle["whatsapp_text"])
            else:
                self.assertIn("Alice H. & Ayrton D.", bundle["whatsapp_text"])
            self.assertTrue(bundle["preview_image_data_uri"].startswith("data:image/png;base64,"))
            self.assertIn("<img ", bundle["live_email_html"])
            self.assertIn("<iframe ", bundle["iframe_embed_html"])
            self.assertIn("<table ", bundle["static_email_html"])

    def test_live_png_endpoint_headers_and_dynamic_updates(self):
        # Empty schedule renders cleanly
        empty_resp = self.client.get("/v1/competitions/brookside/2026/finals/schedule.png")
        self.assertEqual(empty_resp.status_code, 200)
        self.assertEqual(empty_resp["Content-Type"], "image/png")
        self.assertEqual(
            empty_resp["Cache-Control"], "no-cache, no-store, must-revalidate, max-age=0"
        )
        self.assertEqual(empty_resp["Cross-Origin-Resource-Policy"], "cross-origin")
        img_empty = Image.open(io.BytesIO(empty_resp.content))
        self.assertEqual(img_empty.format, "PNG")
        self.assertGreater(img_empty.width, 0)
        self.assertGreater(img_empty.height, 0)

        # Populated schedule renders taller/different PNG
        self._schedule_sample()
        pop_resp = self.client.get(
            "/v1/competitions/brookside/2026/finals/schedule.png?names=initial"
        )
        self.assertEqual(pop_resp.status_code, 200)
        img_pop = Image.open(io.BytesIO(pop_resp.content))
        self.assertEqual(img_pop.format, "PNG")
        self.assertGreater(img_pop.height, img_empty.height)

        # Draft PNG -> 404 for anonymous
        self.assertEqual(
            self.client.get("/v1/competitions/brookside/2027/finals/schedule.png").status_code,
            404,
        )

    @override_settings(X_FRAME_OPTIONS="DENY")
    def test_live_html_embed_og_tags_xframe_exempt_privacy_and_xss_escape(self):
        xss = "<script>alert(1)</script>"
        self._schedule_sample(note=xss, banner=f"<b>Banner</b> {xss}")
        # Even WITH authenticated bearer token, /finals/live/ MUST remain privacy-safe
        resp = self.client.get(
            "/v1/competitions/brookside/2026/finals/live/?names=initial&embed=1",
            **_auth_headers(self.member),
        )
        self.assertEqual(resp.status_code, 200)
        self.assertNotIn("X-Frame-Options", resp.headers)
        self.assertEqual(
            resp["Cache-Control"], "no-cache, no-store, must-revalidate, max-age=0"
        )
        html = resp.content.decode("utf-8")
        self.assertIn('property="og:title"', html)
        self.assertIn('property="og:description"', html)
        self.assertIn('property="og:image"', html)
        self.assertIn('name="twitter:card"', html)
        self.assertNotIn("<script>alert(1)</script>", html)
        self.assertIn("&lt;script&gt;alert(1)&lt;/script&gt;", html)
        self.assertNotIn("Henderson", html)
        self.assertNotIn("de Beauffort", html)
        self.assertNotIn("Formerperson", html)
        self.assertIn("Alice H. &amp; Ayrton D.", html)
