import base64
import datetime
import hashlib
import io
import re
from urllib.parse import urlencode, urlsplit

from django.conf import settings
from django.db import transaction
from django.db.models import Prefetch, Q
from django.utils import timezone
from django.utils.html import escape
from PIL import Image, ImageDraw, ImageFont

from competitions.models import (
    CompetitionEdition,
    Draw,
    DrawEntrant,
    DrawEntrantMember,
    TournamentMatch,
    draw_sort_key,
)
from competitions.privacy import (
    format_entrant_label_for_mode,
    format_member_name_for_mode,
)
from competitions.services.plate_builder import compute_match_handicap_snapshot

DECIDED_OUTCOMES = {
    TournamentMatch.OutcomeType.COMPLETED,
    TournamentMatch.OutcomeType.WALKOVER,
    TournamentMatch.OutcomeType.RETIRED,
    TournamentMatch.OutcomeType.DEFAULT,
}

_HEX_COLOR_RE = re.compile(r"^#[0-9a-fA-F]{6}$")
_NATURAL_TOKEN_RE = re.compile(r"(\d+)")
_TIME_RE = re.compile(r"^(\d{1,2}):(\d{2})(?::(\d{2}))?$")

_FONT_BOLD_CANDIDATES = (
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
    "/usr/share/fonts/truetype/noto/NotoSans-Bold.ttf",
)
_FONT_REGULAR_CANDIDATES = (
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
    "/usr/share/fonts/truetype/noto/NotoSans-Regular.ttf",
)


def normalize_privacy_mode(names_param: str | None) -> str:
    """Map external query param ('initial' | 'first') to internal privacy mode."""
    cleaned = (names_param or "").strip().lower()
    if cleaned in {"first", "first_only"}:
        return "first_only"
    return "initial"


def privacy_query_param(privacy_mode: str) -> str:
    """Map internal privacy mode back to external query param value."""
    return "first" if privacy_mode == "first_only" else "initial"


def is_match_scheduled(match_obj: TournamentMatch) -> bool:
    return bool(
        (match_obj.scheduled_court or "").strip()
        or match_obj.scheduled_start_time is not None
        or match_obj.schedule_slot_order is not None
        or (match_obj.schedule_note or "").strip()
    )


def format_time_hhmm(value: datetime.time | None) -> str | None:
    if value is None:
        return None
    return value.strftime("%H:%M")


def parse_optional_time(raw: str | None) -> datetime.time | None:
    if raw is None:
        return None
    cleaned = raw.strip()
    if not cleaned:
        return None
    match = _TIME_RE.fullmatch(cleaned)
    if not match:
        raise ValueError(
            f"Invalid start time {raw!r}. Expected HH:MM (24-hour format)."
        )
    hour = int(match.group(1))
    minute = int(match.group(2))
    second = int(match.group(3) or "0")
    if not (0 <= hour <= 23 and 0 <= minute <= 59 and 0 <= second <= 59):
        raise ValueError(
            f"Invalid start time {raw!r}. Expected HH:MM (24-hour format)."
        )
    return datetime.time(hour, minute, second)


def _natural_court_key(court: str) -> tuple:
    cleaned = (court or "").strip().lower()
    if not cleaned:
        return (1, ())
    parts = [
        (0, int(tok)) if tok.isdigit() else (1, tok)
        for tok in _NATURAL_TOKEN_RE.split(cleaned)
        if tok
    ]
    return (0, tuple(parts))


def sort_finals_matches(
    matches: list[TournamentMatch],
) -> list[TournamentMatch]:
    """
    Sort Finals Day matches deterministically:
    - Scheduled matches before unscheduled.
    - Scheduled: explicit slot order first (so "Followed by" slots stay between
      timed slots), then chronological start time, then natural court order,
      then canonical draw order.
    - Unscheduled: canonical draw order (Main 5-event order, then Plate).
    """

    def _key(m: TournamentMatch):
        scheduled = is_match_scheduled(m)
        if not scheduled:
            return (1, (1, 0), (1, datetime.time(23, 59, 59)), (1, ()), draw_sort_key(m.draw))
        slot_key = (
            (0, int(m.schedule_slot_order))
            if m.schedule_slot_order is not None
            else (1, 999999)
        )
        time_key = (
            (0, m.scheduled_start_time)
            if m.scheduled_start_time is not None
            else (1, datetime.time(23, 59, 59))
        )
        court_key = _natural_court_key(m.scheduled_court or "")
        return (0, slot_key, time_key, court_key, draw_sort_key(m.draw))

    return sorted(matches, key=_key)


def _finals_match_queryset(edition: CompetitionEdition):
    member_qs = DrawEntrantMember.objects.select_related(
        "competitor__ladder_player"
    ).order_by("slot", "id")
    entrant_prefetch_fields = (
        Prefetch("members", queryset=member_qs),
        "feeder_match__entrant_a__members__competitor",
        "feeder_match__entrant_b__members__competitor",
        "feeder_eligible_entrant__members__competitor",
    )
    return (
        TournamentMatch.objects.filter(draw__edition=edition)
        .select_related(
            "draw__edition__competition",
            "draw__edition__handicap_ruleset",
            "round",
            "entrant_a__feeder_match__round",
            "entrant_a__feeder_eligible_entrant",
            "entrant_b__feeder_match__round",
            "entrant_b__feeder_eligible_entrant",
            "source_match_a__entrant_a",
            "source_match_a__entrant_b",
            "source_match_b__entrant_a",
            "source_match_b__entrant_b",
        )
        .prefetch_related(
            *[f"entrant_a__{p}" if isinstance(p, str) else Prefetch(f"entrant_a__{p.prefetch_to}", queryset=p.queryset) for p in entrant_prefetch_fields],
            *[f"entrant_b__{p}" if isinstance(p, str) else Prefetch(f"entrant_b__{p.prefetch_to}", queryset=p.queryset) for p in entrant_prefetch_fields],
            Prefetch("source_match_a__entrant_a__members", queryset=member_qs),
            Prefetch("source_match_a__entrant_b__members", queryset=member_qs),
            Prefetch("source_match_b__entrant_a__members", queryset=member_qs),
            Prefetch("source_match_b__entrant_b__members", queryset=member_qs),
        )
    )


def get_edition_finals_matches(
    edition: CompetitionEdition,
) -> tuple[list[TournamentMatch], list[str]]:
    """
    Return (finals_matches, draws_without_final) for an edition.
    For each draw, picks the Final match in its highest round_number round
    (where round.name.lower() == 'final' or it is the sole match in that round).
    """
    draws = sorted(
        edition.draws.prefetch_related("rounds").all(),
        key=draw_sort_key,
    )
    if not draws:
        return [], []

    draw_ids = [d.id for d in draws]
    all_matches = list(
        _finals_match_queryset(edition)
        .filter(draw_id__in=draw_ids)
        .order_by("draw_id", "-round__round_number", "position_in_round", "id")
    )
    matches_by_draw: dict[int, list[TournamentMatch]] = {}
    for m in all_matches:
        matches_by_draw.setdefault(m.draw_id, []).append(m)

    finals: list[TournamentMatch] = []
    draws_without_final: list[str] = []

    for draw in draws:
        d_matches = matches_by_draw.get(draw.id, [])
        if not d_matches:
            draws_without_final.append(draw.name)
            continue
        max_rn = max(m.round.round_number for m in d_matches)
        top_matches = [m for m in d_matches if m.round.round_number == max_rn]
        final_named = [
            m for m in top_matches if (m.round.name or "").strip().lower() == "final"
        ]
        if final_named:
            chosen = sorted(final_named, key=lambda x: (x.position_in_round, x.id))[0]
            finals.append(chosen)
        elif len(top_matches) == 1:
            finals.append(top_matches[0])
        else:
            draws_without_final.append(draw.name)

    return sort_finals_matches(finals), draws_without_final


def count_scheduled_finals_matches(edition: CompetitionEdition) -> int:
    """Efficient single query counting scheduled Final matches for an edition."""
    finals, _ = get_edition_finals_matches(edition)
    return sum(1 for m in finals if is_match_scheduled(m))


def edition_finals_schedule_counts(edition: CompetitionEdition) -> tuple[bool, int]:
    """Return (has_finals_schedule, finals_scheduled_count) with minimal queries."""
    scheduled_qs = TournamentMatch.objects.filter(draw__edition=edition).filter(
        ~Q(scheduled_court="")
        | Q(scheduled_start_time__isnull=False)
        | Q(schedule_slot_order__isnull=False)
        | ~Q(schedule_note="")
    )
    cnt = scheduled_qs.count()
    return (cnt > 0, cnt)


def _format_score_display(match_obj: TournamentMatch) -> str:
    sets = match_obj.sets_json or []
    parts: list[str] = []
    for s in sets:
        if not isinstance(s, dict):
            continue
        a = s.get("a")
        b = s.get("b")
        tb = s.get("tb")
        if a is None or b is None:
            continue
        if tb is not None:
            parts.append(f"{a}-{b}({tb})")
        else:
            parts.append(f"{a}-{b}")
    if parts:
        score = ", ".join(parts)
        if match_obj.outcome_type == TournamentMatch.OutcomeType.RETIRED:
            return f"{score} (Ret)"
        return score

    outcome = (match_obj.outcome_type or "").lower()
    if outcome == TournamentMatch.OutcomeType.WALKOVER:
        return "Walkover"
    if outcome == TournamentMatch.OutcomeType.RETIRED:
        return (match_obj.raw_score or "Retired").strip()
    if outcome == TournamentMatch.OutcomeType.DEFAULT:
        return "Default"
    return (match_obj.raw_score or "").strip()


def _format_side_label(
    entrant: DrawEntrant | None,
    source_match: TournamentMatch | None,
    *,
    privacy_mode: str,
) -> tuple[str, bool]:
    """Return (display_label, is_resolved)."""
    if entrant is not None:
        if entrant.is_bye:
            return "BYE", True
        lbl = format_entrant_label_for_mode(entrant, privacy_mode=privacy_mode)
        if lbl:
            return lbl, True
    if source_match is not None:
        sa = source_match.entrant_a
        sb = source_match.entrant_b
        if (
            sa is not None
            and sb is not None
            and not sa.is_bye
            and not sb.is_bye
        ):
            la = format_entrant_label_for_mode(sa, privacy_mode=privacy_mode)
            lb = format_entrant_label_for_mode(sb, privacy_mode=privacy_mode)
            if la and lb:
                return f"Winner of {la} / {lb}", False
    return "TBC", False


def _serialize_entrant_members_for_mode(
    entrant: DrawEntrant | None, *, privacy_mode: str
) -> list[dict]:
    if entrant is None or entrant.is_bye:
        return []
    members = sorted(entrant.members.all(), key=lambda m: (m.slot, m.id or 0))
    out: list[dict] = []
    for member in members:
        comp = member.competitor
        is_anon = bool(comp and comp.is_anonymized)
        lp_is_anon = bool(
            comp is None
            or is_anon
            or (comp.ladder_player is not None and comp.ladder_player.is_anonymized)
        )
        out.append(
            {
                "slot": member.slot,
                "competitor_id": comp.id if comp is not None else None,
                "competitor_slug": (
                    (comp.slug or str(comp.id)) if comp is not None else None
                ),
                "display_name": format_member_name_for_mode(
                    member, privacy_mode=privacy_mode
                ),
                "is_anonymized": is_anon,
                "ladder_player_id": None if lp_is_anon else comp.ladder_player_id,
                "ladder_player_slug": (
                    None
                    if (lp_is_anon or comp.ladder_player is None)
                    else (comp.ladder_player.slug or str(comp.ladder_player_id))
                ),
            }
        )
    return out


def _fmt_pts(val: int) -> str:
    if val > 0:
        return f"+{val}"
    return str(val)


def _format_handicap_summary(match_obj: TournamentMatch) -> str:
    edition = match_obj.draw.edition
    if edition.handicap_ruleset_id is None:
        return ""
    if match_obj.entrant_a is None or match_obj.entrant_b is None:
        return ""
    if match_obj.entrant_a.is_bye or match_obj.entrant_b.is_bye:
        return ""
    snap = match_obj.handicap_snapshot_json
    if not isinstance(snap, dict) or snap.get("status") != "ok":
        snap = compute_match_handicap_snapshot(match_obj)
    if not isinstance(snap, dict) or snap.get("status") != "ok":
        return ""

    grade_a = (snap.get("effective_grade_a") or "").strip()
    grade_b = (snap.get("effective_grade_b") or "").strip()
    if not grade_a or not grade_b or grade_a == "TBC" or grade_b == "TBC":
        return ""

    hs = snap.get("higher_serving") or {}
    ls = snap.get("lower_serving") or {}
    if isinstance(hs, dict) and isinstance(ls, dict) and "higher" in hs and "lower" in ls:
        h_s = f"{_fmt_pts(int(hs['higher']))} / {_fmt_pts(int(hs['lower']))}"
        l_s = f"{_fmt_pts(int(ls['lower']))} / {_fmt_pts(int(ls['higher']))}"
        if grade_a == grade_b:
            return f"Grades {grade_a} vs {grade_b} · Scratch ({h_s})"
        return f"Grades {grade_a} vs {grade_b} · Higher srv {h_s}, Lower srv {l_s}"
    return f"Grades {grade_a} vs {grade_b}"


def _serialize_finals_match(
    match_obj: TournamentMatch,
    *,
    privacy_mode: str,
    include_organiser_fields: bool = False,
) -> dict:
    label_a, resolved_a = _format_side_label(
        match_obj.entrant_a, match_obj.source_match_a, privacy_mode=privacy_mode
    )
    label_b, resolved_b = _format_side_label(
        match_obj.entrant_b, match_obj.source_match_b, privacy_mode=privacy_mode
    )
    winner_side = None
    if match_obj.winner_id is not None:
        if match_obj.winner_id == match_obj.entrant_a_id:
            winner_side = "a"
        elif match_obj.winner_id == match_obj.entrant_b_id:
            winner_side = "b"

    is_decided = bool(
        match_obj.outcome_type in DECIDED_OUTCOMES
        or (
            match_obj.winner_id is not None
            and match_obj.outcome_type != TournamentMatch.OutcomeType.BYE
        )
    )
    base = {
        "match_id": match_obj.id,
        "draw_id": match_obj.draw_id,
        "draw_slug": match_obj.draw.slug,
        "draw_name": match_obj.draw.name,
        "gender_category": match_obj.draw.gender_category,
        "is_doubles": bool(match_obj.draw.is_doubles),
        "is_plate": bool(match_obj.draw.is_plate),
        "round_name": match_obj.round.name,
        "scheduled_court": (match_obj.scheduled_court or "").strip(),
        "scheduled_start_time": format_time_hhmm(match_obj.scheduled_start_time),
        "schedule_slot_order": match_obj.schedule_slot_order,
        "schedule_note": (match_obj.schedule_note or "").strip(),
        "is_scheduled": is_match_scheduled(match_obj),
        "entrant_a_label": label_a,
        "entrant_a_resolved": resolved_a,
        "entrant_a_grade": (match_obj.entrant_a.effective_grade if match_obj.entrant_a else ""),
        "entrant_a_seed": (match_obj.entrant_a.seed if match_obj.entrant_a else None),
        "entrant_a_members": _serialize_entrant_members_for_mode(
            match_obj.entrant_a, privacy_mode=privacy_mode
        ),
        "entrant_b_label": label_b,
        "entrant_b_resolved": resolved_b,
        "entrant_b_grade": (match_obj.entrant_b.effective_grade if match_obj.entrant_b else ""),
        "entrant_b_seed": (match_obj.entrant_b.seed if match_obj.entrant_b else None),
        "entrant_b_members": _serialize_entrant_members_for_mode(
            match_obj.entrant_b, privacy_mode=privacy_mode
        ),
        "winner_side": winner_side,
        "outcome_type": match_obj.outcome_type,
        "is_decided": is_decided,
        "score_display": _format_score_display(match_obj) if is_decided else "",
        "handicap_summary": _format_handicap_summary(match_obj),
    }

    if include_organiser_fields:
        priv_a, _ = _format_side_label(
            match_obj.entrant_a, match_obj.source_match_a, privacy_mode="initial"
        )
        priv_b, _ = _format_side_label(
            match_obj.entrant_b, match_obj.source_match_b, privacy_mode="initial"
        )
        base["privacy_preview_a"] = priv_a
        base["privacy_preview_b"] = priv_b

    return base


def _compute_schedule_version(
    edition: CompetitionEdition,
    scheduled_items: list[dict],
) -> str:
    h = hashlib.sha256()
    h.update((edition.name or "").encode("utf-8"))
    h.update(str(edition.end_date or "").encode("utf-8"))
    h.update((edition.finals_day_notes or "").encode("utf-8"))
    for item in scheduled_items:
        parts = (
            str(item["match_id"]),
            item["scheduled_court"],
            str(item["scheduled_start_time"] or ""),
            str(item["schedule_slot_order"] or ""),
            item["schedule_note"],
            item["entrant_a_label"],
            item["entrant_b_label"],
            str(item["winner_side"] or ""),
            item["outcome_type"],
            item["score_display"],
            item["handicap_summary"],
        )
        h.update("|".join(parts).encode("utf-8"))
        h.update(b"\n")
    return h.hexdigest()[:12]


def _unique_courts(items: list[dict]) -> list[str]:
    courts = {item["scheduled_court"] for item in items if item["scheduled_court"]}
    return sorted(courts, key=_natural_court_key)


def build_public_finals_schedule(
    edition: CompetitionEdition,
    *,
    authenticated: bool,
    privacy_mode_override: str | None = None,
) -> dict:
    """
    Build the Finals Order of Play payload.
    For public JSON responses, privacy_mode is 'full' when authenticated else 'initial'.
    For external shares/PNG/HTML, ALWAYS pass privacy_mode_override='initial' or 'first_only'.
    """
    if privacy_mode_override is not None:
        privacy_mode = privacy_mode_override
    else:
        privacy_mode = "full" if authenticated else "initial"

    finals_matches, _ = get_edition_finals_matches(edition)
    scheduled_matches = [m for m in finals_matches if is_match_scheduled(m)]
    items = [
        _serialize_finals_match(m, privacy_mode=privacy_mode)
        for m in scheduled_matches
    ]
    return {
        "edition_id": edition.id,
        "competition_slug": edition.competition.slug,
        "competition_name": edition.competition.name,
        "competition_type": edition.competition.competition_type,
        "accent_color": edition.competition.accent_color or "",
        "year": edition.year,
        "edition_name": edition.name,
        "finals_date": edition.end_date,
        "finals_day_notes": edition.finals_day_notes or "",
        "is_public": bool(edition.is_public),
        "is_authenticated_view": (privacy_mode == "full"),
        "scheduled_count": len(items),
        "total_finals_count": len(finals_matches),
        "courts": _unique_courts(items),
        "schedule_version": _compute_schedule_version(edition, items),
        "matches": items,
    }


def build_organiser_finals_schedule(edition: CompetitionEdition) -> dict:
    """Build full Finals Day Order of Play editor payload (organiser-only)."""
    finals_matches, draws_without_final = get_edition_finals_matches(edition)
    items = [
        _serialize_finals_match(
            m, privacy_mode="full", include_organiser_fields=True
        )
        for m in finals_matches
    ]
    scheduled_items = [item for item in items if item["is_scheduled"]]
    return {
        "edition_id": edition.id,
        "competition_slug": edition.competition.slug,
        "competition_name": edition.competition.name,
        "competition_type": edition.competition.competition_type,
        "accent_color": edition.competition.accent_color or "",
        "year": edition.year,
        "edition_name": edition.name,
        "finals_date": edition.end_date,
        "finals_day_notes": edition.finals_day_notes or "",
        "is_public": bool(edition.is_public),
        "scheduled_count": len(scheduled_items),
        "total_finals_count": len(items),
        "courts": _unique_courts(scheduled_items),
        "draws_without_final": draws_without_final,
        "schedule_version": _compute_schedule_version(edition, scheduled_items),
        "matches": items,
    }


def save_organiser_finals_schedule(
    edition: CompetitionEdition,
    *,
    finals_day_notes: str | None = None,
    slots: list[dict],
) -> dict:
    """Validate and atomically persist Finals Day Order of Play edits."""
    with transaction.atomic():
        if finals_day_notes is not None:
            edition.finals_day_notes = finals_day_notes.strip()
            edition.save(update_fields=["finals_day_notes", "updated_at"])

        if slots:
            match_ids = [int(s["match_id"]) for s in slots]
            if len(match_ids) != len(set(match_ids)):
                raise ValueError("Duplicate match_id in Finals Day schedule payload.")

            matches_by_id = {
                m.id: m
                for m in TournamentMatch.objects.filter(
                    pk__in=match_ids,
                    draw__edition=edition,
                ).select_related("draw")
            }
            missing = [mid for mid in match_ids if mid not in matches_by_id]
            if missing:
                raise ValueError(
                    f"Match ID(s) do not belong to {edition.name}: {missing}."
                )

            to_update: list[TournamentMatch] = []
            for slot in slots:
                m = matches_by_id[int(slot["match_id"])]
                court = str(slot.get("scheduled_court") or "").strip()[:64]
                note = str(slot.get("schedule_note") or "").strip()[:200]
                parsed_time = parse_optional_time(slot.get("scheduled_start_time"))
                raw_order = slot.get("schedule_slot_order")
                if raw_order is None or raw_order == "":
                    slot_order = None
                else:
                    slot_order = int(raw_order)
                    if not (1 <= slot_order <= 999):
                        raise ValueError(
                            f"Slot order must be between 1 and 999 (got {slot_order})."
                        )

                m.scheduled_court = court
                m.scheduled_start_time = parsed_time
                m.schedule_slot_order = slot_order
                m.schedule_note = note
                to_update.append(m)

            TournamentMatch.objects.bulk_update(
                to_update,
                [
                    "scheduled_court",
                    "scheduled_start_time",
                    "schedule_slot_order",
                    "schedule_note",
                ],
            )

    return build_organiser_finals_schedule(edition)


def _resolve_theme_palette(
    competition_slug: str,
    competition_type: str,
    accent_color: str = "",
) -> dict[str, str]:
    slug_low = (competition_slug or "").lower()
    type_low = (competition_type or "").lower()
    if "brookside" in slug_low or type_low == "handicap":
        return {
            "primary": "#8F3A24",
            "accent": "#8F3A24",
            "soft": "#FBEEE9",
            "badge_text": "#7C311D",
            "border": "#E5C5B8",
        }
    if (
        "summer" in slug_low
        or "championship" in slug_low
        or type_low == "championship"
    ):
        return {
            "primary": "#47704C",
            "accent": "#47704C",
            "soft": "#EDF4EE",
            "badge_text": "#2F4F33",
            "border": "#C5DAC8",
        }
    if accent_color and _HEX_COLOR_RE.fullmatch(accent_color.strip()):
        c = accent_color.strip()
        return {
            "primary": c,
            "accent": c,
            "soft": "#F1F5F9",
            "badge_text": c,
            "border": "#CBD5E1",
        }
    return {
        "primary": "#1D3557",
        "accent": "#1D3557",
        "soft": "#EBF0F8",
        "badge_text": "#1D3557",
        "border": "#CBD5E1",
    }


def _format_long_date(d: datetime.date | None) -> str:
    if d is None:
        return ""
    return f"{d.strftime('%A')} {d.day} {d.strftime('%B %Y')}"


def _load_font(size: int, *, bold: bool = False) -> ImageFont.ImageFont:
    candidates = _FONT_BOLD_CANDIDATES if bold else _FONT_REGULAR_CANDIDATES
    for path in candidates:
        try:
            return ImageFont.truetype(path, size=size)
        except OSError:
            continue
    try:
        return ImageFont.load_default(size=size)
    except TypeError:
        return ImageFont.load_default()


def _wrap_text(
    draw: ImageDraw.ImageDraw,
    text: str,
    font: ImageFont.ImageFont,
    max_width: int,
) -> list[str]:
    cleaned = (text or "").strip()
    if not cleaned:
        return []
    lines: list[str] = []
    for paragraph in cleaned.splitlines():
        words = paragraph.split()
        if not words:
            continue
        current = words[0]
        for word in words[1:]:
            candidate = f"{current} {word}"
            bbox = draw.textbbox((0, 0), candidate, font=font)
            if (bbox[2] - bbox[0]) <= max_width:
                current = candidate
            else:
                lines.append(current)
                current = word
        lines.append(current)
    return lines


def _hex_to_rgb(hex_color: str) -> tuple[int, int, int]:
    h = hex_color.lstrip("#")
    return (int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16))


def _text_width(draw: ImageDraw.ImageDraw, text: str, font: ImageFont.ImageFont) -> int:
    bbox = draw.textbbox((0, 0), text, font=font)
    return int(bbox[2] - bbox[0])


def _draw_checkmark(
    draw: ImageDraw.ImageDraw,
    x: int,
    y: int,
    size: int,
    color: tuple[int, int, int],
    width: int = 3,
) -> None:
    p1 = (x, y + int(size * 0.55))
    p2 = (x + int(size * 0.36), y + int(size * 0.90))
    p3 = (x + size, y + int(size * 0.14))
    draw.line([p1, p2, p3], fill=color, width=width, joint="curve")


def render_finals_schedule_png(
    payload: dict,
    *,
    theme_accent: str = "",
) -> tuple[bytes, int, int]:
    """
    Render a crisp 2x retina PNG Order of Play graphic using Pillow vector primitives
    (no color emojis so Linux fonts never render tofu squares).
    Returns (png_bytes, width, height).
    """
    width = 1200
    pad_x = 48
    pad_y = 40
    card_w = width - (pad_x * 2)

    palette = _resolve_theme_palette(
        payload.get("competition_slug", ""),
        payload.get("competition_type", ""),
        theme_accent or payload.get("accent_color", ""),
    )
    primary_rgb = _hex_to_rgb(palette["primary"])
    soft_rgb = _hex_to_rgb(palette["soft"])
    badge_text_rgb = _hex_to_rgb(palette["badge_text"])
    border_rgb = _hex_to_rgb(palette["border"])
    bg_rgb = (248, 250, 252)
    surface_rgb = (255, 255, 255)
    slate_900 = (15, 23, 42)
    slate_600 = (71, 85, 105)
    slate_500 = (100, 116, 139)
    slate_200 = (226, 232, 240)
    green_600 = (22, 101, 52)
    green_bg = (220, 252, 231)
    amber_text = (146, 64, 14)
    amber_bg = (254, 243, 199)
    white = (255, 255, 255)

    f_eyebrow = _load_font(20, bold=True)
    f_title = _load_font(44, bold=True)
    f_subtitle = _load_font(25, bold=False)
    f_pill = _load_font(19, bold=True)
    f_time = _load_font(34, bold=True)
    f_court = _load_font(20, bold=True)
    f_event = _load_font(24, bold=True)
    f_match = _load_font(28, bold=True)
    f_match_reg = _load_font(26, bold=False)
    f_note = _load_font(21, bold=False)
    f_footer = _load_font(18, bold=False)
    f_empty_title = _load_font(30, bold=True)

    dummy = Image.new("RGB", (width, 100), bg_rgb)
    md = ImageDraw.Draw(dummy)

    header_h = 186
    notes_text = (payload.get("finals_day_notes") or "").strip()
    notes_lines = _wrap_text(md, notes_text, f_note, card_w - 64) if notes_text else []
    notes_h = (len(notes_lines) * 30 + 36) if notes_lines else 0

    matches = payload.get("matches") or []
    left_col_w = 216
    right_x_offset = left_col_w + 30
    right_max_w = card_w - right_x_offset - 28

    match_layouts: list[dict] = []
    for m in matches:
        a_lbl = m.get("entrant_a_label") or "TBC"
        b_lbl = m.get("entrant_b_label") or "TBC"
        winner_side = m.get("winner_side")
        line_a = _wrap_text(md, a_lbl, f_match, right_max_w - 38)
        line_b = _wrap_text(md, b_lbl, f_match, right_max_w - 38)
        note_str = (m.get("schedule_note") or "").strip()
        note_lines = _wrap_text(md, note_str, f_note, right_max_w) if note_str else []
        handicap_str = (m.get("handicap_summary") or "").strip()
        hc_lines = (
            _wrap_text(md, handicap_str, f_footer, right_max_w)
            if (handicap_str and not m.get("is_decided"))
            else []
        )

        # Height calculation
        body_h = 24  # top padding
        body_h += 38  # event header row
        body_h += max(1, len(line_a)) * 34
        body_h += 28  # "vs" line
        body_h += max(1, len(line_b)) * 34
        if hc_lines:
            body_h += 8 + len(hc_lines) * 24
        if note_lines:
            body_h += 10 + len(note_lines) * 28
        body_h += 22  # bottom padding
        card_h = max(136, body_h)

        match_layouts.append(
            {
                "match": m,
                "line_a": line_a or ["TBC"],
                "line_b": line_b or ["TBC"],
                "note_lines": note_lines,
                "hc_lines": hc_lines,
                "winner_side": winner_side,
                "height": card_h,
            }
        )

    gap_after_header = 24
    gap_between_cards = 16
    empty_h = 180
    content_h = (
        sum(layout["height"] for layout in match_layouts)
        + gap_between_cards * max(0, len(match_layouts) - 1)
        if match_layouts
        else empty_h
    )
    footer_h = 54
    total_h = (
        pad_y
        + header_h
        + (gap_after_header + notes_h if notes_h else 0)
        + gap_after_header
        + content_h
        + 24
        + footer_h
        + pad_y
    )

    img = Image.new("RGB", (width, total_h), bg_rgb)
    draw = ImageDraw.Draw(img)

    # Outer subtle border card background
    y = pad_y

    # 1. Header Banner
    draw.rounded_rectangle(
        [pad_x, y, pad_x + card_w, y + header_h],
        radius=22,
        fill=primary_rgb,
    )
    # Accent subtle bottom strip
    draw.rounded_rectangle(
        [pad_x, y + header_h - 14, pad_x + card_w, y + header_h],
        radius=8,
        fill=primary_rgb,
    )

    # Eyebrow
    draw.text(
        (pad_x + 36, y + 28),
        "HIGHGATE CLTC  ·  FINALS DAY ORDER OF PLAY",
        font=f_eyebrow,
        fill=(226, 232, 240),
    )

    # Right pill: N Finals
    count_label = f"{len(matches)} Final{'' if len(matches) == 1 else 's'}"
    pill_tw = _text_width(draw, count_label, f_pill)
    pill_w = pill_tw + 32
    pill_x2 = pad_x + card_w - 32
    pill_x1 = pill_x2 - pill_w
    draw.rounded_rectangle(
        [pill_x1, y + 24, pill_x2, y + 60],
        radius=18,
        fill=(255, 255, 255),
    )
    draw.text((pill_x1 + 16, y + 31), count_label, font=f_pill, fill=primary_rgb)

    # Edition title (truncate gently if super long)
    title_text = payload.get("edition_name") or "Finals Day"
    max_title_w = card_w - 72
    while len(title_text) > 12 and _text_width(draw, title_text, f_title) > max_title_w:
        title_text = title_text[:-2].rstrip() + "…"
    draw.text((pad_x + 36, y + 66), title_text, font=f_title, fill=white)

    # Subtitle date + courts summary
    date_str = _format_long_date(payload.get("finals_date"))
    courts = payload.get("courts") or []
    sub_parts = [p for p in [date_str, " · ".join(courts[:4]) if courts else ""] if p]
    sub_text = "  ·  ".join(sub_parts) if sub_parts else "Live Tournament Schedule"
    draw.text((pad_x + 36, y + 128), sub_text, font=f_subtitle, fill=(241, 245, 249))

    y += header_h

    # 2. Optional Notes Banner
    if notes_lines:
        y += gap_after_header
        draw.rounded_rectangle(
            [pad_x, y, pad_x + card_w, y + notes_h],
            radius=16,
            fill=soft_rgb,
            outline=border_rgb,
            width=2,
        )
        draw.rectangle([pad_x + 16, y + 16, pad_x + 22, y + notes_h - 16], fill=primary_rgb)
        ny = y + 18
        for ln in notes_lines:
            draw.text((pad_x + 38, ny), ln, font=f_note, fill=badge_text_rgb)
            ny += 30
        y += notes_h

    y += gap_after_header

    # 3. Match Cards (or Empty State)
    if not match_layouts:
        draw.rounded_rectangle(
            [pad_x, y, pad_x + card_w, y + empty_h],
            radius=18,
            fill=surface_rgb,
            outline=slate_200,
            width=2,
        )
        msg1 = "Finals Day Schedule Coming Soon"
        msg2 = "Court assignments and start times will appear here automatically."
        w1 = _text_width(draw, msg1, f_empty_title)
        w2 = _text_width(draw, msg2, f_note)
        draw.text((pad_x + (card_w - w1) // 2, y + 58), msg1, font=f_empty_title, fill=slate_900)
        draw.text((pad_x + (card_w - w2) // 2, y + 108), msg2, font=f_note, fill=slate_500)
        y += empty_h
    else:
        for idx, layout in enumerate(match_layouts):
            m = layout["match"]
            ch = layout["height"]
            draw.rounded_rectangle(
                [pad_x, y, pad_x + card_w, y + ch],
                radius=18,
                fill=surface_rgb,
                outline=slate_200,
                width=2,
            )
            # Left color bar for plate vs main
            bar_color = (217, 119, 6) if m.get("is_plate") else primary_rgb
            draw.rounded_rectangle(
                [pad_x, y, pad_x + 10, y + ch],
                radius=6,
                fill=bar_color,
            )

            # Left column: Start time + Court pill
            time_str = m.get("scheduled_start_time") or (
                f"#{m['schedule_slot_order']}" if m.get("schedule_slot_order") else "TBC"
            )
            tw = _text_width(draw, time_str, f_time)
            lx = pad_x + 16 + max(0, (left_col_w - 20 - tw) // 2)
            draw.text((lx, y + 32), time_str, font=f_time, fill=primary_rgb)

            court_str = (m.get("scheduled_court") or "Court TBC").strip()
            cw = _text_width(draw, court_str, f_court)
            max_cw = left_col_w - 28
            while len(court_str) > 8 and cw > max_cw:
                court_str = court_str[:-2].rstrip() + "…"
                cw = _text_width(draw, court_str, f_court)
            cp_w = min(left_col_w - 16, cw + 24)
            cp_x1 = pad_x + 16 + max(0, (left_col_w - 20 - cp_w) // 2)
            draw.rounded_rectangle(
                [cp_x1, y + 80, cp_x1 + cp_w, y + 114],
                radius=10,
                fill=soft_rgb,
                outline=border_rgb,
                width=1,
            )
            draw.text(
                (cp_x1 + (cp_w - cw) // 2, y + 86),
                court_str,
                font=f_court,
                fill=badge_text_rgb,
            )

            # Divider between left and right columns
            div_x = pad_x + left_col_w + 4
            draw.line([(div_x, y + 20), (div_x, y + ch - 20)], fill=slate_200, width=2)

            # Right column
            rx = pad_x + right_x_offset
            ry = y + 22

            # Event name + Plate pill + Score/Result pill on right
            ev_name = m.get("draw_name") or "Final"
            draw.text((rx, ry), ev_name, font=f_event, fill=slate_600)
            ev_w = _text_width(draw, ev_name, f_event)
            chip_x = rx + ev_w + 14
            if m.get("is_plate"):
                pt_txt = "PLATE"
                pt_w = _text_width(draw, pt_txt, f_footer) + 18
                draw.rounded_rectangle(
                    [chip_x, ry + 1, chip_x + pt_w, ry + 27],
                    radius=8,
                    fill=amber_bg,
                )
                draw.text((chip_x + 9, ry + 4), pt_txt, font=f_footer, fill=amber_text)

            if m.get("is_decided") and m.get("score_display"):
                sc_txt = m["score_display"]
                sc_w = _text_width(draw, sc_txt, f_pill) + 24
                sc_x2 = pad_x + card_w - 24
                sc_x1 = sc_x2 - sc_w
                draw.rounded_rectangle(
                    [sc_x1, ry - 2, sc_x2, ry + 30],
                    radius=10,
                    fill=green_bg,
                )
                draw.text((sc_x1 + 12, ry + 3), sc_txt, font=f_pill, fill=green_600)

            ry += 38

            # Side A
            ws = layout["winner_side"]
            a_color = green_600 if ws == "a" else (slate_900 if m.get("entrant_a_resolved", True) else slate_500)
            a_font = f_match if m.get("entrant_a_resolved", True) else f_match_reg
            for l_idx, ln in enumerate(layout["line_a"]):
                draw.text((rx, ry), ln, font=a_font, fill=a_color)
                if ws == "a" and l_idx == 0:
                    lw = _text_width(draw, ln, a_font)
                    _draw_checkmark(draw, rx + lw + 12, ry + 6, 20, green_600, width=4)
                ry += 34

            draw.text((rx, ry - 2), "vs", font=f_footer, fill=slate_500)
            ry += 26

            # Side B
            b_color = green_600 if ws == "b" else (slate_900 if m.get("entrant_b_resolved", True) else slate_500)
            b_font = f_match if m.get("entrant_b_resolved", True) else f_match_reg
            for l_idx, ln in enumerate(layout["line_b"]):
                draw.text((rx, ry), ln, font=b_font, fill=b_color)
                if ws == "b" and l_idx == 0:
                    lw = _text_width(draw, ln, b_font)
                    _draw_checkmark(draw, rx + lw + 12, ry + 6, 20, green_600, width=4)
                ry += 34

            if layout["hc_lines"]:
                ry += 6
                for ln in layout["hc_lines"]:
                    draw.text((rx, ry), ln, font=f_footer, fill=badge_text_rgb)
                    ry += 24

            if layout["note_lines"]:
                ry += 8
                for ln in layout["note_lines"]:
                    draw.text((rx, ry), ln, font=f_note, fill=slate_500)
                    ry += 28

            y += ch
            if idx < len(match_layouts) - 1:
                y += gap_between_cards

    # 4. Footer
    y += 24
    draw.line([(pad_x, y), (pad_x + card_w, y)], fill=slate_200, width=2)
    left_footer = "Live schedule  ·  Privacy-safe view  ·  Refreshes automatically"
    updated_str = f"Updated {timezone.now().strftime('%d %b %H:%M')}"
    draw.text((pad_x, y + 18), left_footer, font=f_footer, fill=slate_500)
    uw = _text_width(draw, updated_str, f_footer)
    draw.text((pad_x + card_w - uw, y + 18), updated_str, font=f_footer, fill=slate_500)

    buf = io.BytesIO()
    img.save(buf, format="PNG", optimize=True)
    return buf.getvalue(), width, total_h


def _format_plain_schedule_lines(
    payload: dict,
    *,
    whatsapp: bool,
    live_page_url: str,
) -> str:
    b_start = "*" if whatsapp else ""
    b_end = "*" if whatsapp else ""
    i_start = "_" if whatsapp else ""
    i_end = "_" if whatsapp else ""

    lines: list[str] = []
    title = f"{payload['edition_name']} — Finals Day Order of Play"
    lines.append(f"{b_start}{title}{b_end}")

    date_str = _format_long_date(payload.get("finals_date"))
    if date_str:
        lines.append(date_str)

    notes = (payload.get("finals_day_notes") or "").strip()
    if notes:
        lines.append("")
        lines.append(f"{i_start}{notes}{i_end}")

    matches = payload.get("matches") or []
    if not matches:
        lines.append("")
        lines.append("Schedule to be confirmed.")
    else:
        grouped: dict[str, list[dict]] = {}
        group_order: list[str] = []
        for m in matches:
            time_lbl = m.get("scheduled_start_time") or (
                f"Slot #{m['schedule_slot_order']}" if m.get("schedule_slot_order") else "Order TBC"
            )
            if time_lbl not in grouped:
                grouped[time_lbl] = []
                group_order.append(time_lbl)
            grouped[time_lbl].append(m)

        for grp in group_order:
            lines.append("")
            lines.append(f"{b_start}{grp}{b_end}")
            for m in grouped[grp]:
                court = m.get("scheduled_court") or "Court TBC"
                plate_tag = " [Plate]" if m.get("is_plate") else ""
                lines.append(f"- {court} · {m['draw_name']}{plate_tag}")
                a_lbl = m["entrant_a_label"]
                b_lbl = m["entrant_b_label"]
                if m.get("is_decided") and m.get("score_display"):
                    ws = m.get("winner_side")
                    if ws == "a":
                        a_lbl = f"{a_lbl} (Winner)"
                    elif ws == "b":
                        b_lbl = f"{b_lbl} (Winner)"
                    lines.append(f"  {a_lbl} vs {b_lbl} — {m['score_display']}")
                else:
                    lines.append(f"  {a_lbl} vs {b_lbl}")
                if m.get("handicap_summary") and not m.get("is_decided"):
                    lines.append(f"  {i_start}{m['handicap_summary']}{i_end}")
                if m.get("schedule_note"):
                    lines.append(f"  {i_start}{m['schedule_note']}{i_end}")

    lines.append("")
    lines.append(f"Live schedule & updates: {live_page_url}")
    return "\n".join(lines)


def _render_static_email_html(
    payload: dict,
    *,
    app_finals_url: str,
    live_page_url: str,
) -> str:
    palette = _resolve_theme_palette(
        payload.get("competition_slug", ""),
        payload.get("competition_type", ""),
        payload.get("accent_color", ""),
    )
    primary = palette["primary"]
    soft = palette["soft"]
    badge_text = palette["badge_text"]
    border = palette["border"]

    title = escape(payload["edition_name"])
    date_str = escape(_format_long_date(payload.get("finals_date")) or "Finals Day")
    notes = (payload.get("finals_day_notes") or "").strip()

    rows_html: list[str] = []
    matches = payload.get("matches") or []
    if not matches:
        rows_html.append(
            '<tr><td style="padding:20px;text-align:center;color:#64748B;font-size:14px;">'
            "Schedule to be confirmed."
            "</td></tr>"
        )
    else:
        for idx, m in enumerate(matches):
            bg = "#F8FAFC" if idx % 2 == 1 else "#FFFFFF"
            time_lbl = escape(
                m.get("scheduled_start_time")
                or (f"#{m['schedule_slot_order']}" if m.get("schedule_slot_order") else "TBC")
            )
            court_lbl = escape(m.get("scheduled_court") or "Court TBC")
            draw_lbl = escape(m.get("draw_name") or "Final")
            plate_html = (
                ' <span style="display:inline-block;background:#FEF3C7;color:#92400E;'
                'font-size:10px;font-weight:700;padding:2px 6px;border-radius:4px;'
                'vertical-align:middle;">PLATE</span>'
                if m.get("is_plate")
                else ""
            )
            a_lbl = escape(m.get("entrant_a_label") or "TBC")
            b_lbl = escape(m.get("entrant_b_label") or "TBC")
            ws = m.get("winner_side")
            a_style = "color:#166534;font-weight:700;" if ws == "a" else "color:#0F172A;font-weight:600;"
            b_style = "color:#166534;font-weight:700;" if ws == "b" else "color:#0F172A;font-weight:600;"
            a_tick = " &#10003;" if ws == "a" else ""
            b_tick = " &#10003;" if ws == "b" else ""

            score_html = ""
            if m.get("is_decided") and m.get("score_display"):
                score_html = (
                    f'<div style="margin-top:4px;"><span style="display:inline-block;'
                    f'background:#DCFCE7;color:#166534;font-size:12px;font-weight:700;'
                    f'padding:2px 8px;border-radius:4px;">{escape(m["score_display"])}</span></div>'
                )
            hc_html = ""
            if m.get("handicap_summary") and not m.get("is_decided"):
                hc_html = (
                    f'<div style="margin-top:3px;font-size:12px;color:{badge_text};">'
                    f'{escape(m["handicap_summary"])}</div>'
                )
            note_html = ""
            if m.get("schedule_note"):
                note_html = (
                    f'<div style="margin-top:3px;font-size:12px;color:#64748B;font-style:italic;">'
                    f'{escape(m["schedule_note"])}</div>'
                )

            rows_html.append(
                f'<tr style="background:{bg};">'
                f'<td style="padding:12px 14px;border-top:1px solid #E2E8F0;vertical-align:top;width:112px;">'
                f'<div style="font-size:16px;font-weight:800;color:{primary};line-height:1.2;">{time_lbl}</div>'
                f'<div style="margin-top:4px;display:inline-block;background:{soft};border:1px solid {border};'
                f'color:{badge_text};font-size:11px;font-weight:700;padding:2px 7px;border-radius:6px;">{court_lbl}</div>'
                f"</td>"
                f'<td style="padding:12px 14px;border-top:1px solid #E2E8F0;vertical-align:top;">'
                f'<div style="font-size:12px;font-weight:700;color:#475569;text-transform:uppercase;letter-spacing:0.4px;">'
                f"{draw_lbl}{plate_html}</div>"
                f'<div style="margin-top:4px;font-size:14px;line-height:1.4;">'
                f'<span style="{a_style}">{a_lbl}{a_tick}</span> '
                f'<span style="color:#64748B;font-weight:400;">vs</span> '
                f'<span style="{b_style}">{b_lbl}{b_tick}</span>'
                f"</div>"
                f"{score_html}{hc_html}{note_html}"
                f"</td>"
                f"</tr>"
            )

    notes_block = ""
    if notes:
        notes_block = (
            f'<tr><td colspan="2" style="padding:12px 16px;background:{soft};border-top:1px solid {border};'
            f'color:{badge_text};font-size:13px;line-height:1.45;">{escape(notes)}</td></tr>'
        )

    cta_url = escape(app_finals_url or live_page_url)
    live_url_esc = escape(live_page_url)
    return (
        '<table role="presentation" cellpadding="0" cellspacing="0" width="100%" '
        'style="max-width:640px;margin:0 auto;border-collapse:separate;border-spacing:0;'
        'border:1px solid #E2E8F0;border-radius:12px;overflow:hidden;'
        'font-family:-apple-system,BlinkMacSystemFont,\'Segoe UI\',Roboto,Arial,sans-serif;'
        'background:#FFFFFF;">'
        f'<tr><td colspan="2" style="background:{primary};padding:18px 20px;color:#FFFFFF;">'
        '<div style="font-size:11px;font-weight:700;letter-spacing:0.8px;opacity:0.88;">'
        "HIGHGATE CLTC &middot; FINALS DAY ORDER OF PLAY</div>"
        f'<div style="font-size:21px;font-weight:800;margin-top:4px;">{title}</div>'
        f'<div style="font-size:13px;opacity:0.92;margin-top:2px;">{date_str}</div>'
        "</td></tr>"
        f"{notes_block}"
        f"{''.join(rows_html)}"
        '<tr><td colspan="2" style="padding:12px 16px;background:#F8FAFC;border-top:1px solid #E2E8F0;'
        'font-size:12px;color:#64748B;text-align:center;">'
        f'<a href="{live_url_esc}" style="color:{primary};font-weight:700;text-decoration:none;">'
        "View live updates &amp; results &rarr;</a>"
        f' &nbsp;&middot;&nbsp; <a href="{cta_url}" style="color:#475569;text-decoration:none;">'
        "Open Draws</a>"
        "</td></tr>"
        "</table>"
    )


def _render_live_email_html(
    payload: dict,
    *,
    live_image_url: str,
    live_page_url: str,
) -> str:
    palette = _resolve_theme_palette(
        payload.get("competition_slug", ""),
        payload.get("competition_type", ""),
        payload.get("accent_color", ""),
    )
    primary = palette["primary"]
    alt_parts = [f"{payload['edition_name']} Finals Day Order of Play"]
    date_str = _format_long_date(payload.get("finals_date"))
    if date_str:
        alt_parts.append(date_str)
    for m in (payload.get("matches") or [])[:12]:
        t = m.get("scheduled_start_time") or "TBC"
        c = m.get("scheduled_court") or "Court TBC"
        alt_parts.append(
            f"{t} {c} {m['draw_name']}: {m['entrant_a_label']} vs {m['entrant_b_label']}"
        )
    alt_text = escape("; ".join(alt_parts)[:800])
    img_url_esc = escape(live_image_url)
    page_url_esc = escape(live_page_url)

    return (
        '<table role="presentation" cellpadding="0" cellspacing="0" width="100%" '
        'style="max-width:640px;margin:0 auto;border-collapse:collapse;'
        'font-family:-apple-system,BlinkMacSystemFont,\'Segoe UI\',Roboto,Arial,sans-serif;">'
        "<tr><td style=\"padding:0;\">"
        f'<a href="{page_url_esc}" target="_blank" rel="noopener noreferrer" style="text-decoration:none;">'
        f'<img src="{img_url_esc}" alt="{alt_text}" width="640" '
        'style="display:block;width:100%;max-width:640px;height:auto;border:0;border-radius:12px;" />'
        "</a>"
        "</td></tr>"
        '<tr><td style="padding:10px 4px 0 4px;text-align:center;font-size:12px;color:#64748B;">'
        "Schedule updates automatically &middot; "
        f'<a href="{page_url_esc}" target="_blank" rel="noopener noreferrer" '
        f'style="color:{primary};font-weight:700;text-decoration:none;">'
        "View live Order of Play &amp; results &rarr;</a>"
        "</td></tr>"
        "</table>"
    )


def render_finals_live_html_page(
    payload: dict,
    *,
    live_image_url: str,
    image_width: int,
    image_height: int,
    app_finals_url: str,
    embed: bool = False,
) -> str:
    """
    Zero-JS, server-rendered privacy-safe HTML5 page with Open Graph / Twitter Cards
    for WhatsApp link previews and frameless iframe embedding.
    Every dynamic string is strictly escaped via django.utils.html.escape.
    """
    palette = _resolve_theme_palette(
        payload.get("competition_slug", ""),
        payload.get("competition_type", ""),
        payload.get("accent_color", ""),
    )
    primary = palette["primary"]
    soft = palette["soft"]
    badge_text = palette["badge_text"]
    border = palette["border"]

    title_raw = f"{payload['edition_name']} — Finals Day Order of Play"
    title = escape(title_raw)
    date_str = _format_long_date(payload.get("finals_date"))
    matches = payload.get("matches") or []
    courts = payload.get("courts") or []

    desc_parts = [f"{len(matches)} final{'' if len(matches) == 1 else 's'}"]
    if date_str:
        desc_parts.insert(0, date_str)
    if courts:
        desc_parts.append(", ".join(courts[:4]))
    desc_parts.append("Live schedule & results")
    og_desc = escape(" · ".join(desc_parts))
    og_image_esc = escape(live_image_url)
    app_url_esc = escape(app_finals_url)
    notes = (payload.get("finals_day_notes") or "").strip()

    cards_html: list[str] = []
    if not matches:
        cards_html.append(
            '<div class="empty">'
            "<h2>Finals Day Schedule Coming Soon</h2>"
            "<p>Court assignments and start times will appear here automatically.</p>"
            "</div>"
        )
    else:
        for m in matches:
            time_lbl = escape(
                m.get("scheduled_start_time")
                or (f"#{m['schedule_slot_order']}" if m.get("schedule_slot_order") else "TBC")
            )
            court_lbl = escape(m.get("scheduled_court") or "Court TBC")
            draw_lbl = escape(m.get("draw_name") or "Final")
            plate_cls = " match-plate" if m.get("is_plate") else ""
            plate_badge = '<span class="pill pill-amber">PLATE</span>' if m.get("is_plate") else ""
            a_lbl = escape(m.get("entrant_a_label") or "TBC")
            b_lbl = escape(m.get("entrant_b_label") or "TBC")
            ws = m.get("winner_side")
            a_cls = "winner" if ws == "a" else ("" if m.get("entrant_a_resolved", True) else "pending")
            b_cls = "winner" if ws == "b" else ("" if m.get("entrant_b_resolved", True) else "pending")
            a_tick = " ✓" if ws == "a" else ""
            b_tick = " ✓" if ws == "b" else ""

            score_badge = ""
            if m.get("is_decided") and m.get("score_display"):
                score_badge = f'<span class="pill pill-green">{escape(m["score_display"])}</span>'

            hc_html = ""
            if m.get("handicap_summary") and not m.get("is_decided"):
                hc_html = f'<div class="meta-line">{escape(m["handicap_summary"])}</div>'

            note_html = ""
            if m.get("schedule_note"):
                note_html = f'<div class="note-line">{escape(m["schedule_note"])}</div>'

            cards_html.append(
                f'<article class="match{plate_cls}">'
                '<div class="time-col">'
                f'<div class="time-val">{time_lbl}</div>'
                f'<div class="court-pill">{court_lbl}</div>'
                "</div>"
                '<div class="info-col">'
                f'<div class="event-row"><span class="event-name">{draw_lbl}</span>{plate_badge}{score_badge}</div>'
                '<div class="players">'
                f'<div class="side {a_cls}">{a_lbl}{a_tick}</div>'
                '<div class="vs">vs</div>'
                f'<div class="side {b_cls}">{b_lbl}{b_tick}</div>'
                "</div>"
                f"{hc_html}{note_html}"
                "</div>"
                "</article>"
            )

    notes_html = (
        f'<div class="notes-banner">{escape(notes)}</div>' if notes else ""
    )
    cta_top = (
        ""
        if embed
        else f'<div class="cta-bar"><a class="cta-btn" href="{app_url_esc}">Open Interactive Draws &amp; Full Names &rarr;</a></div>'
    )
    footer_html = (
        f'<footer class="footer">Live schedule · Privacy-safe view'
        + ("" if embed else f' · <a href="{app_url_esc}">Highgate Ladder</a>')
        + "</footer>"
    )
    body_pad = "12px" if embed else "20px 14px 40px"
    body_bg = "transparent" if embed else "#F8FAFC"

    return (
        "<!DOCTYPE html>\n"
        '<html lang="en">\n'
        "<head>\n"
        '<meta charset="utf-8" />\n'
        '<meta name="viewport" content="width=device-width, initial-scale=1" />\n'
        f"<title>{title}</title>\n"
        f'<meta name="description" content="{og_desc}" />\n'
        f'<meta property="og:title" content="{title}" />\n'
        f'<meta property="og:description" content="{og_desc}" />\n'
        '<meta property="og:type" content="website" />\n'
        f'<meta property="og:image" content="{og_image_esc}" />\n'
        '<meta property="og:image:type" content="image/png" />\n'
        f'<meta property="og:image:width" content="{int(image_width)}" />\n'
        f'<meta property="og:image:height" content="{int(image_height)}" />\n'
        '<meta name="twitter:card" content="summary_large_image" />\n'
        f'<meta name="twitter:title" content="{title}" />\n'
        f'<meta name="twitter:description" content="{og_desc}" />\n'
        f'<meta name="twitter:image" content="{og_image_esc}" />\n'
        "<style>\n"
        "*{box-sizing:border-box;margin:0;padding:0}\n"
        f"body{{font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,Arial,sans-serif;background:{body_bg};color:#0F172A;padding:{body_pad};line-height:1.4}}\n"
        ".wrap{max-width:760px;margin:0 auto;display:flex;flex-direction:column;gap:14px}\n"
        f".hero{{background:{primary};color:#FFFFFF;border-radius:16px;padding:20px 22px}}\n"
        ".eyebrow{font-size:11px;font-weight:800;letter-spacing:0.8px;opacity:0.88;text-transform:uppercase}\n"
        ".hero h1{font-size:24px;font-weight:800;margin-top:4px;line-height:1.2}\n"
        ".hero-sub{font-size:14px;opacity:0.92;margin-top:4px}\n"
        f".notes-banner{{background:{soft};border:1px solid {border};border-left:4px solid {primary};color:{badge_text};border-radius:12px;padding:12px 14px;font-size:14px;font-weight:600}}\n"
        f".match{{background:#FFFFFF;border:1px solid #E2E8F0;border-left:5px solid {primary};border-radius:14px;padding:14px 16px;display:flex;gap:16px;align-items:flex-start}}\n"
        ".match-plate{border-left-color:#D97706}\n"
        ".time-col{min-width:96px;text-align:center;flex-shrink:0}\n"
        f".time-val{{font-size:22px;font-weight:800;color:{primary};font-variant-numeric:tabular-nums}}\n"
        f".court-pill{{margin-top:6px;display:inline-block;background:{soft};border:1px solid {border};color:{badge_text};font-size:12px;font-weight:700;padding:3px 8px;border-radius:8px}}\n"
        ".info-col{flex:1;min-width:0;border-left:1px solid #E2E8F0;padding-left:16px}\n"
        ".event-row{display:flex;flex-wrap:wrap;align-items:center;gap:6px;margin-bottom:6px}\n"
        ".event-name{font-size:13px;font-weight:800;color:#475569;text-transform:uppercase;letter-spacing:0.35px}\n"
        ".pill{font-size:11px;font-weight:800;padding:2px 7px;border-radius:6px}\n"
        ".pill-amber{background:#FEF3C7;color:#92400E}\n"
        ".pill-green{background:#DCFCE7;color:#166534}\n"
        ".players{display:flex;flex-direction:column;gap:2px}\n"
        ".side{font-size:16px;font-weight:700;color:#0F172A;word-break:break-word}\n"
        ".side.winner{color:#166534}\n"
        ".side.pending{color:#64748B;font-weight:500}\n"
        ".vs{font-size:12px;color:#64748B;font-weight:600}\n"
        f".meta-line{{margin-top:6px;font-size:12px;font-weight:600;color:{badge_text}}}\n"
        ".note-line{margin-top:5px;font-size:13px;color:#64748B;font-style:italic}\n"
        ".empty{background:#FFFFFF;border:1px solid #E2E8F0;border-radius:14px;padding:32px 20px;text-align:center;color:#64748B}\n"
        ".empty h2{color:#0F172A;font-size:18px;margin-bottom:6px}\n"
        ".cta-bar{text-align:center;margin-top:2px}\n"
        f".cta-btn{{display:inline-block;background:{primary};color:#FFFFFF;text-decoration:none;font-size:14px;font-weight:700;padding:10px 18px;border-radius:10px}}\n"
        ".footer{text-align:center;font-size:12px;color:#64748B;padding:6px 0}\n"
        f".footer a{{color:{primary};font-weight:700;text-decoration:none}}\n"
        "@media (max-width:480px){.match{flex-direction:column;gap:10px}.time-col{display:flex;align-items:center;gap:10px;text-align:left;min-width:0}.court-pill{margin-top:0}.info-col{border-left:0;border-top:1px solid #E2E8F0;padding-left:0;padding-top:10px;width:100%}}\n"
        "</style>\n"
        "</head>\n"
        "<body>\n"
        '<main class="wrap">\n'
        '<header class="hero">'
        '<div class="eyebrow">Highgate CLTC · Finals Day Order of Play</div>'
        f"<h1>{escape(payload['edition_name'])}</h1>"
        f'<div class="hero-sub">{escape(date_str or "Live Tournament Schedule")} · '
        f'{len(matches)} Final{"" if len(matches) == 1 else "s"}</div>'
        "</header>\n"
        f"{notes_html}\n"
        f"{''.join(cards_html)}\n"
        f"{cta_top}\n"
        f"{footer_html}\n"
        "</main>\n"
        "</body>\n"
        "</html>\n"
    )


def resolve_safe_app_origin(request, explicit_origin: str | None = None) -> str:
    """
    Validate any requested app origin strictly against settings.CORS_ALLOWED_ORIGINS
    and settings.PUBLIC_APP_URL to prevent open redirects or URL injection.
    """
    default_origin = getattr(
        settings, "PUBLIC_APP_URL", "https://highgate-ladder.co.uk"
    ).rstrip("/")
    allowed = {default_origin}
    for origin in getattr(settings, "CORS_ALLOWED_ORIGINS", []):
        cleaned = str(origin or "").strip().rstrip("/")
        if cleaned:
            allowed.add(cleaned)

    candidate = (
        explicit_origin
        or (request.headers.get("Origin") if hasattr(request, "headers") else None)
        or ""
    ).strip().rstrip("/")
    if not candidate:
        return default_origin

    parsed = urlsplit(candidate)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        return default_origin
    normalized = f"{parsed.scheme.lower()}://{parsed.netloc.lower()}"
    if normalized in {a.lower() for a in allowed}:
        return candidate
    return default_origin


def build_finals_export_bundle(
    edition: CompetitionEdition,
    request,
    *,
    privacy_mode: str = "initial",
    app_origin: str | None = None,
) -> dict:
    """
    Generate all privacy-safe Finals Day share/embed formats (never exposes surnames).
    """
    safe_mode = "first_only" if privacy_mode == "first_only" else "initial"
    names_q = privacy_query_param(safe_mode)

    payload = build_public_finals_schedule(
        edition,
        authenticated=False,
        privacy_mode_override=safe_mode,
    )
    png_bytes, img_w, img_h = render_finals_schedule_png(
        payload,
        theme_accent=edition.competition.accent_color or "",
    )
    data_uri = "data:image/png;base64," + base64.b64encode(png_bytes).decode("ascii")

    comp_slug = edition.competition.slug
    year = edition.year
    version = payload["schedule_version"]

    img_query = urlencode({"names": names_q, "v": version})
    page_query = urlencode({"names": names_q})
    iframe_query = urlencode({"names": names_q, "embed": "1"})

    base_path = f"/v1/competitions/{comp_slug}/{year}/finals"
    live_image_url = request.build_absolute_uri(f"{base_path}/schedule.png?{img_query}")
    live_page_url = request.build_absolute_uri(f"{base_path}/live/?{page_query}")
    iframe_src_url = request.build_absolute_uri(f"{base_path}/live/?{iframe_query}")

    safe_origin = resolve_safe_app_origin(request, explicit_origin=app_origin)
    app_finals_url = f"{safe_origin}/competitions/{comp_slug}/{year}/finals"

    subject_date = _format_long_date(edition.end_date)
    subject = (
        f"{edition.name} — Finals Day Order of Play ({subject_date})"
        if subject_date
        else f"{edition.name} — Finals Day Order of Play"
    )

    live_email_html = _render_live_email_html(
        payload,
        live_image_url=live_image_url,
        live_page_url=live_page_url,
    )
    static_email_html = _render_static_email_html(
        payload,
        app_finals_url=app_finals_url,
        live_page_url=live_page_url,
    )
    whatsapp_text = _format_plain_schedule_lines(
        payload,
        whatsapp=True,
        live_page_url=live_page_url,
    )
    plain_text_email = _format_plain_schedule_lines(
        payload,
        whatsapp=False,
        live_page_url=live_page_url,
    )
    iframe_height = max(420, min(1400, (img_h // 2) + 80))
    iframe_embed_html = (
        f'<iframe src="{escape(iframe_src_url)}" '
        f'title="{escape(edition.name)} Finals Day Order of Play" '
        f'width="100%" height="{iframe_height}" '
        'style="border:0;max-width:760px;width:100%;display:block;margin:0 auto;" '
        'loading="lazy"></iframe>'
    )

    return {
        "edition_name": edition.name,
        "finals_date": edition.end_date,
        "is_public": bool(edition.is_public),
        "privacy_mode": names_q,
        "subject": subject,
        "live_image_url": live_image_url,
        "live_page_url": live_page_url,
        "app_finals_url": app_finals_url,
        "schedule_version": version,
        "image_width": img_w,
        "image_height": img_h,
        "live_email_html": live_email_html,
        "static_email_html": static_email_html,
        "plain_text_email": plain_text_email,
        "whatsapp_text": whatsapp_text,
        "iframe_embed_html": iframe_embed_html,
        "preview_image_data_uri": data_uri,
    }
