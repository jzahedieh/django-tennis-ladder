import re
from urllib.parse import urlsplit

from django.core.exceptions import ValidationError
from django.db import transaction

from ladder.models import DivisionWhatsAppGroup, Ladder, League, Season

_INVITE_CODE_RE = re.compile(r"^[A-Za-z0-9_-]+$")
_DIV_NUMBER_RE = re.compile(r"^-?\d+$")
_MAX_POSITIVE_SMALL_INT = 32767


def normalize_and_validate_whatsapp_url(raw_url: str) -> str:
    """
    Validate and normalize a WhatsApp group invite URL.

    Strips surrounding whitespace, query strings, fragments, and trailing slashes.
    Accepts only `https://chat.whatsapp.com/<code>` (or `/invite/<code>`),
    normalizing to `https://chat.whatsapp.com/<code>`.
    Returns an empty string if `raw_url` is blank.
    """
    cleaned = (raw_url or "").strip()
    if not cleaned:
        return ""

    parsed = urlsplit(cleaned)
    if parsed.scheme.lower() != "https" or parsed.netloc.lower() != "chat.whatsapp.com":
        raise ValidationError(
            "URL must start with https://chat.whatsapp.com/."
        )

    path = parsed.path.strip("/")
    if path == "invite":
        code = ""
    elif path.startswith("invite/"):
        code = path[len("invite/"):]
    else:
        code = path

    if not code or "/" in code or not _INVITE_CODE_RE.fullmatch(code):
        raise ValidationError(
            "URL must contain a valid WhatsApp invite code (letters, numbers, '-' or '_')."
        )

    return f"https://chat.whatsapp.com/{code}"


def parse_bulk_whatsapp_links(raw_text: str) -> tuple[list[tuple[int, str]], list[str]]:
    """
    Parse lines of `<division_number>: <https://chat.whatsapp.com/...>` text.

    Blank lines are ignored. Returns `(entries, errors)` where `entries` is a
    list of `(division_number, normalized_url)` tuples.
    """
    entries: list[tuple[int, str]] = []
    errors: list[str] = []
    seen_divisions: set[int] = set()

    for line_no, raw_line in enumerate((raw_text or "").splitlines(), start=1):
        line = raw_line.strip()
        if not line:
            continue

        if ":" not in line:
            errors.append(
                f"Line {line_no}: expected '<division>: <url>' format."
            )
            continue

        left, right = line.split(":", 1)
        div_raw = left.strip()
        if not _DIV_NUMBER_RE.fullmatch(div_raw):
            errors.append(
                f"Line {line_no}: invalid division number '{div_raw}'."
            )
            continue

        div_num = int(div_raw)
        if not (1 <= div_num <= _MAX_POSITIVE_SMALL_INT):
            errors.append(
                f"Line {line_no}: division number must be between 1 and {_MAX_POSITIVE_SMALL_INT}."
            )
            continue

        if div_num in seen_divisions:
            errors.append(
                f"Line {line_no}: duplicate entry for Division {div_num}."
            )
            continue
        seen_divisions.add(div_num)

        url_raw = right.strip()
        if not url_raw:
            errors.append(f"Line {line_no}: missing WhatsApp invite URL.")
            continue

        try:
            normalized_url = normalize_and_validate_whatsapp_url(url_raw)
        except ValidationError as exc:
            errors.append(f"Line {line_no}: {exc.messages[0]}")
            continue

        entries.append((div_num, normalized_url))

    return entries, errors


def bulk_import_whatsapp_links(raw_text: str) -> dict:
    """
    Validate all pasted lines atomically and upsert DivisionWhatsAppGroup rows.

    If any line fails validation (or no entries are present), performs zero DB
    writes and returns the list of errors.
    """
    entries, errors = parse_bulk_whatsapp_links(raw_text)
    if errors:
        return {"created": 0, "updated": 0, "errors": errors}
    if not entries:
        return {
            "created": 0,
            "updated": 0,
            "errors": ["Please paste at least one division link."],
        }

    created = 0
    updated = 0
    with transaction.atomic():
        for div_num, invite_url in entries:
            _, was_created = DivisionWhatsAppGroup.objects.update_or_create(
                division_number=div_num,
                defaults={
                    "invite_url": invite_url,
                    "is_active": True,
                },
            )
            if was_created:
                created += 1
            else:
                updated += 1

    return {"created": created, "updated": updated, "errors": []}


def get_current_published_season() -> Season | None:
    """Return the latest published (non-draft) ladder season, if any."""
    return (
        Season.objects.filter(is_draft=False)
        .order_by("-start_date", "-season_round", "-id")
        .first()
    )


def get_user_active_division_whatsapp_url(
    user,
    ladder: Ladder | None,
    *,
    current_season: Season | None = None,
) -> str | None:
    """
    Return the WhatsApp invite URL for `ladder` only if `user` is an active
    participant in that specific division of the current open, published round.
    """
    if user is None or not getattr(user, "is_authenticated", False):
        return None
    if not getattr(user, "is_active", True):
        return None
    if ladder is None:
        return None
    if ladder.season.is_draft:
        return None

    active_season = (
        current_season
        if current_season is not None
        else get_current_published_season()
    )
    if (
        active_season is None
        or active_season.is_draft
        or ladder.season_id != active_season.id
    ):
        return None

    if ladder.is_closed():
        return None

    if not League.objects.filter(ladder=ladder, player__user=user).exists():
        return None

    group = (
        DivisionWhatsAppGroup.objects.filter(
            division_number=ladder.division,
            is_active=True,
        )
        .exclude(invite_url="")
        .first()
    )
    return group.invite_url if group else None
