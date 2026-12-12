from __future__ import annotations

from django.conf import settings
from django.core.management import call_command
from django.core.management.base import BaseCommand

from competitions.importers.pipeline import run_import
from competitions.importers.providers import CanonicalJSONProvider
from competitions.models import (
    Competition,
    CompetitionEdition,
    Competitor,
    CompetitorAlias,
    Draw,
    EditionRating,
    HandicapRuleSet,
    ImportRun,
    TournamentMatch,
)
from competitions.normalization import normalize_name, split_name
from competitions.services.handicap import combine_doubles_grade
from ladder.models import Player as LadderPlayer

ANONYMIZED_EXT_ID = "dev-seed-anonymized-1"
UNLINKED_HISTORICAL_NAME = "Arthur Pendelton"

# Preferred existing ladder players so local dev reflects recognizable club members.
PREFERRED_MEN_SLOTS = [
    ("jon", "Jonathan Zahedieh"),
    ("antonio", "Antonio Agresta"),
    ("paul", "Paul Guenault"),
    ("tom", "Tom Smith"),
    ("gavin", "Gavin Kiggundu"),
    ("riley", "Riley Ferdinando"),
    ("dan", "Dan Graham"),
    ("thomas", "Thomas Gould"),
    ("alex", "Alex Brown"),
    ("fernando", "Fernando Pizarro"),
]

PREFERRED_WOMEN_SLOTS = [
    ("kate", "Kate Stevens"),
    ("sheila", "Sheila Kavanagh"),
    ("hannah", "Hannah Lury"),
    ("elena", "Elena Valarche"),
    ("anjali", "Anjali Turner"),
    ("molly", "Molly Todd"),
    ("sarah", "Sarah Burke"),
    ("liu", "Liu Li"),
]

# Tournament-only competitors (kept without ladder_player linkage when not in ladder DB).
TOURNAMENT_ONLY_PROFILES = {
    "ayrton": ("Ayrton", "de Beauffort"),
    "isaac": ("Isaac", "Overton Farnham"),
    "dee": ("Dee", "Ryder"),
    "clare": ("Clare", "Woodcock"),
    "oliver": ("Oliver", "Vance"),
    "maya": ("Maya", "Lin"),
}


def _find_unique_ladder_players() -> dict[str, LadderPlayer]:
    by_norm: dict[str, list[LadderPlayer]] = {}
    for lp in LadderPlayer.objects.all().order_by("id"):
        norm = normalize_name(f"{lp.first_name} {lp.last_name}".strip())
        if norm:
            by_norm.setdefault(norm, []).append(lp)
    return {
        norm: players[0]
        for norm, players in by_norm.items()
        if len(players) == 1
    }


def _ensure_tournament_only_competitor(first_name: str, last_name: str) -> Competitor:
    norm = normalize_name(f"{first_name} {last_name}")
    existing = [
        c
        for c in Competitor.objects.filter(is_anonymized=False)
        if c.normalized_full_name == norm
    ]
    if existing:
        return existing[0]
    return Competitor.objects.create(
        first_name=first_name,
        last_name=last_name,
        ladder_player=None,
        is_anonymized=False,
    )


def _ensure_anonymized_competitor() -> Competitor:
    alias = (
        CompetitorAlias.objects.select_related("competitor")
        .filter(source=CompetitorAlias.Source.JSON, external_id=ANONYMIZED_EXT_ID)
        .first()
    )
    if alias is not None:
        comp = alias.competitor
        updates = []
        if not comp.is_anonymized:
            comp.is_anonymized = True
            updates.append("is_anonymized")
        if comp.anonymized_label != "Former Member":
            comp.anonymized_label = "Former Member"
            updates.append("anonymized_label")
        if comp.ladder_player_id is not None:
            comp.ladder_player = None
            updates.append("ladder_player")
        if updates:
            comp.save(update_fields=updates)
        return comp

    comp = Competitor.objects.create(
        first_name="Archived",
        last_name="Member",
        ladder_player=None,
        is_anonymized=True,
        anonymized_label="Former Member",
    )
    CompetitorAlias.objects.create(
        competitor=comp,
        raw_name="Archived Member",
        source=CompetitorAlias.Source.JSON,
        external_id=ANONYMIZED_EXT_ID,
    )
    return comp


def _resolve_roster() -> dict[str, str]:
    """
    Build deterministic full-name strings for all seeded slots, preferring
    existing unambiguous ladder.Player records (falling back to remaining
    ladder players or non-ladder competitors in fresh test DBs).
    """
    unique_ladder = _find_unique_ladder_players()
    used_ladder_ids: set[int] = set()
    roster: dict[str, str] = {}

    fallback_pool = list(
        LadderPlayer.objects.filter(
            id__in=[lp.id for lp in unique_ladder.values()]
        ).order_by("-user_id", "id")
    )

    def _pick_ladder_name(preferred_full: str) -> str:
        norm = normalize_name(preferred_full)
        lp = unique_ladder.get(norm)
        if lp is not None and lp.id not in used_ladder_ids:
            used_ladder_ids.add(lp.id)
            return f"{lp.first_name.strip()} {lp.last_name.strip()}".strip()

        for candidate in fallback_pool:
            if candidate.id not in used_ladder_ids:
                used_ladder_ids.add(candidate.id)
                return f"{candidate.first_name.strip()} {candidate.last_name.strip()}".strip()

        first, last = split_name(preferred_full)
        comp = _ensure_tournament_only_competitor(first, last)
        return f"{comp.first_name} {comp.last_name}".strip()

    for key, preferred in PREFERRED_MEN_SLOTS + PREFERRED_WOMEN_SLOTS:
        roster[key] = _pick_ladder_name(preferred)

    for key, (first, last) in TOURNAMENT_ONLY_PROFILES.items():
        norm = normalize_name(f"{first} {last}")
        lp = unique_ladder.get(norm)
        if lp is not None:
            # If this name already happens to exist in ladder.Player, use a unique
            # tournament-only suffix so non-ladder profiles remain ladder_player_id=None.
            comp = _ensure_tournament_only_competitor(first, f"{last} (Club)")
        else:
            comp = _ensure_tournament_only_competitor(first, last)
        roster[key] = f"{comp.first_name} {comp.last_name}".strip()

    return roster


def _build_brookside_2026_payload(
    roster: dict[str, str],
    ruleset: HandicapRuleSet,
    *,
    is_active: bool,
) -> dict:
    men_grades = {
        "antonio": "A",
        "gavin": "A",
        "paul": "B",
        "thomas": "B",
        "jon": "C",
        "ayrton": "C",
        "riley": "C",
        "tom": "C",
        "alex": "D",
        "dan": "G",
        "isaac": "G",
        "oliver": "E",
        "fernando": "TBC",
    }
    women_grades = {
        "dee": "A",
        "anjali": "C",
        "liu": "C",
        "elena": "D",
        "molly": "D",
        "sarah": "D",
        "clare": "E",
        "hannah": "E",
        "kate": "E",
        "sheila": "E",
        "maya": "TBC",
    }
    mixed_pairs = [
        (["jon", "elena"], "B"),
        (["antonio", "kate"], "A"),
        (["paul", "anjali"], "B"),
        (["tom", "molly"], "C"),
        (["oliver", "clare"], "C"),
        (["dan", "maya"], "D"),
    ]

    ratings = []
    for key, grade in men_grades.items():
        ratings.append({"category": "men", "grade": grade, "members": [roster[key]]})
    for key, grade in women_grades.items():
        ratings.append({"category": "women", "grade": grade, "members": [roster[key]]})
    for (k1, k2), grade in mixed_pairs:
        ratings.append(
            {"category": "mixed", "grade": grade, "members": [roster[k1], roster[k2]]}
        )

    def dbl_grade(g_map: dict[str, str], k1: str, k2: str) -> str:
        return combine_doubles_grade(g_map[k1], g_map[k2], ruleset)

    mens_singles_draw = {
        "slug": "mens-singles",
        "name": "Men's Singles",
        "gender_category": "men",
        "is_doubles": False,
        "draw_format": "knockout",
        "draw_size": 8,
        "is_plate": False,
        "champion_key": "ayrton",
        "runner_up_key": "gavin",
        "entrants": [
            {"key": k, "members": [roster[k]], "effective_grade": men_grades[k]}
            for k in ("alex", "isaac", "jon", "ayrton", "riley", "gavin", "dan", "thomas")
        ],
        "rounds": [
            {"round_number": 1, "name": "Quarter-Finals", "deadline_date": "2026-05-24"},
            {"round_number": 2, "name": "Semi-Finals", "deadline_date": "2026-06-07"},
            {"round_number": 3, "name": "Final", "deadline_date": "2026-06-21"},
        ],
        "matches": [
            {
                "source_key": "qf-1",
                "round_number": 1,
                "position_in_round": 1,
                "entrant_a_key": "alex",
                "entrant_b_key": "isaac",
                "winner_key": "isaac",
                "raw_score": "6-2 1-6 0-2",
                "played_at": "2026-05-12",
            },
            {
                "source_key": "qf-2",
                "round_number": 1,
                "position_in_round": 2,
                "entrant_a_key": "jon",
                "entrant_b_key": "ayrton",
                "winner_key": "ayrton",
                "raw_score": "6-7(4) 3-6",
                "played_at": "2026-05-14",
            },
            {
                "source_key": "qf-3",
                "round_number": 1,
                "position_in_round": 3,
                "entrant_a_key": "riley",
                "entrant_b_key": "gavin",
                "winner_key": "gavin",
                "raw_score": "6-3 3-6 0-2",
                "played_at": "2026-05-15",
            },
            {
                "source_key": "qf-4",
                "round_number": 1,
                "position_in_round": 4,
                "entrant_a_key": "dan",
                "entrant_b_key": "thomas",
                "winner_key": "dan",
                "outcome_type": "walkover",
                "raw_score": "Walkover",
                "played_at": "2026-05-18",
            },
            {
                "source_key": "sf-1",
                "round_number": 2,
                "position_in_round": 1,
                "entrant_a_key": "isaac",
                "entrant_b_key": "ayrton",
                "winner_key": "ayrton",
                "source_match_a_key": "qf-1",
                "source_match_b_key": "qf-2",
                "raw_score": "5-7 6-7(5)",
                "played_at": "2026-06-03",
            },
            {
                "source_key": "sf-2",
                "round_number": 2,
                "position_in_round": 2,
                "entrant_a_key": "gavin",
                "entrant_b_key": "dan",
                "winner_key": "gavin",
                "source_match_a_key": "qf-3",
                "source_match_b_key": "qf-4",
                "raw_score": "6-1 6-1",
                "played_at": "2026-06-05",
            },
            {
                "source_key": "f-1",
                "round_number": 3,
                "position_in_round": 1,
                "entrant_a_key": "ayrton",
                "entrant_b_key": "gavin",
                "winner_key": "ayrton",
                "source_match_a_key": "sf-1",
                "source_match_b_key": "sf-2",
                "raw_score": "6-4 6-3",
                "played_at": "2026-06-21",
            },
        ],
    }

    mens_plate_draw = {
        "slug": "mens-singles-plate",
        "name": "Men's Singles Plate",
        "gender_category": "men",
        "is_doubles": False,
        "draw_format": "knockout",
        "draw_size": 4,
        "is_plate": True,
        "parent_draw_slug": "mens-singles",
        "champion_key": "jon",
        "runner_up_key": "riley",
        "entrants": [
            {"key": k, "members": [roster[k]], "effective_grade": men_grades[k]}
            for k in ("alex", "jon", "riley", "oliver")
        ],
        "rounds": [
            {"round_number": 1, "name": "Semi-Finals", "deadline_date": "2026-06-10"},
            {"round_number": 2, "name": "Final", "deadline_date": "2026-06-21"},
        ],
        "matches": [
            {
                "source_key": "sf-1",
                "round_number": 1,
                "position_in_round": 1,
                "entrant_a_key": "alex",
                "entrant_b_key": "jon",
                "winner_key": "jon",
                "raw_score": "4-6 2-6",
                "played_at": "2026-06-06",
            },
            {
                "source_key": "sf-2",
                "round_number": 1,
                "position_in_round": 2,
                "entrant_a_key": "riley",
                "entrant_b_key": "oliver",
                "winner_key": "riley",
                "outcome_type": "retired",
                "raw_score": "6-3 ret",
                "played_at": "2026-06-08",
            },
            {
                "source_key": "f-1",
                "round_number": 2,
                "position_in_round": 1,
                "entrant_a_key": "jon",
                "entrant_b_key": "riley",
                "winner_key": "jon",
                "source_match_a_key": "sf-1",
                "source_match_b_key": "sf-2",
                "raw_score": "6-4 7-5",
                "played_at": "2026-06-21",
            },
        ],
    }

    womens_singles_draw = {
        "slug": "womens-singles",
        "name": "Women's Singles",
        "gender_category": "women",
        "is_doubles": False,
        "draw_format": "knockout",
        "draw_size": 8,
        "is_plate": False,
        "champion_key": "dee",
        "runner_up_key": "anjali",
        "entrants": [
            {"key": k, "members": [roster[k]], "effective_grade": women_grades[k]}
            for k in ("dee", "hannah", "elena", "maya", "anjali", "sarah", "clare", "kate")
        ],
        "rounds": [
            {"round_number": 1, "name": "Quarter-Finals", "deadline_date": "2026-05-24"},
            {"round_number": 2, "name": "Semi-Finals", "deadline_date": "2026-06-07"},
            {"round_number": 3, "name": "Final", "deadline_date": "2026-06-21"},
        ],
        "matches": [
            {
                "source_key": "qf-1",
                "round_number": 1,
                "position_in_round": 1,
                "entrant_a_key": "dee",
                "entrant_b_key": "hannah",
                "winner_key": "dee",
                "raw_score": "6-2 6-1",
                "played_at": "2026-05-14",
            },
            {
                "source_key": "qf-2",
                "round_number": 1,
                "position_in_round": 2,
                "entrant_a_key": "elena",
                "entrant_b_key": "maya",
                "winner_key": "elena",
                "raw_score": "6-4 6-3",
                "played_at": "2026-05-17",
            },
            {
                "source_key": "qf-3",
                "round_number": 1,
                "position_in_round": 3,
                "entrant_a_key": "anjali",
                "entrant_b_key": "sarah",
                "winner_key": "anjali",
                "raw_score": "6-3 7-5",
                "played_at": "2026-05-18",
            },
            {
                "source_key": "qf-4",
                "round_number": 1,
                "position_in_round": 4,
                "entrant_a_key": "clare",
                "entrant_b_key": "kate",
                "winner_key": "clare",
                "raw_score": "7-5 6-4",
                "played_at": "2026-05-20",
            },
            {
                "source_key": "sf-1",
                "round_number": 2,
                "position_in_round": 1,
                "entrant_a_key": "dee",
                "entrant_b_key": "elena",
                "winner_key": "dee",
                "source_match_a_key": "qf-1",
                "source_match_b_key": "qf-2",
                "raw_score": "6-1 6-2",
                "played_at": "2026-06-04",
            },
            {
                "source_key": "sf-2",
                "round_number": 2,
                "position_in_round": 2,
                "entrant_a_key": "anjali",
                "entrant_b_key": "clare",
                "winner_key": "anjali",
                "source_match_a_key": "qf-3",
                "source_match_b_key": "qf-4",
                "raw_score": "6-4 6-4",
                "played_at": "2026-06-06",
            },
            {
                "source_key": "f-1",
                "round_number": 3,
                "position_in_round": 1,
                "entrant_a_key": "dee",
                "entrant_b_key": "anjali",
                "winner_key": "dee",
                "source_match_a_key": "sf-1",
                "source_match_b_key": "sf-2",
                "raw_score": "6-3 6-2",
                "played_at": "2026-06-21",
            },
        ],
    }

    mens_doubles_draw = {
        "slug": "mens-doubles",
        "name": "Men's Doubles",
        "gender_category": "men",
        "is_doubles": True,
        "draw_format": "knockout",
        "draw_size": 4,
        "is_plate": False,
        "champion_key": "md1",
        "runner_up_key": "md3",
        "entrants": [
            {
                "key": "md1",
                "members": [roster["paul"], roster["oliver"]],
                "effective_grade": dbl_grade(men_grades, "paul", "oliver"),
            },
            {
                "key": "md2",
                "members": [roster["jon"], roster["dan"]],
                "effective_grade": dbl_grade(men_grades, "jon", "dan"),
            },
            {
                "key": "md3",
                "members": [roster["antonio"], roster["alex"]],
                "effective_grade": dbl_grade(men_grades, "antonio", "alex"),
            },
            {
                "key": "md4",
                "members": [roster["tom"], roster["isaac"]],
                "effective_grade": dbl_grade(men_grades, "tom", "isaac"),
            },
        ],
        "rounds": [
            {"round_number": 1, "name": "Semi-Finals", "deadline_date": "2026-06-07"},
            {"round_number": 2, "name": "Final", "deadline_date": "2026-06-21"},
        ],
        "matches": [
            {
                "source_key": "sf-1",
                "round_number": 1,
                "position_in_round": 1,
                "entrant_a_key": "md1",
                "entrant_b_key": "md2",
                "winner_key": "md1",
                "raw_score": "6-4 6-3",
                "played_at": "2026-06-02",
            },
            {
                "source_key": "sf-2",
                "round_number": 1,
                "position_in_round": 2,
                "entrant_a_key": "md3",
                "entrant_b_key": "md4",
                "winner_key": "md3",
                "raw_score": "6-2 7-5",
                "played_at": "2026-06-04",
            },
            {
                "source_key": "f-1",
                "round_number": 2,
                "position_in_round": 1,
                "entrant_a_key": "md1",
                "entrant_b_key": "md3",
                "winner_key": "md1",
                "source_match_a_key": "sf-1",
                "source_match_b_key": "sf-2",
                "raw_score": "6-4 3-6 2-0",
                "played_at": "2026-06-21",
            },
        ],
    }

    womens_doubles_draw = {
        "slug": "womens-doubles",
        "name": "Women's Doubles",
        "gender_category": "women",
        "is_doubles": True,
        "draw_format": "knockout",
        "draw_size": 4,
        "is_plate": False,
        "champion_key": "wd1",
        "runner_up_key": "wd3",
        "entrants": [
            {
                "key": "wd1",
                "members": [roster["dee"], roster["clare"]],
                "effective_grade": dbl_grade(women_grades, "dee", "clare"),
            },
            {
                "key": "wd2",
                "members": [roster["anjali"], roster["hannah"]],
                "effective_grade": dbl_grade(women_grades, "anjali", "hannah"),
            },
            {
                "key": "wd3",
                "members": [roster["liu"], roster["sarah"]],
                "effective_grade": dbl_grade(women_grades, "liu", "sarah"),
            },
            {
                "key": "wd4",
                "members": [roster["elena"], roster["kate"]],
                "effective_grade": dbl_grade(women_grades, "elena", "kate"),
            },
        ],
        "rounds": [
            {"round_number": 1, "name": "Semi-Finals", "deadline_date": "2026-06-07"},
            {"round_number": 2, "name": "Final", "deadline_date": "2026-06-21"},
        ],
        "matches": [
            {
                "source_key": "sf-1",
                "round_number": 1,
                "position_in_round": 1,
                "entrant_a_key": "wd1",
                "entrant_b_key": "wd2",
                "winner_key": "wd1",
                "raw_score": "6-3 6-4",
                "played_at": "2026-06-03",
            },
            {
                "source_key": "sf-2",
                "round_number": 1,
                "position_in_round": 2,
                "entrant_a_key": "wd3",
                "entrant_b_key": "wd4",
                "winner_key": "wd3",
                "raw_score": "7-6(3) 6-4",
                "played_at": "2026-06-05",
            },
            {
                "source_key": "f-1",
                "round_number": 2,
                "position_in_round": 1,
                "entrant_a_key": "wd1",
                "entrant_b_key": "wd3",
                "winner_key": "wd1",
                "source_match_a_key": "sf-1",
                "source_match_b_key": "sf-2",
                "raw_score": "6-2 6-4",
                "played_at": "2026-06-21",
            },
        ],
    }

    mixed_doubles_draw = {
        "slug": "mixed-doubles",
        "name": "Mixed Doubles",
        "gender_category": "mixed",
        "is_doubles": True,
        "draw_format": "knockout",
        "draw_size": 4,
        "is_plate": False,
        "champion_key": "mx1",
        "runner_up_key": "mx3",
        "entrants": [
            {
                "key": "mx1",
                "members": [roster["jon"], roster["elena"]],
                "effective_grade": "B",
            },
            {
                "key": "mx2",
                "members": [roster["tom"], roster["molly"]],
                "effective_grade": "C",
            },
            {
                "key": "mx3",
                "members": [roster["antonio"], roster["kate"]],
                "effective_grade": "A",
            },
            {
                "key": "mx4",
                "members": [roster["oliver"], roster["clare"]],
                "effective_grade": "C",
            },
        ],
        "rounds": [
            {"round_number": 1, "name": "Semi-Finals", "deadline_date": "2026-06-07"},
            {"round_number": 2, "name": "Final", "deadline_date": "2026-06-21"},
        ],
        "matches": [
            {
                "source_key": "sf-1",
                "round_number": 1,
                "position_in_round": 1,
                "entrant_a_key": "mx1",
                "entrant_b_key": "mx2",
                "winner_key": "mx1",
                "raw_score": "6-4 6-2",
                "played_at": "2026-06-02",
            },
            {
                "source_key": "sf-2",
                "round_number": 1,
                "position_in_round": 2,
                "entrant_a_key": "mx3",
                "entrant_b_key": "mx4",
                "winner_key": "mx3",
                "raw_score": "6-3 6-4",
                "played_at": "2026-06-05",
            },
            {
                "source_key": "f-1",
                "round_number": 2,
                "position_in_round": 1,
                "entrant_a_key": "mx1",
                "entrant_b_key": "mx3",
                "winner_key": None,
                "source_match_a_key": "sf-1",
                "source_match_b_key": "sf-2",
                "outcome_type": "unplayed",
                "raw_score": "",
            }
            if is_active
            else {
                "source_key": "f-1",
                "round_number": 2,
                "position_in_round": 1,
                "entrant_a_key": "mx1",
                "entrant_b_key": "mx3",
                "winner_key": "mx1",
                "source_match_a_key": "sf-1",
                "source_match_b_key": "sf-2",
                "raw_score": "6-4 7-6(5)",
                "played_at": "2026-06-21",
            },
        ],
    }
    if is_active:
        mixed_doubles_draw["champion_key"] = None
        mixed_doubles_draw["runner_up_key"] = None

    return {
        "competition": {
            "slug": "brookside-handicap",
            "name": "Brookside",
            "description": "Highgate's annual graded handicap singles and doubles tournament.",
            "competition_type": "handicap",
            "accent_color": "#8f3a24",
        },
        "edition": {
            "year": 2026,
            "slug": "2026",
            "name": "Brookside 2026",
            "start_date": "2026-04-20",
            "end_date": "2026-06-21",
            "finals_date": "2026-06-21",
            "status": "active" if is_active else "completed",
            "is_public": True,
            "handicap_ruleset_year": 2026,
        },
        "ratings": ratings,
        "draws": [
            mens_singles_draw,
            mens_plate_draw,
            womens_singles_draw,
            mens_doubles_draw,
            womens_doubles_draw,
            mixed_doubles_draw,
        ],
    }


def _build_brookside_2025_payload(roster: dict[str, str]) -> dict:
    # Shift several ratings from 2026 so multi-year profile history is realistic.
    men_2025 = {
        "antonio": "A",
        "gavin": "B",
        "paul": "B",
        "jon": "D",
        "ayrton": "D",
        "riley": "D",
        "alex": "E",
        "dan": "H",
        "isaac": "H",
        "oliver": "F",
    }
    women_2025 = {
        "dee": "B",
        "anjali": "C",
        "elena": "E",
        "molly": "E",
        "sarah": "D",
        "clare": "F",
        "kate": "E",
        "sheila": "F",
    }
    ratings = [
        {"category": "men", "grade": grade, "members": [roster[key]]}
        for key, grade in men_2025.items()
    ]
    ratings.append(
        {
            "category": "men",
            "grade": "C",
            "members": ["Archived Member"],
            "external_ids": [ANONYMIZED_EXT_ID],
        }
    )
    ratings.extend(
        {"category": "women", "grade": grade, "members": [roster[key]]}
        for key, grade in women_2025.items()
    )
    ratings.extend(
        [
            {"category": "mixed", "grade": "C", "members": [roster["jon"], roster["elena"]]},
            {"category": "mixed", "grade": "B", "members": [roster["antonio"], roster["kate"]]},
            {"category": "mixed", "grade": "C", "members": [roster["paul"], roster["anjali"]]},
            {"category": "mixed", "grade": "D", "members": [roster["oliver"], roster["clare"]]},
        ]
    )

    mens_main = {
        "slug": "mens-singles",
        "name": "Men's Singles",
        "gender_category": "men",
        "is_doubles": False,
        "draw_format": "knockout",
        "draw_size": 8,
        "is_plate": False,
        "champion_key": "paul",
        "runner_up_key": "jon",
        "entrants": [
            {"key": "paul", "members": [roster["paul"]], "effective_grade": men_2025["paul"]},
            {"key": "arthur", "members": [UNLINKED_HISTORICAL_NAME], "effective_grade": "F"},
            {
                "key": "anon",
                "members": ["Archived Member"],
                "external_ids": [ANONYMIZED_EXT_ID],
                "effective_grade": "C",
            },
            {"key": "riley", "members": [roster["riley"]], "effective_grade": men_2025["riley"]},
            {"key": "jon", "members": [roster["jon"]], "effective_grade": men_2025["jon"]},
            {"key": "alex", "members": [roster["alex"]], "effective_grade": men_2025["alex"]},
            {"key": "gavin", "members": [roster["gavin"]], "effective_grade": men_2025["gavin"]},
            {"key": "dan", "members": [roster["dan"]], "effective_grade": men_2025["dan"]},
        ],
        "rounds": [
            {"round_number": 1, "name": "Quarter-Finals", "deadline_date": "2025-05-25"},
            {"round_number": 2, "name": "Semi-Finals", "deadline_date": "2025-06-08"},
            {"round_number": 3, "name": "Final", "deadline_date": "2025-06-22"},
        ],
        "matches": [
            {
                "source_key": "qf-1",
                "round_number": 1,
                "position_in_round": 1,
                "entrant_a_key": "paul",
                "entrant_b_key": "arthur",
                "winner_key": "paul",
                "raw_score": "6-2 6-3",
                "played_at": "2025-05-14",
            },
            {
                "source_key": "qf-2",
                "round_number": 1,
                "position_in_round": 2,
                "entrant_a_key": "anon",
                "entrant_b_key": "riley",
                "winner_key": "anon",
                "raw_score": "6-4 7-5",
                "played_at": "2025-05-16",
            },
            {
                "source_key": "qf-3",
                "round_number": 1,
                "position_in_round": 3,
                "entrant_a_key": "jon",
                "entrant_b_key": "alex",
                "winner_key": "jon",
                "raw_score": "6-3 6-4",
                "played_at": "2025-05-17",
            },
            {
                "source_key": "qf-4",
                "round_number": 1,
                "position_in_round": 4,
                "entrant_a_key": "gavin",
                "entrant_b_key": "dan",
                "winner_key": "gavin",
                "raw_score": "6-1 6-2",
                "played_at": "2025-05-19",
            },
            {
                "source_key": "sf-1",
                "round_number": 2,
                "position_in_round": 1,
                "entrant_a_key": "paul",
                "entrant_b_key": "anon",
                "winner_key": "paul",
                "source_match_a_key": "qf-1",
                "source_match_b_key": "qf-2",
                "raw_score": "6-3 7-6(4)",
                "played_at": "2025-06-02",
            },
            {
                "source_key": "sf-2",
                "round_number": 2,
                "position_in_round": 2,
                "entrant_a_key": "jon",
                "entrant_b_key": "gavin",
                "winner_key": "jon",
                "source_match_a_key": "qf-3",
                "source_match_b_key": "qf-4",
                "raw_score": "7-5 6-4",
                "played_at": "2025-06-05",
            },
            {
                "source_key": "f-1",
                "round_number": 3,
                "position_in_round": 1,
                "entrant_a_key": "paul",
                "entrant_b_key": "jon",
                "winner_key": "paul",
                "source_match_a_key": "sf-1",
                "source_match_b_key": "sf-2",
                "raw_score": "6-4 6-2",
                "played_at": "2025-06-22",
            },
        ],
    }

    mens_plate = {
        "slug": "mens-singles-plate",
        "name": "Men's Singles Plate",
        "gender_category": "men",
        "is_doubles": False,
        "draw_format": "knockout",
        "draw_size": 4,
        "is_plate": True,
        "parent_draw_slug": "mens-singles",
        "champion_key": "riley",
        "runner_up_key": "alex",
        "entrants": [
            {"key": "arthur", "members": [UNLINKED_HISTORICAL_NAME], "effective_grade": "F"},
            {"key": "riley", "members": [roster["riley"]], "effective_grade": men_2025["riley"]},
            {"key": "alex", "members": [roster["alex"]], "effective_grade": men_2025["alex"]},
            {"key": "dan", "members": [roster["dan"]], "effective_grade": men_2025["dan"]},
        ],
        "rounds": [
            {"round_number": 1, "name": "Semi-Finals", "deadline_date": "2025-06-11"},
            {"round_number": 2, "name": "Final", "deadline_date": "2025-06-22"},
        ],
        "matches": [
            {
                "source_key": "sf-1",
                "round_number": 1,
                "position_in_round": 1,
                "entrant_a_key": "arthur",
                "entrant_b_key": "riley",
                "winner_key": "riley",
                "raw_score": "3-6 4-6",
                "played_at": "2025-06-07",
            },
            {
                "source_key": "sf-2",
                "round_number": 1,
                "position_in_round": 2,
                "entrant_a_key": "alex",
                "entrant_b_key": "dan",
                "winner_key": "alex",
                "raw_score": "6-2 6-4",
                "played_at": "2025-06-08",
            },
            {
                "source_key": "f-1",
                "round_number": 2,
                "position_in_round": 1,
                "entrant_a_key": "riley",
                "entrant_b_key": "alex",
                "winner_key": "riley",
                "source_match_a_key": "sf-1",
                "source_match_b_key": "sf-2",
                "raw_score": "6-3 6-4",
                "played_at": "2025-06-22",
            },
        ],
    }

    womens_singles = {
        "slug": "womens-singles",
        "name": "Women's Singles",
        "gender_category": "women",
        "is_doubles": False,
        "draw_format": "knockout",
        "draw_size": 4,
        "is_plate": False,
        "champion_key": "anjali",
        "runner_up_key": "elena",
        "entrants": [
            {"key": k, "members": [roster[k]], "effective_grade": women_2025[k]}
            for k in ("anjali", "sarah", "elena", "clare")
        ],
        "rounds": [
            {"round_number": 1, "name": "Semi-Finals", "deadline_date": "2025-06-08"},
            {"round_number": 2, "name": "Final", "deadline_date": "2025-06-22"},
        ],
        "matches": [
            {
                "source_key": "sf-1",
                "round_number": 1,
                "position_in_round": 1,
                "entrant_a_key": "anjali",
                "entrant_b_key": "sarah",
                "winner_key": "anjali",
                "raw_score": "6-2 6-4",
                "played_at": "2025-06-03",
            },
            {
                "source_key": "sf-2",
                "round_number": 1,
                "position_in_round": 2,
                "entrant_a_key": "elena",
                "entrant_b_key": "clare",
                "winner_key": "elena",
                "raw_score": "6-4 7-5",
                "played_at": "2025-06-05",
            },
            {
                "source_key": "f-1",
                "round_number": 2,
                "position_in_round": 1,
                "entrant_a_key": "anjali",
                "entrant_b_key": "elena",
                "winner_key": "anjali",
                "source_match_a_key": "sf-1",
                "source_match_b_key": "sf-2",
                "raw_score": "6-4 6-3",
                "played_at": "2025-06-22",
            },
        ],
    }

    mixed_doubles = {
        "slug": "mixed-doubles",
        "name": "Mixed Doubles",
        "gender_category": "mixed",
        "is_doubles": True,
        "draw_format": "knockout",
        "draw_size": 4,
        "is_plate": False,
        "champion_key": "mx_antonio",
        "runner_up_key": "mx_jon",
        "entrants": [
            {"key": "mx_antonio", "members": [roster["antonio"], roster["kate"]], "effective_grade": "B"},
            {"key": "mx_paul", "members": [roster["paul"], roster["anjali"]], "effective_grade": "C"},
            {"key": "mx_jon", "members": [roster["jon"], roster["elena"]], "effective_grade": "C"},
            {"key": "mx_oliver", "members": [roster["oliver"], roster["clare"]], "effective_grade": "D"},
        ],
        "rounds": [
            {"round_number": 1, "name": "Semi-Finals", "deadline_date": "2025-06-08"},
            {"round_number": 2, "name": "Final", "deadline_date": "2025-06-22"},
        ],
        "matches": [
            {
                "source_key": "sf-1",
                "round_number": 1,
                "position_in_round": 1,
                "entrant_a_key": "mx_antonio",
                "entrant_b_key": "mx_paul",
                "winner_key": "mx_antonio",
                "raw_score": "6-3 6-4",
                "played_at": "2025-06-04",
            },
            {
                "source_key": "sf-2",
                "round_number": 1,
                "position_in_round": 2,
                "entrant_a_key": "mx_jon",
                "entrant_b_key": "mx_oliver",
                "winner_key": "mx_jon",
                "raw_score": "6-4 6-2",
                "played_at": "2025-06-06",
            },
            {
                "source_key": "f-1",
                "round_number": 2,
                "position_in_round": 1,
                "entrant_a_key": "mx_antonio",
                "entrant_b_key": "mx_jon",
                "winner_key": "mx_antonio",
                "source_match_a_key": "sf-1",
                "source_match_b_key": "sf-2",
                "raw_score": "6-4 4-6 2-0",
                "played_at": "2025-06-22",
            },
        ],
    }

    return {
        "competition": {
            "slug": "brookside-handicap",
            "name": "Brookside",
            "description": "Highgate's annual graded handicap singles and doubles tournament.",
            "competition_type": "handicap",
            "accent_color": "#8f3a24",
        },
        "edition": {
            "year": 2025,
            "slug": "2025",
            "name": "Brookside 2025",
            "start_date": "2025-04-21",
            "end_date": "2025-06-22",
            "finals_date": "2025-06-22",
            "status": "completed",
            "is_public": True,
            "handicap_ruleset_year": 2026,
        },
        "ratings": ratings,
        "draws": [mens_main, mens_plate, womens_singles, mixed_doubles],
    }


def _build_brookside_roh_payload(
    year: int,
    finals_date: str,
    roster: dict[str, str],
    *,
    include_unlinked_mens_ru: bool = False,
) -> dict:
    mens_ru = (
        {"key": "ru", "members": [UNLINKED_HISTORICAL_NAME], "effective_grade": "D"}
        if include_unlinked_mens_ru
        else {"key": "ru", "members": [roster["paul"]], "effective_grade": "B"}
    )
    draws = [
        {
            "slug": "mens-singles",
            "name": "Men's Singles",
            "gender_category": "men",
            "is_doubles": False,
            "draw_format": "knockout",
            "draw_size": 16,
            "is_plate": False,
            "champion_key": "champ",
            "runner_up_key": "ru",
            "entrants": [
                {"key": "champ", "members": [roster["antonio" if year == 2024 else "gavin"]], "effective_grade": "A"},
                mens_ru,
            ],
            "rounds": [],
            "matches": [],
        },
        {
            "slug": "womens-singles",
            "name": "Women's Singles",
            "gender_category": "women",
            "is_doubles": False,
            "draw_format": "knockout",
            "draw_size": 16,
            "is_plate": False,
            "champion_key": "champ",
            "runner_up_key": "ru",
            "entrants": [
                {"key": "champ", "members": [roster["dee" if year == 2024 else "kate"]], "effective_grade": "A"},
                {"key": "ru", "members": [roster["liu" if year == 2024 else "sheila"]], "effective_grade": "C"},
            ],
            "rounds": [],
            "matches": [],
        },
    ]
    if year == 2024:
        draws.append(
            {
                "slug": "mixed-doubles",
                "name": "Mixed Doubles",
                "gender_category": "mixed",
                "is_doubles": True,
                "draw_format": "knockout",
                "draw_size": 16,
                "is_plate": False,
                "champion_key": "champ",
                "runner_up_key": "ru",
                "entrants": [
                    {"key": "champ", "members": [roster["jon"], roster["elena"]], "effective_grade": "C"},
                    {"key": "ru", "members": [roster["tom"], roster["molly"]], "effective_grade": "C"},
                ],
                "rounds": [],
                "matches": [],
            }
        )

    return {
        "competition": {
            "slug": "brookside-handicap",
            "name": "Brookside",
            "description": "Highgate's annual graded handicap singles and doubles tournament.",
            "competition_type": "handicap",
            "accent_color": "#8f3a24",
        },
        "edition": {
            "year": year,
            "slug": str(year),
            "name": f"Brookside {year}",
            "finals_date": finals_date,
            "status": "archived",
            "is_public": True,
            "handicap_ruleset_year": None,
        },
        "ratings": [],
        "draws": draws,
    }


def _build_summer_2026_payload(roster: dict[str, str]) -> dict:
    mens_singles = {
        "slug": "mens-singles",
        "name": "Men's Singles",
        "gender_category": "men",
        "is_doubles": False,
        "draw_format": "knockout",
        "draw_size": 8,
        "is_plate": False,
        "champion_key": "antonio",
        "runner_up_key": "gavin",
        "entrants": [
            {"key": "antonio", "members": [roster["antonio"]], "seed": 1},
            {"key": "bye-1", "is_bye": True, "raw_label": "BYE"},
            {"key": "jon", "members": [roster["jon"]], "seed": 4},
            {"key": "tom", "members": [roster["tom"]]},
            {"key": "paul", "members": [roster["paul"]], "seed": 3},
            {"key": "riley", "members": [roster["riley"]]},
            {"key": "ayrton", "members": [roster["ayrton"]]},
            {"key": "gavin", "members": [roster["gavin"]], "seed": 2},
        ],
        "rounds": [
            {"round_number": 1, "name": "Quarter-Finals", "deadline_date": "2026-06-21"},
            {"round_number": 2, "name": "Semi-Finals", "deadline_date": "2026-07-05"},
            {"round_number": 3, "name": "Final", "deadline_date": "2026-07-19"},
        ],
        "matches": [
            {
                "source_key": "qf-1",
                "round_number": 1,
                "position_in_round": 1,
                "entrant_a_key": "antonio",
                "entrant_b_key": "bye-1",
                "winner_key": "antonio",
                "outcome_type": "bye",
            },
            {
                "source_key": "qf-2",
                "round_number": 1,
                "position_in_round": 2,
                "entrant_a_key": "jon",
                "entrant_b_key": "tom",
                "winner_key": "jon",
                "raw_score": "6-4 6-3",
                "played_at": "2026-06-18",
            },
            {
                "source_key": "qf-3",
                "round_number": 1,
                "position_in_round": 3,
                "entrant_a_key": "paul",
                "entrant_b_key": "riley",
                "winner_key": "paul",
                "raw_score": "6-2 6-1",
                "played_at": "2026-06-19",
            },
            {
                "source_key": "qf-4",
                "round_number": 1,
                "position_in_round": 4,
                "entrant_a_key": "ayrton",
                "entrant_b_key": "gavin",
                "winner_key": "gavin",
                "raw_score": "3-6 4-6",
                "played_at": "2026-06-20",
            },
            {
                "source_key": "sf-1",
                "round_number": 2,
                "position_in_round": 1,
                "entrant_a_key": "antonio",
                "entrant_b_key": "jon",
                "winner_key": "antonio",
                "source_match_a_key": "qf-1",
                "source_match_b_key": "qf-2",
                "raw_score": "6-2 6-4",
                "played_at": "2026-07-02",
            },
            {
                "source_key": "sf-2",
                "round_number": 2,
                "position_in_round": 2,
                "entrant_a_key": "paul",
                "entrant_b_key": "gavin",
                "winner_key": "gavin",
                "source_match_a_key": "qf-3",
                "source_match_b_key": "qf-4",
                "raw_score": "4-6 6-7(4)",
                "played_at": "2026-07-04",
            },
            {
                "source_key": "f-1",
                "round_number": 3,
                "position_in_round": 1,
                "entrant_a_key": "antonio",
                "entrant_b_key": "gavin",
                "winner_key": "antonio",
                "source_match_a_key": "sf-1",
                "source_match_b_key": "sf-2",
                "raw_score": "6-3 7-5",
                "played_at": "2026-07-19",
            },
        ],
    }

    womens_singles = {
        "slug": "womens-singles",
        "name": "Women's Singles",
        "gender_category": "women",
        "is_doubles": False,
        "draw_format": "knockout",
        "draw_size": 4,
        "is_plate": False,
        "champion_key": "dee",
        "runner_up_key": "anjali",
        "entrants": [
            {"key": "dee", "members": [roster["dee"]], "seed": 1},
            {"key": "elena", "members": [roster["elena"]]},
            {"key": "liu", "members": [roster["liu"]]},
            {"key": "anjali", "members": [roster["anjali"]], "seed": 2},
        ],
        "rounds": [
            {"round_number": 1, "name": "Semi-Finals", "deadline_date": "2026-07-05"},
            {"round_number": 2, "name": "Final", "deadline_date": "2026-07-19"},
        ],
        "matches": [
            {
                "source_key": "sf-1",
                "round_number": 1,
                "position_in_round": 1,
                "entrant_a_key": "dee",
                "entrant_b_key": "elena",
                "winner_key": "dee",
                "raw_score": "6-1 6-3",
                "played_at": "2026-07-01",
            },
            {
                "source_key": "sf-2",
                "round_number": 1,
                "position_in_round": 2,
                "entrant_a_key": "liu",
                "entrant_b_key": "anjali",
                "winner_key": "anjali",
                "raw_score": "4-6 3-6",
                "played_at": "2026-07-03",
            },
            {
                "source_key": "f-1",
                "round_number": 2,
                "position_in_round": 1,
                "entrant_a_key": "dee",
                "entrant_b_key": "anjali",
                "winner_key": "dee",
                "source_match_a_key": "sf-1",
                "source_match_b_key": "sf-2",
                "raw_score": "6-4 6-2",
                "played_at": "2026-07-19",
            },
        ],
    }

    mens_doubles = {
        "slug": "mens-doubles",
        "name": "Men's Doubles",
        "gender_category": "men",
        "is_doubles": True,
        "draw_format": "knockout",
        "draw_size": 4,
        "is_plate": False,
        "champion_key": "md1",
        "runner_up_key": "md2",
        "entrants": [
            {"key": "md1", "members": [roster["antonio"], roster["paul"]], "seed": 1},
            {"key": "md3", "members": [roster["jon"], roster["tom"]]},
            {"key": "md4", "members": [roster["riley"], roster["alex"]]},
            {"key": "md2", "members": [roster["gavin"], roster["thomas"]], "seed": 2},
        ],
        "rounds": [
            {"round_number": 1, "name": "Semi-Finals", "deadline_date": "2026-07-05"},
            {"round_number": 2, "name": "Final", "deadline_date": "2026-07-19"},
        ],
        "matches": [
            {
                "source_key": "sf-1",
                "round_number": 1,
                "position_in_round": 1,
                "entrant_a_key": "md1",
                "entrant_b_key": "md3",
                "winner_key": "md1",
                "raw_score": "6-3 6-4",
                "played_at": "2026-07-02",
            },
            {
                "source_key": "sf-2",
                "round_number": 1,
                "position_in_round": 2,
                "entrant_a_key": "md4",
                "entrant_b_key": "md2",
                "winner_key": "md2",
                "raw_score": "2-6 4-6",
                "played_at": "2026-07-04",
            },
            {
                "source_key": "f-1",
                "round_number": 2,
                "position_in_round": 1,
                "entrant_a_key": "md1",
                "entrant_b_key": "md2",
                "winner_key": "md1",
                "source_match_a_key": "sf-1",
                "source_match_b_key": "sf-2",
                "raw_score": "7-6(5) 6-4",
                "played_at": "2026-07-19",
            },
        ],
    }

    womens_doubles = {
        "slug": "womens-doubles",
        "name": "Women's Doubles",
        "gender_category": "women",
        "is_doubles": True,
        "draw_format": "knockout",
        "draw_size": 4,
        "is_plate": False,
        "champion_key": "wd1",
        "runner_up_key": "wd2",
        "entrants": [
            {"key": "wd1", "members": [roster["dee"], roster["kate"]], "seed": 1},
            {"key": "wd3", "members": [roster["elena"], roster["molly"]]},
            {"key": "wd4", "members": [roster["sarah"], roster["hannah"]]},
            {"key": "wd2", "members": [roster["anjali"], roster["liu"]], "seed": 2},
        ],
        "rounds": [
            {"round_number": 1, "name": "Semi-Finals", "deadline_date": "2026-07-05"},
            {"round_number": 2, "name": "Final", "deadline_date": "2026-07-19"},
        ],
        "matches": [
            {
                "source_key": "sf-1",
                "round_number": 1,
                "position_in_round": 1,
                "entrant_a_key": "wd1",
                "entrant_b_key": "wd3",
                "winner_key": "wd1",
                "raw_score": "6-2 6-3",
                "played_at": "2026-07-01",
            },
            {
                "source_key": "sf-2",
                "round_number": 1,
                "position_in_round": 2,
                "entrant_a_key": "wd4",
                "entrant_b_key": "wd2",
                "winner_key": "wd2",
                "raw_score": "4-6 3-6",
                "played_at": "2026-07-04",
            },
            {
                "source_key": "f-1",
                "round_number": 2,
                "position_in_round": 1,
                "entrant_a_key": "wd1",
                "entrant_b_key": "wd2",
                "winner_key": "wd1",
                "source_match_a_key": "sf-1",
                "source_match_b_key": "sf-2",
                "raw_score": "6-4 7-5",
                "played_at": "2026-07-19",
            },
        ],
    }

    return {
        "competition": {
            "slug": "summer-club-champs",
            "name": "Summer Championships",
            "description": "Highgate's open club championships culminating on Finals Day.",
            "competition_type": "championship",
            "accent_color": "#184a2c",
        },
        "edition": {
            "year": 2026,
            "slug": "2026",
            "name": "Summer Championships 2026",
            "start_date": "2026-06-01",
            "end_date": "2026-07-19",
            "finals_date": "2026-07-19",
            "status": "completed",
            "is_public": True,
            "handicap_ruleset_year": None,
        },
        "ratings": [],
        "draws": [mens_singles, womens_singles, mens_doubles, womens_doubles],
    }


def _build_summer_roh_payload(
    year: int, finals_date: str, roster: dict[str, str]
) -> dict:
    draws = [
        {
            "slug": "mens-singles",
            "name": "Men's Singles",
            "gender_category": "men",
            "is_doubles": False,
            "draw_format": "knockout",
            "draw_size": 16,
            "is_plate": False,
            "champion_key": "champ",
            "runner_up_key": "ru",
            "entrants": [
                {"key": "champ", "members": [roster["gavin" if year == 2025 else "antonio"]], "seed": 1},
                {"key": "ru", "members": [roster["paul" if year == 2025 else "jon"]], "seed": 2},
            ],
            "rounds": [],
            "matches": [],
        },
        {
            "slug": "womens-singles",
            "name": "Women's Singles",
            "gender_category": "women",
            "is_doubles": False,
            "draw_format": "knockout",
            "draw_size": 16,
            "is_plate": False,
            "champion_key": "champ",
            "runner_up_key": "ru",
            "entrants": [
                {"key": "champ", "members": [roster["dee"]], "seed": 1},
                {"key": "ru", "members": [roster["anjali" if year == 2025 else "kate"]], "seed": 2},
            ],
            "rounds": [],
            "matches": [],
        },
    ]
    if year == 2025:
        draws.extend(
            [
                {
                    "slug": "mens-doubles",
                    "name": "Men's Doubles",
                    "gender_category": "men",
                    "is_doubles": True,
                    "draw_format": "knockout",
                    "draw_size": 8,
                    "is_plate": False,
                    "champion_key": "champ",
                    "runner_up_key": "ru",
                    "entrants": [
                        {"key": "champ", "members": [roster["antonio"], roster["paul"]], "seed": 1},
                        {"key": "ru", "members": [roster["jon"], roster["riley"]], "seed": 2},
                    ],
                    "rounds": [],
                    "matches": [],
                },
                {
                    "slug": "womens-doubles",
                    "name": "Women's Doubles",
                    "gender_category": "women",
                    "is_doubles": True,
                    "draw_format": "knockout",
                    "draw_size": 8,
                    "is_plate": False,
                    "champion_key": "champ",
                    "runner_up_key": "ru",
                    "entrants": [
                        {"key": "champ", "members": [roster["dee"], roster["kate"]], "seed": 1},
                        {"key": "ru", "members": [roster["elena"], roster["sarah"]], "seed": 2},
                    ],
                    "rounds": [],
                    "matches": [],
                },
            ]
        )

    return {
        "competition": {
            "slug": "summer-club-champs",
            "name": "Summer Championships",
            "description": "Highgate's open club championships culminating on Finals Day.",
            "competition_type": "championship",
            "accent_color": "#184a2c",
        },
        "edition": {
            "year": year,
            "slug": str(year),
            "name": f"Summer Championships {year}",
            "finals_date": finals_date,
            "status": "archived",
            "is_public": True,
            "handicap_ruleset_year": None,
        },
        "ratings": [],
        "draws": draws,
    }


class Command(BaseCommand):
    help = (
        "Idempotently seed multi-year Summer Championships & Brookside dev data "
        "via CanonicalJSONProvider (only when DEBUG=True unless --force is supplied)."
    )

    def add_arguments(self, parser):
        parser.add_argument(
            "--force",
            action="store_true",
            default=False,
            help="Allow seeding even when settings.DEBUG is False.",
        )
        parser.add_argument(
            "--off-season",
            action="store_true",
            default=False,
            help="Mark all seeded editions completed/archived (no active tournament banner).",
        )

    def handle(self, *args, **options):
        if not settings.DEBUG and not options["force"]:
            self.stdout.write(
                self.style.WARNING(
                    "Skipping seed_competitions_dev because settings.DEBUG is False. "
                    "Pass --force to override in a non-debug environment."
                )
            )
            return

        ruleset = HandicapRuleSet.objects.filter(year=2026).first()
        if ruleset is None:
            call_command("seed_brookside_rulesets", stdout=self.stdout)
            ruleset = HandicapRuleSet.objects.get(year=2026)

        _ensure_anonymized_competitor()
        roster = _resolve_roster()
        provider = CanonicalJSONProvider()
        is_active_2026 = not bool(options["off_season"])

        has_real_import_2026 = (
            ImportRun.objects.filter(
                edition__competition__slug="brookside-handicap",
                edition__year=2026,
                dry_run=False,
                status=ImportRun.Status.SUCCEEDED,
            )
            .exclude(source_ref="seed_competitions_dev")
            .exists()
        )

        payloads: list[dict] = []
        if has_real_import_2026:
            self.stdout.write(
                self.style.WARNING(
                    "Preserving existing Brookside 2026 import (skipping 2026 dev seed)."
                )
            )
        else:
            payloads.append(
                _build_brookside_2026_payload(roster, ruleset, is_active=is_active_2026)
            )

        payloads.extend(
            [
                _build_brookside_2025_payload(roster),
                _build_brookside_roh_payload(2024, "2024-06-23", roster),
                _build_brookside_roh_payload(
                    2023, "2023-06-18", roster, include_unlinked_mens_ru=True
                ),
                _build_summer_2026_payload(roster),
                _build_summer_roh_payload(2025, "2025-07-20", roster),
                _build_summer_roh_payload(2024, "2024-07-21", roster),
            ]
        )

        for raw_payload in payloads:
            canonical = provider.load(raw_payload)
            result = run_import(
                canonical,
                provider_name=provider.name,
                source_ref="seed_competitions_dev",
                dry_run=False,
            )
            ed_meta = canonical.edition
            self.stdout.write(
                f"  Seeded {canonical.competition.slug} {ed_meta.year} "
                f"({ed_meta.status}) [draws={len(canonical.draws)}, "
                f"ratings_upserted={result.stats.get('ratings_upserted', 0)}, "
                f"unresolved={result.stats.get('unresolved_identities', 0)}]"
            )

        self.stdout.write(
            self.style.SUCCESS(
                "Competitions dev summary: "
                f"competitions={Competition.objects.count()}, "
                f"editions={CompetitionEdition.objects.count()}, "
                f"draws={Draw.objects.count()}, "
                f"matches={TournamentMatch.objects.count()}, "
                f"ratings={EditionRating.objects.count()}, "
                f"competitors={Competitor.objects.count()} "
                f"(ladder_linked={Competitor.objects.filter(ladder_player__isnull=False).count()}, "
                f"anonymized={Competitor.objects.filter(is_anonymized=True).count()})"
            )
        )
