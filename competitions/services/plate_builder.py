import random

from django.db import transaction
from django.db.models import Q

from competitions.models import (
    Draw,
    DrawEntrant,
    DrawEntrantMember,
    Round,
    TournamentMatch,
)
from competitions.privacy import format_entrant_label, short_round_tag
from competitions.services.draw_builder import (
    _bye_match_slot_order,
    _knockout_round_name,
)
from competitions.services.entries import propagate_match_winner
from competitions.services.handicap import (
    HandicapCalculationError,
    calculate_handicap,
    calculate_handicap_for_competitors,
)
from competitions.services.handicap_engine import normalize_historical_grade
from competitions.services.notifications import notify_draws_published

DECIDED_OUTCOMES = {
    TournamentMatch.OutcomeType.COMPLETED,
    TournamentMatch.OutcomeType.WALKOVER,
    TournamentMatch.OutcomeType.RETIRED,
    TournamentMatch.OutcomeType.DEFAULT,
}


def compute_match_handicap_snapshot(match_obj: TournamentMatch) -> dict | None:
    """Compute Table 1/2 handicap snapshot if both entrants are resolved real sides."""
    draw = match_obj.draw
    edition = draw.edition
    if (
        edition.handicap_ruleset is None
        or match_obj.entrant_a is None
        or match_obj.entrant_b is None
        or match_obj.entrant_a.is_bye
        or match_obj.entrant_b.is_bye
        or draw.gender_category not in {"men", "women", "mixed"}
    ):
        return None

    members_a = list(match_obj.entrant_a.members.order_by("slot"))
    members_b = list(match_obj.entrant_b.members.order_by("slot"))
    if (match_obj.entrant_a.feeder_match_id and not members_a) or (
        match_obj.entrant_b.feeder_match_id and not members_b
    ):
        return None

    try:
        comp_ids_a = [m.competitor_id for m in members_a if m.competitor_id is not None]
        comp_ids_b = [m.competitor_id for m in members_b if m.competitor_id is not None]
        expected = 2 if (draw.is_doubles or draw.gender_category == "mixed") else 1
        if len(comp_ids_a) == expected and len(comp_ids_b) == expected:
            hc = calculate_handicap_for_competitors(
                edition=edition,
                category=draw.gender_category,
                is_doubles=bool(draw.is_doubles),
                side_a_competitor_ids=comp_ids_a,
                side_b_competitor_ids=comp_ids_b,
            )
        else:
            eff_a = normalize_historical_grade(match_obj.entrant_a.effective_grade)
            eff_b = normalize_historical_grade(match_obj.entrant_b.effective_grade)
            hc = calculate_handicap(
                ruleset=edition.handicap_ruleset,
                category=draw.gender_category,
                is_doubles=bool(draw.is_doubles),
                side_a_grades=[eff_a],
                side_b_grades=[eff_b],
            )
        return hc.to_dict()
    except HandicapCalculationError:
        return None


def find_existing_plate_draw(main_draw: Draw) -> Draw | None:
    return (
        Draw.objects.filter(edition=main_draw.edition, is_plate=True)
        .filter(Q(parent_draw=main_draw) | Q(slug=f"{main_draw.slug}-plate"))
        .order_by("-parent_draw_id", "id")
        .first()
    )


def _draw_has_played_matches(draw: Draw) -> bool:
    return any(
        m.outcome_type in DECIDED_OUTCOMES
        or (
            m.winner_id is not None
            and m.outcome_type != TournamentMatch.OutcomeType.BYE
        )
        for m in draw.matches.all()
    )


def preview_plate_candidates(main_draw: Draw) -> dict:
    """
    Build the eligible/conditional Plate Draw entrant list from a Main Draw's
    Round 1 losers + Round 2 first-match losers for Round 1 BYE recipients.
    """
    if main_draw.is_plate:
        raise ValueError(f"'{main_draw.name}' is already a Plate draw.")

    existing_plate = find_existing_plate_draw(main_draw)
    existing_plate_matches_count = (
        existing_plate.matches.count() if existing_plate is not None else 0
    )
    existing_plate_has_played = (
        _draw_has_played_matches(existing_plate)
        if existing_plate is not None
        else False
    )

    matches = list(
        main_draw.matches.filter(round__round_number__in=[1, 2])
        .select_related(
            "round",
            "source_match_a",
            "source_match_b",
            "entrant_a",
            "entrant_b",
            "winner",
        )
        .prefetch_related(
            "entrant_a__members__competitor",
            "entrant_b__members__competitor",
            "winner__members__competitor",
        )
        .order_by("round__round_number", "position_in_round")
    )
    r1_matches = [m for m in matches if m.round.round_number == 1]
    r2_matches = [m for m in matches if m.round.round_number == 2]

    candidates: list[dict] = []
    r1_bye_match_ids: set[int] = set()
    r1_bye_entrant_by_match: dict[int, DrawEntrant] = {}
    r1_bye_winner_ids: set[int] = set()

    # Pass 1: Round 1 matches (record BYE recipients + confirmed/conditional R1 losers)
    for m in r1_matches:
        ent_a = m.entrant_a
        ent_b = m.entrant_b
        is_bye_match = bool(
            m.outcome_type == TournamentMatch.OutcomeType.BYE
            or (ent_a and ent_a.is_bye)
            or (ent_b and ent_b.is_bye)
        )
        if is_bye_match:
            r1_bye_match_ids.add(m.id)
            adv = m.winner
            if adv is None or adv.is_bye:
                if ent_a and not ent_a.is_bye:
                    adv = ent_a
                elif ent_b and not ent_b.is_bye:
                    adv = ent_b
                else:
                    adv = None
            if adv is not None and not adv.is_bye:
                r1_bye_entrant_by_match[m.id] = adv
                r1_bye_winner_ids.add(adv.id)
            continue

        if ent_a is None or ent_b is None:
            continue

        a_lbl = format_entrant_label(ent_a, authenticated=True)
        b_lbl = format_entrant_label(ent_b, authenticated=True)

        if m.winner_id is not None:
            loser = ent_b if m.winner_id == ent_a.id else ent_a
            winner_ent = ent_a if m.winner_id == ent_a.id else ent_b
            if loser.is_bye:
                continue
            loser_lbl = format_entrant_label(loser, authenticated=True)
            winner_lbl = format_entrant_label(winner_ent, authenticated=True)
            suffix = (
                " (walkover)"
                if m.outcome_type == TournamentMatch.OutcomeType.WALKOVER
                else ""
            )
            candidates.append(
                {
                    "slot_key": f"m:{m.id}:loser",
                    "kind": "confirmed",
                    "source_round_number": 1,
                    "source_round_name": m.round.name,
                    "main_match_id": m.id,
                    "main_entrant_id": loser.id,
                    "eligible_entrant_id": None,
                    "display_label": loser_lbl,
                    "effective_grade": loser.effective_grade or "",
                    "main_outcome_type": m.outcome_type,
                    "detail": f"Lost {m.round.name} vs {winner_lbl}{suffix}",
                    "plate_opt_out": bool(loser.plate_opt_out),
                    "default_included": not bool(loser.plate_opt_out),
                }
            )
        else:
            candidates.append(
                {
                    "slot_key": f"m:{m.id}:either",
                    "kind": "conditional_either",
                    "source_round_number": 1,
                    "source_round_name": m.round.name,
                    "main_match_id": m.id,
                    "main_entrant_id": None,
                    "eligible_entrant_id": None,
                    "display_label": f"{a_lbl} or {b_lbl}",
                    "effective_grade": "",
                    "main_outcome_type": m.outcome_type,
                    "detail": f"Loser of {m.round.name}: {a_lbl} vs {b_lbl}",
                    "plate_opt_out": False,
                    "default_included": True,
                }
            )

    # Pass 2: Round 2 matches involving at least one R1 BYE recipient
    for m2 in r2_matches:
        a_had_bye = bool(
            (m2.source_match_a_id in r1_bye_match_ids)
            or (
                not m2.source_match_a_id
                and m2.entrant_a_id is not None
                and m2.entrant_a_id in r1_bye_winner_ids
            )
        )
        b_had_bye = bool(
            (m2.source_match_b_id in r1_bye_match_ids)
            or (
                not m2.source_match_b_id
                and m2.entrant_b_id is not None
                and m2.entrant_b_id in r1_bye_winner_ids
            )
        )
        if not a_had_bye and not b_had_bye:
            continue

        ent_a = m2.entrant_a or (
            r1_bye_entrant_by_match.get(m2.source_match_a_id)
            if m2.source_match_a_id
            else None
        )
        ent_b = m2.entrant_b or (
            r1_bye_entrant_by_match.get(m2.source_match_b_id)
            if m2.source_match_b_id
            else None
        )

        if a_had_bye and b_had_bye:
            if ent_a is None or ent_b is None:
                continue
            a_lbl = format_entrant_label(ent_a, authenticated=True)
            b_lbl = format_entrant_label(ent_b, authenticated=True)
            if m2.winner_id is not None:
                loser = ent_b if m2.winner_id == ent_a.id else ent_a
                winner_ent = ent_a if m2.winner_id == ent_a.id else ent_b
                if loser.is_bye:
                    continue
                suffix = (
                    " (walkover)"
                    if m2.outcome_type == TournamentMatch.OutcomeType.WALKOVER
                    else ""
                )
                candidates.append(
                    {
                        "slot_key": f"m:{m2.id}:loser",
                        "kind": "confirmed",
                        "source_round_number": 2,
                        "source_round_name": m2.round.name,
                        "main_match_id": m2.id,
                        "main_entrant_id": loser.id,
                        "eligible_entrant_id": None,
                        "display_label": format_entrant_label(loser, authenticated=True),
                        "effective_grade": loser.effective_grade or "",
                        "main_outcome_type": m2.outcome_type,
                        "detail": f"Lost {m2.round.name} vs {format_entrant_label(winner_ent, authenticated=True)} (both R1 BYE){suffix}",
                        "plate_opt_out": bool(loser.plate_opt_out),
                        "default_included": not bool(loser.plate_opt_out),
                    }
                )
            else:
                candidates.append(
                    {
                        "slot_key": f"m:{m2.id}:either",
                        "kind": "conditional_either",
                        "source_round_number": 2,
                        "source_round_name": m2.round.name,
                        "main_match_id": m2.id,
                        "main_entrant_id": None,
                        "eligible_entrant_id": None,
                        "display_label": f"{a_lbl} or {b_lbl}",
                        "effective_grade": "",
                        "main_outcome_type": m2.outcome_type,
                        "detail": f"Loser of {m2.round.name} (both had R1 BYE)",
                        "plate_opt_out": False,
                        "default_included": True,
                    }
                )
        else:
            bye_ent = ent_a if a_had_bye else ent_b
            opp_ent = ent_b if a_had_bye else ent_a
            if bye_ent is None or bye_ent.is_bye:
                continue
            bye_lbl = format_entrant_label(bye_ent, authenticated=True)
            opp_lbl = (
                format_entrant_label(opp_ent, authenticated=True)
                if opp_ent is not None and not opp_ent.is_bye
                else "R1 winner"
            )
            tag = short_round_tag(m2.round)

            if m2.winner_id is not None:
                if m2.winner_id == bye_ent.id:
                    # BYE recipient won their first match: eliminated from Plate eligibility
                    continue
                suffix = (
                    " (walkover)"
                    if m2.outcome_type == TournamentMatch.OutcomeType.WALKOVER
                    else ""
                )
                candidates.append(
                    {
                        "slot_key": f"m:{m2.id}:loser",
                        "kind": "confirmed",
                        "source_round_number": 2,
                        "source_round_name": m2.round.name,
                        "main_match_id": m2.id,
                        "main_entrant_id": bye_ent.id,
                        "eligible_entrant_id": bye_ent.id,
                        "display_label": bye_lbl,
                        "effective_grade": bye_ent.effective_grade or "",
                        "main_outcome_type": m2.outcome_type,
                        "detail": f"Lost {m2.round.name} vs {opp_lbl} (after R1 BYE){suffix}",
                        "plate_opt_out": bool(bye_ent.plate_opt_out),
                        "default_included": not bool(bye_ent.plate_opt_out),
                    }
                )
            else:
                candidates.append(
                    {
                        "slot_key": f"m:{m2.id}:if_loses:{bye_ent.id}",
                        "kind": "conditional_single",
                        "source_round_number": 2,
                        "source_round_name": m2.round.name,
                        "main_match_id": m2.id,
                        "main_entrant_id": None,
                        "eligible_entrant_id": bye_ent.id,
                        "display_label": f"{bye_lbl} (if loses {tag})",
                        "effective_grade": bye_ent.effective_grade or "",
                        "main_outcome_type": m2.outcome_type,
                        "detail": f"Had R1 BYE; enters Plate only if loses {m2.round.name} vs {opp_lbl} (otherwise BYE)",
                        "plate_opt_out": bool(bye_ent.plate_opt_out),
                        "default_included": not bool(bye_ent.plate_opt_out),
                    }
                )

    confirmed_count = sum(1 for c in candidates if c["kind"] == "confirmed")
    cond_either_count = sum(1 for c in candidates if c["kind"] == "conditional_either")
    cond_single_count = sum(1 for c in candidates if c["kind"] == "conditional_single")
    total_n = len(candidates)
    if total_n >= 2:
        proj_size = max(2, 1 << (total_n - 1).bit_length())
        proj_byes = proj_size - total_n
        active_r1_slots = 2 * ((proj_size // 2) - proj_byes)
    else:
        proj_size = 0
        proj_byes = 0
        active_r1_slots = 0

    return {
        "main_draw_slug": main_draw.slug,
        "main_draw_name": main_draw.name,
        "existing_plate_slug": existing_plate.slug if existing_plate else None,
        "existing_plate_name": existing_plate.name if existing_plate else None,
        "existing_plate_matches_count": existing_plate_matches_count,
        "existing_plate_has_played_matches": existing_plate_has_played,
        "confirmed_count": confirmed_count,
        "conditional_either_count": cond_either_count,
        "conditional_single_count": cond_single_count,
        "projected_draw_size": proj_size,
        "projected_byes_count": proj_byes,
        "active_r1_slots": active_r1_slots,
        "conditional_exceeds_r1_slots": (cond_either_count + cond_single_count) > active_r1_slots,
        "candidates": candidates,
    }


def generate_plate_draw(
    main_draw: Draw,
    *,
    excluded_slot_keys: list[str] | None = None,
    seed: int | None = None,
    force_reset: bool = False,
) -> dict:
    """
    Create or regenerate a Plate knockout draw from Main Draw Round 1 / Round 2
    first-match losers, placing conditional feeder slots into Plate Round 1 so
    BYEs are allocated to confirmed entrants first.
    """
    excluded = set(excluded_slot_keys or [])

    with transaction.atomic():
        preview = preview_plate_candidates(main_draw)
        selected = [
            c for c in preview["candidates"] if c["slot_key"] not in excluded
        ]
        if len(selected) < 2:
            raise ValueError(
                f"Need at least 2 entrants selected to generate a Plate draw for '{main_draw.name}'."
            )

        plate_draw = find_existing_plate_draw(main_draw)
        preserved_deadlines: dict[str, object] = {}
        preserved_final_schedule: dict[str, object] | None = None

        if plate_draw is not None:
            if _draw_has_played_matches(plate_draw):
                raise ValueError(
                    f"Plate draw '{plate_draw.name}' already has recorded match results."
                )
            if plate_draw.matches.exists() and not force_reset:
                raise ValueError(
                    f"Plate draw '{plate_draw.name}' already exists. Pass force_reset=true to regenerate the unplayed bracket."
                )
            max_rn = max((rnd.round_number for rnd in plate_draw.rounds.all()), default=0)
            for rnd in plate_draw.rounds.all():
                if rnd.deadline_date:
                    preserved_deadlines[rnd.name] = rnd.deadline_date
            for m in plate_draw.matches.select_related("round").all():
                if (
                    max_rn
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
            if plate_draw.parent_draw_id != main_draw.id:
                plate_draw.parent_draw = main_draw
                plate_draw.save(update_fields=["parent_draw"])
            plate_draw.matches.all().delete()
            plate_draw.rounds.all().delete()
            plate_draw.entrants.all().delete()
            plate_draw.champion_entrant = None
            plate_draw.runner_up_entrant = None
            plate_draw.save(update_fields=["champion_entrant", "runner_up_entrant"])
        else:
            plate_draw = Draw.objects.create(
                edition=main_draw.edition,
                name=f"{main_draw.name} Plate",
                slug=f"{main_draw.slug}-plate",
                gender_category=main_draw.gender_category,
                is_doubles=bool(main_draw.is_doubles),
                draw_format=Draw.DrawFormat.KNOCKOUT,
                is_plate=True,
                parent_draw=main_draw,
            )

        main_entrants_by_id = {
            e.id: e
            for e in main_draw.entrants.prefetch_related("members__competitor")
        }

        confirmed_ents: list[DrawEntrant] = []
        cond_either_ents: list[DrawEntrant] = []
        cond_single_ents: list[DrawEntrant] = []

        for cand in selected:
            if cand["kind"] == "confirmed":
                src_ent = main_entrants_by_id[cand["main_entrant_id"]]
                p_ent = DrawEntrant.objects.create(
                    draw=plate_draw,
                    raw_label=src_ent.raw_label[:255],
                    effective_grade=src_ent.effective_grade or "",
                    feeder_match_id=cand["main_match_id"],
                    feeder_eligible_entrant_id=cand["eligible_entrant_id"],
                )
                for m in src_ent.members.order_by("slot", "id"):
                    DrawEntrantMember.objects.create(
                        entrant=p_ent,
                        competitor_id=m.competitor_id,
                        slot=m.slot,
                        raw_name=m.raw_name[:150],
                    )
                p_ent.recompute_pair_key(save=True)
                confirmed_ents.append(p_ent)
            else:
                p_ent = DrawEntrant.objects.create(
                    draw=plate_draw,
                    raw_label=cand["display_label"][:255],
                    effective_grade="",
                    feeder_match_id=cand["main_match_id"],
                    feeder_eligible_entrant_id=(
                        cand["eligible_entrant_id"]
                        if cand["kind"] == "conditional_single"
                        else None
                    ),
                )
                if cand["kind"] == "conditional_single":
                    cond_single_ents.append(p_ent)
                else:
                    cond_either_ents.append(p_ent)

        total_n = len(selected)
        draw_size = max(2, 1 << (total_n - 1).bit_length())
        num_r1 = draw_size // 2
        byes_count = draw_size - total_n
        total_rounds = draw_size.bit_length() - 1

        bye_entrant = None
        if byes_count > 0:
            bye_entrant = DrawEntrant.objects.create(
                draw=plate_draw,
                is_bye=True,
                raw_label="BYE",
                effective_grade="",
            )

        rng = random.Random(seed)
        rng.shuffle(confirmed_ents)
        rng.shuffle(cond_either_ents)
        rng.shuffle(cond_single_ents)

        bye_positions = set(_bye_match_slot_order(num_r1)[:byes_count])
        active_positions = [i for i in range(num_r1) if i not in bye_positions]
        rng.shuffle(active_positions)

        # Allocate R1 BYE slots to confirmed entrants first so pending conditional
        # slots stay in Round 1 whenever enough confirmed entrants exist.
        def _pop_for_bye() -> tuple[DrawEntrant, bool]:
            if confirmed_ents:
                return confirmed_ents.pop(), False
            if cond_either_ents:
                return cond_either_ents.pop(), True
            return cond_single_ents.pop(), True

        r1_slots: dict[int, tuple[DrawEntrant, DrawEntrant, bool, bool]] = {}
        for pos in sorted(bye_positions):
            assert bye_entrant is not None
            real_ent, ent_is_pending = _pop_for_bye()
            if pos % 2 == 0:
                r1_slots[pos] = (real_ent, bye_entrant, True, ent_is_pending)
            else:
                r1_slots[pos] = (bye_entrant, real_ent, True, ent_is_pending)

        # Pair active R1 matches: prefer pairing single-conditional R2 BYE slots
        # against confirmed entrants before anything else.
        conditional_in_r1 = 0
        confirmed_left = list(confirmed_ents)
        either_left = list(cond_either_ents)
        rng.shuffle(confirmed_left)
        rng.shuffle(either_left)
        combined_pool: list[DrawEntrant] | None = None

        def _pop_opponent_for_single() -> DrawEntrant:
            if confirmed_left:
                return confirmed_left.pop()
            if either_left:
                return either_left.pop()
            return cond_single_ents.pop()

        for pos in active_positions:
            if cond_single_ents:
                s_ent = cond_single_ents.pop()
                opp_ent = _pop_opponent_for_single()
                conditional_in_r1 += 1
                if opp_ent.feeder_match_id and not opp_ent.members.exists():
                    conditional_in_r1 += 1
                pair = (s_ent, opp_ent) if rng.random() < 0.5 else (opp_ent, s_ent)
                r1_slots[pos] = (pair[0], pair[1], False, False)
            else:
                if combined_pool is None:
                    combined_pool = confirmed_left + either_left
                    rng.shuffle(combined_pool)
                    confirmed_left.clear()
                    either_left.clear()
                if len(combined_pool) < 2:
                    raise ValueError("Internal error assigning Plate Round 1 slots.")
                e1 = combined_pool.pop()
                e2 = combined_pool.pop()
                if e1.feeder_match_id and not e1.members.exists():
                    conditional_in_r1 += 1
                if e2.feeder_match_id and not e2.members.exists():
                    conditional_in_r1 += 1
                pair = (e1, e2) if rng.random() < 0.5 else (e2, e1)
                r1_slots[pos] = (pair[0], pair[1], False, False)

        # Build Round and Match rows
        rounds_created: list[Round] = []
        matches_by_round: list[list[TournamentMatch]] = []
        finals_default = main_draw.edition.end_date

        for rn in range(1, total_rounds + 1):
            r_name = _knockout_round_name(total_rounds - rn, rn)
            r_deadline = preserved_deadlines.get(r_name)
            if r_deadline is None and total_rounds - rn == 0:
                r_deadline = finals_default
            r_obj = Round.objects.create(
                draw=plate_draw,
                round_number=rn,
                name=r_name,
                deadline_date=r_deadline,
            )
            rounds_created.append(r_obj)
            match_count = draw_size // (2**rn)
            round_matches: list[TournamentMatch] = []

            if rn == 1:
                for pos in range(num_r1):
                    idx = pos + 1
                    e_a, e_b, is_bye_m, bye_target_pending = r1_slots[pos]
                    winner = None
                    outcome = TournamentMatch.OutcomeType.UNPLAYED
                    if is_bye_m and not bye_target_pending:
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
                    m_obj = TournamentMatch.objects.create(
                        draw=plate_draw,
                        round=r_obj,
                        position_in_round=idx,
                        source_key=f"r1-m{idx}",
                        entrant_a=e_a,
                        entrant_b=e_b,
                        winner=winner,
                        outcome_type=outcome,
                        **sched_kwargs,
                    )
                    if not is_bye_m:
                        snap = compute_match_handicap_snapshot(m_obj)
                        if snap is not None:
                            m_obj.handicap_snapshot_json = snap
                            m_obj.save(update_fields=["handicap_snapshot_json"])
                    round_matches.append(m_obj)
            else:
                prev_matches = matches_by_round[-1]
                for idx in range(1, match_count + 1):
                    sched_kwargs = (
                        preserved_final_schedule
                        if (
                            preserved_final_schedule
                            and rn == total_rounds
                            and idx == 1
                        )
                        else {}
                    )
                    m_obj = TournamentMatch.objects.create(
                        draw=plate_draw,
                        round=r_obj,
                        position_in_round=idx,
                        source_key=f"r{rn}-m{idx}",
                        source_match_a=prev_matches[2 * idx - 2],
                        source_match_b=prev_matches[2 * idx - 1],
                        outcome_type=TournamentMatch.OutcomeType.UNPLAYED,
                        **sched_kwargs,
                    )
                    round_matches.append(m_obj)

            matches_by_round.append(round_matches)

        for m in matches_by_round[0]:
            if m.winner_id is not None:
                propagate_match_winner(m)

        plate_draw.draw_format = Draw.DrawFormat.KNOCKOUT
        plate_draw.draw_size = draw_size
        plate_draw.save(update_fields=["draw_format", "draw_size"])
        notify_draws_published(plate_draw.edition, draws=[plate_draw])

        return {
            "plate_draw_slug": plate_draw.slug,
            "plate_draw_name": plate_draw.name,
            "draw_size": draw_size,
            "entrants_placed": total_n,
            "confirmed_count": preview["confirmed_count"] - sum(
                1
                for c in preview["candidates"]
                if c["kind"] == "confirmed" and c["slot_key"] in excluded
            ),
            "conditional_count": sum(
                1 for c in selected if c["kind"] != "confirmed"
            ),
            "conditional_in_r1_count": conditional_in_r1,
            "byes_count": byes_count,
            "rounds_created": len(rounds_created),
            "matches_created": sum(len(ms) for ms in matches_by_round),
        }


def _build_pending_feeder_label(plate_ent: DrawEntrant) -> str:
    return format_entrant_label(plate_ent, authenticated=True) or "TBD"


def _clear_downstream_slot(plate_match: TournamentMatch, prev_winner_id: int | None) -> list[int]:
    """Remove an auto-advanced entrant from downstream unplayed matches."""
    if prev_winner_id is None:
        return []
    cleared_ids: list[int] = []
    for next_m in TournamentMatch.objects.filter(source_match_a=plate_match):
        if next_m.entrant_a_id == prev_winner_id and next_m.outcome_type in {
            TournamentMatch.OutcomeType.UNPLAYED,
            TournamentMatch.OutcomeType.BYE,
        }:
            old_w = next_m.winner_id
            next_m.entrant_a = None
            fields = ["entrant_a"]
            if old_w == prev_winner_id or (next_m.outcome_type == TournamentMatch.OutcomeType.BYE and old_w is not None):
                next_m.winner = None
                next_m.outcome_type = TournamentMatch.OutcomeType.UNPLAYED
                fields.extend(["winner", "outcome_type"])
            next_m.save(update_fields=fields)
            cleared_ids.append(next_m.id)
            if old_w:
                cleared_ids.extend(_clear_downstream_slot(next_m, old_w))
    for next_m in TournamentMatch.objects.filter(source_match_b=plate_match):
        if next_m.entrant_b_id == prev_winner_id and next_m.outcome_type in {
            TournamentMatch.OutcomeType.UNPLAYED,
            TournamentMatch.OutcomeType.BYE,
        }:
            old_w = next_m.winner_id
            next_m.entrant_b = None
            fields = ["entrant_b"]
            if old_w == prev_winner_id or (next_m.outcome_type == TournamentMatch.OutcomeType.BYE and old_w is not None):
                next_m.winner = None
                next_m.outcome_type = TournamentMatch.OutcomeType.UNPLAYED
                fields.extend(["winner", "outcome_type"])
            next_m.save(update_fields=fields)
            cleared_ids.append(next_m.id)
            if old_w:
                cleared_ids.extend(_clear_downstream_slot(next_m, old_w))
    return cleared_ids


def resolve_plate_feeders_for_match(main_match: TournamentMatch) -> list[int]:
    """
    When a Main Draw match is decided or cleared, update any linked Plate
    DrawEntrant feeder slots, their Plate match BYE state, and Plate R2 advancement.
    """
    plate_entrants = list(
        DrawEntrant.objects.filter(feeder_match=main_match)
        .select_related(
            "draw__edition__handicap_ruleset",
            "feeder_match__round",
            "feeder_match__entrant_a",
            "feeder_match__entrant_b",
            "feeder_eligible_entrant",
        )
        .prefetch_related(
            "members__competitor",
            "feeder_match__entrant_a__members__competitor",
            "feeder_match__entrant_b__members__competitor",
            "feeder_eligible_entrant__members__competitor",
        )
    )
    if not plate_entrants:
        return []

    affected_match_ids: list[int] = []

    for plate_ent in plate_entrants:
        pm = (
            TournamentMatch.objects.filter(draw=plate_ent.draw)
            .filter(Q(entrant_a=plate_ent) | Q(entrant_b=plate_ent))
            .select_related("draw__edition__handicap_ruleset", "round", "entrant_a", "entrant_b")
            .prefetch_related("entrant_a__members__competitor", "entrant_b__members__competitor")
            .order_by("round__round_number", "position_in_round")
            .first()
        )
        if pm is not None and pm.outcome_type in DECIDED_OUTCOMES:
            # Never overwrite an already-played Plate match
            continue

        other = (
            (pm.entrant_b if pm.entrant_a_id == plate_ent.id else pm.entrant_a)
            if pm is not None
            else None
        )
        other_is_pending = bool(
            other is not None
            and other.feeder_match_id is not None
            and not other.is_bye
            and not list(other.members.all())
        )

        if main_match.winner_id is not None:
            if main_match.winner_id == main_match.entrant_a_id:
                loser = main_match.entrant_b
            elif main_match.winner_id == main_match.entrant_b_id:
                loser = main_match.entrant_a
            else:
                loser = None

            if plate_ent.feeder_eligible_entrant_id is not None:
                eligible = bool(
                    loser is not None
                    and loser.id == plate_ent.feeder_eligible_entrant_id
                    and not loser.is_bye
                )
            else:
                eligible = bool(loser is not None and not loser.is_bye)

            if eligible and loser is not None:
                # Populate plate_ent from loser
                plate_ent.members.all().delete()
                plate_ent.is_bye = False
                plate_ent.raw_label = loser.raw_label[:255]
                plate_ent.effective_grade = loser.effective_grade or ""
                plate_ent.save(update_fields=["is_bye", "raw_label", "effective_grade"])
                for m in loser.members.order_by("slot", "id"):
                    DrawEntrantMember.objects.create(
                        entrant=plate_ent,
                        competitor_id=m.competitor_id,
                        slot=m.slot,
                        raw_name=m.raw_name[:150],
                    )
                plate_ent._prefetched_objects_cache = {}
                plate_ent.recompute_pair_key(save=True)

                if pm is not None:
                    if other is not None and other.is_bye:
                        if pm.winner_id and pm.winner_id != plate_ent.id:
                            affected_match_ids.extend(_clear_downstream_slot(pm, pm.winner_id))
                        pm.outcome_type = TournamentMatch.OutcomeType.BYE
                        pm.winner = plate_ent
                        pm.handicap_snapshot_json = None
                        pm.save(update_fields=["outcome_type", "winner", "handicap_snapshot_json"])
                        affected_match_ids.append(pm.id)
                        affected_match_ids.extend(propagate_match_winner(pm))
                    else:
                        if pm.outcome_type == TournamentMatch.OutcomeType.BYE and pm.winner_id is not None:
                            affected_match_ids.extend(_clear_downstream_slot(pm, pm.winner_id))
                            pm.winner = None
                            pm.outcome_type = TournamentMatch.OutcomeType.UNPLAYED
                        pm.refresh_from_db()
                        pm.handicap_snapshot_json = (
                            compute_match_handicap_snapshot(pm)
                            if (other is not None and not other.is_bye and not other_is_pending)
                            else None
                        )
                        pm.save(
                            update_fields=["outcome_type", "winner", "handicap_snapshot_json"]
                        )
                        affected_match_ids.append(pm.id)
            else:
                # Eligible player WON Main match (or non-eligible) -> Plate slot becomes BYE
                if pm is not None and pm.winner_id == plate_ent.id:
                    affected_match_ids.extend(_clear_downstream_slot(pm, plate_ent.id))
                plate_ent.members.all().delete()
                plate_ent._prefetched_objects_cache = {}
                plate_ent.is_bye = True
                plate_ent.raw_label = "BYE"
                plate_ent.effective_grade = ""
                plate_ent.pair_key = ""
                plate_ent.save(
                    update_fields=["is_bye", "raw_label", "effective_grade", "pair_key"]
                )

                if pm is not None:
                    if other is not None and not other.is_bye and not other_is_pending:
                        pm.outcome_type = TournamentMatch.OutcomeType.BYE
                        pm.winner = other
                        pm.handicap_snapshot_json = None
                        pm.save(update_fields=["outcome_type", "winner", "handicap_snapshot_json"])
                        affected_match_ids.append(pm.id)
                        affected_match_ids.extend(propagate_match_winner(pm))
                    elif other is not None and other.is_bye:
                        # Double-BYE in Plate R1: push plate_ent (BYE) to next round so
                        # the opponent on the other side of R2 receives a BYE once ready.
                        pm.outcome_type = TournamentMatch.OutcomeType.BYE
                        pm.winner = None
                        pm.handicap_snapshot_json = None
                        pm.save(update_fields=["outcome_type", "winner", "handicap_snapshot_json"])
                        affected_match_ids.append(pm.id)
                        for next_m in TournamentMatch.objects.filter(source_match_a=pm):
                            if next_m.entrant_a_id is None:
                                next_m.entrant_a = plate_ent
                                next_m.save(update_fields=["entrant_a"])
                                affected_match_ids.append(next_m.id)
                                if next_m.entrant_b and not next_m.entrant_b.is_bye and next_m.winner_id is None:
                                    b_pending = bool(
                                        next_m.entrant_b.feeder_match_id
                                        and not next_m.entrant_b.members.exists()
                                    )
                                    if not b_pending:
                                        next_m.outcome_type = TournamentMatch.OutcomeType.BYE
                                        next_m.winner = next_m.entrant_b
                                        next_m.save(update_fields=["outcome_type", "winner"])
                                        affected_match_ids.extend(propagate_match_winner(next_m))
                        for next_m in TournamentMatch.objects.filter(source_match_b=pm):
                            if next_m.entrant_b_id is None:
                                next_m.entrant_b = plate_ent
                                next_m.save(update_fields=["entrant_b"])
                                affected_match_ids.append(next_m.id)
                                if next_m.entrant_a and not next_m.entrant_a.is_bye and next_m.winner_id is None:
                                    a_pending = bool(
                                        next_m.entrant_a.feeder_match_id
                                        and not next_m.entrant_a.members.exists()
                                    )
                                    if not a_pending:
                                        next_m.outcome_type = TournamentMatch.OutcomeType.BYE
                                        next_m.winner = next_m.entrant_a
                                        next_m.save(update_fields=["outcome_type", "winner"])
                                        affected_match_ids.extend(propagate_match_winner(next_m))
                    else:
                        # Other side is still pending conditional slot
                        pm.outcome_type = TournamentMatch.OutcomeType.BYE
                        pm.winner = None
                        pm.handicap_snapshot_json = None
                        pm.save(update_fields=["outcome_type", "winner", "handicap_snapshot_json"])
                        affected_match_ids.append(pm.id)
        else:
            # Main match winner cleared -> revert plate_ent back to pending feeder
            if pm is not None and pm.winner_id is not None:
                affected_match_ids.extend(_clear_downstream_slot(pm, pm.winner_id))
            if pm is not None and plate_ent.is_bye:
                affected_match_ids.extend(_clear_downstream_slot(pm, plate_ent.id))

            plate_ent.members.all().delete()
            plate_ent._prefetched_objects_cache = {}
            plate_ent.is_bye = False
            plate_ent.effective_grade = ""
            plate_ent.pair_key = ""
            plate_ent.raw_label = _build_pending_feeder_label(plate_ent)[:255]
            plate_ent.save(
                update_fields=["is_bye", "raw_label", "effective_grade", "pair_key"]
            )

            if pm is not None and pm.outcome_type == TournamentMatch.OutcomeType.BYE:
                pm.winner = None
                pm.outcome_type = TournamentMatch.OutcomeType.UNPLAYED
                pm.handicap_snapshot_json = None
                pm.save(update_fields=["outcome_type", "winner", "handicap_snapshot_json"])
                affected_match_ids.append(pm.id)

    return affected_match_ids
