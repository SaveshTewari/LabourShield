"""Bundle builder (Agent 14) — paginated exhibit index, hash manifest,
text redaction and combined text export.

Spec sections 4, 7, 8 (Bundle builder / Evidence vault rows):
indexed exhibits with sequential pagination, a hash manifest that
verifies against the actual exhibits, optional redacted *text* copies,
and no claim that a locally generated bundle will be accepted by the
CCMA (or any forum).

Pure functions only: no I/O, no database, no clock. The caller passes
``now_iso``; this module never reads the current time.

Exhibit shape (input)::

    {"id": str, "title": str, "sha256": str, "pages": int,
     "text_excerpt_pages": [str | {"page_no": int, "text": str}]  # optional
     "case_id": str,   # optional; if present it must match the case
     "order": int}     # optional; sorts before input order when present

``pages`` may also be the Agent-10 ingest list
``[{"page_no": int, "text": str}, ...]``; its length is then the page
count and the list doubles as the text excerpt. Fallback key aliases
(``exhibit_id``/``name``/``hash``/``caseId``) are accepted on input;
the manifest always emits the canonical keys.

Manifest shape::

    {"case_id": str, "generated_at": str,
     "exhibits": [{"id", "title", "sha256", "pages",
                   "page_range": [start, end]}],
     "bundle_sha256": str}

``bundle_sha256`` is the SHA-256 of the canonical JSON of the manifest
exhibits list: ``json.dumps(exhibits, sort_keys=True,
separators=(",", ":"), ensure_ascii=False)`` encoded as UTF-8.
Page ranges start at 1 and are cumulative by ``pages``; the HTML index
renders each range as ``"<start>-<end>"`` exactly as computed.
"""

from __future__ import annotations

import hashlib
import html
import json
import re

__all__ = [
    "DISCLAIMER",
    "REDACTED_MARKER",
    "build_bundle",
    "verify_manifest",
    "redact_text",
    "redact_exhibit",
    "export_bundle_text",
]

#: Verbatim disclaimer required on the cover page and the HTML index.
DISCLAIMER = "Index/manifest generated locally; CCMA acceptance not guaranteed"

REDACTED_MARKER = "[REDACTED]"

_MISSING = object()
_TEXT_CT_PREFIX = "text/"
_BINARY_TYPES = {
    "pdf", "binary", "image", "scan", "docx", "doc", "xls", "xlsx",
    "zip", "audio", "video",
}
_BINARY_KEYS = (
    "data", "bytes", "content_bytes", "file_bytes", "pdf_bytes",
    "raw_bytes", "blob", "binary",
)
_EXCERPT_LIST_KEYS = (
    "text_excerpt_pages", "excerpt_pages", "extracted_pages",
    "pages_text", "text_pages",
)
_SINGLE_TEXT_KEYS = ("text", "extracted_text", "content_text", "body", "content")
_RANGE_STR_RE = re.compile(
    r"^\s*(\d+)\s*(?:-|–|—|\.\.|to)\s*(\d+)\s*$", re.IGNORECASE
)
_RANGE_SINGLE_RE = re.compile(r"^\s*(\d+)\s*$")


# --------------------------------------------------------------------------
# Small shape helpers (forgiving on key aliases, strict on values)
# --------------------------------------------------------------------------

def _is_int(value) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _as_id(value):
    """Return value as a non-empty string id, or None when absent/blank."""
    if value is None:
        return None
    text = value if isinstance(value, str) else str(value)
    return text if text.strip() else None


def _get(d, *keys):
    for key in keys:
        if key in d and d[key] is not None:
            return d[key]
    return _MISSING


def _case_id_of(d):
    if not isinstance(d, dict):
        return None
    value = _get(d, "case_id", "caseId")
    if value is not _MISSING:
        return _as_id(value)
    return None


def _case_id_from_case(case):
    case_id = _case_id_of(case)
    if case_id is not None:
        return case_id
    return _as_id(case.get("id")) if isinstance(case, dict) else None


def _exhibit_id(exhibit):
    if not isinstance(exhibit, dict):
        return None
    value = _get(exhibit, "id", "exhibit_id", "evidence_id")
    return _as_id(value) if value is not _MISSING else None


def _exhibit_title(exhibit, fallback_id):
    if isinstance(exhibit, dict):
        value = _get(exhibit, "title", "name", "filename", "file_name")
        if value is not _MISSING:
            text = value if isinstance(value, str) else str(value)
            if text.strip():
                return text
    return fallback_id


def _exhibit_sha(exhibit):
    if not isinstance(exhibit, dict):
        return None
    value = _get(exhibit, "sha256", "sha_256", "hash")
    if value is _MISSING:
        return None
    if not isinstance(value, str):
        raise TypeError("exhibit sha256 must be a string")
    return value if value.strip() else None


def _exhibit_case_id(exhibit):
    if not isinstance(exhibit, dict):
        return None
    case_id = _case_id_of(exhibit)
    if case_id is not None:
        return case_id
    nested = exhibit.get("case")
    if isinstance(nested, dict):
        return _case_id_from_case(nested)
    if isinstance(nested, str) and nested.strip():
        return nested
    return None


def _pages_count(raw, exhibit_id):
    """Page count from an int or an ingest page list; strict otherwise."""
    if isinstance(raw, (list, tuple)):
        return len(raw)
    if _is_int(raw):
        if raw < 1:
            raise ValueError(
                f"exhibit {exhibit_id!r}: 'pages' must be a positive int, got {raw!r}"
            )
        return raw
    raise ValueError(
        f"exhibit {exhibit_id!r}: 'pages' must be a positive int, got {raw!r}"
    )


def _excerpt_info(exhibit):
    """Normalise an exhibit's text excerpt.

    Returns ``(entries, shape)`` where entries is a list of
    ``{"page_no": int | None, "text": str}`` or ``None`` when the exhibit
    carries no text excerpt at all. shape is ``"dicts"``, ``"strings"``
    or ``"single"``.
    """
    if not isinstance(exhibit, dict):
        return None, None
    raw = _MISSING
    for key in _EXCERPT_LIST_KEYS:
        if key in exhibit and exhibit[key] is not None:
            raw = exhibit[key]
            break
    if raw is _MISSING and isinstance(exhibit.get("pages"), (list, tuple)):
        raw = exhibit["pages"]
    if raw is not _MISSING:
        if not isinstance(raw, (list, tuple)):
            raise ValueError("text excerpt pages must be a list")
        entries = []
        shape = "strings"
        for item in raw:
            if isinstance(item, str):
                entries.append({"page_no": None, "text": item})
            elif isinstance(item, dict):
                shape = "dicts"
                text = _get(item, "text", "excerpt", "content", "extract")
                if text is _MISSING or not isinstance(text, str):
                    raise ValueError("excerpt page dict must carry a 'text' string")
                page_no = _get(item, "page_no", "page", "number")
                if page_no is _MISSING:
                    page_no = None
                elif not _is_int(page_no):
                    raise ValueError("excerpt page_no must be an int")
                entries.append({"page_no": page_no, "text": text})
            else:
                raise ValueError("excerpt pages must be strings or dicts with 'text'")
        return entries, shape
    for key in _SINGLE_TEXT_KEYS:
        value = exhibit.get(key)
        if isinstance(value, str):
            return [{"page_no": 1, "text": value}], "single"
    return None, None


def _validate_excerpts(exhibit_id, entries, pages_count):
    if len(entries) > pages_count:
        raise ValueError(
            f"exhibit {exhibit_id!r}: excerpt has {len(entries)} pages but the "
            f"exhibit has only {pages_count} pages"
        )
    seen = set()
    for entry in entries:
        page_no = entry["page_no"]
        if page_no is None:
            continue
        if not 1 <= page_no <= pages_count:
            raise ValueError(
                f"exhibit {exhibit_id!r}: excerpt page_no {page_no} is outside "
                f"the exhibit page count {pages_count}"
            )
        if page_no in seen:
            raise ValueError(
                f"exhibit {exhibit_id!r}: duplicate excerpt page_no {page_no}"
            )
        seen.add(page_no)


def _coerce_iso(value):
    if value is None:
        return ""
    if isinstance(value, str):
        return value
    isoformat = getattr(value, "isoformat", None)
    if callable(isoformat):
        return str(isoformat())
    raise TypeError(f"expected an ISO string, got {type(value).__name__}")


def _bundle_sha256(entries):
    canonical = json.dumps(
        entries, sort_keys=True, separators=(",", ":"), ensure_ascii=False
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _parse_page_range(value):
    """Parse a page_range in list/dict/string form to (start, end) or None."""
    if _is_int(value):
        return (value, value)
    if isinstance(value, (list, tuple)) and len(value) == 2:
        start, end = value
        if _is_int(start) and _is_int(end):
            return (start, end)
        return None
    if isinstance(value, dict):
        start = _get(value, "start", "from", "first", "page_start", "start_page")
        end = _get(value, "end", "to", "last", "page_end", "end_page")
        if start is not _MISSING and end is not _MISSING and _is_int(start) and _is_int(end):
            return (start, end)
        return None
    if isinstance(value, str):
        match = _RANGE_STR_RE.match(value)
        if match:
            return (int(match.group(1)), int(match.group(2)))
        match = _RANGE_SINGLE_RE.match(value)
        if match:
            number = int(match.group(1))
            return (number, number)
    return None


def _entry_range(entry):
    raw = entry.get("page_range", _MISSING)
    if raw is _MISSING:
        raw = entry.get("pages_range", _MISSING)
    if raw is not _MISSING:
        return _parse_page_range(raw)
    start = _get(entry, "page_range_start", "start_page", "page_start")
    end = _get(entry, "page_range_end", "end_page", "page_end")
    if start is not _MISSING and end is not _MISSING:
        return _parse_page_range([start, end])
    return None


# --------------------------------------------------------------------------
# build_bundle
# --------------------------------------------------------------------------

def _index_html(manifest):
    def esc(value):
        return html.escape(str(value), quote=True)

    rows = []
    for entry in manifest["exhibits"]:
        start, end = entry["page_range"]
        rows.append(
            "<tr>"
            f"<td>{esc(entry['id'])}</td>"
            f"<td>{esc(entry['title'])}</td>"
            f"<td>{entry['pages']}</td>"
            f"<td>{start}-{end}</td>"
            f"<td>{esc(entry['sha256'])}</td>"
            "</tr>"
        )
    if not rows:
        rows.append('<tr><td colspan="5">No exhibits</td></tr>')
    generated = manifest["generated_at"]
    generated_line = f"<p>Generated: {esc(generated)}</p>\n" if generated else ""
    return (
        "<!DOCTYPE html>\n"
        '<html lang="en">\n<head>\n<meta charset="utf-8">\n'
        f"<title>Bundle index — case {esc(manifest['case_id'])}</title>\n"
        "</head>\n<body>\n"
        "<h1>Bundle index</h1>\n"
        f"<p>Case: {esc(manifest['case_id'])}</p>\n"
        f"{generated_line}"
        f'<p class="draft"><strong>DRAFT</strong> — {DISCLAIMER}.</p>\n'
        "<table>\n<thead><tr>"
        "<th>Exhibit</th><th>Title</th><th>Pages</th>"
        "<th>Bundle pages</th><th>SHA-256</th>"
        "</tr></thead>\n<tbody>\n"
        + "\n".join(rows)
        + "\n</tbody>\n</table>\n"
        f"<p>Bundle SHA-256: {esc(manifest['bundle_sha256'])}</p>\n"
        "</body>\n</html>\n"
    )


def build_bundle(case, exhibits, now_iso=None, *, generated_at=None):
    """Build ``{"index_html": str, "manifest": dict}`` for one case.

    Exhibits keep their input order unless an exhibit carries an int
    ``order`` key, in which case ordered exhibits come first sorted by
    it (stable for ties). Page ranges are assigned sequentially from 1.
    Raises ``ValueError`` for duplicate ids, missing/invalid page counts
    or hashes, excerpts longer than the exhibit, and exhibits belonging
    to a different case. ``now_iso`` is caller-supplied (never a clock):
    it falls back to the ``generated_at`` keyword, then
    ``case["generated_at"]``, then ``""``.
    """
    if not isinstance(case, dict):
        raise TypeError("case must be a dict")
    case_id = _case_id_from_case(case)
    if case_id is None:
        raise ValueError("case must carry a non-empty 'case_id' (or 'id')")
    if exhibits is None or not isinstance(exhibits, (list, tuple)):
        raise TypeError("exhibits must be a list of exhibit dicts")

    def sort_key(item):
        idx, exhibit = item
        order = exhibit.get("order") if isinstance(exhibit, dict) else None
        if _is_int(order):
            return (0, order, idx)
        return (1, 0, idx)

    ordered = [ex for _, ex in sorted(enumerate(exhibits), key=sort_key)]

    entries = []
    seen = set()
    start = 1
    for exhibit in ordered:
        if not isinstance(exhibit, dict):
            raise TypeError("each exhibit must be a dict")
        exhibit_id = _exhibit_id(exhibit)
        if exhibit_id is None:
            raise ValueError("every exhibit must carry a non-empty 'id'")
        if exhibit_id in seen:
            raise ValueError(f"duplicate exhibit id {exhibit_id!r}")
        seen.add(exhibit_id)
        exhibit_case = _exhibit_case_id(exhibit)
        if exhibit_case is not None and exhibit_case != case_id:
            raise ValueError(
                f"exhibit {exhibit_id!r} belongs to unrelated case "
                f"{exhibit_case!r} (bundle case {case_id!r})"
            )
        sha256 = _exhibit_sha(exhibit)
        if sha256 is None:
            raise ValueError(f"exhibit {exhibit_id!r}: missing 'sha256'")
        pages_raw = exhibit.get("pages", _MISSING)
        if pages_raw is _MISSING:
            raise ValueError(f"exhibit {exhibit_id!r}: missing 'pages'")
        pages = _pages_count(pages_raw, exhibit_id)
        excerpts, _shape = _excerpt_info(exhibit)
        if excerpts is not None:
            _validate_excerpts(exhibit_id, excerpts, pages)
        end = start + pages - 1
        entries.append({
            "id": exhibit_id,
            "title": _exhibit_title(exhibit, exhibit_id),
            "sha256": sha256,
            "pages": pages,
            "page_range": [start, end],
        })
        start = end + 1

    effective_generated = (
        _coerce_iso(now_iso)
        or _coerce_iso(generated_at)
        or _coerce_iso(case.get("generated_at"))
        or ""
    )
    manifest = {
        "case_id": case_id,
        "generated_at": effective_generated,
        "exhibits": entries,
        "bundle_sha256": _bundle_sha256(entries),
    }
    return {"index_html": _index_html(manifest), "manifest": manifest}


# --------------------------------------------------------------------------
# verify_manifest
# --------------------------------------------------------------------------

def _actual_info(value):
    """Normalise one actual-exhibit value to {pages, sha256, case_id}."""
    if isinstance(value, dict):
        raw_pages = value.get("pages", _MISSING)
        if isinstance(raw_pages, (list, tuple)):
            pages = len(raw_pages)
        elif _is_int(raw_pages):
            pages = raw_pages
        else:
            raw_pages = _get(value, "page_count", "pagecount")
            pages = raw_pages if _is_int(raw_pages) else None
        sha = _get(value, "sha256", "sha_256", "hash")
        return {
            "pages": pages,
            "sha256": sha if isinstance(sha, str) and sha.strip() else None,
            "case_id": _exhibit_case_id(value),
        }
    if isinstance(value, (list, tuple)):
        if len(value) == 2:
            pages, sha = value
            return {
                "pages": pages if _is_int(pages) else None,
                "sha256": sha if isinstance(sha, str) and sha.strip() else None,
                "case_id": None,
            }
        if len(value) == 1:
            return {"pages": value[0] if _is_int(value[0]) else None,
                    "sha256": None, "case_id": None}
        return {"pages": None, "sha256": None, "case_id": None}
    if _is_int(value):
        return {"pages": value, "sha256": None, "case_id": None}
    if isinstance(value, str) and value.strip():
        return {"pages": None, "sha256": value, "case_id": None}
    return {"pages": None, "sha256": None, "case_id": None}


def _normalise_actual(actual):
    """Return (actual_case_id, {id: info}, errors) for any accepted shape."""
    errors = []
    actual_map = {}
    actual_case = None
    if actual is None:
        return None, {}, []
    source = None
    if isinstance(actual, dict):
        actual_case = _case_id_of(actual)
        exhibits_value = actual.get("exhibits", _MISSING)
        if exhibits_value is not _MISSING and isinstance(
            exhibits_value, (list, tuple, dict)
        ):
            source = exhibits_value
        else:
            source = {
                key: val for key, val in actual.items()
                if key not in ("case_id", "caseId")
            }
    elif isinstance(actual, (list, tuple)):
        source = actual
    else:
        return None, {}, ["actual exhibits must be a dict or a list"]

    if isinstance(source, dict):
        pairs = [(str(key), val) for key, val in source.items()]
    else:
        pairs = []
        for item in source:
            if not isinstance(item, dict):
                errors.append("actual exhibit entries must be dicts")
                continue
            pairs.append((_exhibit_id(item), item))
    for exhibit_id, value in pairs:
        exhibit_id = _as_id(exhibit_id)
        if exhibit_id is None:
            errors.append("actual exhibit without an id")
            continue
        if exhibit_id in actual_map:
            errors.append(f"actual: duplicate exhibit {exhibit_id!r}")
            continue
        actual_map[exhibit_id] = _actual_info(value)
    return actual_case, actual_map, errors


def verify_manifest(manifest, actual):
    """Verify a manifest against the actual exhibits.

    ``actual`` may be a mapping ``{id: {"pages":…, "sha256":…}}`` (values
    may also be ``(pages, sha256)`` tuples, a bare page count, or a bare
    hash), a list of exhibit dicts, or ``{"case_id":…, "exhibits":…}``.
    Detects tampered hashes (including the bundle hash itself), wrong
    page counts, non-sequential page ranges, missing/extra exhibits and
    case mismatches. Returns ``{"ok": bool, "mismatches": [str]}`` and
    never raises for a mismatch — mismatches are reported, not hidden.
    """
    mismatches = []
    if not isinstance(manifest, dict):
        return {"ok": False, "mismatches": ["manifest is not a dict"]}

    manifest_case = _case_id_of(manifest) or _as_id(manifest.get("id"))
    if manifest_case is None:
        mismatches.append("manifest missing case_id")

    entries = manifest.get("exhibits")
    if not isinstance(entries, list):
        mismatches.append("manifest missing exhibits list")
        entries = []

    actual_case, actual_map, actual_errors = _normalise_actual(actual)
    mismatches.extend(actual_errors)
    if (
        actual_case is not None
        and manifest_case is not None
        and actual_case != manifest_case
    ):
        mismatches.append(
            f"case mismatch: manifest case {manifest_case!r} "
            f"!= actual case {actual_case!r}"
        )

    manifest_map = {}
    expected_start = 1
    for position, entry in enumerate(entries, start=1):
        if not isinstance(entry, dict):
            mismatches.append(f"manifest exhibit #{position} is not an object")
            continue
        exhibit_id = _exhibit_id(entry)
        if exhibit_id is None:
            mismatches.append(f"manifest exhibit #{position} is missing an id")
            continue
        if exhibit_id in manifest_map:
            mismatches.append(f"manifest: duplicate exhibit {exhibit_id!r}")
            continue
        manifest_map[exhibit_id] = entry

        raw_pages = entry.get("pages", _MISSING)
        if isinstance(raw_pages, (list, tuple)):
            pages = len(raw_pages)
        elif _is_int(raw_pages):
            pages = raw_pages
        else:
            pages = None
        pages_valid = pages is not None and pages >= 1
        if not pages_valid:
            mismatches.append(
                f"exhibit {exhibit_id}: invalid pages {raw_pages!r} in manifest"
            )

        parsed = _entry_range(entry)
        if parsed is None:
            mismatches.append(
                f"exhibit {exhibit_id}: missing/invalid page_range in manifest"
            )
            if pages_valid:
                expected_start += pages
            continue
        range_start, range_end = parsed
        if pages_valid:
            expected_end = expected_start + pages - 1
            if parsed != (expected_start, expected_end):
                mismatches.append(
                    f"exhibit {exhibit_id}: page_range {range_start}-{range_end} "
                    f"does not match expected {expected_start}-{expected_end} "
                    f"for {pages} pages"
                )
            expected_start += pages
        else:
            expected_start = range_end + 1

        if _get(entry, "sha256", "sha_256", "hash") is _MISSING:
            mismatches.append(f"exhibit {exhibit_id}: missing sha256 in manifest")

    stored_bundle_sha = manifest.get("bundle_sha256")
    if not isinstance(stored_bundle_sha, str) or not stored_bundle_sha.strip():
        mismatches.append("manifest missing bundle_sha256")
    else:
        try:
            recomputed = _bundle_sha256(entries)
        except (TypeError, ValueError):
            mismatches.append(
                "bundle_sha256 cannot be recomputed from manifest exhibits"
            )
        else:
            if recomputed != stored_bundle_sha.strip().lower():
                mismatches.append(
                    "bundle_sha256 mismatch: does not match the hash of "
                    "the manifest exhibits (manifest may have been tampered with)"
                )

    for exhibit_id, entry in manifest_map.items():
        if exhibit_id not in actual_map:
            mismatches.append(
                f"missing exhibit {exhibit_id}: in manifest but not in actual exhibits"
            )
            continue
        info = actual_map[exhibit_id]
        if (
            info["case_id"] is not None
            and manifest_case is not None
            and info["case_id"] != manifest_case
        ):
            mismatches.append(
                f"exhibit {exhibit_id}: case mismatch "
                f"(manifest case {manifest_case!r}, actual case {info['case_id']!r})"
            )
        raw_pages = entry.get("pages")
        manifest_pages = len(raw_pages) if isinstance(raw_pages, (list, tuple)) else raw_pages
        if (
            info["pages"] is not None
            and _is_int(manifest_pages)
            and info["pages"] != manifest_pages
        ):
            mismatches.append(
                f"exhibit {exhibit_id}: page count mismatch "
                f"(manifest {manifest_pages}, actual {info['pages']})"
            )
        manifest_sha = _get(entry, "sha256", "sha_256", "hash")
        if (
            info["sha256"] is not None
            and manifest_sha is not _MISSING
            and isinstance(manifest_sha, str)
            and info["sha256"].lower() != manifest_sha.lower()
        ):
            mismatches.append(
                f"exhibit {exhibit_id}: sha256 mismatch "
                f"(manifest {manifest_sha!r}, actual {info['sha256']!r})"
            )

    for exhibit_id in actual_map:
        if exhibit_id not in manifest_map:
            mismatches.append(
                f"extra exhibit {exhibit_id}: in actual exhibits but not in manifest"
            )

    return {"ok": not mismatches, "mismatches": mismatches}


# --------------------------------------------------------------------------
# Redaction (text only; PDF/binary is out of scope and fails closed)
# --------------------------------------------------------------------------

def _normalise_terms(terms):
    if terms is None:
        return []
    if isinstance(terms, str):
        terms = [terms]
    out = []
    for term in terms:
        if not isinstance(term, str):
            raise TypeError("redaction terms must be strings")
        stripped = term.strip()
        if stripped:
            out.append(stripped)
    return out


def _term_pattern(term):
    """Case-insensitive pattern; whitespace in the term matches any
    whitespace run (so a term split by a newline in extracted text is
    still caught). Non-whitespace characters are matched literally."""
    tokens = term.split()
    if not tokens:
        return None
    return re.compile(r"\s+".join(re.escape(tok) for tok in tokens), re.IGNORECASE)


def _compiled_terms(terms):
    """(term, pattern) pairs, longest term first (stable for ties)."""
    compiled = []
    for term in _normalise_terms(terms):
        pattern = _term_pattern(term)
        if pattern is not None:
            compiled.append((term, pattern))
    compiled.sort(key=lambda pair: len(pair[0]), reverse=True)
    return compiled


def _contains_term(text, compiled):
    """True if any term (other than one contained in the marker itself,
    which cannot be removed by marking) is still present in text."""
    for term, pattern in compiled:
        if term.lower() in REDACTED_MARKER.lower():
            continue
        if pattern.search(text):
            return True
    return False


def redact_text(text, terms):
    """Replace every term (case-insensitive) with ``[REDACTED]``.

    Returns ``(redacted_text, count)``. Whitespace inside a term
    matches any whitespace run, so ``"John Smith"`` also redacts
    ``"John\\nSmith"`` as produced by page extraction. Terms are
    applied longest-first so overlapping terms redact maximally.
    The output must not contain the term bytes for any (non-marker)
    term; callers dealing with legal risk should still treat this as
    text-only redaction — it says nothing about hidden PDF layers.
    """
    if not isinstance(text, str):
        raise TypeError("text must be a string")
    compiled = _compiled_terms(terms)
    total = 0
    result = text

    def one_pass(current):
        made = 0
        for _term, pattern in compiled:
            current, count = pattern.subn(REDACTED_MARKER, current)
            made += count
        return current, made

    result, made = one_pass(result)
    total += made
    for _ in range(2):
        if not _contains_term(result, compiled):
            break
        result, made = one_pass(result)
        total += made
        if made == 0:
            break
    return result, total


def _unsupported_exhibit(exhibit_id, explanation):
    return {
        "exhibit_id": exhibit_id,
        "supported": False,
        "status": "unsupported_manual_redaction",
        "requires_manual_redaction": True,
        "redaction_count": 0,
        "redacted_text": None,
        "redacted_pages": None,
        "explanation": explanation,
    }


def redact_exhibit(exhibit, terms):
    """Redact a text exhibit; fail closed for PDF/binary exhibits.

    Returns a dict with ``supported``, ``requires_manual_redaction``,
    ``redaction_count``, ``redacted_text`` and ``redacted_pages``
    (preserving the input page shape). The original exhibit dict is
    never mutated. An exhibit is treated as non-text — and therefore
    unsupported, requiring manual redaction — when it carries binary
    bytes, a non-text content type (e.g. ``application/pdf``), or a
    binary ``type``; or when no extractable text is present at all.
    A redacted copy is only returned after verifying no term remains
    in it; otherwise the exhibit is reported unsupported instead of
    leaking the un-redacted text.
    """
    if not isinstance(exhibit, dict):
        raise TypeError("exhibit must be a dict")
    exhibit_id = _exhibit_id(exhibit)
    term_list = _normalise_terms(terms)

    content_type = _get(exhibit, "content_type", "mime_type", "media_type", "contentType")
    ct = str(content_type).lower() if content_type is not _MISSING else None
    ex_type = str(exhibit.get("type") or exhibit.get("kind") or "").lower()
    has_binary = any(
        isinstance(exhibit.get(key), (bytes, bytearray))
        for key in _BINARY_KEYS
    )
    is_text_ct = bool(ct) and (ct.startswith(_TEXT_CT_PREFIX) or ct == "application/json")
    is_binary_ct = bool(ct) and not is_text_ct
    is_binary_type = ex_type in _BINARY_TYPES or ex_type.startswith("image/")

    if has_binary or is_binary_ct or is_binary_type:
        return _unsupported_exhibit(
            exhibit_id,
            "Non-text/PDF/binary exhibit: binary redaction is unsupported; "
            "manual redaction required. The original is retained unchanged "
            "and no extracted text is offered as a redacted copy.",
        )

    try:
        entries, shape = _excerpt_info(exhibit)
    except ValueError as exc:
        return _unsupported_exhibit(
            exhibit_id, f"Malformed text excerpt ({exc}); manual redaction required."
        )
    if entries is None:
        return _unsupported_exhibit(
            exhibit_id,
            "No extractable text found in exhibit; manual redaction required.",
        )

    redacted_entries = []
    total = 0
    for entry in entries:
        redacted, count = redact_text(entry["text"], term_list)
        total += count
        redacted_entries.append({"page_no": entry["page_no"], "text": redacted})

    joined = "\n".join(e["text"] for e in redacted_entries)
    if _contains_term(joined, _compiled_terms(term_list)):
        return _unsupported_exhibit(
            exhibit_id,
            "Redaction verification failed: a term is still present in the "
            "redacted text; manual redaction required. Original retained unchanged.",
        )

    if shape == "dicts":
        redacted_pages = [
            {"page_no": e["page_no"] if e["page_no"] is not None else i + 1,
             "text": e["text"]}
            for i, e in enumerate(redacted_entries)
        ]
    elif shape == "strings":
        redacted_pages = [e["text"] for e in redacted_entries]
    else:  # single text field
        redacted_pages = None

    return {
        "exhibit_id": exhibit_id,
        "supported": True,
        "status": "ok",
        "requires_manual_redaction": False,
        "redaction_count": total,
        "redacted_text": joined,
        "redacted_pages": redacted_pages,
        "explanation": "Text redacted in a copy only; original exhibit unchanged.",
    }


# --------------------------------------------------------------------------
# export_bundle_text
# --------------------------------------------------------------------------

def _resolve_export(bundle):
    """Resolve (case_id, generated_at, bundle_sha256, entries, full_by_id).

    Accepts a ``build_bundle`` result, a bare manifest, a manifest plus
    full exhibits (``{"manifest":…, "exhibits":…, "case":…}``), or full
    exhibits with a case and no manifest (ranges/hashes then derived).
    Raises ``ValueError`` on cross-case exhibits, extra exhibits not in
    the manifest, or manifest ranges that disagree with the page counts.
    """
    if not isinstance(bundle, dict):
        raise TypeError("bundle must be a dict")

    manifest = bundle.get("manifest") if isinstance(bundle.get("manifest"), dict) else None
    if manifest is None and isinstance(bundle.get("exhibits"), (list, tuple)) and (
        "case_id" in bundle or "bundle_sha256" in bundle or "generated_at" in bundle
    ):
        manifest = bundle
    case = bundle.get("case") if isinstance(bundle.get("case"), dict) else {}

    full_sources = []
    if isinstance(bundle.get("exhibits"), (list, tuple)):
        full_sources.append(list(bundle["exhibits"]))
    if (
        manifest is not None
        and manifest is not bundle
        and isinstance(manifest.get("exhibits"), (list, tuple))
    ):
        full_sources.append(list(manifest["exhibits"]))
    if isinstance(bundle.get("case_exhibits"), (list, tuple)):
        full_sources.append(list(bundle["case_exhibits"]))
    if isinstance(case.get("exhibits"), (list, tuple)):
        full_sources.append(list(case["exhibits"]))

    # Authoritative case candidates, highest priority first.
    authoritative = None
    candidates = []
    if manifest is not None:
        candidates.append(_case_id_of(manifest) or _as_id(manifest.get("id")))
    candidates.append(_case_id_of(bundle))
    candidates.append(_case_id_from_case(case))
    if manifest is None:
        candidates.append(_as_id(bundle.get("id")))
    for candidate in candidates:
        if candidate:
            authoritative = candidate
            break
    for candidate in candidates:
        if candidate and authoritative is not None and candidate != authoritative:
            raise ValueError(
                f"case mismatch (unrelated case): bundle case {authoritative!r} "
                f"!= manifest/case case {candidate!r}"
            )

    def has_text(exhibit):
        try:
            entries, _shape = _excerpt_info(exhibit)
        except ValueError:
            return False
        return entries is not None

    # Collect full exhibits; check every stated case against the bundle case.
    full_by_id = {}
    stated_cases = set()
    if authoritative:
        stated_cases.add(authoritative)
    for source in full_sources:
        for exhibit in source:
            if not isinstance(exhibit, dict):
                raise TypeError("bundle exhibits must be dicts")
            exhibit_id = _exhibit_id(exhibit)
            exhibit_case = _exhibit_case_id(exhibit)
            if exhibit_case is not None:
                stated_cases.add(exhibit_case)
                if authoritative is not None and exhibit_case != authoritative:
                    raise ValueError(
                        f"exhibit {exhibit_id!r} belongs to unrelated case "
                        f"{exhibit_case!r} (bundle case {authoritative!r})"
                    )
            if exhibit_id is None:
                raise ValueError("bundle exhibit without an id")
            existing = full_by_id.get(exhibit_id)
            if existing is None or (not has_text(existing) and has_text(exhibit)):
                full_by_id[exhibit_id] = exhibit

    if len(stated_cases) > 1:
        raise ValueError(
            f"exhibits belong to unrelated cases {sorted(stated_cases)}: "
            "a bundle must contain a single case"
        )
    if authoritative is None:
        if not stated_cases:
            raise ValueError("bundle carries no case_id; cannot verify exhibits belong to one case")
        authoritative = next(iter(stated_cases))
    case_id = authoritative

    # Entries: manifest order/ranges when a manifest exists, else derived.
    raw_entries = None
    if manifest is not None:
        if not isinstance(manifest.get("exhibits"), (list, tuple)):
            raise ValueError("manifest missing exhibits list")
        raw_entries = list(manifest["exhibits"])
    else:
        if not full_sources or not full_sources[0]:
            raise ValueError("bundle has no manifest and no exhibits to export")
        raw_entries = full_sources[0]

    entries = []
    seen = set()
    start = 1
    for raw in raw_entries:
        if not isinstance(raw, dict):
            raise TypeError("manifest exhibits must be dicts")
        exhibit_id = _exhibit_id(raw)
        if exhibit_id is None:
            raise ValueError("manifest exhibit without an id")
        if exhibit_id in seen:
            raise ValueError(f"duplicate exhibit id {exhibit_id!r} in bundle")
        seen.add(exhibit_id)
        pages_raw = raw.get("pages", _MISSING)
        if pages_raw is _MISSING:
            raise ValueError(f"exhibit {exhibit_id!r}: missing 'pages'")
        pages = _pages_count(pages_raw, exhibit_id)
        end = start + pages - 1
        if manifest is not None and raw is not None:
            parsed = _entry_range(raw)
            if parsed is not None and parsed != (start, end):
                raise ValueError(
                    f"exhibit {exhibit_id!r}: manifest page_range "
                    f"{parsed[0]}-{parsed[1]} does not match computed "
                    f"{start}-{end} from page counts"
                )
        try:
            sha256 = _exhibit_sha(raw) or ""
        except TypeError:
            sha256 = ""
        entries.append({
            "id": exhibit_id,
            "title": _exhibit_title(raw, exhibit_id),
            "sha256": sha256,
            "pages": pages,
            "page_range": [start, end],
        })
        start = end + 1

    if manifest is not None:
        extra = [fid for fid in full_by_id if fid not in seen]
        if extra:
            raise ValueError(
                f"exhibit {extra[0]!r} is not in the bundle manifest/index; "
                "exporting it would make the index mismatch the output"
            )

    generated_at = ""
    bundle_sha = ""
    if manifest is not None:
        generated_at = _coerce_iso(manifest.get("generated_at")) if manifest.get("generated_at") else ""
        stored = manifest.get("bundle_sha256")
        bundle_sha = stored if isinstance(stored, str) and stored.strip() else ""
    if not generated_at:
        generated_at = (
            _coerce_iso(bundle.get("generated_at"))
            or _coerce_iso(case.get("generated_at"))
            or ""
        )
    if not bundle_sha:
        bundle_sha = _bundle_sha256(entries)

    return case_id, generated_at, bundle_sha, entries, full_by_id


def export_bundle_text(bundle):
    """Combined plain-text bundle: cover page, index, exhibit extracts.

    Exhibit extracts carry global bundle page markers (``--- page N ---``)
    mapped from each excerpt page. Raises ``ValueError`` when exhibits
    belong to different cases, an exhibit is not in the manifest/index,
    or an excerpt runs past the manifest page count. When the bundle
    carries no text excerpts, each exhibit section states that instead
    of inventing content.
    """
    case_id, generated_at, bundle_sha, entries, full_by_id = _resolve_export(bundle)

    lines = []
    lines.append("LABOUR SHIELD BUNDLE — DRAFT")
    lines.append("=" * 60)
    lines.append(f"Case: {case_id}")
    lines.append(f"Generated: {generated_at or 'not recorded'}")
    lines.append(f"Bundle SHA-256: {bundle_sha or 'not recorded'}")
    lines.append("Status: DRAFT — draft/unverified export.")
    lines.append(f"{DISCLAIMER}.")
    lines.append("")
    lines.append("INDEX")
    lines.append("-" * 60)
    if not entries:
        lines.append("(no exhibits)")
    for number, entry in enumerate(entries, start=1):
        start, end = entry["page_range"]
        sha_text = entry["sha256"] or "(not recorded)"
        lines.append(
            f"{number}. {entry['id']} — {entry['title']} — "
            f"pages {start}-{end} ({entry['pages']} pages) — sha256 {sha_text}"
        )
    lines.append("")
    lines.append("EXHIBITS")
    lines.append("-" * 60)

    for entry in entries:
        start, end = entry["page_range"]
        lines.append("")
        lines.append(f"=== Exhibit {entry['id']}: {entry['title']} (pages {start}-{end}) ===")
        full = full_by_id.get(entry["id"])
        excerpts = None
        if full is not None:
            excerpts, _shape = _excerpt_info(full)
        if not excerpts:
            sha_text = entry["sha256"] or "(not recorded)"
            lines.append(
                f"[No text excerpt available in this bundle export for "
                f"exhibit {entry['id']}; retained by sha256 {sha_text}.]"
            )
            continue
        _validate_excerpts(entry["id"], excerpts, entry["pages"])
        for idx, excerpt in enumerate(excerpts):
            if excerpt["page_no"] is not None:
                global_page = start + excerpt["page_no"] - 1
            else:
                global_page = start + idx
            lines.append(f"--- page {global_page} ---")
            lines.append(excerpt["text"])

    lines.append("")
    lines.append("END OF BUNDLE — DRAFT")
    return "\n".join(lines) + "\n"
