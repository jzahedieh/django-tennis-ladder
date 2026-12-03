from django.utils.text import slugify


def build_person_slug(
    *,
    first_name: str,
    last_name: str,
    pk: int,
    existing_queryset,
    fallback_prefix: str = "player",
) -> str:
    """
    Build a privacy-safe, collision-resistant URL slug:
    - Uses `first-last_initial` (e.g. `jonathan-z`), never exposing full surnames.
    - Appends `-<pk>` if another row already owns that base slug.
    - Guards against pure-digit slugs by prefixing with `fallback_prefix`.
    """
    first = " ".join((first_name or "").split())
    last = " ".join((last_name or "").split())

    initial = ""
    for ch in last:
        if ch.isalpha():
            initial = ch.lower()
            break
    if not initial and last:
        initial = last[0].lower()

    raw_parts = [p for p in (first, initial) if p]
    base = slugify(" ".join(raw_parts)) if raw_parts else ""
    if base.isdigit():
        base = f"{fallback_prefix}-{base}"
    if not base:
        base = f"{fallback_prefix}-{pk}"

    base = base[:120]
    if not existing_queryset.filter(slug=base).exclude(pk=pk).exists():
        return base
    return f"{base}-{pk}"
