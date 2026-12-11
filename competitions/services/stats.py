from collections import Counter, defaultdict

from competitions.models import (
    Competition,
    CompetitionEdition,
    Competitor,
    Draw,
    DrawEntrant,
    TournamentMatch,
    draw_event_rank,
)
from competitions.privacy import filter_visible_editions, format_competitor_name
from competitions.services.brookside_2026_tables import GRADE_RANK, GRADE_SCALE

VALID_GRADES_SET = frozenset(GRADE_SCALE)

EVENT_LABELS: dict[str, str] = {
    "all": "All Events",
    "singles": "All Singles",
    "doubles": "All Doubles",
    "mens_singles": "Men's Singles",
    "womens_singles": "Women's Singles",
    "mens_doubles": "Men's Doubles",
    "womens_doubles": "Women's Doubles",
    "mixed_doubles": "Mixed Doubles",
}

CANONICAL_EVENT_KEYS: tuple[str, ...] = (
    "mens_singles",
    "womens_singles",
    "mens_doubles",
    "womens_doubles",
    "mixed_doubles",
)

EVENT_SHORT_BADGE: dict[str, str] = {
    "mens_singles": "MS",
    "womens_singles": "WS",
    "mens_doubles": "MD",
    "womens_doubles": "WD",
    "mixed_doubles": "XD",
}

EVENT_ORDER: dict[str, int] = {key: idx for idx, key in enumerate(CANONICAL_EVENT_KEYS)}

SEED_BUCKET_ORDER: tuple[str, ...] = (
    "Seed 1",
    "Seed 2",
    "Seeds 3–4",
    "Seeds 5–8",
    "Seeds 9+",
    "Unseeded",
)

VALID_PERIODS = frozenset({"all", "5y", "3y"})
VALID_DRAW_SCOPES = frozenset({"all", "main", "plate"})


def classify_draw_event(draw: Draw) -> str:
    rank = draw_event_rank(
        draw.gender_category,
        bool(draw.is_doubles),
        draw.slug,
        draw.name,
    )
    mapping = {
        0: "mens_singles",
        1: "womens_singles",
        2: "mens_doubles",
        3: "womens_doubles",
        4: "mixed_doubles",
    }
    return mapping.get(rank, "other")


def draw_matches_event(draw: Draw, event: str) -> bool:
    if event == "all":
        return True
    if event == "singles":
        return not draw.is_doubles
    if event == "doubles":
        return bool(draw.is_doubles)
    return classify_draw_event(draw) == event


def _short_event_badge(draw: Draw) -> str:
    ev = classify_draw_event(draw)
    if ev in EVENT_SHORT_BADGE:
        return EVENT_SHORT_BADGE[ev]
    cleaned = (draw.name or draw.slug or "Event").strip()
    return cleaned[:8]


def _seed_bucket(seed: int | None) -> str:
    if seed is None:
        return "Unseeded"
    if seed == 1:
        return "Seed 1"
    if seed == 2:
        return "Seed 2"
    if seed <= 4:
        return "Seeds 3–4"
    if seed <= 8:
        return "Seeds 5–8"
    return "Seeds 9+"


class CompetitionStatsService:
    """
    Computes tournament-wide statistics, historical trends, leaderboards,
    partnerships, rivalries, and handicap/seeding breakdowns for a Competition
    with bounded queries and strict privacy masking.
    """

    DEFAULT_PAGE_SIZE = 10
    MAX_LEADERBOARD_ROWS = 100
    COUNTED_OUTCOMES = frozenset(
        {
            TournamentMatch.OutcomeType.COMPLETED,
            TournamentMatch.OutcomeType.WALKOVER,
            TournamentMatch.OutcomeType.RETIRED,
            TournamentMatch.OutcomeType.DEFAULT,
        }
    )

    @classmethod
    def resolve_filter(
        cls,
        visible_editions: list[CompetitionEdition],
        *,
        period: str = "all",
        year: int | None = None,
        draw_scope: str = "all",
        event: str = "all",
    ) -> dict:
        norm_period = period if period in VALID_PERIODS else "all"
        norm_scope = draw_scope if draw_scope in VALID_DRAW_SCOPES else "all"
        norm_event = event if event in EVENT_LABELS else "all"

        if not visible_editions:
            return {
                "filter_type": "period",
                "period": "all",
                "selected_year": None,
                "draw_scope": norm_scope,
                "event": norm_event,
                "editions": [],
                "filter_label": "All-Time",
                "min_matches": 3,
            }

        filter_type = "period"
        selected_year = None
        period_out: str | None = norm_period
        editions: list[CompetitionEdition] = []
        base_label = "All-Time"

        if year is not None:
            matched = [e for e in visible_editions if e.year == year]
            if matched:
                filter_type = "year"
                selected_year = year
                period_out = None
                editions = matched
                base_label = str(year)

        if filter_type != "year":
            max_year = max(e.year for e in visible_editions)
            if norm_period == "3y":
                editions = [e for e in visible_editions if e.year >= max_year - 2]
                base_label = "Past 3 Years"
            elif norm_period == "5y":
                editions = [e for e in visible_editions if e.year >= max_year - 4]
                base_label = "Past 5 Years"
            else:
                editions = list(visible_editions)
                base_label = "All-Time"

        label_parts = [base_label]
        if norm_scope == "main":
            label_parts.append("Main Draws")
        elif norm_scope == "plate":
            label_parts.append("Plate Draws")
        if norm_event != "all":
            label_parts.append(EVENT_LABELS[norm_event])

        if filter_type == "year":
            base_min = 3
        elif norm_period == "3y":
            base_min = 5
        elif norm_period == "5y":
            base_min = 6
        else:
            if len(editions) >= 8:
                base_min = 10
            elif len(editions) >= 4:
                base_min = 6
            else:
                base_min = 3

        if norm_event not in ("all", "singles", "doubles") or norm_scope == "plate":
            min_matches = max(3, base_min // 2)
        else:
            min_matches = base_min

        return {
            "filter_type": filter_type,
            "period": period_out,
            "selected_year": selected_year,
            "draw_scope": norm_scope,
            "event": norm_event,
            "editions": editions,
            "filter_label": " · ".join(label_parts),
            "min_matches": min_matches,
        }

    @classmethod
    def _empty_payload(
        cls,
        competition: Competition,
        authenticated: bool,
        filter_info: dict,
        available_years: list[int],
        available_events: list[dict],
        has_plate_draws: bool,
    ) -> dict:
        return {
            "competition": {
                "id": competition.id,
                "name": competition.name,
                "slug": competition.slug,
                "description": competition.description or "",
                "competition_type": competition.competition_type,
                "accent_color": competition.accent_color or "",
            },
            "is_authenticated_view": authenticated,
            "filter": {
                "filter_type": filter_info["filter_type"],
                "period": filter_info["period"],
                "selected_year": filter_info["selected_year"],
                "draw_scope": filter_info["draw_scope"],
                "event": filter_info["event"],
                "filter_label": filter_info["filter_label"],
                "min_matches": filter_info["min_matches"],
            },
            "available_years": available_years,
            "available_events": available_events,
            "has_plate_draws": has_plate_draws,
            "has_handicap_grades": False,
            "has_seeds": False,
            "summary": {
                "editions_count": 0,
                "draws_count": 0,
                "matches_played": 0,
                "active_players": 0,
            },
            "match_insights": {
                "completed_matches": 0,
                "scored_matches": 0,
                "walkovers_count": 0,
                "retirements_count": 0,
                "three_setters_count": 0,
                "three_setters_pct": 0.0,
                "straight_sets_count": 0,
                "straight_sets_pct": 0.0,
                "tiebreaks_count": 0,
            },
            "editions_history": [],
            "leaderboards": {
                "most_titles": [],
                "most_finals": [],
                "most_won": [],
                "best_win_rate": [],
                "most_appearances": [],
                "top_partnerships": [],
                "top_rivalries": [],
            },
            "grade_breakdown": [],
            "handicap_upsets": 0,
            "handicap_upsets_total": 0,
            "handicap_upsets_pct": 0.0,
            "seed_breakdown": [],
            "seed_upsets": 0,
            "seed_upsets_total": 0,
            "seed_upsets_pct": 0.0,
            "page_size": cls.DEFAULT_PAGE_SIZE,
        }

    @classmethod
    def get_competition_stats(
        cls,
        competition: Competition,
        request,
        *,
        period: str = "all",
        year: int | None = None,
        draw_scope: str = "all",
        event: str = "all",
        authenticated: bool = False,
        max_rows: int = MAX_LEADERBOARD_ROWS,
    ) -> dict:
        visible_editions = list(
            filter_visible_editions(competition.editions.order_by("-year"), request)
        )
        available_years = [e.year for e in visible_editions]
        visible_ed_ids = [e.id for e in visible_editions]

        all_visible_draws = (
            list(
                Draw.objects.filter(edition_id__in=visible_ed_ids).only(
                    "id",
                    "edition_id",
                    "gender_category",
                    "is_doubles",
                    "is_plate",
                    "slug",
                    "name",
                )
            )
            if visible_ed_ids
            else []
        )

        has_plate_draws = any(d.is_plate for d in all_visible_draws)

        singles_count = sum(1 for d in all_visible_draws if not d.is_doubles)
        doubles_count = sum(1 for d in all_visible_draws if d.is_doubles)
        event_counts = Counter(classify_draw_event(d) for d in all_visible_draws)

        available_events = [
            {
                "value": "all",
                "label": EVENT_LABELS["all"],
                "draws_count": len(all_visible_draws),
            }
        ]
        if singles_count > 0:
            available_events.append(
                {
                    "value": "singles",
                    "label": EVENT_LABELS["singles"],
                    "draws_count": singles_count,
                }
            )
        if doubles_count > 0:
            available_events.append(
                {
                    "value": "doubles",
                    "label": EVENT_LABELS["doubles"],
                    "draws_count": doubles_count,
                }
            )
        for ev_key in CANONICAL_EVENT_KEYS:
            cnt = event_counts.get(ev_key, 0)
            if cnt > 0:
                available_events.append(
                    {
                        "value": ev_key,
                        "label": EVENT_LABELS[ev_key],
                        "draws_count": cnt,
                    }
                )

        filter_info = cls.resolve_filter(
            visible_editions=visible_editions,
            period=period,
            year=year,
            draw_scope=draw_scope,
            event=event,
        )

        filtered_editions = filter_info["editions"]
        filtered_edition_ids = {e.id for e in filtered_editions}
        norm_scope = filter_info["draw_scope"]
        norm_event = filter_info["event"]

        matching_meta_draws = []
        for d in all_visible_draws:
            if d.edition_id not in filtered_edition_ids:
                continue
            if norm_scope == "main" and d.is_plate:
                continue
            if norm_scope == "plate" and not d.is_plate:
                continue
            if not draw_matches_event(d, norm_event):
                continue
            matching_meta_draws.append(d)

        filtered_draw_ids = [d.id for d in matching_meta_draws]
        if not filtered_draw_ids:
            return cls._empty_payload(
                competition=competition,
                authenticated=authenticated,
                filter_info=filter_info,
                available_years=available_years,
                available_events=available_events,
                has_plate_draws=has_plate_draws,
            )

        draws = list(
            Draw.objects.filter(id__in=filtered_draw_ids).select_related("edition")
        )
        draw_by_id = {d.id: d for d in draws}

        entrants = list(
            DrawEntrant.objects.filter(draw_id__in=filtered_draw_ids, is_bye=False)
            .select_related("draw__edition")
            .prefetch_related("members__competitor")
        )
        entrant_by_id = {e.id: e for e in entrants}

        matches = list(
            TournamentMatch.objects.filter(draw_id__in=filtered_draw_ids)
            .select_related("round")
            .only(
                "id",
                "draw_id",
                "entrant_a_id",
                "entrant_b_id",
                "winner_id",
                "outcome_type",
                "sets_json",
                "round__name",
            )
        )

        # Single-pass aggregation structures
        comp_info: dict[int, dict] = {}
        comp_editions: dict[int, set[int]] = defaultdict(set)
        comp_stats: dict[int, dict] = defaultdict(
            lambda: {
                "draws_entered": 0,
                "played": 0,
                "won": 0,
                "lost": 0,
                "main_titles": 0,
                "plate_titles": 0,
                "main_ru": 0,
                "plate_ru": 0,
                "singles_titles": 0,
                "doubles_titles": 0,
                "title_badge_counts": Counter(),
            }
        )

        active_competitor_ids: set[int] = set()
        edition_draws_count: Counter[int] = Counter()
        edition_players: dict[int, set[int]] = defaultdict(set)
        edition_matches_played: Counter[int] = Counter()

        for d in draws:
            edition_draws_count[d.edition_id] += 1

        # Precompute unique linked competitors per entrant
        entrant_competitors: dict[int, list[Competitor]] = {}
        for ent in entrants:
            seen_cids: set[int] = set()
            linked: list[Competitor] = []
            for mem in ent.members.all():
                if mem.competitor_id is not None and mem.competitor_id not in seen_cids:
                    seen_cids.add(mem.competitor_id)
                    c = mem.competitor
                    linked.append(c)
                    if c.id not in comp_info:
                        comp_info[c.id] = {
                            "competitor_id": c.id,
                            "competitor_slug": c.slug or str(c.id),
                            "competitor_name": format_competitor_name(
                                c, authenticated=authenticated
                            ),
                            "is_anonymized": bool(c.is_anonymized),
                        }
                    active_competitor_ids.add(c.id)
                    comp_editions[c.id].add(ent.draw.edition.year)
                    comp_stats[c.id]["draws_entered"] += 1
                    edition_players[ent.draw.edition_id].add(c.id)
            entrant_competitors[ent.id] = linked

        # Doubles partnerships map: (lo_cid, hi_cid) -> stats
        partnership_stats: dict[tuple[int, int], dict] = {}
        for ent in entrants:
            draw = draw_by_id[ent.draw_id]
            if not draw.is_doubles:
                continue
            linked = entrant_competitors.get(ent.id, [])
            if len(linked) != 2:
                continue
            lo_c, hi_c = sorted(linked, key=lambda c: c.id)
            pair_tuple = (lo_c.id, hi_c.id)
            bucket = partnership_stats.get(pair_tuple)
            if bucket is None:
                ref_a = comp_info[lo_c.id]
                ref_b = comp_info[hi_c.id]
                ordered_refs = sorted(
                    [ref_a, ref_b],
                    key=lambda r: (r["competitor_name"].lower(), r["competitor_id"]),
                )
                bucket = {
                    "pair_key": f"{lo_c.id},{hi_c.id}",
                    "partner_a": ordered_refs[0],
                    "partner_b": ordered_refs[1],
                    "draws_together": 0,
                    "played": 0,
                    "won": 0,
                    "lost": 0,
                    "titles": 0,
                    "main_titles": 0,
                    "plate_titles": 0,
                    "finals": 0,
                }
                partnership_stats[pair_tuple] = bucket
            bucket["draws_together"] += 1

        # Titles & runners-up from Draw champion/runner_up pointers
        for d in draws:
            short_badge = _short_event_badge(d)
            ev_key = classify_draw_event(d)

            if d.champion_entrant_id and d.champion_entrant_id in entrant_competitors:
                champ_comps = entrant_competitors[d.champion_entrant_id]
                for c in champ_comps:
                    st = comp_stats[c.id]
                    if d.is_plate:
                        st["plate_titles"] += 1
                    else:
                        st["main_titles"] += 1
                    if d.is_doubles:
                        st["doubles_titles"] += 1
                    else:
                        st["singles_titles"] += 1
                    st["title_badge_counts"][(short_badge, bool(d.is_plate), ev_key)] += 1

                if d.is_doubles and len(champ_comps) == 2:
                    lo_id, hi_id = sorted(c.id for c in champ_comps)
                    p_bucket = partnership_stats.get((lo_id, hi_id))
                    if p_bucket is not None:
                        p_bucket["titles"] += 1
                        p_bucket["finals"] += 1
                        if d.is_plate:
                            p_bucket["plate_titles"] += 1
                        else:
                            p_bucket["main_titles"] += 1

            if d.runner_up_entrant_id and d.runner_up_entrant_id in entrant_competitors:
                ru_comps = entrant_competitors[d.runner_up_entrant_id]
                for c in ru_comps:
                    st = comp_stats[c.id]
                    if d.is_plate:
                        st["plate_ru"] += 1
                    else:
                        st["main_ru"] += 1

                if d.is_doubles and len(ru_comps) == 2:
                    lo_id, hi_id = sorted(c.id for c in ru_comps)
                    p_bucket = partnership_stats.get((lo_id, hi_id))
                    if p_bucket is not None:
                        p_bucket["finals"] += 1

        # Matches aggregation (insights, competitor W/L, partnerships, rivalries)
        matches_played = 0
        completed_matches = 0
        scored_matches = 0
        walkovers_count = 0
        retirements_count = 0
        three_setters_count = 0
        straight_sets_count = 0
        tiebreaks_count = 0

        # Singles rivalries: (lo_cid, hi_cid) -> [lo_wins, hi_wins, total, last_year, finals_met]
        rivalries_raw: dict[tuple[int, int], list[int]] = {}

        # Handicap grade tracking
        has_handicap_grades = any(
            e.effective_grade in VALID_GRADES_SET for e in entrants
        )
        grade_stats: dict[str, dict] = {
            g: {
                "grade": g,
                "entries": 0,
                "played": 0,
                "won": 0,
                "lost": 0,
                "titles": 0,
                "main_titles": 0,
                "plate_titles": 0,
                "finals": 0,
            }
            for g in GRADE_SCALE
        }
        handicap_upsets = 0
        handicap_upsets_total = 0

        if has_handicap_grades:
            for ent in entrants:
                if ent.effective_grade in VALID_GRADES_SET:
                    grade_stats[ent.effective_grade]["entries"] += 1
            for d in draws:
                if (
                    d.champion_entrant_id
                    and d.champion_entrant_id in entrant_by_id
                ):
                    cg = entrant_by_id[d.champion_entrant_id].effective_grade
                    if cg in VALID_GRADES_SET:
                        grade_stats[cg]["titles"] += 1
                        grade_stats[cg]["finals"] += 1
                        if d.is_plate:
                            grade_stats[cg]["plate_titles"] += 1
                        else:
                            grade_stats[cg]["main_titles"] += 1
                if (
                    d.runner_up_entrant_id
                    and d.runner_up_entrant_id in entrant_by_id
                ):
                    rg = entrant_by_id[d.runner_up_entrant_id].effective_grade
                    if rg in VALID_GRADES_SET:
                        grade_stats[rg]["finals"] += 1

        # Seeding tracking (strictly main draws that actually have seeded entrants)
        seeded_draw_ids = {
            e.draw_id
            for e in entrants
            if e.seed is not None and not draw_by_id[e.draw_id].is_plate
        }
        has_seeds = len(seeded_draw_ids) > 0
        seed_stats: dict[str, dict] = {
            b: {
                "bucket": b,
                "entries": 0,
                "played": 0,
                "won": 0,
                "lost": 0,
                "titles": 0,
                "finals": 0,
            }
            for b in SEED_BUCKET_ORDER
        }
        seed_upsets = 0
        seed_upsets_total = 0

        if has_seeds:
            for ent in entrants:
                if ent.draw_id in seeded_draw_ids:
                    seed_stats[_seed_bucket(ent.seed)]["entries"] += 1
            for d in draws:
                if d.id not in seeded_draw_ids:
                    continue
                if d.champion_entrant_id and d.champion_entrant_id in entrant_by_id:
                    b = _seed_bucket(entrant_by_id[d.champion_entrant_id].seed)
                    seed_stats[b]["titles"] += 1
                    seed_stats[b]["finals"] += 1
                if d.runner_up_entrant_id and d.runner_up_entrant_id in entrant_by_id:
                    b = _seed_bucket(entrant_by_id[d.runner_up_entrant_id].seed)
                    seed_stats[b]["finals"] += 1

        for m in matches:
            draw = draw_by_id[m.draw_id]
            ea = entrant_by_id.get(m.entrant_a_id)
            eb = entrant_by_id.get(m.entrant_b_id)
            sets = m.sets_json or []

            # Count tiebreaks across completed/retired matches with recorded set scores
            if (
                m.outcome_type
                in (
                    TournamentMatch.OutcomeType.COMPLETED,
                    TournamentMatch.OutcomeType.RETIRED,
                )
                and sets
            ):
                for s in sets:
                    if s.get("tb") is not None or {s.get("a"), s.get("b")} == {6, 7}:
                        tiebreaks_count += 1

            if m.outcome_type not in cls.COUNTED_OUTCOMES or m.winner_id is None:
                continue

            if not ea or not eb or m.winner_id not in (ea.id, eb.id):
                continue

            matches_played += 1
            edition_matches_played[draw.edition_id] += 1

            if m.outcome_type == TournamentMatch.OutcomeType.COMPLETED:
                completed_matches += 1
                if sets:
                    scored_matches += 1
                    if len(sets) >= 3:
                        three_setters_count += 1
                    else:
                        straight_sets_count += 1
            elif m.outcome_type == TournamentMatch.OutcomeType.WALKOVER:
                walkovers_count += 1
            elif m.outcome_type in (
                TournamentMatch.OutcomeType.RETIRED,
                TournamentMatch.OutcomeType.DEFAULT,
            ):
                retirements_count += 1

            a_won = m.winner_id == ea.id
            a_comps = entrant_competitors.get(ea.id, [])
            b_comps = entrant_competitors.get(eb.id, [])

            for c in a_comps:
                comp_stats[c.id]["played"] += 1
                if a_won:
                    comp_stats[c.id]["won"] += 1
                else:
                    comp_stats[c.id]["lost"] += 1

            for c in b_comps:
                comp_stats[c.id]["played"] += 1
                if a_won:
                    comp_stats[c.id]["lost"] += 1
                else:
                    comp_stats[c.id]["won"] += 1

            # Doubles partnerships match results
            if draw.is_doubles:
                if len(a_comps) == 2:
                    lo_id, hi_id = sorted(c.id for c in a_comps)
                    pb = partnership_stats.get((lo_id, hi_id))
                    if pb is not None:
                        pb["played"] += 1
                        if a_won:
                            pb["won"] += 1
                        else:
                            pb["lost"] += 1
                if len(b_comps) == 2:
                    lo_id, hi_id = sorted(c.id for c in b_comps)
                    pb = partnership_stats.get((lo_id, hi_id))
                    if pb is not None:
                        pb["played"] += 1
                        if a_won:
                            pb["lost"] += 1
                        else:
                            pb["won"] += 1

            # Singles rivalries
            if (
                not draw.is_doubles
                and len(a_comps) == 1
                and len(b_comps) == 1
                and a_comps[0].id != b_comps[0].id
            ):
                ca_id = a_comps[0].id
                cb_id = b_comps[0].id
                lo_id, hi_id = (ca_id, cb_id) if ca_id < cb_id else (cb_id, ca_id)
                rec = rivalries_raw.get((lo_id, hi_id))
                if rec is None:
                    rec = [0, 0, 0, 0, 0]
                    rivalries_raw[(lo_id, hi_id)] = rec
                lo_won = (a_won and ca_id == lo_id) or (not a_won and cb_id == lo_id)
                if lo_won:
                    rec[0] += 1
                else:
                    rec[1] += 1
                rec[2] += 1
                rec[3] = max(rec[3], draw.edition.year)
                if (m.round.name or "").strip().lower() == "final":
                    rec[4] += 1

            # Handicap grade stats (completed matches only so walkovers don't skew fairness)
            if (
                has_handicap_grades
                and m.outcome_type == TournamentMatch.OutcomeType.COMPLETED
            ):
                for ent, won_match in ((ea, a_won), (eb, not a_won)):
                    eg = ent.effective_grade
                    if eg in VALID_GRADES_SET:
                        grade_stats[eg]["played"] += 1
                        if won_match:
                            grade_stats[eg]["won"] += 1
                        else:
                            grade_stats[eg]["lost"] += 1

                ga = ea.effective_grade
                gb = eb.effective_grade
                if (
                    ga in GRADE_RANK
                    and gb in GRADE_RANK
                    and GRADE_RANK[ga] != GRADE_RANK[gb]
                ):
                    handicap_upsets_total += 1
                    wg = ga if a_won else gb
                    lg = gb if a_won else ga
                    if GRADE_RANK[wg] > GRADE_RANK[lg]:
                        handicap_upsets += 1

            # Seeding performance (strictly seeded main draws)
            if has_seeds and draw.id in seeded_draw_ids:
                for ent, won_match in ((ea, a_won), (eb, not a_won)):
                    b = _seed_bucket(ent.seed)
                    seed_stats[b]["played"] += 1
                    if won_match:
                        seed_stats[b]["won"] += 1
                    else:
                        seed_stats[b]["lost"] += 1

                if m.outcome_type == TournamentMatch.OutcomeType.COMPLETED:
                    sa = ea.seed if ea.seed is not None else 999
                    sb = eb.seed if eb.seed is not None else 999
                    if sa != sb:
                        seed_upsets_total += 1
                        sw = sa if a_won else sb
                        sl = sb if a_won else sa
                        if sw > sl:
                            seed_upsets += 1

        # Build Editions History (sorted ascending by year)
        editions_history = []
        for ed in sorted(filtered_editions, key=lambda e: e.year):
            d_cnt = edition_draws_count.get(ed.id, 0)
            if d_cnt == 0:
                continue
            editions_history.append(
                {
                    "year": ed.year,
                    "edition_name": ed.name,
                    "draws_count": d_cnt,
                    "players_count": len(edition_players.get(ed.id, set())),
                    "matches_played": edition_matches_played.get(ed.id, 0),
                }
            )

        # Build competitor leaderboard rows
        title_rows = []
        match_rows = []
        appearance_rows = []

        for cid, info in comp_info.items():
            st = comp_stats[cid]
            editions_entered = len(comp_editions[cid])
            draws_entered = st["draws_entered"]
            played = st["played"]
            won = st["won"]
            lost = st["lost"]
            win_rate = round((won / played) * 100.0, 1) if played > 0 else 0.0

            main_titles = st["main_titles"]
            plate_titles = st["plate_titles"]
            titles = main_titles + plate_titles
            runners_up = st["main_ru"] + st["plate_ru"]
            finals = titles + runners_up
            final_win_rate = round((titles / finals) * 100.0, 1) if finals > 0 else 0.0

            if finals > 0:
                badges = []
                for (short_lbl, is_plate, ev_key), cnt in sorted(
                    st["title_badge_counts"].items(),
                    key=lambda item: (
                        item[0][1],
                        -item[1],
                        EVENT_ORDER.get(item[0][2], 99),
                        item[0][0],
                    ),
                ):
                    badges.append(
                        {
                            "label": f"{short_lbl} ×{cnt}" if cnt > 1 else short_lbl,
                            "count": cnt,
                            "is_plate": is_plate,
                        }
                    )

                title_rows.append(
                    {
                        **info,
                        "titles": titles,
                        "main_titles": main_titles,
                        "plate_titles": plate_titles,
                        "finals": finals,
                        "runners_up": runners_up,
                        "final_win_rate": final_win_rate,
                        "final_win_rate_display": f"{final_win_rate:.1f}%",
                        "singles_titles": st["singles_titles"],
                        "doubles_titles": st["doubles_titles"],
                        "editions_entered": editions_entered,
                        "title_badges": badges,
                        "_won": won,
                    }
                )

            if played > 0:
                match_rows.append(
                    {
                        **info,
                        "played": played,
                        "won": won,
                        "lost": lost,
                        "win_rate": win_rate,
                        "win_rate_display": f"{win_rate:.1f}%",
                        "editions_entered": editions_entered,
                        "draws_entered": draws_entered,
                    }
                )

            if draws_entered > 0:
                appearance_rows.append(
                    {
                        **info,
                        "editions_entered": editions_entered,
                        "draws_entered": draws_entered,
                        "played": played,
                        "won": won,
                        "lost": lost,
                        "titles": titles,
                    }
                )

        most_titles = [
            {k: v for k, v in row.items() if k != "_won"}
            for row in sorted(
                [r for r in title_rows if r["titles"] > 0],
                key=lambda r: (
                    -r["titles"],
                    -r["main_titles"],
                    -r["finals"],
                    -r["_won"],
                    r["competitor_name"],
                ),
            )[:max_rows]
        ]

        most_finals = [
            {k: v for k, v in row.items() if k != "_won"}
            for row in sorted(
                title_rows,
                key=lambda r: (
                    -r["finals"],
                    -r["titles"],
                    -r["main_titles"],
                    -r["_won"],
                    r["competitor_name"],
                ),
            )[:max_rows]
        ]

        most_won = sorted(
            [r for r in match_rows if r["won"] > 0],
            key=lambda r: (
                -r["won"],
                -r["win_rate"],
                -r["played"],
                r["competitor_name"],
            ),
        )[:max_rows]

        min_matches = filter_info["min_matches"]
        best_win_rate = sorted(
            [r for r in match_rows if r["played"] >= min_matches],
            key=lambda r: (
                -r["win_rate"],
                -r["won"],
                -r["played"],
                r["competitor_name"],
            ),
        )[:max_rows]

        if len(filtered_editions) > 1:
            most_appearances = sorted(
                appearance_rows,
                key=lambda r: (
                    -r["editions_entered"],
                    -r["draws_entered"],
                    -r["played"],
                    -r["won"],
                    r["competitor_name"],
                ),
            )[:max_rows]
        else:
            most_appearances = sorted(
                appearance_rows,
                key=lambda r: (
                    -r["played"],
                    -r["draws_entered"],
                    -r["won"],
                    r["competitor_name"],
                ),
            )[:max_rows]

        # Partnerships leaderboard
        top_partnerships = []
        for p in partnership_stats.values():
            if p["played"] <= 0 and p["titles"] <= 0:
                continue
            wr = round((p["won"] / p["played"]) * 100.0, 1) if p["played"] > 0 else 0.0
            pa = p["partner_a"]
            pb = p["partner_b"]
            pair_label = f"{pa['competitor_name']} & {pb['competitor_name']}"
            top_partnerships.append(
                {
                    "pair_key": p["pair_key"],
                    "partner_a_id": pa["competitor_id"],
                    "partner_a_slug": pa["competitor_slug"],
                    "partner_a_name": pa["competitor_name"],
                    "partner_a_anonymized": pa["is_anonymized"],
                    "partner_b_id": pb["competitor_id"],
                    "partner_b_slug": pb["competitor_slug"],
                    "partner_b_name": pb["competitor_name"],
                    "partner_b_anonymized": pb["is_anonymized"],
                    "draws_together": p["draws_together"],
                    "played": p["played"],
                    "won": p["won"],
                    "lost": p["lost"],
                    "win_rate": wr,
                    "win_rate_display": f"{wr:.1f}%",
                    "titles": p["titles"],
                    "main_titles": p["main_titles"],
                    "plate_titles": p["plate_titles"],
                    "finals": p["finals"],
                    "_pair_label": pair_label,
                }
            )

        top_partnerships = [
            {k: v for k, v in row.items() if k != "_pair_label"}
            for row in sorted(
                top_partnerships,
                key=lambda r: (
                    -r["won"],
                    -r["titles"],
                    -r["win_rate"],
                    -r["draws_together"],
                    r["_pair_label"],
                ),
            )[:max_rows]
        ]

        # Rivalries leaderboard
        top_rivalries = []
        for (lo_id, hi_id), (lo_wins, hi_wins, total, last_year, finals_met) in rivalries_raw.items():
            if total < 2:
                continue
            lo_info = comp_info[lo_id]
            hi_info = comp_info[hi_id]
            if (lo_wins, hi_info["competitor_name"]) >= (
                hi_wins,
                lo_info["competitor_name"],
            ):
                ca_info, ca_wins = lo_info, lo_wins
                cb_info, cb_wins = hi_info, hi_wins
            else:
                ca_info, ca_wins = hi_info, hi_wins
                cb_info, cb_wins = lo_info, lo_wins

            top_rivalries.append(
                {
                    "competitor_a_id": ca_info["competitor_id"],
                    "competitor_a_slug": ca_info["competitor_slug"],
                    "competitor_a_name": ca_info["competitor_name"],
                    "competitor_a_anonymized": ca_info["is_anonymized"],
                    "competitor_a_wins": ca_wins,
                    "competitor_b_id": cb_info["competitor_id"],
                    "competitor_b_slug": cb_info["competitor_slug"],
                    "competitor_b_name": cb_info["competitor_name"],
                    "competitor_b_anonymized": cb_info["is_anonymized"],
                    "competitor_b_wins": cb_wins,
                    "matches_played": total,
                    "last_year": last_year,
                    "finals_met": finals_met,
                }
            )

        top_rivalries.sort(
            key=lambda r: (
                -r["matches_played"],
                -r["last_year"],
                -r["finals_met"],
                r["competitor_a_name"],
                r["competitor_b_name"],
            )
        )
        top_rivalries = top_rivalries[:max_rows]

        # Grade breakdown list
        grade_breakdown = []
        if has_handicap_grades:
            for g in GRADE_SCALE:
                gs = grade_stats[g]
                if gs["entries"] <= 0 and gs["played"] <= 0:
                    continue
                wr = (
                    round((gs["won"] / gs["played"]) * 100.0, 1)
                    if gs["played"] > 0
                    else 0.0
                )
                grade_breakdown.append(
                    {
                        **gs,
                        "win_rate": wr,
                        "win_rate_display": f"{wr:.1f}%",
                    }
                )

        # Seed breakdown list
        seed_breakdown = []
        if has_seeds:
            for b in SEED_BUCKET_ORDER:
                ss = seed_stats[b]
                if ss["entries"] <= 0 and ss["played"] <= 0:
                    continue
                wr = (
                    round((ss["won"] / ss["played"]) * 100.0, 1)
                    if ss["played"] > 0
                    else 0.0
                )
                seed_breakdown.append(
                    {
                        **ss,
                        "win_rate": wr,
                        "win_rate_display": f"{wr:.1f}%",
                    }
                )

        three_pct = (
            round((three_setters_count / scored_matches) * 100.0, 1)
            if scored_matches > 0
            else 0.0
        )
        straight_pct = (
            round((straight_sets_count / scored_matches) * 100.0, 1)
            if scored_matches > 0
            else 0.0
        )
        handicap_upsets_pct = (
            round((handicap_upsets / handicap_upsets_total) * 100.0, 1)
            if handicap_upsets_total > 0
            else 0.0
        )
        seed_upsets_pct = (
            round((seed_upsets / seed_upsets_total) * 100.0, 1)
            if seed_upsets_total > 0
            else 0.0
        )

        return {
            "competition": {
                "id": competition.id,
                "name": competition.name,
                "slug": competition.slug,
                "description": competition.description or "",
                "competition_type": competition.competition_type,
                "accent_color": competition.accent_color or "",
            },
            "is_authenticated_view": authenticated,
            "filter": {
                "filter_type": filter_info["filter_type"],
                "period": filter_info["period"],
                "selected_year": filter_info["selected_year"],
                "draw_scope": filter_info["draw_scope"],
                "event": filter_info["event"],
                "filter_label": filter_info["filter_label"],
                "min_matches": filter_info["min_matches"],
            },
            "available_years": available_years,
            "available_events": available_events,
            "has_plate_draws": has_plate_draws,
            "has_handicap_grades": has_handicap_grades,
            "has_seeds": has_seeds,
            "summary": {
                "editions_count": len(editions_history),
                "draws_count": len(draws),
                "matches_played": matches_played,
                "active_players": len(active_competitor_ids),
            },
            "match_insights": {
                "completed_matches": completed_matches,
                "scored_matches": scored_matches,
                "walkovers_count": walkovers_count,
                "retirements_count": retirements_count,
                "three_setters_count": three_setters_count,
                "three_setters_pct": three_pct,
                "straight_sets_count": straight_sets_count,
                "straight_sets_pct": straight_pct,
                "tiebreaks_count": tiebreaks_count,
            },
            "editions_history": editions_history,
            "leaderboards": {
                "most_titles": most_titles,
                "most_finals": most_finals,
                "most_won": most_won,
                "best_win_rate": best_win_rate,
                "most_appearances": most_appearances,
                "top_partnerships": top_partnerships,
                "top_rivalries": top_rivalries,
            },
            "grade_breakdown": grade_breakdown,
            "handicap_upsets": handicap_upsets,
            "handicap_upsets_total": handicap_upsets_total,
            "handicap_upsets_pct": handicap_upsets_pct,
            "seed_breakdown": seed_breakdown,
            "seed_upsets": seed_upsets,
            "seed_upsets_total": seed_upsets_total,
            "seed_upsets_pct": seed_upsets_pct,
            "page_size": cls.DEFAULT_PAGE_SIZE,
        }
