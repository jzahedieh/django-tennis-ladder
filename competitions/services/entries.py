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
    _fetch_ladder_signals_by_lp_ids,
    _fetch_prior_brookside_and_finishes,
    _resolve_genders_for_competitors,
    is_tbc_competitor,
    normalize_historical_grade,
    suggest_doubles_grade,
    suggest_individual_rating,
)
from competitions.services.notifications import (
    capture_match_notification_context,
    notify_tournament_match_decided,
)
from competitions.services.partner_matcher import match_all_doubles_events_from_comments
from competitions.services.rules import edition_uses_handicap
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


def infer_event_key_from_title(raw_title: str | None) -> str | None:
    """Resolve a ClubSolution 'Titel' / event cell to one of CANONICAL_EVENTS."""
    if not raw_title:
        return None
    norm = (
        clean_display_name(raw_title)
        .lower()
        .replace("\u2019", "'")
        .replace("\u2018", "'")
    )
    if not norm:
        return None
    if "mixed" in norm:
        return "mixed_doubles"

    is_women = any(tok in norm for tok in ("women", "woman", "ladies", "lady", "female"))
    is_men = (not is_women) and any(
        re.search(rf"\b{tok}\b", norm) for tok in ("men", "mens", "men's", "man", "male")
    )
    is_doubles = "double" in norm
    is_singles = "single" in norm

    if is_women and is_doubles:
        return "womens_doubles"
    if is_women and is_singles:
        return "womens_singles"
    if is_men and is_doubles:
        return "mens_doubles"
    if is_men and is_singles:
        return "mens_singles"
    return None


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
        for pat in patterns:
            for orig, low in norm_headers:
                if any(ex in low for ex in excl):
                    continue
                if pat in low:
                    return orig
        return None

    event_col = find_col(
        ["titel", "title", "event", "competition", "category", "draw"],
        exclude=["id", "email", "mobile", "phone", "comment", "note", "grade", "team"],
    )
    member_id_col = find_col(
        ["member id", "member_id", "club id"],
        exclude=["email", "mobile", "phone", "event", "titel", "title", "outstanding"],
    )
    first_col = find_col(
        ["first name", "firstname", "forename", "given name", "player 1 first"],
        exclude=["partner", "player 2", "p2", "id"],
    )
    last_col = find_col(
        ["last name", "lastname", "surname", "family name", "player 1 last"],
        exclude=["partner", "player 2", "p2", "id"],
    )
    name_col = None
    if not (first_col and last_col):
        name_col = find_col(
            [
                "full name",
                "player name",
                "name",
                "player 1",
                "entrant",
                "competitor",
                "member",
                "player",
            ],
            exclude=[
                "partner",
                "player 2",
                "p2",
                "event",
                "competition",
                "team",
                "club",
                "first",
                "last",
                "id",
                "code",
                "number",
                "mobile",
                "phone",
                "outstanding",
                "titel",
                "title",
            ],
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
        "event_col": event_col,
        "member_id_col": member_id_col,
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
) -> tuple[set[tuple[int, ...]], set[int], dict[tuple[int, ...], str]]:
    draw = (
        Draw.objects.filter(
            edition=edition,
            slug=event_meta["slug"],
        )
        .prefetch_related("entrants__members")
        .first()
    )
    if draw is None:
        return set(), set(), {}

    existing_pair_sets: set[tuple[int, ...]] = set()
    existing_single_ids: set[int] = set()
    existing_grades: dict[tuple[int, ...], str] = {}
    for ent in draw.entrants.all():
        if ent.is_bye:
            continue
        cids = tuple(sorted(m.competitor_id for m in ent.members.all() if m.competitor_id))
        if cids:
            existing_pair_sets.add(cids)
            existing_grades[cids] = ent.effective_grade or ""
            for cid in cids:
                existing_single_ids.add(cid)
    return existing_pair_sets, existing_single_ids, existing_grades


def _is_footer_or_repeated_header_row(
    row: dict[str, str],
    mapping: dict[str, str | None],
    members_raw: list[tuple[str, str]],
) -> bool:
    if not members_raw:
        return True
    if len(members_raw) == 1:
        name_low = clean_display_name(members_raw[0][0]).lower()
        email_low = (members_raw[0][1] or "").strip().lower()
        ev_raw = (
            clean_display_name(row.get(mapping.get("event_col") or "", "")).lower()
            if mapping.get("event_col")
            else ""
        )
        if name_low in {"name", "full name", "player", "player 1"} and (
            ev_raw in {"titel", "title", "event", "competition"} or email_low in {"email", "e-mail", ""}
        ):
            return True
        if "**" in name_low or name_low in {"total", "totals", "summary"}:
            return True
    return False


def preview_csv_entries(
    *,
    edition: CompetitionEdition,
    event_key: str = "auto",
    csv_text: str,
    mapping: dict[str, str | None] | None = None,
) -> dict:
    is_auto = event_key == "auto"
    if not is_auto and event_key not in CANONICAL_EVENTS:
        raise ValueError(f"Unsupported event_key {event_key!r}.")

    detect_is_doubles = True if is_auto else bool(CANONICAL_EVENTS[event_key]["is_doubles"])
    cleaned_csv = (csv_text or "").lstrip("\ufeff")
    reader = csv.DictReader(io.StringIO(cleaned_csv))
    headers = [h for h in (reader.fieldnames or []) if h and h.strip()]
    if not headers:
        raise ValueError("CSV must contain a header row.")

    detected = detect_csv_columns(headers, is_doubles=detect_is_doubles)
    effective_mapping = dict(detected)
    if mapping:
        for k, v in mapping.items():
            if k in effective_mapping:
                effective_mapping[k] = v or None

    if is_auto and not effective_mapping.get("event_col"):
        raise ValueError(
            "Could not detect an Event / Titel column for Auto-detect. "
            "Pick a specific event above or map the Event / Titel column."
        )

    uses_hc = edition_uses_handicap(edition)
    snapshot = _PeopleSnapshot()
    draw_sets_cache: dict[str, tuple[set[tuple[int, ...]], set[int], set[int], bool]] = {}

    def _get_draw_sets(
        ev_k: str,
    ) -> tuple[set[tuple[int, ...]], set[int], set[int], bool]:
        if ev_k not in draw_sets_cache:
            ev_meta = CANONICAL_EVENTS[ev_k]
            pairs, singles, _ = _existing_draw_member_sets(edition, ev_meta)
            paired_singles = {
                cid for pair in pairs if len(pair) >= 2 for cid in pair
            }
            has_matches = Draw.objects.filter(
                edition=edition,
                slug=ev_meta["slug"],
                matches__isnull=False,
            ).exists()
            draw_sets_cache[ev_k] = (pairs, singles, paired_singles, has_matches)
        return draw_sets_cache[ev_k]

    existing_ratings_single = (
        {
            (r.category, r.competitor_id): normalize_historical_grade(r.grade)
            for r in edition.ratings.filter(category__in=["men", "women"])
            if r.competitor_id
        }
        if uses_hc
        else {}
    )
    existing_ratings_mixed = (
        {
            tuple(sorted((r.competitor_a_id, r.competitor_b_id))): normalize_historical_grade(r.grade)
            for r in edition.ratings.filter(category="mixed")
            if r.competitor_a_id and r.competitor_b_id
        }
        if uses_hc
        else {}
    )

    staged_rows: list[dict] = []
    filtered_out_rows = 0
    events_detected: dict[str, int] = {}
    collected_comp_ids: set[int] = set()
    collected_lp_ids: set[int] = set()
    in_csv_gender_by_comp: dict[int, str] = {}
    in_csv_gender_by_lp: dict[int, str] = {}
    in_csv_gender_by_person_key: dict[str, str] = {}

    for idx, row in enumerate(reader, start=1):
        event_col_name = effective_mapping.get("event_col")
        raw_event_title = (
            clean_display_name(row.get(event_col_name, "")) if event_col_name else ""
        )
        inferred_ev = infer_event_key_from_title(raw_event_title) if event_col_name else None

        if is_auto:
            row_event_key = inferred_ev or ""
        else:
            if event_col_name and inferred_ev is not None and inferred_ev != event_key:
                # Quick check that row isn't blank/footer before counting filtered
                row_meta_tmp = CANONICAL_EVENTS[inferred_ev]
                members_tmp = _extract_row_names(
                    row, effective_mapping, is_doubles=bool(row_meta_tmp["is_doubles"])
                )
                if not _is_footer_or_repeated_header_row(row, effective_mapping, members_tmp):
                    filtered_out_rows += 1
                continue
            row_event_key = event_key

        row_meta = CANONICAL_EVENTS.get(row_event_key)
        row_is_doubles = bool(row_meta["is_doubles"]) if row_meta else True
        members_raw = _extract_row_names(row, effective_mapping, is_doubles=row_is_doubles)
        if _is_footer_or_repeated_header_row(row, effective_mapping, members_raw):
            continue

        matched_members = [
            snapshot.match_person(name, email=em) for name, em in members_raw
        ]
        warnings: list[str] = []
        if not row_meta:
            warnings.append(
                f"Unrecognized event '{raw_event_title or 'blank'}' — choose an explicit event or verify Titel."
            )

        awaiting_partner = bool(row_meta and row_is_doubles and len(matched_members) == 1)

        comp_ids = [m["competitor_id"] for m in matched_members if m["competitor_id"]]
        already_in_draw = False
        if row_meta and len(comp_ids) == len(matched_members):
            pair_sets, single_ids, paired_single_ids, draw_has_matches = _get_draw_sets(
                row_event_key
            )
            if len(comp_ids) == 1:
                if not uses_hc and row_is_doubles and not draw_has_matches:
                    already_in_draw = comp_ids[0] in paired_single_ids
                else:
                    already_in_draw = comp_ids[0] in single_ids
            elif len(comp_ids) == 2:
                already_in_draw = tuple(sorted(comp_ids)) in pair_sets

        for m in matched_members:
            if m["competitor_id"]:
                collected_comp_ids.add(m["competitor_id"])
            if m["ladder_player_id"]:
                collected_lp_ids.add(m["ladder_player_id"])

        if len(matched_members) == 1:
            m0 = matched_members[0]
            if m0["competitor_id"]:
                person_key = f"comp:{m0['competitor_id']}"
            elif m0["ladder_player_id"]:
                person_key = f"lp:{m0['ladder_player_id']}"
            else:
                n_raw = normalize_name(m0["raw_name"])
                em_raw = (m0["email"] or "").strip().lower()
                person_key = f"raw:{n_raw}:{em_raw}" if em_raw else f"raw:{n_raw}"
        else:
            person_key = f"row:{idx}"

        if row_meta and row_meta["gender_category"] in {"men", "women"}:
            g = row_meta["gender_category"]
            in_csv_gender_by_person_key.setdefault(person_key, g)
            for m in matched_members:
                if m["competitor_id"]:
                    in_csv_gender_by_comp.setdefault(m["competitor_id"], g)
                if m["ladder_player_id"]:
                    in_csv_gender_by_lp.setdefault(m["ladder_player_id"], g)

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
        member_id_val = (
            clean_display_name(row.get(effective_mapping["member_id_col"] or "", ""))
            if effective_mapping.get("member_id_col")
            else ""
        )
        notes = (
            clean_display_name(row.get(effective_mapping["notes_col"] or "", ""))
            if effective_mapping.get("notes_col")
            else ""
        )

        if row_event_key:
            events_detected[row_event_key] = events_detected.get(row_event_key, 0) + 1

        staged_rows.append(
            {
                "row_index": idx,
                "person_key": person_key,
                "event_key": row_event_key,
                "event_label": row_meta["name"] if row_meta else (raw_event_title or "Unmapped"),
                "member_id": member_id_val,
                "raw_display": " & ".join(m["raw_name"] for m in matched_members),
                "members": matched_members,
                "already_in_draw": already_in_draw,
                "awaiting_partner": awaiting_partner,
                "parsed_team": parsed_team,
                "parsed_grade": parsed_grade,
                "notes": notes,
                "warnings": warnings,
                "_row_meta": row_meta,
                "_comp_ids": comp_ids,
            }
        )

    # Pass 2: batch-fetch prior Brookside ratings, finishes, genders & Ladder signals
    comps_by_id = {
        cid: snapshot.comp_by_id[cid]
        for cid in collected_comp_ids
        if cid in snapshot.comp_by_id
    }
    for comp in comps_by_id.values():
        if comp.ladder_player_id and not comp.is_anonymized:
            collected_lp_ids.add(comp.ladder_player_id)

    edition_ratings_list = list(edition.ratings.all()) if uses_hc else []
    edition_draws_list = list(edition.draws.prefetch_related("entrants__members"))
    genders = _resolve_genders_for_competitors(
        comps_by_id, edition_ratings_list, edition_draws_list
    )
    for cid, g in in_csv_gender_by_comp.items():
        genders.setdefault(cid, g)

    if uses_hc:
        ladder_by_lp = _fetch_ladder_signals_by_lp_ids(edition, list(collected_lp_ids))
        prior_single, prior_mixed, brookside_finishes, champs_finishes = (
            _fetch_prior_brookside_and_finishes(edition, set(comps_by_id.keys()))
        )
    else:
        ladder_by_lp = {}
        prior_single, prior_mixed, brookside_finishes, champs_finishes = {}, {}, {}, {}

    rows_out: list[dict] = []
    matched_ready = 0
    needs_review = 0
    duplicates = 0

    for item in staged_rows:
        row_meta = item.pop("_row_meta")
        comp_ids: list[int] = item.pop("_comp_ids")
        matched_members = item["members"]
        already_in_draw = item["already_in_draw"]
        parsed_grade = item["parsed_grade"]
        parsed_team = item["parsed_team"]

        existing_grade = ""
        prior_grade = ""
        prior_year: int | None = None
        auto_grade = ""
        auto_grade_source = ""

        if uses_hc and row_meta is not None:
            rating_cat = row_meta["rating_category"]
            if rating_cat == "mixed" and len(comp_ids) == 2:
                pair = tuple(sorted((comp_ids[0], comp_ids[1])))
                ex_m = existing_ratings_mixed.get(pair, "")
                if ex_m and ex_m != TBC_GRADE:
                    existing_grade = ex_m
                p_pair = prior_mixed.get(pair)
                if p_pair:
                    prior_year, prior_grade = p_pair
                if parsed_grade:
                    auto_grade = parsed_grade
                    auto_grade_source = f"CSV Grade: {parsed_grade}"
                elif existing_grade:
                    auto_grade = existing_grade
                    auto_grade_source = f"Already set: {existing_grade}"
                elif prior_grade:
                    auto_grade = prior_grade
                    auto_grade_source = f"Prior {prior_year}: {prior_grade}"
                else:
                    auto_grade = TBC_GRADE
                    auto_grade_source = "Pair rating: TBC"
            elif len(matched_members) == 1:
                m0 = matched_members[0]
                cid = m0.get("competitor_id")
                lp_id = m0.get("ladder_player_id")
                comp = comps_by_id.get(cid) if cid else None
                if comp and comp.ladder_player_id and not comp.is_anonymized:
                    lp_id = comp.ladder_player_id

                indiv_cat = ""
                if row_meta["gender_category"] in {"men", "women"}:
                    indiv_cat = row_meta["gender_category"]
                elif cid:
                    indiv_cat = genders.get(cid, "") or in_csv_gender_by_person_key.get(
                        item["person_key"], ""
                    )
                elif lp_id:
                    indiv_cat = in_csv_gender_by_lp.get(
                        lp_id, ""
                    ) or in_csv_gender_by_person_key.get(item["person_key"], "")
                else:
                    indiv_cat = in_csv_gender_by_person_key.get(item["person_key"], "")

                if indiv_cat in {"men", "women"}:
                    if cid:
                        ex_s = existing_ratings_single.get((indiv_cat, cid), "")
                        if ex_s and ex_s != TBC_GRADE:
                            existing_grade = ex_s
                        p_info = prior_single.get((cid, indiv_cat))
                        if p_info:
                            prior_year, prior_grade = p_info

                    eff_team = (
                        parsed_team
                        if parsed_team is not None
                        else (comp.club_team_tier if comp else None)
                    )
                    lsig = ladder_by_lp.get(lp_id, {}) if lp_id else {}
                    sugg = suggest_individual_rating(
                        category=indiv_cat,
                        team_tier=eff_team,
                        ladder_div=lsig.get("ladder_division"),
                        ladder_matches_recent=lsig.get("ladder_matches_recent", 0),
                        ladder_win_rate=lsig.get("ladder_win_rate"),
                        ladder_div_delta=lsig.get("ladder_div_delta"),
                        prior_brookside_grade=prior_grade or None,
                        prior_brookside_year=prior_year,
                        target_year=edition.year,
                        prior_brookside_finish=brookside_finishes.get(cid) if cid else None,
                        prior_champs_finish=champs_finishes.get(cid) if cid else None,
                    )

                    if parsed_grade and parsed_grade != TBC_GRADE:
                        auto_grade = parsed_grade
                        auto_grade_source = f"CSV Grade: {parsed_grade}"
                    elif existing_grade:
                        auto_grade = existing_grade
                        auto_grade_source = f"Already set: {existing_grade}"
                    elif (
                        prior_grade or sugg.confidence in {"high", "medium"}
                    ) and sugg.suggested_grade != TBC_GRADE:
                        auto_grade = sugg.suggested_grade
                        if prior_grade:
                            auto_grade_source = (
                                f"Prior {prior_year}: {prior_grade}"
                                if prior_grade == auto_grade
                                else f"Prior {prior_year}: {prior_grade} → {auto_grade}"
                            )
                        else:
                            auto_grade_source = (
                                f"Engine ({sugg.confidence.title()}): {auto_grade}"
                            )
                    else:
                        auto_grade = TBC_GRADE
                        auto_grade_source = "Gap / New Player (TBC)"
                else:
                    auto_grade = TBC_GRADE
                    auto_grade_source = (
                        "Mixed gap (set gender)"
                        if rating_cat == "mixed"
                        else "Unresolved rating"
                    )

        item["inferred_gender"] = (
            row_meta["gender_category"]
            if (row_meta is not None and row_meta["gender_category"] in {"men", "women"})
            else (
                genders.get(matched_members[0].get("competitor_id") or -1, "")
                or in_csv_gender_by_lp.get(matched_members[0].get("ladder_player_id") or -1, "")
                or in_csv_gender_by_person_key.get(item["person_key"], "")
                if len(matched_members) == 1
                else ""
            )
        )
        item["existing_grade"] = existing_grade
        item["prior_grade"] = prior_grade
        item["prior_year"] = prior_year
        item["auto_grade"] = auto_grade
        item["auto_grade_source"] = auto_grade_source

        if already_in_draw:
            duplicates += 1
        elif row_meta is not None and all(m["status"] == "matched" for m in matched_members):
            matched_ready += 1
        else:
            needs_review += 1

        rows_out.append(item)

    doubles_pairings: list[dict] = []
    if not uses_hc:
        def _to_matcher_row(r: dict) -> dict:
            return {
                "row_index": r["row_index"],
                "raw_name": r["members"][0]["raw_name"],
                "matched_display_name": r["members"][0].get("matched_display_name"),
                "competitor_id": r["members"][0].get("competitor_id"),
                "ladder_player_id": r["members"][0].get("ladder_player_id"),
                "member_id": r.get("member_id", ""),
                "comment": r.get("notes", ""),
            }

        active_events: list[tuple[str, str, list[dict]]] = []
        context_events: list[tuple[str, str, list[dict]]] = []
        for ev_k in ("mens_doubles", "womens_doubles", "mixed_doubles"):
            ev_label = CANONICAL_EVENTS[ev_k]["name"]
            all_ev_rows = [
                _to_matcher_row(r)
                for r in rows_out
                if r["event_key"] == ev_k and len(r["members"]) == 1
            ]
            active_ev_rows = [
                _to_matcher_row(r)
                for r in rows_out
                if r["event_key"] == ev_k
                and not r["already_in_draw"]
                and len(r["members"]) == 1
            ]
            if all_ev_rows:
                context_events.append((ev_k, ev_label, all_ev_rows))
            if active_ev_rows:
                active_events.append((ev_k, ev_label, active_ev_rows))

        if active_events:
            doubles_pairings = match_all_doubles_events_from_comments(
                active_events=active_events,
                context_events=context_events,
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
        "filtered_out_rows": filtered_out_rows,
        "events_detected": events_detected,
        "doubles_pairings": doubles_pairings,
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
        members_list = list(ent.members.all())
        if ent.feeder_match_id is not None and not members_list:
            continue
        draw = ent.draw
        if draw.gender_category not in {
            Draw.GenderCategory.MEN,
            Draw.GenderCategory.WOMEN,
            Draw.GenderCategory.MIXED,
        }:
            continue
        cids = [
            m.competitor_id
            for m in sorted(members_list, key=lambda x: x.slot)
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
            TournamentMatch.objects.filter(
                draw=draw,
                winner__isnull=True,
                outcome_type=TournamentMatch.OutcomeType.UNPLAYED,
                handicap_snapshot_json__isnull=False,
            ).filter(
                Q(entrant_a=ent) | Q(entrant_b=ent)
            ).update(handicap_snapshot_json=None)
            updated += 1

    return updated


def commit_csv_entries(
    *,
    edition: CompetitionEdition,
    event_key: str = "auto",
    rows: list[dict],
    create_draw_if_missing: bool = True,
    auto_assign_ratings: bool = True,
) -> dict:
    if event_key != "auto" and event_key not in CANONICAL_EVENTS:
        raise ValueError(f"Unsupported event_key {event_key!r}.")

    with transaction.atomic():
        uses_hc = edition_uses_handicap(edition)
        draw_cache: dict[str, tuple[Draw, set[tuple[int, ...]], set[int]]] = {}
        draws_touched: list[str] = []

        def _get_draw_bucket(ev_k: str) -> tuple[Draw, set[tuple[int, ...]], set[int]]:
            if ev_k in draw_cache:
                return draw_cache[ev_k]
            ev_meta = CANONICAL_EVENTS[ev_k]
            draw_obj = Draw.objects.filter(edition=edition, slug=ev_meta["slug"]).first()
            if draw_obj is None:
                if not create_draw_if_missing:
                    raise ValueError(
                        f"Draw '{ev_meta['slug']}' does not exist in {edition.name}."
                    )
                draw_obj = Draw.objects.create(
                    edition=edition,
                    name=ev_meta["name"],
                    slug=ev_meta["slug"],
                    gender_category=ev_meta["gender_category"],
                    is_doubles=bool(ev_meta["is_doubles"]),
                    draw_format=Draw.DrawFormat.KNOCKOUT,
                )
            pair_sets, single_ids, _ = _existing_draw_member_sets(edition, ev_meta)
            draw_cache[ev_k] = (draw_obj, pair_sets, single_ids)
            return draw_cache[ev_k]

        entrants_created = 0
        entrants_skipped_duplicate = 0
        competitors_created = 0
        ratings_created = 0
        ratings_auto_assigned = 0
        touched_comps_by_id: dict[int, Competitor] = {}
        created_by_norm: dict[str, Competitor] = {}
        touched_mixed_pairs: list[tuple[int, int]] = []
        in_csv_gender: dict[int, str] = {}
        single_rating_objs: dict[tuple[str, int], EditionRating] = {}
        explicit_csv_single_keys: set[tuple[str, int]] = set()
        mixed_solo_entries: list[tuple[Competitor, str]] = []

        for idx, row in enumerate(rows, start=1):
            if row.get("skip"):
                continue

            row_ev_key = (row.get("event_key") or "").strip() or event_key
            row_meta = CANONICAL_EVENTS.get(row_ev_key)
            if row_meta is None:
                raise ValueError(
                    f"Row {idx}: unrecognized event_key {row_ev_key!r}."
                )

            row_is_doubles = bool(row_meta["is_doubles"])
            rating_cat = row_meta["rating_category"]
            member_gender = (
                row_meta["gender_category"]
                if row_meta["gender_category"] in {"men", "women"}
                else ""
            )

            member_specs = row.get("members") or []
            if row_is_doubles and len(member_specs) not in {1, 2}:
                raise ValueError(
                    f"Row {idx}: doubles event requires 1 or 2 resolved members."
                )
            if not row_is_doubles and len(member_specs) != 1:
                raise ValueError(f"Row {idx}: singles event requires 1 resolved member.")

            draw, existing_pair_sets, existing_single_ids = _get_draw_bucket(row_ev_key)
            if draw.slug not in draws_touched:
                draws_touched.append(draw.slug)

            team_tier = row.get("parsed_team")
            resolved_comps: list[Competitor] = []
            for m_spec in member_specs:
                cid_in = m_spec.get("competitor_id")
                lp_id_in = m_spec.get("ladder_player_id")
                raw_name_in = m_spec.get("raw_name", "")
                explicit_m_gender = (m_spec.get("gender") or "").strip().lower()
                eff_gender = (
                    explicit_m_gender
                    if explicit_m_gender in {"men", "women"}
                    else member_gender
                )
                if cid_in is None and lp_id_in is None:
                    norm_in = normalize_name(normalize_csv_person_name(raw_name_in))
                    reused = created_by_norm.get(norm_in) if norm_in else None
                    if reused is not None:
                        cid_in = reused.id
                comp, created_new = resolve_or_create_competitor(
                    competitor_id=cid_in,
                    ladder_player_id=lp_id_in,
                    raw_name=raw_name_in,
                    gender=eff_gender,
                    club_team_tier=team_tier if len(member_specs) == 1 else None,
                )
                if created_new:
                    competitors_created += 1
                    if cid_in is None and lp_id_in is None and comp.normalized_full_name:
                        created_by_norm[comp.normalized_full_name] = comp
                resolved_comps.append(comp)
                touched_comps_by_id[comp.id] = comp
                if eff_gender in {"men", "women"}:
                    in_csv_gender.setdefault(comp.id, eff_gender)

            if len(resolved_comps) == 2 and resolved_comps[0].id == resolved_comps[1].id:
                raise ValueError(
                    f"Row {idx}: doubles pair cannot reference the same player twice."
                )

            if len(resolved_comps) == 1:
                cid_only = resolved_comps[0].id
                if cid_only in existing_single_ids:
                    entrants_skipped_duplicate += 1
                    continue
                existing_single_ids.add(cid_only)
            else:
                pair_key = tuple(sorted(c.id for c in resolved_comps))
                if pair_key in existing_pair_sets:
                    entrants_skipped_duplicate += 1
                    continue
                if not uses_hc and not draw.matches.exists():
                    solo_to_upgrade = [
                        ent
                        for ent in draw.entrants.filter(
                            is_bye=False,
                            members__competitor_id__in=[c.id for c in resolved_comps],
                        )
                        .prefetch_related("members")
                        .distinct()
                        if len(list(ent.members.all())) == 1
                    ]
                    for solo_ent in solo_to_upgrade:
                        for sm in solo_ent.members.all():
                            if sm.competitor_id:
                                existing_single_ids.discard(sm.competitor_id)
                        solo_ent.delete()
                existing_pair_sets.add(pair_key)
                for c in resolved_comps:
                    existing_single_ids.add(c.id)

            raw_label = " & ".join(c.full_display_name for c in resolved_comps)
            ent = DrawEntrant.objects.create(
                draw=draw,
                raw_label=raw_label[:255],
                effective_grade=TBC_GRADE if uses_hc else "",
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

            if not uses_hc:
                continue

            parsed_grade = (
                normalize_historical_grade(row.get("grade")) if row.get("grade") else TBC_GRADE
            )
            notes = clean_display_name(row.get("notes", ""))

            if rating_cat == EditionRating.Category.MIXED:
                if len(resolved_comps) == 2:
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
                    mixed_solo_entries.append((resolved_comps[0], notes))
            else:
                for comp in resolved_comps:
                    rating_obj, r_created = EditionRating.objects.get_or_create(
                        edition=edition,
                        category=rating_cat,
                        competitor=comp,
                        defaults={
                            "grade": parsed_grade if len(resolved_comps) == 1 else TBC_GRADE,
                            "notes": notes,
                        },
                    )
                    if r_created:
                        ratings_created += 1
                    elif (
                        len(resolved_comps) == 1
                        and parsed_grade != TBC_GRADE
                        and rating_obj.grade == TBC_GRADE
                    ):
                        rating_obj.grade = parsed_grade
                        rating_obj.save(update_fields=["grade", "updated_at"])
                    if len(resolved_comps) == 1 and parsed_grade != TBC_GRADE:
                        explicit_csv_single_keys.add((rating_cat, comp.id))
                    single_rating_objs[(rating_cat, comp.id)] = rating_obj

        # Ensure solo Mixed doubles entrants with resolvable gender get an individual rating row
        if uses_hc and mixed_solo_entries and touched_comps_by_id:
            resolved_genders = _resolve_genders_for_competitors(
                touched_comps_by_id,
                list(edition.ratings.all()),
                list(edition.draws.prefetch_related("entrants__members")),
            )
            for comp, notes in mixed_solo_entries:
                g = comp.gender or in_csv_gender.get(comp.id) or resolved_genders.get(comp.id, "")
                if g in {"men", "women"}:
                    if not comp.gender:
                        comp.gender = g
                        comp.save(update_fields=["gender", "updated_at"])
                    if (g, comp.id) not in single_rating_objs:
                        rating_obj, r_created = EditionRating.objects.get_or_create(
                            edition=edition,
                            category=g,
                            competitor=comp,
                            defaults={"grade": TBC_GRADE, "notes": notes},
                        )
                        if r_created:
                            ratings_created += 1
                        single_rating_objs[(g, comp.id)] = rating_obj

        if uses_hc and auto_assign_ratings and single_rating_objs:
            lp_ids = list(
                {
                    c.ladder_player_id
                    for c in touched_comps_by_id.values()
                    if c.ladder_player_id and not c.is_anonymized
                }
            )
            ladder_by_lp = _fetch_ladder_signals_by_lp_ids(edition, lp_ids)
            prior_single, _, brookside_finishes, champs_finishes = (
                _fetch_prior_brookside_and_finishes(
                    edition, set(touched_comps_by_id.keys())
                )
            )
            for (cat, cid), rating_obj in single_rating_objs.items():
                if (cat, cid) in explicit_csv_single_keys:
                    continue
                if normalize_historical_grade(rating_obj.grade) != TBC_GRADE:
                    continue
                comp = touched_comps_by_id.get(cid)
                if comp is None:
                    continue
                lsig = (
                    ladder_by_lp.get(comp.ladder_player_id, {})
                    if comp.ladder_player_id and not comp.is_anonymized
                    else {}
                )
                prior_info = prior_single.get((cid, cat))
                sugg = suggest_individual_rating(
                    category=cat,
                    team_tier=comp.club_team_tier,
                    ladder_div=lsig.get("ladder_division"),
                    ladder_matches_recent=lsig.get("ladder_matches_recent", 0),
                    ladder_win_rate=lsig.get("ladder_win_rate"),
                    ladder_div_delta=lsig.get("ladder_div_delta"),
                    prior_brookside_grade=prior_info[1] if prior_info else None,
                    prior_brookside_year=prior_info[0] if prior_info else None,
                    target_year=edition.year,
                    prior_brookside_finish=brookside_finishes.get(cid),
                    prior_champs_finish=champs_finishes.get(cid),
                )
                if (
                    prior_info is not None or sugg.confidence in {"high", "medium"}
                ) and sugg.suggested_grade != TBC_GRADE:
                    rating_obj.grade = sugg.suggested_grade
                    rating_obj.suggested_grade = sugg.suggested_grade
                    rating_obj.save(
                        update_fields=["grade", "suggested_grade", "updated_at"]
                    )
                    ratings_auto_assigned += 1

        if uses_hc:
            touched_comp_ids = set(touched_comps_by_id.keys())
            sync_draw_entrant_grades_for_edition(edition, competitor_ids=touched_comp_ids)
            for pair in touched_mixed_pairs:
                sync_draw_entrant_grades_for_edition(edition, mixed_pair=pair)

        return {
            "draw_slug": draws_touched[0] if draws_touched else "",
            "draws_touched": draws_touched,
            "entrants_created": entrants_created,
            "entrants_skipped_duplicate": entrants_skipped_duplicate,
            "competitors_created": competitors_created,
            "ratings_created": ratings_created,
            "ratings_auto_assigned": ratings_auto_assigned,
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


def _clear_downstream_from_source(
    match_obj: TournamentMatch, *, visited: set[int] | None = None
) -> list[int]:
    """
    Remove downstream entrant assignments fed by `match_obj` on unplayed/BYE matches,
    recursively resetting any auto-advanced BYE winners down the bracket.
    """
    if visited is None:
        visited = set()
    if match_obj.id in visited:
        return []
    visited.add(match_obj.id)

    cleared_ids: list[int] = []
    clearable_outcomes = {
        TournamentMatch.OutcomeType.UNPLAYED,
        TournamentMatch.OutcomeType.BYE,
    }
    for next_m in TournamentMatch.objects.filter(
        source_match_a=match_obj,
        outcome_type__in=clearable_outcomes,
    ):
        old_ent_id = next_m.entrant_a_id
        update_cols: list[str] = []
        if next_m.entrant_a_id is not None:
            next_m.entrant_a = None
            update_cols.append("entrant_a")
        if next_m.handicap_snapshot_json is not None:
            next_m.handicap_snapshot_json = None
            update_cols.append("handicap_snapshot_json")
        if next_m.outcome_type == TournamentMatch.OutcomeType.BYE or (
            old_ent_id is not None and next_m.winner_id == old_ent_id
        ):
            if next_m.winner_id is not None:
                next_m.winner = None
                update_cols.append("winner")
            if next_m.outcome_type != TournamentMatch.OutcomeType.UNPLAYED:
                next_m.outcome_type = TournamentMatch.OutcomeType.UNPLAYED
                update_cols.append("outcome_type")
        if update_cols:
            next_m.save(update_fields=update_cols)
            cleared_ids.append(next_m.id)
            cleared_ids.extend(_clear_downstream_from_source(next_m, visited=visited))

    for next_m in TournamentMatch.objects.filter(
        source_match_b=match_obj,
        outcome_type__in=clearable_outcomes,
    ):
        old_ent_id = next_m.entrant_b_id
        update_cols = []
        if next_m.entrant_b_id is not None:
            next_m.entrant_b = None
            update_cols.append("entrant_b")
        if next_m.handicap_snapshot_json is not None:
            next_m.handicap_snapshot_json = None
            update_cols.append("handicap_snapshot_json")
        if next_m.outcome_type == TournamentMatch.OutcomeType.BYE or (
            old_ent_id is not None and next_m.winner_id == old_ent_id
        ):
            if next_m.winner_id is not None:
                next_m.winner = None
                update_cols.append("winner")
            if next_m.outcome_type != TournamentMatch.OutcomeType.UNPLAYED:
                next_m.outcome_type = TournamentMatch.OutcomeType.UNPLAYED
                update_cols.append("outcome_type")
        if update_cols:
            next_m.save(update_fields=update_cols)
            cleared_ids.append(next_m.id)
            cleared_ids.extend(_clear_downstream_from_source(next_m, visited=visited))

    return cleared_ids


def propagate_match_winner(match_obj: TournamentMatch) -> list[int]:
    """
    Propagate match_obj.winner into downstream source_match_a / source_match_b slots,
    update Final champion_entrant / runner_up_entrant when applicable, and resolve
    any linked Plate feeder slots for Main Draw matches.
    Returns list of updated downstream / plate match IDs.
    """
    updated_match_ids: list[int] = []
    if match_obj.winner_id is not None:
        winner_ent = DrawEntrant.objects.filter(pk=match_obj.winner_id).first()
        for next_m in TournamentMatch.objects.filter(source_match_a=match_obj).select_related(
            "entrant_b", "round", "draw"
        ):
            if next_m.entrant_a_id != match_obj.winner_id:
                next_m.entrant_a_id = match_obj.winner_id
                update_cols = ["entrant_a"]
                if next_m.handicap_snapshot_json is not None:
                    next_m.handicap_snapshot_json = None
                    update_cols.append("handicap_snapshot_json")
                if (
                    winner_ent is not None
                    and not winner_ent.is_bye
                    and next_m.entrant_b is not None
                    and next_m.entrant_b.is_bye
                    and (
                        (
                            next_m.winner_id is None
                            and next_m.outcome_type == TournamentMatch.OutcomeType.UNPLAYED
                        )
                        or next_m.outcome_type == TournamentMatch.OutcomeType.BYE
                    )
                ):
                    next_m.outcome_type = TournamentMatch.OutcomeType.BYE
                    next_m.winner_id = match_obj.winner_id
                    update_cols.extend(["outcome_type", "winner"])
                next_m.save(update_fields=update_cols)
                updated_match_ids.append(next_m.id)
                if next_m.winner_id == match_obj.winner_id and next_m.outcome_type == TournamentMatch.OutcomeType.BYE:
                    updated_match_ids.extend(propagate_match_winner(next_m))
        for next_m in TournamentMatch.objects.filter(source_match_b=match_obj).select_related(
            "entrant_a", "round", "draw"
        ):
            if next_m.entrant_b_id != match_obj.winner_id:
                next_m.entrant_b_id = match_obj.winner_id
                update_cols = ["entrant_b"]
                if next_m.handicap_snapshot_json is not None:
                    next_m.handicap_snapshot_json = None
                    update_cols.append("handicap_snapshot_json")
                if (
                    winner_ent is not None
                    and not winner_ent.is_bye
                    and next_m.entrant_a is not None
                    and next_m.entrant_a.is_bye
                    and (
                        (
                            next_m.winner_id is None
                            and next_m.outcome_type == TournamentMatch.OutcomeType.UNPLAYED
                        )
                        or next_m.outcome_type == TournamentMatch.OutcomeType.BYE
                    )
                ):
                    next_m.outcome_type = TournamentMatch.OutcomeType.BYE
                    next_m.winner_id = match_obj.winner_id
                    update_cols.extend(["outcome_type", "winner"])
                next_m.save(update_fields=update_cols)
                updated_match_ids.append(next_m.id)
                if next_m.winner_id == match_obj.winner_id and next_m.outcome_type == TournamentMatch.OutcomeType.BYE:
                    updated_match_ids.extend(propagate_match_winner(next_m))
    else:
        updated_match_ids.extend(_clear_downstream_from_source(match_obj))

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

    if not draw.is_plate:
        from competitions.services.plate_builder import resolve_plate_feeders_for_match

        updated_match_ids.extend(resolve_plate_feeders_for_match(match_obj))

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
                    notif_ctx = capture_match_notification_context(m)
                    m.winner_id = other_id
                    m.outcome_type = TournamentMatch.OutcomeType.WALKOVER
                    m.raw_score = m.raw_score or "W/O"
                    m.save(update_fields=["winner", "outcome_type", "raw_score"])
                    walkovers += 1
                    propagated.extend(propagate_match_winner(m))
                    notify_tournament_match_decided(
                        m,
                        prev_winner_id=notif_ctx["prev_winner_id"],
                        pending_plate_entrant_ids=notif_ctx[
                            "pending_plate_entrant_ids"
                        ],
                    )
        return {
            "mode": "bye_walkover",
            "walkovers_awarded": walkovers,
            "propagated_match_ids": propagated,
        }

    raise ValueError(f"Unsupported withdrawal mode {mode!r}.")
