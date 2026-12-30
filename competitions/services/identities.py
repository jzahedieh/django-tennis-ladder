from django.db import transaction
from pydantic import BaseModel, Field

from competitions.models import PlayerAlias
from competitions.normalization import clean_display_name, normalize_name
from competitions.services.identity_admin import backfill_unlinked_members_for_name
from ladder.models import Player


class PlayerAliasRule(BaseModel):
    player_name: str = Field(..., min_length=1, max_length=150)
    aliases: list[str] = Field(default_factory=list)


class CreatePlayerRule(BaseModel):
    first_name: str = Field(..., min_length=1, max_length=100)
    last_name: str = Field(default="", max_length=100)
    aliases: list[str] = Field(default_factory=list)
    external_id: str | None = Field(default=None, max_length=100)


class IdentitiesManifestIn(BaseModel):
    add_aliases: list[PlayerAliasRule] = Field(default_factory=list)
    create_players: list[CreatePlayerRule] = Field(default_factory=list)


def _register_alias_and_backfill(
    player: Player,
    raw_name: str,
    *,
    external_id: str | None = None,
) -> tuple[bool, int]:
    cleaned = clean_display_name(raw_name)
    norm = normalize_name(cleaned)
    if not norm:
        return False, 0

    ext = external_id.strip() if external_id else None
    existing = PlayerAlias.objects.filter(
        player=player,
        normalized_name=norm,
        source=PlayerAlias.Source.MANUAL,
    ).first()
    created = False
    if existing is None:
        PlayerAlias.objects.create(
            player=player,
            raw_name=cleaned[:150],
            normalized_name=norm[:150],
            source=PlayerAlias.Source.MANUAL,
            external_id=ext,
        )
        created = True
    elif ext and existing.external_id != ext:
        existing.external_id = ext
        existing.save(update_fields=["external_id"])

    backfilled = backfill_unlinked_members_for_name(norm, player)
    return created, backfilled


def apply_identities_manifest(
    manifest: IdentitiesManifestIn, *, dry_run: bool = False
) -> dict:
    """
    Idempotently apply a portable, name-based identity mapping manifest:
      1. Register tournament aliases on unambiguous existing Player records.
      2. Create/reuse verified Player records + aliases.
    Backfills any existing unlinked DrawEntrantMember rows cleanly.
    """
    stats = {
        "players_matched": 0,
        "players_created": 0,
        "players_reused": 0,
        "aliases_created": 0,
        "members_backfilled": 0,
    }
    warnings: list[str] = []

    with transaction.atomic():
        players_by_norm: dict[str, list[Player]] = {}
        for p in Player.objects.filter(is_anonymized=False).order_by("id"):
            norm = p.normalized_full_name
            if norm:
                players_by_norm.setdefault(norm, []).append(p)

        # 1. Alias rules -> unambiguous Player
        for rule in manifest.add_aliases:
            target_norm = normalize_name(rule.player_name)
            matches = players_by_norm.get(target_norm, [])
            if len(matches) == 0:
                warnings.append(
                    f"add_aliases skipped: no Player found for {rule.player_name!r}."
                )
                continue
            if len(matches) > 1:
                warnings.append(
                    f"add_aliases skipped: multiple Players match {rule.player_name!r}."
                )
                continue

            player = matches[0]
            stats["players_matched"] += 1
            names_to_register = [
                f"{clean_display_name(player.first_name)} {clean_display_name(player.last_name)}".strip(),
                rule.player_name,
                *rule.aliases,
            ]
            for name in names_to_register:
                alias_created, backfilled = _register_alias_and_backfill(player, name)
                if alias_created:
                    stats["aliases_created"] += 1
                stats["members_backfilled"] += backfilled

        # 2. Explicit create/reuse player rules
        for rule in manifest.create_players:
            first_c = clean_display_name(rule.first_name)
            last_c = clean_display_name(rule.last_name)
            canonical_name = f"{first_c} {last_c}".strip()
            norm = normalize_name(canonical_name)
            ext = rule.external_id.strip() if rule.external_id else None

            player: Player | None = None
            if ext:
                alias_match = (
                    PlayerAlias.objects.select_related("player")
                    .filter(external_id=ext)
                    .first()
                )
                if alias_match and not alias_match.player.is_anonymized:
                    player = alias_match.player

            if player is None:
                existing_players = players_by_norm.get(norm, [])
                if len(existing_players) == 1:
                    player = existing_players[0]
                elif len(existing_players) > 1:
                    warnings.append(
                        f"create_players warning: multiple Players match {canonical_name!r}; using #{existing_players[0].id}."
                    )
                    player = existing_players[0]

            if player is None:
                player = Player.objects.create(
                    first_name=first_c,
                    last_name=last_c,
                )
                players_by_norm.setdefault(player.normalized_full_name, []).append(player)
                stats["players_created"] += 1
            else:
                stats["players_reused"] += 1

            alias_created, backfilled = _register_alias_and_backfill(
                player, canonical_name, external_id=ext
            )
            if alias_created:
                stats["aliases_created"] += 1
            stats["members_backfilled"] += backfilled

            for alias_name in rule.aliases:
                a_created, a_backfilled = _register_alias_and_backfill(player, alias_name)
                if a_created:
                    stats["aliases_created"] += 1
                stats["members_backfilled"] += a_backfilled

        if dry_run:
            transaction.set_rollback(True)

    return {"dry_run": dry_run, "stats": stats, "warnings": warnings}
