from django.contrib.auth.models import User
from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.test import TransactionTestCase


class UnifyCompetitorIntoPlayerMigrationTests(TransactionTestCase):
    migrate_from = [
        ("ladder", "0021_player_merge_history"),
        ("competitions", "0015_competitor_merge_history"),
    ]
    migrate_to = [
        ("ladder", "0022_player_competition_fields"),
        ("competitions", "0016_unify_competitor_into_player"),
    ]

    def setUp(self):
        super().setUp()
        self.executor = MigrationExecutor(connection)
        self.executor.migrate(self.migrate_from)
        self.old_apps = self.executor.loader.project_state(self.migrate_from).apps

    def tearDown(self):
        executor = MigrationExecutor(connection)
        executor.migrate(executor.loader.graph.leaf_nodes())
        super().tearDown()

    def test_unify_migration_merges_linked_creates_unlinked_resolves_collisions_and_canonicalizes(self):
        OldPlayer = self.old_apps.get_model("ladder", "Player")
        OldCompetitor = self.old_apps.get_model("competitions", "Competitor")
        OldAlias = self.old_apps.get_model("competitions", "CompetitorAlias")
        OldCompetition = self.old_apps.get_model("competitions", "Competition")
        OldEdition = self.old_apps.get_model("competitions", "CompetitionEdition")
        OldDraw = self.old_apps.get_model("competitions", "Draw")
        OldEntrant = self.old_apps.get_model("competitions", "DrawEntrant")
        OldMember = self.old_apps.get_model("competitions", "DrawEntrantMember")
        OldRating = self.old_apps.get_model("competitions", "EditionRating")
        OldImportRun = self.old_apps.get_model("competitions", "ImportRun")
        OldUnresolved = self.old_apps.get_model("competitions", "UnresolvedIdentity")
        OldUser = self.old_apps.get_model("auth", "User")

        # Isolate migration assertions from any prior test rows in the DB
        OldUnresolved.objects.all().delete()
        OldRating.objects.all().delete()
        OldMember.objects.all().delete()
        OldEntrant.objects.all().delete()
        OldAlias.objects.all().delete()
        OldCompetitor.objects.all().delete()
        OldPlayer.objects.all().delete()

        u_linked = OldUser.objects.create(username="linked@example.com", email="linked@example.com")
        u_comp_only = OldUser.objects.create(username="componly@example.com", email="componly@example.com")

        # High-ID ladder player so linked Competitor -> Player ID flip happens in Mixed EditionRating!
        lp_alice = OldPlayer.objects.create(
            first_name="Alice",
            last_name="Ladder",
            slug="alice-l",
            user=u_linked,
            merge_history="2026-01-01: ladder prior",
        )
        # Pre-existing ladder player occupying slug "bob-s" to force collision for unlinked Competitor
        lp_bob_collider = OldPlayer.objects.create(
            first_name="Bob",
            last_name="Smith",
            slug="bob-s",
        )
        # Low-ID unlinked Competitor Alice's partner Bob Comp (slug collides with lp_bob_collider)
        comp_bob = OldCompetitor.objects.create(
            first_name="Bob",
            last_name="Second",
            slug="bob-s",
            gender="men",
            club_team_tier=3,
            coach_notes="Unlinked Bob note",
            user=u_comp_only,
        )
        comp_alice = OldCompetitor.objects.create(
            first_name="Alice",
            last_name="Ladder",
            slug="alice-l",
            ladder_player=lp_alice,
            gender="women",
            club_team_tier=1,
            coach_notes="Linked Alice note",
            merge_history="2026-02-01: comp prior",
        )
        comp_anon = OldCompetitor.objects.create(
            first_name="Hidden",
            last_name="Withdrawn",
            slug="former-member-999",
            is_anonymized=True,
            anonymized_label="Former Member",
        )

        # Ensure comp_alice.id > comp_bob.id so (comp_bob, comp_alice) flips when mapped to
        # (new_bob_player.id > lp_alice.id)!
        self.assertLess(comp_bob.id, comp_alice.id)

        OldAlias.objects.create(
            competitor=comp_alice,
            raw_name="Ali Ladder",
            normalized_name="ali ladder",
            source="manual",
        )
        OldAlias.objects.create(
            competitor=comp_bob,
            raw_name="Robert Second",
            normalized_name="robert second",
            source="gsheets",
            external_id="GS-42",
        )

        competition = OldCompetition.objects.create(
            name="Brookside", slug="brookside", competition_type="handicap"
        )
        edition = OldEdition.objects.create(
            competition=competition,
            year=2026,
            slug="2026",
            name="Brookside 2026",
            status="active",
            is_public=True,
        )
        # Mixed rating currently ordered (comp_bob, comp_alice)
        OldRating.objects.create(
            edition=edition,
            category="mixed",
            grade="C",
            competitor_a=comp_bob,
            competitor_b=comp_alice,
        )
        OldRating.objects.create(
            edition=edition,
            category="men",
            grade="D",
            competitor=comp_bob,
        )

        draw = OldDraw.objects.create(
            edition=edition,
            name="Mixed Doubles",
            slug="mixed-doubles",
            gender_category="mixed",
            is_doubles=True,
        )
        entrant = OldEntrant.objects.create(
            draw=draw,
            source_key="pair-1",
            raw_label="Alice Ladder & Bob Second",
            pair_key=f"{comp_bob.id},{comp_alice.id}",
        )
        OldMember.objects.create(
            entrant=entrant, competitor=comp_alice, slot=1, raw_name="Alice Ladder"
        )
        OldMember.objects.create(
            entrant=entrant, competitor=comp_bob, slot=2, raw_name="Bob Second"
        )

        run = OldImportRun.objects.create(
            provider="json",
            source_ref="test.json",
            edition=edition,
            status="succeeded",
        )
        OldUnresolved.objects.create(
            import_run=run,
            raw_name="Ali L.",
            normalized_name="ali l",
            status="linked",
            resolved_competitor=comp_alice,
            suggested_candidates_json=[
                {"kind": "competitor", "competitor_id": comp_alice.id, "name": "Alice Ladder", "score": 0.9},
                {"kind": "ladder_player", "ladder_player_id": lp_bob_collider.id, "name": "Bob Smith", "score": 0.7},
            ],
        )

        # Run forward migration to unified schema
        executor = MigrationExecutor(connection)
        executor.migrate(self.migrate_to)
        new_apps = executor.loader.project_state(self.migrate_to).apps

        Player = new_apps.get_model("ladder", "Player")
        PlayerAlias = new_apps.get_model("competitions", "PlayerAlias")
        EditionRating = new_apps.get_model("competitions", "EditionRating")
        DrawEntrant = new_apps.get_model("competitions", "DrawEntrant")
        UnresolvedIdentity = new_apps.get_model("competitions", "UnresolvedIdentity")

        # Total players = 2 original ladder + 2 unlinked competitors = 4
        self.assertEqual(Player.objects.count(), 4)

        alice = Player.objects.get(pk=lp_alice.id)
        self.assertEqual(alice.user_id, u_linked.id)
        self.assertEqual(alice.gender, "women")
        self.assertEqual(alice.club_team_tier, 1)
        self.assertIn("Linked Alice note", alice.coach_notes)
        self.assertIn("ladder prior", alice.merge_history)
        self.assertIn("comp prior", alice.merge_history)

        # Unlinked Bob created with collision-safe slug distinct from lp_bob_collider's "bob-s"
        bob = Player.objects.get(first_name="Bob", last_name="Second")
        self.assertNotEqual(bob.id, lp_bob_collider.id)
        self.assertNotEqual(bob.slug, "bob-s")
        self.assertTrue(bob.slug.startswith("bob-s"))
        self.assertEqual(bob.user_id, u_comp_only.id)
        self.assertEqual(bob.gender, "men")
        self.assertEqual(bob.club_team_tier, 3)
        self.assertEqual(bob.coach_notes, "Unlinked Bob note")

        anon = Player.objects.get(first_name="Hidden", last_name="Withdrawn")
        self.assertTrue(anon.is_anonymized)
        self.assertEqual(anon.slug, f"former-member-{anon.id}")

        # Aliases repointed cleanly
        self.assertEqual(PlayerAlias.objects.count(), 2)
        self.assertTrue(
            PlayerAlias.objects.filter(player_id=alice.id, normalized_name="ali ladder").exists()
        )
        self.assertTrue(
            PlayerAlias.objects.filter(
                player_id=bob.id, normalized_name="robert second", external_id="GS-42"
            ).exists()
        )

        # Mixed rating canonicalized so player_a_id < player_b_id (ID flip from old Competitor IDs!)
        self.assertGreater(bob.id, alice.id)
        mixed_rating = EditionRating.objects.get(category="mixed")
        self.assertEqual(mixed_rating.player_a_id, alice.id)
        self.assertEqual(mixed_rating.player_b_id, bob.id)

        single_rating = EditionRating.objects.get(category="men")
        self.assertEqual(single_rating.player_id, bob.id)

        # DrawEntrant pair_key recomputed from unified player IDs
        new_entrant = DrawEntrant.objects.get(pk=entrant.id)
        self.assertEqual(
            new_entrant.pair_key,
            f"{min(alice.id, bob.id)},{max(alice.id, bob.id)}",
        )

        # UnresolvedIdentity repointed and suggested_candidates_json rewritten
        unres = UnresolvedIdentity.objects.get()
        self.assertEqual(unres.resolved_player_id, alice.id)
        self.assertEqual(
            unres.suggested_candidates_json[0],
            {"kind": "player", "player_id": alice.id, "name": "Alice Ladder", "score": 0.9},
        )
        self.assertEqual(
            unres.suggested_candidates_json[1],
            {"kind": "player", "player_id": lp_bob_collider.id, "name": "Bob Smith", "score": 0.7},
        )
