"""
Historical Brookside Handicap rulesets extracted verbatim from Highgate CLTC's
2003, 2004, and 2005 Brookside Handicap spreadsheets:
  - 2003: Table 3 (Men's), Table 4 (Ladies & Mixed), Table 2 (Doubles, with F:M = E)
  - 2004–2005: Table 3 (Men's), Table 4 (Ladies & Mixed), Table 2 (Doubles, F:M = J)

Unlike the 2006–2026 ruleset, Mixed Doubles in 2003–2005 used Table 4 (Ladies &
Mixed) rather than Table 1 (Men's), with gentler penalties on wide grade gaps.
"""

from copy import deepcopy

from competitions.services.brookside_2026_tables import (
    _build_table_1_2026,
    _build_table_2_2026,
    _build_table_3_2026,
    _points_entry,
)

BROOKSIDE_2003_NAME = "Brookside Handicap"
BROOKSIDE_2003_YEAR = 2003
BROOKSIDE_2004_NAME = "Brookside Handicap"
BROOKSIDE_2004_YEAR = 2004

# Exact cells where 2003–2005 Table 4 (Ladies & Mixed) differs from 2026 Table 2.
_TABLE_4_HISTORIC_OVERRIDES: dict[str, tuple[int, int, int, int]] = {
    "A*:L": (-30, 30, -15, 30),
    "A*:M": (-30, 30, -15, 30),
    "A:L": (-15, 30, -15, 30),
    "A:M": (-15, 30, -15, 30),
    "B:M": (-15, 30, -15, 30),
    "C:J": (-15, 15, -15, 15),
    "C:M": (-15, 30, -15, 30),
    "D:M": (-15, 30, -15, 30),
    "E:L": (-15, 15, -15, 15),
    "E:M": (-15, 30, -15, 15),
    "F:M": (-15, 15, -15, 15),
    "G:M": (-15, 15, -15, 15),
}


def _build_ladies_mixed_table_2003_2005() -> dict[str, dict]:
    table = deepcopy(_build_table_2_2026())
    for key, scores in _TABLE_4_HISTORIC_OVERRIDES.items():
        table[key] = _points_entry(*scores)
    return table


def get_brookside_2003_tables() -> dict:
    doubles_table = deepcopy(_build_table_3_2026())
    doubles_table["F:M"] = "E"
    return {
        "name": BROOKSIDE_2003_NAME,
        "year": BROOKSIDE_2003_YEAR,
        "men_mixed_table_json": _build_table_1_2026(),
        "women_table_json": _build_ladies_mixed_table_2003_2005(),
        "doubles_combined_table_json": doubles_table,
        "mixed_uses_women_table": True,
        "notes": (
            "Official Highgate CLTC 2003 Brookside Handicap tables: Table 3 (Men's), "
            "Table 4 (Ladies & Mixed), and Table 2 (Doubles Combined, preserving F:M → E)."
        ),
    }


def get_brookside_2004_tables() -> dict:
    return {
        "name": BROOKSIDE_2004_NAME,
        "year": BROOKSIDE_2004_YEAR,
        "men_mixed_table_json": _build_table_1_2026(),
        "women_table_json": _build_ladies_mixed_table_2003_2005(),
        "doubles_combined_table_json": _build_table_3_2026(),
        "mixed_uses_women_table": True,
        "notes": (
            "Official Highgate CLTC 2004–2005 Brookside Handicap tables: Table 3 (Men's), "
            "Table 4 (Ladies & Mixed), and Table 2 (Doubles Combined)."
        ),
    }


def get_built_in_brookside_tables(year: int) -> dict | None:
    if year == BROOKSIDE_2003_YEAR:
        return get_brookside_2003_tables()
    if year == BROOKSIDE_2004_YEAR:
        return get_brookside_2004_tables()
    return None
