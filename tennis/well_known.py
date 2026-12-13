from django.conf import settings
from django.http import HttpRequest, HttpResponse, HttpResponseNotFound, JsonResponse
from django.views.decorators.http import require_safe


@require_safe
def assetlinks_json(_request: HttpRequest) -> HttpResponse:
    """Serve Android Digital Asset Links for password manager & app-link verification."""
    fingerprints = getattr(settings, "ANDROID_SHA256_CERT_FINGERPRINTS", [])
    if not fingerprints:
        return HttpResponseNotFound()

    package_name = getattr(
        settings, "MOBILE_APP_PACKAGE_NAME", "uk.co.highgateladder.competitions"
    )
    payload = [
        {
            "relation": ["delegate_permission/common.get_login_creds"],
            "target": {
                "namespace": "web",
                "site": "https://highgate-ladder.co.uk",
            },
        },
        {
            "relation": ["delegate_permission/common.get_login_creds"],
            "target": {
                "namespace": "web",
                "site": "https://www.highgate-ladder.co.uk",
            },
        },
        {
            "relation": [
                "delegate_permission/common.handle_all_urls",
                "delegate_permission/common.get_login_creds",
            ],
            "target": {
                "namespace": "android_app",
                "package_name": package_name,
                "sha256_cert_fingerprints": fingerprints,
            },
        },
    ]
    return JsonResponse(payload, safe=False)


@require_safe
def apple_app_site_association(_request: HttpRequest) -> HttpResponse:
    """Serve Apple App Site Association for iOS webcredentials autofill."""
    team_id = getattr(settings, "APPLE_TEAM_ID", "").strip()
    if not team_id:
        return HttpResponseNotFound()

    bundle_id = getattr(
        settings, "MOBILE_APP_PACKAGE_NAME", "uk.co.highgateladder.competitions"
    )
    payload = {
        "webcredentials": {
            "apps": [f"{team_id}.{bundle_id}"],
        }
    }
    return JsonResponse(payload)
