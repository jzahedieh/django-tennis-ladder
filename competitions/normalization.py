import re
import unicodedata

# Curated nickname equivalence groups used ONLY for UnresolvedIdentity
# candidate suggestions — never for silent auto-merging.
NICKNAME_GROUPS: tuple[frozenset[str], ...] = (
    frozenset({"rob", "robbie", "robby", "bob", "bobby", "robert", "roberto"}),
    frozenset({"jim", "jimmy", "jamie", "james"}),
    frozenset({"jeff", "geoff", "jeffrey", "geoffrey"}),
    frozenset({"izzy", "izzie", "issy", "issie", "ismilda", "isabel", "isabella", "isabelle"}),
    frozenset({"mike", "mick", "mickey", "michael"}),
    frozenset({"tom", "tommy", "thomas"}),
    frozenset({"dave", "davy", "david"}),
    frozenset({"nick", "nicky", "nicholas", "nicolas"}),
    frozenset({"jon", "jonny", "john", "johnny", "jonathan"}),
    frozenset({"chris", "christopher", "christian"}),
    frozenset({"matt", "matty", "matthew"}),
    frozenset({"dan", "danny", "daniel"}),
    frozenset({"will", "bill", "billy", "liam", "william"}),
    frozenset({"ben", "benny", "benjamin"}),
    frozenset({"alex", "al", "alexander", "alexandra", "alexis"}),
    frozenset({"phil", "philip", "phillip"}),
    frozenset({"andy", "drew", "andrew"}),
    frozenset({"rich", "rick", "ricky", "dick", "richard"}),
    frozenset({"pete", "peter"}),
    frozenset({"steve", "steven", "stephen"}),
    frozenset({"tony", "anthony", "antonio"}),
    frozenset({"joe", "joey", "joseph"}),
    frozenset({"sam", "sammy", "samuel", "samantha"}),
    frozenset({"liz", "lizzie", "beth", "elizabeth"}),
    frozenset({"kate", "katie", "kathy", "katherine", "catherine"}),
    frozenset({"sue", "suzie", "susan", "suzanne"}),
    frozenset({"jo", "joanne", "joanna"}),
    frozenset({"russ", "russell"}),
    frozenset({"ron", "ronnie", "ronald"}),
    frozenset({"tim", "timmy", "timothy"}),
    frozenset({"pat", "paddy", "patsy", "patrick", "patricia"}),
    frozenset({"jess", "jessie", "jessica"}),
)

_NICKNAME_INDEX: dict[str, frozenset[str]] = {}
for _group in NICKNAME_GROUPS:
    for _token in _group:
        _NICKNAME_INDEX[_token] = _group

_WHITESPACE_RE = re.compile(r"\s+")
_NON_NAME_CHAR_RE = re.compile(r"[^a-z0-9\s\-']")
_DOUBLES_SPLIT_RE = re.compile(r"\s*(?:&|\+|/|\band\b)\s*", re.IGNORECASE)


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


def split_name(raw_name: str | None) -> tuple[str, str]:
    """
    Split a display name into (first_name, last_name).
    Single-word names return (word, '').
    Multi-word names assign the first token as first_name and the remaining
    tokens as last_name (preserving compound surnames such as 'de Beauffort').
    """
    cleaned = clean_display_name(raw_name)
    if not cleaned:
        return "", ""
    parts = cleaned.split(" ")
    if len(parts) == 1:
        return parts[0], ""
    return parts[0], " ".join(parts[1:])


def split_doubles_label(raw_label: str | None) -> list[str]:
    """
    Split a doubles entrant label (e.g. 'Bartu Akcaba &  Liu Li' or 'A / B')
    into cleaned individual member strings.
    """
    cleaned = clean_display_name(raw_label)
    if not cleaned:
        return []
    parts = [clean_display_name(p) for p in _DOUBLES_SPLIT_RE.split(cleaned)]
    return [p for p in parts if p]


def is_bye_label(raw_label: str | None) -> bool:
    return normalize_name(raw_label) in {"bye", "byes"}


def are_nicknames(first_a: str, first_b: str) -> bool:
    a = normalize_name(first_a)
    b = normalize_name(first_b)
    if not a or not b or a == b:
        return False
    group = _NICKNAME_INDEX.get(a)
    return bool(group and b in group)
