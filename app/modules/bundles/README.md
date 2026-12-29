# Bundle builder (Agent 14)

Pure functions (no I/O, no clock, no DB) in `bundles.py` implementing spec
§4 "Bundle builder" and §8 data-integrity checks (export index/page
counts, hash manifest, redaction re-extraction, wrong-case selection):
indexed exhibits, sequential pagination, a verifiable manifest, optional
**text-only** redacted copies, and a combined text export.

## API

```python
from app.modules.bundles import (
    build_bundle, verify_manifest, redact_text, redact_exhibit,
    export_bundle_text,
)

built = build_bundle(case, exhibits, now_iso="2026-12-15T10:00:00+02:00")
built["index_html"]   # escaped HTML index; ranges rendered "start-end"
built["manifest"]     # {"case_id", "generated_at", "exhibits", "bundle_sha256"}

verify_manifest(manifest, actual)   # -> {"ok": bool, "mismatches": [str]}
redact_text(text, terms)            # -> (redacted_text, count)
redact_exhibit(exhibit, terms)      # -> dict; unsupported flag for PDF/binary
export_bundle_text(bundle)          # -> combined .txt content (str)
```

### `build_bundle(case, exhibits, now_iso=None, *, generated_at=None)`

- Exhibit input: `{id, title, sha256, pages:int, text_excerpt_pages?,
  case_id?, order?}`. Fallback aliases `exhibit_id`/`name`/`hash` and the
  Agent-10 ingest form `pages: [{page_no, text}]` are also accepted
  (list length = page count, and doubles as the excerpt).
- Order: input order, unless an exhibit carries an int `order` — ordered
  exhibits sort first by it (stable). Page ranges start at 1 and are
  cumulative: exhibit ranges are `[1,3]`, `[4,4]`, `[5,8]`, … for page
  counts 3, 1, 4. The HTML index renders the same ranges as `1-3`, `4-4`.
- `generated_at` in the manifest is the caller-passed `now_iso`
  (fallback: `generated_at` kwarg, then `case["generated_at"]`, then `""`).
  This module never reads a clock.
- `bundle_sha256` = SHA-256 of canonical JSON of the manifest exhibits:
  `json.dumps(exhibits, sort_keys=True, separators=(",", ":"),
  ensure_ascii=False)` as UTF-8. Manifest exhibit entries are exactly
  `{id, title, sha256, pages, page_range:[start, end]}`.
- Raises `ValueError` for: missing case id, duplicate exhibit ids,
  missing/non-positive/non-int `pages`, missing `sha256`, an excerpt
  with more (or out-of-range/duplicated) pages than the exhibit, and an
  exhibit whose `case_id` belongs to another case ("unrelated case").
  All titles/ids/hashes are HTML-escaped in the index.
- Index and cover carry: **DRAFT — Index/manifest generated locally;
  CCMA acceptance not guaranteed.**

### `verify_manifest(manifest, actual)`

`actual` may be `{id: {"pages":…, "sha256":…}}` (tuple/bare-count/bare-hash
values also accepted), a list of exhibit dicts, or
`{"case_id":…, "exhibits":…}`. Returns `{"ok", "mismatches"}`; never
raises for a mismatch. Detects: tampered exhibit hash, tampered
`bundle_sha256`, wrong page count, non-sequential/wrong `page_range`,
missing exhibit, extra exhibit, duplicate ids, and case mismatch
(top-level or per-exhibit). A field absent from `actual` is not compared
(absence is not treated as a match for present-value checks — present
manifest ids missing from `actual` are reported as missing exhibits).

### `redact_text(text, terms) -> (text, count)`

Case-insensitive replacement of each term with `[REDACTED]`, longest
terms first, global. Whitespace inside a term matches any whitespace run,
so `"John Smith"` also redacts `"John\nSmith"` from extracted text.
Regex metacharacters in terms are literal. Empty/blank terms are ignored.

### `redact_exhibit(exhibit, terms)`

Text redaction only, on a copy (the original dict/bytes are never
mutated). Supported when the exhibit carries text (`text`,
`text_excerpt_pages`, ingest `pages:[{page_no,text}]`, …) with a text or
absent content type. **PDF/binary redaction is out of scope and fails
closed**: binary bytes, a non-text content type (e.g.
`application/pdf`), or a binary `type` returns
`{"supported": False, "status": "unsupported_manual_redaction",
"requires_manual_redaction": True, "redacted_text": None, …}` — no
extracted text is offered as a "redacted PDF". A supported result is
verified to contain no remaining term before being returned; on failure
it is likewise reported unsupported. Manual redaction remains the
caller's job for scanned/binary exhibits.

### `export_bundle_text(bundle) -> str`

Combined text file: DRAFT cover page (with the disclaimer above), the
index (ranges exactly as computed), then exhibit extracts headed
`=== Exhibit <id>: <title> (pages <s>-<e>) ===` with global page markers
`--- page N ---`. Accepts a `build_bundle` result, a bare manifest, a
manifest plus full exhibits (`{"manifest", "exhibits", "case"}` — texts
are merged by exhibit id), or full exhibits with a case. Raises
`ValueError` when exhibits belong to different/unrelated cases, when an
exhibit is present but not in the manifest/index, when manifest ranges
disagree with page counts, or when an excerpt exceeds the exhibit's
pages. Exhibits without excerpts are noted as retained by SHA-256 —
no content is invented.

## Limitations

- Text redaction only. It cannot see text hidden in PDF content streams,
  white-on-white layers, images/scans, or metadata; such exhibits are
  flagged for manual redaction. Terms split *inside* a word (hyphenation,
  zero-width characters, ligatures, per-page splits in a single string)
  are not matched — split the excerpt at page boundaries instead.
- `sha256` is treated as an opaque string (presence checked, format is
  the ingest/vault layer's job); a matching hash proves byte identity,
  not truth of content (spec §4).
- No PDF/HTML file writing, pagination of rendered pages, or CCMA
  portal submission: this module produces the index text/HTML and
  manifest data; the lead/integration layer owns actual file export.
- `page_range` is a `[start, end]` list in the manifest (rendered
  `start-end` in HTML/text). `verify_manifest` also parses legacy
  dict/string range forms when checking external manifests.

## Tests

```bash
.venv/bin/python -m pytest tests/bundles -q
```

Covers page-range arithmetic and index/manifest agreement, manifest
tamper detection (hash flip, page-count lie, bundle-hash flip, missing/
extra exhibits, case mismatch), redaction (case-insensitivity, count,
term-absent incl. bytes, whitespace-split term, regex-literal terms,
PDF/binary unsupported, original unchanged), cross-case rejection in
both `build_bundle` and `export_bundle_text`, and the DRAFT disclaimer.
