from dataclasses import dataclass, field
from difflib import SequenceMatcher
import hashlib
import json

from django.db import transaction
from django.utils.text import slugify

from competitions.importers.schemas import (
    CanonicalDrawImport,
    CanonicalEditionImport,
)
from competitions.importers.scores import parse_tennis_score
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
from competitions.normalization import (
    are_nicknames,
    clean_display_name,
    is_bye_label,
    normalize_name,
    split_name,
)
from competitions.services.brookside_2026_tables import (
    BROOKSIDE_2026_YEAR,
    TBC_GRADE,
    get_brookside_2026_tables,
)
from competitions.services.brookside_historic_tables import get_built_in_brookside_tables
from competitions.services.handicap import combine_doubles_grade
from competitions.services.notifications import (
    notify_draws_published,
    notify_tournament_match_decided,
)
from ladder.models import Player as LadderPlayer


@dataclass
class ImportPipelineResult:
    import_run_id: int | None
    dry_run: bool
    status: str
    payload_hash: str
    edition_id: int | None
    stats: dict = field(default_factory=dict)
    warnings: list[str] = field(default_factory=list)
    unresolved_identities: list[dict] = field(default_factory=list)


def _provider_to_alias_source(provider_name: str) -> str:
    p = (provider_name or "").strip().lower()
    if p in {"gsheets", "google_sheets", "sheets"}:
        return CompetitorAlias.Source.GSHEETS
    if p in {"json", "canonical_json"}:
        return CompetitorAlias.Source.JSON
    if p in {"lta", "lta_tournament_software"}:
        return CompetitorAlias.Source.LTA
    return CompetitorAlias.Source.MANUAL


class _IdentityResolver:
    """
    Deterministic 5-step identity resolver. NEVER auto-merges fuzzy matches.
    """

    def __init__(self, import_run: ImportRun, alias_source: str):
        self.import_run = import_run
        self.alias_source = alias_source
        self.stats = {
            "resolved_by_external_id": 0,
            "resolved_by_alias": 0,
            "resolved_by_competitor": 0,
            "auto_linked_from_ladder": 0,
            "unresolved_identities": 0,
        }
        self.unresolved_records: list[dict] = []
        self._unresolved_seen: set[str] = set()
        self._resolved_cache: dict[tuple[str, str | None], Competitor | None] = {}

        # Snapshot existing entities once for fast lookup & candidate suggestion
        self._competitors: list[Competitor] = list(Competitor.objects.all())
        self._competitors_by_id: dict[int, Competitor] = {
            c.id: c for c in self._competitors
        }
        self._competitors_by_norm: dict[str, list[Competitor]] = {}
        self._competitors_by_ladder_id: dict[int, Competitor] = {}
        for c in self._competitors:
            norm = c.normalized_full_name
            if norm:
                self._competitors_by_norm.setdefault(norm, []).append(c)
            if c.ladder_player_id is not None:
                self._competitors_by_ladder_id[c.ladder_player_id] = c

        self._aliases_by_ext: dict[str, list[Competitor]] = {}
        self._aliases_by_norm: dict[str, list[Competitor]] = {}
        for alias in CompetitorAlias.objects.select_related("competitor"):
            if alias.external_id:
                self._aliases_by_ext.setdefault(alias.external_id.strip(), []).append(
                    alias.competitor
                )
            if alias.normalized_name:
                self._aliases_by_norm.setdefault(alias.normalized_name, []).append(
                    alias.competitor
                )

        self._ladder_players: list[LadderPlayer] = list(
            LadderPlayer.objects.filter(is_anonymized=False)
        )
        self._ladder_by_norm: dict[str, list[LadderPlayer]] = {}
        for lp in self._ladder_players:
            norm = normalize_name(f"{lp.first_name} {lp.last_name}".strip())
            if norm:
                self._ladder_by_norm.setdefault(norm, []).append(lp)

    def _dedupe_competitors(self, items: list[Competitor]) -> list[Competitor]:
        seen: dict[int, Competitor] = {}
        for c in items:
            seen[c.id] = c
        return list(seen.values())

    def _suggest_candidates(self, raw_name: str, norm_name: str) -> list[dict]:
        first_q, last_q = split_name(raw_name)
        first_q_norm = normalize_name(first_q)
        last_q_norm = normalize_name(last_q)

        scored: list[tuple[float, dict]] = []

        # Score existing Competitors
        for comp in self._competitors:
            if comp.is_anonymized:
                continue
            cand_norm = comp.normalized_full_name
            if not cand_norm:
                continue
            ratio = SequenceMatcher(None, norm_name, cand_norm).ratio()
            c_first = normalize_name(comp.first_name)
            c_last = normalize_name(comp.last_name)
            reasons = []
            score = ratio

            if last_q_norm and c_last and last_q_norm == c_last:
                score += 0.25
                reasons.append("exact_surname")
            if first_q_norm and c_first and are_nicknames(first_q_norm, c_first):
                score += 0.25
                reasons.append("nickname_match")
            elif first_q_norm and c_first and (
                c_first.startswith(first_q_norm) or first_q_norm.startswith(c_first)
            ):
                score += 0.1
                reasons.append("first_prefix")

            if score >= 0.55 or reasons:
                scored.append(
                    (
                        min(round(score, 3), 1.0),
                        {
                            "kind": "competitor",
                            "competitor_id": comp.id,
                            "ladder_player_id": comp.ladder_player_id,
                            "name": f"{comp.first_name} {comp.last_name}".strip(),
                            "score": min(round(score, 3), 1.0),
                            "reasons": reasons or ["fuzzy_name"],
                        },
                    )
                )

        # Also score unlinked Ladder Players
        for lp in self._ladder_players:
            if lp.id in self._competitors_by_ladder_id:
                continue
            full = f"{lp.first_name} {lp.last_name}".strip()
            cand_norm = normalize_name(full)
            if not cand_norm:
                continue
            ratio = SequenceMatcher(None, norm_name, cand_norm).ratio()
            l_first = normalize_name(lp.first_name)
            l_last = normalize_name(lp.last_name)
            reasons = []
            score = ratio

            if last_q_norm and l_last and last_q_norm == l_last:
                score += 0.25
                reasons.append("exact_surname")
            if first_q_norm and l_first and are_nicknames(first_q_norm, l_first):
                score += 0.25
                reasons.append("nickname_match")

            if score >= 0.55 or reasons:
                scored.append(
                    (
                        min(round(score, 3), 1.0),
                        {
                            "kind": "ladder_player",
                            "competitor_id": None,
                            "ladder_player_id": lp.id,
                            "name": full,
                            "score": min(round(score, 3), 1.0),
                            "reasons": reasons or ["fuzzy_name"],
                        },
                    )
                )

        scored.sort(key=lambda item: (-item[0], item[1]["name"]))
        return [item[1] for item in scored[:5]]

    def resolve(
        self, raw_name: str, external_id: str | None = None
    ) -> Competitor | None:
        cleaned = clean_display_name(raw_name)
        norm = normalize_name(cleaned)
        ext = external_id.strip() if external_id else None
        if not norm:
            return None

        cache_key = (norm, ext)
        if cache_key in self._resolved_cache:
            return self._resolved_cache[cache_key]

        # 1. Exact CompetitorAlias.external_id
        if ext:
            ext_matches = self._dedupe_competitors(self._aliases_by_ext.get(ext, []))
            if len(ext_matches) == 1:
                self.stats["resolved_by_external_id"] += 1
                self._resolved_cache[cache_key] = ext_matches[0]
                return ext_matches[0]

        # 2. Exact normalized CompetitorAlias.normalized_name
        alias_matches = self._dedupe_competitors(self._aliases_by_norm.get(norm, []))
        if len(alias_matches) == 1:
            self.stats["resolved_by_alias"] += 1
            self._resolved_cache[cache_key] = alias_matches[0]
            return alias_matches[0]

        # 3. Exact normalized Competitor full name (only if unambiguous)
        comp_matches = self._dedupe_competitors(self._competitors_by_norm.get(norm, []))
        if len(comp_matches) == 1:
            self.stats["resolved_by_competitor"] += 1
            self._resolved_cache[cache_key] = comp_matches[0]
            return comp_matches[0]

        # 4. Exact unambiguous match against existing ladder.Player
        ladder_matches = self._ladder_by_norm.get(norm, [])
        if len(ladder_matches) == 1 and len(comp_matches) == 0 and len(alias_matches) == 0:
            lp = ladder_matches[0]
            comp = self._competitors_by_ladder_id.get(lp.id)
            if comp is None:
                comp = Competitor.objects.create(
                    first_name=clean_display_name(lp.first_name),
                    last_name=clean_display_name(lp.last_name),
                    ladder_player=lp,
                    user=lp.user,
                )
                self._competitors.append(comp)
                self._competitors_by_id[comp.id] = comp
                self._competitors_by_norm.setdefault(comp.normalized_full_name, []).append(
                    comp
                )
                self._competitors_by_ladder_id[lp.id] = comp

            CompetitorAlias.objects.get_or_create(
                competitor=comp,
                normalized_name=norm,
                source=self.alias_source,
                defaults={"raw_name": cleaned, "external_id": ext},
            )
            self._aliases_by_norm.setdefault(norm, []).append(comp)
            if ext:
                self._aliases_by_ext.setdefault(ext, []).append(comp)
            self.stats["auto_linked_from_ladder"] += 1
            self._resolved_cache[cache_key] = comp
            return comp

        # 5. Unresolved -> stage in UnresolvedIdentity with top fuzzy suggestions
        if norm not in self._unresolved_seen:
            self._unresolved_seen.add(norm)
            candidates = self._suggest_candidates(cleaned, norm)
            UnresolvedIdentity.objects.create(
                import_run=self.import_run,
                raw_name=cleaned,
                normalized_name=norm,
                suggested_candidates_json=candidates,
                status=UnresolvedIdentity.Status.PENDING,
            )
            self.stats["unresolved_identities"] += 1
            self.unresolved_records.append(
                {
                    "raw_name": cleaned,
                    "normalized_name": norm,
                    "suggested_candidates": candidates,
                }
            )

        self._resolved_cache[cache_key] = None
        return None


def _build_edition_rating_lookup(
    edition: CompetitionEdition,
) -> tuple[dict[tuple[str, int], str], dict[tuple[int, int], str]]:
    single_grades: dict[tuple[str, int], str] = {}
    mixed_grades: dict[tuple[int, int], str] = {}
    for r in EditionRating.objects.filter(edition=edition):
        if r.category == EditionRating.Category.MIXED:
            if r.competitor_a_id and r.competitor_b_id:
                low_id, high_id = sorted((r.competitor_a_id, r.competitor_b_id))
                mixed_grades[(low_id, high_id)] = r.grade
        elif r.competitor_id:
            single_grades[(r.category, r.competitor_id)] = r.grade
    return single_grades, mixed_grades


def _hydrate_draw_entrant_grades(
    *,
    edition: CompetitionEdition,
    draw: Draw,
    entrants: list[DrawEntrant],
    single_grades: dict[tuple[str, int], str],
    mixed_grades: dict[tuple[int, int], str],
) -> int:
    """
    When an edition has a HandicapRuleSet and an entrant has blank effective_grade
    (e.g. imported from a bracket PDF without grade labels), derive effective_grade
    deterministically from EditionRating + Table 3 (or standalone Mixed rating).
    """
    ruleset = edition.handicap_ruleset
    if ruleset is None:
        return 0

    if draw.gender_category not in {
        Draw.GenderCategory.MEN,
        Draw.GenderCategory.WOMEN,
        Draw.GenderCategory.MIXED,
    }:
        return 0

    hydrated = 0
    for entrant in entrants:
        if entrant.is_bye or entrant.effective_grade:
            continue

        comp_ids = [
            m.competitor_id
            for m in entrant.members.order_by("slot")
            if m.competitor_id is not None
        ]

        if draw.gender_category == Draw.GenderCategory.MIXED:
            if len(comp_ids) == 2:
                low_id, high_id = sorted((comp_ids[0], comp_ids[1]))
                grade = mixed_grades.get((low_id, high_id), TBC_GRADE)
            else:
                grade = TBC_GRADE
        elif draw.is_doubles:
            if len(comp_ids) == 2:
                g1 = single_grades.get((draw.gender_category, comp_ids[0]), TBC_GRADE)
                g2 = single_grades.get((draw.gender_category, comp_ids[1]), TBC_GRADE)
                grade = combine_doubles_grade(g1, g2, ruleset)
            else:
                grade = TBC_GRADE
        else:
            grade = (
                single_grades.get((draw.gender_category, comp_ids[0]), TBC_GRADE)
                if comp_ids
                else TBC_GRADE
            )

        entrant.effective_grade = grade
        entrant.save(update_fields=["effective_grade"])
        hydrated += 1
    return hydrated


def run_import(
    payload: CanonicalEditionImport | CanonicalDrawImport,
    *,
    provider_name: str,
    source_ref: str = "",
    dry_run: bool = False,
    force_draft: bool = False,
) -> ImportPipelineResult:
    """
    Transactional, idempotent ingestion pipeline.
    When dry_run=True, executes the full pipeline inside transaction.atomic()
    and rolls back cleanly so the database is untouched while returning full
    stats, warnings, and unresolved identity suggestions.
    """
    edition_payload = (
        payload.to_edition_import()
        if isinstance(payload, CanonicalDrawImport)
        else payload
    )

    serialized = edition_payload.model_dump(mode="json")
    canonical_bytes = json.dumps(serialized, sort_keys=True, ensure_ascii=True).encode(
        "utf-8"
    )
    payload_hash = hashlib.sha256(canonical_bytes).hexdigest()

    warnings: list[str] = []
    stats = {
        "draws_created": 0,
        "draws_updated": 0,
        "entrants_created": 0,
        "entrants_updated": 0,
        "rounds_created": 0,
        "rounds_updated": 0,
        "matches_created": 0,
        "matches_updated": 0,
        "ratings_upserted": 0,
        "ratings_skipped_unresolved": 0,
        "grades_hydrated": 0,
    }

    with transaction.atomic():
        import_run = ImportRun.objects.create(
            provider=provider_name,
            source_ref=source_ref[:255],
            dry_run=dry_run,
            status=ImportRun.Status.PENDING,
            payload_hash=payload_hash,
            raw_payload_json=serialized,
        )

        try:
            comp_meta = edition_payload.competition
            competition, _ = Competition.objects.update_or_create(
                slug=comp_meta.slug,
                defaults={
                    "name": comp_meta.name,
                    "description": comp_meta.description,
                    "competition_type": comp_meta.competition_type,
                    "accent_color": comp_meta.accent_color,
                },
            )

            ed_meta = edition_payload.edition
            ruleset = None
            if ed_meta.handicap_ruleset_year is not None:
                rs_qs = HandicapRuleSet.objects.filter(
                    year=ed_meta.handicap_ruleset_year
                )
                if ed_meta.handicap_ruleset_name:
                    rs_qs = rs_qs.filter(name=ed_meta.handicap_ruleset_name)
                ruleset = rs_qs.first()
                if (
                    not ed_meta.handicap_ruleset_name
                ):
                    tables = (
                        get_brookside_2026_tables()
                        if ed_meta.handicap_ruleset_year == BROOKSIDE_2026_YEAR
                        else get_built_in_brookside_tables(ed_meta.handicap_ruleset_year)
                    )
                    needs_refresh = tables is not None and (
                        ruleset is None
                        or (
                            ruleset.name == tables["name"]
                            and "A*:A*" not in (ruleset.doubles_combined_table_json or {})
                        )
                    )
                    if needs_refresh and tables is not None:
                        ruleset, _ = HandicapRuleSet.objects.update_or_create(
                            name=tables["name"],
                            year=tables["year"],
                            defaults={
                                "men_mixed_table_json": tables["men_mixed_table_json"],
                                "women_table_json": tables["women_table_json"],
                                "doubles_combined_table_json": tables[
                                    "doubles_combined_table_json"
                                ],
                                "mixed_uses_women_table": bool(
                                    tables.get("mixed_uses_women_table", False)
                                ),
                                "notes": tables.get("notes", ""),
                            },
                        )
                if ruleset is None:
                    warnings.append(
                        f"Requested HandicapRuleSet (year={ed_meta.handicap_ruleset_year}) not found."
                    )

            ed_slug = ed_meta.slug or str(ed_meta.year)
            ed_name = ed_meta.name or f"{competition.name} {ed_meta.year}"
            edition_defaults = {
                "slug": ed_slug,
                "name": ed_name,
                "start_date": ed_meta.start_date,
                "end_date": ed_meta.end_date,
                "status": ed_meta.status,
                "is_public": False if force_draft else ed_meta.is_public,
            }
            if ed_meta.notes:
                edition_defaults["notes"] = ed_meta.notes
            if ed_meta.finals_day_notes:
                edition_defaults["finals_day_notes"] = ed_meta.finals_day_notes
            if ruleset is not None:
                edition_defaults["handicap_ruleset"] = ruleset

            edition, _ = CompetitionEdition.objects.update_or_create(
                competition=competition,
                year=ed_meta.year,
                defaults=edition_defaults,
            )
            import_run.edition = edition

            existing_draws_notified = {
                d_slug: bool(pub_at)
                for d_slug, pub_at in Draw.objects.filter(
                    edition=edition
                ).values_list("slug", "published_notified_at")
            }
            existing_match_winners = {
                (d_slug, src_key): w_id
                for d_slug, src_key, w_id in TournamentMatch.objects.filter(
                    draw__edition=edition
                ).values_list("draw__slug", "source_key", "winner_id")
            }
            imported_matches_by_draw_slug: dict[str, list[TournamentMatch]] = {}

            resolver = _IdentityResolver(
                import_run=import_run,
                alias_source=_provider_to_alias_source(provider_name),
            )

            # 1. Upsert EditionRatings (optional)
            for rating_in in edition_payload.ratings:
                grade = rating_in.grade.strip().upper().replace(" ", "")
                if grade not in EditionRating.Grade.values:
                    warnings.append(
                        f"Invalid rating grade {rating_in.grade!r} for {rating_in.members}; defaulting to TBC."
                    )
                    grade = EditionRating.Grade.TBC

                if rating_in.category == "mixed":
                    if len(rating_in.members) != 2:
                        warnings.append(
                            f"Mixed rating skipped: expected 2 members, got {rating_in.members!r}."
                        )
                        stats["ratings_skipped_unresolved"] += 1
                        continue
                    ext_0 = (
                        rating_in.external_ids[0]
                        if len(rating_in.external_ids) > 0
                        else None
                    )
                    ext_1 = (
                        rating_in.external_ids[1]
                        if len(rating_in.external_ids) > 1
                        else None
                    )
                    comp_a = resolver.resolve(rating_in.members[0], external_id=ext_0)
                    comp_b = resolver.resolve(rating_in.members[1], external_id=ext_1)
                    if comp_a is None or comp_b is None:
                        warnings.append(
                            f"Mixed rating skipped until identities resolved: {rating_in.members!r}."
                        )
                        stats["ratings_skipped_unresolved"] += 1
                        continue
                    if comp_a.id == comp_b.id:
                        warnings.append(
                            f"Mixed rating skipped: duplicate competitor for {rating_in.members!r}."
                        )
                        stats["ratings_skipped_unresolved"] += 1
                        continue
                    low_c, high_c = (
                        (comp_a, comp_b) if comp_a.id < comp_b.id else (comp_b, comp_a)
                    )
                    EditionRating.objects.update_or_create(
                        edition=edition,
                        category=EditionRating.Category.MIXED,
                        competitor_a=low_c,
                        competitor_b=high_c,
                        defaults={"grade": grade, "notes": rating_in.notes},
                    )
                    stats["ratings_upserted"] += 1
                else:
                    ext_0 = (
                        rating_in.external_ids[0]
                        if len(rating_in.external_ids) > 0
                        else None
                    )
                    comp = resolver.resolve(rating_in.members[0], external_id=ext_0)
                    if comp is None:
                        warnings.append(
                            f"{rating_in.category.title()} rating skipped until identity resolved: {rating_in.members[0]!r}."
                        )
                        stats["ratings_skipped_unresolved"] += 1
                        continue
                    EditionRating.objects.update_or_create(
                        edition=edition,
                        category=rating_in.category,
                        competitor=comp,
                        defaults={"grade": grade, "notes": rating_in.notes},
                    )
                    stats["ratings_upserted"] += 1

            # 2. Upsert Draws (main draws first so plate parent_draw_slug resolves cleanly)
            single_grades, mixed_grades = _build_edition_rating_lookup(edition)
            sorted_draws = sorted(
                edition_payload.draws, key=lambda d: (1 if d.is_plate else 0, d.slug)
            )
            draws_by_slug: dict[str, Draw] = {}

            for draw_in in sorted_draws:
                parent_draw = None
                if draw_in.parent_draw_slug:
                    parent_draw = draws_by_slug.get(
                        draw_in.parent_draw_slug
                    ) or Draw.objects.filter(
                        edition=edition, slug=draw_in.parent_draw_slug
                    ).first()
                    if parent_draw is None:
                        warnings.append(
                            f"Draw '{draw_in.slug}' references unknown parent_draw_slug '{draw_in.parent_draw_slug}'."
                        )

                draw_slug = draw_in.slug or slugify(draw_in.name)
                draw, draw_created = Draw.objects.update_or_create(
                    edition=edition,
                    slug=draw_slug,
                    defaults={
                        "name": draw_in.name,
                        "gender_category": draw_in.gender_category,
                        "is_doubles": draw_in.is_doubles,
                        "draw_format": draw_in.draw_format,
                        "draw_size": draw_in.draw_size,
                        "is_plate": draw_in.is_plate,
                        "parent_draw": parent_draw,
                        "source_key": draw_in.source_key,
                    },
                )
                draws_by_slug[draw.slug] = draw
                if draw_created:
                    stats["draws_created"] += 1
                else:
                    stats["draws_updated"] += 1

                # 2a. Upsert Entrants & Members
                entrants_by_key: dict[str, DrawEntrant] = {}
                for ent_in in draw_in.entrants:
                    cleaned_members = [
                        clean_display_name(m)
                        for m in ent_in.members
                        if clean_display_name(m)
                    ]
                    is_bye = bool(
                        ent_in.is_bye
                        or is_bye_label(ent_in.raw_label)
                        or (
                            len(cleaned_members) == 1
                            and is_bye_label(cleaned_members[0])
                        )
                    )
                    raw_label = (
                        clean_display_name(ent_in.raw_label)
                        or ("BYE" if is_bye else " & ".join(cleaned_members))
                    )

                    entrant, ent_created = DrawEntrant.objects.update_or_create(
                        draw=draw,
                        source_key=ent_in.key,
                        defaults={
                            "seed": ent_in.seed,
                            "effective_grade": ent_in.effective_grade.strip().upper(),
                            "is_bye": is_bye,
                            "raw_label": raw_label[:255],
                        },
                    )
                    entrants_by_key[ent_in.key] = entrant
                    if ent_created:
                        stats["entrants_created"] += 1
                    else:
                        stats["entrants_updated"] += 1

                    if is_bye:
                        DrawEntrantMember.objects.filter(entrant=entrant).delete()
                    else:
                        kept_slots: set[int] = set()
                        for slot_idx, raw_member in enumerate(
                            cleaned_members[:2], start=1
                        ):
                            ext_id = (
                                ent_in.external_ids[slot_idx - 1]
                                if len(ent_in.external_ids) >= slot_idx
                                else None
                            )
                            comp = resolver.resolve(raw_member, external_id=ext_id)
                            DrawEntrantMember.objects.update_or_create(
                                entrant=entrant,
                                slot=slot_idx,
                                defaults={
                                    "competitor": comp,
                                    "raw_name": raw_member[:150],
                                },
                            )
                            kept_slots.add(slot_idx)
                        DrawEntrantMember.objects.filter(entrant=entrant).exclude(
                            slot__in=kept_slots
                        ).delete()

                    entrant.recompute_pair_key(save=True)

                stats["grades_hydrated"] += _hydrate_draw_entrant_grades(
                    edition=edition,
                    draw=draw,
                    entrants=list(entrants_by_key.values()),
                    single_grades=single_grades,
                    mixed_grades=mixed_grades,
                )

                # 2b. Upsert Rounds
                rounds_by_num: dict[int, Round] = {}
                for round_in in draw_in.rounds:
                    rnd, rnd_created = Round.objects.update_or_create(
                        draw=draw,
                        round_number=round_in.round_number,
                        defaults={
                            "name": round_in.name,
                            "deadline_date": round_in.deadline_date,
                        },
                    )
                    rounds_by_num[round_in.round_number] = rnd
                    if rnd_created:
                        stats["rounds_created"] += 1
                    else:
                        stats["rounds_updated"] += 1

                # 2c. Upsert Matches (Pass 1: core fields)
                matches_by_key: dict[str, TournamentMatch] = {}
                for match_in in draw_in.matches:
                    rnd = rounds_by_num.get(match_in.round_number)
                    if rnd is None:
                        rnd, rnd_created = Round.objects.update_or_create(
                            draw=draw,
                            round_number=match_in.round_number,
                            defaults={"name": f"Round {match_in.round_number}"},
                        )
                        rounds_by_num[match_in.round_number] = rnd
                        if rnd_created:
                            stats["rounds_created"] += 1
                        else:
                            stats["rounds_updated"] += 1

                    ent_a = (
                        entrants_by_key.get(match_in.entrant_a_key)
                        if match_in.entrant_a_key
                        else None
                    )
                    ent_b = (
                        entrants_by_key.get(match_in.entrant_b_key)
                        if match_in.entrant_b_key
                        else None
                    )
                    winner = (
                        entrants_by_key.get(match_in.winner_key)
                        if match_in.winner_key
                        else None
                    )

                    winner_side = None
                    if winner is not None:
                        if ent_a is not None and winner.id == ent_a.id:
                            winner_side = "a"
                        elif ent_b is not None and winner.id == ent_b.id:
                            winner_side = "b"
                        else:
                            warnings.append(
                                f"Draw '{draw.slug}' match '{match_in.source_key}': "
                                "winner_key does not match entrant_a_key or entrant_b_key."
                            )

                    is_bye_match = bool(
                        (ent_a and ent_a.is_bye) or (ent_b and ent_b.is_bye)
                    )
                    parsed_score = parse_tennis_score(
                        raw_score=match_in.raw_score,
                        winner_side=winner_side,
                        explicit_outcome_type=match_in.outcome_type,
                        is_bye_match=is_bye_match,
                    )
                    for w in parsed_score.warnings:
                        warnings.append(
                            f"Draw '{draw.slug}' match '{match_in.source_key}': {w}"
                        )

                    match_obj, m_created = TournamentMatch.objects.update_or_create(
                        draw=draw,
                        source_key=match_in.source_key,
                        defaults={
                            "round": rnd,
                            "position_in_round": match_in.position_in_round,
                            "entrant_a": ent_a,
                            "entrant_b": ent_b,
                            "winner": winner,
                            "outcome_type": parsed_score.outcome_type,
                            "sets_json": parsed_score.sets,
                            "raw_score": (match_in.raw_score or "")[:150],
                            "played_at": match_in.played_at,
                            "notes": match_in.notes,
                        },
                    )
                    matches_by_key[match_in.source_key] = match_obj
                    if m_created:
                        stats["matches_created"] += 1
                    else:
                        stats["matches_updated"] += 1

                # 2d. Pass 2: Wire source_match_a / source_match_b & detect bracket anomalies
                for match_in in draw_in.matches:
                    match_obj = matches_by_key[match_in.source_key]
                    src_a = (
                        matches_by_key.get(match_in.source_match_a_key)
                        if match_in.source_match_a_key
                        else None
                    )
                    src_b = (
                        matches_by_key.get(match_in.source_match_b_key)
                        if match_in.source_match_b_key
                        else None
                    )

                    if match_in.source_match_a_key and src_a is None:
                        warnings.append(
                            f"Draw '{draw.slug}' match '{match_in.source_key}': "
                            f"unknown source_match_a_key '{match_in.source_match_a_key}'."
                        )
                    if match_in.source_match_b_key and src_b is None:
                        warnings.append(
                            f"Draw '{draw.slug}' match '{match_in.source_key}': "
                            f"unknown source_match_b_key '{match_in.source_match_b_key}'."
                        )

                    changed_fields = []
                    if match_obj.source_match_a_id != (src_a.id if src_a else None):
                        match_obj.source_match_a = src_a
                        changed_fields.append("source_match_a")
                    if match_obj.source_match_b_id != (src_b.id if src_b else None):
                        match_obj.source_match_b = src_b
                        changed_fields.append("source_match_b")
                    if changed_fields:
                        match_obj.save(update_fields=changed_fields)

                    # Bracket anomaly detection (log warning, never crash)
                    if (
                        src_a is not None
                        and src_a.winner_id is not None
                        and match_obj.entrant_a_id is not None
                        and src_a.winner_id != match_obj.entrant_a_id
                    ):
                        warnings.append(
                            f"Bracket anomaly in '{draw.slug}' match '{match_obj.source_key}': "
                            f"source_match_a '{src_a.source_key}' winner "
                            f"({src_a.winner.raw_label!r}) differs from entrant_a "
                            f"({match_obj.entrant_a.raw_label!r})."
                        )
                    if (
                        src_b is not None
                        and src_b.winner_id is not None
                        and match_obj.entrant_b_id is not None
                        and src_b.winner_id != match_obj.entrant_b_id
                    ):
                        warnings.append(
                            f"Bracket anomaly in '{draw.slug}' match '{match_obj.source_key}': "
                            f"source_match_b '{src_b.source_key}' winner "
                            f"({src_b.winner.raw_label!r}) differs from entrant_b "
                            f"({match_obj.entrant_b.raw_label!r})."
                        )

                # 2e. Champion & Runner-up (explicit Roll-of-Honour OR inferred from Final)
                champ = (
                    entrants_by_key.get(draw_in.champion_key)
                    if draw_in.champion_key
                    else None
                )
                runner_up = (
                    entrants_by_key.get(draw_in.runner_up_key)
                    if draw_in.runner_up_key
                    else None
                )
                if (champ is None or runner_up is None) and rounds_by_num:
                    max_rn = max(rounds_by_num.keys())
                    final_matches = [
                        m
                        for m in matches_by_key.values()
                        if m.round.round_number == max_rn
                    ]
                    if len(final_matches) == 1:
                        final_m = final_matches[0]
                        if champ is None and final_m.winner is not None:
                            champ = final_m.winner
                        if runner_up is None and final_m.winner is not None:
                            if (
                                final_m.entrant_a_id
                                and final_m.winner_id == final_m.entrant_a_id
                            ):
                                runner_up = final_m.entrant_b
                            elif (
                                final_m.entrant_b_id
                                and final_m.winner_id == final_m.entrant_b_id
                            ):
                                runner_up = final_m.entrant_a

                draw_updates = []
                if champ is not None and draw.champion_entrant_id != champ.id:
                    draw.champion_entrant = champ
                    draw_updates.append("champion_entrant")
                if runner_up is not None and draw.runner_up_entrant_id != runner_up.id:
                    draw.runner_up_entrant = runner_up
                    draw_updates.append("runner_up_entrant")
                if draw_updates:
                    draw.save(update_fields=draw_updates)

                imported_matches_by_draw_slug[draw.slug] = list(
                    matches_by_key.values()
                )

            if not dry_run:
                notify_draws_published(edition)
                for d_slug, draw_matches in imported_matches_by_draw_slug.items():
                    if not existing_draws_notified.get(d_slug, False):
                        continue
                    for match_obj in draw_matches:
                        prev_w = existing_match_winners.get(
                            (d_slug, match_obj.source_key)
                        )
                        if (
                            match_obj.winner_id is not None
                            and match_obj.outcome_type
                            != TournamentMatch.OutcomeType.BYE
                            and match_obj.winner_id != prev_w
                        ):
                            notify_tournament_match_decided(
                                match_obj,
                                prev_winner_id=prev_w,
                            )

            stats.update(resolver.stats)
            import_run.status = ImportRun.Status.SUCCEEDED
            import_run.warnings_json = warnings
            import_run.stats_json = stats
            import_run.save(
                update_fields=["edition", "status", "warnings_json", "stats_json"]
            )

            result = ImportPipelineResult(
                import_run_id=None if dry_run else import_run.id,
                dry_run=dry_run,
                status=ImportRun.Status.SUCCEEDED,
                payload_hash=payload_hash,
                edition_id=None if dry_run else edition.id,
                stats=stats,
                warnings=warnings,
                unresolved_identities=resolver.unresolved_records,
            )

            if dry_run:
                transaction.set_rollback(True)

            return result
        except Exception:
            if dry_run:
                transaction.set_rollback(True)
            raise
