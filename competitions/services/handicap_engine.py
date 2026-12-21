from collections import defaultdict
from dataclasses import dataclass
import datetime
import math

from django.db.models import Q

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
from competitions.normalization import normalize_name
from competitions.privacy import (
    format_competitor_name,
    format_entrant_label,
    format_member_name,
)
from competitions.services.brookside_2026_tables import (
    GRADE_RANK,
    GRADE_SCALE,
    TBC_GRADE,
    get_brookside_2026_tables,
)
from competitions.services.handicap import combine_doubles_grade, ordered_grade_pair_key
from competitions.services.rules import edition_uses_handicap
from ladder.models import League, Result, Season

MIN_RECENT_LADDER_MATCHES = 3

_FINISH_PRIORITY = {
    "main_champion": 4,
    "main_runner_up": 3,
    "main_sf": 2,
    "plate_champion": 1,
    "plate_runner_up": 0,
    "champion": 4,
    "runner_up": 3,
    "sf": 2,
}


_A_RANK = GRADE_RANK["A"]


def normalize_historical_grade(raw_grade: str | None) -> str:
    """Normalize Brookside grades to A*..M (mapping legacy A+ -> A) or TBC."""
    if not raw_grade:
        return TBC_GRADE
    cleaned = str(raw_grade).strip().upper().replace(" ", "")
    if cleaned == "A+":
        return "A"
    if cleaned in GRADE_RANK:
        return cleaned
    return TBC_GRADE


def grade_to_model_index(grade: str) -> float:
    """Convert grade to calibrated model index where A*=-1.0, A=0.0, ..., M=11.0."""
    return float(GRADE_RANK[grade] - _A_RANK)


def index_to_grade(idx: float, *, allow_a_star: bool = False) -> str:
    """
    Round continuous model index (A=0..M=11, A*=-1) half-up and map to GRADE_SCALE.
    Caps at 'A' unless allow_a_star=True so baselines/nudges never auto-award A*.
    """
    rounded = math.floor(idx + 0.5)
    rank = rounded + _A_RANK
    min_rank = 0 if allow_a_star else _A_RANK
    clamped = max(min_rank, min(len(GRADE_SCALE) - 1, rank))
    return GRADE_SCALE[clamped]


def is_tbc_competitor(comp: Competitor | None) -> bool:
    if comp is None:
        return False
    return normalize_name(comp.full_display_name) == "tbc"


def suggest_doubles_grade(
    grade_1: str | None,
    grade_2: str | None,
    ruleset: HandicapRuleSet | None = None,
) -> str:
    """Deterministic Table 3 lookup for Men's & Women's Doubles (never used for Mixed)."""
    g1 = normalize_historical_grade(grade_1)
    g2 = normalize_historical_grade(grade_2)
    if g1 == TBC_GRADE or g2 == TBC_GRADE:
        return TBC_GRADE

    if ruleset is not None and ruleset.doubles_combined_table_json:
        return combine_doubles_grade(g1, g2, ruleset)

    table_3 = get_brookside_2026_tables()["doubles_combined_table_json"]
    _, _, key = ordered_grade_pair_key(g1, g2)
    return normalize_historical_grade(table_3.get(key, TBC_GRADE))


def compute_individual_baseline(
    category: str,
    team_tier: int | None,
    ladder_div: int | None,
) -> tuple[float | None, str]:
    """
    Transparent baseline index from Club Team (1..6) and Singles Ladder division.
    - Men:   0.50 * team + 0.75 * ladder_div - 0.5 (primary signal: Ladder div)
    - Women: 1.50 * team + 0.25 * ladder_div - 2.0 (primary signal: Ladies Team)
    Includes calibrated single-signal fallbacks when only one signal is available.
    """
    has_team = team_tier is not None and 1 <= int(team_tier) <= 6
    has_ladder = ladder_div is not None and int(ladder_div) >= 1
    team = float(team_tier) if has_team else None
    div = float(ladder_div) if has_ladder else None

    if category == "men":
        if team is not None and div is not None:
            idx = 0.50 * team + 0.75 * div - 0.5
            return idx, f"0.50×T{int(team)} + 0.75×Div{int(div)} - 0.5 = {idx:.2f}"
        if div is not None:
            idx = 0.85 * div - 0.75
            return idx, f"0.85×Div{int(div)} - 0.75 = {idx:.2f} (ladder only)"
        if team is not None:
            idx = 2.00 * team - 1.25
            return idx, f"2.00×T{int(team)} - 1.25 = {idx:.2f} (team only)"
        return None, "No Club Team or Singles Ladder data"

    if category == "women":
        if team is not None and div is not None:
            idx = 1.50 * team + 0.25 * div - 2.0
            return idx, f"1.50×T{int(team)} + 0.25×Div{int(div)} - 2.0 = {idx:.2f}"
        if team is not None:
            idx = 1.60 * team - 1.0
            return idx, f"1.60×T{int(team)} - 1.0 = {idx:.2f} (team only)"
        if div is not None:
            idx = 0.65 * (div - 6.0)
            return idx, f"0.65×(Div{int(div)} - 6) = {idx:.2f} (ladder only)"
        return None, "No Club Team or Singles Ladder data"

    return None, "Unsupported individual category"


@dataclass(frozen=True)
class RatingSuggestion:
    suggested_grade: str
    suggested_index: float | None
    confidence: str  # "high" | "medium" | "low"
    is_new_player: bool
    woman_a_override_indicator: bool
    formula_summary: str
    adjustment_hints: tuple[str, ...] = ()

    def to_dict(self) -> dict:
        return {
            "suggested_grade": self.suggested_grade,
            "suggested_index": (
                round(self.suggested_index, 2)
                if self.suggested_index is not None
                else None
            ),
            "confidence": self.confidence,
            "is_new_player": self.is_new_player,
            "woman_a_override_indicator": self.woman_a_override_indicator,
            "formula_summary": self.formula_summary,
            "adjustment_hints": list(self.adjustment_hints),
        }


def suggest_individual_rating(
    *,
    category: str,
    team_tier: int | None = None,
    ladder_div: int | None = None,
    ladder_matches_recent: int = 0,
    ladder_win_rate: float | None = None,
    ladder_div_delta: int | None = None,
    prior_brookside_grade: str | None = None,
    prior_brookside_year: int | None = None,
    target_year: int | None = None,
    prior_brookside_finish: dict | None = None,
    prior_champs_finish: dict | None = None,
) -> RatingSuggestion:
    """
    Compute a transparent grade suggestion, confidence level, and YoY hints
    for a Men's or Women's individual competitor.
    """
    has_team = team_tier is not None and 1 <= int(team_tier) <= 6
    has_ladder = ladder_div is not None and int(ladder_div) >= 1
    has_solid_ladder = has_ladder and ladder_matches_recent >= MIN_RECENT_LADDER_MATCHES

    norm_prior = normalize_historical_grade(prior_brookside_grade)
    prior_grade = None if norm_prior == TBC_GRADE else norm_prior

    baseline_idx, baseline_formula = compute_individual_baseline(
        category, team_tier, ladder_div
    )
    hints: list[str] = []

    finish_nudge = 0.0
    if prior_brookside_finish:
        level = prior_brookside_finish.get("level")
        label = prior_brookside_finish.get("label") or level
        if level == "main_champion":
            finish_nudge -= 1.0
            hints.append(f"Prior Brookside {label} (-1.0 toward A)")
        elif level in {"main_runner_up", "main_sf", "plate_champion"}:
            finish_nudge -= 0.5
            hints.append(f"Prior Brookside {label} (-0.5 toward A)")

    if prior_champs_finish:
        level = prior_champs_finish.get("level")
        label = prior_champs_finish.get("label") or level
        if level in {"champion", "runner_up", "sf"}:
            finish_nudge -= 0.5
            hints.append(f"Prior Club Champs {label} (-0.5 toward A)")

    finish_nudge = max(-1.5, finish_nudge)

    ladder_nudge = 0.0
    if ladder_div_delta is not None:
        if ladder_div_delta <= -4:
            ladder_nudge = -1.5
            hints.append(
                f"Moved up {-ladder_div_delta} ladder divisions (-1.5 toward A)"
            )
        elif ladder_div_delta <= -2:
            ladder_nudge = -1.0
            hints.append(
                f"Moved up {-ladder_div_delta} ladder divisions (-1.0 toward A)"
            )
        elif ladder_div_delta >= 4:
            ladder_nudge = 1.5
            hints.append(
                f"Dropped {ladder_div_delta} ladder divisions (+1.5 toward M)"
            )
        elif ladder_div_delta >= 2:
            ladder_nudge = 1.0
            hints.append(
                f"Dropped {ladder_div_delta} ladder divisions (+1.0 toward M)"
            )

    if prior_grade is not None:
        prior_idx = grade_to_model_index(prior_grade)
        suggested_idx = prior_idx + finish_nudge + ladder_nudge
        allow_a_star = prior_grade == "A*"
        suggested_grade = index_to_grade(suggested_idx, allow_a_star=allow_a_star)
        if not allow_a_star and suggested_idx <= -0.5:
            hints.append("Index is stronger than A — consider manual A* review")

        parts = [
            f"Prior {prior_grade} ({prior_brookside_year})"
            if prior_brookside_year
            else f"Prior {prior_grade}"
        ]
        if finish_nudge:
            parts.append(f"{finish_nudge:+.1f} finish")
        if ladder_nudge:
            parts.append(f"{ladder_nudge:+.1f} ladder Δ")
        formula_summary = f"{' '.join(parts)} = {suggested_idx:.2f} → {suggested_grade}"

        if baseline_idx is not None and abs(baseline_idx - suggested_idx) >= 2.5:
            baseline_grade = index_to_grade(baseline_idx)
            hints.append(
                f"Live formula ({baseline_formula}) suggests {baseline_grade} — review "
                f"{abs(baseline_idx - suggested_idx):.1f}-step gap"
            )
    elif baseline_idx is not None:
        suggested_idx = baseline_idx + finish_nudge
        suggested_grade = index_to_grade(suggested_idx)
        nudge_str = f" {finish_nudge:+.1f} finish" if finish_nudge else ""
        formula_summary = f"{baseline_formula}{nudge_str} → {suggested_grade}"
    else:
        suggested_idx = None
        suggested_grade = TBC_GRADE
        formula_summary = "No prior rating, Club Team, or Singles Ladder data"

    is_new_player = prior_grade is None
    years_since_prior = (
        target_year - prior_brookside_year
        if (prior_grade is not None and prior_brookside_year is not None and target_year is not None)
        else None
    )

    if prior_grade is not None and (has_team or has_solid_ladder):
        confidence = "high"
    elif prior_grade is not None and (
        has_ladder or (years_since_prior is not None and years_since_prior <= 2)
    ):
        confidence = "medium"
        if not has_team and not has_ladder:
            hints.append("Returning player without current Ladder/Team data")
    elif has_team or has_solid_ladder:
        confidence = "medium"
        if is_new_player:
            hints.append("First Brookside rating — derived from Ladder/Team only")
    else:
        confidence = "low"
        if has_ladder and ladder_matches_recent < MIN_RECENT_LADDER_MATCHES:
            hints.append(
                f"Only {ladder_matches_recent} recent ladder match(es) — check for under-rated newcomer"
            )
        elif is_new_player:
            hints.append(
                "No Club Team or Singles Ladder history — needs coach / word-of-mouth review"
            )
        else:
            hints.append("Stale prior rating with no current Ladder/Team data")

    if ladder_win_rate is not None and ladder_matches_recent >= 4:
        if ladder_win_rate >= 85.0:
            hints.append(f"High recent ladder win rate ({ladder_win_rate:.0f}%)")
        elif ladder_win_rate <= 15.0:
            hints.append(f"Low recent ladder win rate ({ladder_win_rate:.0f}%)")

    return RatingSuggestion(
        suggested_grade=suggested_grade,
        suggested_index=suggested_idx,
        confidence=confidence,
        is_new_player=is_new_player,
        woman_a_override_indicator=False,
        formula_summary=formula_summary,
        adjustment_hints=tuple(hints),
    )


def suggest_mixed_rating(
    *,
    man_grade: str | None,
    woman_grade: str | None,
    man_confidence: str = "medium",
    woman_confidence: str = "medium",
    gender_resolved: bool = True,
    is_new_pair: bool = False,
) -> RatingSuggestion:
    """
    Compute Mixed Doubles grade suggestion:
        0.65 * man_idx + 0.35 * woman_idx + 0.75
    with an explicit override indicator whenever the woman is Grade A.
    """
    if not gender_resolved:
        return RatingSuggestion(
            suggested_grade=TBC_GRADE,
            suggested_index=None,
            confidence="low",
            is_new_player=is_new_pair,
            woman_a_override_indicator=False,
            formula_summary="Partner genders unresolved — set Men/Women gender to suggest Mixed grade",
            adjustment_hints=("Set Men/Women gender for pair members to auto-suggest Mixed grade",),
        )

    mg = normalize_historical_grade(man_grade)
    wg = normalize_historical_grade(woman_grade)
    if mg == TBC_GRADE or wg == TBC_GRADE:
        missing = []
        if mg == TBC_GRADE:
            missing.append("man's")
        if wg == TBC_GRADE:
            missing.append("woman's")
        return RatingSuggestion(
            suggested_grade=TBC_GRADE,
            suggested_index=None,
            confidence="low",
            is_new_player=is_new_pair,
            woman_a_override_indicator=False,
            formula_summary=f"Missing {' & '.join(missing)} individual grade",
            adjustment_hints=(f"Assign {' & '.join(missing)} individual rating to derive Mixed grade",),
        )

    man_idx = int(grade_to_model_index(mg))
    woman_idx = int(grade_to_model_index(wg))
    raw_idx = 0.65 * man_idx + 0.35 * woman_idx + 0.75
    suggested_grade = index_to_grade(raw_idx)

    woman_a = wg in {"A*", "A"}
    hints: list[str] = []
    if woman_a:
        hints.append(
            f"Woman is Grade {wg} — Richard historically applies a manual Mixed override (review 1–2 steps stronger)"
        )

    if "low" in {man_confidence, woman_confidence}:
        confidence = "low"
    elif woman_a or "medium" in {man_confidence, woman_confidence}:
        confidence = "medium"
    else:
        confidence = "high"

    formula_summary = (
        f"0.65×{mg}({man_idx}) + 0.35×{wg}({woman_idx}) + 0.75 = {raw_idx:.2f} → {suggested_grade}"
    )

    return RatingSuggestion(
        suggested_grade=suggested_grade,
        suggested_index=raw_idx,
        confidence=confidence,
        is_new_player=is_new_pair,
        woman_a_override_indicator=woman_a,
        formula_summary=formula_summary,
        adjustment_hints=tuple(hints),
    )


def _serialize_organiser_competitor(comp: Competitor, inferred_gender: str = "") -> dict:
    is_anon = bool(comp.is_anonymized)
    anon_label = comp.anonymized_label or "Former Member"
    return {
        "id": comp.id,
        "slug": comp.slug or str(comp.id),
        "display_name": format_competitor_name(comp, authenticated=True),
        "first_name": anon_label if is_anon else comp.first_name,
        "last_name": "" if is_anon else comp.last_name,
        "is_anonymized": is_anon,
        "ladder_player_id": None if is_anon else comp.ladder_player_id,
        "club_team_tier": comp.club_team_tier,
        "gender": comp.gender or inferred_gender or "",
        "coach_notes": comp.coach_notes or "",
    }


def _best_finish_pick(existing: dict | None, candidate: dict) -> dict:
    if existing is None:
        return candidate
    ex_rank = (existing.get("year", 0), _FINISH_PRIORITY.get(existing.get("level", ""), -1))
    cand_rank = (candidate.get("year", 0), _FINISH_PRIORITY.get(candidate.get("level", ""), -1))
    return candidate if cand_rank > ex_rank else existing


def _fetch_ladder_signals_by_lp_ids(
    edition: CompetitionEdition,
    lp_ids: list[int],
) -> dict[int, dict]:
    """Batch-fetch point-in-time Singles Ladder signals keyed by ladder.Player.id."""
    if not lp_ids:
        return {}

    seasons_qs = Season.objects.filter(is_draft=False)
    if edition.start_date is not None:
        seasons_qs = seasons_qs.filter(start_date__lte=edition.start_date)
    else:
        seasons_qs = seasons_qs.filter(start_date__year__lte=edition.year)
    seasons = list(seasons_qs.order_by("-start_date", "-season_round")[:8])
    if not seasons:
        return {}

    season_ids = [s.id for s in seasons]
    season_pos = {s.id: idx for idx, s in enumerate(seasons)}
    season_by_id = {s.id: s for s in seasons}
    recent_season_ids = set(season_ids[:3])

    leagues = list(
        League.objects.filter(
            player_id__in=lp_ids,
            ladder__season_id__in=season_ids,
        ).select_related("ladder")
    )

    player_divisions: dict[int, list[tuple[int, int, int]]] = defaultdict(list)
    for lg in leagues:
        sid = lg.ladder.season_id
        player_divisions[lg.player_id].append((season_pos[sid], sid, lg.ladder.division))

    # Recent match counts and win rates across up to last 3 published seasons
    results = list(
        Result.objects.filter(
            player_id__in=lp_ids,
            ladder__season_id__in=recent_season_ids,
        ).values_list("player_id", "result", "incomplete_reason")
    )
    matches_by_lp: dict[int, int] = defaultdict(int)
    wins_by_lp: dict[int, int] = defaultdict(int)
    for pid, res_val, inc_reason in results:
        matches_by_lp[pid] += 1
        if res_val == 9 and inc_reason != Result.IncompleteReason.TIME:
            wins_by_lp[pid] += 1

    by_lp: dict[int, dict] = {}
    for lp_id in lp_ids:
        divs = sorted(player_divisions.get(lp_id, []), key=lambda item: item[0])
        latest_div = None
        latest_season_name = None
        div_delta = None

        if divs:
            latest_pos, latest_sid, latest_div = divs[0]
            latest_season = season_by_id[latest_sid]
            latest_season_name = str(latest_season)

            # Compare against a season ~1 year earlier (or oldest available in window)
            baseline_entry = None
            target_date = latest_season.start_date - datetime.timedelta(days=200)
            for pos, sid, div in divs[1:]:
                if season_by_id[sid].start_date <= target_date:
                    baseline_entry = (pos, sid, div)
                    break
            if baseline_entry is None and len(divs) > 1 and divs[-1][0] - latest_pos >= 2:
                baseline_entry = divs[-1]
            if baseline_entry is not None:
                div_delta = latest_div - baseline_entry[2]

        matches_cnt = matches_by_lp.get(lp_id, 0)
        win_cnt = wins_by_lp.get(lp_id, 0)
        win_rate = round((win_cnt / matches_cnt) * 100.0, 1) if matches_cnt > 0 else None

        by_lp[lp_id] = {
            "ladder_division": latest_div,
            "ladder_season_name": latest_season_name,
            "ladder_matches_recent": matches_cnt,
            "ladder_win_rate": win_rate,
            "ladder_div_delta": div_delta,
        }

    return by_lp


def _fetch_ladder_signals_map(
    edition: CompetitionEdition,
    competitors_by_id: dict[int, Competitor],
) -> dict[int, dict]:
    """Batch-fetch point-in-time Singles Ladder division, recent match count, win rate, and YoY delta."""
    lp_to_comp_ids: dict[int, list[int]] = defaultdict(list)
    for cid, comp in competitors_by_id.items():
        if comp.ladder_player_id and not comp.is_anonymized:
            lp_to_comp_ids[comp.ladder_player_id].append(cid)

    if not lp_to_comp_ids:
        return {}

    by_lp = _fetch_ladder_signals_by_lp_ids(edition, list(lp_to_comp_ids.keys()))
    out: dict[int, dict] = {}
    for lp_id, comp_ids in lp_to_comp_ids.items():
        signal = by_lp.get(lp_id)
        if signal is not None:
            for cid in comp_ids:
                out[cid] = signal

    return out


def _fetch_prior_brookside_and_finishes(
    edition: CompetitionEdition,
    competitor_ids: set[int],
) -> tuple[
    dict[tuple[int, str], tuple[int, str]],
    dict[tuple[int, int], tuple[int, str]],
    dict[int, dict],
    dict[int, dict],
]:
    """
    Batch-fetch prior Brookside ratings and prior Brookside / Club Championships
    finishes for all edition competitors.
    """
    if not competitor_ids:
        return {}, {}, {}, {}

    prior_ratings = list(
        EditionRating.objects.filter(
            edition__competition=edition.competition,
            edition__year__lt=edition.year,
        )
        .filter(
            Q(competitor_id__in=competitor_ids)
            | Q(competitor_a_id__in=competitor_ids)
            | Q(competitor_b_id__in=competitor_ids)
        )
        .select_related("edition")
        .order_by("-edition__year")
    )

    prior_single: dict[tuple[int, str], tuple[int, str]] = {}
    prior_mixed: dict[tuple[int, int], tuple[int, str]] = {}
    for r in prior_ratings:
        norm_g = normalize_historical_grade(r.grade)
        if norm_g == TBC_GRADE:
            continue
        yr = r.edition.year
        if r.category == EditionRating.Category.MIXED:
            if r.competitor_a_id and r.competitor_b_id:
                key = tuple(sorted((r.competitor_a_id, r.competitor_b_id)))
                if key not in prior_mixed or yr > prior_mixed[key][0]:
                    prior_mixed[key] = (yr, norm_g)
        elif r.competitor_id:
            key_s = (r.competitor_id, r.category)
            if key_s not in prior_single or yr > prior_single[key_s][0]:
                prior_single[key_s] = (yr, norm_g)

    min_finish_year = edition.year - 2
    prior_draws = list(
        Draw.objects.filter(
            edition__year__lt=edition.year,
            edition__year__gte=min_finish_year,
        )
        .filter(
            Q(edition__competition=edition.competition)
            | Q(edition__competition__competition_type=Competition.CompetitionType.CHAMPIONSHIP)
        )
        .select_related("edition__competition", "champion_entrant", "runner_up_entrant")
        .prefetch_related(
            "champion_entrant__members",
            "runner_up_entrant__members",
            "rounds",
        )
    )

    brookside_finishes: dict[int, dict] = {}
    champs_finishes: dict[int, dict] = {}
    sf_round_ids: dict[int, tuple[Draw, int]] = {}

    for draw in prior_draws:
        is_brookside = draw.edition.competition_id == edition.competition_id
        target_map = brookside_finishes if is_brookside else champs_finishes
        yr = draw.edition.year

        if draw.champion_entrant_id:
            level = (
                ("plate_champion" if draw.is_plate else "main_champion")
                if is_brookside
                else "champion"
            )
            label = f"{yr} {draw.name} Winner"
            for mem in draw.champion_entrant.members.all():
                if mem.competitor_id in competitor_ids:
                    target_map[mem.competitor_id] = _best_finish_pick(
                        target_map.get(mem.competitor_id),
                        {"level": level, "year": yr, "label": label},
                    )

        if draw.runner_up_entrant_id and not draw.is_plate:
            level = "main_runner_up" if is_brookside else "runner_up"
            label = f"{yr} {draw.name} Runner-Up"
            for mem in draw.runner_up_entrant.members.all():
                if mem.competitor_id in competitor_ids:
                    target_map[mem.competitor_id] = _best_finish_pick(
                        target_map.get(mem.competitor_id),
                        {"level": level, "year": yr, "label": label},
                    )

        if not draw.is_plate:
            rounds = list(draw.rounds.all())
            if len(rounds) >= 2:
                max_rn = max(r.round_number for r in rounds)
                for r in rounds:
                    if r.round_number == max_rn - 1 or "semi" in (r.name or "").lower():
                        sf_round_ids[r.id] = (draw, yr)

    if sf_round_ids:
        sf_matches = list(
            TournamentMatch.objects.filter(round_id__in=list(sf_round_ids.keys()))
            .prefetch_related("entrant_a__members", "entrant_b__members")
        )
        for m in sf_matches:
            draw, yr = sf_round_ids[m.round_id]
            is_brookside = draw.edition.competition_id == edition.competition_id
            target_map = brookside_finishes if is_brookside else champs_finishes
            level = "main_sf" if is_brookside else "sf"
            label = f"{yr} {draw.name} SF"
            for ent in (m.entrant_a, m.entrant_b):
                if ent is None or ent.is_bye:
                    continue
                for mem in ent.members.all():
                    if mem.competitor_id in competitor_ids:
                        target_map[mem.competitor_id] = _best_finish_pick(
                            target_map.get(mem.competitor_id),
                            {"level": level, "year": yr, "label": label},
                        )

    return prior_single, prior_mixed, brookside_finishes, champs_finishes


def _resolve_genders_for_competitors(
    competitors_by_id: dict[int, Competitor],
    current_ratings: list[EditionRating],
    draws: list[Draw],
) -> dict[int, str]:
    """
    Resolve Men/Women gender per competitor using:
    1. Explicit Competitor.gender
    2. Current edition ratings & draws
    3. Historical ratings & draws (single batch query)
    4. Mixed pair opposite-gender inference when one partner is known
    """
    genders: dict[int, str] = {}
    for cid, comp in competitors_by_id.items():
        if comp.gender in {"men", "women"}:
            genders[cid] = comp.gender

    for r in current_ratings:
        if r.category in {"men", "women"} and r.competitor_id:
            genders.setdefault(r.competitor_id, r.category)

    for draw in draws:
        if draw.gender_category in {"men", "women"}:
            for ent in draw.entrants.all():
                for mem in ent.members.all():
                    if mem.competitor_id:
                        genders.setdefault(mem.competitor_id, draw.gender_category)

    unresolved = [cid for cid in competitors_by_id if cid not in genders]
    if unresolved:
        hist_ratings = EditionRating.objects.filter(
            competitor_id__in=unresolved,
            category__in=["men", "women"],
        ).values_list("competitor_id", "category")
        for cid, cat in hist_ratings:
            genders.setdefault(cid, cat)

        unresolved = [cid for cid in competitors_by_id if cid not in genders]
        if unresolved:
            from competitions.models import DrawEntrantMember

            hist_draws = DrawEntrantMember.objects.filter(
                competitor_id__in=unresolved,
                entrant__draw__gender_category__in=["men", "women"],
            ).values_list("competitor_id", "entrant__draw__gender_category")
            for cid, cat in hist_draws:
                genders.setdefault(cid, cat)

    # Opposite-gender inference on Mixed pairs
    mixed_pairs: list[tuple[int, int]] = []
    for r in current_ratings:
        if r.category == "mixed" and r.competitor_a_id and r.competitor_b_id:
            mixed_pairs.append((r.competitor_a_id, r.competitor_b_id))
    for draw in draws:
        if draw.gender_category == "mixed":
            for ent in draw.entrants.all():
                cids = [m.competitor_id for m in ent.members.all() if m.competitor_id]
                if len(cids) == 2:
                    mixed_pairs.append((cids[0], cids[1]))

    for cid_a, cid_b in mixed_pairs:
        ga = genders.get(cid_a)
        gb = genders.get(cid_b)
        if ga in {"men", "women"} and gb is None:
            genders[cid_b] = "women" if ga == "men" else "men"
        elif gb in {"men", "women"} and ga is None:
            genders[cid_a] = "women" if gb == "men" else "men"

    return genders


def _build_ratings_review_section(
    *,
    edition: CompetitionEdition,
    ratings: list[EditionRating],
    draws: list[Draw],
    competitors_by_id: dict[int, Competitor],
    genders: dict[int, str],
) -> tuple[
    list[dict],
    dict[tuple[str, int], EditionRating],
    dict[tuple[int, int], EditionRating],
    dict[tuple[int, str], str],
    dict[int, dict],
]:
    all_comp_ids = set(competitors_by_id.keys())
    ladder_signals = _fetch_ladder_signals_map(edition, competitors_by_id)
    (
        prior_single,
        prior_mixed,
        brookside_finishes,
        champs_finishes,
    ) = _fetch_prior_brookside_and_finishes(edition, all_comp_ids)

    rating_by_single: dict[tuple[str, int], EditionRating] = {}
    rating_by_mixed: dict[tuple[int, int], EditionRating] = {}
    for r in ratings:
        if r.category == EditionRating.Category.MIXED:
            if r.competitor_a_id and r.competitor_b_id:
                low_id, high_id = sorted((r.competitor_a_id, r.competitor_b_id))
                rating_by_mixed[(low_id, high_id)] = r
        elif r.competitor_id:
            rating_by_single[(r.category, r.competitor_id)] = r

    # Precompute individual suggestions for every competitor (including Mixed-only players)
    indiv_suggestions: dict[tuple[int, str], RatingSuggestion] = {}
    indiv_effective_grade: dict[tuple[int, str], str] = {}
    indiv_effective_conf: dict[tuple[int, str], str] = {}

    def _get_indiv_suggestion(comp: Competitor, cat: str) -> RatingSuggestion:
        key = (comp.id, cat)
        if key in indiv_suggestions:
            return indiv_suggestions[key]
        lsig = ladder_signals.get(comp.id, {})
        prior_info = prior_single.get((comp.id, cat))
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
            prior_brookside_finish=brookside_finishes.get(comp.id),
            prior_champs_finish=champs_finishes.get(comp.id),
        )
        indiv_suggestions[key] = sugg
        existing_r = rating_by_single.get((cat, comp.id))
        if existing_r and normalize_historical_grade(existing_r.grade) != TBC_GRADE:
            indiv_effective_grade[key] = normalize_historical_grade(existing_r.grade)
            indiv_effective_conf[key] = sugg.confidence
        else:
            indiv_effective_grade[key] = sugg.suggested_grade
            indiv_effective_conf[key] = sugg.confidence
        return sugg

    # Discover unrated entrants in draws so they show up in Ratings Review
    extra_single_keys: set[tuple[str, int]] = set()
    extra_mixed_keys: set[tuple[int, int]] = set()
    for draw in draws:
        for ent in draw.entrants.all():
            if ent.is_bye:
                continue
            cids = [
                m.competitor_id
                for m in sorted(ent.members.all(), key=lambda x: x.slot)
                if m.competitor is not None
                and not is_tbc_competitor(m.competitor)
                and not m.competitor.is_anonymized
            ]
            if draw.gender_category in {"men", "women"}:
                for cid in cids:
                    if (draw.gender_category, cid) not in rating_by_single:
                        extra_single_keys.add((draw.gender_category, cid))
            elif draw.gender_category == "mixed":
                for cid in cids:
                    inferred_g = genders.get(cid, "")
                    if inferred_g in {"men", "women"} and (inferred_g, cid) not in rating_by_single:
                        extra_single_keys.add((inferred_g, cid))
                if len(cids) == 2:
                    pair = (min(cids[0], cids[1]), max(cids[0], cids[1]))
                    if pair not in rating_by_mixed:
                        extra_mixed_keys.add(pair)

    ratings_review: list[dict] = []

    def _build_signals_dict(comp: Competitor, cat: str) -> dict:
        lsig = ladder_signals.get(comp.id, {})
        prior_info = prior_single.get((comp.id, cat))
        bfin = brookside_finishes.get(comp.id)
        cfin = champs_finishes.get(comp.id)
        return {
            "ladder_division": lsig.get("ladder_division"),
            "ladder_season_name": lsig.get("ladder_season_name"),
            "ladder_matches_recent": lsig.get("ladder_matches_recent", 0),
            "ladder_win_rate": lsig.get("ladder_win_rate"),
            "ladder_div_delta": lsig.get("ladder_div_delta"),
            "club_team_tier": comp.club_team_tier,
            "prior_brookside_grade": prior_info[1] if prior_info else None,
            "prior_brookside_year": prior_info[0] if prior_info else None,
            "prior_brookside_finish": bfin["label"] if bfin else None,
            "prior_champs_finish": cfin["label"] if cfin else None,
        }

    def _overridden_by_label(r: EditionRating | None) -> str | None:
        if r is None or r.overridden_by is None:
            return None
        full = f"{r.overridden_by.first_name} {r.overridden_by.last_name}".strip()
        return full or r.overridden_by.email or r.overridden_by.username

    # Build Men / Women rows
    single_items: list[tuple[str, Competitor, EditionRating | None]] = []
    for (cat, cid), r in rating_by_single.items():
        if r.competitor is not None and not is_tbc_competitor(r.competitor):
            single_items.append((cat, r.competitor, r))
    for cat, cid in extra_single_keys:
        comp = competitors_by_id.get(cid)
        if comp is not None:
            single_items.append((cat, comp, None))

    for cat, comp, r in single_items:
        sugg = _get_indiv_suggestion(comp, cat)
        final_grade = normalize_historical_grade(r.grade) if r else TBC_GRADE
        is_overridden = bool(
            r is not None
            and final_grade != TBC_GRADE
            and sugg.suggested_grade != TBC_GRADE
            and final_grade != sugg.suggested_grade
        )
        ratings_review.append(
            {
                "row_key": f"{cat}:{comp.id}",
                "rating_id": r.id if r else None,
                "category": cat,
                "final_grade": final_grade,
                "persisted_suggested_grade": (r.suggested_grade or "") if r else "",
                "suggested_grade": sugg.suggested_grade,
                "suggested_index": (
                    round(sugg.suggested_index, 2)
                    if sugg.suggested_index is not None
                    else None
                ),
                "confidence": sugg.confidence,
                "is_new_player": sugg.is_new_player,
                "woman_a_override_indicator": False,
                "is_overridden": is_overridden,
                "formula_summary": sugg.formula_summary,
                "adjustment_hints": list(sugg.adjustment_hints),
                "override_reason": r.override_reason if r else "",
                "notes": r.notes if r else "",
                "overridden_by": _overridden_by_label(r),
                "overridden_at": r.overridden_at if r else None,
                "competitor": _serialize_organiser_competitor(
                    comp, inferred_gender=genders.get(comp.id, cat)
                ),
                "competitor_a": None,
                "competitor_b": None,
                "display_label": comp.full_display_name,
                "signals": _build_signals_dict(comp, cat),
            }
        )

    # Build Mixed rows
    mixed_items: list[tuple[Competitor, Competitor, EditionRating | None]] = []
    for (low_id, high_id), r in rating_by_mixed.items():
        if r.competitor_a and r.competitor_b:
            if not is_tbc_competitor(r.competitor_a) and not is_tbc_competitor(r.competitor_b):
                mixed_items.append((r.competitor_a, r.competitor_b, r))
    for low_id, high_id in extra_mixed_keys:
        ca = competitors_by_id.get(low_id)
        cb = competitors_by_id.get(high_id)
        if ca is not None and cb is not None:
            mixed_items.append((ca, cb, None))

    for ca, cb, r in mixed_items:
        ga = genders.get(ca.id, "")
        gb = genders.get(cb.id, "")
        man_comp = None
        woman_comp = None
        if ga == "men" and gb == "women":
            man_comp, woman_comp = ca, cb
        elif ga == "women" and gb == "men":
            man_comp, woman_comp = cb, ca

        if man_comp is not None and woman_comp is not None:
            _get_indiv_suggestion(man_comp, "men")
            _get_indiv_suggestion(woman_comp, "women")
            man_g = indiv_effective_grade[(man_comp.id, "men")]
            woman_g = indiv_effective_grade[(woman_comp.id, "women")]
            man_c = indiv_effective_conf[(man_comp.id, "men")]
            woman_c = indiv_effective_conf[(woman_comp.id, "women")]
            prior_pair = prior_mixed.get(tuple(sorted((ca.id, cb.id))))
            sugg = suggest_mixed_rating(
                man_grade=man_g,
                woman_grade=woman_g,
                man_confidence=man_c,
                woman_confidence=woman_c,
                gender_resolved=True,
                is_new_pair=prior_pair is None,
            )
            hints = list(sugg.adjustment_hints)
            if prior_pair is not None:
                hints.append(f"Prior Mixed rating: {prior_pair[1]} ({prior_pair[0]})")
        else:
            prior_pair = prior_mixed.get(tuple(sorted((ca.id, cb.id))))
            sugg = suggest_mixed_rating(
                man_grade=None,
                woman_grade=None,
                gender_resolved=False,
                is_new_pair=prior_pair is None,
            )
            hints = list(sugg.adjustment_hints)
            if prior_pair is not None:
                hints.append(f"Prior Mixed rating: {prior_pair[1]} ({prior_pair[0]})")

        final_grade = normalize_historical_grade(r.grade) if r else TBC_GRADE
        is_overridden = bool(
            r is not None
            and final_grade != TBC_GRADE
            and sugg.suggested_grade != TBC_GRADE
            and final_grade != sugg.suggested_grade
        )

        low_id, high_id = sorted((ca.id, cb.id))
        ratings_review.append(
            {
                "row_key": f"mixed:{low_id}:{high_id}",
                "rating_id": r.id if r else None,
                "category": "mixed",
                "final_grade": final_grade,
                "persisted_suggested_grade": (r.suggested_grade or "") if r else "",
                "suggested_grade": sugg.suggested_grade,
                "suggested_index": (
                    round(sugg.suggested_index, 2)
                    if sugg.suggested_index is not None
                    else None
                ),
                "confidence": sugg.confidence,
                "is_new_player": sugg.is_new_player,
                "woman_a_override_indicator": sugg.woman_a_override_indicator,
                "is_overridden": is_overridden,
                "formula_summary": sugg.formula_summary,
                "adjustment_hints": hints,
                "override_reason": r.override_reason if r else "",
                "notes": r.notes if r else "",
                "overridden_by": _overridden_by_label(r),
                "overridden_at": r.overridden_at if r else None,
                "competitor": None,
                "competitor_a": _serialize_organiser_competitor(
                    ca, inferred_gender=ga
                ),
                "competitor_b": _serialize_organiser_competitor(
                    cb, inferred_gender=gb
                ),
                "display_label": f"{ca.full_display_name} & {cb.full_display_name}",
                "signals": {
                    "ladder_division": None,
                    "ladder_season_name": None,
                    "ladder_matches_recent": 0,
                    "ladder_win_rate": None,
                    "ladder_div_delta": None,
                    "club_team_tier": None,
                    "prior_brookside_grade": prior_pair[1] if prior_pair else None,
                    "prior_brookside_year": prior_pair[0] if prior_pair else None,
                    "prior_brookside_finish": None,
                    "prior_champs_finish": None,
                },
            }
        )

    cat_order = {"men": 0, "women": 1, "mixed": 2}
    ratings_review.sort(
        key=lambda row: (
            cat_order.get(row["category"], 9),
            GRADE_RANK.get(row["final_grade"], 99),
            GRADE_RANK.get(row["suggested_grade"], 99),
            row["display_label"].lower(),
        )
    )
    return (
        ratings_review,
        rating_by_single,
        rating_by_mixed,
        indiv_effective_grade,
        ladder_signals,
    )


def build_edition_organiser_workspace(edition: CompetitionEdition) -> dict:
    """
    Build the full organiser workspace payload for an edition:
    - Ratings review rows (when handicap-enabled; empty otherwise)
    - Fill-in-the-Blanks queues (TBC/unrated or incomplete entrants, unrecorded/missing-score matches, missing club team)
    - Summary counts and draw metadata
    """
    uses_hc = edition_uses_handicap(edition)
    ratings = (
        list(
            edition.ratings.select_related(
                "competitor__ladder_player",
                "competitor_a__ladder_player",
                "competitor_b__ladder_player",
                "overridden_by",
            )
        )
        if uses_hc
        else []
    )
    draws = sorted(
        edition.draws.select_related("parent_draw")
        .prefetch_related(
            "rounds",
            "entrants__members__competitor__ladder_player",
            "entrants__feeder_match__round",
            "entrants__feeder_match__entrant_a__members__competitor",
            "entrants__feeder_match__entrant_b__members__competitor",
            "entrants__feeder_eligible_entrant__members__competitor",
            "matches__round",
        ),
        key=draw_sort_key,
    )

    competitors_by_id: dict[int, Competitor] = {}
    for r in ratings:
        for comp in (r.competitor, r.competitor_a, r.competitor_b):
            if comp is not None:
                competitors_by_id[comp.id] = comp

    for draw in draws:
        for ent in draw.entrants.all():
            for mem in ent.members.all():
                if mem.competitor is not None:
                    competitors_by_id[mem.competitor.id] = mem.competitor

    genders = _resolve_genders_for_competitors(competitors_by_id, ratings, draws)

    if uses_hc:
        (
            ratings_review,
            rating_by_single,
            rating_by_mixed,
            indiv_effective_grade,
            ladder_signals,
        ) = _build_ratings_review_section(
            edition=edition,
            ratings=ratings,
            draws=draws,
            competitors_by_id=competitors_by_id,
            genders=genders,
        )
    else:
        ratings_review = []
        rating_by_single = {}
        rating_by_mixed = {}
        indiv_effective_grade = {}
        ladder_signals = {}

    # Build Fill-in-the-Blanks Queues
    tbc_entrants: list[dict] = []
    matches_queue: list[dict] = []
    draws_summary: list[dict] = []

    rating_grade_by_single = {
        (cat, cid): normalize_historical_grade(r.grade)
        for (cat, cid), r in rating_by_single.items()
    }
    rating_grade_by_mixed = {
        pair: normalize_historical_grade(r.grade)
        for pair, r in rating_by_mixed.items()
    }
    suggestion_by_row_key = {row["row_key"]: row for row in ratings_review}

    for draw in draws:
        draw_entrants = list(draw.entrants.all())
        entrant_by_id = {e.id: e for e in draw_entrants}
        draws_summary.append(
            {
                "id": draw.id,
                "slug": draw.slug,
                "name": draw.name,
                "gender_category": draw.gender_category,
                "is_doubles": bool(draw.is_doubles),
                "is_plate": bool(draw.is_plate),
                "parent_draw_slug": (
                    draw.parent_draw.slug if draw.parent_draw_id else None
                ),
                "draw_format": draw.draw_format,
                "draw_size": draw.draw_size,
                "entrants_count": sum(1 for e in draw_entrants if not e.is_bye),
                "matches_count": len(draw.matches.all()),
            }
        )

        for ent in draw_entrants:
            if ent.is_bye:
                continue
            members = sorted(ent.members.all(), key=lambda m: (m.slot, m.id or 0))
            if ent.feeder_match_id is not None and not members:
                continue
            eff_norm = normalize_historical_grade(ent.effective_grade)
            issues: list[str] = []

            if uses_hc and (not ent.effective_grade or eff_norm == TBC_GRADE):
                issues.append("tbc_grade")
            if draw.is_doubles and len(members) == 1:
                issues.append("awaiting_partner")
            if not members:
                issues.append("no_members")
            for mem in members:
                if mem.competitor is None:
                    issues.append("unlinked_member")
                elif is_tbc_competitor(mem.competitor):
                    issues.append("tbc_placeholder_member")

            cids = [
                m.competitor_id
                for m in members
                if m.competitor is not None and not is_tbc_competitor(m.competitor)
            ]
            if uses_hc and draw.gender_category == Draw.GenderCategory.MIXED and len(cids) == 2:
                pair = (min(cids[0], cids[1]), max(cids[0], cids[1]))
                if rating_grade_by_mixed.get(pair, TBC_GRADE) == TBC_GRADE:
                    issues.append("missing_mixed_rating")

            # Compute suggested effective grade for quick-fix
            suggested_eff = TBC_GRADE if uses_hc else ""
            if uses_hc:
                if draw.gender_category == Draw.GenderCategory.MIXED and len(cids) == 2:
                    pair = (min(cids[0], cids[1]), max(cids[0], cids[1]))
                    s_row = suggestion_by_row_key.get(f"mixed:{pair[0]}:{pair[1]}")
                    if s_row:
                        suggested_eff = (
                            s_row["final_grade"]
                            if s_row["final_grade"] != TBC_GRADE
                            else s_row["suggested_grade"]
                        )
                elif draw.gender_category in {"men", "women"}:
                    if draw.is_doubles and len(cids) == 2:
                        g1 = rating_grade_by_single.get(
                            (draw.gender_category, cids[0]),
                            indiv_effective_grade.get((cids[0], draw.gender_category), TBC_GRADE),
                        )
                        g2 = rating_grade_by_single.get(
                            (draw.gender_category, cids[1]),
                            indiv_effective_grade.get((cids[1], draw.gender_category), TBC_GRADE),
                        )
                        suggested_eff = suggest_doubles_grade(
                            g1, g2, edition.handicap_ruleset
                        )
                    elif not draw.is_doubles and len(cids) == 1:
                        suggested_eff = rating_grade_by_single.get(
                            (draw.gender_category, cids[0]),
                            indiv_effective_grade.get((cids[0], draw.gender_category), TBC_GRADE),
                        )

            if issues:
                # Deduplicate preserving order
                dedup_issues = list(dict.fromkeys(issues))
                tbc_entrants.append(
                    {
                        "entrant_id": ent.id,
                        "draw_id": draw.id,
                        "draw_slug": draw.slug,
                        "draw_name": draw.name,
                        "gender_category": draw.gender_category,
                        "is_doubles": bool(draw.is_doubles),
                        "is_plate": bool(draw.is_plate),
                        "display_label": format_entrant_label(ent, authenticated=True)
                        or " / ".join(
                            format_member_name(m, authenticated=True) for m in members
                        ),
                        "effective_grade": (
                            (ent.effective_grade or TBC_GRADE)
                            if uses_hc
                            else (ent.effective_grade or "")
                        ),
                        "suggested_effective_grade": suggested_eff,
                        "seed": ent.seed,
                        "issue_reasons": dedup_issues,
                        "members": [
                            {
                                "slot": m.slot,
                                "competitor_id": m.competitor_id,
                                "raw_name": (
                                    ""
                                    if (m.competitor is not None and m.competitor.is_anonymized)
                                    else m.raw_name
                                ),
                                "display_name": format_member_name(m, authenticated=True),
                                "is_tbc_placeholder": is_tbc_competitor(m.competitor),
                                "gender": (
                                    genders.get(m.competitor_id, "")
                                    if m.competitor_id
                                    else ""
                                ),
                                "individual_grade": (
                                    rating_grade_by_single.get(
                                        (genders.get(m.competitor_id, ""), m.competitor_id),
                                        TBC_GRADE,
                                    )
                                    if (
                                        uses_hc
                                        and m.competitor_id
                                        and genders.get(m.competitor_id, "") in {"men", "women"}
                                    )
                                    else ""
                                ),
                            }
                            for m in members
                        ],
                    }
                )

        # Matches & Scores queue
        for m in sorted(
            draw.matches.all(),
            key=lambda x: (x.round.round_number, x.position_in_round),
        ):
            if m.outcome_type == TournamentMatch.OutcomeType.BYE:
                continue
            ent_a = entrant_by_id.get(m.entrant_a_id) if m.entrant_a_id else None
            ent_b = entrant_by_id.get(m.entrant_b_id) if m.entrant_b_id else None
            if (ent_a and ent_a.is_bye) or (ent_b and ent_b.is_bye):
                continue

            missing_winner = m.winner_id is None
            missing_score = (
                not missing_winner
                and m.outcome_type == TournamentMatch.OutcomeType.COMPLETED
                and (not (m.raw_score or "").strip() or not (m.sets_json or []))
            )
            if not missing_winner and not missing_score:
                continue

            a_pending = bool(
                ent_a
                and ent_a.feeder_match_id is not None
                and not ent_a.is_bye
                and not list(ent_a.members.all())
            )
            b_pending = bool(
                ent_b
                and ent_b.feeder_match_id is not None
                and not ent_b.is_bye
                and not list(ent_b.members.all())
            )
            awaiting_feeder = bool(
                m.entrant_a_id is None
                or m.entrant_b_id is None
                or a_pending
                or b_pending
            )
            matches_queue.append(
                {
                    "match_id": m.id,
                    "draw_id": draw.id,
                    "draw_slug": draw.slug,
                    "draw_name": draw.name,
                    "round_number": m.round.round_number,
                    "round_name": m.round.name,
                    "round_deadline_date": m.round.deadline_date,
                    "position_in_round": m.position_in_round,
                    "source_key": m.source_key,
                    "entrant_a_id": m.entrant_a_id,
                    "entrant_a_label": (
                        format_entrant_label(ent_a, authenticated=True)
                        if ent_a is not None
                        else "TBD"
                    ),
                    "entrant_a_grade": ent_a.effective_grade if ent_a else "",
                    "entrant_b_id": m.entrant_b_id,
                    "entrant_b_label": (
                        format_entrant_label(ent_b, authenticated=True)
                        if ent_b is not None
                        else "TBD"
                    ),
                    "entrant_b_grade": ent_b.effective_grade if ent_b else "",
                    "winner_id": m.winner_id,
                    "outcome_type": m.outcome_type,
                    "raw_score": m.raw_score or "",
                    "sets": m.sets_json or [],
                    "played_at": m.played_at,
                    "notes": m.notes or "",
                    "queue_reason": "unrecorded_winner" if missing_winner else "missing_score",
                    "awaiting_feeder": awaiting_feeder,
                }
            )

    matches_queue.sort(
        key=lambda x: (
            0 if x["queue_reason"] == "unrecorded_winner" else 1,
            1 if x["awaiting_feeder"] else 0,
            x["draw_name"].lower(),
            x["round_number"],
            x["position_in_round"],
        )
    )

    # Missing Club Team or Gender queue (Women / unknown gender prioritized first)
    gender_sort = {"": 0, "women": 1, "men": 2}
    missing_team_competitors: list[dict] = []
    if uses_hc:
        for cid, comp in competitors_by_id.items():
            if comp.is_anonymized or is_tbc_competitor(comp):
                continue
            inferred_g = genders.get(cid, "")
            if comp.club_team_tier is not None and inferred_g:
                continue
            lsig = ladder_signals.get(cid, {})
            missing_team_competitors.append(
                {
                    "competitor": _serialize_organiser_competitor(
                        comp, inferred_gender=inferred_g
                    ),
                    "ladder_division": lsig.get("ladder_division"),
                    "ladder_season_name": lsig.get("ladder_season_name"),
                    "current_rating": (
                        rating_grade_by_single.get((inferred_g, cid))
                        if inferred_g in {"men", "women"}
                        else None
                    ),
                }
            )

        missing_team_competitors.sort(
            key=lambda item: (
                gender_sort.get(item["competitor"]["gender"], 2),
                item["competitor"]["display_name"].lower(),
            )
        )

    counts = {
        "total_ratings_rows": len(ratings_review),
        "rated_count": (
            sum(1 for r in ratings_review if r["final_grade"] != TBC_GRADE)
            if uses_hc
            else 0
        ),
        "overridden_count": (
            sum(1 for r in ratings_review if r["is_overridden"]) if uses_hc else 0
        ),
        "tbc_or_unrated_entrants": len(tbc_entrants),
        "low_or_new_players": (
            sum(
                1
                for r in ratings_review
                if r["confidence"] == "low" or r["is_new_player"]
            )
            if uses_hc
            else 0
        ),
        "unrecorded_matches": sum(
            1 for m in matches_queue if m["queue_reason"] == "unrecorded_winner"
        ),
        "missing_score_matches": sum(
            1 for m in matches_queue if m["queue_reason"] == "missing_score"
        ),
        "missing_club_team": len(missing_team_competitors),
    }

    return {
        "counts": counts,
        "ratings_review": ratings_review,
        "tbc_entrants": tbc_entrants,
        "matches_queue": matches_queue,
        "missing_team_competitors": missing_team_competitors,
        "draws": draws_summary,
    }
