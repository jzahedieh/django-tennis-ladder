from dataclasses import dataclass, field
import re
from typing import Literal

from competitions.models import TournamentMatch

_PREFIX_RE = re.compile(r"^\s*score\s*:?\s*", re.IGNORECASE)
_WALKOVER_RE = re.compile(r"\b(?:walk\s*over|w\s*/\s*o|wo)\b", re.IGNORECASE)
_RETIRED_RE = re.compile(
    r"\b(?:retired|ret\.?|rt\.?|conceded|concede|withdrawn|withdraw|injured(?:\s+during\s+(?:the\s+)?play)?)\b",
    re.IGNORECASE,
)
_EMPTY_PARENS_RE = re.compile(r"\(\s*[.,;:-]*\s*\)")
_TWO_NUM_TB_AFTER_76_RE = re.compile(
    r"\b((?:7\s*[-:/]\s*6)|(?:6\s*[-:/]\s*7))\s*\(\s*(\d{1,2})\s*[-:/]\s*(\d{1,2})\s*\)"
)
_SINGLE_NUM_TB_SPACE_RE = re.compile(
    r"\b(\d{1,2}\s*[-:/]\s*\d{1,2})\s+\(\s*(\d{1,2})\s*\)"
)
_COMMA_GAME_TYPO_RE = re.compile(
    r"(?:^|(?<=[\s,;/]))(\d{1,2}),(\d{1,2})(?=$|[\s;/])"
)
_SPACE_PAIRS_RE = re.compile(r"^[0-7](?:\s+[0-7]){3}(?:\s+[0-7]\s+[0-7])?$")
_DEFAULT_RE = re.compile(r"\b(?:default|def\.?)\b", re.IGNORECASE)
_BYE_RE = re.compile(r"^\s*bye\s*$", re.IGNORECASE)

# Matches a single set score with -, :, or / as game separator, optional tiebreak e.g. 7-6(4)
# Also allows optional outer brackets [10-7] or parens (10-6) around match tiebreaks.
_SET_HYPHEN_OR_COLON_RE = re.compile(
    r"^[\[(]?(\d{1,2})\s*[-:]\s*(\d{1,2})(?:\s*\((\d{1,2})\))?[\])]?$"
)
_SET_SLASH_RE = re.compile(
    r"^[\[(]?(\d{1,2})\s*/\s*(\d{1,2})(?:\s*\((\d{1,2})\))?[\])]?$"
)


@dataclass
class ParsedScore:
    outcome_type: str
    sets: list[dict] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)


def _extract_set_tokens(cleaned: str) -> list[str]:
    """
    Tokenize a score string into individual set tokens while cleanly
    disambiguating:
      - '6-0/6-1' or '6-4 /7-6' (slash separates sets because '-' or ':' is present)
      - '6/3 6/1' (slash separates games within a set because no '-' or ':' is present)
      - '3-6;7-5;2-0' (semicolon separates sets)
      - '6:2, 7:5' (colon separates games, comma/space separates sets)
    """
    text = cleaned.strip()
    if not text:
        return []

    has_dash_or_colon_pair = bool(re.search(r"\d\s*[-:]\s*\d", text))
    if has_dash_or_colon_pair:
        # '/', ',', ';', and whitespace separate sets
        # First normalize spaces around '-' and ':' inside scores? Keep carefully:
        # e.g. '6-4 /7-6' -> split on '/', ',', ';', whitespace
        raw_parts = re.split(r"[/,;\s]+", text)
    else:
        # No '-' or ':' game pairs -> '/' is the game separator (e.g. '6/3 6/1')
        raw_parts = re.split(r"[,;\s]+", text)

    return [p.strip() for p in raw_parts if p.strip()]


def parse_tennis_score(
    raw_score: str | None,
    winner_side: Literal["a", "b"] | None = None,
    explicit_outcome_type: str | None = None,
    is_bye_match: bool = False,
) -> ParsedScore:
    """
    Parse real-world club tennis scores into normalized sets_json (always from
    entrant_a's perspective) plus outcome_type and non-fatal warnings.

    Handles:
    - Optional 'Score:' or 'Score ' prefix
    - Separators '/', ',', ';', whitespace, ' /'
    - Game separators '-', ':', and '/' (e.g. '6/3 6/1')
    - Brookside win-by-2 third-set deciders (2-0, 3-1, 4-2, 5-7, 9-7, 0-2)
    - Tiebreak notation (7-6(4))
    - Walkover / WO / W/O, Retired / Ret / Rt / 6-2/ret, Default, Bye
    - Perspective normalization to entrant_a when winner_side == 'b' and score is winner-first
    """
    warnings: list[str] = []
    if is_bye_match:
        return ParsedScore(
            outcome_type=TournamentMatch.OutcomeType.BYE,
            sets=[],
            warnings=[],
        )

    text = (raw_score or "").strip()
    stripped = _PREFIX_RE.sub("", text).strip()

    if not stripped:
        if explicit_outcome_type:
            return ParsedScore(outcome_type=explicit_outcome_type, sets=[], warnings=[])
        if winner_side is not None:
            warnings.append("Match has a winner recorded but no score string.")
            return ParsedScore(
                outcome_type=TournamentMatch.OutcomeType.COMPLETED,
                sets=[],
                warnings=warnings,
            )
        return ParsedScore(
            outcome_type=TournamentMatch.OutcomeType.UNPLAYED,
            sets=[],
            warnings=[],
        )

    if _BYE_RE.match(stripped):
        return ParsedScore(
            outcome_type=TournamentMatch.OutcomeType.BYE,
            sets=[],
            warnings=[],
        )

    if _WALKOVER_RE.search(stripped):
        return ParsedScore(
            outcome_type=TournamentMatch.OutcomeType.WALKOVER,
            sets=[],
            warnings=[],
        )

    if _DEFAULT_RE.search(stripped):
        return ParsedScore(
            outcome_type=TournamentMatch.OutcomeType.DEFAULT,
            sets=[],
            warnings=[],
        )

    is_retired = bool(_RETIRED_RE.search(stripped))
    has_withdrawn_only = bool(re.search(r"\bwithdr[ae]wn?\b", stripped, re.IGNORECASE)) and not bool(
        re.search(r"\b(?:retired|ret\.?|rt\.?|conced|injured)\b", stripped, re.IGNORECASE)
    )
    score_body = _RETIRED_RE.sub("", stripped)
    score_body = _EMPTY_PARENS_RE.sub("", score_body).strip(" /,;:-")
    # Attach 7-6 (7-5) -> 7-6(5) and 7-6 (5) -> 7-6(5)
    score_body = _TWO_NUM_TB_AFTER_76_RE.sub(
        lambda m: f"{m.group(1)}({min(int(m.group(2)), int(m.group(3)))})",
        score_body,
    )
    score_body = _SINGLE_NUM_TB_SPACE_RE.sub(r"\1(\2)", score_body)
    score_body = _COMMA_GAME_TYPO_RE.sub(r"\1-\2", score_body)
    if _SPACE_PAIRS_RE.match(score_body):
        digits = score_body.split()
        score_body = " ".join(
            f"{digits[i]}-{digits[i + 1]}" for i in range(0, len(digits), 2)
        )

    tokens = [tok for tok in _extract_set_tokens(score_body) if tok not in {"-", ".", ","}]
    sets: list[dict] = []
    unparsed_tokens: list[str] = []

    for tok in tokens:
        m = _SET_HYPHEN_OR_COLON_RE.match(tok) or _SET_SLASH_RE.match(tok)
        if m:
            a_games = int(m.group(1))
            b_games = int(m.group(2))
            tb = int(m.group(3)) if m.group(3) is not None else None
            sets.append({"a": a_games, "b": b_games, "tb": tb})
        else:
            unparsed_tokens.append(tok)

    if unparsed_tokens:
        warnings.append(
            f"Could not parse score token(s) {unparsed_tokens!r} in raw score {raw_score!r}."
        )

    if is_retired:
        if has_withdrawn_only and not sets:
            outcome = explicit_outcome_type or TournamentMatch.OutcomeType.WALKOVER
        else:
            outcome = explicit_outcome_type or TournamentMatch.OutcomeType.RETIRED
    elif sets:
        outcome = explicit_outcome_type or TournamentMatch.OutcomeType.COMPLETED
    elif explicit_outcome_type:
        outcome = explicit_outcome_type
    elif winner_side is not None:
        outcome = TournamentMatch.OutcomeType.COMPLETED
        warnings.append(f"Unparseable score string {raw_score!r} for decided match.")
    else:
        outcome = TournamentMatch.OutcomeType.UNPLAYED

    # Normalize perspective to entrant_a when unambiguous
    if sets and outcome == TournamentMatch.OutcomeType.COMPLETED:
        a_sets_won = sum(1 for s in sets if s["a"] > s["b"])
        b_sets_won = sum(1 for s in sets if s["b"] > s["a"])

        if winner_side == "b":
            if a_sets_won > b_sets_won:
                # Score was written winner-first (from entrant_b's perspective);
                # flip to entrant_a's perspective.
                sets = [{"a": s["b"], "b": s["a"], "tb": s["tb"]} for s in sets]
            elif a_sets_won == b_sets_won:
                warnings.append(
                    f"Ambiguous score {raw_score!r}: tied set count ({a_sets_won}-{b_sets_won}) "
                    "for winner entrant_b."
                )
        elif winner_side == "a":
            if b_sets_won > a_sets_won:
                warnings.append(
                    f"Score {raw_score!r} suggests entrant_b won ({b_sets_won}-{a_sets_won} sets), "
                    "contradicting explicit winner entrant_a."
                )
            elif a_sets_won == b_sets_won:
                warnings.append(
                    f"Ambiguous score {raw_score!r}: tied set count ({a_sets_won}-{b_sets_won}) "
                    "for winner entrant_a."
                )
        else:
            warnings.append(
                f"Score {raw_score!r} parsed without an explicit winner; perspective assumed entrant_a."
            )

    return ParsedScore(outcome_type=outcome, sets=sets, warnings=warnings)
