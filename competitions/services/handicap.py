from dataclasses import dataclass

from competitions.models import CompetitionEdition, EditionRating, HandicapRuleSet
from competitions.services.brookside_2026_tables import (
    GRADE_RANK,
    GRADE_SCALE,
    TBC_GRADE,
    VALID_GRADES,
)


class HandicapCalculationError(ValueError):
    """Raised when inputs to the Brookside handicap calculator are invalid."""


def normalize_grade(raw_grade: str | None) -> str:
    if raw_grade is None:
        return TBC_GRADE
    cleaned = str(raw_grade).strip().upper().replace(" ", "")
    if not cleaned:
        return TBC_GRADE
    if cleaned not in VALID_GRADES:
        raise HandicapCalculationError(
            f"Invalid grade {raw_grade!r}. Expected one of {', '.join(GRADE_SCALE)} or {TBC_GRADE}."
        )
    return cleaned


def ordered_grade_pair_key(grade_1: str, grade_2: str) -> tuple[str, str, str]:
    """
    Order two concrete (non-TBC) grades from stronger to weaker and return
    (higher_grade, lower_grade, 'HIGHER:LOWER').
    """
    g1 = normalize_grade(grade_1)
    g2 = normalize_grade(grade_2)
    if g1 == TBC_GRADE or g2 == TBC_GRADE:
        raise HandicapCalculationError("Cannot build pair key with TBC grade.")
    if GRADE_RANK[g1] <= GRADE_RANK[g2]:
        return g1, g2, f"{g1}:{g2}"
    return g2, g1, f"{g2}:{g1}"


def combine_doubles_grade(
    grade_1: str | None,
    grade_2: str | None,
    ruleset: HandicapRuleSet,
) -> str:
    """
    Combine two individual player grades via Table 3 (doubles_combined_table_json).
    Order-insensitive. Returns 'TBC' if either player is TBC/unrated.
    """
    g1 = normalize_grade(grade_1)
    g2 = normalize_grade(grade_2)
    if g1 == TBC_GRADE or g2 == TBC_GRADE:
        return TBC_GRADE

    _, _, key = ordered_grade_pair_key(g1, g2)
    table_3 = ruleset.doubles_combined_table_json or {}
    combined = table_3.get(key)
    if not combined:
        raise HandicapCalculationError(
            f"Table 3 ruleset '{ruleset}' is missing combined doubles entry for {key}."
        )
    return normalize_grade(combined)


def _resolve_side_effective_grade(
    *,
    category: str,
    is_doubles: bool,
    grades: list[str],
    ruleset: HandicapRuleSet,
    side_label: str,
) -> tuple[str, dict | None]:
    if not grades:
        return TBC_GRADE, None

    normalized = [normalize_grade(g) for g in grades]

    if category == "mixed":
        # Mixed Doubles Exemption: NEVER run Mixed pairs through Table 3.
        # Use their standalone Mixed EditionRating directly in Table 1.
        if len(normalized) != 1:
            raise HandicapCalculationError(
                f"Mixed doubles ({side_label}) requires exactly 1 standalone Mixed grade "
                "(Table 3 is never applied to Mixed Doubles)."
            )
        return normalized[0], None

    if is_doubles:
        if len(normalized) == 2:
            combined = combine_doubles_grade(normalized[0], normalized[1], ruleset)
            return combined, {
                "input_grades": normalized,
                "combined_grade": combined,
                "used_table_3": True,
            }
        if len(normalized) == 1:
            return normalized[0], {
                "input_grades": normalized,
                "combined_grade": normalized[0],
                "used_table_3": False,
            }
        raise HandicapCalculationError(
            f"Doubles ({side_label}) expects 2 individual grades (or 1 pre-combined grade)."
        )

    if len(normalized) != 1:
        raise HandicapCalculationError(
            f"Singles ({side_label}) requires exactly 1 grade."
        )
    return normalized[0], None


@dataclass(frozen=True)
class HandicapResult:
    status: str  # "ok" | "tbc"
    category: str
    is_doubles: bool
    table_used: str  # "table_1" | "table_2"
    higher_side: str | None  # "a" | "b" | "level" | None
    effective_grade_a: str
    effective_grade_b: str
    higher_grade: str | None
    lower_grade: str | None
    higher_serving: dict[str, int] | None
    lower_serving: dict[str, int] | None
    mixed_uses_women_table: bool = False
    doubles_derivation: dict | None = None
    reason: str | None = None

    def to_dict(self) -> dict:
        return {
            "status": self.status,
            "category": self.category,
            "is_doubles": self.is_doubles,
            "table_used": self.table_used,
            "mixed_uses_women_table": self.mixed_uses_women_table,
            "higher_side": self.higher_side,
            "effective_grade_a": self.effective_grade_a,
            "effective_grade_b": self.effective_grade_b,
            "higher_grade": self.higher_grade,
            "lower_grade": self.lower_grade,
            "higher_serving": self.higher_serving,
            "lower_serving": self.lower_serving,
            "doubles_derivation": self.doubles_derivation,
            "reason": self.reason,
        }


def calculate_handicap(
    *,
    ruleset: HandicapRuleSet,
    category: str,
    is_doubles: bool,
    side_a_grades: list[str],
    side_b_grades: list[str],
) -> HandicapResult:
    """
    Pure-Python deterministic Brookside handicap calculator backed by HandicapRuleSet.

    Rules:
    - Men's Singles, Men's Doubles -> Table 1 (men_mixed_table_json)
    - Women's Singles, Women's Doubles -> Table 2 (women_table_json)
    - Mixed Doubles -> Table 1 by default (2006–2026), or Table 2 (women_table_json)
      when ruleset.mixed_uses_women_table is True (2003–2005 Ladies & Mixed)
    - Men's & Women's Doubles combine individual grades via Table 3 first
    - Mixed Doubles NEVER uses Table 3 at lookup time; uses Mixed pair rating directly
    - Returns status='tbc' cleanly when either side is TBC/unrated
    """
    cat = (category or "").strip().lower()
    if cat not in {"men", "women", "mixed"}:
        raise HandicapCalculationError(
            f"Invalid category {category!r}. Expected 'men', 'women', or 'mixed'."
        )
    if cat == "mixed":
        is_doubles = True

    mixed_uses_women = bool(getattr(ruleset, "mixed_uses_women_table", False))
    use_women_table = cat == "women" or (cat == "mixed" and mixed_uses_women)
    table_used = "table_2" if use_women_table else "table_1"
    points_table = (
        ruleset.women_table_json if use_women_table else ruleset.men_mixed_table_json
    ) or {}

    eff_a, deriv_a = _resolve_side_effective_grade(
        category=cat,
        is_doubles=is_doubles,
        grades=side_a_grades,
        ruleset=ruleset,
        side_label="side_a",
    )
    eff_b, deriv_b = _resolve_side_effective_grade(
        category=cat,
        is_doubles=is_doubles,
        grades=side_b_grades,
        ruleset=ruleset,
        side_label="side_b",
    )

    derivation = None
    if deriv_a is not None or deriv_b is not None:
        derivation = {"side_a": deriv_a, "side_b": deriv_b}

    if eff_a == TBC_GRADE or eff_b == TBC_GRADE:
        return HandicapResult(
            status="tbc",
            category=cat,
            is_doubles=is_doubles,
            table_used=table_used,
            mixed_uses_women_table=mixed_uses_women,
            higher_side=None,
            effective_grade_a=eff_a,
            effective_grade_b=eff_b,
            higher_grade=None,
            lower_grade=None,
            higher_serving=None,
            lower_serving=None,
            doubles_derivation=derivation,
            reason="One or both sides have a TBC / unrated grade.",
        )

    rank_a = GRADE_RANK[eff_a]
    rank_b = GRADE_RANK[eff_b]
    if rank_a < rank_b:
        higher_side = "a"
        higher_grade, lower_grade = eff_a, eff_b
    elif rank_b < rank_a:
        higher_side = "b"
        higher_grade, lower_grade = eff_b, eff_a
    else:
        higher_side = "level"
        higher_grade, lower_grade = eff_a, eff_b

    lookup_key = f"{higher_grade}:{lower_grade}"
    entry = points_table.get(lookup_key)
    if entry is None:
        raise HandicapCalculationError(
            f"Ruleset '{ruleset}' ({table_used}) is missing entry for {lookup_key}."
        )

    higher_serving = {
        "higher": int(entry["higher_serving"]["higher"]),
        "lower": int(entry["higher_serving"]["lower"]),
    }
    lower_serving = {
        "higher": int(entry["lower_serving"]["higher"]),
        "lower": int(entry["lower_serving"]["lower"]),
    }

    return HandicapResult(
        status="ok",
        category=cat,
        is_doubles=is_doubles,
        table_used=table_used,
        mixed_uses_women_table=mixed_uses_women,
        higher_side=higher_side,
        effective_grade_a=eff_a,
        effective_grade_b=eff_b,
        higher_grade=higher_grade,
        lower_grade=lower_grade,
        higher_serving=higher_serving,
        lower_serving=lower_serving,
        doubles_derivation=derivation,
    )


def _lookup_edition_grades_for_side(
    edition: CompetitionEdition,
    category: str,
    is_doubles: bool,
    competitor_ids: list[int],
) -> list[str]:
    cat = (category or "").strip().lower()
    if cat == "mixed":
        if len(competitor_ids) != 2:
            raise HandicapCalculationError(
                "Mixed handicap lookup by competitor IDs requires exactly 2 competitor IDs per side."
            )
        cid_a, cid_b = sorted(competitor_ids)
        rating = EditionRating.objects.filter(
            edition=edition,
            category=EditionRating.Category.MIXED,
            competitor_a_id=cid_a,
            competitor_b_id=cid_b,
        ).first()
        return [rating.grade if rating else TBC_GRADE]

    expected = 2 if is_doubles else 1
    if len(competitor_ids) != expected:
        raise HandicapCalculationError(
            f"{cat.title()} {'doubles' if is_doubles else 'singles'} lookup requires "
            f"{expected} competitor ID(s) per side."
        )

    ratings_by_id = dict(
        EditionRating.objects.filter(
            edition=edition,
            category=cat,
            competitor_id__in=competitor_ids,
        ).values_list("competitor_id", "grade")
    )
    return [ratings_by_id.get(cid, TBC_GRADE) for cid in competitor_ids]


def calculate_handicap_for_competitors(
    *,
    edition: CompetitionEdition,
    category: str,
    is_doubles: bool,
    side_a_competitor_ids: list[int],
    side_b_competitor_ids: list[int],
) -> HandicapResult:
    if edition.handicap_ruleset is None:
        raise HandicapCalculationError(
            f"Edition '{edition}' does not have a handicap_ruleset configured."
        )
    side_a_grades = _lookup_edition_grades_for_side(
        edition, category, is_doubles, side_a_competitor_ids
    )
    side_b_grades = _lookup_edition_grades_for_side(
        edition, category, is_doubles, side_b_competitor_ids
    )
    return calculate_handicap(
        ruleset=edition.handicap_ruleset,
        category=category,
        is_doubles=is_doubles,
        side_a_grades=side_a_grades,
        side_b_grades=side_b_grades,
    )
