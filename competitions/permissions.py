import secrets

from django.conf import settings
from django.contrib.auth.models import Group
from ninja.errors import HttpError
from ninja.security import APIKeyHeader

from api.auth import JWTAuth
from competitions.models import Competition

BROOKSIDE_ORGANISER_GROUP = "brookside_organiser"
CHAMPIONSHIP_ORGANISER_GROUP = "championship_organiser"


class ImportAPIKeyAuth(APIKeyHeader):
    param_name = "X-API-Key"

    def authenticate(self, request, key: str):
        configured = getattr(settings, "COMPETITIONS_IMPORT_API_KEY", "").strip()
        if not configured or not key:
            return None
        if secrets.compare_digest(key.strip(), configured):
            return {"auth_type": "api_key"}
        return None


class StaffJWTAuth(JWTAuth):
    def authenticate(self, request, token: str):
        configured = getattr(settings, "COMPETITIONS_IMPORT_API_KEY", "").strip()
        if configured and token and secrets.compare_digest(token.strip(), configured):
            return {"auth_type": "api_key"}
        user = super().authenticate(request, token)
        if user is not None and (user.is_staff or user.is_superuser):
            return user
        return None


ADMIN_IMPORT_AUTH = [ImportAPIKeyAuth(), StaffJWTAuth()]


def get_request_user(request):
    """Return the authenticated user from Ninja's request.auth or request.user."""
    auth_obj = getattr(request, "auth", None)
    if auth_obj is not None and getattr(auth_obj, "is_authenticated", False):
        return auth_obj
    user = getattr(request, "user", None)
    if user is not None and getattr(user, "is_authenticated", False):
        return user
    return None


def _user_in_group(user, group_name: str) -> bool:
    if user is None or not getattr(user, "is_authenticated", False):
        return False
    pk = getattr(user, "pk", None)
    if not pk:
        return False
    return Group.objects.filter(name=group_name, user=pk).exists()


def is_brookside_organiser(user) -> bool:
    """Return True if user is staff, superuser, or in the brookside_organiser group."""
    if user is None or not getattr(user, "is_authenticated", False):
        return False
    if getattr(user, "is_staff", False) or getattr(user, "is_superuser", False):
        return True
    return _user_in_group(user, BROOKSIDE_ORGANISER_GROUP)


def is_championship_organiser(user) -> bool:
    """Return True if user is staff, superuser, or in the championship_organiser group."""
    if user is None or not getattr(user, "is_authenticated", False):
        return False
    if getattr(user, "is_staff", False) or getattr(user, "is_superuser", False):
        return True
    return _user_in_group(user, CHAMPIONSHIP_ORGANISER_GROUP)


def is_any_competition_organiser(user) -> bool:
    """Return True if user is staff, superuser, or in any competition organiser group."""
    if user is None or not getattr(user, "is_authenticated", False):
        return False
    if getattr(user, "is_staff", False) or getattr(user, "is_superuser", False):
        return True
    pk = getattr(user, "pk", None)
    if not pk:
        return False
    return Group.objects.filter(
        name__in=[BROOKSIDE_ORGANISER_GROUP, CHAMPIONSHIP_ORGANISER_GROUP],
        user=pk,
    ).exists()


def can_manage_competition(user, competition: Competition) -> bool:
    """Return True if user has permission to organise or edit results in `competition`."""
    if user is None or not getattr(user, "is_authenticated", False):
        return False
    if getattr(user, "is_staff", False) or getattr(user, "is_superuser", False):
        return True
    if competition.competition_type == Competition.CompetitionType.HANDICAP:
        return _user_in_group(user, BROOKSIDE_ORGANISER_GROUP)
    if competition.competition_type == Competition.CompetitionType.CHAMPIONSHIP:
        return _user_in_group(user, CHAMPIONSHIP_ORGANISER_GROUP)
    return False


def require_brookside_organiser(request):
    """
    Ensure request is from an authenticated Brookside organiser or staff/superuser.
    Raises 401 if unauthenticated and 403 if authenticated without permission.
    """
    user = get_request_user(request)
    if user is None:
        raise HttpError(401, "Authentication required.")
    if not is_brookside_organiser(user):
        raise HttpError(403, "Brookside organiser permission required.")
    return user


def require_any_competition_organiser(request):
    """
    Ensure request is from an authenticated competition organiser (Brookside or Championship)
    or staff/superuser.
    """
    user = get_request_user(request)
    if user is None:
        raise HttpError(401, "Authentication required.")
    if not is_any_competition_organiser(user):
        raise HttpError(403, "Competition organiser permission required.")
    return user


def require_competition_organiser(request, competition: Competition):
    """
    Ensure request is from an authenticated organiser authorized for `competition`.
    Raises 401 if unauthenticated and 403 if authenticated without permission.
    """
    user = get_request_user(request)
    if user is None:
        raise HttpError(401, "Authentication required.")
    if not can_manage_competition(user, competition):
        raise HttpError(403, f"Organiser permission required for {competition.name}.")
    return user
