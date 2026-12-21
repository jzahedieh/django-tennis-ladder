import json
from pathlib import Path
import tempfile

from django.contrib.auth.models import User
from django.core.management import call_command
from django.test import TestCase
from django.urls import reverse

from api.auth import create_access_token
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
from competitions.services.identity_admin import (
    anonymize_competitors,
    link_competitor_to_ladder_player,
    resolve_unresolved_create_new,
    resolve_unresolved_to_existing,
)
from ladder.models import Player as LadderPlayer


class CompetitionsApiAndAdminTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        call_command("seed_brookside_rulesets")
        cls.ruleset = HandicapRuleSet.objects.get(year=2026)

        cls.user = User.objects.create_user(
            username="player@example.com",
            email="player@example.com",
            password="Password123!",
        )
        cls.superuser = User.objects.create_superuser(
            username="admin",
            email="admin@example.com",
            password="AdminPassword123!",
        )

        cls.lp_jon = LadderPlayer.objects.create(
            first_name="Jonathan", last_name="Zahedieh", user=cls.user
        )
        cls.lp_unlinked = LadderPlayer.objects.create(
            first_name="Gavin", last_name="Kiggundu"
        )

        cls.jon = Competitor.objects.create(
            first_name="Jonathan",
            last_name="Zahedieh",
            ladder_player=cls.lp_jon,
            user=cls.user,
        )
        cls.elena = Competitor.objects.create(
            first_name="Elena", last_name="Valarche"
        )
        cls.gavin = Competitor.objects.create(
            first_name="Gavin", last_name="Kiggundu"
        )
        cls.kylie = Competitor.objects.create(
            first_name="Kylie", last_name="Agbim"
        )

        cls.comp = Competition.objects.create(
            name="Brookside Handicap",
            slug="brookside-handicap",
            competition_type=Competition.CompetitionType.HANDICAP,
            accent_color="#1D3557",
        )
        cls.edition = CompetitionEdition.objects.create(
            competition=cls.comp,
            year=2026,
            slug="2026",
            name="Brookside Handicap 2026",
            status=CompetitionEdition.Status.ACTIVE,
            is_public=True,
            handicap_ruleset=cls.ruleset,
        )

        EditionRating.objects.create(
            edition=cls.edition, category="men", grade="C", competitor=cls.jon
        )
        EditionRating.objects.create(
            edition=cls.edition, category="men", grade="A", competitor=cls.gavin
        )
        EditionRating.objects.create(
            edition=cls.edition, category="women", grade="D", competitor=cls.elena
        )
        EditionRating.objects.create(
            edition=cls.edition,
            category="mixed",
            grade="B",
            competitor_a=cls.jon,
            competitor_b=cls.elena,
        )
        EditionRating.objects.create(
            edition=cls.edition,
            category="mixed",
            grade="E",
            competitor_a=cls.gavin,
            competitor_b=cls.kylie,
        )

        cls.draw = Draw.objects.create(
            edition=cls.edition,
            name="Mixed Doubles",
            slug="mixed-doubles",
            gender_category=Draw.GenderCategory.MIXED,
            is_doubles=True,
            draw_format=Draw.DrawFormat.KNOCKOUT,
            draw_size=4,
        )
        cls.ent1 = DrawEntrant.objects.create(
            draw=cls.draw, source_key="e1", seed=1, effective_grade="B",
            raw_label="Jonathan Zahedieh & Elena Valarche",
        )
        DrawEntrantMember.objects.create(entrant=cls.ent1, competitor=cls.jon, slot=1, raw_name="Jonathan Zahedieh")
        DrawEntrantMember.objects.create(entrant=cls.ent1, competitor=cls.elena, slot=2, raw_name="Elena Valarche")
        cls.ent1.recompute_pair_key(save=True)

        cls.ent2 = DrawEntrant.objects.create(
            draw=cls.draw, source_key="e2", seed=2, effective_grade="E",
            raw_label="Gavin Kiggundu & Kylie Agbim",
        )
        DrawEntrantMember.objects.create(entrant=cls.ent2, competitor=cls.gavin, slot=1, raw_name="Gavin Kiggundu")
        DrawEntrantMember.objects.create(entrant=cls.ent2, competitor=cls.kylie, slot=2, raw_name="Kylie Agbim")
        cls.ent2.recompute_pair_key(save=True)

        cls.draw.champion_entrant = cls.ent1
        cls.draw.runner_up_entrant = cls.ent2
        cls.draw.save(update_fields=["champion_entrant", "runner_up_entrant"])

        cls.rnd = Round.objects.create(draw=cls.draw, round_number=1, name="Final")
        TournamentMatch.objects.create(
            draw=cls.draw,
            round=cls.rnd,
            position_in_round=1,
            source_key="r1-m1",
            entrant_a=cls.ent1,
            entrant_b=cls.ent2,
            winner=cls.ent1,
            outcome_type=TournamentMatch.OutcomeType.COMPLETED,
            sets_json=[{"a": 6, "b": 4, "tb": None}, {"a": 6, "b": 3, "tb": None}],
            raw_score="6-4 6-3",
        )

    def _auth_header(self) -> dict:
        token, _ = create_access_token(self.user)
        return {"HTTP_AUTHORIZATION": f"Bearer {token}"}

    def test_competitions_list_edition_detail_ratings_and_handicap_calc_endpoints(self):
        # 1. List competitions & active indicator
        list_resp = self.client.get("/v1/competitions/")
        self.assertEqual(list_resp.status_code, 200)
        list_data = list_resp.json()
        self.assertTrue(list_data["has_active_edition"])
        self.assertEqual(len(list_data["active_editions"]), 1)
        self.assertEqual(list_data["competitions"][0]["slug"], "brookside-handicap")

        # 2. Edition detail & Roll of Honour
        ed_resp = self.client.get(
            "/v1/competitions/brookside-handicap/2026/", **self._auth_header()
        )
        self.assertEqual(ed_resp.status_code, 200)
        ed_data = ed_resp.json()
        self.assertEqual(len(ed_data["draws"]), 1)
        self.assertEqual(len(ed_data["roll_of_honour"]), 1)
        self.assertEqual(
            ed_data["roll_of_honour"][0]["champion"]["display_label"],
            "Jonathan Zahedieh & Elena Valarche",
        )

        # 3. Draw graph single-request query budget (no N+1)
        with self.assertNumQueries(7):
            graph_resp = self.client.get(
                "/v1/competitions/brookside-handicap/2026/draws/mixed-doubles/",
                **self._auth_header(),
            )
        self.assertEqual(graph_resp.status_code, 200)
        graph_data = graph_resp.json()
        self.assertEqual(len(graph_data["rounds"]), 1)
        self.assertEqual(len(graph_data["entrants"]), 2)
        self.assertEqual(len(graph_data["matches"]), 1)
        self.assertEqual(graph_data["handicap_ruleset"]["year"], 2026)

        # 4. Ratings + versioned ruleset tables
        rat_resp = self.client.get(
            "/v1/competitions/brookside-handicap/2026/ratings/", **self._auth_header()
        )
        self.assertEqual(rat_resp.status_code, 200)
        rat_data = rat_resp.json()
        self.assertEqual(len(rat_data["men"]), 2)
        self.assertEqual(len(rat_data["women"]), 1)
        self.assertEqual(len(rat_data["mixed"]), 2)
        self.assertEqual(rat_data["handicap_ruleset"]["grade_scale"][0], "A*")
        self.assertEqual(len(rat_data["handicap_ruleset"]["men_mixed_table"]), 91)

        # 5. Handicap calc by explicit grades
        hc_grades = self.client.get(
            "/v1/competitions/brookside-handicap/2026/handicap-calc/"
            "?category=men&is_doubles=true&side_a_grades=B,B&side_b_grades=G,K"
        )
        self.assertEqual(hc_grades.status_code, 200)
        hc_data = hc_grades.json()
        self.assertEqual(hc_data["effective_grade_a"], "A")
        self.assertEqual(hc_data["effective_grade_b"], "H")
        self.assertEqual(hc_data["higher_serving"], {"higher": -30, "lower": 30})

        # 6. Handicap calc by competitor IDs (Mixed)
        hc_comps = self.client.get(
            f"/v1/competitions/brookside-handicap/2026/handicap-calc/"
            f"?category=mixed&is_doubles=true"
            f"&side_a_competitors={self.jon.id},{self.elena.id}"
            f"&side_b_competitors={self.gavin.id},{self.kylie.id}"
        )
        self.assertEqual(hc_comps.status_code, 200)
        hc_c_data = hc_comps.json()
        self.assertEqual(hc_c_data["effective_grade_a"], "B")
        self.assertEqual(hc_c_data["effective_grade_b"], "E")
        self.assertEqual(hc_c_data["higher_serving"], {"higher": -15, "lower": 15})
        self.assertEqual(hc_c_data["side_a_labels"], ["Jonathan Z.", "Elena V."])

        # 6b. A* handicap calc returning -40 / 30 and -30 / 30
        hc_astar = self.client.get(
            "/v1/competitions/brookside-handicap/2026/handicap-calc/"
            "?category=men&is_doubles=false&side_a_grades=A*&side_b_grades=J"
        )
        self.assertEqual(hc_astar.status_code, 200)
        hc_a_data = hc_astar.json()
        self.assertEqual(hc_a_data["effective_grade_a"], "A*")
        self.assertEqual(hc_a_data["higher_serving"], {"higher": -40, "lower": 30})
        self.assertEqual(hc_a_data["lower_serving"], {"higher": -30, "lower": 30})

        # 7. Invalid params return 400
        self.assertEqual(
            self.client.get(
                "/v1/competitions/brookside-handicap/2026/handicap-calc/"
            ).status_code,
            400,
        )

    def test_competitor_profile_and_by_ladder_player_endpoints(self):
        headers = self._auth_header()
        prof_resp = self.client.get(
            f"/v1/competitions/competitors/{self.jon.slug}/", **headers
        )
        self.assertEqual(prof_resp.status_code, 200)
        prof = prof_resp.json()
        self.assertEqual(prof["competitor"]["display_name"], "Jonathan Zahedieh")
        self.assertEqual(prof["stats"]["wins"], 1)
        self.assertEqual(prof["stats"]["titles"], 1)
        self.assertEqual(prof["stats"]["finals"], 1)
        self.assertEqual(len(prof["doubles_partnerships"]), 1)
        self.assertEqual(
            prof["doubles_partnerships"][0]["partner"]["display_name"],
            "Elena Valarche",
        )
        self.assertEqual(len(prof["ratings_history"]), 2)

        by_lp = self.client.get(
            f"/v1/competitions/by-ladder-player/{self.lp_jon.id}/", **headers
        )
        self.assertEqual(by_lp.status_code, 200)
        self.assertEqual(by_lp.json()["competitor"]["id"], self.jon.id)

        # Unlinked ladder player -> 404
        self.assertEqual(
            self.client.get(
                f"/v1/competitions/by-ladder-player/{self.lp_unlinked.id}/"
            ).status_code,
            404,
        )

    def test_export_openapi_includes_competitions_paths(self):
        with tempfile.TemporaryDirectory() as tmp:
            out_file = Path(tmp) / "openapi.json"
            call_command("export_openapi", output=str(out_file))
            schema = json.loads(out_file.read_text(encoding="utf-8"))
            paths = schema["paths"]
            self.assertIn("/v1/competitions/", paths)
            self.assertIn("/v1/competitions/{slug}/stats/", paths)
            self.assertIn("/v1/competitions/{slug}/{year}/", paths)
            self.assertIn("/v1/competitions/{slug}/{year}/draws/{draw_slug}/", paths)
            self.assertIn("/v1/competitions/{slug}/{year}/ratings/", paths)
            self.assertIn("/v1/competitions/{slug}/{year}/handicap-calc/", paths)
            self.assertIn("/v1/competitions/competitors/search/", paths)
            self.assertIn("/v1/competitions/competitors/{competitor_id}/", paths)
            self.assertIn("/v1/competitions/by-ladder-player/{player_id}/", paths)

    def test_admin_identity_resolution_backfill_and_anonymize_actions(self):
        run = ImportRun.objects.create(
            provider="json",
            source_ref="test.json",
            edition=self.edition,
            status=ImportRun.Status.SUCCEEDED,
            warnings_json=["Sample warning"],
            stats_json={"matches_created": 1},
        )
        # Create an entrant with 1 linked member + 1 unlinked member
        ent_unlinked = DrawEntrant.objects.create(
            draw=self.draw, source_key="e3", raw_label="Jonathan Zahedieh & Gav Kiggundu"
        )
        DrawEntrantMember.objects.create(
            entrant=ent_unlinked, competitor=self.jon, slot=1, raw_name="Jonathan Zahedieh"
        )
        m_unlinked = DrawEntrantMember.objects.create(
            entrant=ent_unlinked, competitor=None, slot=2, raw_name="Gav Kiggundu"
        )
        unres = UnresolvedIdentity.objects.create(
            import_run=run,
            raw_name="Gav Kiggundu",
            normalized_name="gav kiggundu",
            suggested_candidates_json=[
                {"competitor_id": self.gavin.id, "name": "Gavin Kiggundu", "score": 0.9}
            ],
        )

        # 1. Resolve by linking to existing Competitor -> creates alias + backfills member + pair_key
        res = resolve_unresolved_to_existing(unres, self.gavin)
        self.assertEqual(res["backfilled_members"], 1)
        unres.refresh_from_db()
        m_unlinked.refresh_from_db()
        ent_unlinked.refresh_from_db()
        self.assertEqual(unres.status, UnresolvedIdentity.Status.LINKED)
        self.assertEqual(unres.resolved_competitor_id, self.gavin.id)
        self.assertEqual(m_unlinked.competitor_id, self.gavin.id)
        self.assertEqual(
            ent_unlinked.pair_key,
            ",".join(str(i) for i in sorted([self.jon.id, self.gavin.id])),
        )
        self.assertTrue(
            CompetitorAlias.objects.filter(
                competitor=self.gavin, normalized_name="gav kiggundu"
            ).exists()
        )

        # 2. Resolve by creating new Competitor -> creates Competitor + alias + backfills
        ent_new = DrawEntrant.objects.create(
            draw=self.draw, source_key="e4", raw_label="Brand Newplayer"
        )
        m_new = DrawEntrantMember.objects.create(
            entrant=ent_new, competitor=None, slot=1, raw_name="Brand Newplayer"
        )
        unres2 = UnresolvedIdentity.objects.create(
            import_run=run,
            raw_name="Brand Newplayer",
            normalized_name="brand newplayer",
        )
        res_new = resolve_unresolved_create_new(unres2)
        self.assertEqual(res_new["backfilled_members"], 1)
        m_new.refresh_from_db()
        self.assertEqual(m_new.competitor_id, res_new["competitor"].id)

        # 3. Link Competitor to ladder.Player & Anonymize
        link_competitor_to_ladder_player(self.gavin, self.lp_unlinked)
        self.gavin.refresh_from_db()
        self.assertEqual(self.gavin.ladder_player_id, self.lp_unlinked.id)

        updated = anonymize_competitors(Competitor.objects.filter(pk=self.kylie.pk))
        self.assertEqual(updated, 1)
        self.kylie.refresh_from_db()
        self.assertTrue(self.kylie.is_anonymized)

        # 4. Smoke-test Django Admin views as superuser
        self.client.force_login(self.superuser)
        for url_name in [
            "admin:competitions_competition_changelist",
            "admin:competitions_competitionedition_changelist",
            "admin:competitions_handicapruleset_changelist",
            "admin:competitions_competitor_changelist",
            "admin:competitions_unresolvedidentity_changelist",
            "admin:competitions_importrun_changelist",
            "admin:competitions_draw_changelist",
            "admin:competitions_drawentrant_changelist",
            "admin:competitions_tournamentmatch_changelist",
        ]:
            r = self.client.get(reverse(url_name))
            self.assertEqual(r.status_code, 200, url_name)

        # ImportRun detail view renders warnings cleanly (read-only)
        run_view = self.client.get(
            reverse("admin:competitions_importrun_change", args=[run.pk])
        )
        self.assertEqual(run_view.status_code, 200)
        self.assertContains(run_view, "Sample warning")

        # 5. End-to-end Admin POST actions (templates + forms)
        unres_post = UnresolvedIdentity.objects.create(
            import_run=run,
            raw_name="Admin Linked Name",
            normalized_name="admin linked name",
        )
        changelist_url = reverse("admin:competitions_unresolvedidentity_changelist")
        # Step A: render intermediate form
        inter_resp = self.client.post(
            changelist_url,
            {
                "action": "link_to_existing_competitor",
                "_selected_action": [str(unres_post.pk)],
            },
        )
        self.assertEqual(inter_resp.status_code, 200)
        self.assertContains(inter_resp, "Link Unresolved Identities to Existing Competitor")
        # Step B: submit intermediate form
        apply_resp = self.client.post(
            changelist_url,
            {
                "action": "link_to_existing_competitor",
                "_selected_action": [str(unres_post.pk)],
                "apply": "1",
                "competitor": str(self.jon.pk),
            },
            follow=True,
        )
        self.assertEqual(apply_resp.status_code, 200)
        unres_post.refresh_from_db()
        self.assertEqual(unres_post.status, UnresolvedIdentity.Status.LINKED)
        self.assertEqual(unres_post.resolved_competitor_id, self.jon.pk)

        # Admin POST anonymize action on Competitor
        comp_cl = reverse("admin:competitions_competitor_changelist")
        anon_resp = self.client.post(
            comp_cl,
            {
                "action": "anonymize_selected_competitors",
                "_selected_action": [str(self.elena.pk)],
            },
            follow=True,
        )
        self.assertEqual(anon_resp.status_code, 200)
        self.elena.refresh_from_db()
        self.assertTrue(self.elena.is_anonymized)

    def test_edition_detail_and_profile_order_draws_canonically(self):
        comp = Competition.objects.create(
            name="Summer Championships",
            slug="summer-club-champs",
            competition_type=Competition.CompetitionType.CHAMPIONSHIP,
            accent_color="#47704c",
        )
        ed = CompetitionEdition.objects.create(
            competition=comp,
            year=2026,
            slug="2026",
            name="Summer Championships 2026",
            status=CompetitionEdition.Status.COMPLETED,
            is_public=True,
        )
        c_player = Competitor.objects.create(first_name="Order", last_name="Tester")

        specs = [
            ("mixed-doubles", "Mixed Doubles", Draw.GenderCategory.MIXED, True),
            ("womens-doubles", "Women's Doubles", Draw.GenderCategory.WOMEN, True),
            ("mens-doubles", "Men's Doubles", Draw.GenderCategory.MEN, True),
            ("womens-singles", "Women's Singles", Draw.GenderCategory.WOMEN, False),
            ("mens-singles", "Men's Singles", Draw.GenderCategory.MEN, False),
        ]
        # Create plates first and main draws in reversed order to verify sorting beats insertion/alpha order.
        main_by_slug = {}
        for slug, name, cat, is_dbl in specs:
            main = Draw.objects.create(
                edition=ed,
                name=name,
                slug=slug,
                gender_category=cat,
                is_doubles=is_dbl,
                is_plate=False,
            )
            main_by_slug[slug] = main
            ent = DrawEntrant.objects.create(
                draw=main, source_key=f"{slug}-e1", raw_label="Order Tester"
            )
            DrawEntrantMember.objects.create(
                entrant=ent, competitor=c_player, slot=1, raw_name="Order Tester"
            )
            main.champion_entrant = ent
            main.save(update_fields=["champion_entrant"])

        for slug, name, cat, is_dbl in specs:
            plate = Draw.objects.create(
                edition=ed,
                name=f"{name} Plate",
                slug=f"{slug}-plate",
                gender_category=cat,
                is_doubles=is_dbl,
                is_plate=True,
                parent_draw=main_by_slug[slug],
            )
            ent = DrawEntrant.objects.create(
                draw=plate, source_key=f"{slug}-plate-e1", raw_label="Plate Champ"
            )
            plate.champion_entrant = ent
            plate.save(update_fields=["champion_entrant"])

        expected_main = [
            "mens-singles",
            "womens-singles",
            "mens-doubles",
            "womens-doubles",
            "mixed-doubles",
        ]
        expected_all = expected_main + [f"{s}-plate" for s in expected_main]

        res = self.client.get("/v1/competitions/summer-club-champs/2026/")
        self.assertEqual(res.status_code, 200)
        payload = res.json()
        self.assertEqual([d["slug"] for d in payload["draws"]], expected_all)
        self.assertEqual(
            [r["draw_slug"] for r in payload["roll_of_honour"]], expected_all
        )

        prof_res = self.client.get(
            f"/v1/competitions/competitors/{c_player.slug}/",
            **self._auth_header(),
        )
        self.assertEqual(prof_res.status_code, 200)
        self.assertEqual(
            [item["draw_slug"] for item in prof_res.json()["tournament_history"]],
            expected_main,
        )

    def test_competitor_slug_generation_and_lookup(self):
        self.assertEqual(self.jon.slug, "jonathan-z")

        c1 = Competitor.objects.create(first_name="Alice", last_name="Vance")
        self.assertEqual(c1.slug, "alice-v")

        # Collision appends -<id>
        c2 = Competitor.objects.create(first_name="Alice", last_name="Vaughan")
        self.assertEqual(c2.slug, f"alice-v-{c2.id}")

        # Anonymized competitor uses former-member-<id>
        c3 = Competitor.objects.create(
            first_name="Hidden", last_name="Person", is_anonymized=True
        )
        self.assertEqual(c3.slug, f"former-member-{c3.id}")

        # Profile endpoint resolves both slug and legacy numeric id
        by_slug = self.client.get(f"/v1/competitions/competitors/{c1.slug}/")
        self.assertEqual(by_slug.status_code, 200)
        self.assertEqual(by_slug.json()["competitor"]["id"], c1.id)
        self.assertEqual(by_slug.json()["competitor"]["slug"], "alice-v")

        by_slug_collision = self.client.get(f"/v1/competitions/competitors/{c2.slug}/")
        self.assertEqual(by_slug_collision.status_code, 200)
        self.assertEqual(by_slug_collision.json()["competitor"]["id"], c2.id)
        self.assertEqual(by_slug_collision.json()["competitor"]["slug"], c2.slug)
