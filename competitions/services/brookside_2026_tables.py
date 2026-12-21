"""
Exact verified 2026 Brookside Handicap tables extracted from Highgate CLTC's
official 2026 PDFs:
  - Table 1: 8. Formula Men & Mixed (Men's Singles/Doubles & Mixed Doubles)
  - Table 2: 7.Formula Women.pdf (Ladies Singles & Doubles)
  - Table 3: 9.Doubles Rating Sheet.pdf (Individual -> Combined Doubles Rating;
             NEVER used for Mixed Doubles)

Grades run A* (strongest) through M (weakest), skipping I (13 grades, 91 ordered
pairs where higher <= lower).
"""

GRADE_SCALE: tuple[str, ...] = (
    "A*",
    "A",
    "B",
    "C",
    "D",
    "E",
    "F",
    "G",
    "H",
    "J",
    "K",
    "L",
    "M",
)
GRADE_RANK: dict[str, int] = {g: idx for idx, g in enumerate(GRADE_SCALE)}
TBC_GRADE = "TBC"
VALID_GRADES: frozenset[str] = frozenset(GRADE_SCALE) | {TBC_GRADE}


def _points_entry(hs_h: int, hs_l: int, ls_h: int, ls_l: int) -> dict:
    return {
        "higher_serving": {"higher": hs_h, "lower": hs_l},
        "lower_serving": {"higher": ls_h, "lower": ls_l},
    }


_HANDICAP_PROGRESSION: tuple[tuple[int, int, int, int], ...] = (
    (0, 0, 0, 0),
    (0, 15, 0, 0),
    (0, 15, 0, 15),
    (-15, 15, 0, 15),
    (-15, 15, -15, 15),
    (-15, 30, -15, 15),
    (-15, 30, -15, 30),
    (-30, 30, -15, 30),
    (-30, 30, -30, 30),
    (-40, 30, -30, 30),
)
_HANDICAP_NEXT_STEP: dict[tuple[int, int, int, int], tuple[int, int, int, int]] = {
    _HANDICAP_PROGRESSION[i]: _HANDICAP_PROGRESSION[
        min(i + 1, len(_HANDICAP_PROGRESSION) - 1)
    ]
    for i in range(len(_HANDICAP_PROGRESSION))
}


def _build_table_1_2026() -> dict[str, dict]:
    """
    Table 1: Men's (singles & doubles) & Mixed Player Rating to Points Table.
    Stored explicitly as all 91 pairwise keys 'HIGHER:LOWER' so future years
    can adjust individual pairs without changing lookup logic.
    Non-A* grades (A..M) remain capped at (-30, 30, -30, 30); A* steps one
    point further from A vs X up to (-40, 30, -30, 30).
    """
    diff_to_scores: dict[int, tuple[int, int, int, int]] = {
        0: (0, 0, 0, 0),
        1: (0, 15, 0, 0),
        2: (0, 15, 0, 15),
        3: (-15, 15, 0, 15),
        4: (-15, 15, -15, 15),
        5: (-15, 30, -15, 15),
        6: (-15, 30, -15, 30),
        7: (-30, 30, -15, 30),
    }
    base_grades = GRADE_SCALE[1:]  # A..M
    table: dict[str, dict] = {"A*:A*": _points_entry(0, 0, 0, 0)}
    for lower in base_grades:
        diff_from_a = GRADE_RANK[lower] - GRADE_RANK["A"]
        a_scores = diff_to_scores.get(diff_from_a, (-30, 30, -30, 30))
        table[f"A*:{lower}"] = _points_entry(*_HANDICAP_NEXT_STEP[a_scores])
    for i, higher in enumerate(base_grades):
        for j in range(i, len(base_grades)):
            lower = base_grades[j]
            diff = j - i
            scores = diff_to_scores.get(diff, (-30, 30, -30, 30))
            table[f"{higher}:{lower}"] = _points_entry(*scores)
    return table


_RAW_TABLE_2_2026: dict[str, dict[str, tuple[int, int, int, int]]] = {
    "A*": {
        "A*": (0, 0, 0, 0),
        "A": (0, 15, 0, 0),
        "B": (0, 15, 0, 15),
        "C": (-15, 15, 0, 15),
        "D": (-15, 15, -15, 15),
        "E": (-15, 30, -15, 15),
        "F": (-15, 30, -15, 15),
        "G": (-15, 30, -15, 30),
        "H": (-30, 30, -15, 30),
        "J": (-30, 30, -15, 30),
        "K": (-30, 30, -15, 30),
        "L": (-30, 30, -30, 30),
        "M": (-40, 30, -30, 30),
    },
    "A": {
        "A": (0, 0, 0, 0),
        "B": (0, 15, 0, 0),
        "C": (0, 15, 0, 15),
        "D": (-15, 15, 0, 15),
        "E": (-15, 15, -15, 15),
        "F": (-15, 15, -15, 15),
        "G": (-15, 30, -15, 15),
        "H": (-15, 30, -15, 30),
        "J": (-15, 30, -15, 30),
        "K": (-15, 30, -15, 30),
        "L": (-30, 30, -15, 30),
        "M": (-30, 30, -30, 30),
    },
    "B": {
        "B": (0, 0, 0, 0),
        "C": (0, 15, 0, 0),
        "D": (0, 15, 0, 15),
        "E": (-15, 15, 0, 15),
        "F": (-15, 15, -15, 15),
        "G": (-15, 15, -15, 15),
        "H": (-15, 30, -15, 15),
        "J": (-15, 30, -15, 15),
        "K": (-15, 30, -15, 30),
        "L": (-15, 30, -15, 30),
        "M": (-30, 30, -15, 30),
    },
    "C": {
        "C": (0, 0, 0, 0),
        "D": (0, 15, 0, 0),
        "E": (0, 15, 0, 15),
        "F": (-15, 15, 0, 15),
        "G": (-15, 15, -15, 15),
        "H": (-15, 15, -15, 15),
        "J": (-15, 30, -15, 15),
        "K": (-15, 30, -15, 15),
        "L": (-15, 30, -15, 30),
        "M": (-30, 30, -15, 30),
    },
    "D": {
        "D": (0, 0, 0, 0),
        "E": (0, 15, 0, 0),
        "F": (0, 15, 0, 15),
        "G": (-15, 15, 0, 15),
        "H": (-15, 15, -15, 15),
        "J": (-15, 15, -15, 15),
        "K": (-15, 15, -15, 15),
        "L": (-15, 30, -15, 15),
        "M": (-30, 30, -15, 30),
    },
    "E": {
        "E": (0, 0, 0, 0),
        "F": (0, 15, 0, 0),
        "G": (0, 15, 0, 15),
        "H": (-15, 15, 0, 15),
        "J": (-15, 15, -15, 15),
        "K": (-15, 15, -15, 15),
        "L": (-15, 30, -15, 15),
        "M": (-15, 30, -15, 30),
    },
    "F": {
        "F": (0, 0, 0, 0),
        "G": (0, 15, 0, 0),
        "H": (0, 15, 0, 15),
        "J": (-15, 15, 0, 15),
        "K": (-15, 15, -15, 15),
        "L": (-15, 15, -15, 15),
        "M": (-15, 30, -15, 15),
    },
    "G": {
        "G": (0, 0, 0, 0),
        "H": (0, 15, 0, 0),
        "J": (0, 15, 0, 15),
        "K": (-15, 15, 0, 15),
        "L": (-15, 15, -15, 15),
        "M": (-15, 30, -15, 15),
    },
    "H": {
        "H": (0, 0, 0, 0),
        "J": (0, 15, 0, 0),
        "K": (0, 15, 0, 15),
        "L": (-15, 15, 0, 15),
        "M": (-15, 15, -15, 15),
    },
    "J": {
        "J": (0, 0, 0, 0),
        "K": (0, 15, 0, 0),
        "L": (0, 15, 0, 15),
        "M": (-15, 15, 0, 15),
    },
    "K": {
        "K": (0, 0, 0, 0),
        "L": (0, 15, 0, 0),
        "M": (0, 15, 0, 15),
    },
    "L": {
        "L": (0, 0, 0, 0),
        "M": (0, 15, 0, 0),
    },
    "M": {
        "M": (0, 0, 0, 0),
    },
}


def _build_table_2_2026() -> dict[str, dict]:
    table: dict[str, dict] = {}
    for higher, row in _RAW_TABLE_2_2026.items():
        for lower, scores in row.items():
            table[f"{higher}:{lower}"] = _points_entry(*scores)
    return table


_RAW_TABLE_3_2026: dict[str, dict[str, str]] = {
    "A*": {
        "A*": "A*", "A": "A*", "B": "A*", "C": "A", "D": "A", "E": "B",
        "F": "B", "G": "C", "H": "C", "J": "D", "K": "D", "L": "E", "M": "E",
    },
    "A": {
        "A": "A", "B": "A", "C": "B", "D": "B", "E": "C", "F": "C",
        "G": "D", "H": "D", "J": "E", "K": "E", "L": "F", "M": "F",
    },
    "B": {
        "B": "A", "C": "B", "D": "B", "E": "C", "F": "C",
        "G": "D", "H": "D", "J": "E", "K": "E", "L": "F", "M": "F",
    },
    "C": {
        "C": "C", "D": "C", "E": "D", "F": "D",
        "G": "E", "H": "E", "J": "F", "K": "F", "L": "G", "M": "G",
    },
    "D": {
        "D": "C", "E": "D", "F": "D",
        "G": "E", "H": "E", "J": "F", "K": "F", "L": "G", "M": "G",
    },
    "E": {
        "E": "E", "F": "E",
        "G": "F", "H": "F", "J": "G", "K": "G", "L": "H", "M": "H",
    },
    "F": {
        "F": "E",
        "G": "F", "H": "F", "J": "G", "K": "H", "L": "H", "M": "J",
    },
    "G": {
        "G": "G", "H": "G", "J": "H", "K": "H", "L": "J", "M": "J",
    },
    "H": {
        "H": "H", "J": "H", "K": "J", "L": "K", "M": "K",
    },
    "J": {
        "J": "J", "K": "K", "L": "L", "M": "L",
    },
    "K": {
        "K": "K", "L": "L", "M": "L",
    },
    "L": {
        "L": "M", "M": "M",
    },
    "M": {
        "M": "M",
    },
}


def _build_table_3_2026() -> dict[str, str]:
    table: dict[str, str] = {}
    for higher, row in _RAW_TABLE_3_2026.items():
        for lower, combined in row.items():
            table[f"{higher}:{lower}"] = combined
    return table


BROOKSIDE_2026_NAME = "Brookside Handicap"
BROOKSIDE_2026_YEAR = 2026
BROOKSIDE_2026_NOTES = (
    "Official Highgate CLTC 2026 Brookside Handicap tables: Table 1 (Men's & Mixed), "
    "Table 2 (Women's), and Table 3 (Men's/Women's Doubles combined rating — never "
    "applied to Mixed Doubles)."
)


def get_brookside_2026_tables() -> dict:
    return {
        "name": BROOKSIDE_2026_NAME,
        "year": BROOKSIDE_2026_YEAR,
        "men_mixed_table_json": _build_table_1_2026(),
        "women_table_json": _build_table_2_2026(),
        "doubles_combined_table_json": _build_table_3_2026(),
        "mixed_uses_women_table": False,
        "notes": BROOKSIDE_2026_NOTES,
    }
