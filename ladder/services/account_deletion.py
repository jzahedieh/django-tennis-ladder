from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.mail import send_mail
from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from ladder.models import (
    AccountDeletionRequest,
    LadderSubscription,
    Player,
    Prospect,
    Result,
)

ACCOUNT_DELETION_NOTIFY_EMAIL = "feedback@highgate-ladder.co.uk"


def anonymize_players(queryset) -> int:
    """Mark selected Player records as anonymized with former-member slugs."""
    updated = 0
    with transaction.atomic():
        for player in queryset.filter(is_anonymized=False):
            player.is_anonymized = True
            player.merge_history = ""
            player.save(update_fields=["is_anonymized", "merge_history", "slug"])
            updated += 1
    return updated


def find_matching_user_for_deletion_request(req: AccountDeletionRequest):
    """Resolve the active or matching User for a queued deletion request."""
    if req.user_id is not None:
        return req.user

    email = (req.email or "").strip().lower()
    if not email:
        return None

    User = get_user_model()
    return (
        User.objects.filter(Q(email__iexact=email) | Q(username__iexact=email))
        .order_by("-is_active", "id")
        .first()
    )


def submit_account_deletion_request(
    *,
    email: str,
    user=None,
    full_name: str = "",
    reason: str = "",
) -> tuple[AccountDeletionRequest, bool]:
    """
    Create a pending account deletion request if one does not already exist for
    the same user or email address, and notify site administrators.
    """
    normalized_email = (email or "").strip().lower()
    cleaned_name = (full_name or "").strip()
    cleaned_reason = (reason or "").strip()
    is_authed = bool(user and getattr(user, "is_authenticated", False))

    pending_qs = AccountDeletionRequest.objects.filter(
        status=AccountDeletionRequest.Status.PENDING
    )
    if is_authed:
        existing = pending_qs.filter(
            Q(user=user) | Q(email__iexact=normalized_email)
        ).first()
    else:
        existing = pending_qs.filter(email__iexact=normalized_email).first()

    if existing is not None:
        return existing, False

    req = AccountDeletionRequest.objects.create(
        user=user if is_authed else None,
        email=normalized_email,
        full_name=cleaned_name,
        reason=cleaned_reason,
        submitted_authenticated=is_authed,
    )

    from_email = (
        settings.DEFAULT_FROM_EMAIL
        or settings.SUBSCRIPTION_EMAIL
        or "noreply@highgate-ladder.co.uk"
    )
    auth_note = "signed-in session" if is_authed else "logged-out web form"
    send_mail(
        subject=f"Highgate Ladder - Account Deletion Request #{req.pk}",
        message=(
            f"A new account deletion request (#{req.pk}) has been submitted via {auth_note}.\n\n"
            f"Email submitted: {req.email}\n"
            f"Name submitted: {req.full_name or 'Not provided'}\n"
            f"Reason: {req.reason or 'Not provided'}\n\n"
            "Please review and process this request in Django Admin under "
            "Ladder > Account deletion requests."
        ),
        from_email=from_email,
        recipient_list=[ACCOUNT_DELETION_NOTIFY_EMAIL],
        fail_silently=True,
    )
    return req, True


def _recompute_anonymized_entrant_labels(competitor_ids: list[int]) -> None:
    """Scrub affected DrawEntrant raw_label values while keeping active partners intact."""
    if not competitor_ids:
        return

    from competitions.models import DrawEntrant

    affected_entrants = (
        DrawEntrant.objects.filter(members__competitor_id__in=competitor_ids)
        .distinct()
        .prefetch_related("members__competitor")
    )
    for entrant in affected_entrants:
        members = sorted(entrant.members.all(), key=lambda m: (m.slot, m.id or 0))
        labels = []
        for member in members:
            comp = member.competitor
            if comp is not None and comp.is_anonymized:
                labels.append(comp.anonymized_label or "Former Member")
            elif member.raw_name:
                labels.append(member.raw_name)
            elif comp is not None:
                labels.append(f"{comp.first_name} {comp.last_name}".strip())
        if labels:
            entrant.raw_label = " & ".join(labels)[:255]
            entrant.save(update_fields=["raw_label"])


@transaction.atomic
def process_account_deletion_request(
    req: AccountDeletionRequest,
    processed_by=None,
) -> dict:
    """
    Atomically deactivate and scrub a user account, revoke tokens and
    subscriptions, anonymize linked ladder Players and competition Competitors
    to 'Former Member', and preserve historical match records.
    """
    from api.models import DevicePushToken, RefreshToken
    from competitions.models import Competitor, CompetitorAlias, DrawEntrantMember

    locked_req = (
        AccountDeletionRequest.objects.select_for_update()
        .select_related("user")
        .get(pk=req.pk)
    )
    if locked_req.status != AccountDeletionRequest.Status.PENDING:
        return {"status": "skipped", "reason": "not_pending"}

    target_user = find_matching_user_for_deletion_request(locked_req)
    if target_user is None:
        return {"status": "skipped", "reason": "no_user_found"}

    if target_user.is_staff or target_user.is_superuser:
        return {"status": "skipped", "reason": "staff_or_superuser"}

    emails_to_clean = {
        e.strip().lower()
        for e in (locked_req.email, target_user.email, target_user.username)
        if e and "@" in e
    }

    refresh_tokens_deleted, _ = RefreshToken.objects.filter(user=target_user).delete()
    push_tokens_deleted, _ = DevicePushToken.objects.filter(user=target_user).delete()
    subscriptions_deleted, _ = LadderSubscription.objects.filter(
        user=target_user
    ).delete()
    Result.objects.filter(entered_by=target_user).update(entered_by=None)

    prospects_deleted = 0
    if emails_to_clean:
        prospect_q = Q()
        for addr in emails_to_clean:
            prospect_q |= Q(email__iexact=addr)
        prospects_deleted, _ = Prospect.objects.filter(prospect_q).delete()

    linked_players = list(Player.objects.filter(user=target_user))
    linked_player_ids = [p.pk for p in linked_players]
    for player in linked_players:
        player.is_anonymized = True
        player.anonymized_label = "Former Member"
        player.first_name = "Former"
        player.last_name = "Member"
        player.merge_history = ""
        player.user = None
        player.slug = f"former-member-{player.pk}"
        player.save()

    comp_q = Q(user=target_user)
    if linked_player_ids:
        comp_q |= Q(ladder_player_id__in=linked_player_ids)
    linked_competitors = list(Competitor.objects.filter(comp_q).distinct())
    linked_competitor_ids = [c.pk for c in linked_competitors]

    for comp in linked_competitors:
        comp.is_anonymized = True
        comp.anonymized_label = "Former Member"
        comp.first_name = "Former"
        comp.last_name = "Member"
        comp.merge_history = ""
        comp.user = None
        comp.slug = f"former-member-{comp.pk}"
        comp.save()

    if linked_competitor_ids:
        CompetitorAlias.objects.filter(
            competitor_id__in=linked_competitor_ids
        ).delete()
        DrawEntrantMember.objects.filter(
            competitor_id__in=linked_competitor_ids
        ).update(raw_name="Former Member")
        _recompute_anonymized_entrant_labels(linked_competitor_ids)

    target_user.is_active = False
    target_user.set_unusable_password()
    target_user.email = ""
    target_user.first_name = "Former"
    target_user.last_name = "Member"
    target_user.username = f"former-member-{target_user.pk}"
    target_user.save()

    summary = (
        f"Deactivated user #{target_user.pk}; anonymized {len(linked_players)} "
        f"ladder player(s) and {len(linked_competitors)} competitor(s); "
        f"removed {refresh_tokens_deleted} refresh token(s), "
        f"{push_tokens_deleted} push token(s), "
        f"{subscriptions_deleted} subscription(s), "
        f"{prospects_deleted} prospect(s)."
    )

    locked_req.status = AccountDeletionRequest.Status.COMPLETED
    locked_req.processed_at = timezone.now()
    locked_req.processed_by = processed_by
    locked_req.email = f"deleted-request-{locked_req.pk}@redacted.invalid"
    locked_req.full_name = ""
    locked_req.reason = ""
    locked_req.processing_summary = summary
    locked_req.save()

    return {
        "status": "completed",
        "user_id": target_user.pk,
        "players_anonymized": len(linked_players),
        "competitors_anonymized": len(linked_competitors),
        "summary": summary,
    }


@transaction.atomic
def reject_account_deletion_request(
    req: AccountDeletionRequest,
    processed_by=None,
    note: str = "",
) -> bool:
    """Mark a pending deletion request as Rejected with optional admin notes."""
    locked_req = AccountDeletionRequest.objects.select_for_update().get(pk=req.pk)
    if locked_req.status != AccountDeletionRequest.Status.PENDING:
        return False

    locked_req.status = AccountDeletionRequest.Status.REJECTED
    locked_req.processed_at = timezone.now()
    locked_req.processed_by = processed_by
    if note:
        locked_req.admin_notes = (
            f"{locked_req.admin_notes}\n{note}".strip()
            if locked_req.admin_notes
            else note.strip()
        )
    locked_req.save()
    return True
