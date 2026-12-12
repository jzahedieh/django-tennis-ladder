from collections import defaultdict

from django.contrib.auth.models import Group
from django.db.models import Exists, Q

from competitions.models import (
    Competition,
    Competitor,
    DrawEntrant,
    EditionRating,
    TournamentMatch,
    draw_sort_key,
)
from competitions.permissions import BROOKSIDE_ORGANISER_GROUP, get_request_user
from competitions.privacy import (
    can_view_non_public_editions,
    serialize_competitor_ref,
)


def build_competitor_profile(
    competitor: Competitor,
    *,
    authenticated: bool,
    include_non_public: bool = False,
    include_non_public_handicap_user=None,
) -> dict:
    """
    Aggregates tournament history, titles, finals, win/loss summary,
    ratings history, and doubles partnerships for a Competitor, strictly
    filtered to visible editions and formatted via competitions/privacy.py.
    """
    entrant_qs = (
        DrawEntrant.objects.filter(members__competitor=competitor)
        .select_related("draw__edition__competition")
        .prefetch_related("members__competitor")
        .distinct()
    )
    if not include_non_public:
        if include_non_public_handicap_user is not None and getattr(
            include_non_public_handicap_user, "pk", None
        ):
            is_brookside_org = Exists(
                Group.objects.filter(
                    name=BROOKSIDE_ORGANISER_GROUP,
                    user=include_non_public_handicap_user.pk,
                )
            )
            entrant_qs = entrant_qs.filter(
                Q(draw__edition__is_public=True)
                | (
                    Q(
                        draw__edition__competition__competition_type=Competition.CompetitionType.HANDICAP
                    )
                    & is_brookside_org
                )
            )
        else:
            entrant_qs = entrant_qs.filter(draw__edition__is_public=True)

    entrants = list(entrant_qs)
    entrant_ids = [e.id for e in entrants]

    # Fetch all matches involving any of this competitor's entrants in one query
    matches_by_entrant: dict[int, list[TournamentMatch]] = defaultdict(list)
    if entrant_ids:
        matches_qs = (
            TournamentMatch.objects.filter(
                Q(entrant_a_id__in=entrant_ids) | Q(entrant_b_id__in=entrant_ids)
            )
            .select_related("round")
            .order_by("round__round_number", "position_in_round")
        )
        for m in matches_qs:
            if m.entrant_a_id in entrant_ids:
                matches_by_entrant[m.entrant_a_id].append(m)
            if m.entrant_b_id in entrant_ids and m.entrant_b_id != m.entrant_a_id:
                matches_by_entrant[m.entrant_b_id].append(m)

    total_played = 0
    total_wins = 0
    total_losses = 0
    titles: list[dict] = []
    finals: list[dict] = []
    history: list[dict] = []

    partnerships: dict[str, dict] = {}

    # Sort entrants newest year first, then competition name and canonical draw order
    entrants.sort(
        key=lambda e: (
            -e.draw.edition.year,
            e.draw.edition.competition.name,
            *draw_sort_key(e.draw),
        )
    )

    counted_outcomes = {
        TournamentMatch.OutcomeType.COMPLETED,
        TournamentMatch.OutcomeType.WALKOVER,
        TournamentMatch.OutcomeType.RETIRED,
        TournamentMatch.OutcomeType.DEFAULT,
    }

    for ent in entrants:
        draw = ent.draw
        edition = draw.edition
        comp_obj = edition.competition

        partner_comp: Competitor | None = None
        if draw.is_doubles:
            for mem in ent.members.all():
                if mem.competitor_id and mem.competitor_id != competitor.id:
                    partner_comp = mem.competitor
                    break

        partner_ref = (
            serialize_competitor_ref(partner_comp, authenticated=authenticated)
            if partner_comp is not None
            else None
        )

        draw_matches = matches_by_entrant.get(ent.id, [])
        d_played = 0
        d_wins = 0
        d_losses = 0
        best_round_num = 0
        best_round_name = None

        for m in draw_matches:
            if m.round.round_number >= best_round_num:
                best_round_num = m.round.round_number
                best_round_name = m.round.name
            if m.outcome_type in counted_outcomes and m.winner_id is not None:
                d_played += 1
                if m.winner_id == ent.id:
                    d_wins += 1
                else:
                    d_losses += 1

        total_played += d_played
        total_wins += d_wins
        total_losses += d_losses

        is_champ = draw.champion_entrant_id == ent.id
        is_ru = draw.runner_up_entrant_id == ent.id

        if is_champ:
            honour = {
                "competition_slug": comp_obj.slug,
                "competition_name": comp_obj.name,
                "year": edition.year,
                "draw_slug": draw.slug,
                "draw_name": draw.name,
                "gender_category": draw.gender_category,
                "is_doubles": draw.is_doubles,
                "is_plate": draw.is_plate,
                "result": "champion",
                "partner": partner_ref,
            }
            titles.append(honour)
            finals.append(honour)
        elif is_ru:
            finals.append(
                {
                    "competition_slug": comp_obj.slug,
                    "competition_name": comp_obj.name,
                    "year": edition.year,
                    "draw_slug": draw.slug,
                    "draw_name": draw.name,
                    "gender_category": draw.gender_category,
                    "is_doubles": draw.is_doubles,
                    "is_plate": draw.is_plate,
                    "result": "runner_up",
                    "partner": partner_ref,
                }
            )

        if draw.is_doubles and partner_comp is not None:
            pk = ent.pair_key or ",".join(
                str(i) for i in sorted([competitor.id, partner_comp.id])
            )
            bucket = partnerships.get(pk)
            if bucket is None:
                bucket = {
                    "pair_key": pk,
                    "partner": partner_ref,
                    "draws_together": 0,
                    "matches_played": 0,
                    "wins": 0,
                    "losses": 0,
                    "titles": 0,
                    "finals": 0,
                }
                partnerships[pk] = bucket
            bucket["draws_together"] += 1
            bucket["matches_played"] += d_played
            bucket["wins"] += d_wins
            bucket["losses"] += d_losses
            if is_champ:
                bucket["titles"] += 1
                bucket["finals"] += 1
            elif is_ru:
                bucket["finals"] += 1

        history.append(
            {
                "competition_slug": comp_obj.slug,
                "competition_name": comp_obj.name,
                "year": edition.year,
                "draw_id": draw.id,
                "draw_slug": draw.slug,
                "draw_name": draw.name,
                "gender_category": draw.gender_category,
                "is_doubles": draw.is_doubles,
                "is_plate": draw.is_plate,
                "effective_grade": ent.effective_grade,
                "partner": partner_ref,
                "matches_played": d_played,
                "wins": d_wins,
                "losses": d_losses,
                "best_round": (
                    "Champion"
                    if is_champ
                    else ("Runner-up" if is_ru else best_round_name)
                ),
                "is_champion": is_champ,
                "is_runner_up": is_ru,
            }
        )

    # Ratings history (single & mixed, filtered to visible editions)
    ratings_qs = (
        EditionRating.objects.filter(
            Q(competitor=competitor)
            | Q(competitor_a=competitor)
            | Q(competitor_b=competitor)
        )
        .select_related("edition__competition", "competitor_a", "competitor_b")
        .order_by("-edition__year", "edition__competition__name", "category")
    )
    if not include_non_public:
        if include_non_public_handicap_user is not None and getattr(
            include_non_public_handicap_user, "pk", None
        ):
            is_brookside_org = Exists(
                Group.objects.filter(
                    name=BROOKSIDE_ORGANISER_GROUP,
                    user=include_non_public_handicap_user.pk,
                )
            )
            ratings_qs = ratings_qs.filter(
                Q(edition__is_public=True)
                | (
                    Q(
                        edition__competition__competition_type=Competition.CompetitionType.HANDICAP
                    )
                    & is_brookside_org
                )
            )
        else:
            ratings_qs = ratings_qs.filter(edition__is_public=True)

    ratings_history = []
    for rating in ratings_qs:
        partner_obj = None
        if rating.category == EditionRating.Category.MIXED:
            partner_obj = (
                rating.competitor_b
                if rating.competitor_a_id == competitor.id
                else rating.competitor_a
            )
        ratings_history.append(
            {
                "competition_slug": rating.edition.competition.slug,
                "competition_name": rating.edition.competition.name,
                "year": rating.edition.year,
                "category": rating.category,
                "grade": rating.grade,
                "partner": (
                    serialize_competitor_ref(partner_obj, authenticated=authenticated)
                    if partner_obj is not None
                    else None
                ),
                "notes": rating.notes,
            }
        )

    partnerships_list = sorted(
        partnerships.values(),
        key=lambda p: (
            -p["titles"],
            -p["draws_together"],
            -p["wins"],
            p["partner"]["display_name"],
        ),
    )

    return {
        "competitor": serialize_competitor_ref(
            competitor, authenticated=authenticated
        ),
        "is_authenticated_view": authenticated,
        "stats": {
            "draws_entered": len(entrants),
            "matches_played": total_played,
            "wins": total_wins,
            "losses": total_losses,
            "titles": len(titles),
            "finals": len(finals),
        },
        "titles": titles,
        "finals": finals,
        "ratings_history": ratings_history,
        "doubles_partnerships": partnerships_list,
        "tournament_history": history,
    }


def build_competitor_profile_for_request(
    competitor: Competitor, request, *, authenticated: bool
) -> dict:
    include_non_public = can_view_non_public_editions(request)
    auth_obj = get_request_user(request)
    return build_competitor_profile(
        competitor,
        authenticated=authenticated,
        include_non_public=include_non_public,
        include_non_public_handicap_user=(
            auth_obj if (authenticated and not include_non_public) else None
        ),
    )
