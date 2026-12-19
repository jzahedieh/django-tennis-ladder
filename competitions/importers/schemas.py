import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field, model_validator


class CanonicalCompetitionMeta(BaseModel):
    slug: str = Field(..., min_length=1, max_length=120)
    name: str = Field(..., min_length=1, max_length=150)
    description: str = ""
    competition_type: Literal["handicap", "championship", "other"] = "handicap"
    accent_color: str = ""


class CanonicalEditionMeta(BaseModel):
    year: int = Field(..., ge=1900, le=2100)
    slug: str | None = Field(default=None, max_length=120)
    name: str | None = Field(default=None, max_length=150)
    start_date: datetime.date | None = None
    end_date: datetime.date | None = None
    status: Literal["upcoming", "active", "completed", "archived"] = "completed"
    is_public: bool = True
    handicap_ruleset_year: int | None = None
    handicap_ruleset_name: str | None = None
    notes: str = ""
    finals_day_notes: str = ""

    @model_validator(mode="before")
    @classmethod
    def _map_legacy_finals_date(cls, data: Any) -> Any:
        if isinstance(data, dict) and "finals_date" in data:
            copied = dict(data)
            legacy_finals_date = copied.pop("finals_date")
            if not copied.get("end_date") and legacy_finals_date:
                copied["end_date"] = legacy_finals_date
            return copied
        return data


class CanonicalRatingInput(BaseModel):
    category: Literal["men", "women", "mixed"]
    grade: str = Field(..., min_length=1, max_length=10)
    members: list[str] = Field(..., min_length=1, max_length=2)
    external_ids: list[str | None] = Field(default_factory=list)
    notes: str = ""


class CanonicalEntrantInput(BaseModel):
    key: str = Field(..., min_length=1, max_length=150)
    members: list[str] = Field(default_factory=list, max_length=2)
    external_ids: list[str | None] = Field(default_factory=list, max_length=2)
    seed: int | None = None
    effective_grade: str = ""
    is_bye: bool = False
    raw_label: str = ""


class CanonicalRoundInput(BaseModel):
    round_number: int = Field(..., ge=1)
    name: str = Field(..., min_length=1, max_length=80)
    deadline_date: datetime.date | None = None


class CanonicalMatchInput(BaseModel):
    source_key: str = Field(..., min_length=1, max_length=150)
    round_number: int = Field(..., ge=1)
    position_in_round: int = Field(..., ge=1)
    entrant_a_key: str | None = None
    entrant_b_key: str | None = None
    winner_key: str | None = None
    source_match_a_key: str | None = None
    source_match_b_key: str | None = None
    outcome_type: Literal[
        "completed", "walkover", "retired", "default", "bye", "unplayed"
    ] | None = None
    raw_score: str = ""
    played_at: datetime.date | None = None
    notes: str = ""


class CanonicalDrawInput(BaseModel):
    slug: str = Field(..., min_length=1, max_length=120)
    name: str = Field(..., min_length=1, max_length=150)
    gender_category: Literal["men", "women", "mixed", "open"] = "open"
    is_doubles: bool = False
    draw_format: Literal["knockout", "round_robin", "compass"] = "knockout"
    draw_size: int | None = None
    is_plate: bool = False
    parent_draw_slug: str | None = None
    source_key: str = ""
    champion_key: str | None = None
    runner_up_key: str | None = None
    entrants: list[CanonicalEntrantInput] = Field(default_factory=list)
    rounds: list[CanonicalRoundInput] = Field(default_factory=list)
    matches: list[CanonicalMatchInput] = Field(default_factory=list)


class CanonicalEditionImport(BaseModel):
    competition: CanonicalCompetitionMeta
    edition: CanonicalEditionMeta
    ratings: list[CanonicalRatingInput] = Field(default_factory=list)
    draws: list[CanonicalDrawInput] = Field(default_factory=list)


class CanonicalDrawImport(BaseModel):
    """Single-draw canonical envelope (LLM-friendly) convertible to CanonicalEditionImport."""

    competition: CanonicalCompetitionMeta
    edition: CanonicalEditionMeta
    draw: CanonicalDrawInput
    ratings: list[CanonicalRatingInput] = Field(default_factory=list)

    def to_edition_import(self) -> CanonicalEditionImport:
        return CanonicalEditionImport(
            competition=self.competition,
            edition=self.edition,
            ratings=self.ratings,
            draws=[self.draw],
        )


def build_example_draw_import() -> dict:
    """Concise example payload ready to paste alongside a draw screenshot/PDF into an LLM."""
    return {
        "competition": {
            "slug": "brookside-handicap",
            "name": "Brookside",
            "competition_type": "handicap",
        },
        "edition": {
            "year": 2026,
            "name": "Brookside 2026",
            "status": "completed",
            "is_public": True,
            "handicap_ruleset_year": 2026,
        },
        "draw": {
            "slug": "mens-singles",
            "name": "Men's Singles",
            "gender_category": "men",
            "is_doubles": False,
            "draw_format": "knockout",
            "draw_size": 4,
            "is_plate": False,
            "champion_key": "p1",
            "runner_up_key": "p3",
            "entrants": [
                {"key": "p1", "members": ["Ayrton de Beauffort"], "seed": 1},
                {"key": "p2", "members": ["Isaac Overton Farnham"]},
                {"key": "p3", "members": ["Gavin Kiggundu"], "seed": 2},
                {"key": "p4", "members": ["Dan Graham"]},
            ],
            "rounds": [
                {"round_number": 1, "name": "Semifinals", "deadline_date": "2026-05-16"},
                {"round_number": 2, "name": "Final", "deadline_date": "2026-05-17"},
            ],
            "matches": [
                {
                    "source_key": "r1-m1",
                    "round_number": 1,
                    "position_in_round": 1,
                    "entrant_a_key": "p1",
                    "entrant_b_key": "p2",
                    "winner_key": "p1",
                    "raw_score": "7-5/7-6",
                },
                {
                    "source_key": "r1-m2",
                    "round_number": 1,
                    "position_in_round": 2,
                    "entrant_a_key": "p3",
                    "entrant_b_key": "p4",
                    "winner_key": "p3",
                    "raw_score": "6-1 6-1",
                },
                {
                    "source_key": "r2-m1",
                    "round_number": 2,
                    "position_in_round": 1,
                    "entrant_a_key": "p1",
                    "entrant_b_key": "p3",
                    "winner_key": "p1",
                    "source_match_a_key": "r1-m1",
                    "source_match_b_key": "r1-m2",
                    "raw_score": "6-2/6-1",
                },
            ],
        },
    }
