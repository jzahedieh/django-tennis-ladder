import datetime
from pathlib import Path
import subprocess
import tempfile

from django.db import transaction
from django.db.models import Count
import openpyxl
from pydantic import BaseModel, Field, field_validator

from ladder.models import Ladder, League, Player, Result, Season


DEFAULT_2003_R3_PLAYER_OVERRIDES: dict[tuple[str, str], tuple[str, str]] = {
    ("mathew", "nimmo"): ("Matthew", "NIMMO"),
    ("noeleen", "corrigan"): ("Noeeleen", "CORRIGAN"),
    ("rosalinde", "erskin"): ("Rosalind", "ERSKINE"),
    ("oonah", "gay"): ("Oonagh", "GAY"),
    ("penny", "ay"): ("Penny", "AYE"),
    ("sammy", "cairns"): ("Sam", "CAIRNS"),
}


class PlayerEntryIn(BaseModel):
    position: int = Field(..., ge=1)
    first_name: str = Field(..., min_length=1, max_length=100)
    last_name: str = Field(default="", max_length=100)
    match_first_name: str | None = Field(default=None, max_length=100)
    match_last_name: str | None = Field(default=None, max_length=100)

    @field_validator("first_name", mode="before")
    @classmethod
    def _strip_first_name(cls, value):
        if value is None:
            raise ValueError("first_name cannot be empty")
        cleaned = str(value).strip()
        if not cleaned:
            raise ValueError("first_name cannot be empty")
        return cleaned

    @field_validator("last_name", mode="before")
    @classmethod
    def _strip_last_name(cls, value):
        if value is None:
            return ""
        return str(value).strip()

    @field_validator("match_first_name", "match_last_name", mode="before")
    @classmethod
    def _strip_optional_name(cls, value):
        if value is None:
            return None
        return str(value).strip()


class ResultEntryIn(BaseModel):
    player_position: int = Field(..., ge=1)
    opponent_position: int = Field(..., ge=1)
    score: int = Field(..., ge=0, le=9)
    date_added: datetime.date | None = None


class DivisionImportIn(BaseModel):
    division: int = Field(..., ge=1)
    ladder_type: str = Field(default="First to 9", min_length=1, max_length=100)
    players: list[PlayerEntryIn] = Field(default_factory=list)
    results: list[ResultEntryIn] = Field(default_factory=list)


class LadderSeasonImportIn(BaseModel):
    name: str = Field(..., min_length=1, max_length=150)
    start_date: datetime.date
    end_date: datetime.date
    season_round: int = Field(..., ge=1)
    is_draft: bool = False
    ladder_type: str = Field(default="First to 9", min_length=1, max_length=100)
    divisions: list[DivisionImportIn] = Field(default_factory=list)

    @field_validator("name", "ladder_type", mode="before")
    @classmethod
    def _strip_required_strings(cls, value):
        if value is None:
            raise ValueError("value cannot be empty")
        cleaned = str(value).strip()
        if not cleaned:
            raise ValueError("value cannot be empty")
        return cleaned


class LadderSeasonImportOut(BaseModel):
    dry_run: bool
    season_id: int | None
    season_name: str
    season_created: bool
    stats: dict[str, int]
    created_players: list[str]
    matched_via_override: list[str]
    warnings: list[str]


def import_ladder_season(
    payload: LadderSeasonImportIn, *, dry_run: bool = False
) -> dict:
    """
    Transactionally and idempotently import a historical ladder season,
    its divisions, league memberships, and match results.
    """
    stats = {
        "ladders_created": 0,
        "ladders_existing": 0,
        "players_matched": 0,
        "players_created": 0,
        "leagues_created": 0,
        "leagues_updated": 0,
        "leagues_unchanged": 0,
        "results_created": 0,
        "results_updated": 0,
        "results_unchanged": 0,
    }
    created_players: list[str] = []
    matched_via_override: list[str] = []
    warnings: list[str] = []

    with transaction.atomic():
        season = Season.objects.filter(
            start_date__year=payload.start_date.year,
            season_round=payload.season_round,
        ).first()

        if season is None:
            season = Season.objects.create(
                name=payload.name,
                start_date=payload.start_date,
                end_date=payload.end_date,
                season_round=payload.season_round,
                is_draft=payload.is_draft,
            )
            season_created = True
        else:
            season_created = False
            dirty_fields: list[str] = []
            for field, val in (
                ("name", payload.name),
                ("start_date", payload.start_date),
                ("end_date", payload.end_date),
                ("is_draft", payload.is_draft),
            ):
                if getattr(season, field) != val:
                    setattr(season, field, val)
                    dirty_fields.append(field)
            if dirty_fields:
                season.save(update_fields=dirty_fields)

        players_by_key: dict[tuple[str, str], list[Player]] = {}
        for existing_player in Player.objects.annotate(
            league_count=Count("league")
        ).order_by("id"):
            key = (
                existing_player.first_name.strip().lower(),
                existing_player.last_name.strip().lower(),
            )
            players_by_key.setdefault(key, []).append(existing_player)

        for div_in in payload.divisions:
            ladder_type = div_in.ladder_type or payload.ladder_type
            ladder, ladder_created = Ladder.objects.get_or_create(
                season=season,
                division=div_in.division,
                defaults={"ladder_type": ladder_type},
            )
            if ladder_created:
                stats["ladders_created"] += 1
            else:
                stats["ladders_existing"] += 1

            existing_leagues = {
                lg.player_id: lg for lg in League.objects.filter(ladder=ladder)
            }
            leagues_to_create: list[League] = []
            pos_to_player: dict[int, Player] = {}
            for p_in in div_in.players:
                if p_in.position in pos_to_player:
                    raise ValueError(
                        f"Duplicate position {p_in.position} in division {div_in.division}."
                    )

                has_override = (
                    p_in.match_first_name is not None
                    and p_in.match_first_name != ""
                ) or (
                    p_in.match_last_name is not None
                    and p_in.match_last_name != ""
                )
                lookup_first = (
                    p_in.match_first_name
                    if p_in.match_first_name is not None
                    else p_in.first_name
                )
                lookup_last = (
                    p_in.match_last_name
                    if p_in.match_last_name is not None
                    else p_in.last_name
                )
                lookup_key = (lookup_first.lower(), lookup_last.lower())
                matches = players_by_key.get(lookup_key, [])

                if matches:
                    if len(matches) == 1:
                        player = matches[0]
                    else:
                        player = max(
                            matches,
                            key=lambda p: (getattr(p, "league_count", 0), -p.id),
                        )
                        warnings.append(
                            f"Div {div_in.division}: multiple DB players matched {lookup_first} {lookup_last} "
                            f"(ids={[m.id for m in matches]}); selected id={player.id}."
                        )
                    stats["players_matched"] += 1
                    if has_override:
                        raw_label = f"{p_in.first_name} {p_in.last_name}".strip()
                        matched_label = (
                            f"{player.first_name.strip()} {player.last_name.strip()}".strip()
                        )
                        matched_via_override.append(
                            f"{raw_label} -> {matched_label} (id={player.id})"
                        )
                else:
                    if has_override:
                        warnings.append(
                            f"Div {div_in.division}: override target '{lookup_first} {lookup_last}' "
                            f"not found for '{p_in.first_name} {p_in.last_name}'; creating new player."
                        )
                    player = Player.objects.create(
                        first_name=p_in.first_name,
                        last_name=p_in.last_name,
                    )
                    player.league_count = 0
                    new_key = (
                        player.first_name.strip().lower(),
                        player.last_name.strip().lower(),
                    )
                    players_by_key.setdefault(new_key, []).append(player)
                    stats["players_created"] += 1
                    created_players.append(
                        f"{player.first_name} {player.last_name}".strip()
                    )

                target_sort = p_in.position * 10
                league = existing_leagues.get(player.id)
                if league is None:
                    # Use bulk_create below so post_save auto-subscription does not
                    # subscribe current users to a historical season.
                    new_league = League(
                        ladder=ladder,
                        player=player,
                        sort_order=target_sort,
                    )
                    leagues_to_create.append(new_league)
                    existing_leagues[player.id] = new_league
                    stats["leagues_created"] += 1
                elif league.sort_order != target_sort:
                    league.sort_order = target_sort
                    if league.pk is not None:
                        league.save(update_fields=["sort_order"])
                    stats["leagues_updated"] += 1
                else:
                    stats["leagues_unchanged"] += 1

                pos_to_player[p_in.position] = player

            if leagues_to_create:
                League.objects.bulk_create(leagues_to_create)

            for r_in in div_in.results:
                if r_in.player_position == r_in.opponent_position:
                    raise ValueError(
                        f"Self-result in division {div_in.division} at position {r_in.player_position}."
                    )
                if (
                    r_in.player_position not in pos_to_player
                    or r_in.opponent_position not in pos_to_player
                ):
                    raise ValueError(
                        f"Result references unknown position ({r_in.player_position} vs "
                        f"{r_in.opponent_position}) in division {div_in.division}."
                    )

                player = pos_to_player[r_in.player_position]
                opponent = pos_to_player[r_in.opponent_position]
                target_date = r_in.date_added or season.end_date

                existing_result = Result.objects.filter(
                    ladder=ladder,
                    player=player,
                    opponent=opponent,
                ).first()

                if existing_result is None:
                    Result.objects.create(
                        ladder=ladder,
                        player=player,
                        opponent=opponent,
                        result=r_in.score,
                        date_added=target_date,
                    )
                    stats["results_created"] += 1
                elif (
                    existing_result.result != r_in.score
                    or existing_result.date_added != target_date
                ):
                    existing_result.result = r_in.score
                    existing_result.date_added = target_date
                    existing_result.save(update_fields=["result", "date_added"])
                    stats["results_updated"] += 1
                else:
                    stats["results_unchanged"] += 1

        season_id_out = None if (dry_run and season_created) else season.id
        if dry_run:
            transaction.set_rollback(True)

    return {
        "dry_run": dry_run,
        "season_id": season_id_out,
        "season_name": payload.name,
        "season_created": season_created,
        "stats": stats,
        "created_players": created_players,
        "matched_via_override": matched_via_override,
        "warnings": warnings,
    }


def convert_xls_to_xlsx(xls_path: Path, out_dir: Path) -> Path:
    """Convert a legacy .xls file to .xlsx using headless LibreOffice."""
    with tempfile.TemporaryDirectory() as profile_dir:
        subprocess.run(
            [
                "libreoffice",
                "--headless",
                f"-env:UserInstallation=file://{profile_dir}",
                "--convert-to",
                "xlsx",
                "--outdir",
                str(out_dir),
                str(xls_path),
            ],
            check=True,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
    xlsx_path = out_dir / f"{xls_path.stem}.xlsx"
    if not xlsx_path.exists():
        raise FileNotFoundError(f"Converted workbook not found: {xlsx_path}")
    return xlsx_path


def parse_historical_ladder_workbook(
    xlsx_path: Path,
    *,
    name: str,
    start_date: datetime.date,
    end_date: datetime.date,
    season_round: int,
    is_draft: bool = False,
    ladder_type: str = "First to 9",
    player_overrides: dict[tuple[str, str], tuple[str, str]] | None = None,
) -> tuple[LadderSeasonImportIn, list[str]]:
    """
    Parse a legacy round-robin ladder Excel workbook (.xlsx) into a canonical
    LadderSeasonImportIn payload, normalizing row indices and inferring missing
    reciprocal scores for one-sided cells.
    """
    overrides = {
        (k[0].strip().lower(), k[1].strip().lower()): (v[0].strip(), v[1].strip())
        for k, v in (player_overrides or {}).items()
    }
    notes: list[str] = []

    wb = openpyxl.load_workbook(xlsx_path, data_only=True)
    ws = wb[wb.sheetnames[0]]

    divisions_raw: dict[int, list[tuple[PlayerEntryIn, list]]] = {}
    current_div: int | None = None
    max_cols = 0

    for r_idx, row in enumerate(ws.iter_rows(values_only=True), 1):
        found_div = None
        for idx, val in enumerate(row):
            if isinstance(val, str) and val.strip().upper() == "DIVISION":
                for v2 in row[idx + 1 :]:
                    if isinstance(v2, (int, float)) and not isinstance(v2, bool):
                        found_div = int(v2)
                        break
            if found_div is not None:
                break

        if found_div is not None:
            current_div = found_div
            divisions_raw.setdefault(current_div, [])
            max_cols = 0
            continue

        if len(row) > 1 and isinstance(row[1], str) and row[1].strip().upper() == "NAME":
            col = 3
            while col < len(row) and isinstance(row[col], (int, float)) and not isinstance(row[col], bool):
                col += 1
            max_cols = col - 3
            continue

        if (
            current_div is not None
            and len(row) > 0
            and isinstance(row[0], (int, float))
            and not isinstance(row[0], bool)
        ):
            raw_pos = int(row[0])
            first_name = str(row[1] or "").strip() if len(row) > 1 else ""
            last_name = str(row[2] or "").strip() if len(row) > 2 else ""

            if not first_name and not last_name:
                notes.append(
                    f"Div {current_div} row {r_idx}: skipped empty row (pos={raw_pos})."
                )
                continue

            seq_pos = len(divisions_raw[current_div]) + 1
            if raw_pos != seq_pos:
                notes.append(
                    f"Div {current_div} row {r_idx}: corrected row number {raw_pos} -> {seq_pos} "
                    f"for {first_name} {last_name}."
                )

            override = overrides.get((first_name.lower(), last_name.lower()))
            entry = PlayerEntryIn(
                position=seq_pos,
                first_name=first_name,
                last_name=last_name,
                match_first_name=override[0] if override else None,
                match_last_name=override[1] if override else None,
            )
            scores = list(row[3 : 3 + max_cols])
            divisions_raw[current_div].append((entry, scores))

    division_models: list[DivisionImportIn] = []
    for div in sorted(divisions_raw.keys()):
        entries = divisions_raw[div]
        players = [entry for entry, _ in entries]
        player_by_pos = {entry.position: entry for entry in players}
        score_map: dict[tuple[int, int], int] = {}

        for entry, raw_scores in entries:
            pos = entry.position
            for c_idx, val in enumerate(raw_scores):
                opp_pos = c_idx + 1
                if val is None or (isinstance(val, str) and val.strip() == ""):
                    continue
                if isinstance(val, bool) or not isinstance(val, (int, float)):
                    notes.append(
                        f"Div {div}: ignored non-numeric cell for {entry.first_name} {entry.last_name} "
                        f"vs col {opp_pos}: {val!r}."
                    )
                    continue

                score = int(val)
                if val != score or score < 0 or score > 9:
                    raise ValueError(
                        f"Div {div}: invalid score {val!r} for pos {pos} vs {opp_pos}."
                    )
                if opp_pos == pos:
                    notes.append(
                        f"Div {div}: ignored self-cell score {score} at pos {pos}."
                    )
                    continue
                if opp_pos not in player_by_pos:
                    notes.append(
                        f"Div {div}: ignored score {score} at pos {pos} against missing col {opp_pos}."
                    )
                    continue
                score_map[(pos, opp_pos)] = score

        for p1, p2 in list(score_map.keys()):
            if (p2, p1) not in score_map:
                s1 = score_map[(p1, p2)]
                inferred = 0 if s1 == 9 else 9
                score_map[(p2, p1)] = inferred
                p1_name = f"{player_by_pos[p1].first_name} {player_by_pos[p1].last_name}".strip()
                p2_name = f"{player_by_pos[p2].first_name} {player_by_pos[p2].last_name}".strip()
                notes.append(
                    f"Div {div}: inferred {p2_name} ({inferred}) vs {p1_name} ({s1}) from one-sided score."
                )

        for p1, p2 in sorted(score_map.keys()):
            if p1 < p2:
                s1, s2 = score_map[(p1, p2)], score_map[(p2, p1)]
                p1_name = f"{player_by_pos[p1].first_name} {player_by_pos[p1].last_name}".strip()
                p2_name = f"{player_by_pos[p2].first_name} {player_by_pos[p2].last_name}".strip()
                if s1 == 9 and s2 == 9:
                    notes.append(
                        f"Div {div}: preserved 9-9 score between {p1_name} and {p2_name}."
                    )
                elif s1 < 9 and s2 < 9:
                    notes.append(
                        f"Div {div}: preserved incomplete score ({s1}-{s2}) between {p1_name} and {p2_name}."
                    )

        results = [
            ResultEntryIn(
                player_position=p1,
                opponent_position=p2,
                score=score_map[(p1, p2)],
                date_added=end_date,
            )
            for p1, p2 in sorted(score_map.keys())
        ]
        division_models.append(
            DivisionImportIn(
                division=div,
                ladder_type=ladder_type,
                players=players,
                results=results,
            )
        )

    return (
        LadderSeasonImportIn(
            name=name,
            start_date=start_date,
            end_date=end_date,
            season_round=season_round,
            is_draft=is_draft,
            ladder_type=ladder_type,
            divisions=division_models,
        ),
        notes,
    )
