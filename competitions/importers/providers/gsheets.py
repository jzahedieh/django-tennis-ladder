import datetime
import json
from pathlib import Path
import re
from typing import Any

from django.utils.text import slugify
import openpyxl

from competitions.importers.providers.base import BaseDrawProvider, register_provider
from competitions.importers.schemas import (
    CanonicalCompetitionMeta,
    CanonicalDrawInput,
    CanonicalEditionImport,
    CanonicalEditionMeta,
    CanonicalEntrantInput,
    CanonicalMatchInput,
    CanonicalRatingInput,
    CanonicalRoundInput,
)
from competitions.normalization import (
    clean_display_name,
    is_bye_label,
    normalize_name,
    split_doubles_label,
)

_MONTHS: dict[str, int] = {
    "jan": 1, "january": 1,
    "feb": 2, "february": 2,
    "mar": 3, "march": 3,
    "apr": 4, "april": 4,
    "may": 5,
    "jun": 6, "june": 6,
    "jul": 7, "july": 7,
    "aug": 8, "august": 8,
    "sep": 9, "sept": 9, "september": 9,
    "oct": 10, "october": 10,
    "nov": 11, "november": 11,
    "dec": 12, "december": 12,
}
_ORDINAL_DATE_RE = re.compile(
    r"(\d{1,2})(?:st|nd|rd|th)?\s+([A-Za-z]+)",
    re.IGNORECASE,
)
_EMPTY_SCORE_LABEL_RE = re.compile(r"^\s*score\s*:?\s*$", re.IGNORECASE)
_BRACKET_SIZE_RE = re.compile(r"bracket\s*[-–—]?\s*(\d+)", re.IGNORECASE)


def _as_bool(val: Any) -> bool | None:
    if isinstance(val, bool):
        return val
    if isinstance(val, str):
        low = val.strip().lower()
        if low == "true":
            return True
        if low == "false":
            return False
    return None


def _cell_str(grid: list[list[Any]], r: int, c: int) -> str:
    if r < 0 or r >= len(grid):
        return ""
    row = grid[r]
    if c < 0 or c >= len(row):
        return ""
    val = row[c]
    if val is None or isinstance(val, bool):
        return ""
    return clean_display_name(str(val))


def _cell_raw(grid: list[list[Any]], r: int, c: int) -> Any:
    if r < 0 or r >= len(grid):
        return None
    row = grid[r]
    if c < 0 or c >= len(row):
        return None
    return row[c]


def _parse_header_cell(raw_text: str, year: int) -> tuple[str, datetime.date | None]:
    if not raw_text:
        return "", None
    lines = [clean_display_name(line) for line in str(raw_text).splitlines()]
    lines = [line for line in lines if line]
    if not lines:
        return "", None

    label = lines[0]
    # Normalize common Brookside typo ("Quaterfinals" -> "Quarterfinals")
    if label.lower().startswith("quaterfinal"):
        label = "Quarterfinals"

    deadline: datetime.date | None = None
    for line in lines[1:]:
        m = _ORDINAL_DATE_RE.search(line)
        if m:
            day = int(m.group(1))
            month = _MONTHS.get(m.group(2).lower())
            if month:
                try:
                    deadline = datetime.date(year, month, day)
                except ValueError:
                    deadline = None
            break
    return label, deadline


def _load_sheets_from_source(
    source: str | Path | dict | list[list[Any]],
) -> dict[str, list[list[Any]]]:
    """
    Load 2D cell matrices from either:
    - an .xlsx file path (via openpyxl, data_only=True)
    - a 2D JSON matrix file path or dict ({"sheets": {"Bracket - 32": [[...]]}} or [[...]])
    - an in-memory 2D list
    """
    if isinstance(source, list):
        return {"Sheet1": source}

    if isinstance(source, dict):
        if "sheets" in source and isinstance(source["sheets"], dict):
            return source["sheets"]
        if "grid" in source and isinstance(source["grid"], list):
            sheet_name = str(source.get("sheet_name") or "Bracket")
            return {sheet_name: source["grid"]}
        return {k: v for k, v in source.items() if isinstance(v, list)}

    path = Path(source)
    suffix = path.suffix.lower()
    if suffix == ".xlsx":
        wb = openpyxl.load_workbook(path, data_only=True)
        sheets: dict[str, list[list[Any]]] = {}
        for name in wb.sheetnames:
            ws = wb[name]
            matrix = [
                [ws.cell(r, c).value for c in range(1, ws.max_column + 1)]
                for r in range(1, ws.max_row + 1)
            ]
            sheets[name] = matrix
        return sheets

    if suffix == ".json":
        raw = json.loads(path.read_text(encoding="utf-8"))
        return _load_sheets_from_source(raw)

    raise ValueError(
        f"GoogleSheetsGridProvider supports .xlsx or 2D .json files; got {path.name!r}."
    )


def _infer_draw_metadata(
    source_name: str,
    draw_name: str | None = None,
    gender_category: str | None = None,
    is_doubles: bool | None = None,
    is_plate: bool | None = None,
) -> tuple[str, str, bool, bool]:
    base = draw_name or re.sub(r"^\s*\d+\.\s*", "", source_name).strip()
    low = base.lower()

    inferred_plate = is_plate if is_plate is not None else ("plate" in low)
    if gender_category:
        inferred_cat = gender_category
    elif "mixed" in low:
        inferred_cat = "mixed"
    elif "women" in low or "ladies" in low:
        inferred_cat = "women"
    elif "men" in low:
        inferred_cat = "men"
    else:
        inferred_cat = "open"

    if is_doubles is not None:
        inferred_doubles = is_doubles
    else:
        inferred_doubles = ("double" in low) or (inferred_cat == "mixed")

    return base or "Draw", inferred_cat, inferred_doubles, inferred_plate


def parse_rankings_grid(grid: list[list[Any]]) -> list[CanonicalRatingInput]:
    """
    Parse Highgate Brookside Rankings sheet layout ('6. Rankings - 2026'):
      Row 1 headers: 'Men Rankings' (col A-B), 'Women Rankings' (col D-E), 'Mixed Rankings' (col G-H)
    Auto-detects header columns rather than hardcoding column indices.
    """
    if not grid:
        return []

    header_row = grid[0]
    category_cols: list[tuple[int, str]] = []
    for c, val in enumerate(header_row):
        text = clean_display_name(str(val or "")).lower()
        if not text:
            continue
        if "mixed" in text and "rank" in text:
            category_cols.append((c, "mixed"))
        elif ("women" in text or "ladies" in text) and "rank" in text:
            category_cols.append((c, "women"))
        elif "men" in text and "rank" in text:
            category_cols.append((c, "men"))

    ratings: list[CanonicalRatingInput] = []
    for r in range(1, len(grid)):
        for col, cat in category_cols:
            raw_name = _cell_str(grid, r, col)
            raw_grade = _cell_str(grid, r, col + 1).upper()
            if not raw_name:
                continue
            grade = raw_grade or "TBC"
            if cat == "mixed":
                members = split_doubles_label(raw_name)
                if len(members) != 2:
                    continue
            else:
                members = [raw_name]
            ratings.append(
                CanonicalRatingInput(category=cat, grade=grade, members=members)
            )
    return ratings


@register_provider
class GoogleSheetsGridProvider(BaseDrawProvider):
    """
    Extracts two-sided Brookside knockout brackets (and optional rankings sheets)
    from 2D cell grids (.xlsx via openpyxl or 2D JSON matrices — never flattened CSV).

    Handles real-world Highgate Brookside sheet conventions:
    - Auto-selects the 'Bracket*' worksheet (ignoring 'Teams' and stray blank tabs)
    - Anchors matches on vertical pairs of boolean TRUE/FALSE checkboxes:
        * Left half: checkbox column immediately LEFT of player name column
        * Right half: checkbox column immediately RIGHT of player name column
        * Center Finals: asymmetric (Player A checkbox LEFT, Player B checkbox RIGHT)
          plus 'Champion' / 'Score' summary box fallback
    - Ignores stray cell notes ('Playing 5 May', 'td', 'red d', 'x') and stray names
    - Supports split two-row score cells where row+1 is 'Score:' and row+2 holds the score
    - Parses Row 1 round headers & ordinal deadlines ('Round 1\\n26th April', 'Quaterfinals')
    """

    name = "gsheets"

    def _select_bracket_sheet(
        self, sheets: dict[str, list[list[Any]]], sheet_name: str | None = None
    ) -> tuple[str, list[list[Any]]]:
        if sheet_name and sheet_name in sheets:
            return sheet_name, sheets[sheet_name]
        for name, matrix in sheets.items():
            if "bracket" in name.lower():
                return name, matrix
        # Fallback: first non-Teams sheet that contains boolean checkboxes
        for name, matrix in sheets.items():
            if name.lower() == "teams":
                continue
            if any(
                _as_bool(cell) is not None
                for row in matrix
                for cell in row
            ):
                return name, matrix
        first_name = next(iter(sheets))
        return first_name, sheets[first_name]

    def _find_finals_match(
        self, grid: list[list[Any]]
    ) -> tuple[int | None, int | None]:
        """
        Locate the center Finals match by finding (row_a, name_col) where
        (row_a, name_col - 1) is a boolean checkbox AND (row_a + 1, name_col + 1)
        is a boolean checkbox, while neither is part of a same-column pair.
        """
        num_rows = len(grid)
        max_cols = max((len(row) for row in grid), default=0)

        # First check Row 1 for explicit 'Finals' column
        finals_header_cols = [
            c
            for c in range(max_cols)
            if "final" in _cell_str(grid, 0, c).lower()
            and "semi" not in _cell_str(grid, 0, c).lower()
            and "quarter" not in _cell_str(grid, 0, c).lower()
            and "quater" not in _cell_str(grid, 0, c).lower()
        ]

        candidates: list[tuple[int, int]] = []
        for c in range(1, max_cols - 1):
            for r in range(1, num_rows - 1):
                left_cb = _as_bool(_cell_raw(grid, r, c - 1))
                right_cb = _as_bool(_cell_raw(grid, r + 1, c + 1))
                if left_cb is None or right_cb is None:
                    continue
                # Ensure this isn't a vertical pair on c-1 or c+1
                left_below = _as_bool(_cell_raw(grid, r + 1, c - 1))
                right_above = _as_bool(_cell_raw(grid, r, c + 1))
                if left_below is None and right_above is None:
                    candidates.append((r, c))

        if finals_header_cols:
            for r, c in candidates:
                if c in finals_header_cols:
                    return r, c
        if candidates:
            return candidates[0]
        if finals_header_cols:
            return None, finals_header_cols[0]
        return None, None

    def _find_champion_summary(
        self, grid: list[list[Any]], center_col: int
    ) -> tuple[str, str]:
        """Find optional Champion name and Score box near center_col."""
        champ_name = ""
        finals_score = ""
        num_rows = len(grid)
        col_start = max(0, center_col - 2)
        col_end = center_col + 3

        for r in range(1, num_rows - 1):
            for c in range(col_start, col_end):
                val = _cell_str(grid, r, c).lower()
                if val == "champion":
                    champ_name = _cell_str(grid, r + 1, c)
                    # Look up to 4 rows below Champion for a 'Score' label cell
                    for sr in range(r + 2, min(num_rows - 1, r + 6)):
                        if _EMPTY_SCORE_LABEL_RE.match(_cell_str(grid, sr, c)):
                            finals_score = _cell_str(grid, sr + 1, c)
                            break
                    return champ_name, finals_score
        return champ_name, finals_score

    def _extract_score(
        self,
        grid: list[list[Any]],
        row_b: int,
        name_col: int,
        cb_col: int | None,
    ) -> str:
        """
        Look at row_b + 1 in name_col; if that cell is literally 'Score:' with
        nothing after it, check row_b + 2 (as long as row_b + 2 is not a new
        match's checkbox row).
        """
        cand_1 = _cell_str(grid, row_b + 1, name_col)
        if cand_1 and not _EMPTY_SCORE_LABEL_RE.match(cand_1):
            return cand_1

        if _EMPTY_SCORE_LABEL_RE.match(cand_1):
            next_r = row_b + 2
            has_next_cb = (
                cb_col is not None and _as_bool(_cell_raw(grid, next_r, cb_col)) is not None
            )
            if not has_next_cb:
                cand_2 = _cell_str(grid, next_r, name_col)
                if cand_2:
                    return cand_2
            return cand_1

        return ""

    def load(
        self,
        source: str | Path | dict | list[list[Any]],
        **kwargs,
    ) -> CanonicalEditionImport:
        competition_slug = kwargs.get("competition_slug") or "brookside-handicap"
        competition_name = kwargs.get("competition_name") or "Brookside Handicap"
        competition_type = kwargs.get("competition_type") or "handicap"
        year = int(kwargs.get("year") or datetime.date.today().year)
        edition_status = kwargs.get("status") or "completed"
        is_public = kwargs.get("is_public", True)
        sheet_name_opt = kwargs.get("sheet_name")
        rankings_source = kwargs.get("rankings_file")

        source_stem = (
            Path(source).stem if isinstance(source, (str, Path)) else "Draw"
        )
        draw_name, gender_category, is_doubles, is_plate = _infer_draw_metadata(
            source_name=source_stem,
            draw_name=kwargs.get("draw_name"),
            gender_category=kwargs.get("gender_category"),
            is_doubles=kwargs.get("is_doubles"),
            is_plate=kwargs.get("is_plate"),
        )
        draw_slug = kwargs.get("draw_slug") or slugify(draw_name) or "draw"
        parent_draw_slug = kwargs.get("parent_draw_slug")

        sheets = _load_sheets_from_source(source)

        # Check if this file itself is a Rankings-only sheet
        first_sheet_matrix = next(iter(sheets.values()), [])
        if (
            len(sheets) == 1
            and first_sheet_matrix
            and any(
                "rankings" in clean_display_name(str(cell or "")).lower()
                for cell in first_sheet_matrix[0]
            )
        ):
            ratings = parse_rankings_grid(first_sheet_matrix)
            return CanonicalEditionImport(
                competition=CanonicalCompetitionMeta(
                    slug=competition_slug,
                    name=competition_name,
                    competition_type=competition_type,
                ),
                edition=CanonicalEditionMeta(
                    year=year,
                    status=edition_status,
                    is_public=is_public,
                    handicap_ruleset_year=year if competition_type == "handicap" else None,
                ),
                ratings=ratings,
                draws=[],
            )

        selected_sheet_name, grid = self._select_bracket_sheet(
            sheets, sheet_name=sheet_name_opt
        )
        num_rows = len(grid)
        max_cols = max((len(row) for row in grid), default=0)

        finals_row_a, center_col = self._find_finals_match(grid)
        if center_col is None:
            center_col = max_cols // 2

        # Collect vertical checkbox match pairs on left half (< center_col) and right half (> center_col)
        left_cols_matches: dict[int, list[dict]] = {}
        right_cols_matches: dict[int, list[dict]] = {}

        for c in range(max_cols):
            if c == center_col:
                continue
            r = 1
            while r < num_rows - 1:
                # Skip the Finals left/right checkboxes if they land on adjacent cols
                if finals_row_a is not None and (
                    (c == center_col - 1 and r == finals_row_a)
                    or (c == center_col + 1 and r == finals_row_a + 1)
                ):
                    r += 1
                    continue

                cb_a = _as_bool(_cell_raw(grid, r, c))
                cb_b = _as_bool(_cell_raw(grid, r + 1, c))
                if cb_a is not None and cb_b is not None:
                    if c < center_col:
                        name_col = c + 1
                        name_a = _cell_str(grid, r, name_col)
                        name_b = _cell_str(grid, r + 1, name_col)
                        raw_score = self._extract_score(grid, r + 1, name_col, c)
                        left_cols_matches.setdefault(c, []).append(
                            {
                                "row_a": r,
                                "cb_col": c,
                                "name_col": name_col,
                                "name_a": name_a,
                                "name_b": name_b,
                                "cb_a": cb_a,
                                "cb_b": cb_b,
                                "raw_score": raw_score,
                            }
                        )
                    else:
                        name_col = c - 1
                        name_a = _cell_str(grid, r, name_col)
                        name_b = _cell_str(grid, r + 1, name_col)
                        raw_score = self._extract_score(grid, r + 1, name_col, c)
                        right_cols_matches.setdefault(c, []).append(
                            {
                                "row_a": r,
                                "cb_col": c,
                                "name_col": name_col,
                                "name_a": name_a,
                                "name_b": name_b,
                                "cb_a": cb_a,
                                "cb_b": cb_b,
                                "raw_score": raw_score,
                            }
                        )
                    r += 2
                else:
                    r += 1

        left_cb_cols_sorted = sorted(left_cols_matches.keys())  # outer -> inner
        right_cb_cols_sorted = sorted(right_cols_matches.keys(), reverse=True)  # outer -> inner

        num_side_rounds = max(len(left_cb_cols_sorted), len(right_cb_cols_sorted))
        has_finals = finals_row_a is not None
        total_rounds = num_side_rounds + (1 if has_finals else 0)

        rounds_out: list[CanonicalRoundInput] = []
        entrants_by_key: dict[str, CanonicalEntrantInput] = {}
        matches_out: list[CanonicalMatchInput] = []
        match_keys_by_round_pos: dict[tuple[int, int], str] = {}

        def register_entrant(raw_name: str, fallback_slot_key: str) -> str | None:
            cleaned = clean_display_name(raw_name)
            if not cleaned:
                return None
            if is_bye_label(cleaned):
                bye_key = f"bye-{fallback_slot_key}"
                if bye_key not in entrants_by_key:
                    entrants_by_key[bye_key] = CanonicalEntrantInput(
                        key=bye_key,
                        members=[],
                        is_bye=True,
                        raw_label="BYE",
                    )
                return bye_key

            if is_doubles:
                members = split_doubles_label(cleaned)
                if not members:
                    members = [cleaned]
                norm_key = "pair-" + "-".join(
                    slugify(normalize_name(m)) or "x" for m in members
                )
            else:
                members = [cleaned]
                norm_key = "p-" + (slugify(normalize_name(cleaned)) or fallback_slot_key)

            norm_key = norm_key[:150]
            if norm_key not in entrants_by_key:
                entrants_by_key[norm_key] = CanonicalEntrantInput(
                    key=norm_key,
                    members=members,
                    is_bye=False,
                    raw_label=cleaned,
                )
            return norm_key

        def _find_round_header(cb_col: int | None, name_col: int | None, rn: int) -> tuple[str, datetime.date | None]:
            for col in (cb_col, name_col):
                if col is None:
                    continue
                raw_hdr = _cell_raw(grid, 0, col)
                if raw_hdr:
                    lbl, dl = _parse_header_cell(str(raw_hdr), year)
                    if lbl:
                        return lbl, dl
            return f"Round {rn}", None

        # Build side rounds (1 .. num_side_rounds)
        for idx in range(num_side_rounds):
            rn = idx + 1
            l_cb = left_cb_cols_sorted[idx] if idx < len(left_cb_cols_sorted) else None
            r_cb = right_cb_cols_sorted[idx] if idx < len(right_cb_cols_sorted) else None

            hdr_name, hdr_deadline = _find_round_header(
                l_cb, (l_cb + 1 if l_cb is not None else None), rn
            )
            if hdr_name == f"Round {rn}" and r_cb is not None:
                hdr_name, hdr_deadline = _find_round_header(r_cb - 1, r_cb, rn)

            rounds_out.append(
                CanonicalRoundInput(
                    round_number=rn,
                    name=hdr_name,
                    deadline_date=hdr_deadline,
                )
            )

            combined_matches = (
                left_cols_matches.get(l_cb, []) if l_cb is not None else []
            ) + (
                right_cols_matches.get(r_cb, []) if r_cb is not None else []
            )

            for pos, m in enumerate(combined_matches, start=1):
                src_key = f"r{rn}-m{pos}"
                ent_a_key = register_entrant(m["name_a"], f"{src_key}-a")
                ent_b_key = register_entrant(m["name_b"], f"{src_key}-b")

                winner_key = None
                if m["cb_a"] and not m["cb_b"]:
                    winner_key = ent_a_key
                elif m["cb_b"] and not m["cb_a"]:
                    winner_key = ent_b_key

                src_match_a_key = (
                    match_keys_by_round_pos.get((rn - 1, 2 * pos - 1))
                    if rn > 1
                    else None
                )
                src_match_b_key = (
                    match_keys_by_round_pos.get((rn - 1, 2 * pos))
                    if rn > 1
                    else None
                )

                matches_out.append(
                    CanonicalMatchInput(
                        source_key=src_key,
                        round_number=rn,
                        position_in_round=pos,
                        entrant_a_key=ent_a_key,
                        entrant_b_key=ent_b_key,
                        winner_key=winner_key,
                        source_match_a_key=src_match_a_key,
                        source_match_b_key=src_match_b_key,
                        raw_score=m["raw_score"],
                    )
                )
                match_keys_by_round_pos[(rn, pos)] = src_key

        # Build center Finals round
        champion_key: str | None = None
        runner_up_key: str | None = None
        if has_finals and finals_row_a is not None:
            rn = total_rounds
            hdr_name, hdr_deadline = _find_round_header(center_col, center_col, rn)
            if hdr_name == f"Round {rn}":
                hdr_name = "Finals"
            rounds_out.append(
                CanonicalRoundInput(
                    round_number=rn,
                    name=hdr_name,
                    deadline_date=hdr_deadline,
                )
            )
            champ_summary_name, summary_score = self._find_champion_summary(
                grid, center_col
            )
            name_a = _cell_str(grid, finals_row_a, center_col)
            name_b = _cell_str(grid, finals_row_a + 1, center_col)
            cb_a = _as_bool(_cell_raw(grid, finals_row_a, center_col - 1))
            cb_b = _as_bool(_cell_raw(grid, finals_row_a + 1, center_col + 1))

            raw_score = self._extract_score(grid, finals_row_a + 1, center_col, None)
            if not raw_score or _EMPTY_SCORE_LABEL_RE.match(raw_score):
                raw_score = summary_score

            src_key = f"r{rn}-m1"
            ent_a_key = register_entrant(name_a, f"{src_key}-a")
            ent_b_key = register_entrant(name_b, f"{src_key}-b")

            winner_key = None
            if cb_a and not cb_b:
                winner_key = ent_a_key
                runner_up_key = ent_b_key
            elif cb_b and not cb_a:
                winner_key = ent_b_key
                runner_up_key = ent_a_key
            elif champ_summary_name:
                champ_norm = normalize_name(champ_summary_name)
                if ent_a_key and normalize_name(name_a) == champ_norm:
                    winner_key = ent_a_key
                    runner_up_key = ent_b_key
                elif ent_b_key and normalize_name(name_b) == champ_norm:
                    winner_key = ent_b_key
                    runner_up_key = ent_a_key

            champion_key = winner_key

            src_match_a_key = (
                match_keys_by_round_pos.get((rn - 1, 1)) if rn > 1 else None
            )
            src_match_b_key = (
                match_keys_by_round_pos.get((rn - 1, 2)) if rn > 1 else None
            )

            matches_out.append(
                CanonicalMatchInput(
                    source_key=src_key,
                    round_number=rn,
                    position_in_round=1,
                    entrant_a_key=ent_a_key,
                    entrant_b_key=ent_b_key,
                    winner_key=winner_key,
                    source_match_a_key=src_match_a_key,
                    source_match_b_key=src_match_b_key,
                    raw_score=raw_score,
                )
            )
            match_keys_by_round_pos[(rn, 1)] = src_key

        # Infer draw_size from sheet name (e.g. 'Bracket - 64') or Round 1 match count
        draw_size = None
        m_size = _BRACKET_SIZE_RE.search(selected_sheet_name)
        if m_size:
            draw_size = int(m_size.group(1))
        elif matches_out:
            r1_count = sum(1 for m in matches_out if m.round_number == 1)
            if r1_count > 0:
                draw_size = r1_count * 2

        # Optional companion rankings file
        ratings: list[CanonicalRatingInput] = []
        if rankings_source:
            r_sheets = _load_sheets_from_source(rankings_source)
            for r_matrix in r_sheets.values():
                ratings.extend(parse_rankings_grid(r_matrix))

        draw_in = CanonicalDrawInput(
            slug=draw_slug,
            name=draw_name,
            gender_category=gender_category,
            is_doubles=is_doubles,
            draw_format="knockout",
            draw_size=draw_size,
            is_plate=is_plate,
            parent_draw_slug=parent_draw_slug,
            source_key=selected_sheet_name,
            champion_key=champion_key,
            runner_up_key=runner_up_key,
            entrants=list(entrants_by_key.values()),
            rounds=rounds_out,
            matches=matches_out,
        )

        return CanonicalEditionImport(
            competition=CanonicalCompetitionMeta(
                slug=competition_slug,
                name=competition_name,
                competition_type=competition_type,
            ),
            edition=CanonicalEditionMeta(
                year=year,
                status=edition_status,
                is_public=is_public,
                handicap_ruleset_year=year if competition_type == "handicap" else None,
            ),
            ratings=ratings,
            draws=[draw_in],
        )
