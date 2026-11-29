from dataclasses import dataclass, field
from pathlib import Path
import re

import openpyxl

from competitions.models import EditionRating
from competitions.normalization import (
    clean_display_name,
    normalize_name,
    split_doubles_label,
)

_MEN_HEADER_RE = re.compile(r"^men(?:\s+rankings?)?$", re.IGNORECASE)
_WOMEN_HEADER_RE = re.compile(r"^women(?:\s+rankings?)?$", re.IGNORECASE)
_MIXED_HEADER_RE = re.compile(r"^mixed(?:\s+rankings?)?$", re.IGNORECASE)


@dataclass
class ParsedRankingsResult:
    ratings: list[dict] = field(default_factory=list)
    counts: dict[str, int] = field(
        default_factory=lambda: {"men": 0, "women": 0, "mixed": 0}
    )
    warnings: list[str] = field(default_factory=list)


def _classify_header(cell_val: object) -> str | None:
    if cell_val is None:
        return None
    text = clean_display_name(str(cell_val))
    if not text:
        return None
    if _MEN_HEADER_RE.match(text):
        return "men"
    if _WOMEN_HEADER_RE.match(text):
        return "women"
    if _MIXED_HEADER_RE.match(text):
        return "mixed"
    return None


def parse_rankings_xlsx(
    path: str | Path, *, sheet_name: str | None = None
) -> ParsedRankingsResult:
    """
    Deterministically extract Men / Women / Mixed Brookside rankings from Kevin's
    Google Sheets .xlsx exports (supporting both the 2025 'Men / Women / Mixed /
    Instructions' layout and the 2026 'Men Rankings / Women Rankings / Mixed Rankings'
    layout).
    """
    file_path = Path(path)
    wb = openpyxl.load_workbook(file_path, data_only=True)
    try:
        ws = wb[sheet_name] if sheet_name and sheet_name in wb.sheetnames else wb.active

        header_row_idx: int | None = None
        category_cols: dict[str, int] = {}

        for row_idx in range(1, min(10, ws.max_row + 1)):
            found: dict[str, int] = {}
            for col_idx in range(1, ws.max_column + 1):
                cat = _classify_header(ws.cell(row_idx, col_idx).value)
                if cat and cat not in found:
                    found[cat] = col_idx
            if found:
                header_row_idx = row_idx
                category_cols = found
                break

        if header_row_idx is None or not category_cols:
            raise ValueError(
                f"Could not find Men/Women/Mixed header columns in {file_path}."
            )

        result = ParsedRankingsResult()
        seen_keys: set[tuple[str, tuple[str, ...]]] = set()

        for row_idx in range(header_row_idx + 1, ws.max_row + 1):
            for category, name_col in category_cols.items():
                grade_col = name_col + 1
                raw_name = ws.cell(row_idx, name_col).value
                raw_grade = (
                    ws.cell(row_idx, grade_col).value
                    if grade_col <= ws.max_column
                    else None
                )

                cleaned_name = (
                    clean_display_name(str(raw_name))
                    if raw_name is not None
                    else ""
                )
                if not cleaned_name:
                    continue

                grade_str = (
                    clean_display_name(str(raw_grade)).upper()
                    if raw_grade is not None
                    else ""
                )
                if not grade_str:
                    result.warnings.append(
                        f"Row {row_idx} [{category}] {cleaned_name!r} has no grade; skipping."
                    )
                    continue
                if grade_str not in EditionRating.Grade.values:
                    result.warnings.append(
                        f"Row {row_idx} [{category}] {cleaned_name!r} has invalid grade {grade_str!r}; defaulting to TBC."
                    )
                    grade_str = EditionRating.Grade.TBC

                if category == "mixed":
                    members = split_doubles_label(cleaned_name)
                    if len(members) != 2:
                        result.warnings.append(
                            f"Row {row_idx} [mixed] {cleaned_name!r} could not be split into 2 partners; skipping."
                        )
                        continue
                    dedupe_members = tuple(
                        sorted(normalize_name(m) for m in members)
                    )
                else:
                    members = [cleaned_name]
                    dedupe_members = (normalize_name(cleaned_name),)

                dedupe_key = (category, dedupe_members)
                if dedupe_key in seen_keys:
                    result.warnings.append(
                        f"Row {row_idx} [{category}] duplicate entry for {cleaned_name!r}; skipping."
                    )
                    continue
                seen_keys.add(dedupe_key)

                result.ratings.append(
                    {
                        "category": category,
                        "grade": grade_str,
                        "members": members,
                    }
                )
                result.counts[category] += 1

        return result
    finally:
        wb.close()
