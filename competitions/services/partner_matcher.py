from dataclasses import dataclass
from difflib import SequenceMatcher
import re

from competitions.normalization import are_nicknames, clean_display_name, normalize_name

_MEMBER_ID_RE = re.compile(r"(?:\(\s*|#)(\d{2,6})(?:\s*\)|\b)")
_PARENS_RE = re.compile(r"\([^)]*\)")
_MULTI_SPACE_RE = re.compile(r"\s+")
_TOKEN_SPLIT_RE = re.compile(r"[\s\-]+")

_SEEKING_EXACT = frozenset(
    {
        "a n other",
        "a.n. other",
        "an other",
        "tbc",
        "tba",
        "tbd",
        "none",
        "n/a",
        "na",
        "unknown",
        "anyone",
        "any",
        "solo",
        "random",
    }
)

_SEEKING_PHRASE_RE = re.compile(
    r"(?:"
    r"\bdon'?t have a partner\b|"
    r"\bdo not have a partner\b|"
    r"\bno partner\b|"
    r"\bwithout a partner\b|"
    r"\bneed a partner\b|"
    r"\blooking for a partner\b|"
    r"\bmatch me with (?:someone|anyone)\b|"
    r"\bpair me with (?:someone|anyone)\b"
    r")",
    re.IGNORECASE,
)

_COURTESY_ONLY_RE = re.compile(
    r"^(?:thanks|thank you|cheers|please|ta|thx)[!.\s]*$",
    re.IGNORECASE,
)

_TRAILING_PHRASES_RE = re.compile(
    r"(?:"
    r"\s+in\s+(?:men'?s|women'?s|ladies'?|mixed)\s+doubles?\b|"
    r"\s+is\s+my\s+(?:(?:men'?s|women'?s|ladies'?|mixed)\s+)?(?:doubles?\s+)?partner\b|"
    r"\s+(?:(?:men'?s|women'?s|ladies'?|mixed)\s+)?(?:doubles?\s+)?partner|"
    r"(?:\s*,)?\s*(?:thanks|thank you|cheers|please)[!.]*"
    r")\s*[!.,;:\-]*$",
    re.IGNORECASE,
)

_LEADING_WRAPPER_RE = re.compile(
    r"^(?:"
    r"can\s+i\s+please(?:\s+play)?\s+with|"
    r"i(?:'ll|\s+will)\s+play\s+with|"
    r"please\s+pair\s+me\s+with|"
    r"pair\s+me\s+with|"
    r"partnered\s+with|"
    r"partnering(?:\s+with)?|"
    r"playing\s+with|"
    r"play\s+with|"
    r"entering\s+with|"
    r"doubles\s+with|"
    r"(?:men'?s|women'?s|ladies'?|mixed)?\s*(?:doubles?\s+)?partner(?:\s+is)?|"
    r"with"
    r")\b[\s:\-–—,]*",
    re.IGNORECASE,
)

_SELF_CONNECTOR_RE = re.compile(
    r"^(?:,|–|-|\band\b|\bwith\b|\bpartnering(?:\s+with)?\b|\bpartnered\s+with\b|\bplaying\s+with\b)\s*",
    re.IGNORECASE,
)


def _norm_quotes(text: str) -> str:
    return (
        (text or "")
        .replace("\u2019", "'")
        .replace("\u2018", "'")
        .replace("\u201c", '"')
        .replace("\u201d", '"')
    )


def is_seeking_partner_comment(comment: str | None) -> bool:
    """Return True if the comment asks for a partner or uses a placeholder like 'A N Other'."""
    if not comment:
        return False
    norm = _MULTI_SPACE_RE.sub(" ", _norm_quotes(comment).strip().lower())
    cleaned_exact = norm.strip(" .!?,;:-")
    if cleaned_exact in _SEEKING_EXACT:
        return True
    return bool(_SEEKING_PHRASE_RE.search(norm))


def extract_member_ids_from_comment(comment: str | None) -> set[str]:
    """Extract numeric ClubSolutions member IDs like '( 1433 )' or '#1433'."""
    if not comment:
        return set()
    return {m.group(1).lstrip("0") or m.group(1) for m in _MEMBER_ID_RE.finditer(comment)}


def _strip_leading_self_name(line: str, self_profiles: list[tuple[str, ...]]) -> str:
    """If a comment starts with the entrant's own name followed by a connector, strip it."""
    if not line or not self_profiles:
        return line
    tokens = line.split()
    if len(tokens) < 2:
        return line

    norm_full_prefixes = {
        p[0].replace("-", " ") for p in self_profiles if p and p[0]
    }
    max_words = min(4, len(tokens) - 1)
    for k in range(max_words, 0, -1):
        prefix_norm = normalize_name(" ".join(tokens[:k])).replace("-", " ")
        if not prefix_norm or prefix_norm not in norm_full_prefixes:
            continue
        rest = " ".join(tokens[k:]).lstrip()
        # Handle comma attached to last token of self-name ("Steve Scott Robson, partnering ...")
        if not rest:
            continue
        if _SELF_CONNECTOR_RE.match(rest):
            return _SELF_CONNECTOR_RE.sub("", rest).strip()

    # Also check prefix ending with punctuation directly inside tokens[:k]
    for k in range(max_words, 0, -1):
        raw_head = " ".join(tokens[:k])
        stripped_head = raw_head.rstrip(",;:-")
        if stripped_head == raw_head:
            continue
        prefix_norm = normalize_name(stripped_head).replace("-", " ")
        if prefix_norm and prefix_norm in norm_full_prefixes:
            rest = " ".join(tokens[k:]).strip()
            if rest:
                return _SELF_CONNECTOR_RE.sub("", rest).strip()
    return line


def clean_partner_comment_segments(
    comment: str | None,
    *,
    self_names: tuple[str, ...] = (),
) -> list[str]:
    """Extract cleaned candidate partner strings from a raw ClubSolutions comment."""
    if not comment:
        return []
    raw_norm = _norm_quotes(comment)
    self_profiles = [
        (normalize_name(n),)
        for n in self_names
        if normalize_name(n)
    ]

    segments: list[str] = []
    for raw_line in raw_norm.splitlines():
        line = clean_display_name(raw_line)
        if not line or _COURTESY_ONLY_RE.match(line):
            continue
        if is_seeking_partner_comment(line):
            continue

        line = _PARENS_RE.sub(" ", line)
        line = clean_display_name(line)
        if not line:
            continue

        # Iteratively strip leading self-name / wrapper phrases and trailing noise
        for _ in range(4):
            prev = line
            line = _strip_leading_self_name(line, self_profiles)
            line = _LEADING_WRAPPER_RE.sub("", line).strip()
            line = _TRAILING_PHRASES_RE.sub("", line).strip()
            line = line.strip(" .!?,;:\"-–—")
            if line == prev:
                break

        if line and not _COURTESY_ONLY_RE.match(line) and not is_seeking_partner_comment(line):
            segments.append(line)

    return segments


@dataclass(frozen=True)
class _NameProfile:
    full_norm: str
    tokens: tuple[str, ...]
    first: str
    last: str
    first_last: str
    surname_initials: str


def _build_name_profile(raw_name: str | None) -> _NameProfile | None:
    norm = normalize_name(raw_name)
    if not norm:
        return None
    tokens = tuple(t for t in _TOKEN_SPLIT_RE.split(norm) if t)
    if not tokens:
        return None
    first = tokens[0]
    last = tokens[-1] if len(tokens) >= 2 else ""
    first_last = f"{first} {last}".strip() if last else first
    surname_initials = "".join(t[0] for t in tokens[1:]) if len(tokens) >= 2 else ""
    return _NameProfile(
        full_norm=norm,
        tokens=tokens,
        first=first,
        last=last,
        first_last=first_last,
        surname_initials=surname_initials,
    )


def _build_entrant_profiles(row: dict) -> list[_NameProfile]:
    raw_names: list[str] = []
    if row.get("matched_display_name"):
        raw_names.append(str(row["matched_display_name"]))
    if row.get("raw_name"):
        raw_names.append(str(row["raw_name"]))
    seen: set[str] = set()
    profiles: list[_NameProfile] = []
    for raw in raw_names:
        prof = _build_name_profile(raw)
        if prof and prof.full_norm not in seen:
            seen.add(prof.full_norm)
            profiles.append(prof)
    return profiles


def _first_name_score(q_first: str, b_first: str) -> float:
    if not q_first or not b_first:
        return 0.0
    if q_first == b_first:
        return 1.0
    if are_nicknames(q_first, b_first):
        return 0.95
    if (len(q_first) >= 3 and b_first.startswith(q_first)) or (
        len(b_first) >= 3 and q_first.startswith(b_first)
    ):
        return 0.88
    ratio = SequenceMatcher(None, q_first, b_first).ratio()
    return ratio if ratio >= 0.78 else 0.0


def _last_name_score(q_last: str, b_last: str) -> float:
    if not q_last or not b_last:
        return 0.0
    if q_last == b_last:
        return 1.0
    if len(q_last) >= 4 and len(b_last) >= 4:
        ratio = SequenceMatcher(None, q_last, b_last).ratio()
        if ratio >= 0.80:
            return ratio
    return 0.0


def _score_segment_against_profile(
    seg_norm: str,
    q_tokens: tuple[str, ...],
    prof: _NameProfile,
) -> tuple[float, bool]:
    """Return (score, is_single_token_match)."""
    if not seg_norm or not q_tokens:
        return 0.0, False

    if seg_norm == prof.full_norm or seg_norm == prof.first_last:
        return 1.0, False

    if len(q_tokens) >= 2:
        q_first = q_tokens[0]
        q_last = q_tokens[-1]
        q_first_last = f"{q_first} {q_last}"
        q_surname_compact = "".join(q_tokens[1:])

        if len(prof.tokens) >= 2:
            if q_first_last == prof.first_last:
                return 0.99, False

            f_score = _first_name_score(q_first, prof.first)
            l_score = _last_name_score(q_last, prof.last)
            if f_score > 0.0 and l_score > 0.0:
                combined = round(0.45 * f_score + 0.55 * l_score, 4)
                if combined >= 0.80:
                    return min(0.97, combined), False

            # Handle first name + surname initial(s), e.g. 'Ursule T' or 'Steve SR'
            if f_score >= 0.85:
                if (len(q_surname_compact) == 1 and prof.last.startswith(q_surname_compact)) or (
                    len(q_surname_compact) >= 2
                    and prof.surname_initials
                    and q_surname_compact == prof.surname_initials
                ):
                    return 0.90, False

            # Whole-string fuzzy fallback (catches double-letter typos / minor differences)
            whole_ratio = max(
                SequenceMatcher(None, seg_norm, prof.full_norm).ratio(),
                SequenceMatcher(None, q_first_last, prof.first_last).ratio(),
            )
            if whole_ratio >= 0.82:
                return round(whole_ratio, 4), False
        else:
            # Target entrant only has a single-word CSV name (e.g. "Shamama" vs "Shamama Deen")
            f_score = _first_name_score(q_first, prof.first)
            if f_score >= 0.85:
                return round(0.88 * f_score, 4), False

        return 0.0, False

    # Single-token query segment (len == 1)
    tok = q_tokens[0]
    if len(tok) < 3:
        return 0.0, False
    if tok == prof.first or (prof.last and tok == prof.last) or are_nicknames(tok, prof.first):
        return 0.85, True
    if len(tok) >= 4 and len(prof.first) >= 4 and prof.first.startswith(tok):
        return 0.82, True
    return 0.0, False


def _score_candidate(
    comment: str,
    comment_ids: set[str],
    segments: list[str],
    full_norm_comment: str,
    target_row: dict,
    target_profiles: list[_NameProfile],
) -> tuple[float, bool]:
    """Return (best_score, via_single_token_only)."""
    best_score = 0.0
    via_single_token = False

    target_mid = str(target_row.get("member_id") or "").strip().lstrip("0") or str(
        target_row.get("member_id") or ""
    ).strip()
    has_id_match = bool(target_mid and target_mid in comment_ids)
    if has_id_match:
        best_score = 0.98

    for seg in segments:
        seg_norm = normalize_name(seg)
        if not seg_norm:
            continue
        q_tokens = tuple(t for t in _TOKEN_SPLIT_RE.split(seg_norm) if t)
        for prof in target_profiles:
            sc, is_single = _score_segment_against_profile(seg_norm, q_tokens, prof)
            if sc > best_score:
                best_score = sc
                via_single_token = is_single
            elif sc == best_score and not is_single:
                via_single_token = False

    if has_id_match and best_score >= 0.98:
        # Boost slightly if name also appeared cleanly so ID + name beats ambiguity
        name_token_hit = any(
            len(tok) >= 3 and re.search(rf"\b{re.escape(tok)}\b", full_norm_comment)
            for prof in target_profiles
            for tok in prof.tokens
        )
        if name_token_hit:
            best_score = 1.0
        via_single_token = False

    # Multi-word full-name substring scan fallback on raw normalized comment
    if best_score < 0.90 and full_norm_comment:
        for prof in target_profiles:
            if len(prof.tokens) >= 2 and len(prof.first) >= 2 and len(prof.last) >= 2:
                pat = rf"\b{re.escape(prof.first)}\s+{re.escape(prof.last)}\b"
                if re.search(pat, full_norm_comment):
                    if 0.92 > best_score:
                        best_score = 0.92
                        via_single_token = False

    return best_score, via_single_token


def match_doubles_partners_from_comments(
    *,
    event_key: str,
    event_label: str,
    rows: list[dict],
) -> dict:
    """
    Match doubles partners within a single event using CSV Comment text and Member IDs.

    `rows` items expect:
      - `row_index`: int
      - `raw_name`: str
      - `matched_display_name`: str | None
      - `competitor_id`: int | None
      - `ladder_player_id`: int | None
      - `member_id`: str (optional)
      - `comment`: str (notes column)
    """
    profiles_by_row: dict[int, list[_NameProfile]] = {
        r["row_index"]: _build_entrant_profiles(r) for r in rows
    }
    row_by_idx: dict[int, dict] = {r["row_index"]: r for r in rows}

    def _same_person(a: dict, b: dict) -> bool:
        if a["row_index"] == b["row_index"]:
            return True
        if a.get("competitor_id") and a.get("competitor_id") == b.get("competitor_id"):
            return True
        if a.get("ladder_player_id") and a.get("ladder_player_id") == b.get("ladder_player_id"):
            return True
        return False

    def _display_name(r: dict) -> str:
        return str(r.get("matched_display_name") or r.get("raw_name") or "").strip()

    # Target resolution per row
    target_by_row: dict[int, int | None] = {}
    ambiguous_by_row: set[int] = set()
    seeking_by_row: set[int] = set()

    for r in rows:
        idx = r["row_index"]
        comment = str(r.get("comment") or "").strip()
        if not comment:
            target_by_row[idx] = None
            continue
        if is_seeking_partner_comment(comment):
            target_by_row[idx] = None
            seeking_by_row.add(idx)
            continue

        self_names = tuple(
            n for n in (r.get("raw_name") or "", r.get("matched_display_name") or "") if n
        )
        segments = clean_partner_comment_segments(comment, self_names=self_names)
        comment_ids = extract_member_ids_from_comment(comment)
        full_norm = normalize_name(_PARENS_RE.sub(" ", _norm_quotes(comment)))

        scored: list[tuple[float, bool, int]] = []
        for other in rows:
            if _same_person(r, other):
                continue
            sc, via_single = _score_candidate(
                comment=comment,
                comment_ids=comment_ids,
                segments=segments,
                full_norm_comment=full_norm,
                target_row=other,
                target_profiles=profiles_by_row[other["row_index"]],
            )
            if sc >= 0.80:
                scored.append((sc, via_single, other["row_index"]))

        if not scored:
            target_by_row[idx] = None
            continue

        scored.sort(key=lambda item: (-item[0], item[2]))
        best_sc, best_via_single, best_idx = scored[0]
        second_sc = scored[1][0] if len(scored) > 1 else None

        # Refuse to auto-pick when multiple entrants tie closely, especially for single-token comments
        if second_sc is not None and (best_sc - second_sc) < 0.05:
            target_by_row[idx] = None
            ambiguous_by_row.add(idx)
            continue
        if best_via_single and len([s for s in scored if s[1]]) > 1:
            target_by_row[idx] = None
            ambiguous_by_row.add(idx)
            continue

        target_by_row[idx] = best_idx

    paired_rows: set[int] = set()
    paired_with: dict[int, int] = {}
    suggested_pairs: list[dict] = []

    def _add_pair(idx_a: int, idx_b: int, *, confidence: str, default_accepted: bool, reason: str):
        paired_rows.add(idx_a)
        paired_rows.add(idx_b)
        paired_with[idx_a] = idx_b
        paired_with[idx_b] = idx_a
        ra = row_by_idx[idx_a]
        rb = row_by_idx[idx_b]
        suggested_pairs.append(
            {
                "pair_id": f"{event_key}:{idx_a}:{idx_b}",
                "row_index_a": idx_a,
                "name_a": _display_name(ra),
                "comment_a": str(ra.get("comment") or "").strip(),
                "row_index_b": idx_b,
                "name_b": _display_name(rb),
                "comment_b": str(rb.get("comment") or "").strip(),
                "confidence": confidence,
                "default_accepted": default_accepted,
                "reason": reason,
            }
        )

    # Pass 1: Mutual matches (A -> B and B -> A)
    for r in rows:
        idx_a = r["row_index"]
        if idx_a in paired_rows:
            continue
        idx_b = target_by_row.get(idx_a)
        if idx_b is not None and idx_b not in paired_rows and target_by_row.get(idx_b) == idx_a:
            _add_pair(
                idx_a,
                idx_b,
                confidence="mutual",
                default_accepted=True,
                reason="Mutual comment match",
            )

    # Compute remaining incoming pointers among currently unpaired rows
    incoming_unpaired: dict[int, list[int]] = {}
    for idx_src, idx_tgt in target_by_row.items():
        if idx_src in paired_rows or idx_tgt is None or idx_tgt in paired_rows:
            continue
        incoming_unpaired.setdefault(idx_tgt, []).append(idx_src)

    # Pass 2: Clean one-way matches (A -> B, unique claimant, B left comment blank)
    for r in rows:
        idx_a = r["row_index"]
        if idx_a in paired_rows:
            continue
        idx_b = target_by_row.get(idx_a)
        if idx_b is None or idx_b in paired_rows:
            continue
        if target_by_row.get(idx_b) is not None:
            continue
        if len(incoming_unpaired.get(idx_b, [])) != 1:
            continue
        rb = row_by_idx[idx_b]
        comment_b = str(rb.get("comment") or "").strip()
        if not comment_b:
            _add_pair(
                idx_a,
                idx_b,
                confidence="one_way",
                default_accepted=True,
                reason=f"{_display_name(r)} named {_display_name(rb)} ({_display_name(rb)} left comment blank)",
            )

    # Pass 3: Soft conflicts (A -> B, unique claimant, B wrote something unmatched/seeking)
    for r in rows:
        idx_a = r["row_index"]
        if idx_a in paired_rows:
            continue
        idx_b = target_by_row.get(idx_a)
        if idx_b is None or idx_b in paired_rows:
            continue
        if target_by_row.get(idx_b) is not None:
            continue
        if len(incoming_unpaired.get(idx_b, [])) != 1:
            continue
        rb = row_by_idx[idx_b]
        comment_b = str(rb.get("comment") or "").strip()
        if comment_b:
            _add_pair(
                idx_a,
                idx_b,
                confidence="conflict",
                default_accepted=False,
                reason=(
                    f'{_display_name(r)} named {_display_name(rb)}, '
                    f'but {_display_name(rb)} wrote "{comment_b}" — confirm to pair'
                ),
            )

    # Pass 4: Classify remaining unpaired rows
    multi_target_sources: set[int] = set()
    multi_target_receivers: dict[int, list[int]] = {}
    for idx_tgt, srcs in incoming_unpaired.items():
        if idx_tgt not in paired_rows and len(srcs) > 1:
            unpaired_srcs = [s for s in srcs if s not in paired_rows]
            if len(unpaired_srcs) > 1:
                multi_target_receivers[idx_tgt] = unpaired_srcs
                multi_target_sources.update(unpaired_srcs)

    unpaired: list[dict] = []
    for r in rows:
        idx = r["row_index"]
        if idx in paired_rows:
            continue
        comment = str(r.get("comment") or "").strip()
        tgt = target_by_row.get(idx)

        if idx in multi_target_receivers:
            claimant_names = ", ".join(
                _display_name(row_by_idx[s]) for s in multi_target_receivers[idx]
            )
            status = "ambiguous"
            reason = f"Named by multiple players ({claimant_names})"
        elif idx in multi_target_sources and tgt is not None:
            status = "ambiguous"
            reason = (
                f"Multiple players named {_display_name(row_by_idx[tgt])} — "
                "choose pairing manually"
            )
        elif tgt is not None and tgt in paired_with:
            tgt_name = _display_name(row_by_idx[tgt])
            partner_name = _display_name(row_by_idx[paired_with[tgt]])
            status = "partner_already_paired"
            reason = f"Named {tgt_name} (already paired with {partner_name})"
        elif idx in seeking_by_row or is_seeking_partner_comment(comment):
            status = "seeking_partner"
            reason = "Asked to be matched with a partner"
        elif idx in ambiguous_by_row:
            status = "ambiguous"
            reason = f'Comment "{comment}" matched multiple entrants in {event_label}'
        elif comment:
            status = "partner_not_entered"
            reason = f'Comment "{comment}" — no matching entrant found in {event_label}'
        else:
            status = "no_comment"
            reason = "No partner listed"

        unpaired.append(
            {
                "row_index": idx,
                "name": _display_name(r),
                "comment": comment,
                "status": status,
                "reason": reason,
            }
        )

    return {
        "event_key": event_key,
        "event_label": event_label,
        "suggested_pairs": suggested_pairs,
        "unpaired": unpaired,
    }
