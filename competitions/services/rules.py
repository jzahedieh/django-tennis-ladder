from competitions.models import Competition, CompetitionEdition

THIRD_SET_HANDICAP_WIN_BY_TWO = "handicap_win_by_two"
THIRD_SET_FULL_TB7 = "full_set_tb7"
THIRD_SET_MATCH_TB10 = "match_tb10"
THIRD_SET_MATCH_TB10_OPTIONAL = "match_tb10_optional"

VALID_THIRD_SET_FORMATS = (
    THIRD_SET_FULL_TB7,
    THIRD_SET_MATCH_TB10,
    THIRD_SET_MATCH_TB10_OPTIONAL,
)
VALID_LATE_ROUND_FROM = ("qf", "sf", "final")

DEUCE_ADVANTAGE = "advantage"
DEUCE_SUDDEN_DEATH = "sudden_death"
VALID_DEUCE_RULES = (DEUCE_ADVANTAGE, DEUCE_SUDDEN_DEATH)

_LATE_ROUND_THRESHOLDS = {"final": 0, "sf": 1, "qf": 2}


def edition_uses_handicap(edition: CompetitionEdition) -> bool:
    """Return True for Brookside/handicap editions using handicap ratings and win-by-2 deciders."""
    return bool(
        edition.handicap_ruleset_id is not None
        or edition.competition.competition_type == Competition.CompetitionType.HANDICAP
    )


def normalize_rules_config(raw: dict | None) -> dict:
    """Validate and normalize a non-handicap edition's rules_config payload."""
    data = raw if isinstance(raw, dict) else {}

    raw_third = str(data.get("third_set_format") or THIRD_SET_FULL_TB7).strip()
    if raw_third not in VALID_THIRD_SET_FORMATS:
        raise ValueError(
            f"Invalid third_set_format {raw_third!r}. Expected one of {', '.join(VALID_THIRD_SET_FORMATS)}."
        )

    raw_late = data.get("late_round_from")
    if raw_late is None or str(raw_late).strip() == "":
        late_round_from = None
    else:
        late_round_from = str(raw_late).strip().lower()
        if late_round_from not in VALID_LATE_ROUND_FROM:
            raise ValueError(
                f"Invalid late_round_from {raw_late!r}. Expected null or one of {', '.join(VALID_LATE_ROUND_FROM)}."
            )

    raw_deuce = str(data.get("deuce_rule") or DEUCE_ADVANTAGE).strip().lower()
    if raw_deuce not in VALID_DEUCE_RULES:
        raise ValueError(
            f"Invalid deuce_rule {raw_deuce!r}. Expected one of {', '.join(VALID_DEUCE_RULES)}."
        )

    default_surface = str(data.get("default_surface") or "").strip()[:300]
    balls_policy = str(data.get("balls_policy") or "").strip()[:300]
    match_guidance = str(data.get("match_guidance") or "").strip()[:4000]

    return {
        "third_set_format": raw_third,
        "late_round_from": late_round_from,
        "deuce_rule": raw_deuce,
        "default_surface": default_surface,
        "balls_policy": balls_policy,
        "match_guidance": match_guidance,
    }


def get_effective_edition_rules(edition: CompetitionEdition) -> dict:
    """Return normalized rules_config for an edition (falling back to safe defaults)."""
    return normalize_rules_config(edition.rules_config or {})


def serialize_edition_rules_config(edition: CompetitionEdition) -> dict | None:
    """Return rules_config dict for non-handicap editions when populated, else None."""
    if edition_uses_handicap(edition) or not edition.rules_config:
        return None
    return normalize_rules_config(edition.rules_config)


def is_round_at_or_after_threshold(
    round_obj,
    draw,
    late_round_from: str | None,
    *,
    total_rounds: int | None = None,
) -> bool:
    """Return True if `round_obj` is at or after the `late_round_from` stage (qf/sf/final)."""
    if not late_round_from or late_round_from not in _LATE_ROUND_THRESHOLDS:
        return False
    if round_obj is None:
        return False

    name = (getattr(round_obj, "name", "") or "").strip().lower()
    depth: int | None = None
    if "quarter" in name or name == "qf":
        depth = 2
    elif "semi" in name or name == "sf":
        depth = 1
    elif "final" in name:
        depth = 0
    else:
        eff_total = total_rounds
        if not eff_total and draw is not None:
            draw_size = getattr(draw, "draw_size", None)
            if draw_size and draw_size >= 2:
                eff_total = draw_size.bit_length() - 1
        rn = getattr(round_obj, "round_number", None)
        if eff_total and rn:
            depth = eff_total - rn

    if depth is None:
        return False
    return depth <= _LATE_ROUND_THRESHOLDS[late_round_from]


def resolve_match_third_set_format(
    match_obj,
    *,
    total_rounds: int | None = None,
) -> str:
    """
    Resolve the effective 3rd-set scoring rule for a single match:
    - Handicap editions always return `handicap_win_by_two`.
    - Non-handicap editions follow `edition.rules_config.third_set_format`,
      switching back to `full_set_tb7` when `late_round_from` applies.
    """
    draw = match_obj.draw
    edition = draw.edition
    if edition_uses_handicap(edition):
        return THIRD_SET_HANDICAP_WIN_BY_TWO

    rules = get_effective_edition_rules(edition)
    base = rules["third_set_format"]
    late_from = rules["late_round_from"]
    if (
        base != THIRD_SET_FULL_TB7
        and late_from
        and is_round_at_or_after_threshold(
            match_obj.round,
            draw,
            late_from,
            total_rounds=total_rounds,
        )
    ):
        return THIRD_SET_FULL_TB7
    return base
