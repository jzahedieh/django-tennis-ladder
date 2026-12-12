from django.contrib.auth.models import Group
from ninja.errors import HttpError

BROOKSIDE_ORGANISER_GROUP = "brookside_organiser"


def get_request_user(request):
    """Return the authenticated user from Ninja's request.auth or request.user."""
    auth_obj = getattr(request, "auth", None)
    if auth_obj is not None and getattr(auth_obj, "is_authenticated", False):
        return auth_obj
    user = getattr(request, "user", None)
    if user is not None and getattr(user, "is_authenticated", False):
        return user
    return None


def is_brookside_organiser(user) -> bool:
    """Return True if user is staff, superuser, or in the brookside_organiser group."""
    if user is None or not getattr(user, "is_authenticated", False):
        return False
    if getattr(user, "is_staff", False) or getattr(user, "is_superuser", False):
        return True
    pk = getattr(user, "pk", None)
    if not pk:
        return False
    return Group.objects.filter(name=BROOKSIDE_ORGANISER_GROUP, user=pk).exists()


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
