from django.contrib.auth.models import Group
from django.db.models import Case, Exists, IntegerField, Q, QuerySet, Value, When

from competitions.models import (
    Competition,
    CompetitionEdition,
    Competitor,
    DrawEntrant,
    DrawEntrantMember,
)
from competitions.normalization import (
    clean_display_name,
    is_bye_label,
    split_doubles_label,
    split_name,
)
from competitions.permissions import (
    BROOKSIDE_ORGANISER_GROUP,
    CHAMPIONSHIP_ORGANISER_GROUP,
    get_request_user,
)


def can_view_non_public_editions(request) -> bool:
    """
    Match ladder.Season.is_draft semantics: non-public editions are hidden
    from anonymous AND regular authenticated members, and visible only to
    staff / superusers preparing or tweaking data before publishing.
    """
    auth_obj = getattr(request, "auth", None)
    if auth_obj is None:
        auth_obj = getattr(request, "user", None)
    return bool(
        auth_obj
        and getattr(auth_obj, "is_authenticated", False)
        and (getattr(auth_obj, "is_staff", False) or getattr(auth_obj, "is_superuser", False))
    )


def filter_visible_editions(
    qs: QuerySet[CompetitionEdition], request
) -> QuerySet[CompetitionEdition]:
    if can_view_non_public_editions(request):
        return qs
    auth_obj = get_request_user(request)
    if auth_obj is not None and getattr(auth_obj, "pk", None):
        is_brookside_org = Exists(
            Group.objects.filter(name=BROOKSIDE_ORGANISER_GROUP, user=auth_obj.pk)
        )
        is_championship_org = Exists(
            Group.objects.filter(name=CHAMPIONSHIP_ORGANISER_GROUP, user=auth_obj.pk)
        )
        return qs.filter(
            Q(is_public=True)
            | (
                Q(competition__competition_type=Competition.CompetitionType.HANDICAP)
                & is_brookside_org
            )
            | (
                Q(competition__competition_type=Competition.CompetitionType.CHAMPIONSHIP)
                & is_championship_org
            )
        )
    return qs.filter(is_public=True)


def mask_person_name(first_name: str, last_name: str, authenticated: bool) -> str:
    """
    Deterministic name formatter:
    - Authenticated: 'FirstName LastName' (or 'FirstName' if no last name).
    - Unauthenticated: 'FirstName L.' (masking the ENTIRE surname so compound
      surnames such as 'de Beauffort' or 'Vince-Brown' never leak).
    """
    first = clean_display_name(first_name)
    last = clean_display_name(last_name)
    if not first and not last:
        return ""
    if not last:
        return first
    if authenticated:
        return f"{first} {last}".strip()
    # Use the first alphanumeric character of the surname for the initial.
    initial = ""
    for ch in last:
        if ch.isalpha():
            initial = ch.upper()
            break
    if not initial:
        initial = last[0].upper()
    return f"{first} {initial}." if first else f"{initial}."


def format_person_name_for_mode(
    first_name: str, last_name: str, *, privacy_mode: str = "initial"
) -> str:
    """
    Privacy-mode name formatter:
    - "full": 'FirstName LastName' (authenticated in-app JSON ONLY; never external exports).
    - "initial": 'FirstName L.' (masks entire surname, matching unauthenticated view).
    - "first_only": 'FirstName' (falls back to surname initial if first name is blank).
    """
    if privacy_mode == "full":
        return mask_person_name(first_name, last_name, authenticated=True)
    if privacy_mode == "first_only":
        first = clean_display_name(first_name)
        if first:
            return first
        return mask_person_name(first_name, last_name, authenticated=False)
    return mask_person_name(first_name, last_name, authenticated=False)


def format_competitor_name_for_mode(
    competitor: Competitor, *, privacy_mode: str = "initial"
) -> str:
    if competitor.is_anonymized:
        return competitor.anonymized_label or "Former Member"
    return format_person_name_for_mode(
        competitor.first_name, competitor.last_name, privacy_mode=privacy_mode
    )


def format_unlinked_name_for_mode(
    raw_name: str | None, *, privacy_mode: str = "initial"
) -> str:
    cleaned = clean_display_name(raw_name)
    if not cleaned:
        return ""
    if is_bye_label(cleaned):
        return "BYE"
    if privacy_mode == "full":
        return cleaned
    first, last = split_name(cleaned)
    return format_person_name_for_mode(first, last, privacy_mode=privacy_mode)


def format_member_name_for_mode(
    member: DrawEntrantMember, *, privacy_mode: str = "initial"
) -> str:
    if member.competitor is not None:
        return format_competitor_name_for_mode(
            member.competitor, privacy_mode=privacy_mode
        )
    return format_unlinked_name_for_mode(member.raw_name, privacy_mode=privacy_mode)


def format_entrant_label_for_mode(
    entrant: DrawEntrant | None, *, privacy_mode: str = "initial"
) -> str:
    """
    Privacy-mode variant of format_entrant_label.
    Never exposes DrawEntrant.raw_label verbatim unless privacy_mode='full',
    and always masks anonymized competitors across all modes.
    """
    if entrant is None:
        return ""
    if entrant.is_bye:
        return "BYE"

    members = sorted(entrant.members.all(), key=lambda m: (m.slot, m.id or 0))
    if members:
        formatted = [
            format_member_name_for_mode(m, privacy_mode=privacy_mode)
            for m in members
        ]
        formatted = [name for name in formatted if name]
        if formatted:
            return " & ".join(formatted)

    if getattr(entrant, "feeder_match_id", None) is not None:
        fm = getattr(entrant, "feeder_match", None)
        elig = (
            getattr(entrant, "feeder_eligible_entrant", None)
            if getattr(entrant, "feeder_eligible_entrant_id", None) is not None
            else None
        )
        if elig is not None:
            eligible_lbl = (
                format_entrant_label_for_mode(elig, privacy_mode=privacy_mode)
                or "TBD"
            )
            tag = short_round_tag(getattr(fm, "round", None) if fm is not None else None)
            return f"{eligible_lbl} (if loses {tag})"
        a_lbl = (
            format_entrant_label_for_mode(fm.entrant_a, privacy_mode=privacy_mode)
            if fm is not None and fm.entrant_a_id
            else "TBD"
        )
        b_lbl = (
            format_entrant_label_for_mode(fm.entrant_b, privacy_mode=privacy_mode)
            if fm is not None and fm.entrant_b_id
            else "TBD"
        )
        return f"{a_lbl} or {b_lbl}"

    parts = split_doubles_label(entrant.raw_label)
    if not parts:
        return ""
    return " & ".join(
        format_unlinked_name_for_mode(part, privacy_mode=privacy_mode)
        for part in parts
    )


def format_competitor_name(competitor: Competitor, authenticated: bool) -> str:
    if competitor.is_anonymized:
        return competitor.anonymized_label or "Former Member"
    return mask_person_name(
        competitor.first_name, competitor.last_name, authenticated=authenticated
    )


def format_unlinked_name(raw_name: str | None, authenticated: bool) -> str:
    cleaned = clean_display_name(raw_name)
    if not cleaned:
        return ""
    if is_bye_label(cleaned):
        return "BYE"
    if authenticated:
        return cleaned
    first, last = split_name(cleaned)
    return mask_person_name(first, last, authenticated=False)


def format_member_name(member: DrawEntrantMember, authenticated: bool) -> str:
    if member.competitor is not None:
        return format_competitor_name(member.competitor, authenticated=authenticated)
    return format_unlinked_name(member.raw_name, authenticated=authenticated)


def short_round_tag(round_obj) -> str:
    """Compact round label for pending plate feeder slots (e.g. R1, R2, QF, SF, Final)."""
    if round_obj is None:
        return "R2"
    name = (getattr(round_obj, "name", "") or "").strip()
    lower = name.lower()
    if lower == "final":
        return "Final"
    if "semi" in lower:
        return "SF"
    if "quarter" in lower:
        return "QF"
    if lower.startswith("round "):
        tail = lower.replace("round ", "").strip()
        if tail.isdigit():
            return f"R{tail}"
    rn = getattr(round_obj, "round_number", None)
    return f"R{rn}" if rn else (name or "R2")


def format_entrant_label(entrant: DrawEntrant | None, authenticated: bool) -> str:
    """
    Never expose DrawEntrant.raw_label verbatim to unauthenticated requests or
    when any linked member is anonymized. Always compose from formatted members
    or privacy-filtered pending feeder references.
    """
    if entrant is None:
        return ""
    if entrant.is_bye:
        return "BYE"

    members = sorted(entrant.members.all(), key=lambda m: (m.slot, m.id or 0))
    if members:
        formatted = [
            format_member_name(m, authenticated=authenticated)
            for m in members
        ]
        formatted = [name for name in formatted if name]
        if formatted:
            return " & ".join(formatted)

    # Pending Plate feeder slot populated once a Main draw match finishes
    if getattr(entrant, "feeder_match_id", None) is not None:
        fm = getattr(entrant, "feeder_match", None)
        elig = (
            getattr(entrant, "feeder_eligible_entrant", None)
            if getattr(entrant, "feeder_eligible_entrant_id", None) is not None
            else None
        )
        if elig is not None:
            eligible_lbl = format_entrant_label(elig, authenticated=authenticated) or "TBD"
            tag = short_round_tag(getattr(fm, "round", None) if fm is not None else None)
            return f"{eligible_lbl} (if loses {tag})"
        a_lbl = (
            format_entrant_label(fm.entrant_a, authenticated=authenticated)
            if fm is not None and fm.entrant_a_id
            else "TBD"
        )
        b_lbl = (
            format_entrant_label(fm.entrant_b, authenticated=authenticated)
            if fm is not None and fm.entrant_b_id
            else "TBD"
        )
        return f"{a_lbl} or {b_lbl}"

    # Fallback if an entrant was manually created with only raw_label
    parts = split_doubles_label(entrant.raw_label)
    if not parts:
        return ""
    return " & ".join(
        format_unlinked_name(part, authenticated=authenticated) for part in parts
    )


def serialize_competitor_ref(
    competitor: Competitor, authenticated: bool
) -> dict:
    """
    Centralized competitor summary dict — never includes last_name or raw_label,
    and suppresses ladder_player_id when is_anonymized=True.
    """
    lp_is_anon = bool(
        competitor.is_anonymized
        or (competitor.ladder_player is not None and competitor.ladder_player.is_anonymized)
    )
    return {
        "id": competitor.id,
        "slug": competitor.slug or str(competitor.id),
        "display_name": format_competitor_name(
            competitor, authenticated=authenticated
        ),
        "is_anonymized": bool(competitor.is_anonymized),
        "ladder_player_id": (
            None if lp_is_anon else competitor.ladder_player_id
        ),
        "ladder_player_slug": (
            None
            if (lp_is_anon or competitor.ladder_player is None)
            else (competitor.ladder_player.slug or str(competitor.ladder_player_id))
        ),
    }


def serialize_entrant_members(
    entrant: DrawEntrant, authenticated: bool
) -> list[dict]:
    members = sorted(entrant.members.all(), key=lambda m: (m.slot, m.id or 0))
    out = []
    for member in members:
        comp = member.competitor
        is_anon = bool(comp and comp.is_anonymized)
        lp_is_anon = bool(
            comp is None
            or is_anon
            or (comp.ladder_player is not None and comp.ladder_player.is_anonymized)
        )
        out.append(
            {
                "slot": member.slot,
                "competitor_id": comp.id if comp is not None else None,
                "competitor_slug": (
                    (comp.slug or str(comp.id)) if comp is not None else None
                ),
                "display_name": format_member_name(
                    member, authenticated=authenticated
                ),
                "is_anonymized": is_anon,
                "ladder_player_id": (
                    None if lp_is_anon else comp.ladder_player_id
                ),
                "ladder_player_slug": (
                    None
                    if (lp_is_anon or comp.ladder_player is None)
                    else (comp.ladder_player.slug or str(comp.ladder_player_id))
                ),
            }
        )
    return out


def search_competitors(
    query: str, authenticated: bool, limit: int = 10
) -> list[Competitor]:
    """
    Privacy-safe competitor search:
    - Excludes is_anonymized=True competitors so they can never be enumerated
      or matched by their stored real name.
    - When unauthenticated, mirrors ladder's surname-enumeration protection:
      1 token searches first_name only; 2+ tokens only allow a 1-char surname
      initial (e.g. 'Jonathan Z' or 'Jonathan Z.'), never multi-char surnames.
    """
    terms = clean_display_name(query).split()
    if not terms:
        return []

    qs = Competitor.objects.filter(is_anonymized=False)

    if authenticated:
        for term in terms:
            qs = qs.filter(
                Q(first_name__icontains=term) | Q(last_name__icontains=term)
            )
    else:
        if len(terms) == 1:
            qs = qs.filter(first_name__icontains=terms[0])
        else:
            first = terms[0]
            last_token = terms[-1].rstrip(".")
            if len(last_token) == 1 and last_token.isalpha():
                qs = qs.filter(
                    first_name__icontains=first,
                    last_name__istartswith=last_token,
                )
            else:
                # Reject multi-char surname probing for unauthenticated callers
                return []

    first_term = terms[0]
    qs = qs.annotate(
        match_priority=Case(
            When(first_name__istartswith=first_term, then=Value(0)),
            When(
                last_name__istartswith=first_term,
                then=Value(1 if authenticated else 3),
            ),
            When(first_name__icontains=first_term, then=Value(2)),
            default=Value(3),
            output_field=IntegerField(),
        )
    ).order_by("match_priority", "first_name", "last_name", "id")

    return list(qs[:limit])
