import csv
from difflib import SequenceMatcher
import io
import re

from django.db import transaction
from django.db.models import Q

from competitions.models import (
    CompetitionEdition,
    Competitor,
    CompetitorAlias,
    Draw,
    DrawEntrant,
    DrawEntrantMember,
    EditionRating,
    TournamentMatch,
)
from competitions.normalization import (
    are_nicknames,
    clean_display_name,
    normalize_name,
    split_doubles_label,
    split_name,
)
from competitions.services.brookside_2026_tables import TBC_GRADE
from competitions.services.handicap_engine import (
    is_tbc_competitor,
    normalize_historical_grade,
    suggest_doubles_grade,
)
from ladder.models import League, Player as LadderPlayer, Season

CANONICAL_EVENTS: dict[str, dict] = {
    "mens_singles": {
        "slug": "mens-singles",
        "name": "Men's Singles",
        "gender_category": Draw.GenderCategory.MEN,
        "is_doubles": False,
        "rating_category": EditionRating.Category.MEN,
    },
    "womens_singles": {
        "slug": "womens-singles",
        "name": "Women's Singles",
        "gender_category": Draw.GenderCategory.WOMEN,
        "is_doubles": False,
        "rating_category": EditionRating.Category.WOMEN,
    },
    "mens_doubles": {
        "slug": "mens-doubles",
        "name": "Men's Doubles",
        "gender_category": Draw.GenderCategory.MEN,
        "is_doubles": True,
        "rating_category": EditionRating.Category.MEN,
    },
    "womens_doubles": {
        "slug": "womens-doubles",
        "name": "Women's Doubles",
        "gender_category": Draw.GenderCategory.WOMEN,
        "is_doubles": True,
        "rating_category": EditionRating.Category.WOMEN,
    },
    "mixed_doubles": {
        "slug": "mixed-doubles",
        "name": "Mixed Doubles",
        "gender_category": Draw.GenderCategory.MIXED,
        "is_doubles": True,
        "rating_category": EditionRating.Category.MIXED,
    },
}

_TEAM_DIGIT_RE = re.compile(r"\b([1-6])(?:st|nd|rd|th)?\b", re.IGNORECASE)


def normalize_csv_person_name(raw: str | None) -> str:
    """Handle 'Last, First' as well as standard 'First Last' formatting."""
    cleaned = clean_display_name(raw)
    if not cleaned:
        return ""
    if "," in cleaned:
        parts = [clean_display_name(p) for p in cleaned.split(",", 1)]
        if len(parts) == 2 and parts[0] and parts[1]:
            return f"{parts[1]} {parts[0]}".strip()
    return cleaned


def parse_team_tier(raw: str | None) -> int | None:
    if not raw:
        return None
    cleaned = clean_display_name(raw).lower()
    if not cleaned:
        return None
    if any(tok in cleaned for tok in ("social", "non-team", "non team", "none", "n/a")):
        return 0
    m = _TEAM_DIGIT_RE.search(cleaned)
    if m:
        return int(m.group(1))
    return None


def detect_csv_columns(headers: list[str], is_doubles: bool) -> dict[str, str | None]:
    """Heuristically guess CSV column mapping for ClubSolution and custom spreadsheets."""
    norm_headers = [(h, h.strip().lower()) for h in headers if h and h.strip()]

    def find_col(patterns: list[str], exclude: list[str] | None = None) -> str | None:
        excl = exclude or []
        for orig, low in norm_headers:
            if any(ex in low for ex in excl):
                continue
            for pat in patterns:
                if pat in low:
                    return orig
        return None

    first_col = find_col(
        ["first name", "firstname", "forename", "given name", "player 1 first"],
        exclude=["partner", "player 2", "p2"],
    )
    last_col = find_col(
        ["last name", "lastname", "surname", "family name", "player 1 last"],
        exclude=["partner", "player 2", "p2"],
    )
    name_col = None
    if not (first_col and last_col):
        name_col = find_col(
            ["player 1", "entrant", "member", "competitor", "full name", "player name", "name"],
            exclude=["partner", "player 2", "p2", "event", "competition", "team", "club", "first", "last"],
        )
        if name_col is None:
            name_col = find_col(
                ["player", "name"],
                exclude=["partner", "player 2", "p2", "event", "competition", "team", "club"],
            )

    partner_first_col = None
    partner_last_col = None
    partner_name_col = None
    if is_doubles:
        partner_first_col = find_col(
            ["partner first", "player 2 first", "p2 first"],
        )
        partner_last_col = find_col(
            ["partner last", "partner surname", "player 2 last", "p2 last"],
        )
        if not (partner_first_col and partner_last_col):
            partner_name_col = find_col(
                ["partner name", "partner", "player 2", "p2"],
                exclude=["email", "phone", "mobile", "first", "last"],
            )

    email_col = find_col(
        ["email", "e-mail"],
        exclude=["partner", "player 2", "p2"],
    )
    partner_email_col = (
        find_col(["partner email", "player 2 email", "p2 email"])
        if is_doubles
        else None
    )
    team_col = find_col(["team", "squad", "club team"])
    grade_col = find_col(["grade", "rating", "handicap"])
    notes_col = find_col(["note", "comment", "remarks"])

    return {
        "name_col": name_col,
        "first_name_col": first_col,
        "last_name_col": last_col,
        "partner_name_col": partner_name_col,
        "partner_first_col": partner_first_col,
        "partner_last_col": partner_last_col,
        "email_col": email_col,
        "partner_email_col": partner_email_col,
        "team_col": team_col,
        "grade_col": grade_col,
        "notes_col": notes_col,
    }


class _PeopleSnapshot:
    """In-memory snapshot of Competitors, Aliases, and Ladder Players for fast matching."""

    def __init__(self):
        self.competitors = list(
            Competitor.objects.filter(is_anonymized=False).select_related("user", "ladder_player__user")
        )
        self.comp_by_id: dict[int, Competitor] = {c.id: c for c in self.competitors}
        self.comp_by_norm: dict[str, list[Competitor]] = {}
        self.comp_by_ladder_id: dict[int, Competitor] = {}
        self.comp_by_email: dict[str, list[Competitor]] = {}

        for c in self.competitors:
            if is_tbc_competitor(c):
                continue
            norm = c.normalized_full_name
            if norm:
                self.comp_by_norm.setdefault(norm, []).append(c)
            if c.ladder_player_id is not None:
                self.comp_by_ladder_id[c.ladder_player_id] = c
            emails = set()
            if c.user and c.user.email:
                emails.add(c.user.email.strip().lower())
            if c.ladder_player and c.ladder_player.user and c.ladder_player.user.email:
                emails.add(c.ladder_player.user.email.strip().lower())
            for em in emails:
                self.comp_by_email.setdefault(em, []).append(c)

        self.aliases_by_norm: dict[str, list[Competitor]] = {}
        for alias in CompetitorAlias.objects.select_related("competitor"):
            if alias.competitor.is_anonymized or is_tbc_competitor(alias.competitor):
                continue
            if alias.normalized_name:
                self.aliases_by_norm.setdefault(alias.normalized_name, []).append(
                    alias.competitor
                )

        self.ladder_players = list(
            LadderPlayer.objects.filter(is_anonymized=False).select_related("user")
        )
        self.lp_by_id: dict[int, LadderPlayer] = {lp.id: lp for lp in self.ladder_players}
        self.lp_by_norm: dict[str, list[LadderPlayer]] = {}
        self.lp_by_email: dict[str, list[LadderPlayer]] = {}
        for lp in self.ladder_players:
            norm = normalize_name(f"{lp.first_name} {lp.last_name}".strip())
            if norm:
                self.lp_by_norm.setdefault(norm, []).append(lp)
            if lp.user and lp.user.email:
                self.lp_by_email.setdefault(lp.user.email.strip().lower(), []).append(lp)

    @staticmethod
    def _dedupe_comps(items: list[Competitor]) -> list[Competitor]:
        seen: dict[int, Competitor] = {}
        for item in items:
            seen[item.id] = item
        return list(seen.values())

    def suggest_candidates(self, raw_name: str, limit: int = 5) -> list[dict]:
        norm_q = normalize_name(raw_name)
        first_q, last_q = split_name(raw_name)
        first_q_norm = normalize_name(first_q)
        last_q_norm = normalize_name(last_q)
        if not norm_q:
            return []

        scored: list[tuple[float, dict]] = []
        for comp in self.competitors:
            if is_tbc_competitor(comp):
                continue
            cand_norm = comp.normalized_full_name
            if not cand_norm:
                continue
            ratio = SequenceMatcher(None, norm_q, cand_norm).ratio()
            c_first = normalize_name(comp.first_name)
            c_last = normalize_name(comp.last_name)
            score = ratio
            reasons: list[str] = []
            if last_q_norm and c_last and last_q_norm == c_last:
                score += 0.25
                reasons.append("exact_surname")
            if first_q_norm and c_first and are_nicknames(first_q_norm, c_first):
                score += 0.25
                reasons.append("nickname")
            elif first_q_norm and c_first and (
                c_first.startswith(first_q_norm) or first_q_norm.startswith(c_first)
            ):
                score += 0.1
                reasons.append("first_prefix")
            if score >= 0.52 or reasons:
                scored.append(
                    (
                        min(round(score, 3), 1.0),
                        {
                            "kind": "competitor",
                            "competitor_id": comp.id,
                            "ladder_player_id": comp.ladder_player_id,
                            "display_name": comp.full_display_name,
                            "score": min(round(score, 3), 1.0),
                            "reasons": reasons or ["fuzzy"],
                        },
                    )
                )

        for lp in self.ladder_players:
            if lp.id in self.comp_by_ladder_id:
                continue
            full = f"{lp.first_name} {lp.last_name}".strip()
            cand_norm = normalize_name(full)
            if not cand_norm:
                continue
            ratio = SequenceMatcher(None, norm_q, cand_norm).ratio()
            l_first = normalize_name(lp.first_name)
            l_last = normalize_name(lp.last_name)
            score = ratio
            reasons = []
            if last_q_norm and l_last and last_q_norm == l_last:
                score += 0.25
                reasons.append("exact_surname")
            if first_q_norm and l_first and are_nicknames(first_q_norm, l_first):
                score += 0.25
                reasons.append("nickname")
            if score >= 0.52 or reasons:
                scored.append(
                    (
                        min(round(score, 3), 1.0),
                        {
                            "kind": "ladder_player",
                            "competitor_id": None,
                            "ladder_player_id": lp.id,
                            "display_name": full,
                            "score": min(round(score, 3), 1.0),
                            "reasons": reasons or ["fuzzy"],
                        },
                    )
                )

        scored.sort(key=lambda item: (-item[0], item[1]["display_name"].lower()))
        return [item[1] for item in scored[:limit]]

    def match_person(self, raw_name: str, email: str | None = None) -> dict:
        cleaned = normalize_csv_person_name(raw_name)
        norm = normalize_name(cleaned)
        em = (email or "").strip().lower()

        if em:
            em_comps = self._dedupe_comps(self.comp_by_email.get(em, []))
            if len(em_comps) == 1:
                c = em_comps[0]
                return {
                    "raw_name": cleaned,
                    "email": em,
                    "status": "matched",
                    "match_method": "email",
                    "competitor_id": c.id,
                    "ladder_player_id": c.ladder_player_id,
                    "matched_display_name": c.full_display_name,
                    "candidates": [],
                }
            em_lps = self.lp_by_email.get(em, [])
            if len(em_lps) == 1:
                lp = em_lps[0]
                linked = self.comp_by_ladder_id.get(lp.id)
                return {
                    "raw_name": cleaned,
                    "email": em,
                    "status": "matched",
                    "match_method": "email_ladder",
                    "competitor_id": linked.id if linked else None,
                    "ladder_player_id": lp.id,
                    "matched_display_name": (
                        linked.full_display_name
                        if linked
                        else f"{lp.first_name} {lp.last_name}".strip()
                    ),
                    "candidates": [],
                }

        if norm:
            alias_matches = self._dedupe_comps(self.aliases_by_norm.get(norm, []))
            if len(alias_matches) == 1:
                c = alias_matches[0]
                return {
                    "raw_name": cleaned,
                    "email": em,
                    "status": "matched",
                    "match_method": "alias",
                    "competitor_id": c.id,
                    "ladder_player_id": c.ladder_player_id,
                    "matched_display_name": c.full_display_name,
                    "candidates": [],
                }

            comp_matches = self._dedupe_comps(self.comp_by_norm.get(norm, []))
            if len(comp_matches) == 1:
                c = comp_matches[0]
                return {
                    "raw_name": cleaned,
                    "email": em,
                    "status": "matched",
                    "match_method": "exact_competitor",
                    "competitor_id": c.id,
                    "ladder_player_id": c.ladder_player_id,
                    "matched_display_name": c.full_display_name,
                    "candidates": [],
                }

            lp_matches = self.lp_by_norm.get(norm, [])
            if len(lp_matches) == 1 and len(comp_matches) == 0 and len(alias_matches) == 0:
                lp = lp_matches[0]
                linked = self.comp_by_ladder_id.get(lp.id)
                return {
                    "raw_name": cleaned,
                    "email": em,
                    "status": "matched",
                    "match_method": "exact_ladder",
                    "competitor_id": linked.id if linked else None,
                    "ladder_player_id": lp.id,
                    "matched_display_name": (
                        linked.full_display_name
                        if linked
                        else f"{lp.first_name} {lp.last_name}".strip()
                    ),
                    "candidates": [],
                }

        return {
            "raw_name": cleaned,
            "email": em,
            "status": "needs_review",
            "match_method": None,
            "competitor_id": None,
            "ladder_player_id": None,
            "matched_display_name": None,
            "candidates": self.suggest_candidates(cleaned),
        }


def _extract_row_names(row: dict[str, str], mapping: dict[str, str | None], is_doubles: bool) -> list[tuple[str, str]]:
    """Return list of (person_name, email) tuples from a CSV row."""
    p1_email = clean_display_name(row.get(mapping["email_col"] or "", "")) if mapping.get("email_col") else ""
    p2_email = clean_display_name(row.get(mapping["partner_email_col"] or "", "")) if mapping.get("partner_email_col") else ""

    if mapping.get("first_name_col") or mapping.get("last_name_col"):
        f1 = clean_display_name(row.get(mapping.get("first_name_col") or "", ""))
        l1 = clean_display_name(row.get(mapping.get("last_name_col") or "", ""))
        p1_name = f"{f1} {l1}".strip()
    else:
        raw_p1 = clean_display_name(row.get(mapping.get("name_col") or "", ""))
        # Support combined doubles cell like "Alice Ace & Bob Baseline" when no partner column
        if is_doubles and not (
            mapping.get("partner_name_col")
            or mapping.get("partner_first_col")
            or mapping.get("partner_last_col")
        ):
            parts = split_doubles_label(raw_p1)
            if len(parts) >= 2:
                return [
                    (normalize_csv_person_name(parts[0]), p1_email),
                    (normalize_csv_person_name(parts[1]), p2_email),
                ]
        p1_name = normalize_csv_person_name(raw_p1)

    members = [(p1_name, p1_email)] if p1_name else []

    if is_doubles:
        if mapping.get("partner_first_col") or mapping.get("partner_last_col"):
            f2 = clean_display_name(row.get(mapping.get("partner_first_col") or "", ""))
            l2 = clean_display_name(row.get(mapping.get("partner_last_col") or "", ""))
            p2_name = f"{f2} {l2}".strip()
        elif mapping.get("partner_name_col"):
            p2_name = normalize_csv_person_name(row.get(mapping["partner_name_col"] or "", ""))
        else:
            p2_name = ""
        if p2_name:
            members.append((p2_name, p2_email))

    return members


def _existing_draw_member_sets(
    edition: CompetitionEdition,
    event_meta: dict,
) -> tuple[set[tuple[int, ...]], dict[tuple[int, ...], str]]:
    draw = (
        Draw.objects.filter(
            edition=edition,
            slug=event_meta["slug"],
        )
        .prefetch_related("entrants__members")
        .first()
    )
    if draw is None:
        return set(), {}

    existing_sets: set[tuple[int, ...]] = set()
    existing_grades: dict[tuple[int, ...], str] = {}
    for ent in draw.entrants.all():
        if ent.is_bye:
            continue
        cids = tuple(sorted(m.competitor_id for m in ent.members.all() if m.competitor_id))
        if cids:
            existing_sets.add(cids)
            existing_grades[cids] = ent.effective_grade or ""
    return existing_sets, existing_grades


def preview_csv_entries(
    *,
    edition: CompetitionEdition,
    event_key: str,
    csv_text: str,
    mapping: dict[str, str | None] | None = None,
) -> dict:
    event_meta = CANONICAL_EVENTS.get(event_key)
    if event_meta is None:
        raise ValueError(f"Unsupported event_key {event_key!r}.")

    is_doubles = bool(event_meta["is_doubles"])
    cleaned_csv = (csv_text or "").lstrip("\ufeff")
    reader = csv.DictReader(io.StringIO(cleaned_csv))
    headers = [h for h in (reader.fieldnames or []) if h is not None]
    if not headers:
        raise ValueError("CSV must contain a header row.")

    detected = detect_csv_columns(headers, is_doubles=is_doubles)
    effective_mapping = dict(detected)
    if mapping:
        for k, v in mapping.items():
            if k in effective_mapping:
                effective_mapping[k] = v or None

    snapshot = _PeopleSnapshot()
    existing_sets, _ = _existing_draw_member_sets(edition, event_meta)

    existing_ratings_single = {
        (r.category, r.competitor_id): r.grade
        for r in edition.ratings.filter(category__in=["men", "women"])
        if r.competitor_id
    }
    existing_ratings_mixed = {
        tuple(sorted((r.competitor_a_id, r.competitor_b_id))): r.grade
        for r in edition.ratings.filter(category="mixed")
        if r.competitor_a_id and r.competitor_b_id
    }

    rows_out: list[dict] = []
    matched_ready = 0
    needs_review = 0
    duplicates = 0

    for idx, row in enumerate(reader, start=1):
        members_raw = _extract_row_names(row, effective_mapping, is_doubles=is_doubles)
        if not members_raw:
            continue

        matched_members = [
            snapshot.match_person(name, email=em) for name, em in members_raw
        ]
        warnings: list[str] = []
        if is_doubles and len(matched_members) < 2:
            warnings.append("Doubles event expects 2 players; partner missing.")

        comp_ids = [m["competitor_id"] for m in matched_members if m["competitor_id"]]
        already_in_draw = False
        if len(comp_ids) == len(matched_members) and (
            (not is_doubles and len(comp_ids) == 1)
            or (is_doubles and len(comp_ids) == 2)
        ):
            key = tuple(sorted(comp_ids))
            if key in existing_sets:
                already_in_draw = True
                duplicates += 1

        parsed_team = (
            parse_team_tier(row.get(effective_mapping["team_col"] or "", ""))
            if effective_mapping.get("team_col")
            else None
        )
        raw_grade = (
            row.get(effective_mapping["grade_col"] or "", "")
            if effective_mapping.get("grade_col")
            else ""
        )
        parsed_grade = (
            normalize_historical_grade(raw_grade)
            if clean_display_name(raw_grade)
            else ""
        )
        notes = (
            clean_display_name(row.get(effective_mapping["notes_col"] or "", ""))
            if effective_mapping.get("notes_col")
            else ""
        )

        existing_grade = ""
        if event_meta["rating_category"] == "mixed" and len(comp_ids) == 2:
            existing_grade = existing_ratings_mixed.get(tuple(sorted(comp_ids)), "")
        elif not is_doubles and len(comp_ids) == 1:
            existing_grade = existing_ratings_single.get(
                (event_meta["rating_category"], comp_ids[0]), ""
            )

        all_matched = all(m["status"] == "matched" for m in matched_members) and (
            not is_doubles or len(matched_members) == 2
        )
        if not already_in_draw:
            if all_matched:
                matched_ready += 1
            else:
                needs_review += 1

        rows_out.append(
            {
                "row_index": idx,
                "raw_display": " & ".join(m["raw_name"] for m in matched_members),
                "members": matched_members,
                "already_in_draw": already_in_draw,
                "existing_grade": existing_grade,
                "parsed_team": parsed_team,
                "parsed_grade": parsed_grade,
                "notes": notes,
                "warnings": warnings,
            }
        )

    return {
        "event_key": event_key,
        "headers": headers,
        "detected_mapping": effective_mapping,
        "rows": rows_out,
        "total_rows": len(rows_out),
        "matched_ready": matched_ready,
        "needs_review": needs_review,
        "duplicates": duplicates,
    }


def resolve_or_create_competitor(
    *,
    competitor_id: int | None = None,
    ladder_player_id: int | None = None,
    raw_name: str = "",
    gender: str = "",
    club_team_tier: int | None = None,
) -> tuple[Competitor, bool]:
    """
    Resolve an existing Competitor, link/create from a LadderPlayer, or create a new Competitor.
    Returns (competitor, created_new_bool).
    """
    created = False
    comp = None
    if competitor_id is not None:
        comp = Competitor.objects.get(pk=competitor_id)
    elif ladder_player_id is not None:
        lp = LadderPlayer.objects.select_related("user").get(pk=ladder_player_id)
        comp = Competitor.objects.filter(ladder_player=lp).first()
        if comp is None:
            comp = Competitor.objects.create(
                first_name=clean_display_name(lp.first_name),
                last_name=clean_display_name(lp.last_name),
                ladder_player=lp,
                user=lp.user,
                gender=gender if gender in {"men", "women"} else "",
                club_team_tier=club_team_tier,
            )
            created = True
    else:
        cleaned = normalize_csv_person_name(raw_name)
        first, last = split_name(cleaned)
        if not first:
            raise ValueError("A competitor name is required when creating a new competitor.")
        comp = Competitor.objects.create(
            first_name=first,
            last_name=last,
            gender=gender if gender in {"men", "women"} else "",
            club_team_tier=club_team_tier,
        )
        created = True

    updated_fields: list[str] = []
    if gender in {"men", "women"} and not comp.gender:
        comp.gender = gender
        updated_fields.append("gender")
    if club_team_tier is not None and comp.club_team_tier is None:
        comp.club_team_tier = club_team_tier
        updated_fields.append("club_team_tier")
    if updated_fields:
        comp.save(update_fields=[*updated_fields, "updated_at"])

    cleaned_raw = normalize_csv_person_name(raw_name)
    norm_raw = normalize_name(cleaned_raw)
    if norm_raw and norm_raw != comp.normalized_full_name:
        CompetitorAlias.objects.get_or_create(
            competitor=comp,
            normalized_name=norm_raw,
            source=CompetitorAlias.Source.MANUAL,
            defaults={"raw_name": cleaned_raw[:150]},
        )

    return comp, created


def sync_draw_entrant_grades_for_edition(
    edition: CompetitionEdition,
    *,
    competitor_ids: set[int] | None = None,
    mixed_pair: tuple[int, int] | None = None,
) -> int:
    """
    Refresh DrawEntrant.effective_grade from EditionRating + Table 3 (or standalone Mixed rating).
    Returns number of entrants updated.
    """
    single_grades: dict[tuple[str, int], str] = {}
    mixed_grades: dict[tuple[int, int], str] = {}
    for r in EditionRating.objects.filter(edition=edition):
        norm = normalize_historical_grade(r.grade)
        if r.category == EditionRating.Category.MIXED:
            if r.competitor_a_id and r.competitor_b_id:
                pair = tuple(sorted((r.competitor_a_id, r.competitor_b_id)))
                mixed_grades[pair] = norm
        elif r.competitor_id:
            single_grades[(r.category, r.competitor_id)] = norm

    entrants_qs = DrawEntrant.objects.filter(
        draw__edition=edition,
        is_bye=False,
    ).select_related("draw").prefetch_related("members")

    updated = 0
    for ent in entrants_qs:
        draw = ent.draw
        if draw.gender_category not in {
            Draw.GenderCategory.MEN,
            Draw.GenderCategory.WOMEN,
            Draw.GenderCategory.MIXED,
        }:
            continue
        cids = [
            m.competitor_id
            for m in sorted(ent.members.all(), key=lambda x: x.slot)
            if m.competitor_id is not None
        ]
        if competitor_ids is not None or mixed_pair is not None:
            matches_comp = bool(competitor_ids and any(cid in competitor_ids for cid in cids))
            matches_pair = bool(
                mixed_pair
                and len(cids) == 2
                and tuple(sorted((cids[0], cids[1]))) == mixed_pair
            )
            if not matches_comp and not matches_pair:
                continue

        if draw.gender_category == Draw.GenderCategory.MIXED:
            if len(cids) == 2:
                pair = (min(cids[0], cids[1]), max(cids[0], cids[1]))
                new_grade = mixed_grades.get(pair, TBC_GRADE)
            else:
                new_grade = TBC_GRADE
        elif draw.is_doubles:
            if len(cids) == 2:
                g1 = single_grades.get((draw.gender_category, cids[0]), TBC_GRADE)
                g2 = single_grades.get((draw.gender_category, cids[1]), TBC_GRADE)
                new_grade = suggest_doubles_grade(g1, g2, edition.handicap_ruleset)
            else:
                new_grade = TBC_GRADE
        else:
            new_grade = (
                single_grades.get((draw.gender_category, cids[0]), TBC_GRADE)
                if cids
                else TBC_GRADE
            )

        if ent.effective_grade != new_grade:
            ent.effective_grade = new_grade
            ent.save(update_fields=["effective_grade"])
            updated += 1

    return updated


def commit_csv_entries(
    *,
    edition: CompetitionEdition,
    event_key: str,
    rows: list[dict],
    create_draw_if_missing: bool = True,
) -> dict:
    event_meta = CANONICAL_EVENTS.get(event_key)
    if event_meta is None:
        raise ValueError(f"Unsupported event_key {event_key!r}.")

    is_doubles = bool(event_meta["is_doubles"])
    rating_cat = event_meta["rating_category"]
    member_gender = (
        event_meta["gender_category"]
        if event_meta["gender_category"] in {"men", "women"}
        else ""
    )

    with transaction.atomic():
        draw = Draw.objects.filter(edition=edition, slug=event_meta["slug"]).first()
        if draw is None:
            if not create_draw_if_missing:
                raise ValueError(
                    f"Draw '{event_meta['slug']}' does not exist in {edition.name}."
                )
            draw = Draw.objects.create(
                edition=edition,
                name=event_meta["name"],
                slug=event_meta["slug"],
                gender_category=event_meta["gender_category"],
                is_doubles=is_doubles,
                draw_format=Draw.DrawFormat.KNOCKOUT,
            )

        existing_sets, _ = _existing_draw_member_sets(edition, event_meta)
        entrants_created = 0
        entrants_skipped_duplicate = 0
        competitors_created = 0
        ratings_created = 0
        touched_comp_ids: set[int] = set()
        touched_mixed_pairs: list[tuple[int, int]] = []

        for idx, row in enumerate(rows, start=1):
            if row.get("skip"):
                continue
            member_specs = row.get("members") or []
            if is_doubles and len(member_specs) != 2:
                raise ValueError(f"Row {idx}: doubles event requires 2 resolved members.")
            if not is_doubles and len(member_specs) != 1:
                raise ValueError(f"Row {idx}: singles event requires 1 resolved member.")

            team_tier = row.get("parsed_team")
            resolved_comps: list[Competitor] = []
            for m_spec in member_specs:
                comp, created_new = resolve_or_create_competitor(
                    competitor_id=m_spec.get("competitor_id"),
                    ladder_player_id=m_spec.get("ladder_player_id"),
                    raw_name=m_spec.get("raw_name", ""),
                    gender=member_gender,
                    club_team_tier=team_tier if not is_doubles else None,
                )
                if created_new:
                    competitors_created += 1
                resolved_comps.append(comp)
                touched_comp_ids.add(comp.id)

            if is_doubles and resolved_comps[0].id == resolved_comps[1].id:
                raise ValueError(f"Row {idx}: doubles pair cannot reference the same player twice.")

            key = tuple(sorted(c.id for c in resolved_comps))
            if key in existing_sets:
                entrants_skipped_duplicate += 1
                continue

            existing_sets.add(key)
            raw_label = " & ".join(c.full_display_name for c in resolved_comps)
            ent = DrawEntrant.objects.create(
                draw=draw,
                raw_label=raw_label[:255],
                effective_grade=TBC_GRADE,
            )
            for slot_idx, comp in enumerate(resolved_comps, start=1):
                DrawEntrantMember.objects.create(
                    entrant=ent,
                    competitor=comp,
                    slot=slot_idx,
                    raw_name=comp.full_display_name[:150],
                )
            ent.recompute_pair_key(save=True)
            entrants_created += 1

            parsed_grade = normalize_historical_grade(row.get("grade")) if row.get("grade") else TBC_GRADE
            notes = clean_display_name(row.get("notes", ""))

            if rating_cat == EditionRating.Category.MIXED:
                low_c, high_c = (
                    (resolved_comps[0], resolved_comps[1])
                    if resolved_comps[0].id < resolved_comps[1].id
                    else (resolved_comps[1], resolved_comps[0])
                )
                rating_obj, r_created = EditionRating.objects.get_or_create(
                    edition=edition,
                    category=EditionRating.Category.MIXED,
                    competitor_a=low_c,
                    competitor_b=high_c,
                    defaults={"grade": parsed_grade, "notes": notes},
                )
                if r_created:
                    ratings_created += 1
                elif parsed_grade != TBC_GRADE and rating_obj.grade == TBC_GRADE:
                    rating_obj.grade = parsed_grade
                    rating_obj.save(update_fields=["grade", "updated_at"])
                touched_mixed_pairs.append((low_c.id, high_c.id))
            else:
                for comp in resolved_comps:
                    rating_obj, r_created = EditionRating.objects.get_or_create(
                        edition=edition,
                        category=rating_cat,
                        competitor=comp,
                        defaults={"grade": parsed_grade if not is_doubles else TBC_GRADE, "notes": notes},
                    )
                    if r_created:
                        ratings_created += 1
                    elif (
                        not is_doubles
                        and parsed_grade != TBC_GRADE
                        and rating_obj.grade == TBC_GRADE
                    ):
                        rating_obj.grade = parsed_grade
                        rating_obj.save(update_fields=["grade", "updated_at"])

        sync_draw_entrant_grades_for_edition(edition, competitor_ids=touched_comp_ids)
        for pair in touched_mixed_pairs:
            sync_draw_entrant_grades_for_edition(edition, mixed_pair=pair)

        return {
            "draw_slug": draw.slug,
            "entrants_created": entrants_created,
            "entrants_skipped_duplicate": entrants_skipped_duplicate,
            "competitors_created": competitors_created,
            "ratings_created": ratings_created,
        }


def search_organiser_people(query: str, limit: int = 15) -> list[dict]:
    """Search both Competitor and unlinked ladder.Player records for organiser entry flows."""
    terms = clean_display_name(query).split()
    if len("".join(terms)) < 2:
        return []

    comp_qs = Competitor.objects.filter(is_anonymized=False).select_related("ladder_player")
    for term in terms:
        comp_qs = comp_qs.filter(
            Q(first_name__icontains=term) | Q(last_name__icontains=term)
        )
    comps = [
        c
        for c in comp_qs.order_by("first_name", "last_name", "id")[:limit]
        if not is_tbc_competitor(c)
    ]

    linked_lp_ids = {c.ladder_player_id for c in comps if c.ladder_player_id is not None}
    lp_qs = LadderPlayer.objects.filter(
        is_anonymized=False,
        competitor__isnull=True,
    )
    for term in terms:
        lp_qs = lp_qs.filter(
            Q(first_name__icontains=term) | Q(last_name__icontains=term)
        )
    lps = list(lp_qs.order_by("first_name", "last_name", "id")[:limit])

    all_lp_ids = list(linked_lp_ids | {lp.id for lp in lps})
    latest_div_by_lp: dict[int, int] = {}
    if all_lp_ids:
        latest_season = (
            Season.objects.filter(is_draft=False)
            .order_by("-start_date", "-season_round")
            .first()
        )
        if latest_season is not None:
            for lg in League.objects.filter(
                player_id__in=all_lp_ids,
                ladder__season=latest_season,
            ).select_related("ladder"):
                latest_div_by_lp[lg.player_id] = lg.ladder.division

    options: list[dict] = []
    for c in comps:
        options.append(
            {
                "kind": "competitor",
                "competitor_id": c.id,
                "ladder_player_id": c.ladder_player_id,
                "display_name": c.full_display_name,
                "club_team_tier": c.club_team_tier,
                "gender": c.gender or "",
                "latest_ladder_div": (
                    latest_div_by_lp.get(c.ladder_player_id)
                    if c.ladder_player_id
                    else None
                ),
            }
        )
    for lp in lps:
        options.append(
            {
                "kind": "ladder_player",
                "competitor_id": None,
                "ladder_player_id": lp.id,
                "display_name": lp.full_name(authenticated=True),
                "club_team_tier": None,
                "gender": "",
                "latest_ladder_div": latest_div_by_lp.get(lp.id),
            }
        )

    options.sort(key=lambda o: (0 if o["competitor_id"] else 1, o["display_name"].lower()))
    return options[:limit]


def propagate_match_winner(match_obj: TournamentMatch) -> list[int]:
    """
    Propagate match_obj.winner into downstream source_match_a / source_match_b slots
    and update Final champion_entrant / runner_up_entrant when applicable.
    Returns list of updated downstream match IDs.
    """
    updated_match_ids: list[int] = []
    if match_obj.winner_id is not None:
        for next_m in TournamentMatch.objects.filter(source_match_a=match_obj):
            if next_m.entrant_a_id != match_obj.winner_id:
                next_m.entrant_a_id = match_obj.winner_id
                next_m.save(update_fields=["entrant_a"])
                updated_match_ids.append(next_m.id)
        for next_m in TournamentMatch.objects.filter(source_match_b=match_obj):
            if next_m.entrant_b_id != match_obj.winner_id:
                next_m.entrant_b_id = match_obj.winner_id
                next_m.save(update_fields=["entrant_b"])
                updated_match_ids.append(next_m.id)

    draw = match_obj.draw
    max_rn = (
        draw.rounds.order_by("-round_number")
        .values_list("round_number", flat=True)
        .first()
    )
    if max_rn is not None and match_obj.round.round_number == max_rn:
        final_count = TournamentMatch.objects.filter(
            draw=draw, round=match_obj.round
        ).count()
        if final_count == 1:
            champ_id = match_obj.winner_id
            ru_id = None
            if champ_id is not None:
                if match_obj.entrant_a_id and champ_id == match_obj.entrant_a_id:
                    ru_id = match_obj.entrant_b_id
                elif match_obj.entrant_b_id and champ_id == match_obj.entrant_b_id:
                    ru_id = match_obj.entrant_a_id
            draw_updates: list[str] = []
            if draw.champion_entrant_id != champ_id:
                draw.champion_entrant_id = champ_id
                draw_updates.append("champion_entrant")
            if draw.runner_up_entrant_id != ru_id:
                draw.runner_up_entrant_id = ru_id
                draw_updates.append("runner_up_entrant")
            if draw_updates:
                draw.save(update_fields=draw_updates)

    return updated_match_ids


def withdraw_or_delete_entrant(entrant: DrawEntrant, *, mode: str = "delete") -> dict:
    """
    Remove a pre-draw dropout ('delete') or award Walkover to opponents on unplayed
    matches ('bye_walkover').
    """
    matches = list(
        TournamentMatch.objects.filter(
            Q(entrant_a=entrant) | Q(entrant_b=entrant)
        ).select_related("draw", "round")
    )
    played_matches = [
        m
        for m in matches
        if m.winner_id is not None
        or (m.outcome_type in {TournamentMatch.OutcomeType.COMPLETED, TournamentMatch.OutcomeType.RETIRED})
    ]

    if mode == "delete":
        if played_matches:
            raise ValueError(
                "Entrant already has decided/played matches; use walkover withdrawal instead."
            )
        with transaction.atomic():
            for m in matches:
                fields = []
                if m.entrant_a_id == entrant.id:
                    m.entrant_a = None
                    fields.append("entrant_a")
                if m.entrant_b_id == entrant.id:
                    m.entrant_b = None
                    fields.append("entrant_b")
                if fields:
                    m.save(update_fields=fields)
            draw = entrant.draw
            draw_fields = []
            if draw.champion_entrant_id == entrant.id:
                draw.champion_entrant = None
                draw_fields.append("champion_entrant")
            if draw.runner_up_entrant_id == entrant.id:
                draw.runner_up_entrant = None
                draw_fields.append("runner_up_entrant")
            if draw_fields:
                draw.save(update_fields=draw_fields)
            entrant.delete()
        return {"mode": "delete", "walkovers_awarded": 0, "propagated_match_ids": []}

    if mode == "bye_walkover":
        walkovers = 0
        propagated: list[int] = []
        with transaction.atomic():
            for m in matches:
                if m.winner_id is not None:
                    continue
                other_id = (
                    m.entrant_b_id
                    if m.entrant_a_id == entrant.id
                    else m.entrant_a_id
                )
                if other_id is not None:
                    m.winner_id = other_id
                    m.outcome_type = TournamentMatch.OutcomeType.WALKOVER
                    m.raw_score = m.raw_score or "W/O"
                    m.save(update_fields=["winner", "outcome_type", "raw_score"])
                    walkovers += 1
                    propagated.extend(propagate_match_winner(m))
        return {
            "mode": "bye_walkover",
            "walkovers_awarded": walkovers,
            "propagated_match_ids": propagated,
        }

    raise ValueError(f"Unsupported withdrawal mode {mode!r}.")
