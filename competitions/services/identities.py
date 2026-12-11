from django.db import transaction
from pydantic import BaseModel, Field

from competitions.models import Competitor, CompetitorAlias
from competitions.normalization import clean_display_name, normalize_name
from competitions.services.identity_admin import (
    backfill_unlinked_members_for_name,
    link_competitor_to_ladder_player,
)
from ladder.models import Player as LadderPlayer


class LadderLinkRule(BaseModel):
    ladder_name: str = Field(..., min_length=1, max_length=150)
    aliases: list[str] = Field(default_factory=list)


class CreateCompetitorRule(BaseModel):
    first_name: str = Field(..., min_length=1, max_length=100)
    last_name: str = Field(default="", max_length=100)
    aliases: list[str] = Field(default_factory=list)
    external_id: str | None = Field(default=None, max_length=100)


class IdentitiesManifestIn(BaseModel):
    link_to_ladder: list[LadderLinkRule] = Field(default_factory=list)
    create_competitors: list[CreateCompetitorRule] = Field(default_factory=list)


def _register_alias_and_backfill(
    competitor: Competitor,
    raw_name: str,
    *,
    external_id: str | None = None,
) -> tuple[bool, int]:
    cleaned = clean_display_name(raw_name)
    norm = normalize_name(cleaned)
    if not norm:
        return False, 0

    ext = external_id.strip() if external_id else None
    existing = CompetitorAlias.objects.filter(
        competitor=competitor,
        normalized_name=norm,
        source=CompetitorAlias.Source.MANUAL,
    ).first()
    created = False
    if existing is None:
        CompetitorAlias.objects.create(
            competitor=competitor,
            raw_name=cleaned[:150],
            normalized_name=norm[:150],
            source=CompetitorAlias.Source.MANUAL,
            external_id=ext,
        )
        created = True
    elif ext and existing.external_id != ext:
        existing.external_id = ext
        existing.save(update_fields=["external_id"])

    backfilled = backfill_unlinked_members_for_name(norm, competitor)
    return created, backfilled


def apply_identities_manifest(
    manifest: IdentitiesManifestIn, *, dry_run: bool = False
) -> dict:
    """
    Idempotently apply a portable, name-based identity mapping manifest:
      1. Link tournament names/aliases to unambiguous ladder.Player records.
      2. Create/reuse verified non-ladder Competitor records + aliases.
    Backfills any existing unlinked DrawEntrantMember rows cleanly.
    """
    stats = {
        "ladder_linked": 0,
        "competitors_created": 0,
        "competitors_reused": 0,
        "aliases_created": 0,
        "members_backfilled": 0,
    }
    warnings: list[str] = []

    with transaction.atomic():
        ladder_by_norm: dict[str, list[LadderPlayer]] = {}
        for lp in (
            LadderPlayer.objects.select_related("user")
            .filter(is_anonymized=False)
            .order_by("id")
        ):
            norm = normalize_name(f"{lp.first_name} {lp.last_name}".strip())
            if norm:
                ladder_by_norm.setdefault(norm, []).append(lp)

        competitors_by_norm: dict[str, list[Competitor]] = {}
        competitors_by_ladder_id: dict[int, Competitor] = {}
        for comp in Competitor.objects.filter(is_anonymized=False).order_by("id"):
            norm = comp.normalized_full_name
            if norm:
                competitors_by_norm.setdefault(norm, []).append(comp)
            if comp.ladder_player_id is not None:
                competitors_by_ladder_id[comp.ladder_player_id] = comp

        # 1. Link rules -> unambiguous ladder.Player
        for rule in manifest.link_to_ladder:
            target_norm = normalize_name(rule.ladder_name)
            matches = ladder_by_norm.get(target_norm, [])
            if len(matches) == 0:
                warnings.append(
                    f"link_to_ladder skipped: no ladder.Player found for {rule.ladder_name!r}."
                )
                continue
            if len(matches) > 1:
                warnings.append(
                    f"link_to_ladder skipped: multiple ladder.Players match {rule.ladder_name!r}."
                )
                continue

            lp = matches[0]
            comp = competitors_by_ladder_id.get(lp.id)
            if comp is None:
                existing_unlinked = [
                    c
                    for c in competitors_by_norm.get(target_norm, [])
                    if c.ladder_player_id is None
                ]
                if len(existing_unlinked) == 1:
                    comp = link_competitor_to_ladder_player(existing_unlinked[0], lp)
                else:
                    comp = Competitor.objects.create(
                        first_name=clean_display_name(lp.first_name),
                        last_name=clean_display_name(lp.last_name),
                        ladder_player=lp,
                        user=lp.user,
                    )
                    stats["competitors_created"] += 1
                    competitors_by_norm.setdefault(comp.normalized_full_name, []).append(comp)
                competitors_by_ladder_id[lp.id] = comp
            else:
                stats["competitors_reused"] += 1

            stats["ladder_linked"] += 1
            names_to_register = [
                f"{clean_display_name(lp.first_name)} {clean_display_name(lp.last_name)}".strip(),
                rule.ladder_name,
                *rule.aliases,
            ]
            for name in names_to_register:
                alias_created, backfilled = _register_alias_and_backfill(comp, name)
                if alias_created:
                    stats["aliases_created"] += 1
                stats["members_backfilled"] += backfilled

        # 2. Explicit non-ladder (or already-ladder-matched) competitor rules
        for rule in manifest.create_competitors:
            first_c = clean_display_name(rule.first_name)
            last_c = clean_display_name(rule.last_name)
            canonical_name = f"{first_c} {last_c}".strip()
            norm = normalize_name(canonical_name)
            ext = rule.external_id.strip() if rule.external_id else None

            comp: Competitor | None = None
            if ext:
                alias_match = (
                    CompetitorAlias.objects.select_related("competitor")
                    .filter(external_id=ext)
                    .first()
                )
                if alias_match and not alias_match.competitor.is_anonymized:
                    comp = alias_match.competitor

            if comp is None:
                existing_comps = competitors_by_norm.get(norm, [])
                if len(existing_comps) == 1:
                    comp = existing_comps[0]
                elif len(existing_comps) > 1:
                    warnings.append(
                        f"create_competitors warning: multiple Competitors match {canonical_name!r}; using #{existing_comps[0].id}."
                    )
                    comp = existing_comps[0]

            if comp is None:
                ladder_matches = ladder_by_norm.get(norm, [])
                if len(ladder_matches) == 1:
                    lp = ladder_matches[0]
                    comp = competitors_by_ladder_id.get(lp.id)
                    if comp is None:
                        comp = Competitor.objects.create(
                            first_name=clean_display_name(lp.first_name),
                            last_name=clean_display_name(lp.last_name),
                            ladder_player=lp,
                            user=lp.user,
                        )
                        competitors_by_ladder_id[lp.id] = comp
                        competitors_by_norm.setdefault(comp.normalized_full_name, []).append(comp)
                        stats["competitors_created"] += 1
                        stats["ladder_linked"] += 1
                    else:
                        stats["competitors_reused"] += 1
                else:
                    comp = Competitor.objects.create(
                        first_name=first_c,
                        last_name=last_c,
                    )
                    competitors_by_norm.setdefault(comp.normalized_full_name, []).append(comp)
                    stats["competitors_created"] += 1
            else:
                stats["competitors_reused"] += 1

            alias_created, backfilled = _register_alias_and_backfill(
                comp, canonical_name, external_id=ext
            )
            if alias_created:
                stats["aliases_created"] += 1
            stats["members_backfilled"] += backfilled

            for alias_name in rule.aliases:
                a_created, a_backfilled = _register_alias_and_backfill(comp, alias_name)
                if a_created:
                    stats["aliases_created"] += 1
                stats["members_backfilled"] += a_backfilled

        if dry_run:
            transaction.set_rollback(True)

    return {"dry_run": dry_run, "stats": stats, "warnings": warnings}
