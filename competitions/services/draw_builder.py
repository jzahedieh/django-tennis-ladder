import random

from django.db import transaction

from competitions.models import (
    Draw,
    DrawEntrant,
    DrawEntrantMember,
    EditionRating,
    Round,
    TournamentMatch,
)
from competitions.services.brookside_2026_tables import TBC_GRADE
from competitions.services.entries import (
    propagate_match_winner,
    sync_draw_entrant_grades_for_edition,
)
from competitions.services.handicap_engine import (
    _resolve_genders_for_competitors,
    is_tbc_competitor,
    normalize_historical_grade,
    suggest_mixed_rating,
)
from competitions.services.notifications import notify_draws_published
from competitions.services.rules import edition_uses_handicap


def _assert_no_draw_matches(draw: Draw) -> None:
    if draw.matches.exists():
        raise ValueError(
            f"Draw '{draw.name}' already has bracket matches. "
            "Reset or remove matches before changing partner pairings."
        )


def serialize_draw_entrant(
    ent: DrawEntrant,
    *,
    genders: dict[int, str],
    single_grades: dict[tuple[str, int], str],
    uses_handicap: bool | None = None,
) -> dict:
    from competitions.privacy import format_entrant_label, format_member_name

    if uses_handicap is None:
        uses_handicap = edition_uses_handicap(ent.draw.edition)

    members_out = []
    for m in sorted(ent.members.all(), key=lambda x: (x.slot, x.id or 0)):
        cid = m.competitor_id
        comp = m.competitor
        g = genders.get(cid, "") if cid else ""
        indiv_grade = ""
        if uses_handicap and cid and g in {"men", "women"}:
            indiv_grade = single_grades.get((g, cid), TBC_GRADE)
        members_out.append(
            {
                "slot": m.slot,
                "competitor_id": cid,
                "raw_name": "" if (comp is not None and comp.is_anonymized) else m.raw_name,
                "display_name": format_member_name(m, authenticated=True),
                "is_tbc_placeholder": is_tbc_competitor(comp),
                "gender": g,
                "individual_grade": indiv_grade,
            }
        )
    is_pending = bool(
        ent.feeder_match_id is not None and not ent.is_bye and len(members_out) == 0
    )
    return {
        "id": ent.id,
        "display_label": format_entrant_label(ent, authenticated=True),
        "effective_grade": ent.effective_grade,
        "seed": ent.seed,
        "is_bye": bool(ent.is_bye),
        "is_pending_feeder": is_pending,
        "feeder_match_id": ent.feeder_match_id,
        "members": members_out,
    }


def _ensure_mixed_rating_for_pair(
    draw: Draw,
    comp_a,
    comp_b,
    genders: dict[int, str],
) -> tuple[EditionRating, bool]:
    low_c, high_c = (comp_a, comp_b) if comp_a.id < comp_b.id else (comp_b, comp_a)
    ga = genders.get(comp_a.id, "")
    gb = genders.get(comp_b.id, "")
    man_comp = comp_a if ga == "men" else (comp_b if gb == "men" else None)
    woman_comp = comp_a if ga == "women" else (comp_b if gb == "women" else None)

    suggested = ""
    if man_comp is not None and woman_comp is not None:
        man_r = (
            EditionRating.objects.filter(
                edition=draw.edition, category="men", competitor=man_comp
            )
            .values_list("grade", flat=True)
            .first()
        )
        woman_r = (
            EditionRating.objects.filter(
                edition=draw.edition, category="women", competitor=woman_comp
            )
            .values_list("grade", flat=True)
            .first()
        )
        sugg = suggest_mixed_rating(
            man_grade=man_r,
            woman_grade=woman_r,
            gender_resolved=True,
            is_new_pair=True,
        )
        suggested = sugg.suggested_grade

    rating_obj, created = EditionRating.objects.get_or_create(
        edition=draw.edition,
        category=EditionRating.Category.MIXED,
        competitor_a=low_c,
        competitor_b=high_c,
        defaults={
            "grade": TBC_GRADE,
            "suggested_grade": suggested,
        },
    )
    if not created and suggested and not rating_obj.suggested_grade:
        rating_obj.suggested_grade = suggested
        rating_obj.save(update_fields=["suggested_grade", "updated_at"])
    return rating_obj, created


def _unpair_single_entrant(draw: Draw, entrant: DrawEntrant) -> tuple[int, int]:
    members = sorted(entrant.members.all(), key=lambda m: (m.slot, m.id or 0))
    if len(members) != 2:
        raise ValueError("Entrant does not have exactly 2 members to unpair.")
    m1, m2 = members[0], members[1]
    c1, c2 = m1.competitor, m2.competitor

    if m1.slot != 1:
        m1.slot = 1
        m1.save(update_fields=["slot"])

    uses_hc = edition_uses_handicap(draw.edition)
    ent2 = DrawEntrant.objects.create(
        draw=draw,
        raw_label=(c2.full_display_name if c2 else m2.raw_name)[:255],
        effective_grade=TBC_GRADE if uses_hc else "",
    )
    m2.entrant = ent2
    m2.slot = 1
    m2.save(update_fields=["entrant", "slot"])

    entrant._prefetched_objects_cache = {}
    entrant.raw_label = (c1.full_display_name if c1 else m1.raw_name)[:255]
    entrant.effective_grade = TBC_GRADE if uses_hc else ""
    entrant.seed = None
    entrant.save(update_fields=["raw_label", "effective_grade", "seed"])
    entrant.recompute_pair_key(save=True)
    ent2.recompute_pair_key(save=True)

    # Clean up auto-created un-overridden TBC Mixed rating when resetting/unpairing
    if uses_hc and draw.gender_category == Draw.GenderCategory.MIXED and c1 and c2:
        low_id, high_id = sorted((c1.id, c2.id))
        EditionRating.objects.filter(
            edition=draw.edition,
            category=EditionRating.Category.MIXED,
            competitor_a_id=low_id,
            competitor_b_id=high_id,
            grade=TBC_GRADE,
            overridden_by__isnull=True,
            override_reason="",
            notes="",
        ).delete()

    return entrant.id, ent2.id


def _pair_two_entrants(
    draw: Draw,
    ent_a: DrawEntrant,
    ent_b: DrawEntrant,
    *,
    genders: dict[int, str],
) -> tuple[DrawEntrant, bool]:
    m_a = sorted(ent_a.members.all(), key=lambda m: (m.slot, m.id or 0))
    m_b = sorted(ent_b.members.all(), key=lambda m: (m.slot, m.id or 0))
    if len(m_a) != 1 or len(m_b) != 1:
        raise ValueError("Only 1-player unpaired entrants can be paired.")

    mem_a, mem_b = m_a[0], m_b[0]
    if mem_a.competitor_id is None or mem_b.competitor_id is None:
        raise ValueError("Both entrants must link to resolved competitors before pairing.")
    if mem_a.competitor_id == mem_b.competitor_id:
        raise ValueError("Cannot pair a player with themselves.")

    comp_a, comp_b = mem_a.competitor, mem_b.competitor

    # For Mixed doubles, keep Man in slot 1 and Woman in slot 2 when resolved
    if (
        draw.gender_category == Draw.GenderCategory.MIXED
        and genders.get(comp_a.id) == "women"
        and genders.get(comp_b.id) == "men"
    ):
        mem_a.slot = 2
        mem_a.save(update_fields=["slot"])
        mem_b.entrant = ent_a
        mem_b.slot = 1
        mem_b.save(update_fields=["entrant", "slot"])
        slot1_name, slot2_name = comp_b.full_display_name, comp_a.full_display_name
    else:
        if mem_a.slot != 1:
            mem_a.slot = 1
            mem_a.save(update_fields=["slot"])
        mem_b.entrant = ent_a
        mem_b.slot = 2
        mem_b.save(update_fields=["entrant", "slot"])
        slot1_name, slot2_name = comp_a.full_display_name, comp_b.full_display_name

    ent_a._prefetched_objects_cache = {}
    ent_a.raw_label = f"{slot1_name} & {slot2_name}"[:255]
    ent_a.save(update_fields=["raw_label"])
    ent_a.recompute_pair_key(save=True)
    ent_b.delete()

    mixed_created = False
    if edition_uses_handicap(draw.edition):
        if draw.gender_category == Draw.GenderCategory.MIXED:
            _, mixed_created = _ensure_mixed_rating_for_pair(draw, comp_a, comp_b, genders)

        sync_draw_entrant_grades_for_edition(
            draw.edition,
            competitor_ids={comp_a.id, comp_b.id},
        )
    return ent_a, mixed_created


def _load_draw_competitor_context(
    draw: Draw,
) -> tuple[dict[int, str], dict[tuple[str, int], str]]:
    entrants = list(
        draw.entrants.filter(is_bye=False).prefetch_related("members__competitor")
    )
    comps_by_id = {}
    for ent in entrants:
        for mem in ent.members.all():
            if mem.competitor is not None:
                comps_by_id[mem.competitor.id] = mem.competitor

    ratings = list(draw.edition.ratings.all())
    edition_draws = list(draw.edition.draws.prefetch_related("entrants__members"))
    genders = _resolve_genders_for_competitors(comps_by_id, ratings, edition_draws)
    single_grades = {
        (r.category, r.competitor_id): normalize_historical_grade(r.grade)
        for r in ratings
        if r.category in {"men", "women"} and r.competitor_id
    }
    return genders, single_grades


def pair_draw_entrants_randomly(
    draw: Draw,
    *,
    seed: int | None = None,
    reset_existing_pairs: bool = False,
) -> dict:
    if not draw.is_doubles:
        raise ValueError(f"'{draw.name}' is a singles draw and cannot be paired.")

    with transaction.atomic():
        _assert_no_draw_matches(draw)

        if reset_existing_pairs:
            paired_entrants = [
                ent
                for ent in draw.entrants.filter(is_bye=False).prefetch_related(
                    "members__competitor"
                )
                if ent.members.count() == 2
            ]
            for ent in paired_entrants:
                _unpair_single_entrant(draw, ent)

        genders, _ = _load_draw_competitor_context(draw)
        unpaired = [
            ent
            for ent in draw.entrants.filter(is_bye=False)
            .prefetch_related("members__competitor")
            .order_by("id")
            if ent.members.count() == 1
            and ent.members.all()[0].competitor is not None
            and not is_tbc_competitor(ent.members.all()[0].competitor)
        ]

        rng = random.Random(seed)
        pairs_created = 0
        mixed_ratings_created = 0
        unresolved_gender_count = 0

        if draw.gender_category == Draw.GenderCategory.MIXED:
            men_pool: list[DrawEntrant] = []
            women_pool: list[DrawEntrant] = []
            unknown_pool: list[DrawEntrant] = []
            for ent in unpaired:
                cid = ent.members.all()[0].competitor_id
                g = genders.get(cid, "")
                if g == "men":
                    men_pool.append(ent)
                elif g == "women":
                    women_pool.append(ent)
                else:
                    unknown_pool.append(ent)

            rng.shuffle(men_pool)
            rng.shuffle(women_pool)
            pair_count = min(len(men_pool), len(women_pool))
            for i in range(pair_count):
                _, m_created = _pair_two_entrants(
                    draw, men_pool[i], women_pool[i], genders=genders
                )
                pairs_created += 1
                if m_created:
                    mixed_ratings_created += 1
            unresolved_gender_count = len(unknown_pool)
            unpaired_remaining = (
                (len(men_pool) - pair_count)
                + (len(women_pool) - pair_count)
                + unresolved_gender_count
            )
        else:
            rng.shuffle(unpaired)
            pair_count = len(unpaired) // 2
            for i in range(pair_count):
                _pair_two_entrants(
                    draw, unpaired[2 * i], unpaired[2 * i + 1], genders=genders
                )
                pairs_created += 1
            unpaired_remaining = len(unpaired) - (pair_count * 2)

        return {
            "draw_slug": draw.slug,
            "pairs_created": pairs_created,
            "unpaired_remaining": unpaired_remaining,
            "unresolved_gender_count": unresolved_gender_count,
            "mixed_ratings_created": mixed_ratings_created,
        }


def pair_draw_entrants_manually(
    draw: Draw,
    *,
    entrant_a_id: int,
    entrant_b_id: int,
) -> dict:
    if not draw.is_doubles:
        raise ValueError(f"'{draw.name}' is a singles draw and cannot be paired.")
    if entrant_a_id == entrant_b_id:
        raise ValueError("Select two different entrants to pair.")

    with transaction.atomic():
        _assert_no_draw_matches(draw)
        ent_a = (
            draw.entrants.filter(pk=entrant_a_id, is_bye=False)
            .prefetch_related("members__competitor")
            .first()
        )
        ent_b = (
            draw.entrants.filter(pk=entrant_b_id, is_bye=False)
            .prefetch_related("members__competitor")
            .first()
        )
        if ent_a is None or ent_b is None:
            raise ValueError("Both entrants must belong to this draw.")

        genders, _ = _load_draw_competitor_context(draw)
        paired, _ = _pair_two_entrants(draw, ent_a, ent_b, genders=genders)
        paired = (
            DrawEntrant.objects.prefetch_related("members__competitor")
            .get(pk=paired.pk)
        )
        genders_after, single_grades_after = _load_draw_competitor_context(draw)
        return serialize_draw_entrant(
            paired, genders=genders_after, single_grades=single_grades_after
        )


def unpair_draw_entrant(draw: Draw, *, entrant_id: int) -> dict:
    if not draw.is_doubles:
        raise ValueError(f"'{draw.name}' is a singles draw.")

    with transaction.atomic():
        _assert_no_draw_matches(draw)
        ent = (
            draw.entrants.filter(pk=entrant_id, is_bye=False)
            .prefetch_related("members__competitor")
            .first()
        )
        if ent is None:
            raise ValueError("Entrant not found in this draw.")
        id1, id2 = _unpair_single_entrant(draw, ent)
        return {
            "draw_slug": draw.slug,
            "unpaired_entrant_ids": [id1, id2],
        }


def _bye_match_slot_order(num_matches: int) -> list[int]:
    """Balanced top/bottom/quarter slot distribution for Round 1 BYEs."""
    order = [0]
    while len(order) < num_matches:
        cur = len(order) * 2
        order = [idx for pos in order for idx in (pos, cur - 1 - pos)]
    return order


def _standard_seed_line_order(draw_size: int) -> list[int]:
    """
    Return `pos_by_rank` (0-indexed list of length `draw_size`) where `pos_by_rank[r - 1]`
    is the 0-indexed Round 1 line for canonical seed rank `r` (1..draw_size).
    """
    ranks = [1]
    while len(ranks) < draw_size:
        next_size = len(ranks) * 2
        folded: list[int] = []
        for idx, r in enumerate(ranks):
            comp = next_size + 1 - r
            if idx % 2 == 0:
                folded.extend((r, comp))
            else:
                folded.extend((comp, r))
        ranks = folded
    pos_by_rank = [0] * draw_size
    for line_idx, rank in enumerate(ranks):
        pos_by_rank[rank - 1] = line_idx
    return pos_by_rank


def _build_seeded_r1_pairs(
    ready: list[DrawEntrant],
    *,
    draw_size: int,
    byes_count: int,
    bye_entrant: DrawEntrant | None,
    rng: random.Random,
) -> list[tuple[DrawEntrant, DrawEntrant, bool]]:
    """
    Place seeded entrants according to standard ITF/LTA knockout anchors
    (1 top, 2 bottom, 3-4 opposite semi-final halves, 5-8 quarters, 9-16 eighths...),
    allocate Round 1 BYEs to top seeds first, and fill remaining slots randomly.
    """
    seeded_ready = sorted(
        [e for e in ready if e.seed is not None and e.seed >= 1],
        key=lambda e: (e.seed, e.id or 0),
    )
    unseeded_ready = [e for e in ready if e.seed is None or e.seed < 1]

    pos_by_rank = _standard_seed_line_order(draw_size)
    lines: list[DrawEntrant | None] = [None] * draw_size

    half_size = draw_size // 2
    anchor_order: list[int] = [pos_by_rank[0]]
    if half_size >= 2:
        anchor_order.append(pos_by_rank[1])
    start = 2
    while start < half_size:
        end = min(start * 2, half_size)
        group = [pos_by_rank[i] for i in range(start, end)]
        rng.shuffle(group)
        anchor_order.extend(group)
        start = end

    primary_seeds = seeded_ready[:half_size]
    overflow_seeds = seeded_ready[half_size:]

    placed_seed_lines: list[int] = []
    for ent, line_idx in zip(primary_seeds, anchor_order):
        lines[line_idx] = ent
        placed_seed_lines.append(line_idx)

    # Allocate BYEs: top seeds first, then balanced remaining canonical R1 matches
    byes_remaining = byes_count
    if byes_remaining > 0 and bye_entrant is not None:
        for s_line in placed_seed_lines:
            if byes_remaining <= 0:
                break
            opp_line = s_line ^ 1
            if lines[opp_line] is None:
                lines[opp_line] = bye_entrant
                byes_remaining -= 1

        if byes_remaining > 0:
            for rank_idx in range(half_size):
                if byes_remaining <= 0:
                    break
                anchor = pos_by_rank[rank_idx]
                opp = anchor ^ 1
                if lines[anchor] is bye_entrant or lines[opp] is bye_entrant:
                    continue
                if lines[opp] is None:
                    lines[opp] = bye_entrant
                    byes_remaining -= 1

    # Fill remaining non-BYE slots with overflow seeds (if any) + shuffled unseeded entrants
    rng.shuffle(unseeded_ready)
    open_indices = [idx for idx, slot_val in enumerate(lines) if slot_val is None]
    if overflow_seeds:
        rng.shuffle(open_indices)
    remaining_entrants = overflow_seeds + unseeded_ready
    for line_idx, ent in zip(open_indices, remaining_entrants):
        lines[line_idx] = ent

    num_r1_matches = draw_size // 2
    r1_pairs: list[tuple[DrawEntrant, DrawEntrant, bool]] = []
    for idx in range(num_r1_matches):
        e_a = lines[2 * idx]
        e_b = lines[2 * idx + 1]
        assert e_a is not None and e_b is not None
        is_bye_m = bool(e_a.is_bye or e_b.is_bye)
        r1_pairs.append((e_a, e_b, is_bye_m))
    return r1_pairs


def _knockout_round_name(rounds_remaining_after_this: int, round_number: int) -> str:
    if rounds_remaining_after_this == 0:
        return "Final"
    if rounds_remaining_after_this == 1:
        return "Semi-Finals"
    if rounds_remaining_after_this == 2:
        return "Quarter-Finals"
    return f"Round {round_number}"


def generate_knockout_bracket(
    draw: Draw,
    *,
    seed: int | None = None,
    force_reset: bool = False,
    ignore_unpaired: bool = False,
) -> dict:
    decided_outcomes = {
        TournamentMatch.OutcomeType.COMPLETED,
        TournamentMatch.OutcomeType.WALKOVER,
        TournamentMatch.OutcomeType.RETIRED,
        TournamentMatch.OutcomeType.DEFAULT,
    }

    with transaction.atomic():
        existing_matches = list(draw.matches.select_related("round").all())
        if existing_matches:
            has_played = any(
                m.outcome_type in decided_outcomes
                or (
                    m.winner_id is not None
                    and m.outcome_type != TournamentMatch.OutcomeType.BYE
                )
                for m in existing_matches
            )
            if has_played:
                raise ValueError(
                    "Cannot regenerate bracket: one or more matches already have recorded results."
                )
            if not force_reset:
                raise ValueError(
                    f"Bracket already exists for '{draw.name}'. "
                    "Use force_reset=true to regenerate an unplayed bracket."
                )

        non_bye_entrants = list(
            draw.entrants.filter(is_bye=False)
            .prefetch_related("members__competitor")
            .order_by("seed", "id")
        )
        if draw.is_doubles:
            solo = [e for e in non_bye_entrants if e.members.count() < 2]
            if solo and not ignore_unpaired:
                raise ValueError(
                    f"{len(solo)} unpaired player(s) remain in '{draw.name}'. "
                    "Pair them first or enable ignore-unpaired."
                )
            ready = [e for e in non_bye_entrants if e.members.count() >= 2]
        else:
            ready = non_bye_entrants

        if len(ready) < 2:
            raise ValueError(
                f"Need at least 2 ready entrants in '{draw.name}' to generate a bracket (found {len(ready)})."
            )

        preserved_deadlines: dict[str, object] = {}
        preserved_final_schedule: dict[str, object] | None = None
        if existing_matches or draw.rounds.exists():
            max_rn = max((rnd.round_number for rnd in draw.rounds.all()), default=0)
            for rnd in draw.rounds.all():
                if rnd.deadline_date:
                    preserved_deadlines[rnd.name] = rnd.deadline_date
            for m in existing_matches:
                if (
                    max_rn
                    and m.round_id is not None
                    and m.position_in_round == 1
                    and (
                        m.round.round_number == max_rn
                        or (m.round.name or "").strip().lower() == "final"
                    )
                    and (
                        (m.scheduled_court or "").strip()
                        or m.scheduled_start_time is not None
                        or m.schedule_slot_order is not None
                        or (m.schedule_note or "").strip()
                    )
                ):
                    preserved_final_schedule = {
                        "scheduled_court": m.scheduled_court,
                        "scheduled_start_time": m.scheduled_start_time,
                        "schedule_slot_order": m.schedule_slot_order,
                        "schedule_note": m.schedule_note,
                    }
                    break
            draw.matches.all().delete()
            draw.rounds.all().delete()
            draw.entrants.filter(is_bye=True).delete()
            draw.champion_entrant = None
            draw.runner_up_entrant = None
            draw.save(update_fields=["champion_entrant", "runner_up_entrant"])

        draw_size = 1 << (len(ready) - 1).bit_length()
        draw_size = max(2, draw_size)
        num_r1_matches = draw_size // 2
        byes_count = draw_size - len(ready)
        total_rounds = draw_size.bit_length() - 1

        bye_entrant = None
        if byes_count > 0:
            bye_entrant = DrawEntrant.objects.create(
                draw=draw,
                is_bye=True,
                raw_label="BYE",
                effective_grade="",
            )

        rng = random.Random(seed)
        has_seeds = any(e.seed is not None and e.seed >= 1 for e in ready)
        if has_seeds:
            r1_pairs = _build_seeded_r1_pairs(
                ready,
                draw_size=draw_size,
                byes_count=byes_count,
                bye_entrant=bye_entrant,
                rng=rng,
            )
        else:
            shuffled = list(ready)
            rng.shuffle(shuffled)

            bye_positions = set(_bye_match_slot_order(num_r1_matches)[:byes_count])

            # First place 1 real entrant in every Round 1 match receiving a BYE,
            # and 2 real entrants in every non-BYE Round 1 match.
            iter_entrants = iter(shuffled)
            r1_pairs = []
            for idx in range(num_r1_matches):
                if idx in bye_positions and bye_entrant is not None:
                    real_e = next(iter_entrants)
                    if idx % 2 == 0:
                        r1_pairs.append((real_e, bye_entrant, True))
                    else:
                        r1_pairs.append((bye_entrant, real_e, True))
                else:
                    e_a = next(iter_entrants)
                    e_b = next(iter_entrants)
                    r1_pairs.append((e_a, e_b, False))

        rounds_created: list[Round] = []
        matches_by_round: list[list[TournamentMatch]] = []
        finals_default = draw.edition.end_date

        for rn in range(1, total_rounds + 1):
            r_name = _knockout_round_name(total_rounds - rn, rn)
            r_deadline = preserved_deadlines.get(r_name)
            if r_deadline is None and total_rounds - rn == 0:
                r_deadline = finals_default
            r_obj = Round.objects.create(
                draw=draw,
                round_number=rn,
                name=r_name,
                deadline_date=r_deadline,
            )
            rounds_created.append(r_obj)
            match_count = draw_size // (2**rn)
            round_matches: list[TournamentMatch] = []

            if rn == 1:
                for idx, (e_a, e_b, is_bye_m) in enumerate(r1_pairs, start=1):
                    winner = None
                    outcome = TournamentMatch.OutcomeType.UNPLAYED
                    if is_bye_m:
                        outcome = TournamentMatch.OutcomeType.BYE
                        winner = e_b if e_a.is_bye else e_a
                    sched_kwargs = (
                        preserved_final_schedule
                        if (
                            preserved_final_schedule
                            and rn == total_rounds
                            and idx == 1
                        )
                        else {}
                    )
                    m = TournamentMatch.objects.create(
                        draw=draw,
                        round=r_obj,
                        position_in_round=idx,
                        source_key=f"r1-m{idx}",
                        entrant_a=e_a,
                        entrant_b=e_b,
                        winner=winner,
                        outcome_type=outcome,
                        **sched_kwargs,
                    )
                    round_matches.append(m)
            else:
                prev_matches = matches_by_round[-1]
                for idx in range(1, match_count + 1):
                    src_a = prev_matches[2 * idx - 2]
                    src_b = prev_matches[2 * idx - 1]
                    sched_kwargs = (
                        preserved_final_schedule
                        if (
                            preserved_final_schedule
                            and rn == total_rounds
                            and idx == 1
                        )
                        else {}
                    )
                    m = TournamentMatch.objects.create(
                        draw=draw,
                        round=r_obj,
                        position_in_round=idx,
                        source_key=f"r{rn}-m{idx}",
                        source_match_a=src_a,
                        source_match_b=src_b,
                        outcome_type=TournamentMatch.OutcomeType.UNPLAYED,
                        **sched_kwargs,
                    )
                    round_matches.append(m)

            matches_by_round.append(round_matches)

        # Propagate Round 1 BYE winners into Round 2 slots
        for m in matches_by_round[0]:
            if m.winner_id is not None:
                propagate_match_winner(m)

        draw.draw_format = Draw.DrawFormat.KNOCKOUT
        draw.draw_size = draw_size
        draw.save(update_fields=["draw_format", "draw_size"])
        notify_draws_published(draw.edition, draws=[draw])

        return {
            "draw_slug": draw.slug,
            "draw_size": draw_size,
            "entrants_placed": len(ready),
            "byes_count": byes_count,
            "rounds_created": len(rounds_created),
            "matches_created": sum(len(ms) for ms in matches_by_round),
        }
