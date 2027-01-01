import datetime

from django.http import HttpResponse

from api.auth import is_authenticated_request
from competitions.models import CompetitionEdition
from ladder.models import Season

PUBLIC_HISTORIC_CACHE_CONTROL = (
    "public, max-age=0, must-revalidate, s-maxage=31536000"
)
PUBLIC_HISTORIC_CDN_CACHE_CONTROL = "max-age=31536000, stale-while-revalidate=86400"
PUBLIC_SHORT_CACHE_CONTROL = "public, max-age=0, must-revalidate, s-maxage=300"
PUBLIC_SHORT_CDN_CACHE_CONTROL = "max-age=300, stale-while-revalidate=300"
PRIVATE_HISTORIC_CACHE_CONTROL = "private, no-store"
PRIVATE_NO_STORE_CACHE_CONTROL = "private, no-store"

HISTORIC_SEASON_GRACE_DAYS = 2


def is_historic_closed_season(
    season: Season, *, grace_days: int = HISTORIC_SEASON_GRACE_DAYS
) -> bool:
    """Return True for published ladder seasons closed past the grace period."""
    return not season.is_draft and datetime.date.today() > (
        season.end_date + datetime.timedelta(days=grace_days)
    )


def is_historic_completed_edition(edition: CompetitionEdition) -> bool:
    """Return True for public, completed competition editions."""
    return (
        bool(edition.is_public)
        and edition.status == CompetitionEdition.Status.COMPLETED
    )


def apply_api_cache_headers(
    request,
    response: HttpResponse,
    *,
    is_public_cacheable: bool,
    is_historic: bool,
    allow_private_client_cache: bool = True,
) -> None:
    """Set Cache-Control and CDN-Cache-Control so Cloudflare caches anon GETs while browsers never mix anon/authed disk cache."""
    authenticated = is_authenticated_request(request)
    has_auth_header = bool(request.headers.get("Authorization"))

    if not authenticated and not has_auth_header and is_public_cacheable:
        response["Cache-Control"] = (
            PUBLIC_HISTORIC_CACHE_CONTROL if is_historic else PUBLIC_SHORT_CACHE_CONTROL
        )
        response["CDN-Cache-Control"] = (
            PUBLIC_HISTORIC_CDN_CACHE_CONTROL
            if is_historic
            else PUBLIC_SHORT_CDN_CACHE_CONTROL
        )
    elif authenticated and is_historic and allow_private_client_cache:
        response["Cache-Control"] = PRIVATE_HISTORIC_CACHE_CONTROL
        if "CDN-Cache-Control" in response:
            del response["CDN-Cache-Control"]
    else:
        response["Cache-Control"] = PRIVATE_NO_STORE_CACHE_CONTROL
        if "CDN-Cache-Control" in response:
            del response["CDN-Cache-Control"]
