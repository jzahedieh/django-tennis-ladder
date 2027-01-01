from api.caching import PRIVATE_NO_STORE_CACHE_CONTROL


def _cache_control_directives(value: str) -> set[str]:
    return {part.strip().lower().split("=", 1)[0] for part in value.split(",") if part.strip()}


def _strip_origin_from_vary(response) -> None:
    raw = response.get("Vary")
    if not raw:
        return
    tokens = [tok.strip() for tok in raw.split(",") if tok.strip()]
    kept = [tok for tok in tokens if tok.lower() != "origin"]
    if kept:
        response["Vary"] = ", ".join(kept)
    else:
        del response["Vary"]


class PublicCacheCorsMiddleware:
    """
    Ensure /v1/ API responses have safe Cache-Control defaults and normalize
    CORS/Vary headers on explicitly public-cacheable anonymous GET/HEAD responses
    to prevent Cloudflare edge cache poisoning across origins.

    Must be placed BEFORE `corsheaders.middleware.CorsMiddleware` in MIDDLEWARE
    so its response handling runs AFTER CorsMiddleware adds CORS headers.
    """

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        response = self.get_response(request)

        if not request.path_info.startswith("/v1/") or request.method == "OPTIONS":
            return response

        cache_control = response.get("Cache-Control")
        if not cache_control:
            response["Cache-Control"] = PRIVATE_NO_STORE_CACHE_CONTROL
            cache_control = PRIVATE_NO_STORE_CACHE_CONTROL

        directives = _cache_control_directives(cache_control)
        has_auth = bool(request.headers.get("Authorization"))
        if has_auth and "public" in directives:
            response["Cache-Control"] = PRIVATE_NO_STORE_CACHE_CONTROL
            if "CDN-Cache-Control" in response:
                del response["CDN-Cache-Control"]
            return response

        if (
            request.method in ("GET", "HEAD")
            and response.status_code == 200
            and "public" in directives
            and not has_auth
            and not request.headers.get("Cookie")
        ):
            response["Access-Control-Allow-Origin"] = "*"
            if "Access-Control-Allow-Credentials" in response:
                del response["Access-Control-Allow-Credentials"]
            _strip_origin_from_vary(response)

        return response
