from collections import defaultdict

from django.db import migrations, models
import django.db.models.deletion

from tennis.names import clean_display_name
from tennis.slugs import build_person_slug


def _merge_distinct_text(existing: str | None, incoming: str | None) -> str:
    base = (existing or "").strip()
    extra = (incoming or "").strip()
    if not extra:
        return base
    if not base:
        return extra
    if extra in base:
        return base
    return f"{base}\n{extra}"


def _rewrite_suggested_candidates(raw_candidates, comp_to_player_id: dict[int, int]):
    if not isinstance(raw_candidates, list):
        return raw_candidates, False

    changed = False
    out = []
    for item in raw_candidates:
        if not isinstance(item, dict):
            out.append(item)
            continue
        new_item = dict(item)
        item_changed = False

        comp_id = new_item.pop("competitor_id", None) if "competitor_id" in new_item else None
        lp_id = new_item.pop("ladder_player_id", None) if "ladder_player_id" in new_item else None
        if "competitor_id" in item or "ladder_player_id" in item:
            item_changed = True

        resolved_pid = new_item.get("player_id")
        if resolved_pid is None:
            if comp_id is not None and comp_id in comp_to_player_id:
                resolved_pid = comp_to_player_id[comp_id]
            elif lp_id is not None:
                resolved_pid = lp_id
        if new_item.get("player_id") != resolved_pid:
            new_item["player_id"] = resolved_pid
            item_changed = True

        if new_item.get("kind") in {"competitor", "ladder_player"}:
            new_item["kind"] = "player"
            item_changed = True

        if item_changed:
            changed = True
        out.append(new_item)

    return out, changed


def forwards_unify(apps, schema_editor):
    Player = apps.get_model("ladder", "Player")
    Competitor = apps.get_model("competitions", "Competitor")
    CompetitorAlias = apps.get_model("competitions", "CompetitorAlias")
    UnresolvedIdentity = apps.get_model("competitions", "UnresolvedIdentity")
    EditionRating = apps.get_model("competitions", "EditionRating")
    DrawEntrant = apps.get_model("competitions", "DrawEntrant")
    DrawEntrantMember = apps.get_model("competitions", "DrawEntrantMember")

    players_by_id = {p.id: p for p in Player.objects.all().order_by("id")}
    used_slugs = {
        p.slug for p in players_by_id.values() if p.slug
    }

    comp_to_player_id: dict[int, int] = {}

    competitors = list(Competitor.objects.all().order_by("id"))

    # Pass 1: linked Competitors -> merge metadata into existing ladder.Player
    for comp in competitors:
        if comp.ladder_player_id is None:
            continue
        lp = players_by_id.get(comp.ladder_player_id)
        if lp is None:
            continue
        comp_to_player_id[comp.id] = lp.id

        update_fields = []
        if lp.club_team_tier is None and comp.club_team_tier is not None:
            lp.club_team_tier = comp.club_team_tier
            update_fields.append("club_team_tier")
        if not lp.gender and comp.gender:
            lp.gender = comp.gender
            update_fields.append("gender")

        merged_notes = _merge_distinct_text(lp.coach_notes, comp.coach_notes)
        if merged_notes != (lp.coach_notes or ""):
            lp.coach_notes = merged_notes
            update_fields.append("coach_notes")

        merged_history = _merge_distinct_text(lp.merge_history, comp.merge_history)
        if merged_history != (lp.merge_history or ""):
            lp.merge_history = merged_history
            update_fields.append("merge_history")

        if lp.user_id is None and comp.user_id is not None:
            lp.user_id = comp.user_id
            update_fields.append("user")

        if comp.is_anonymized and not lp.is_anonymized:
            lp.is_anonymized = True
            lp.anonymized_label = comp.anonymized_label or "Former Member"
            new_slug = f"former-member-{lp.pk}"
            if lp.slug in used_slugs:
                used_slugs.discard(lp.slug)
            lp.slug = new_slug
            used_slugs.add(new_slug)
            update_fields.extend(["is_anonymized", "anonymized_label", "slug"])

        if update_fields:
            lp.save(update_fields=update_fields)

    # Pass 2: unlinked Competitors -> create new ladder.Player rows with collision-safe slugs
    for comp in competitors:
        if comp.id in comp_to_player_id:
            continue

        reuse_slug = None
        if not comp.is_anonymized and comp.slug and comp.slug not in used_slugs:
            reuse_slug = comp.slug

        new_player = Player.objects.create(
            first_name=comp.first_name,
            last_name=comp.last_name or "",
            slug=reuse_slug,
            user_id=comp.user_id,
            club_team_tier=comp.club_team_tier,
            gender=comp.gender or "",
            coach_notes=comp.coach_notes or "",
            merge_history=comp.merge_history or "",
            is_anonymized=bool(comp.is_anonymized),
            anonymized_label=comp.anonymized_label or "Former Member",
        )

        if reuse_slug:
            used_slugs.add(reuse_slug)
        else:
            if new_player.is_anonymized:
                candidate_slug = f"former-member-{new_player.pk}"
            else:
                candidate_slug = build_person_slug(
                    first_name=clean_display_name(comp.first_name),
                    last_name=clean_display_name(comp.last_name),
                    pk=new_player.pk,
                    existing_queryset=Player.objects,
                    fallback_prefix="player",
                )
            if candidate_slug in used_slugs:
                candidate_slug = f"{candidate_slug[:120]}-{new_player.pk}"
            new_player.slug = candidate_slug
            new_player.save(update_fields=["slug"])
            used_slugs.add(candidate_slug)

        players_by_id[new_player.id] = new_player
        comp_to_player_id[comp.id] = new_player.id

    # Pass 3: repoint all competition tables
    aliases_to_update = []
    for alias in CompetitorAlias.objects.all().order_by("id"):
        pid = comp_to_player_id.get(alias.competitor_id)
        if pid is None:
            raise RuntimeError(
                f"CompetitorAlias #{alias.id} references missing Competitor #{alias.competitor_id}"
            )
        alias.player_id = pid
        aliases_to_update.append(alias)
    if aliases_to_update:
        CompetitorAlias.objects.bulk_update(
            aliases_to_update, ["player"], batch_size=500
        )

    unresolved_to_update = []
    for item in UnresolvedIdentity.objects.all().order_by("id"):
        dirty = False
        if item.resolved_competitor_id is not None:
            pid = comp_to_player_id.get(item.resolved_competitor_id)
            if pid is not None and item.resolved_player_id != pid:
                item.resolved_player_id = pid
                dirty = True
        rewritten, json_changed = _rewrite_suggested_candidates(
            item.suggested_candidates_json, comp_to_player_id
        )
        if json_changed:
            item.suggested_candidates_json = rewritten
            dirty = True
        if dirty:
            unresolved_to_update.append(item)
    if unresolved_to_update:
        UnresolvedIdentity.objects.bulk_update(
            unresolved_to_update,
            ["resolved_player", "suggested_candidates_json"],
            batch_size=500,
        )

    ratings_to_update = []
    for rating in EditionRating.objects.all().order_by("id"):
        if rating.category == "mixed":
            pa = (
                comp_to_player_id.get(rating.competitor_a_id)
                if rating.competitor_a_id is not None
                else None
            )
            pb = (
                comp_to_player_id.get(rating.competitor_b_id)
                if rating.competitor_b_id is not None
                else None
            )
            if pa is not None and pb is not None and pa > pb:
                pa, pb = pb, pa
            rating.player_id = None
            rating.player_a_id = pa
            rating.player_b_id = pb
        else:
            rating.player_id = (
                comp_to_player_id.get(rating.competitor_id)
                if rating.competitor_id is not None
                else None
            )
            rating.player_a_id = None
            rating.player_b_id = None
        ratings_to_update.append(rating)
    if ratings_to_update:
        EditionRating.objects.bulk_update(
            ratings_to_update, ["player", "player_a", "player_b"], batch_size=500
        )

    members_to_update = []
    member_player_ids_by_entrant: dict[int, set[int]] = defaultdict(set)
    for member in DrawEntrantMember.objects.all().order_by("id"):
        if member.competitor_id is not None:
            pid = comp_to_player_id.get(member.competitor_id)
            if pid is None:
                raise RuntimeError(
                    f"DrawEntrantMember #{member.id} references missing Competitor #{member.competitor_id}"
                )
            member.player_id = pid
            members_to_update.append(member)
            member_player_ids_by_entrant[member.entrant_id].add(pid)
    if members_to_update:
        DrawEntrantMember.objects.bulk_update(
            members_to_update, ["player"], batch_size=500
        )

    # Pass 4: recompute DrawEntrant.pair_key from new player_ids
    entrants_to_update = []
    for entrant in DrawEntrant.objects.filter(is_bye=False).order_by("id"):
        pids = sorted(member_player_ids_by_entrant.get(entrant.id, set()))
        new_key = ",".join(str(pid) for pid in pids) if len(pids) >= 2 else ""
        if entrant.pair_key != new_key:
            entrant.pair_key = new_key
            entrants_to_update.append(entrant)
    if entrants_to_update:
        DrawEntrant.objects.bulk_update(
            entrants_to_update, ["pair_key"], batch_size=500
        )


class Migration(migrations.Migration):

    dependencies = [
        ("competitions", "0015_competitor_merge_history"),
        ("ladder", "0022_player_competition_fields"),
    ]

    operations = [
        migrations.AddField(
            model_name="competitoralias",
            name="player",
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.CASCADE,
                related_name="aliases",
                to="ladder.player",
            ),
        ),
        migrations.AddField(
            model_name="unresolvedidentity",
            name="resolved_player",
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name="resolved_identities",
                to="ladder.player",
            ),
        ),
        migrations.AddField(
            model_name="editionrating",
            name="player",
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.CASCADE,
                related_name="edition_ratings",
                to="ladder.player",
            ),
        ),
        migrations.AddField(
            model_name="editionrating",
            name="player_a",
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.CASCADE,
                related_name="mixed_ratings_as_a",
                to="ladder.player",
            ),
        ),
        migrations.AddField(
            model_name="editionrating",
            name="player_b",
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.CASCADE,
                related_name="mixed_ratings_as_b",
                to="ladder.player",
            ),
        ),
        migrations.AddField(
            model_name="drawentrantmember",
            name="player",
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name="entrant_memberships",
                to="ladder.player",
            ),
        ),
        migrations.RunPython(forwards_unify, migrations.RunPython.noop),
        migrations.RemoveConstraint(
            model_name="editionrating",
            name="uniq_edition_rating_single",
        ),
        migrations.RemoveConstraint(
            model_name="editionrating",
            name="uniq_edition_rating_mixed_pair",
        ),
        migrations.RemoveIndex(
            model_name="competitoralias",
            name="competition_competi_85b9cb_idx",
        ),
        migrations.RemoveIndex(
            model_name="drawentrantmember",
            name="competition_competi_5ed08f_idx",
        ),
        migrations.RemoveField(
            model_name="competitoralias",
            name="competitor",
        ),
        migrations.RemoveField(
            model_name="unresolvedidentity",
            name="resolved_competitor",
        ),
        migrations.RemoveField(
            model_name="editionrating",
            name="competitor",
        ),
        migrations.RemoveField(
            model_name="editionrating",
            name="competitor_a",
        ),
        migrations.RemoveField(
            model_name="editionrating",
            name="competitor_b",
        ),
        migrations.RemoveField(
            model_name="drawentrantmember",
            name="competitor",
        ),
        migrations.AlterField(
            model_name="competitoralias",
            name="player",
            field=models.ForeignKey(
                on_delete=django.db.models.deletion.CASCADE,
                related_name="aliases",
                to="ladder.player",
            ),
        ),
        migrations.RenameModel(
            old_name="CompetitorAlias",
            new_name="PlayerAlias",
        ),
        migrations.RenameIndex(
            model_name="playeralias",
            new_name="competition_source_aa0a53_idx",
            old_name="competition_source_214303_idx",
        ),
        migrations.AddIndex(
            model_name="playeralias",
            index=models.Index(
                fields=["player", "normalized_name"],
                name="competition_player__901bfa_idx",
            ),
        ),
        migrations.AddIndex(
            model_name="drawentrantmember",
            index=models.Index(
                fields=["player"],
                name="competition_player__e908d2_idx",
            ),
        ),
        migrations.AddConstraint(
            model_name="editionrating",
            constraint=models.UniqueConstraint(
                fields=("edition", "category", "player"),
                name="uniq_edition_rating_single",
            ),
        ),
        migrations.AddConstraint(
            model_name="editionrating",
            constraint=models.UniqueConstraint(
                fields=("edition", "category", "player_a", "player_b"),
                name="uniq_edition_rating_mixed_pair",
            ),
        ),
        migrations.DeleteModel(
            name="Competitor",
        ),
    ]
