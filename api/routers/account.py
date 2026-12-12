import datetime

from django.conf import settings
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError
from django.core.mail import send_mail
from django.core.validators import validate_email
from django.db.models import Q
from ninja import Router
from ninja.errors import HttpError

from api.auth import (
    JWTAuth,
    OptionalJWTAuth,
    is_authenticated_request,
    revoke_all_user_tokens,
)
from api.models import DevicePushToken
from api.notifications import (
    build_expo_message,
    is_valid_expo_push_token,
    send_push_messages,
)
from api.schemas.account import (
    AccountDeletionRequestIn,
    AccountDeletionStatusOut,
    AccountOut,
    ChangePasswordIn,
    DeviceTestPushIn,
    DeviceTokenDeleteIn,
    DeviceTokenIn,
    UpdateEmailIn,
)
from api.schemas.auth import MessageOut
from api.serializers import (
    build_active_division_ref,
    get_current_published_season,
)
from ladder.forms import EmailChangeForm
from ladder.models import AccountDeletionRequest, LadderSubscription, League, Player
from ladder.services.account_deletion import submit_account_deletion_request
from ladder.services.whatsapp import get_user_active_division_whatsapp_url

router = Router(auth=JWTAuth())


def _build_account_out(user) -> dict:
    player = Player.objects.filter(user=user).first()
    current_season = get_current_published_season()
    current_league = None
    latest_league = None

    if player:
        if current_season:
            current_league = (
                League.objects.filter(player=player, ladder__season=current_season)
                .select_related("ladder__season")
                .order_by("ladder__division")
                .first()
            )
        latest_league = (
            League.objects.filter(player=player, ladder__season__is_draft=False)
            .select_related("ladder__season")
            .order_by("-ladder__season__start_date", "ladder__division")
            .first()
        )

    today = datetime.date.today()
    subscriptions = (
        LadderSubscription.objects.filter(
            user=user,
            ladder__season__is_draft=False,
            ladder__season__end_date__gte=today,
        )
        .select_related("ladder__season")
        .order_by("-ladder__season__start_date", "ladder__division")
    )

    return {
        "email": (user.email or user.username or "").strip(),
        "player_id": player.id if player else None,
        "player_slug": (player.slug or str(player.id)) if player else None,
        "player_name": player.full_name(authenticated=True) if player else None,
        "current_season_name": str(current_season) if current_season else None,
        "current_division": build_active_division_ref(current_league.ladder)
        if current_league
        else None,
        "latest_division": build_active_division_ref(latest_league.ladder)
        if latest_league
        else None,
        "whatsapp_invite_url": get_user_active_division_whatsapp_url(
            user, current_league.ladder, current_season=current_season
        )
        if current_league
        else None,
        "subscriptions": [
            {
                "ladder_id": sub.ladder_id,
                "season_name": str(sub.ladder.season),
                "year": sub.ladder.season.start_date.year,
                "season_round": sub.ladder.season.season_round,
                "division": sub.ladder.division,
                "subscribed_at": sub.subscribed_at,
            }
            for sub in subscriptions
        ],
        "active_device_count": DevicePushToken.objects.filter(
            user=user, is_active=True
        ).count(),
    }


@router.get("/", response=AccountOut)
def get_account(request):
    return _build_account_out(request.auth)


@router.patch("/email/", response=AccountOut)
def update_email(request, payload: UpdateEmailIn):
    user = request.auth
    old_email = (user.email or user.username or "").strip()
    form = EmailChangeForm(user=user, data={"email": payload.email})
    if not form.is_valid():
        errors = [err for errs in form.errors.values() for err in errs]
        raise HttpError(400, errors[0] if errors else "Invalid email address.")

    new_email = form.cleaned_data["email"]
    email_changed = old_email.lower() != new_email.lower()
    form.save()

    if email_changed:
        player = Player.objects.filter(user=user).first()
        recipients = [
            addr for addr in dict.fromkeys([old_email, new_email]) if "@" in addr
        ]
        if recipients:
            player_name = (
                f"{player.first_name} {player.last_name}".strip()
                if player
                else (user.get_full_name() or new_email)
            )
            send_mail(
                subject="Highgate Ladder - Email Address Updated",
                message=(
                    f"Hi {player_name},\n\n"
                    f"The email address for your Highgate Ladder account has been changed from {old_email} to {new_email}.\n\n"
                    f"You can now use {new_email} to log in and receive division notifications.\n\n"
                    f"If you did not request this change, please contact feedback@highgate-ladder.co.uk."
                ),
                from_email=settings.DEFAULT_FROM_EMAIL or settings.SUBSCRIPTION_EMAIL,
                recipient_list=recipients,
                fail_silently=True,
            )

    return _build_account_out(user)


@router.post("/password/", response=MessageOut)
def change_password(request, payload: ChangePasswordIn):
    user = request.auth
    if not user.check_password(payload.old_password):
        raise HttpError(400, "Your current password was entered incorrectly.")

    try:
        validate_password(payload.new_password, user=user)
    except ValidationError as exc:
        raise HttpError(400, " ".join(exc.messages))

    user.set_password(payload.new_password)
    user.save(update_fields=["password"])
    revoke_all_user_tokens(user)

    return {"detail": "Your password has been updated successfully."}


@router.post("/devices/", response=MessageOut)
def register_device(request, payload: DeviceTokenIn):
    token = (payload.expo_push_token or "").strip()
    if not token:
        raise HttpError(400, "Push token is required.")

    DevicePushToken.objects.update_or_create(
        expo_push_token=token,
        defaults={
            "user": request.auth,
            "platform": payload.platform,
            "is_active": True,
        },
    )
    return {"detail": "Device registered for notifications."}


@router.delete("/devices/", response=MessageOut)
def unregister_device(
    request,
    payload: DeviceTokenDeleteIn | None = None,
    expo_push_token: str | None = None,
):
    raw_token = (payload.expo_push_token if payload else None) or expo_push_token
    token = (raw_token or "").strip()
    if token:
        DevicePushToken.objects.filter(
            user=request.auth, expo_push_token=token
        ).update(is_active=False)
    return {"detail": "Device unregistered."}


@router.post("/devices/test-push/", response=MessageOut)
def send_test_push(request, payload: DeviceTestPushIn | None = None):
    requested_token = (
        (payload.expo_push_token or "").strip() if payload else ""
    )
    qs = DevicePushToken.objects.filter(user=request.auth, is_active=True)
    if requested_token:
        qs = qs.filter(expo_push_token=requested_token)
        tokens = list(qs.values_list("expo_push_token", flat=True))
        if not tokens:
            raise HttpError(
                400, "This device is not registered for push notifications."
            )
    else:
        tokens = list(qs.values_list("expo_push_token", flat=True))
        if not tokens:
            raise HttpError(
                400, "No active push device registered for this account."
            )

    valid_tokens = [tok.strip() for tok in tokens if is_valid_expo_push_token(tok)]
    if not valid_tokens:
        raise HttpError(
            400, "No valid Expo push token registered for this device."
        )

    messages = [
        build_expo_message(
            tok,
            title="Highgate Competitions",
            body="Test notification — push alerts are working on this device.",
            data={"href": "/account", "type": "test"},
        )
        for tok in valid_tokens
    ]
    result = send_push_messages(messages, async_send=False)
    if result.get("sent", 0) > 0:
        return {"detail": "Test push notification sent."}

    errors = result.get("errors") or []
    raise HttpError(
        502,
        errors[0] if errors else "Could not deliver test push notification.",
    )


_DELETION_SUBMITTED_MESSAGE = (
    "If an account matches the email address provided, our administrators have queued "
    "it for deactivation and anonymization."
)


@router.get("/deletion-request/", response=AccountDeletionStatusOut)
def get_deletion_request_status(request):
    user = request.auth
    user_email = (
        user.email or (user.username if "@" in (user.username or "") else "")
    ).strip().lower()
    pending_q = Q(user=user)
    if user_email:
        pending_q |= Q(email__iexact=user_email)
    pending = (
        AccountDeletionRequest.objects.filter(
            status=AccountDeletionRequest.Status.PENDING
        )
        .filter(pending_q)
        .first()
    )
    if pending is None:
        return {"has_pending_request": False}
    return {
        "has_pending_request": True,
        "request_id": pending.id,
        "requested_at": pending.requested_at,
    }


@router.post("/deletion-request/", response=MessageOut, auth=OptionalJWTAuth())
def request_account_deletion(request, payload: AccountDeletionRequestIn):
    if not payload.confirm:
        raise HttpError(
            400,
            "Please confirm that you understand your login will be deactivated and historical match records anonymized.",
        )

    if (payload.website or "").strip():
        return {"detail": _DELETION_SUBMITTED_MESSAGE}

    authenticated = is_authenticated_request(request)
    user = request.auth if authenticated else None
    target_email = (payload.email or "").strip().lower()
    if authenticated and user is not None:
        canonical_email = (
            user.email or (user.username if "@" in (user.username or "") else "")
        ).strip().lower()
        if canonical_email:
            target_email = canonical_email

    if not target_email:
        raise HttpError(400, "Please enter a valid account email address.")
    try:
        validate_email(target_email)
    except ValidationError:
        raise HttpError(400, "Please enter a valid account email address.")

    submit_account_deletion_request(
        email=target_email,
        user=user,
        full_name=(payload.full_name or "")[:200],
        reason=(payload.reason or "")[:2000],
    )
    return {"detail": _DELETION_SUBMITTED_MESSAGE}
