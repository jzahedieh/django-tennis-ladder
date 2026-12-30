import re
import unicodedata

_WHITESPACE_RE = re.compile(r"\s+")
_NON_NAME_CHAR_RE = re.compile(r"[^a-z0-9\s\-']")


def clean_display_name(raw_name: str | None) -> str:
    """Trim leading/trailing whitespace and collapse internal spaces."""
    if not raw_name:
        return ""
    return _WHITESPACE_RE.sub(" ", str(raw_name)).strip()


def normalize_name(raw_name: str | None) -> str:
    """
    Fold diacritics to ASCII, lowercase, strip punctuation noise, and collapse
    whitespace (e.g. 'Paul Guénault' -> 'paul guenault').
    """
    cleaned = clean_display_name(raw_name)
    if not cleaned:
        return ""
    decomposed = unicodedata.normalize("NFKD", cleaned)
    ascii_only = decomposed.encode("ascii", "ignore").decode("ascii")
    lowered = ascii_only.lower()
    stripped = _NON_NAME_CHAR_RE.sub(" ", lowered)
    return _WHITESPACE_RE.sub(" ", stripped).strip()
