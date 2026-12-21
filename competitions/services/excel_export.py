import datetime
import io
import re
from dataclasses import dataclass

from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

from competitions.models import (
    Competition,
    CompetitionEdition,
    Competitor,
    Draw,
    DrawEntrant,
    EditionRating,
    HandicapRuleSet,
    TournamentMatch,
    draw_sort_key,
)
from competitions.privacy import format_competitor_name, format_entrant_label
from competitions.services.brookside_2026_tables import (
    GRADE_RANK,
    GRADE_SCALE,
    TBC_GRADE,
    get_brookside_2026_tables,
)
from competitions.services.finals_schedule import (
    format_time_hhmm,
    is_match_scheduled,
    sort_finals_matches,
)
from competitions.services.handicap import (
    HandicapCalculationError,
    calculate_handicap,
)
from competitions.services.handicap_engine import (
    _resolve_genders_for_competitors,
    normalize_historical_grade,
)
from competitions.services.rules import (
    DEUCE_SUDDEN_DEATH,
    THIRD_SET_FULL_TB7,
    THIRD_SET_MATCH_TB10,
    THIRD_SET_MATCH_TB10_OPTIONAL,
    edition_uses_handicap,
    get_effective_edition_rules,
)

_FORBIDDEN_SHEET_CHARS_RE = re.compile(r"[:\\/?*\[\]]")
_HEX_COLOR_RE = re.compile(r"^#?([0-9a-fA-F]{6})$")
_FILENAME_SAFE_RE = re.compile(r"[^A-Za-z0-9]+")

_DECIDED_OUTCOMES = {
    TournamentMatch.OutcomeType.COMPLETED,
    TournamentMatch.OutcomeType.WALKOVER,
    TournamentMatch.OutcomeType.RETIRED,
    TournamentMatch.OutcomeType.DEFAULT,
}

# Shared semantic colours (no leading '#')
_WHITE = "FFFFFF"
_PAGE_BG = "F8FAFC"
_NAVY = "1D3557"
_SLATE = "334155"
_TEXT = "0F172A"
_TEXT_SECONDARY = "1E293B"
_TEXT_MUTED = "475569"
_BYE_TEXT = "94A3B8"
_BYE_BG = "F1F5F9"
_BORDER_LIGHT = "CBD5E1"
_BORDER_SUBTLE = "E2E8F0"
_CONNECTOR_COLOR = "64748B"

_WIN_BG = "DCFCE7"
_WIN_TEXT = "166534"
_CHAMP_BG = "FEF3C7"
_CHAMP_TEXT = "854D0E"
_CHAMP_BORDER = "D9A020"
_RU_BG = "EEF2F6"
_RU_TEXT = "334155"
_SEED_BG = "FEF3C7"
_SEED_TEXT = "92400E"
_FINALS_TAB = "B7791F"
_PLATE_TAB = "B45309"
_WARN_BG = "FFFBEB"
_WARN_BORDER = "F59E0B"
_WARN_TEXT = "92400E"

_MATRIX_TIERS = (
    ("E6F4EC", "166534"),  # diff 0 (Level)
    ("FDF6F0", "7C311D"),  # diff 1-2
    ("F9E5DA", "7C311D"),  # diff 3-5
    ("F2CEC0", "6E2B19"),  # diff 6+
)

_GRADE_BAND_COLORS = (
    ("F5DFD7", "6E2B19"),  # A-C
    ("FBEEE9", "7C311D"),  # D-G
    ("F1F5F9", "334155"),  # H-M
)


@dataclass(frozen=True)
class ExcelTheme:
    primary: str
    dark: str
    soft: str
    pill_bg: str
    pill_text: str
    main_tab: str
    plate_tab: str
    accent_label: str


def _resolve_excel_theme(edition: CompetitionEdition) -> ExcelTheme:
    comp = edition.competition
    slug = (comp.slug or "").lower()
    ctype = (comp.competition_type or "").lower()

    if "brookside" in slug or ctype == Competition.CompetitionType.HANDICAP:
        return ExcelTheme(
            primary="8F3A24",
            dark="6E2B19",
            soft="FBEEE9",
            pill_bg="F5DFD7",
            pill_text="7C311D",
            main_tab="A84B31",
            plate_tab=_PLATE_TAB,
            accent_label="Brookside Handicap",
        )

    if (
        "summer" in slug
        or "championship" in slug
        or ctype == Competition.CompetitionType.CHAMPIONSHIP
    ):
        return ExcelTheme(
            primary="47704C",
            dark="2F4F33",
            soft="EDF4EE",
            pill_bg="DCECE0",
            pill_text="2F4F33",
            main_tab="5A855F",
            plate_tab=_PLATE_TAB,
            accent_label="Club Championships",
        )

    m = _HEX_COLOR_RE.match((comp.accent_color or "").strip())
    primary = m.group(1).upper() if m else _NAVY
    return ExcelTheme(
        primary=primary,
        dark=_SLATE,
        soft="EBF0F8",
        pill_bg="DCE5F2",
        pill_text=_NAVY,
        main_tab=primary,
        plate_tab=_PLATE_TAB,
        accent_label=comp.name,
    )


def get_edition_excel_filename(edition: CompetitionEdition) -> str:
    raw = (edition.name or "").strip() or f"{edition.competition.name} {edition.year}"
    cleaned = _FILENAME_SAFE_RE.sub("-", raw).strip("-")
    if not cleaned:
        cleaned = f"tournament-{edition.year}"
    return f"{cleaned}.xlsx"


def _set_text_cell(
    ws,
    row: int,
    col: int,
    value,
    *,
    font: Font | None = None,
    fill: PatternFill | None = None,
    alignment: Alignment | None = None,
    border: Border | None = None,
):
    cell = ws.cell(row=row, column=col)
    if value is None:
        cell.value = None
    elif isinstance(value, str):
        cell.value = value
        if value.startswith("="):
            cell.data_type = "s"
    else:
        cell.value = value
    if font is not None:
        cell.font = font
    if fill is not None:
        cell.fill = fill
    if alignment is not None:
        cell.alignment = alignment
    if border is not None:
        cell.border = border
    return cell


def _set_formula_cell(
    ws,
    row: int,
    col: int,
    formula: str,
    *,
    font: Font | None = None,
    fill: PatternFill | None = None,
    alignment: Alignment | None = None,
    border: Border | None = None,
    number_format: str | None = None,
):
    cell = ws.cell(row=row, column=col, value=formula)
    if font is not None:
        cell.font = font
    if fill is not None:
        cell.fill = fill
    if alignment is not None:
        cell.alignment = alignment
    if border is not None:
        cell.border = border
    if number_format is not None:
        cell.number_format = number_format
    return cell


def _fill(color: str) -> PatternFill:
    return PatternFill(fill_type="solid", start_color=color, end_color=color)


def _side(color: str = _BORDER_LIGHT, style: str = "thin") -> Side:
    return Side(border_style=style, color=color)


def _merge_border(
    cell,
    *,
    left: Side | None = None,
    right: Side | None = None,
    top: Side | None = None,
    bottom: Side | None = None,
) -> None:
    cur = cell.border
    cell.border = Border(
        left=left if left is not None else (cur.left if cur else Side()),
        right=right if right is not None else (cur.right if cur else Side()),
        top=top if top is not None else (cur.top if cur else Side()),
        bottom=bottom if bottom is not None else (cur.bottom if cur else Side()),
    )


def _unique_sheet_title(raw_name: str, used_lower: set[str]) -> str:
    cleaned = _FORBIDDEN_SHEET_CHARS_RE.sub("", (raw_name or "Draw")).strip()
    cleaned = re.sub(r"\s+", " ", cleaned)
    if not cleaned:
        cleaned = "Draw"

    candidate = cleaned
    if len(candidate) > 31:
        candidate = (
            candidate.replace("Singles", "Sgl")
            .replace("Doubles", "Dbl")
            .replace("Championships", "Champs")
            .replace("Championship", "Champ")
            .replace("Women's", "Womens")
            .replace("Men's", "Mens")
        )
        candidate = re.sub(r"\s+", " ", candidate).strip()
    if len(candidate) > 31:
        candidate = candidate[:31].rstrip()

    final = candidate
    suffix_idx = 2
    while final.lower() in used_lower:
        suffix = f" ({suffix_idx})"
        base = candidate[: 31 - len(suffix)].rstrip()
        final = f"{base}{suffix}"
        suffix_idx += 1

    used_lower.add(final.lower())
    return final


def _format_sheet_ref(sheet_title: str) -> str:
    escaped = sheet_title.replace("'", "''")
    return f"'{escaped}'"


def _configure_print_setup(ws, *, freeze_cell: str | None = None, hide_gridlines: bool = True) -> None:
    ws.views.sheetView[0].showGridLines = not hide_gridlines
    if freeze_cell:
        ws.freeze_panes = freeze_cell
    ws.page_setup.orientation = ws.ORIENTATION_LANDSCAPE
    ws.page_setup.paperSize = ws.PAPERSIZE_A4
    ws.sheet_properties.pageSetUpPr.fitToPage = True
    ws.page_setup.fitToWidth = 1
    ws.page_setup.fitToHeight = 0


def _format_points(pts: int) -> str:
    if pts == 0:
        return "0"
    return f"+{pts}" if pts > 0 else str(pts)


def _format_date(d: datetime.date | None) -> str:
    if d is None:
        return ""
    return d.strftime("%d %b %Y")


def _format_short_date(d: datetime.date | None) -> str:
    if d is None:
        return ""
    return f"{d.day} {d.strftime('%b')}"


def _format_date_range(start: datetime.date | None, end: datetime.date | None) -> str:
    if start and end:
        return f"{_format_date(start)} – {_format_date(end)}"
    if start:
        return f"From {_format_date(start)}"
    if end:
        return f"Finals Day {_format_date(end)}"
    return ""


def _format_match_score(match: TournamentMatch) -> str:
    outcome = (match.outcome_type or "").lower()
    if outcome == TournamentMatch.OutcomeType.BYE:
        return "BYE"
    if outcome == TournamentMatch.OutcomeType.WALKOVER:
        return "W/O"
    if outcome == TournamentMatch.OutcomeType.DEFAULT:
        return "Default"

    sets = match.sets_json or []
    sets_str = ""
    if isinstance(sets, list) and sets:
        parts = []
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
        sets_str = ", ".join(parts)

    if outcome == TournamentMatch.OutcomeType.RETIRED:
        base = sets_str or (match.raw_score or "").strip()
        if base and "ret" not in base.lower():
            return f"{base} (Ret.)"
        return base or "Ret."

    if sets_str:
        return sets_str
    raw = (match.raw_score or "").strip()
    if raw:
        return raw
    if match.winner_id is not None:
        return "Completed"
    return "Unplayed"


def _format_outcome_label(match: TournamentMatch) -> str:
    outcome = (match.outcome_type or "").lower()
    return {
        "completed": "Completed",
        "walkover": "Walkover",
        "retired": "Retired",
        "default": "Default",
        "bye": "BYE",
        "unplayed": "Unplayed",
    }.get(outcome, outcome.title() or "Unplayed")


def _format_handicap_compact(hc: dict | None) -> str:
    if not hc:
        return ""
    status = hc.get("status")
    if status == "tbc":
        return "Handicap TBC"
    if status != "ok":
        return ""
    if hc.get("higher_side") == "level":
        return "Level (0/0)"
    hg = hc.get("higher_grade") or ""
    lg = hc.get("lower_grade") or ""
    hs = hc.get("higher_serving") or {}
    ls = hc.get("lower_serving") or {}
    hs_h = int(hs.get("higher", 0))
    hs_l = int(hs.get("lower", 0))
    ls_h = int(ls.get("higher", 0))
    ls_l = int(ls.get("lower", 0))
    return (
        f"{hg} srv {_format_points(hs_h)}/{_format_points(hs_l)} · "
        f"{lg} srv {_format_points(ls_h)}/{_format_points(ls_l)}"
    )


def _format_handicap_columns(hc: dict | None) -> tuple[str, str, str]:
    if not hc:
        return "", "", ""
    status = hc.get("status")
    if status == "tbc":
        return "TBC", "TBC", "TBC"
    if status != "ok":
        return "", "", ""
    mixed_uses_women = bool(hc.get("mixed_uses_women_table"))
    if hc.get("table_used") == "table_2":
        table_lbl = "Table 2 (W/X)" if mixed_uses_women else "Table 2 (W)"
    else:
        table_lbl = "Table 1 (M)" if mixed_uses_women else "Table 1 (M/X)"
    if hc.get("higher_side") == "level":
        return table_lbl, "0 / 0", "0 / 0"
    hg = hc.get("higher_grade") or ""
    lg = hc.get("lower_grade") or ""
    hs = hc.get("higher_serving") or {}
    ls = hc.get("lower_serving") or {}
    hs_str = f"{hg}: {_format_points(int(hs.get('higher', 0)))} / {lg}: {_format_points(int(hs.get('lower', 0)))}"
    ls_str = f"{hg}: {_format_points(int(ls.get('higher', 0)))} / {lg}: {_format_points(int(ls.get('lower', 0)))}"
    return table_lbl, hs_str, ls_str


def _grade_fill_colors(grade: str) -> tuple[str, str]:
    g = (grade or "").strip().upper()
    if g in {"A*", "A", "B", "C"}:
        return _GRADE_BAND_COLORS[0]
    if g in {"D", "E", "F", "G"}:
        return _GRADE_BAND_COLORS[1]
    if g == TBC_GRADE or not g:
        return _WARN_BG, _WARN_TEXT
    return _GRADE_BAND_COLORS[2]


def _team_tier_label(tier: int | None) -> str:
    if tier is None:
        return "—"
    if int(tier) == 0:
        return "Social"
    return f"T{int(tier)}"


def _is_valid_snapshot(snapshot) -> bool:
    if not isinstance(snapshot, dict):
        return False
    status = snapshot.get("status")
    if status == "tbc":
        return True
    if status == "ok":
        return (
            isinstance(snapshot.get("higher_serving"), dict)
            and isinstance(snapshot.get("lower_serving"), dict)
            and bool(snapshot.get("table_used"))
        )
    return False


def _entrant_is_pending_feeder(ent: DrawEntrant | None) -> bool:
    if ent is None or ent.is_bye or ent.feeder_match_id is None:
        return False
    return not list(ent.members.all())


def _safe_entrant_label(ent: DrawEntrant | None) -> str:
    if ent is None:
        return "TBD"
    if ent.is_bye:
        return "BYE"
    return format_entrant_label(ent, authenticated=True) or "TBD"


def _resolve_entrant_grades_for_hc(
    draw: Draw,
    entrant: DrawEntrant,
    single_ratings: dict[tuple[str, int], str],
    mixed_ratings: dict[tuple[int, int], str],
) -> list[str]:
    cat = (draw.gender_category or "").strip().lower()
    members = sorted(entrant.members.all(), key=lambda m: (m.slot, m.id or 0))
    comp_ids = [m.competitor_id for m in members if m.competitor_id is not None]

    if cat == "mixed":
        if len(comp_ids) == 2:
            pair_key = (min(comp_ids[0], comp_ids[1]), max(comp_ids[0], comp_ids[1]))
            if pair_key in mixed_ratings:
                return [normalize_historical_grade(mixed_ratings[pair_key])]
        return [normalize_historical_grade(entrant.effective_grade)]

    if draw.is_doubles:
        if len(comp_ids) == 2:
            g1 = single_ratings.get((cat, comp_ids[0]))
            g2 = single_ratings.get((cat, comp_ids[1]))
            if g1 and g2:
                return [
                    normalize_historical_grade(g1),
                    normalize_historical_grade(g2),
                ]
        return [normalize_historical_grade(entrant.effective_grade)]

    if len(comp_ids) == 1 and (cat, comp_ids[0]) in single_ratings:
        return [normalize_historical_grade(single_ratings[(cat, comp_ids[0])])]
    return [normalize_historical_grade(entrant.effective_grade)]


def _compute_in_memory_handicap(
    match: TournamentMatch,
    draw: Draw,
    ruleset: HandicapRuleSet | None,
    single_ratings: dict[tuple[str, int], str],
    mixed_ratings: dict[tuple[int, int], str],
) -> dict | None:
    if ruleset is None:
        return None
    ent_a = match.entrant_a
    ent_b = match.entrant_b
    if (
        ent_a is None
        or ent_b is None
        or ent_a.is_bye
        or ent_b.is_bye
        or _entrant_is_pending_feeder(ent_a)
        or _entrant_is_pending_feeder(ent_b)
    ):
        return None
    if _is_valid_snapshot(match.handicap_snapshot_json):
        return match.handicap_snapshot_json

    cat = (draw.gender_category or "").strip().lower()
    if cat not in {"men", "women", "mixed"}:
        return None

    side_a_grades = _resolve_entrant_grades_for_hc(draw, ent_a, single_ratings, mixed_ratings)
    side_b_grades = _resolve_entrant_grades_for_hc(draw, ent_b, single_ratings, mixed_ratings)
    try:
        hc = calculate_handicap(
            ruleset=ruleset,
            category=cat,
            is_doubles=bool(draw.is_doubles),
            side_a_grades=side_a_grades,
            side_b_grades=side_b_grades,
        )
        return hc.to_dict()
    except HandicapCalculationError:
        return None


def _draw_banner(
    ws,
    *,
    theme: ExcelTheme,
    max_col: int,
    title: str,
    subtitle: str,
    show_back_link: bool = False,
) -> int:
    end_col = max(max_col, 4)
    ws.row_dimensions[1].height = 8
    ws.row_dimensions[2].height = 30
    ws.row_dimensions[3].height = 20

    if show_back_link:
        title_end = end_col - 1
        ws.merge_cells(start_row=2, start_column=1, end_row=2, end_column=title_end)
        ws.merge_cells(start_row=3, start_column=1, end_row=3, end_column=title_end)
        link_cell = _set_text_cell(
            ws,
            2,
            end_col,
            "← Overview",
            font=Font(name="Calibri", size=10, bold=True, color=_WHITE, underline="single"),
            fill=_fill(theme.dark),
            alignment=Alignment(horizontal="center", vertical="center"),
        )
        link_cell.hyperlink = "#'Overview'!A1"
        _set_text_cell(ws, 3, end_col, "", fill=_fill(theme.dark))
    else:
        ws.merge_cells(start_row=2, start_column=1, end_row=2, end_column=end_col)
        ws.merge_cells(start_row=3, start_column=1, end_row=3, end_column=end_col)

    for c in range(1, end_col + 1):
        ws.cell(row=2, column=c).fill = _fill(theme.primary) if not (show_back_link and c == end_col) else _fill(theme.dark)
        ws.cell(row=3, column=c).fill = _fill(theme.soft) if not (show_back_link and c == end_col) else _fill(theme.dark)

    _set_text_cell(
        ws,
        2,
        1,
        title,
        font=Font(name="Calibri", size=16, bold=True, color=_WHITE),
        fill=_fill(theme.primary),
        alignment=Alignment(horizontal="left", vertical="center", indent=1),
    )
    _set_text_cell(
        ws,
        3,
        1,
        subtitle,
        font=Font(name="Calibri", size=10, italic=True, color=_TEXT_MUTED),
        fill=_fill(theme.soft),
        alignment=Alignment(horizontal="left", vertical="center", indent=1),
    )
    return 4


def _compute_entrant_badge(ent: DrawEntrant | None, *, uses_handicap: bool) -> str:
    if ent is None or ent.is_bye:
        return ""
    if uses_handicap:
        return (ent.effective_grade or "").strip()
    if ent.seed is not None:
        return f"#{ent.seed}"
    return ""


def _compute_bracket_rows(
    rounds_order: list[int],
    matches_by_round: dict[int, list[TournamentMatch]],
    *,
    start_row: int,
) -> dict[int, int]:
    """Compute top Excel row index for every match card (3 rows tall + 1 spacer)."""
    match_rows: dict[int, int] = {}
    prev_round_matches: list[TournamentMatch] = []

    for r_idx, rn in enumerate(rounds_order):
        r_matches = matches_by_round.get(rn, [])
        if r_idx == 0:
            for m_idx, m in enumerate(r_matches):
                match_rows[m.id] = start_row + m_idx * 4
        else:
            prev_row_min = start_row - 4
            provisional: list[tuple[int, TournamentMatch]] = []
            for m_idx, m in enumerate(r_matches):
                src_a_row = match_rows.get(m.source_match_a_id) if m.source_match_a_id else None
                src_b_row = match_rows.get(m.source_match_b_id) if m.source_match_b_id else None
                if src_a_row is None and src_b_row is None and prev_round_matches:
                    if 2 * m_idx < len(prev_round_matches):
                        src_a_row = match_rows.get(prev_round_matches[2 * m_idx].id)
                    if 2 * m_idx + 1 < len(prev_round_matches):
                        src_b_row = match_rows.get(prev_round_matches[2 * m_idx + 1].id)

                if src_a_row is not None and src_b_row is not None:
                    desired = (src_a_row + src_b_row) // 2
                elif src_a_row is not None:
                    desired = src_a_row
                elif src_b_row is not None:
                    desired = src_b_row
                else:
                    desired = start_row + m_idx * (4 * (2 ** r_idx))
                provisional.append((desired, m))

            provisional.sort(key=lambda pair: (pair[0], pair[1].position_in_round, pair[1].id))
            for desired, m in provisional:
                row = max(desired, prev_row_min + 4)
                match_rows[m.id] = row
                prev_row_min = row

        prev_round_matches = r_matches

    return match_rows


def _draw_bracket_connectors(
    ws,
    rounds_order: list[int],
    matches_by_round: dict[int, list[TournamentMatch]],
    match_rows: dict[int, int],
) -> None:
    conn_side = _side(_CONNECTOR_COLOR, "thin")
    for r_idx in range(1, len(rounds_order)):
        rn = rounds_order[r_idx]
        prev_rn = rounds_order[r_idx - 1]
        prev_matches = matches_by_round.get(prev_rn, [])
        c_col_1 = 1 + (r_idx - 1) * 4 + 2  # immediately right of prev round badge col
        c_col_2 = c_col_1 + 1

        for m_idx, m in enumerate(matches_by_round.get(rn, [])):
            r_mid = match_rows.get(m.id)
            if r_mid is None:
                continue
            src_a_row = match_rows.get(m.source_match_a_id) if m.source_match_a_id else None
            src_b_row = match_rows.get(m.source_match_b_id) if m.source_match_b_id else None
            if src_a_row is None and src_b_row is None and prev_matches:
                if 2 * m_idx < len(prev_matches):
                    src_a_row = match_rows.get(prev_matches[2 * m_idx].id)
                if 2 * m_idx + 1 < len(prev_matches):
                    src_b_row = match_rows.get(prev_matches[2 * m_idx + 1].id)

            feeder_rows = sorted(r for r in (src_a_row, src_b_row) if r is not None)
            if len(feeder_rows) == 2 and feeder_rows[0] != feeder_rows[1]:
                r_top, r_bot = feeder_rows
                # Horizontal stubs from feeder cards (bottom edge of row r_top/r_bot aligns between A & B rows)
                _merge_border(ws.cell(row=r_top, column=c_col_1), bottom=conn_side)
                _merge_border(ws.cell(row=r_bot, column=c_col_1), bottom=conn_side)
                # Vertical spine down the right edge of c_col_1
                for vr in range(r_top + 1, r_bot + 1):
                    _merge_border(ws.cell(row=vr, column=c_col_1), right=conn_side)
                # Horizontal stub into target card
                _merge_border(ws.cell(row=r_mid, column=c_col_2), bottom=conn_side)
            elif feeder_rows:
                r_src = feeder_rows[0]
                if r_src == r_mid:
                    _merge_border(ws.cell(row=r_src, column=c_col_1), bottom=conn_side)
                    _merge_border(ws.cell(row=r_mid, column=c_col_2), bottom=conn_side)
                else:
                    lo, hi = min(r_src, r_mid), max(r_src, r_mid)
                    _merge_border(ws.cell(row=r_src, column=c_col_1), bottom=conn_side)
                    for vr in range(lo + 1, hi + 1):
                        _merge_border(ws.cell(row=vr, column=c_col_1), right=conn_side)
                    _merge_border(ws.cell(row=r_mid, column=c_col_2), bottom=conn_side)


def _stage_label_for_entrant(
    draw: Draw,
    entrant: DrawEntrant,
    matches: list[TournamentMatch],
    rounds_by_num: dict[int, str],
) -> str:
    if draw.champion_entrant_id == entrant.id:
        return "Champion"
    if draw.runner_up_entrant_id == entrant.id:
        return "Runner-Up"

    if not matches:
        return "Not Drawn"

    involved = [
        m for m in matches
        if (m.entrant_a_id == entrant.id or m.entrant_b_id == entrant.id)
        and m.outcome_type != TournamentMatch.OutcomeType.BYE
    ]
    if not involved:
        # May have only had a bye match recorded
        bye_matches = [
            m for m in matches
            if m.entrant_a_id == entrant.id or m.entrant_b_id == entrant.id
        ]
        return "In Progress" if bye_matches else "Entered"

    deepest = max(involved, key=lambda m: m.round.round_number)
    if deepest.winner_id is None:
        r_name = rounds_by_num.get(deepest.round.round_number, deepest.round.name)
        return f"In Progress ({r_name})"
    if deepest.winner_id == entrant.id:
        max_rn = max(m.round.round_number for m in matches)
        if deepest.round.round_number == max_rn:
            return "Champion"
        return "In Progress"

    r_name = (rounds_by_num.get(deepest.round.round_number, deepest.round.name) or "").strip()
    low = r_name.lower()
    if low == "final":
        return "Runner-Up"
    if "semi" in low:
        return "Semi-Finalist"
    if "quarter" in low:
        return "Quarter-Finalist"
    return r_name or f"Round {deepest.round.round_number}"


def _build_overview_sheet(
    wb: Workbook,
    *,
    edition: CompetitionEdition,
    theme: ExcelTheme,
    draws: list[Draw],
    draw_sheet_names: dict[int, str],
    draw_stats: dict[int, dict],
    uses_handicap: bool,
) -> None:
    ws = wb.active
    ws.title = "Overview"
    ws.sheet_properties.tabColor = theme.primary
    _configure_print_setup(ws, hide_gridlines=True)

    col_widths = {1: 26, 2: 10, 3: 11, 4: 10, 5: 10, 6: 14, 7: 28, 8: 28, 9: 18}
    for col_idx, width in col_widths.items():
        ws.column_dimensions[get_column_letter(col_idx)].width = width

    status_lbl = "Unpublished Draft" if not edition.is_public else edition.status.title()
    date_range = _format_date_range(edition.start_date, edition.end_date)
    exported_on = datetime.date.today().strftime("%d %b %Y")
    subtitle_parts = [p for p in [date_range, status_lbl, f"Exported {exported_on}"] if p]

    row = _draw_banner(
        ws,
        theme=theme,
        max_col=9,
        title=f"HIGHGATE CLTC  ·  {edition.name}",
        subtitle="  |  ".join(subtitle_parts),
    )

    if (edition.notes or "").strip():
        row += 1
        ws.merge_cells(start_row=row, start_column=1, end_row=row, end_column=9)
        note_text = edition.notes.strip()
        ws.row_dimensions[row].height = max(22, 16 * (note_text.count("\n") + 1))
        for c in range(1, 10):
            _merge_border(
                ws.cell(row=row, column=c),
                left=_side(theme.primary, "medium") if c == 1 else None,
                right=_side(_BORDER_SUBTLE) if c == 9 else None,
                top=_side(_BORDER_SUBTLE),
                bottom=_side(_BORDER_SUBTLE),
            )
            ws.cell(row=row, column=c).fill = _fill(theme.soft)
        _set_text_cell(
            ws,
            row,
            1,
            note_text,
            font=Font(name="Calibri", size=10, italic=True, color=_TEXT_SECONDARY),
            fill=_fill(theme.soft),
            alignment=Alignment(horizontal="left", vertical="center", wrap_text=True, indent=1),
        )
        row += 1
    else:
        row += 1

    # KPI Summary Strip (4 cards across cols 1..9)
    main_count = sum(1 for d in draws if not d.is_plate)
    plate_count = sum(1 for d in draws if d.is_plate)
    total_entrants = sum(draw_stats[d.id]["entrants"] for d in draws)
    total_played = sum(draw_stats[d.id]["played"] for d in draws)
    total_real = sum(draw_stats[d.id]["real_matches"] for d in draws)
    pct_str = f"{(total_played / total_real * 100):.0f}%" if total_real > 0 else "—"
    finals_str = _format_date(edition.end_date) if edition.end_date else "TBC"

    kpis = [
        (1, 2, "DRAWS", f"{len(draws)} ({main_count} Main · {plate_count} Plate)"),
        (3, 4, "DRAW ENTRIES", str(total_entrants)),
        (5, 6, "MATCHES PLAYED", f"{total_played} / {total_real} ({pct_str})" if total_real else "Roll of Honour"),
        (7, 9, "FINALS DAY", finals_str),
    ]
    ws.row_dimensions[row].height = 17
    ws.row_dimensions[row + 1].height = 28
    for c_start, c_end, lbl, val in kpis:
        ws.merge_cells(start_row=row, start_column=c_start, end_row=row, end_column=c_end)
        ws.merge_cells(start_row=row + 1, start_column=c_start, end_row=row + 1, end_column=c_end)
        for c in range(c_start, c_end + 1):
            ws.cell(row=row, column=c).fill = _fill(_PAGE_BG)
            ws.cell(row=row + 1, column=c).fill = _fill(_WHITE)
            _merge_border(
                ws.cell(row=row, column=c),
                top=_side(theme.primary, "medium"),
                left=_side(_BORDER_LIGHT) if c == c_start else None,
                right=_side(_BORDER_LIGHT) if c == c_end else None,
            )
            _merge_border(
                ws.cell(row=row + 1, column=c),
                bottom=_side(_BORDER_LIGHT),
                left=_side(_BORDER_LIGHT) if c == c_start else None,
                right=_side(_BORDER_LIGHT) if c == c_end else None,
            )
        _set_text_cell(
            ws,
            row,
            c_start,
            lbl,
            font=Font(name="Calibri", size=8, bold=True, color=_TEXT_MUTED),
            fill=_fill(_PAGE_BG),
            alignment=Alignment(horizontal="center", vertical="center"),
        )
        _set_text_cell(
            ws,
            row + 1,
            c_start,
            val,
            font=Font(name="Calibri", size=12, bold=True, color=theme.dark),
            fill=_fill(_WHITE),
            alignment=Alignment(horizontal="center", vertical="center"),
        )

    row += 3
    ws.row_dimensions[row].height = 24
    _set_text_cell(
        ws,
        row,
        1,
        "Roll of Honour & Events Directory",
        font=Font(name="Calibri", size=12, bold=True, color=theme.dark),
        alignment=Alignment(horizontal="left", vertical="center"),
    )
    row += 1

    headers = [
        "Event",
        "Type",
        "Format",
        "Draw Size",
        "Entrants",
        "Matches Played",
        "Champion",
        "Runner-Up",
        "Final Score",
    ]
    ws.row_dimensions[row].height = 24
    for col_idx, text in enumerate(headers, start=1):
        _set_text_cell(
            ws,
            row,
            col_idx,
            text,
            font=Font(name="Calibri", size=10, bold=True, color=_WHITE),
            fill=_fill(_NAVY),
            alignment=Alignment(
                horizontal="left" if col_idx in (1, 7, 8) else "center",
                vertical="center",
            ),
            border=Border(
                left=_side(_NAVY),
                right=_side(_NAVY),
                top=_side(_NAVY),
                bottom=_side(_NAVY),
            ),
        )
    row += 1

    for idx, draw in enumerate(draws):
        stats = draw_stats[draw.id]
        sheet_title = draw_sheet_names[draw.id]
        row_bg = _WHITE if idx % 2 == 0 else _PAGE_BG
        ws.row_dimensions[row].height = 22
        cell_border = Border(
            left=_side(_BORDER_SUBTLE),
            right=_side(_BORDER_SUBTLE),
            top=_side(_BORDER_SUBTLE),
            bottom=_side(_BORDER_SUBTLE),
        )

        event_cell = _set_text_cell(
            ws,
            row,
            1,
            draw.name,
            font=Font(name="Calibri", size=10, bold=True, color=theme.primary, underline="single"),
            fill=_fill(row_bg),
            alignment=Alignment(horizontal="left", vertical="center"),
            border=cell_border,
        )
        event_cell.hyperlink = f"#{_format_sheet_ref(sheet_title)}!A1"

        _set_text_cell(
            ws,
            row,
            2,
            "Plate" if draw.is_plate else "Main",
            font=Font(name="Calibri", size=9, bold=True, color=_PLATE_TAB if draw.is_plate else theme.pill_text),
            fill=_fill("FEF3C7" if draw.is_plate else theme.soft),
            alignment=Alignment(horizontal="center", vertical="center"),
            border=cell_border,
        )
        _set_text_cell(
            ws,
            row,
            3,
            "Doubles" if draw.is_doubles else "Singles",
            font=Font(name="Calibri", size=9, color=_TEXT_SECONDARY),
            fill=_fill(row_bg),
            alignment=Alignment(horizontal="center", vertical="center"),
            border=cell_border,
        )
        _set_text_cell(
            ws,
            row,
            4,
            draw.draw_size if draw.draw_size else "—",
            font=Font(name="Calibri", size=9, color=_TEXT_SECONDARY),
            fill=_fill(row_bg),
            alignment=Alignment(horizontal="center", vertical="center"),
            border=cell_border,
        )
        _set_text_cell(
            ws,
            row,
            5,
            stats["entrants"],
            font=Font(name="Calibri", size=9, color=_TEXT_SECONDARY),
            fill=_fill(row_bg),
            alignment=Alignment(horizontal="center", vertical="center"),
            border=cell_border,
        )
        matches_txt = (
            f"{stats['played']} / {stats['real_matches']}"
            if stats["real_matches"] > 0
            else "Archive"
            if (draw.champion_entrant_id or draw.runner_up_entrant_id)
            else "Not Drawn"
        )
        _set_text_cell(
            ws,
            row,
            6,
            matches_txt,
            font=Font(name="Calibri", size=9, color=_TEXT_SECONDARY),
            fill=_fill(row_bg),
            alignment=Alignment(horizontal="center", vertical="center"),
            border=cell_border,
        )

        champ_label = ""
        if draw.champion_entrant is not None:
            champ_label = _safe_entrant_label(draw.champion_entrant)
            badge = _compute_entrant_badge(draw.champion_entrant, uses_handicap=uses_handicap)
            if badge:
                champ_label = f"{champ_label} ({badge})"
        _set_text_cell(
            ws,
            row,
            7,
            champ_label or "—",
            font=Font(name="Calibri", size=9, bold=bool(champ_label), color=_CHAMP_TEXT if champ_label else _BYE_TEXT),
            fill=_fill(_CHAMP_BG if champ_label else row_bg),
            alignment=Alignment(horizontal="left", vertical="center"),
            border=cell_border,
        )

        ru_label = ""
        if draw.runner_up_entrant is not None:
            ru_label = _safe_entrant_label(draw.runner_up_entrant)
            badge = _compute_entrant_badge(draw.runner_up_entrant, uses_handicap=uses_handicap)
            if badge:
                ru_label = f"{ru_label} ({badge})"
        _set_text_cell(
            ws,
            row,
            8,
            ru_label or "—",
            font=Font(name="Calibri", size=9, color=_RU_TEXT if ru_label else _BYE_TEXT),
            fill=_fill(_RU_BG if ru_label else row_bg),
            alignment=Alignment(horizontal="left", vertical="center"),
            border=cell_border,
        )

        _set_text_cell(
            ws,
            row,
            9,
            stats["final_score"] or "—",
            font=Font(name="Calibri", size=9, color=_TEXT_SECONDARY),
            fill=_fill(row_bg),
            alignment=Alignment(horizontal="center", vertical="center"),
            border=cell_border,
        )
        row += 1

    if not draws:
        ws.merge_cells(start_row=row, start_column=1, end_row=row, end_column=9)
        _set_text_cell(
            ws,
            row,
            1,
            "No draws created for this edition yet.",
            font=Font(name="Calibri", size=10, italic=True, color=_TEXT_MUTED),
            alignment=Alignment(horizontal="center", vertical="center"),
        )


def _build_finals_day_sheet(
    wb: Workbook,
    *,
    edition: CompetitionEdition,
    theme: ExcelTheme,
    all_matches_with_draw: list[tuple[Draw, TournamentMatch]],
    handicaps_by_match_id: dict[int, dict | None],
    uses_handicap: bool,
) -> None:
    finals_matches: list[TournamentMatch] = []
    max_round_by_draw: dict[int, int] = {}
    for draw, m in all_matches_with_draw:
        rn = m.round.round_number
        if rn > max_round_by_draw.get(draw.id, 0):
            max_round_by_draw[draw.id] = rn
    for draw, m in all_matches_with_draw:
        r_name = (m.round.name or "").strip().lower()
        is_final = (m.round.round_number == max_round_by_draw.get(draw.id, 0) and r_name == "final") or is_match_scheduled(m)
        if is_final:
            m.draw = draw
            finals_matches.append(m)

    finals_matches = sort_finals_matches(finals_matches)
    if not finals_matches:
        return

    ws = wb.create_sheet(title="Finals Day")
    ws.sheet_properties.tabColor = _FINALS_TAB
    _configure_print_setup(ws, hide_gridlines=True)

    col_widths = {1: 8, 2: 10, 3: 15, 4: 24, 5: 28, 6: 28, 7: 28, 8: 18, 9: 24, 10: 22}
    for col_idx, width in col_widths.items():
        ws.column_dimensions[get_column_letter(col_idx)].width = width

    finals_date = _format_date(edition.end_date) if edition.end_date else "Date TBC"
    row = _draw_banner(
        ws,
        theme=theme,
        max_col=10,
        title=f"FINALS DAY ORDER OF PLAY  ·  {edition.name}",
        subtitle=f"{finals_date}  |  Highgate CLTC",
        show_back_link=True,
    )

    if (edition.finals_day_notes or "").strip():
        ws.merge_cells(start_row=row, start_column=1, end_row=row, end_column=10)
        ws.row_dimensions[row].height = 24
        _set_text_cell(
            ws,
            row,
            1,
            edition.finals_day_notes.strip(),
            font=Font(name="Calibri", size=10, bold=True, color=_WARN_TEXT),
            fill=_fill(_WARN_BG),
            alignment=Alignment(horizontal="left", vertical="center", wrap_text=True, indent=1),
            border=Border(
                left=_side(_WARN_BORDER, "medium"),
                right=_side(_WARN_BORDER),
                top=_side(_WARN_BORDER),
                bottom=_side(_WARN_BORDER),
            ),
        )
        row += 1
    row += 1

    headers = [
        "Order",
        "Start Time",
        "Court",
        "Event",
        "Entrant A",
        "Entrant B",
        "Grades & Starting Score" if uses_handicap else "Seeds",
        "Score / Status",
        "Winner",
        "Notes",
    ]
    ws.row_dimensions[row].height = 24
    for col_idx, text in enumerate(headers, start=1):
        _set_text_cell(
            ws,
            row,
            col_idx,
            text,
            font=Font(name="Calibri", size=10, bold=True, color=_WHITE),
            fill=_fill(_NAVY),
            alignment=Alignment(
                horizontal="center" if col_idx in (1, 2, 3, 8) else "left",
                vertical="center",
            ),
        )
    ws.freeze_panes = f"A{row + 1}"
    row += 1

    for idx, m in enumerate(finals_matches):
        bg = _WHITE if idx % 2 == 0 else _PAGE_BG
        ws.row_dimensions[row].height = 24
        border = Border(
            left=_side(_BORDER_SUBTLE),
            right=_side(_BORDER_SUBTLE),
            top=_side(_BORDER_SUBTLE),
            bottom=_side(_BORDER_SUBTLE),
        )

        a_lbl = _safe_entrant_label(m.entrant_a)
        b_lbl = _safe_entrant_label(m.entrant_b)
        if uses_handicap:
            ga = (m.entrant_a.effective_grade if m.entrant_a else "") or ""
            gb = (m.entrant_b.effective_grade if m.entrant_b else "") or ""
            hc_txt = _format_handicap_compact(handicaps_by_match_id.get(m.id))
            info_txt = " · ".join(p for p in [f"{ga} vs {gb}" if (ga or gb) else "", hc_txt] if p)
        else:
            sa = f"#{m.entrant_a.seed}" if m.entrant_a and m.entrant_a.seed else ""
            sb = f"#{m.entrant_b.seed}" if m.entrant_b and m.entrant_b.seed else ""
            info_txt = f"{sa} vs {sb}" if (sa or sb) else "Unseeded"

        winner_lbl = _safe_entrant_label(m.winner) if m.winner_id is not None else ""
        note_parts = [p for p in [(m.schedule_note or "").strip(), (m.notes or "").strip()] if p]

        vals = [
            m.schedule_slot_order if m.schedule_slot_order is not None else "—",
            format_time_hhmm(m.scheduled_start_time) or "—",
            (m.scheduled_court or "").strip() or "TBC",
            m.draw.name,
            a_lbl,
            b_lbl,
            info_txt,
            _format_match_score(m),
            winner_lbl or "—",
            " | ".join(note_parts),
        ]
        for col_idx, val in enumerate(vals, start=1):
            _set_text_cell(
                ws,
                row,
                col_idx,
                val,
                font=Font(
                    name="Calibri",
                    size=9,
                    bold=col_idx in (4, 9) and bool(val != "—"),
                    color=_WIN_TEXT if col_idx == 9 and winner_lbl else _TEXT_SECONDARY,
                ),
                fill=_fill(_WIN_BG if col_idx == 9 and winner_lbl else bg),
                alignment=Alignment(
                    horizontal="center" if col_idx in (1, 2, 3, 8) else "left",
                    vertical="center",
                    wrap_text=col_idx in (7, 10),
                ),
                border=border,
            )
        row += 1


def _build_draw_sheet(
    wb: Workbook,
    *,
    edition: CompetitionEdition,
    draw: Draw,
    sheet_title: str,
    theme: ExcelTheme,
    uses_handicap: bool,
    matches: list[TournamentMatch],
    entrants: list[DrawEntrant],
    rounds_by_num: dict[int, object],
    handicaps_by_match_id: dict[int, dict | None],
) -> None:
    ws = wb.create_sheet(title=sheet_title)
    ws.sheet_properties.tabColor = theme.plate_tab if draw.is_plate else theme.main_tab
    _configure_print_setup(ws, hide_gridlines=True)

    rounds_order = sorted({m.round.round_number for m in matches})
    matches_by_round: dict[int, list[TournamentMatch]] = {}
    for m in matches:
        matches_by_round.setdefault(m.round.round_number, []).append(m)
    for bucket in matches_by_round.values():
        bucket.sort(key=lambda m: (m.position_in_round, m.id))

    num_rounds = len(rounds_order)
    has_single_final = bool(
        num_rounds > 0 and len(matches_by_round.get(rounds_order[-1], [])) == 1
    )
    ledger_col_count = 16 if uses_handicap else 13
    bracket_col_count = (num_rounds * 4 - 2) if num_rounds > 0 else 0
    if has_single_final:
        bracket_col_count += 3  # 1 connector + 2 champion box cols
    banner_cols = max(ledger_col_count, bracket_col_count, 6)

    champ_txt = _safe_entrant_label(draw.champion_entrant) if draw.champion_entrant_id else ""
    ru_txt = _safe_entrant_label(draw.runner_up_entrant) if draw.runner_up_entrant_id else ""
    sub_parts = [
        edition.name,
        "Plate Draw" if draw.is_plate else "Main Draw",
        "Doubles" if draw.is_doubles else "Singles",
    ]
    if draw.draw_size:
        sub_parts.append(f"{draw.draw_size}-draw")
    if champ_txt:
        sub_parts.append(f"Champion: {champ_txt}")
    if ru_txt:
        sub_parts.append(f"Runner-Up: {ru_txt}")

    row = _draw_banner(
        ws,
        theme=theme,
        max_col=banner_cols,
        title=draw.name,
        subtitle="  |  ".join(sub_parts),
        show_back_link=True,
    )

    if matches:
        # Column widths for visual bracket (also wide enough to feel spacious)
        name_w = 32 if draw.is_doubles else 26
        badge_w = 7
        for r_idx in range(num_rounds):
            n_col = 1 + r_idx * 4
            b_col = n_col + 1
            ws.column_dimensions[get_column_letter(n_col)].width = name_w
            ws.column_dimensions[get_column_letter(b_col)].width = badge_w
            if r_idx < num_rounds - 1:
                ws.column_dimensions[get_column_letter(b_col + 1)].width = 2.6
                ws.column_dimensions[get_column_letter(b_col + 2)].width = 2.6
        if has_single_final:
            final_conn_col = 1 + (num_rounds - 1) * 4 + 2
            ws.column_dimensions[get_column_letter(final_conn_col)].width = 2.6
            ws.column_dimensions[get_column_letter(final_conn_col + 1)].width = 22
            ws.column_dimensions[get_column_letter(final_conn_col + 2)].width = 8

        # Round header row
        round_header_row = row + 1
        ws.row_dimensions[round_header_row].height = 28
        for r_idx, rn in enumerate(rounds_order):
            n_col = 1 + r_idx * 4
            b_col = n_col + 1
            rnd_obj = rounds_by_num.get(rn)
            r_name = rnd_obj.name if rnd_obj is not None else f"Round {rn}"
            deadline = _format_short_date(rnd_obj.deadline_date) if rnd_obj is not None else ""
            hdr_text = f"{r_name}\nPlay by {deadline}" if deadline else r_name
            ws.merge_cells(
                start_row=round_header_row,
                start_column=n_col,
                end_row=round_header_row,
                end_column=b_col,
            )
            _set_text_cell(
                ws,
                round_header_row,
                n_col,
                hdr_text,
                font=Font(name="Calibri", size=10, bold=True, color=_WHITE),
                fill=_fill(theme.primary),
                alignment=Alignment(horizontal="center", vertical="center", wrap_text=True),
            )
            ws.cell(row=round_header_row, column=b_col).fill = _fill(theme.primary)

        bracket_start = round_header_row + 1
        match_rows = _compute_bracket_rows(
            rounds_order,
            matches_by_round,
            start_row=bracket_start,
        )
        max_bracket_row = bracket_start

        for r_idx, rn in enumerate(rounds_order):
            n_col = 1 + r_idx * 4
            b_col = n_col + 1
            for m in matches_by_round.get(rn, []):
                r_top = match_rows[m.id]
                r_bot = r_top + 1
                r_foot = r_top + 2
                max_bracket_row = max(max_bracket_row, r_foot)

                ws.row_dimensions[r_top].height = 19
                ws.row_dimensions[r_bot].height = 19
                ws.row_dimensions[r_foot].height = 15
                ws.row_dimensions[r_foot + 1].height = 6

                is_bye_match = m.outcome_type == TournamentMatch.OutcomeType.BYE
                a_is_win = m.winner_id is not None and m.winner_id == m.entrant_a_id and not is_bye_match
                b_is_win = m.winner_id is not None and m.winner_id == m.entrant_b_id and not is_bye_match

                for target_row, ent, is_win in (
                    (r_top, m.entrant_a, a_is_win),
                    (r_bot, m.entrant_b, b_is_win),
                ):
                    is_bye = bool(ent is not None and ent.is_bye)
                    label = _safe_entrant_label(ent)
                    badge = _compute_entrant_badge(ent, uses_handicap=uses_handicap)
                    if not uses_handicap and badge and label not in ("TBD", "BYE"):
                        display = f"[{badge}] {label}"
                        badge_display = "✓" if is_win else ""
                    else:
                        display = label
                        badge_display = badge if badge else ("✓" if is_win else "")

                    row_bg = _WIN_BG if is_win else (_BYE_BG if is_bye else _WHITE)
                    text_color = _WIN_TEXT if is_win else (_BYE_TEXT if is_bye else _TEXT)
                    top_b = _side(theme.primary if not is_bye_match else _BORDER_LIGHT) if target_row == r_top else _side(_BORDER_SUBTLE)
                    bot_b = _side(_BORDER_SUBTLE)

                    _set_text_cell(
                        ws,
                        target_row,
                        n_col,
                        display,
                        font=Font(
                            name="Calibri",
                            size=9,
                            bold=is_win,
                            italic=is_bye or display == "TBD",
                            color=text_color,
                        ),
                        fill=_fill(row_bg),
                        alignment=Alignment(horizontal="left", vertical="center", indent=1),
                        border=Border(
                            left=_side(theme.primary if not is_bye_match else _BORDER_LIGHT),
                            right=_side(_BORDER_SUBTLE),
                            top=top_b,
                            bottom=bot_b,
                        ),
                    )
                    if uses_handicap and badge_display and badge_display != "✓":
                        g_bg, g_fg = _grade_fill_colors(badge_display)
                        b_fill = _fill(g_bg)
                        b_fg = g_fg
                    else:
                        b_fill = _fill(_WIN_BG if is_win else row_bg)
                        b_fg = _WIN_TEXT if is_win else theme.pill_text

                    _set_text_cell(
                        ws,
                        target_row,
                        b_col,
                        badge_display,
                        font=Font(name="Calibri", size=8, bold=True, color=b_fg),
                        fill=b_fill,
                        alignment=Alignment(horizontal="center", vertical="center"),
                        border=Border(
                            left=_side(_BORDER_SUBTLE),
                            right=_side(theme.primary if not is_bye_match else _BORDER_LIGHT),
                            top=top_b,
                            bottom=bot_b,
                        ),
                    )

                # Footer strip: score + Brookside starting handicap + Finals court/time
                score_txt = _format_match_score(m)
                hc_txt = _format_handicap_compact(handicaps_by_match_id.get(m.id)) if uses_handicap else ""
                sched_parts = [
                    p
                    for p in [
                        format_time_hhmm(m.scheduled_start_time) or "",
                        (m.scheduled_court or "").strip(),
                    ]
                    if p
                ]
                foot_parts = [score_txt]
                if hc_txt and not is_bye_match:
                    foot_parts.append(hc_txt)
                if sched_parts:
                    foot_parts.append(" ".join(sched_parts))
                foot_text = "  ·  ".join(foot_parts)

                ws.merge_cells(start_row=r_foot, start_column=n_col, end_row=r_foot, end_column=b_col)
                foot_bg = _BYE_BG if is_bye_match else theme.soft
                _set_text_cell(
                    ws,
                    r_foot,
                    n_col,
                    foot_text,
                    font=Font(name="Calibri", size=8, italic=is_bye_match, color=_TEXT_MUTED),
                    fill=_fill(foot_bg),
                    alignment=Alignment(horizontal="left", vertical="center", indent=1),
                    border=Border(
                        left=_side(theme.primary if not is_bye_match else _BORDER_LIGHT),
                        right=_side(theme.primary if not is_bye_match else _BORDER_LIGHT),
                        top=_side(_BORDER_SUBTLE),
                        bottom=_side(theme.primary if not is_bye_match else _BORDER_LIGHT),
                    ),
                )
                ws.cell(row=r_foot, column=b_col).fill = _fill(foot_bg)
                _merge_border(
                    ws.cell(row=r_foot, column=b_col),
                    right=_side(theme.primary if not is_bye_match else _BORDER_LIGHT),
                    top=_side(_BORDER_SUBTLE),
                    bottom=_side(theme.primary if not is_bye_match else _BORDER_LIGHT),
                )

        _draw_bracket_connectors(ws, rounds_order, matches_by_round, match_rows)

        # Champion Trophy Box right of Final match
        if has_single_final:
            final_match = matches_by_round[rounds_order[-1]][0]
            f_row = match_rows[final_match.id]
            f_conn_col = 1 + (num_rounds - 1) * 4 + 2
            c_left = f_conn_col + 1
            c_right = f_conn_col + 2
            _merge_border(
                ws.cell(row=f_row, column=f_conn_col),
                bottom=_side(_CHAMP_BORDER, "medium"),
            )
            champ_ent = draw.champion_entrant or final_match.winner
            ws.merge_cells(start_row=f_row, start_column=c_left, end_row=f_row, end_column=c_right)
            ws.merge_cells(start_row=f_row + 1, start_column=c_left, end_row=f_row + 1, end_column=c_right)
            ws.merge_cells(start_row=f_row + 2, start_column=c_left, end_row=f_row + 2, end_column=c_right)
            for rr in (f_row, f_row + 1, f_row + 2):
                for cc in (c_left, c_right):
                    ws.cell(row=rr, column=cc).fill = _fill(_CHAMP_BG)
                    _merge_border(
                        ws.cell(row=rr, column=cc),
                        top=_side(_CHAMP_BORDER, "medium") if rr == f_row else None,
                        bottom=_side(_CHAMP_BORDER, "medium") if rr == f_row + 2 else None,
                        left=_side(_CHAMP_BORDER, "medium") if cc == c_left else None,
                        right=_side(_CHAMP_BORDER, "medium") if cc == c_right else None,
                    )
            _set_text_cell(
                ws,
                f_row,
                c_left,
                "CHAMPION",
                font=Font(name="Calibri", size=8, bold=True, color=_CHAMP_TEXT),
                fill=_fill(_CHAMP_BG),
                alignment=Alignment(horizontal="center", vertical="center"),
            )
            _set_text_cell(
                ws,
                f_row + 1,
                c_left,
                _safe_entrant_label(champ_ent) if champ_ent is not None else "TBD",
                font=Font(name="Calibri", size=10, bold=True, color=_CHAMP_TEXT),
                fill=_fill(_CHAMP_BG),
                alignment=Alignment(horizontal="center", vertical="center"),
            )
            sub_info = _compute_entrant_badge(champ_ent, uses_handicap=uses_handicap)
            if final_match.winner_id is not None:
                f_score = _format_match_score(final_match)
                sub_info = f"{sub_info} · {f_score}" if sub_info else f_score
            _set_text_cell(
                ws,
                f_row + 2,
                c_left,
                sub_info or "—",
                font=Font(name="Calibri", size=8, italic=True, color=_CHAMP_TEXT),
                fill=_fill(_CHAMP_BG),
                alignment=Alignment(horizontal="center", vertical="center"),
            )

        # Structured Match Ledger below visual bracket
        ledger_row = max_bracket_row + 3
        ws.row_dimensions[ledger_row].height = 24
        _set_text_cell(
            ws,
            ledger_row,
            1,
            "Match-by-Match Results & Starting Handicaps" if uses_handicap else "Match-by-Match Results",
            font=Font(name="Calibri", size=12, bold=True, color=theme.dark),
            alignment=Alignment(horizontal="left", vertical="center"),
        )
        ledger_row += 1

        if uses_handicap:
            ledger_headers = [
                "Round",
                "Play By",
                "Match",
                "Entrant A",
                "Grade A",
                "Entrant B",
                "Grade B",
                "Table",
                "Higher Serves",
                "Lower Serves",
                "Winner",
                "Score",
                "Outcome",
                "Played",
                "Finals Slot",
                "Notes",
            ]
        else:
            ledger_headers = [
                "Round",
                "Play By",
                "Match",
                "Entrant A",
                "Seed A",
                "Entrant B",
                "Seed B",
                "Winner",
                "Score",
                "Outcome",
                "Played",
                "Finals Slot",
                "Notes",
            ]

        ws.row_dimensions[ledger_row].height = 23
        for col_idx, text in enumerate(ledger_headers, start=1):
            _set_text_cell(
                ws,
                ledger_row,
                col_idx,
                text,
                font=Font(name="Calibri", size=9, bold=True, color=_WHITE),
                fill=_fill(_NAVY),
                alignment=Alignment(horizontal="center" if col_idx not in (4, 6, 11 if uses_handicap else 8, len(ledger_headers)) else "left", vertical="center"),
            )
        ledger_row += 1

        # Ensure later ledger columns have usable widths without shrinking bracket cols
        min_ledger_widths = (
            {1: 16, 2: 10, 3: 8, 4: 26, 5: 8, 6: 26, 7: 8, 8: 13, 9: 16, 10: 16, 11: 24, 12: 16, 13: 11, 14: 12, 15: 18, 16: 22}
            if uses_handicap
            else {1: 16, 2: 10, 3: 8, 4: 26, 5: 8, 6: 26, 7: 8, 8: 24, 9: 16, 10: 11, 11: 12, 12: 18, 13: 22}
        )
        for col_idx, min_w in min_ledger_widths.items():
            letter = get_column_letter(col_idx)
            current_w = ws.column_dimensions[letter].width or 0
            if current_w < min_w:
                ws.column_dimensions[letter].width = min_w

        ordered_matches = sorted(matches, key=lambda m: (m.round.round_number, m.position_in_round, m.id))
        for idx, m in enumerate(ordered_matches):
            is_bye_match = m.outcome_type == TournamentMatch.OutcomeType.BYE
            bg = _BYE_BG if is_bye_match else (_WHITE if idx % 2 == 0 else _PAGE_BG)
            border = Border(
                left=_side(_BORDER_SUBTLE),
                right=_side(_BORDER_SUBTLE),
                top=_side(_BORDER_SUBTLE),
                bottom=_side(_BORDER_SUBTLE),
            )
            ws.row_dimensions[ledger_row].height = 20
            rnd_obj = rounds_by_num.get(m.round.round_number)
            r_name = rnd_obj.name if rnd_obj is not None else f"Round {m.round.round_number}"
            play_by = _format_short_date(rnd_obj.deadline_date) if rnd_obj is not None else ""
            a_lbl = _safe_entrant_label(m.entrant_a)
            b_lbl = _safe_entrant_label(m.entrant_b)
            a_badge = _compute_entrant_badge(m.entrant_a, uses_handicap=uses_handicap)
            b_badge = _compute_entrant_badge(m.entrant_b, uses_handicap=uses_handicap)
            winner_lbl = _safe_entrant_label(m.winner) if m.winner_id is not None else ""
            slot_parts = [
                p
                for p in [
                    format_time_hhmm(m.scheduled_start_time) or "",
                    (m.scheduled_court or "").strip(),
                ]
                if p
            ]
            slot_txt = " · ".join(slot_parts)
            played_txt = m.played_at.isoformat() if m.played_at else ""
            note_txt = " | ".join(p for p in [(m.schedule_note or "").strip(), (m.notes or "").strip()] if p)

            if uses_handicap:
                t_lbl, hs_lbl, ls_lbl = _format_handicap_columns(
                    None if is_bye_match else handicaps_by_match_id.get(m.id)
                )
                row_vals = [
                    r_name,
                    play_by,
                    m.position_in_round,
                    a_lbl,
                    a_badge,
                    b_lbl,
                    b_badge,
                    t_lbl,
                    hs_lbl,
                    ls_lbl,
                    winner_lbl,
                    _format_match_score(m),
                    _format_outcome_label(m),
                    played_txt,
                    slot_txt,
                    note_txt,
                ]
                winner_col = 11
            else:
                row_vals = [
                    r_name,
                    play_by,
                    m.position_in_round,
                    a_lbl,
                    a_badge,
                    b_lbl,
                    b_badge,
                    winner_lbl,
                    _format_match_score(m),
                    _format_outcome_label(m),
                    played_txt,
                    slot_txt,
                    note_txt,
                ]
                winner_col = 8

            for col_idx, val in enumerate(row_vals, start=1):
                is_win_cell = col_idx == winner_col and bool(winner_lbl) and not is_bye_match
                _set_text_cell(
                    ws,
                    ledger_row,
                    col_idx,
                    val,
                    font=Font(
                        name="Calibri",
                        size=9,
                        bold=is_win_cell,
                        italic=is_bye_match,
                        color=_BYE_TEXT if is_bye_match else (_WIN_TEXT if is_win_cell else _TEXT_SECONDARY),
                    ),
                    fill=_fill(_WIN_BG if is_win_cell else bg),
                    alignment=Alignment(
                        horizontal="left" if col_idx in (4, 6, winner_col, len(row_vals)) else "center",
                        vertical="center",
                    ),
                    border=border,
                )
            ledger_row += 1
    else:
        # 0-match states: Roll-of-Honour Archive OR Pre-Draw Entrants Roster
        for col_idx, w in {1: 8, 2: 34, 3: 12, 4: 14, 5: 18, 6: 24}.items():
            ws.column_dimensions[get_column_letter(col_idx)].width = w

        row += 1
        if draw.champion_entrant_id or draw.runner_up_entrant_id:
            ws.merge_cells(start_row=row, start_column=1, end_row=row, end_column=6)
            ws.row_dimensions[row].height = 24
            _set_text_cell(
                ws,
                row,
                1,
                "Historical Roll of Honour Archive — match-by-match bracket not digitized.",
                font=Font(name="Calibri", size=10, italic=True, color=_TEXT_MUTED),
                fill=_fill(theme.soft),
                alignment=Alignment(horizontal="left", vertical="center", indent=1),
            )
            row += 2
            for label, ent, bg_c, fg_c in (
                ("CHAMPION", draw.champion_entrant, _CHAMP_BG, _CHAMP_TEXT),
                ("RUNNER-UP", draw.runner_up_entrant, _RU_BG, _RU_TEXT),
            ):
                if ent is None:
                    continue
                ws.row_dimensions[row].height = 26
                ws.merge_cells(start_row=row, start_column=1, end_row=row, end_column=2)
                ws.merge_cells(start_row=row, start_column=3, end_row=row, end_column=6)
                _set_text_cell(
                    ws,
                    row,
                    1,
                    label,
                    font=Font(name="Calibri", size=10, bold=True, color=fg_c),
                    fill=_fill(bg_c),
                    alignment=Alignment(horizontal="center", vertical="center"),
                )
                _set_text_cell(
                    ws,
                    row,
                    3,
                    _safe_entrant_label(ent),
                    font=Font(name="Calibri", size=11, bold=True, color=fg_c),
                    fill=_fill(bg_c),
                    alignment=Alignment(horizontal="left", vertical="center", indent=1),
                )
                row += 1
            row += 1

        real_entrants = [e for e in entrants if not e.is_bye]
        if real_entrants:
            ws.row_dimensions[row].height = 24
            _set_text_cell(
                ws,
                row,
                1,
                "Registered Entrants",
                font=Font(name="Calibri", size=11, bold=True, color=theme.dark),
                alignment=Alignment(horizontal="left", vertical="center"),
            )
            row += 1
            r_headers = ["#", "Entrant / Pair", "Grade" if uses_handicap else "Seed", "Status"]
            ws.row_dimensions[row].height = 22
            for ci, h_txt in enumerate(r_headers, start=1):
                _set_text_cell(
                    ws,
                    row,
                    ci,
                    h_txt,
                    font=Font(name="Calibri", size=9, bold=True, color=_WHITE),
                    fill=_fill(_NAVY),
                    alignment=Alignment(horizontal="left" if ci == 2 else "center", vertical="center"),
                )
            row += 1
            for idx, ent in enumerate(real_entrants, start=1):
                members = list(ent.members.all())
                status_txt = (
                    "Paired" if draw.is_doubles and len(members) >= 2
                    else "Unpaired" if draw.is_doubles
                    else "Entered"
                )
                bg = _WHITE if idx % 2 == 1 else _PAGE_BG
                ws.row_dimensions[row].height = 20
                for ci, val in enumerate(
                    [idx, _safe_entrant_label(ent), _compute_entrant_badge(ent, uses_handicap=uses_handicap) or "—", status_txt],
                    start=1,
                ):
                    _set_text_cell(
                        ws,
                        row,
                        ci,
                        val,
                        font=Font(name="Calibri", size=9, color=_TEXT_SECONDARY),
                        fill=_fill(bg),
                        alignment=Alignment(horizontal="left" if ci == 2 else "center", vertical="center"),
                        border=Border(bottom=_side(_BORDER_SUBTLE)),
                    )
                row += 1
        elif not (draw.champion_entrant_id or draw.runner_up_entrant_id):
            ws.merge_cells(start_row=row, start_column=1, end_row=row, end_column=6)
            _set_text_cell(
                ws,
                row,
                1,
                "No entrants or matches recorded for this draw yet.",
                font=Font(name="Calibri", size=10, italic=True, color=_TEXT_MUTED),
                alignment=Alignment(horizontal="center", vertical="center"),
            )


def _build_ratings_sheet(
    wb: Workbook,
    *,
    edition: CompetitionEdition,
    theme: ExcelTheme,
    ratings: list[EditionRating],
    draws: list[Draw],
) -> None:
    ws = wb.create_sheet(title="Brookside Ratings")
    ws.sheet_properties.tabColor = _NAVY
    _configure_print_setup(ws, hide_gridlines=True)

    # Columns: Men (A:D), spacer E, Women (F:I), spacer J, Mixed (K:O), summary Total (P)
    widths = {
        1: 24, 2: 8, 3: 9, 4: 22,
        5: 2.5,
        6: 24, 7: 8, 8: 9, 9: 22,
        10: 2.5,
        11: 34, 12: 9, 13: 10, 14: 9, 15: 22,
        16: 10,
    }
    for ci, w in widths.items():
        ws.column_dimensions[get_column_letter(ci)].width = w

    row = _draw_banner(
        ws,
        theme=theme,
        max_col=16,
        title=f"BROOKSIDE RATINGS  ·  {edition.name}",
        subtitle="Individual Men's & Women's grades (A* strongest → M weakest, omitting I) plus standalone Mixed Doubles pair grades.",
        show_back_link=True,
    )

    competitors_by_id: dict[int, Competitor] = {}
    for r in ratings:
        if r.competitor is not None:
            competitors_by_id[r.competitor_id] = r.competitor
        if r.competitor_a is not None:
            competitors_by_id[r.competitor_a_id] = r.competitor_a
        if r.competitor_b is not None:
            competitors_by_id[r.competitor_b_id] = r.competitor_b
    genders = _resolve_genders_for_competitors(competitors_by_id, ratings, draws)

    single_grade_map: dict[tuple[str, int], str] = {}
    men_rows: list[tuple[str, str, str, str]] = []
    women_rows: list[tuple[str, str, str, str]] = []
    mixed_raw: list[EditionRating] = []

    for r in ratings:
        note_txt = " | ".join(
            p for p in [(r.override_reason or "").strip(), (r.notes or "").strip()] if p
        )
        if r.category == EditionRating.Category.MEN and r.competitor is not None:
            name = format_competitor_name(r.competitor, authenticated=True)
            g = (r.grade or TBC_GRADE).upper()
            single_grade_map[("men", r.competitor_id)] = g
            men_rows.append((name, g, _team_tier_label(r.competitor.club_team_tier), note_txt))
        elif r.category == EditionRating.Category.WOMEN and r.competitor is not None:
            name = format_competitor_name(r.competitor, authenticated=True)
            g = (r.grade or TBC_GRADE).upper()
            single_grade_map[("women", r.competitor_id)] = g
            women_rows.append((name, g, _team_tier_label(r.competitor.club_team_tier), note_txt))
        elif r.category == EditionRating.Category.MIXED:
            mixed_raw.append(r)

    mixed_rows: list[tuple[str, str, str, str, str]] = []
    for r in mixed_raw:
        ca, cb = r.competitor_a, r.competitor_b
        if ca is None or cb is None:
            continue
        ga_gen = genders.get(ca.id, "")
        gb_gen = genders.get(cb.id, "")
        if ga_gen == "women" and gb_gen == "men":
            man_c, woman_c = cb, ca
        elif ga_gen == "men" and gb_gen == "women":
            man_c, woman_c = ca, cb
        else:
            man_c, woman_c = ca, cb
        label = (
            f"{format_competitor_name(man_c, authenticated=True)} & "
            f"{format_competitor_name(woman_c, authenticated=True)}"
        )
        man_g = single_grade_map.get(("men", man_c.id), "—")
        woman_g = single_grade_map.get(("women", woman_c.id), "—")
        note_txt = " | ".join(
            p for p in [(r.override_reason or "").strip(), (r.notes or "").strip()] if p
        )
        mixed_rows.append((label, man_g, woman_g, (r.grade or TBC_GRADE).upper(), note_txt))

    men_rows.sort(key=lambda x: (GRADE_RANK.get(x[1], 999), x[0].lower()))
    women_rows.sort(key=lambda x: (GRADE_RANK.get(x[1], 999), x[0].lower()))
    mixed_rows.sort(key=lambda x: (GRADE_RANK.get(x[3], 999), x[0].lower()))

    # Layout starts for the 3 side-by-side tables (after summary block)
    summary_title_row = row + 1
    summary_hdr_row = summary_title_row + 1
    summary_first_data = summary_hdr_row + 1  # Men, Women, Mixed, Total -> 4 rows
    table_section_row = summary_first_data + 5
    table_hdr_row = table_section_row + 1
    data_start_row = table_hdr_row + 1

    # Grade Distribution Summary (live COUNTIF & SUM formulas!)
    ws.row_dimensions[summary_title_row].height = 22
    _set_text_cell(
        ws,
        summary_title_row,
        1,
        "Grade Distribution Summary (Live Formulas)",
        font=Font(name="Calibri", size=11, bold=True, color=theme.dark),
    )
    summary_grades = list(GRADE_SCALE) + [TBC_GRADE]
    ws.row_dimensions[summary_hdr_row].height = 22
    _set_text_cell(
        ws, summary_hdr_row, 1, "Category",
        font=Font(name="Calibri", size=9, bold=True, color=_WHITE),
        fill=_fill(_NAVY),
        alignment=Alignment(horizontal="left", vertical="center", indent=1),
    )
    for g_idx, g in enumerate(summary_grades, start=2):
        _set_text_cell(
            ws, summary_hdr_row, g_idx, g,
            font=Font(name="Calibri", size=9, bold=True, color=_WHITE),
            fill=_fill(_NAVY),
            alignment=Alignment(horizontal="center", vertical="center"),
        )
    total_col_idx = 2 + len(summary_grades)
    _set_text_cell(
        ws, summary_hdr_row, total_col_idx, "Total",
        font=Font(name="Calibri", size=9, bold=True, color=_WHITE),
        fill=_fill(theme.primary),
        alignment=Alignment(horizontal="center", vertical="center"),
    )

    cat_specs = [
        ("Men", "B", len(men_rows)),
        ("Women", "G", len(women_rows)),
        ("Mixed Pairs", "N", len(mixed_rows)),
    ]
    for offset, (cat_lbl, grade_col_ltr, count) in enumerate(cat_specs):
        rr = summary_first_data + offset
        ws.row_dimensions[rr].height = 20
        bg = _WHITE if offset % 2 == 0 else _PAGE_BG
        _set_text_cell(
            ws, rr, 1, cat_lbl,
            font=Font(name="Calibri", size=9, bold=True, color=_TEXT_SECONDARY),
            fill=_fill(bg),
            alignment=Alignment(horizontal="left", vertical="center", indent=1),
            border=Border(bottom=_side(_BORDER_SUBTLE)),
        )
        for g_idx, g in enumerate(summary_grades, start=2):
            if count > 0:
                end_r = data_start_row + count - 1
                excel_criteria = g.replace("*", "~*")
                _set_formula_cell(
                    ws,
                    rr,
                    g_idx,
                    f'=COUNTIF(${grade_col_ltr}${data_start_row}:${grade_col_ltr}${end_r},"{excel_criteria}")',
                    font=Font(name="Calibri", size=9, color=_TEXT_SECONDARY),
                    fill=_fill(bg),
                    alignment=Alignment(horizontal="center", vertical="center"),
                    border=Border(bottom=_side(_BORDER_SUBTLE)),
                )
            else:
                _set_text_cell(
                    ws, rr, g_idx, 0,
                    font=Font(name="Calibri", size=9, color=_BYE_TEXT),
                    fill=_fill(bg),
                    alignment=Alignment(horizontal="center", vertical="center"),
                    border=Border(bottom=_side(_BORDER_SUBTLE)),
                )
        last_g_ltr = get_column_letter(total_col_idx - 1)
        _set_formula_cell(
            ws,
            rr,
            total_col_idx,
            f"=SUM(B{rr}:{last_g_ltr}{rr})",
            font=Font(name="Calibri", size=9, bold=True, color=theme.dark),
            fill=_fill(theme.soft),
            alignment=Alignment(horizontal="center", vertical="center"),
            border=Border(bottom=_side(_BORDER_SUBTLE)),
        )

    all_rr = summary_first_data + 3
    ws.row_dimensions[all_rr].height = 21
    _set_text_cell(
        ws, all_rr, 1, "All Entries",
        font=Font(name="Calibri", size=9, bold=True, color=theme.dark),
        fill=_fill(theme.soft),
        alignment=Alignment(horizontal="left", vertical="center", indent=1),
        border=Border(top=_side(theme.primary), bottom=_side(theme.primary)),
    )
    for col_idx in range(2, total_col_idx + 1):
        ltr = get_column_letter(col_idx)
        _set_formula_cell(
            ws,
            all_rr,
            col_idx,
            f"=SUM({ltr}{summary_first_data}:{ltr}{summary_first_data + 2})",
            font=Font(name="Calibri", size=9, bold=True, color=theme.dark),
            fill=_fill(theme.soft),
            alignment=Alignment(horizontal="center", vertical="center"),
            border=Border(top=_side(theme.primary), bottom=_side(theme.primary)),
        )

    # Three Side-by-Side Rating Tables
    sections = [
        (1, 4, f"MEN ({len(men_rows)})", ["Player", "Grade", "Team", "Notes"]),
        (6, 9, f"WOMEN ({len(women_rows)})", ["Player", "Grade", "Team", "Notes"]),
        (11, 15, f"MIXED PAIRS ({len(mixed_rows)})", ["Pair", "Man Grade", "Woman Grd", "Mixed", "Notes"]),
    ]
    ws.row_dimensions[table_section_row].height = 24
    ws.row_dimensions[table_hdr_row].height = 22
    for c_start, c_end, sec_title, col_hdrs in sections:
        ws.merge_cells(start_row=table_section_row, start_column=c_start, end_row=table_section_row, end_column=c_end)
        for cc in range(c_start, c_end + 1):
            ws.cell(row=table_section_row, column=cc).fill = _fill(theme.primary)
        _set_text_cell(
            ws, table_section_row, c_start, sec_title,
            font=Font(name="Calibri", size=10, bold=True, color=_WHITE),
            fill=_fill(theme.primary),
            alignment=Alignment(horizontal="left", vertical="center", indent=1),
        )
        for offset, h_txt in enumerate(col_hdrs):
            _set_text_cell(
                ws, table_hdr_row, c_start + offset, h_txt,
                font=Font(name="Calibri", size=9, bold=True, color=_WHITE),
                fill=_fill(_NAVY),
                alignment=Alignment(horizontal="left" if offset in (0, len(col_hdrs) - 1) else "center", vertical="center"),
            )

    def _write_single_panel(start_col: int, items: list[tuple[str, str, str, str]]):
        for idx, (name, grade, team, note) in enumerate(items):
            rr = data_start_row + idx
            ws.row_dimensions[rr].height = 20
            bg = _WHITE if idx % 2 == 0 else _PAGE_BG
            g_bg, g_fg = _grade_fill_colors(grade)
            bdr = Border(bottom=_side(_BORDER_SUBTLE), left=_side(_BORDER_SUBTLE), right=_side(_BORDER_SUBTLE))
            _set_text_cell(ws, rr, start_col, name, font=Font(name="Calibri", size=9, color=_TEXT), fill=_fill(bg), alignment=Alignment(horizontal="left", vertical="center"), border=bdr)
            _set_text_cell(ws, rr, start_col + 1, grade, font=Font(name="Calibri", size=9, bold=True, color=g_fg), fill=_fill(g_bg), alignment=Alignment(horizontal="center", vertical="center"), border=bdr)
            _set_text_cell(ws, rr, start_col + 2, team, font=Font(name="Calibri", size=9, color=_TEXT_MUTED), fill=_fill(bg), alignment=Alignment(horizontal="center", vertical="center"), border=bdr)
            _set_text_cell(ws, rr, start_col + 3, note, font=Font(name="Calibri", size=9, color=_TEXT_MUTED), fill=_fill(bg), alignment=Alignment(horizontal="left", vertical="center"), border=bdr)

    _write_single_panel(1, men_rows)
    _write_single_panel(6, women_rows)

    for idx, (pair_lbl, man_g, woman_g, mixed_g, note) in enumerate(mixed_rows):
        rr = data_start_row + idx
        ws.row_dimensions[rr].height = 20
        bg = _WHITE if idx % 2 == 0 else _PAGE_BG
        g_bg, g_fg = _grade_fill_colors(mixed_g)
        bdr = Border(bottom=_side(_BORDER_SUBTLE), left=_side(_BORDER_SUBTLE), right=_side(_BORDER_SUBTLE))
        _set_text_cell(ws, rr, 11, pair_lbl, font=Font(name="Calibri", size=9, color=_TEXT), fill=_fill(bg), alignment=Alignment(horizontal="left", vertical="center"), border=bdr)
        _set_text_cell(ws, rr, 12, man_g, font=Font(name="Calibri", size=9, color=_TEXT_MUTED), fill=_fill(bg), alignment=Alignment(horizontal="center", vertical="center"), border=bdr)
        _set_text_cell(ws, rr, 13, woman_g, font=Font(name="Calibri", size=9, color=_TEXT_MUTED), fill=_fill(bg), alignment=Alignment(horizontal="center", vertical="center"), border=bdr)
        _set_text_cell(ws, rr, 14, mixed_g, font=Font(name="Calibri", size=9, bold=True, color=g_fg), fill=_fill(g_bg), alignment=Alignment(horizontal="center", vertical="center"), border=bdr)
        _set_text_cell(ws, rr, 15, note, font=Font(name="Calibri", size=9, color=_TEXT_MUTED), fill=_fill(bg), alignment=Alignment(horizontal="left", vertical="center"), border=bdr)


def _build_seedings_sheet(
    wb: Workbook,
    *,
    edition: CompetitionEdition,
    theme: ExcelTheme,
    draws: list[Draw],
    entrants_by_draw: dict[int, list[DrawEntrant]],
    matches_by_draw: dict[int, list[TournamentMatch]],
    rounds_by_draw: dict[int, dict[int, object]],
) -> None:
    ws = wb.create_sheet(title="Seedings")
    ws.sheet_properties.tabColor = _NAVY
    _configure_print_setup(ws, freeze_cell="A6", hide_gridlines=True)

    widths = {1: 26, 2: 10, 3: 10, 4: 34, 5: 22}
    for ci, w in widths.items():
        ws.column_dimensions[get_column_letter(ci)].width = w

    row = _draw_banner(
        ws,
        theme=theme,
        max_col=5,
        title=f"SEEDINGS  ·  {edition.name}",
        subtitle="All seeded players and doubles pairs across Main & Plate draws with final tournament result.",
        show_back_link=True,
    )
    row += 1

    seeded_rows = []
    for draw in draws:
        rounds_map = {
            rn: getattr(r_obj, "name", f"Round {rn}")
            for rn, r_obj in rounds_by_draw.get(draw.id, {}).items()
        }
        d_matches = matches_by_draw.get(draw.id, [])
        for ent in sorted(
            (e for e in entrants_by_draw.get(draw.id, []) if not e.is_bye and e.seed is not None),
            key=lambda e: (e.seed, e.id),
        ):
            stage = _stage_label_for_entrant(draw, ent, d_matches, rounds_map)
            seeded_rows.append((draw.name, "Plate" if draw.is_plate else "Main", f"#{ent.seed}", _safe_entrant_label(ent), stage))

    if seeded_rows:
        headers = ["Event", "Draw", "Seed", "Entrant / Pair", "Tournament Result"]
        ws.row_dimensions[row].height = 24
        for ci, text in enumerate(headers, start=1):
            _set_text_cell(
                ws, row, ci, text,
                font=Font(name="Calibri", size=10, bold=True, color=_WHITE),
                fill=_fill(_NAVY),
                alignment=Alignment(horizontal="center" if ci in (2, 3) else "left", vertical="center"),
            )
        row += 1
        for idx, (ev, draw_kind, seed_lbl, name, stage) in enumerate(seeded_rows):
            ws.row_dimensions[row].height = 21
            bg = _WHITE if idx % 2 == 0 else _PAGE_BG
            is_champ = stage == "Champion"
            is_ru = stage == "Runner-Up"
            st_bg = _CHAMP_BG if is_champ else (_RU_BG if is_ru else bg)
            st_fg = _CHAMP_TEXT if is_champ else (_RU_TEXT if is_ru else _TEXT_SECONDARY)
            bdr = Border(bottom=_side(_BORDER_SUBTLE), left=_side(_BORDER_SUBTLE), right=_side(_BORDER_SUBTLE))
            _set_text_cell(ws, row, 1, ev, font=Font(name="Calibri", size=9, bold=True, color=_TEXT), fill=_fill(bg), alignment=Alignment(horizontal="left", vertical="center"), border=bdr)
            _set_text_cell(ws, row, 2, draw_kind, font=Font(name="Calibri", size=9, color=_TEXT_MUTED), fill=_fill(bg), alignment=Alignment(horizontal="center", vertical="center"), border=bdr)
            _set_text_cell(ws, row, 3, seed_lbl, font=Font(name="Calibri", size=9, bold=True, color=_SEED_TEXT), fill=_fill(_SEED_BG), alignment=Alignment(horizontal="center", vertical="center"), border=bdr)
            _set_text_cell(ws, row, 4, name, font=Font(name="Calibri", size=9, color=_TEXT), fill=_fill(bg), alignment=Alignment(horizontal="left", vertical="center"), border=bdr)
            _set_text_cell(ws, row, 5, stage, font=Font(name="Calibri", size=9, bold=(is_champ or is_ru), color=st_fg), fill=_fill(st_bg), alignment=Alignment(horizontal="left", vertical="center"), border=bdr)
            row += 1
    else:
        ws.merge_cells(start_row=row, start_column=1, end_row=row, end_column=5)
        ws.row_dimensions[row].height = 26
        _set_text_cell(
            ws, row, 1,
            "No seeds recorded for this edition.",
            font=Font(name="Calibri", size=10, italic=True, color=_TEXT_MUTED),
            fill=_fill(theme.soft),
            alignment=Alignment(horizontal="left", vertical="center", indent=1),
        )
        row += 2
        headers = ["Event", "Draw", "Size", "Entrants", "Champion"]
        ws.row_dimensions[row].height = 23
        for ci, text in enumerate(headers, start=1):
            _set_text_cell(
                ws, row, ci, text,
                font=Font(name="Calibri", size=10, bold=True, color=_WHITE),
                fill=_fill(_NAVY),
                alignment=Alignment(horizontal="center" if ci in (2, 3, 4) else "left", vertical="center"),
            )
        row += 1
        for idx, draw in enumerate(draws):
            bg = _WHITE if idx % 2 == 0 else _PAGE_BG
            ws.row_dimensions[row].height = 20
            bdr = Border(bottom=_side(_BORDER_SUBTLE))
            real_count = sum(1 for e in entrants_by_draw.get(draw.id, []) if not e.is_bye)
            champ = _safe_entrant_label(draw.champion_entrant) if draw.champion_entrant_id else "—"
            for ci, val in enumerate([draw.name, "Plate" if draw.is_plate else "Main", draw.draw_size or "—", real_count, champ], start=1):
                _set_text_cell(ws, row, ci, val, font=Font(name="Calibri", size=9, color=_TEXT_SECONDARY), fill=_fill(bg), alignment=Alignment(horizontal="center" if ci in (2, 3, 4) else "left", vertical="center"), border=bdr)
            row += 1


def _format_matrix_score_text(entry: dict, hg: str, lg: str) -> str:
    hs = entry["higher_serving"]
    ls = entry["lower_serving"]
    hs_h, hs_l = int(hs["higher"]), int(hs["lower"])
    ls_h, ls_l = int(ls["higher"]), int(ls["lower"])
    if hs_h == 0 and hs_l == 0 and ls_h == 0 and ls_l == 0:
        return "Level\n0 / 0"
    return (
        f"{hg} srv {_format_points(hs_h)}/{_format_points(hs_l)}\n"
        f"{lg} srv {_format_points(ls_h)}/{_format_points(ls_l)}"
    )


def _matrix_tier_fill(diff: int) -> tuple[str, str]:
    if diff == 0:
        return _MATRIX_TIERS[0]
    if diff <= 2:
        return _MATRIX_TIERS[1]
    if diff <= 5:
        return _MATRIX_TIERS[2]
    return _MATRIX_TIERS[3]


def _write_symmetric_points_matrix(
    ws,
    *,
    start_row: int,
    title: str,
    subtitle: str,
    table_json: dict,
    theme: ExcelTheme,
) -> tuple[int, str, str, str]:
    """Write a symmetric GRADE_SCALE matrix and return (next_row, hdr_row_range, hdr_col_range, data_range)."""
    max_col = 1 + len(GRADE_SCALE)
    last_col_ltr = get_column_letter(max_col)
    ws.merge_cells(start_row=start_row, start_column=1, end_row=start_row, end_column=max_col)
    ws.row_dimensions[start_row].height = 24
    _set_text_cell(
        ws, start_row, 1, title,
        font=Font(name="Calibri", size=11, bold=True, color=_WHITE),
        fill=_fill(theme.primary),
        alignment=Alignment(horizontal="left", vertical="center", indent=1),
    )
    ws.merge_cells(start_row=start_row + 1, start_column=1, end_row=start_row + 1, end_column=max_col)
    ws.row_dimensions[start_row + 1].height = 18
    _set_text_cell(
        ws, start_row + 1, 1, subtitle,
        font=Font(name="Calibri", size=9, italic=True, color=_TEXT_MUTED),
        fill=_fill(theme.soft),
        alignment=Alignment(horizontal="left", vertical="center", indent=1),
    )

    hdr_row = start_row + 2
    ws.row_dimensions[hdr_row].height = 22
    _set_text_cell(
        ws, hdr_row, 1, "Grade",
        font=Font(name="Calibri", size=9, bold=True, color=_WHITE),
        fill=_fill(_NAVY),
        alignment=Alignment(horizontal="center", vertical="center"),
    )
    for j, g in enumerate(GRADE_SCALE, start=2):
        _set_text_cell(
            ws, hdr_row, j, g,
            font=Font(name="Calibri", size=9, bold=True, color=_WHITE),
            fill=_fill(_NAVY),
            alignment=Alignment(horizontal="center", vertical="center"),
        )

    data_start = hdr_row + 1
    for i, ga in enumerate(GRADE_SCALE):
        rr = data_start + i
        ws.row_dimensions[rr].height = 28
        _set_text_cell(
            ws, rr, 1, ga,
            font=Font(name="Calibri", size=9, bold=True, color=_WHITE),
            fill=_fill(_NAVY),
            alignment=Alignment(horizontal="center", vertical="center"),
        )
        for j, gb in enumerate(GRADE_SCALE):
            cc = j + 2
            hi, lo = (ga, gb) if i <= j else (gb, ga)
            diff = abs(j - i)
            entry = table_json.get(f"{hi}:{lo}")
            txt = _format_matrix_score_text(entry, hi, lo) if isinstance(entry, dict) else "—"
            bg, fg = _matrix_tier_fill(diff)
            is_upper = i <= j
            _set_text_cell(
                ws, rr, cc, txt,
                font=Font(name="Calibri", size=8, bold=(i == j), italic=(not is_upper), color=fg),
                fill=_fill(bg),
                alignment=Alignment(horizontal="center", vertical="center", wrap_text=True),
                border=Border(
                    left=_side(_BORDER_SUBTLE),
                    right=_side(_BORDER_SUBTLE),
                    top=_side(_BORDER_SUBTLE),
                    bottom=_side(_BORDER_SUBTLE),
                ),
            )

    data_end = data_start + len(GRADE_SCALE) - 1
    hdr_row_range = f"$B${hdr_row}:${last_col_ltr}${hdr_row}"
    hdr_col_range = f"$A${data_start}:$A${data_end}"
    data_range = f"$B${data_start}:${last_col_ltr}${data_end}"
    return data_end + 2, hdr_row_range, hdr_col_range, data_range


def _write_symmetric_doubles_matrix(
    ws,
    *,
    start_row: int,
    title: str,
    warning: str,
    table_json: dict,
    theme: ExcelTheme,
) -> tuple[int, str, str, str]:
    max_col = 1 + len(GRADE_SCALE)
    last_col_ltr = get_column_letter(max_col)
    ws.merge_cells(start_row=start_row, start_column=1, end_row=start_row, end_column=max_col)
    ws.row_dimensions[start_row].height = 24
    _set_text_cell(
        ws, start_row, 1, title,
        font=Font(name="Calibri", size=11, bold=True, color=_WHITE),
        fill=_fill(theme.primary),
        alignment=Alignment(horizontal="left", vertical="center", indent=1),
    )
    ws.merge_cells(start_row=start_row + 1, start_column=1, end_row=start_row + 1, end_column=max_col)
    ws.row_dimensions[start_row + 1].height = 20
    _set_text_cell(
        ws, start_row + 1, 1, warning,
        font=Font(name="Calibri", size=9, bold=True, color=_WARN_TEXT),
        fill=_fill(_WARN_BG),
        alignment=Alignment(horizontal="left", vertical="center", indent=1),
        border=Border(
            left=_side(_WARN_BORDER, "medium"),
            right=_side(_WARN_BORDER),
            top=_side(_WARN_BORDER),
            bottom=_side(_WARN_BORDER),
        ),
    )

    hdr_row = start_row + 2
    ws.row_dimensions[hdr_row].height = 22
    _set_text_cell(
        ws, hdr_row, 1, "Grade",
        font=Font(name="Calibri", size=9, bold=True, color=_WHITE),
        fill=_fill(_NAVY),
        alignment=Alignment(horizontal="center", vertical="center"),
    )
    for j, g in enumerate(GRADE_SCALE, start=2):
        _set_text_cell(
            ws, hdr_row, j, g,
            font=Font(name="Calibri", size=9, bold=True, color=_WHITE),
            fill=_fill(_NAVY),
            alignment=Alignment(horizontal="center", vertical="center"),
        )

    data_start = hdr_row + 1
    for i, ga in enumerate(GRADE_SCALE):
        rr = data_start + i
        ws.row_dimensions[rr].height = 22
        _set_text_cell(
            ws, rr, 1, ga,
            font=Font(name="Calibri", size=9, bold=True, color=_WHITE),
            fill=_fill(_NAVY),
            alignment=Alignment(horizontal="center", vertical="center"),
        )
        for j, gb in enumerate(GRADE_SCALE):
            cc = j + 2
            hi, lo = (ga, gb) if i <= j else (gb, ga)
            combined = str(table_json.get(f"{hi}:{lo}", "—"))
            bg, fg = _grade_fill_colors(combined)
            _set_text_cell(
                ws, rr, cc, combined,
                font=Font(name="Calibri", size=9, bold=(i <= j), italic=(i > j), color=fg),
                fill=_fill(bg),
                alignment=Alignment(horizontal="center", vertical="center"),
                border=Border(
                    left=_side(_BORDER_SUBTLE),
                    right=_side(_BORDER_SUBTLE),
                    top=_side(_BORDER_SUBTLE),
                    bottom=_side(_BORDER_SUBTLE),
                ),
            )

    data_end = data_start + len(GRADE_SCALE) - 1
    hdr_row_range = f"$B${hdr_row}:${last_col_ltr}${hdr_row}"
    hdr_col_range = f"$A${data_start}:$A${data_end}"
    data_range = f"$B${data_start}:${last_col_ltr}${data_end}"
    return data_end + 2, hdr_row_range, hdr_col_range, data_range


def _build_handicap_rules_sheet(
    wb: Workbook,
    *,
    edition: CompetitionEdition,
    ruleset: HandicapRuleSet,
    theme: ExcelTheme,
) -> None:
    ws = wb.create_sheet(title="Handicap Rules")
    ws.sheet_properties.tabColor = _SLATE
    _configure_print_setup(ws, hide_gridlines=True)

    matrix_cols = 1 + len(GRADE_SCALE)
    ws.column_dimensions["A"].width = 18
    for ci in range(2, matrix_cols + 1):
        ws.column_dimensions[get_column_letter(ci)].width = 15

    ruleset_title = f"{ruleset.name} ({ruleset.year})"
    row = _draw_banner(
        ws,
        theme=theme,
        max_col=matrix_cols,
        title=f"BROOKSIDE HANDICAP RULES & TABLES  ·  {ruleset_title}",
        subtitle="Official Highgate CLTC handicap formula matrices with live interactive lookup calculator.",
        show_back_link=True,
    )
    row += 1

    # Section 1: Rules & Match Format Guide
    ws.merge_cells(start_row=row, start_column=1, end_row=row, end_column=matrix_cols)
    ws.row_dimensions[row].height = 23
    _set_text_cell(
        ws, row, 1, "1. Brookside Handicap Rules & Match Format",
        font=Font(name="Calibri", size=11, bold=True, color=theme.dark),
        alignment=Alignment(horizontal="left", vertical="center"),
    )
    row += 1

    guide_rows = [
        ("Grade Scale", f"A* (strongest) through M (weakest), omitting I ({len(GRADE_SCALE)} grades total). A* sits one rank above A and carries a -40 top penalty on the widest grade gaps.", False),
        ("Table Usage", "Table 1 = Men's Singles, Men's Doubles & Mixed Doubles.   Table 2 = Women's Singles & Women's Doubles.   Table 3 = Men's & Women's Doubles combined pair grade.", False),
        ("Mixed Doubles Exemption", "DO NOT apply Table 3 to Mixed Doubles. Every Mixed pair carries a standalone Mixed rating looked up directly in Table 1.", True),
        ("Match Format", "Best of 3 sets. Handicap starting scores apply at the start of EVERY game (0-0 / 15-0 / -15-15 etc.). The 3rd set is win-by-2 games.", False),
        ("Plate Eligibility", "First-match losers in any Main draw (Round 1 losers, plus Round 1 BYE recipients who lose their opening Round 2 match) qualify for the Plate.", False),
    ]
    for lbl, body, is_warning in guide_rows:
        ws.merge_cells(start_row=row, start_column=1, end_row=row, end_column=2)
        ws.merge_cells(start_row=row, start_column=3, end_row=row, end_column=matrix_cols)
        ws.row_dimensions[row].height = 26
        bg = _WARN_BG if is_warning else _WHITE
        fg = _WARN_TEXT if is_warning else _TEXT_SECONDARY
        bdr_col = _WARN_BORDER if is_warning else _BORDER_SUBTLE
        for cc in range(1, matrix_cols + 1):
            ws.cell(row=row, column=cc).fill = _fill(bg)
            _merge_border(
                ws.cell(row=row, column=cc),
                left=_side(bdr_col, "medium" if is_warning and cc == 1 else "thin") if cc in (1, 3) else None,
                right=_side(bdr_col) if cc == matrix_cols else None,
                top=_side(bdr_col),
                bottom=_side(bdr_col),
            )
        _set_text_cell(
            ws, row, 1, lbl,
            font=Font(name="Calibri", size=9, bold=True, color=fg if is_warning else theme.dark),
            fill=_fill(_WARN_BG if is_warning else theme.soft),
            alignment=Alignment(horizontal="left", vertical="center", indent=1),
        )
        _set_text_cell(
            ws, row, 3, body,
            font=Font(name="Calibri", size=9, bold=is_warning, color=fg),
            fill=_fill(bg),
            alignment=Alignment(horizontal="left", vertical="center", wrap_text=True, indent=1),
        )
        row += 1

    # Reserve Section 2 rows for the interactive calculator (populated once matrix ranges are known)
    calc_title_row = row + 1
    calc_hdr_row = calc_title_row + 1
    calc_val_row = calc_hdr_row + 1
    matrices_start = calc_val_row + 2

    mixed_uses_women = bool(getattr(ruleset, "mixed_uses_women_table", False))
    dim_lbl = f"{len(GRADE_SCALE)}×{len(GRADE_SCALE)}"
    t1_title = (
        "3. Table 1 — Men's (Singles & Doubles) Starting Scores"
        if mixed_uses_women
        else "3. Table 1 — Men's (Singles & Doubles) & Mixed Starting Scores"
    )
    t2_title = (
        "4. Table 2 — Women's & Mixed Starting Scores"
        if mixed_uses_women
        else "4. Table 2 — Women's (Singles & Doubles) Starting Scores"
    )
    t2_sub = (
        f"Symmetric {dim_lbl} matrix for Women's Singles, Women's Doubles, and Mixed Doubles matches."
        if mixed_uses_women
        else f"Symmetric {dim_lbl} matrix for Women's Singles and Women's Doubles matches."
    )
    t3_warn = (
        "2003–2005 historic ruleset: Mixed Doubles pairs combine converted Mixed Ranks via this table and score using Table 2."
        if mixed_uses_women
        else "DO NOT USE FOR MIXED DOUBLES — Mixed pairs carry a standalone Mixed grade used directly in Table 1."
    )

    # Section 3, 4, 5: Complete Symmetric Matrices
    next_r, t1_hr, t1_hc, t1_data = _write_symmetric_points_matrix(
        ws,
        start_row=matrices_start,
        title=t1_title,
        subtitle=f"Symmetric {dim_lbl} matrix: look up Side A down the left and Side B across the top (upper triangle bold; lower triangle mirrors the same matchup).",
        table_json=ruleset.men_mixed_table_json or {},
        theme=theme,
    )
    next_r, t2_hr, t2_hc, t2_data = _write_symmetric_points_matrix(
        ws,
        start_row=next_r,
        title=t2_title,
        subtitle=t2_sub,
        table_json=ruleset.women_table_json or {},
        theme=theme,
    )
    _end_r, t3_hr, t3_hc, t3_data = _write_symmetric_doubles_matrix(
        ws,
        start_row=next_r,
        title="5. Table 3 — Men's & Women's Doubles Combined Grade",
        warning=t3_warn,
        table_json=ruleset.doubles_combined_table_json or {},
        theme=theme,
    )

    # Now populate Section 2: Interactive Matchup Handicap Lookup Calculator (INDEX/MATCH)
    ws.merge_cells(start_row=calc_title_row, start_column=1, end_row=calc_title_row, end_column=matrix_cols)
    ws.row_dimensions[calc_title_row].height = 23
    _set_text_cell(
        ws, calc_title_row, 1, "2. Interactive Matchup Handicap Calculator (Edit Grades in Yellow Cells)",
        font=Font(name="Calibri", size=11, bold=True, color=theme.dark),
        alignment=Alignment(horizontal="left", vertical="center"),
    )

    calc_blocks = [
        (1, 1, "Side A Grade"),
        (2, 2, "Side B Grade"),
        (3, 5, "Table 1 — Men's Score" if mixed_uses_women else "Table 1 — Men's & Mixed Score"),
        (6, 8, "Table 2 — Women's & Mixed Score" if mixed_uses_women else "Table 2 — Women's Score"),
        (9, 11, "Table 3 — Doubles Combined Grade"),
    ]
    ws.row_dimensions[calc_hdr_row].height = 21
    ws.row_dimensions[calc_val_row].height = 34
    for cs, ce, h_lbl in calc_blocks:
        if ce > cs:
            ws.merge_cells(start_row=calc_hdr_row, start_column=cs, end_row=calc_hdr_row, end_column=ce)
            ws.merge_cells(start_row=calc_val_row, start_column=cs, end_row=calc_val_row, end_column=ce)
        _set_text_cell(
            ws, calc_hdr_row, cs, h_lbl,
            font=Font(name="Calibri", size=9, bold=True, color=_WHITE),
            fill=_fill(_NAVY),
            alignment=Alignment(horizontal="center", vertical="center"),
        )
        for cc in range(cs, ce + 1):
            ws.cell(row=calc_hdr_row, column=cc).fill = _fill(_NAVY)

    input_a_ref = f"$A${calc_val_row}"
    input_b_ref = f"$B${calc_val_row}"
    input_border = Border(
        left=_side(_CHAMP_BORDER, "medium"),
        right=_side(_CHAMP_BORDER, "medium"),
        top=_side(_CHAMP_BORDER, "medium"),
        bottom=_side(_CHAMP_BORDER, "medium"),
    )
    _set_text_cell(
        ws, calc_val_row, 1, "C",
        font=Font(name="Calibri", size=13, bold=True, color=_CHAMP_TEXT),
        fill=_fill(_CHAMP_BG),
        alignment=Alignment(horizontal="center", vertical="center"),
        border=input_border,
    )
    _set_text_cell(
        ws, calc_val_row, 2, "G",
        font=Font(name="Calibri", size=13, bold=True, color=_CHAMP_TEXT),
        fill=_fill(_CHAMP_BG),
        alignment=Alignment(horizontal="center", vertical="center"),
        border=input_border,
    )

    out_border = Border(
        left=_side(_BORDER_LIGHT),
        right=_side(_BORDER_LIGHT),
        top=_side(_BORDER_LIGHT),
        bottom=_side(_BORDER_LIGHT),
    )
    match_a = f'SUBSTITUTE(UPPER(TRIM({input_a_ref})),"*","~*")'
    match_b = f'SUBSTITUTE(UPPER(TRIM({input_b_ref})),"*","~*")'
    formula_defs = [
        (3, 5, f'=IFERROR(INDEX({t1_data},MATCH({match_a},{t1_hc},0),MATCH({match_b},{t1_hr},0)),"Enter A*-M")'),
        (6, 8, f'=IFERROR(INDEX({t2_data},MATCH({match_a},{t2_hc},0),MATCH({match_b},{t2_hr},0)),"Enter A*-M")'),
        (9, 11, f'=IFERROR(INDEX({t3_data},MATCH({match_a},{t3_hc},0),MATCH({match_b},{t3_hr},0)),"Enter A*-M")'),
    ]
    for cs, ce, formula in formula_defs:
        _set_formula_cell(
            ws, calc_val_row, cs, formula,
            font=Font(name="Calibri", size=10, bold=True, color=theme.dark),
            fill=_fill(theme.soft),
            alignment=Alignment(horizontal="center", vertical="center", wrap_text=True),
            border=out_border,
        )
        for cc in range(cs, ce + 1):
            ws.cell(row=calc_val_row, column=cc).fill = _fill(theme.soft)
            _merge_border(
                ws.cell(row=calc_val_row, column=cc),
                left=_side(_BORDER_LIGHT) if cc == cs else None,
                right=_side(_BORDER_LIGHT) if cc == ce else None,
                top=_side(_BORDER_LIGHT),
                bottom=_side(_BORDER_LIGHT),
            )


def _build_championship_rules_sheet(
    wb: Workbook,
    *,
    edition: CompetitionEdition,
    theme: ExcelTheme,
) -> None:
    ws = wb.create_sheet(title="Rules & Format")
    ws.sheet_properties.tabColor = _SLATE
    _configure_print_setup(ws, hide_gridlines=True)

    ws.column_dimensions["A"].width = 28
    ws.column_dimensions["B"].width = 48
    ws.column_dimensions["C"].width = 16
    ws.column_dimensions["D"].width = 16

    rules = get_effective_edition_rules(edition)
    third_labels = {
        THIRD_SET_FULL_TB7: "Full 3rd set (standard 7-point tie-break at 6–6)",
        THIRD_SET_MATCH_TB10: "10-point Championship Match Tie-Break",
        THIRD_SET_MATCH_TB10_OPTIONAL: "10-point Match Tie-Break (optional if both players agree)",
    }
    deuce_label = (
        "Sudden-death deuce (no advantage)"
        if rules["deuce_rule"] == DEUCE_SUDDEN_DEATH
        else "Standard advantage deuce"
    )
    late_labels = {"qf": "Quarter-Finals onwards", "sf": "Semi-Finals onwards", "final": "Final"}

    row = _draw_banner(
        ws,
        theme=theme,
        max_col=4,
        title=f"RULES & FORMAT  ·  {edition.name}",
        subtitle="Official tournament match rules and scoring configuration.",
        show_back_link=True,
    )
    row += 1

    items = [
        ("Match Structure", "Best of 3 sets (standard 7-point tie-break at 6–6 in sets)."),
        ("3rd Set Rule", third_labels.get(rules["third_set_format"], rules["third_set_format"])),
    ]
    if rules["late_round_from"] and rules["third_set_format"] != THIRD_SET_FULL_TB7:
        items.append((
            f"Late Rounds ({late_labels.get(rules['late_round_from'], rules['late_round_from'])})",
            "Mandatory full 3rd set (7-point tie-break at 6–6).",
        ))
    items.append(("Deuce Rule", deuce_label))
    if rules["default_surface"]:
        items.append(("Default Court Surface", rules["default_surface"]))
    if rules["balls_policy"]:
        items.append(("Match Balls", rules["balls_policy"]))
    items.append((
        "Plate Draw",
        "Players and doubles pairs who lose their first match (Round 1, or Round 2 after a Round 1 BYE) enter the Plate automatically unless they opt out.",
    ))
    if rules["match_guidance"]:
        items.append(("Match Guidance & Disputes", rules["match_guidance"]))

    for lbl, val in items:
        ws.row_dimensions[row].height = max(26, 16 * (str(val).count("\n") + 1))
        ws.merge_cells(start_row=row, start_column=2, end_row=row, end_column=4)
        _set_text_cell(
            ws, row, 1, lbl,
            font=Font(name="Calibri", size=10, bold=True, color=theme.dark),
            fill=_fill(theme.soft),
            alignment=Alignment(horizontal="left", vertical="center", indent=1),
            border=Border(left=_side(_BORDER_LIGHT), right=_side(_BORDER_SUBTLE), top=_side(_BORDER_SUBTLE), bottom=_side(_BORDER_SUBTLE)),
        )
        _set_text_cell(
            ws, row, 2, val,
            font=Font(name="Calibri", size=10, color=_TEXT_SECONDARY),
            fill=_fill(_WHITE),
            alignment=Alignment(horizontal="left", vertical="center", wrap_text=True, indent=1),
            border=Border(left=_side(_BORDER_SUBTLE), right=_side(_BORDER_LIGHT), top=_side(_BORDER_SUBTLE), bottom=_side(_BORDER_SUBTLE)),
        )
        for cc in (2, 3, 4):
            _merge_border(
                ws.cell(row=row, column=cc),
                left=_side(_BORDER_SUBTLE) if cc == 2 else None,
                right=_side(_BORDER_LIGHT) if cc == 4 else None,
                top=_side(_BORDER_SUBTLE),
                bottom=_side(_BORDER_SUBTLE),
            )
        row += 1


def build_edition_excel_workbook(edition: CompetitionEdition) -> Workbook:
    edition = (
        CompetitionEdition.objects.select_related("competition", "handicap_ruleset")
        .get(pk=edition.pk)
    )
    theme = _resolve_excel_theme(edition)
    uses_handicap = edition_uses_handicap(edition)

    ruleset = edition.handicap_ruleset
    if uses_handicap and ruleset is None:
        ruleset = HandicapRuleSet(**get_brookside_2026_tables())

    draws = sorted(
        edition.draws.select_related(
            "parent_draw", "champion_entrant", "runner_up_entrant"
        ).prefetch_related(
            "rounds",
            "champion_entrant__members__competitor",
            "runner_up_entrant__members__competitor",
        ),
        key=draw_sort_key,
    )
    draw_ids = [d.id for d in draws]

    entrants_by_draw: dict[int, list[DrawEntrant]] = {d.id: [] for d in draws}
    if draw_ids:
        all_entrants = (
            DrawEntrant.objects.filter(draw_id__in=draw_ids)
            .select_related("feeder_match__round", "feeder_eligible_entrant")
            .prefetch_related(
                "members__competitor",
                "feeder_match__entrant_a__members__competitor",
                "feeder_match__entrant_b__members__competitor",
                "feeder_eligible_entrant__members__competitor",
            )
            .order_by("draw_id", "seed", "id")
        )
        for ent in all_entrants:
            entrants_by_draw.setdefault(ent.draw_id, []).append(ent)

    entrants_by_id: dict[int, DrawEntrant] = {
        ent.id: ent
        for ent_list in entrants_by_draw.values()
        for ent in ent_list
    }

    matches_by_draw: dict[int, list[TournamentMatch]] = {d.id: [] for d in draws}
    all_matches_with_draw: list[tuple[Draw, TournamentMatch]] = []
    draws_by_id = {d.id: d for d in draws}
    if draw_ids:
        all_matches = (
            TournamentMatch.objects.filter(draw_id__in=draw_ids)
            .select_related("round")
            .order_by("draw_id", "round__round_number", "position_in_round", "id")
        )
        for m in all_matches:
            m.entrant_a = entrants_by_id.get(m.entrant_a_id)
            m.entrant_b = entrants_by_id.get(m.entrant_b_id)
            m.winner = entrants_by_id.get(m.winner_id)
            d_obj = draws_by_id[m.draw_id]
            m.draw = d_obj
            matches_by_draw.setdefault(m.draw_id, []).append(m)
            all_matches_with_draw.append((d_obj, m))

    rounds_by_draw: dict[int, dict[int, object]] = {}
    for d in draws:
        rounds_by_draw[d.id] = {r.round_number: r for r in d.rounds.all()}

    ratings = list(
        edition.ratings.select_related("competitor", "competitor_a", "competitor_b")
    )
    single_ratings: dict[tuple[str, int], str] = {}
    mixed_ratings: dict[tuple[int, int], str] = {}
    for r in ratings:
        if r.category in {EditionRating.Category.MEN, EditionRating.Category.WOMEN} and r.competitor_id:
            single_ratings[(r.category, r.competitor_id)] = r.grade
        elif r.category == EditionRating.Category.MIXED and r.competitor_a_id and r.competitor_b_id:
            key = (min(r.competitor_a_id, r.competitor_b_id), max(r.competitor_a_id, r.competitor_b_id))
            mixed_ratings[key] = r.grade

    handicaps_by_match_id: dict[int, dict | None] = {}
    if uses_handicap:
        for d_obj, m in all_matches_with_draw:
            handicaps_by_match_id[m.id] = _compute_in_memory_handicap(
                m, d_obj, ruleset, single_ratings, mixed_ratings
            )

    # Pre-reserve tab names so Overview hyperlinks stay exact and unique
    used_titles: set[str] = {"overview"}
    has_finals_tab = any(is_match_scheduled(m) for _, m in all_matches_with_draw)
    if has_finals_tab:
        used_titles.add("finals day")

    show_ratings_tab = uses_handicap or bool(ratings)
    has_any_seed = any(
        e.seed is not None
        for ent_list in entrants_by_draw.values()
        for e in ent_list
    )
    show_seedings_tab = (not uses_handicap) or has_any_seed
    show_handicap_rules_tab = uses_handicap or (edition.handicap_ruleset_id is not None)

    reserved_tail = []
    if show_ratings_tab:
        used_titles.add("brookside ratings")
        reserved_tail.append("ratings")
    if show_seedings_tab:
        used_titles.add("seedings")
        reserved_tail.append("seedings")
    if show_handicap_rules_tab:
        used_titles.add("handicap rules")
        reserved_tail.append("handicap_rules")
    else:
        used_titles.add("rules & format")
        reserved_tail.append("rules")

    draw_sheet_names: dict[int, str] = {
        d.id: _unique_sheet_title(d.name, used_titles)
        for d in draws
    }

    draw_stats: dict[int, dict] = {}
    for d in draws:
        d_matches = matches_by_draw.get(d.id, [])
        real_matches = [m for m in d_matches if m.outcome_type != TournamentMatch.OutcomeType.BYE]
        played = [
            m for m in real_matches
            if m.outcome_type in _DECIDED_OUTCOMES or m.winner_id is not None
        ]
        final_score = ""
        if d_matches:
            max_rn = max(m.round.round_number for m in d_matches)
            final_cands = [m for m in d_matches if m.round.round_number == max_rn]
            if len(final_cands) == 1 and final_cands[0].winner_id is not None:
                final_score = _format_match_score(final_cands[0])
        draw_stats[d.id] = {
            "entrants": sum(1 for e in entrants_by_draw.get(d.id, []) if not e.is_bye),
            "real_matches": len(real_matches),
            "played": len(played),
            "final_score": final_score,
        }

    wb = Workbook()
    _build_overview_sheet(
        wb,
        edition=edition,
        theme=theme,
        draws=draws,
        draw_sheet_names=draw_sheet_names,
        draw_stats=draw_stats,
        uses_handicap=uses_handicap,
    )

    if has_finals_tab:
        _build_finals_day_sheet(
            wb,
            edition=edition,
            theme=theme,
            all_matches_with_draw=all_matches_with_draw,
            handicaps_by_match_id=handicaps_by_match_id,
            uses_handicap=uses_handicap,
        )

    for d in draws:
        _build_draw_sheet(
            wb,
            edition=edition,
            draw=d,
            sheet_title=draw_sheet_names[d.id],
            theme=theme,
            uses_handicap=uses_handicap,
            matches=matches_by_draw.get(d.id, []),
            entrants=entrants_by_draw.get(d.id, []),
            rounds_by_num=rounds_by_draw.get(d.id, {}),
            handicaps_by_match_id=handicaps_by_match_id,
        )

    if show_ratings_tab:
        _build_ratings_sheet(
            wb,
            edition=edition,
            theme=theme,
            ratings=ratings,
            draws=draws,
        )

    if show_seedings_tab:
        _build_seedings_sheet(
            wb,
            edition=edition,
            theme=theme,
            draws=draws,
            entrants_by_draw=entrants_by_draw,
            matches_by_draw=matches_by_draw,
            rounds_by_draw=rounds_by_draw,
        )

    if show_handicap_rules_tab and ruleset is not None:
        _build_handicap_rules_sheet(
            wb,
            edition=edition,
            ruleset=ruleset,
            theme=theme,
        )
    else:
        _build_championship_rules_sheet(
            wb,
            edition=edition,
            theme=theme,
        )

    return wb


def render_edition_excel_bytes(edition: CompetitionEdition) -> tuple[bytes, str]:
    wb = build_edition_excel_workbook(edition)
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue(), get_edition_excel_filename(edition)
