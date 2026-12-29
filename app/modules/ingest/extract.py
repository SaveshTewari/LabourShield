"""Document ingest: content-sniffed text extraction from bytes.

This module implements the ``extract`` contract in ``docs/CONTRACTS.md``
(extended with the fields the lead specified for this module):

    extract(data: bytes, content_type: str) -> {
        "pages": [{"page_no": int, "text": str, "chars": int,
                   "locator": str}],
        "warnings": [str],
        "detected_type": str,      # MIME-style label of the *detected* type
        "sha256": str,             # hex digest of the original bytes
        "size_bytes": int,         # len(original bytes)
        "is_scan_suspected": bool, # PDF pages with <50 chars of text
        "truncated": bool,         # a size/page/char limit cut extraction
    }

``sha256``/``size_bytes``/``detected_type`` line up with the evidence-table
columns owned by ``app/core/store.py`` (sha256, size_bytes, content_type):
the lead/vault layers store the original bytes separately; this module only
hashes and extracts, it performs no storage and no file I/O except inside
the opt-in :func:`ocr_pdf_page` helper.

Security/design rules honoured here (spec sections 4, 7, 8):

* The *content* is validated by magic bytes.  The caller-supplied
  ``content_type`` is advisory: a mismatch produces a warning and the
  detected content wins.  Filenames are never accepted (API takes bytes
  only), so path traversal via filenames is impossible here.
* Nothing is ever executed.  Executables (PE/MZ, ELF, Mach-O, shebang
  scripts), markup/script types (HTML, SVG, XML, JavaScript, shell),
  unsupported archives/images and generic ZIP containers are rejected
  with a warning and empty ``pages``.
* Bounded work: input <= 10 MiB, <= 500 pages/segments, <= 2,000,000
  extracted characters, and DOCX ZIP members are size-checked from
  central-directory metadata *before* anything is decompressed.
  Exceeding a limit sets ``truncated`` and warns; parsers never raise
  out of :func:`extract` for malformed content.
* Extracted text is DATA.  Nothing is stripped silently or escaped here
  (the UI escapes); the only removal is NUL bytes, which are dropped
  with a warning.  Prompt-injection-looking text in a document is
  returned verbatim as data, never acted on.
* Scanned/image PDFs: a PDF page yielding <50 characters flags
  ``is_scan_suspected``.  Absence of extracted text is NOT treated as
  absence of a clause anywhere in this module.
* OCR is OFF by default.  ``extract`` never calls OCR.  The opt-in
  :func:`ocr_pdf_page` helper uses ``subprocess`` list-args only
  (``shell=False``) and returns *unverified* text a human must confirm.
"""

from __future__ import annotations

import csv
import hashlib
import io
import re
import shutil
import subprocess
import tempfile
import zipfile
from pathlib import Path

__all__ = [
    "extract",
    "ocr_pdf_page",
    "MAX_INPUT_BYTES",
    "MAX_PAGES",
    "MAX_EXTRACTED_CHARS",
    "MAX_DOCX_UNCOMPRESSED_BYTES",
    "MAX_DOCX_ENTRIES",
    "SCAN_PAGE_CHAR_THRESHOLD",
]

MAX_INPUT_BYTES = 10 * 1024 * 1024
MAX_PAGES = 500
MAX_EXTRACTED_CHARS = 2_000_000
MAX_DOCX_UNCOMPRESSED_BYTES = 20 * 1024 * 1024
MAX_DOCX_ENTRIES = 1_000
SCAN_PAGE_CHAR_THRESHOLD = 50

# Detected-type labels.
_PDF = "application/pdf"
_DOCX = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
_TEXT = "text/plain"
_CSV = "text/csv"
_UNKNOWN = "unknown"
_REJECTED = "rejected"

_SCAN_WARNING = (
    "scanned/image PDF: transcription required, "
    "absence of text is NOT absence of clause"
)

# Declared types that are active/scriptable or markup.  They are rejected
# when the content does not validate as a supported type by magic bytes
# (a genuine PDF/DOCX mis-labelled as one of these is still extracted --
# content wins -- with a mismatch warning).
_ACTIVE_DECLARED = frozenset({
    "text/html",
    "application/xhtml+xml",
    "image/svg+xml",
    "text/javascript",
    "application/javascript",
    "application/x-javascript",
    "text/ecmascript",
    "text/x-shellscript",
    "application/x-sh",
    "application/x-shellscript",
    "text/x-python",
    "application/x-python",
    "application/x-executable",
    "application/x-msdownload",
    "application/x-msi",
    "application/xml",
    "text/xml",
})

_DECLARED_ALIASES = {
    "application/pdf": _PDF,
    "application/x-pdf": _PDF,
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document": _DOCX,
    "text/plain": _TEXT,
    "text/csv": _CSV,
    "application/csv": _CSV,
    "text/comma-separated-values": _CSV,
    "text/x-csv": _CSV,
    "application/vnd.ms-excel": _CSV,
}

_GENERIC_DECLARED = frozenset({
    "",
    "application/octet-stream",
    "binary/octet-stream",
    "application/octetstream",
})

# Cap the csv module's per-field safety limit at our own input bound so a
# single very large field in a <=10 MiB upload cannot raise _csv.Error.
try:
    if csv.field_size_limit() < MAX_INPUT_BYTES:
        csv.field_size_limit(MAX_INPUT_BYTES)
except (OverflowError, ValueError):  # pragma: no cover - platform dependent
    csv.field_size_limit(2**31 - 1)


# --------------------------------------------------------------------------
# Small helpers
# --------------------------------------------------------------------------

def _result(pages, warnings, detected_type, sha256, size_bytes,
            is_scan_suspected=False, truncated=False):
    return {
        "pages": pages,
        "warnings": warnings,
        "detected_type": detected_type,
        "sha256": sha256,
        "size_bytes": size_bytes,
        "is_scan_suspected": bool(is_scan_suspected),
        "truncated": bool(truncated),
    }


def _normalise_declared(content_type) -> str:
    if not isinstance(content_type, str):
        return ""
    return content_type.split(";", 1)[0].strip().lower()


def _canonical_declared(declared: str):
    """Map a declared MIME type to one of our labels, or None if not ours."""
    return _DECLARED_ALIASES.get(declared)


def _mismatch_warning(warnings, declared, detected_label):
    canonical = _canonical_declared(declared)
    if canonical is not None and canonical != detected_label:
        warnings.append(
            f"declared content_type '{declared}' does not match detected "
            f"content '{detected_label}'; detected content used"
        )
    elif declared in _ACTIVE_DECLARED:
        warnings.append(
            f"declared content_type '{declared}' does not match detected "
            f"content '{detected_label}'; detected content used"
        )


class _PageBuilder:
    """Accumulates page dicts under the global character budget.

    NUL bytes are removed (with a single warning); every other character
    is preserved verbatim.  Truncation slices the page that crosses the
    budget and stops further accumulation.
    """

    def __init__(self):
        self.pages = []
        self.total_chars = 0
        self.truncated = False
        self._nul_warned = False

    def add(self, text, locator, warnings) -> bool:
        """Append one page segment. Returns False when truncated/stopped."""
        if self.truncated:
            return False
        if text is None:
            text = ""
        if "\x00" in text:
            text = text.replace("\x00", "")
            if not self._nul_warned:
                warnings.append(
                    "removed NUL byte(s) from extracted text; "
                    "all other characters preserved unchanged"
                )
                self._nul_warned = True
        remaining = MAX_EXTRACTED_CHARS - self.total_chars
        if len(text) > remaining:
            text = text[: max(remaining, 0)]
            self.truncated = True
            warnings.append(
                f"extracted text exceeds the {MAX_EXTRACTED_CHARS} "
                f"character limit; output truncated"
            )
            if text:
                self._append(text, locator)
            return False
        self._append(text, locator)
        return True

    def _append(self, text, locator):
        self.pages.append({
            "page_no": len(self.pages) + 1,
            "text": text,
            "chars": len(text),
            "locator": locator,
        })
        self.total_chars += len(text)


def _strip_nuls(text, warnings):
    if "\x00" in text:
        warnings.append(
            "removed NUL byte(s) from extracted text; "
            "all other characters preserved unchanged"
        )
        return text.replace("\x00", "")
    return text


def _display_list(items, cap=20):
    shown = ", ".join(str(i) for i in items[:cap])
    extra = len(items) - cap
    if extra > 0:
        shown += f", and {extra} more"
    return shown


# --------------------------------------------------------------------------
# Content sniffing (magic bytes)
# --------------------------------------------------------------------------

def _executable_or_archive_reason(data: bytes):
    if data.startswith(b"MZ"):
        return "rejected executable (DOS/PE 'MZ' magic); executables are never run"
    if data.startswith(b"\x7fELF"):
        return "rejected executable (ELF magic); executables are never run"
    if data.startswith((
        b"\xfe\xed\xfa\xce", b"\xce\xfa\xed\xfe",
        b"\xfe\xed\xfa\xcf", b"\xcf\xfa\xed\xfe",
        b"\xca\xfe\xba\xbe", b"\xbe\xba\xfe\xca",
    )):
        return "rejected executable (Mach-O/Java class magic); never run"
    if data.startswith(b"#!"):
        return "rejected script (shebang '#!'); scripts are never run"
    if data.startswith(b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"):
        return (
            "rejected legacy OLE binary document (e.g. .doc/.xls/.msi); "
            "macro-capable binary formats are not extracted"
        )
    if data.startswith(b"\x1f\x8b"):
        return "rejected gzip archive; archives are not extracted"
    if data.startswith(b"BZh"):
        return "rejected bzip2 archive; archives are not extracted"
    if data.startswith(b"\xfd7zXZ\x00"):
        return "rejected xz archive; archives are not extracted"
    if data.startswith(b"7z\xbc\xaf\x27\x1c"):
        return "rejected 7z archive; archives are not extracted"
    if data.startswith(b"Rar!"):
        return "rejected RAR archive; archives are not extracted"
    return None


def _image_reason(data: bytes):
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "PNG"
    if data.startswith(b"\xff\xd8\xff"):
        return "JPEG"
    if data.startswith((b"GIF87a", b"GIF89a")):
        return "GIF"
    if data.startswith(b"RIFF") and data[8:12] == b"WEBP":
        return "WebP"
    if data.startswith((b"II*\x00", b"MM\x00*")):
        return "TIFF"
    if data.startswith(b"\x00\x00\x01\x00"):
        return "ICO"
    return None


def _markup_reason(data: bytes):
    stripped = data[:2048].lstrip(b"\xef\xbb\xbf").lstrip()
    low = stripped.lower()
    for prefix, label in (
        (b"<!doctype html", "HTML"),
        (b"<html", "HTML"),
        (b"<head", "HTML"),
        (b"<body", "HTML"),
        (b"<script", "script/HTML"),
        (b"<svg", "SVG (scriptable markup)"),
        (b"<?xml", "XML markup"),
    ):
        if low.startswith(prefix):
            return label
    if b"<svg" in low and low.startswith(b"<"):
        return "SVG (scriptable markup)"
    return None


def _sniff(data: bytes):
    """Return (kind, reason). kind in {'pdf', 'zip', 'rejected', 'unknown'}."""
    if data.startswith(b"%PDF-"):
        return "pdf", None
    if data.startswith((b"PK\x03\x04", b"PK\x05\x06", b"PK\x07\x08")):
        return "zip", None
    reason = _executable_or_archive_reason(data)
    if reason:
        return "rejected", reason
    image = _image_reason(data)
    if image:
        return "rejected", (
            f"rejected {image} image input; images are not extracted as "
            f"text here -- manual transcription (or opt-in OCR of a PDF "
            f"page) is required"
        )
    markup = _markup_reason(data)
    if markup:
        return "rejected", (
            f"rejected {markup} input; active/markup types are not "
            f"extracted or executed"
        )
    return "unknown", None


def _prefix_detected_type(data: bytes):
    """Cheap label for oversize inputs we refuse to parse at all."""
    if data.startswith(b"%PDF-"):
        return _PDF
    if _executable_or_archive_reason(data) or _image_reason(data):
        return _REJECTED
    return _UNKNOWN


# --------------------------------------------------------------------------
# DOCX ZIP inspection (before any decompression)
# --------------------------------------------------------------------------

def _inspect_zip(data: bytes, warnings):
    """Inspect a ZIP container's central directory only.

    Returns (status, reason, truncated) where status is 'docx' or
    'rejected'.  No member is decompressed here: sizes come from the
    ``ZipInfo.file_size`` metadata written in the central directory, so
    a decompression bomb is refused before python-docx reads anything.
    """
    try:
        zf = zipfile.ZipFile(io.BytesIO(data))
    except Exception as exc:
        return "rejected", f"corrupt or unreadable ZIP container: {exc}", False

    with zf:
        infos = zf.infolist()
        if len(infos) > MAX_DOCX_ENTRIES:
            return (
                "rejected",
                f"ZIP container has {len(infos)} entries, exceeding the "
                f"{MAX_DOCX_ENTRIES} entry limit; refusing to unpack",
                True,
            )
        total_uncompressed = sum(info.file_size for info in infos)
        if total_uncompressed > MAX_DOCX_UNCOMPRESSED_BYTES:
            return (
                "rejected",
                f"DOCX/ZIP uncompressed size {total_uncompressed} bytes "
                f"exceeds the {MAX_DOCX_UNCOMPRESSED_BYTES} byte limit "
                f"(decompression-bomb guard); refusing to decompress",
                True,
            )
        names = [info.filename for info in infos]
        for name in names:
            parts = re.split(r"[\\/]", name)
            if name.startswith(("/", "\\")) or ".." in parts:
                return (
                    "rejected",
                    f"ZIP entry path {name!r} is absolute or contains "
                    f"'..'; refusing (path-traversal guard)",
                    False,
                )
        if any(info.flag_bits & 0x1 for info in infos):
            return "rejected", "encrypted ZIP/DOCX entries are not supported", False

        lowered = [n.lower() for n in names]
        if any(
            "vbaproject" in n or "/embeddings/" in f"/{n}" or n.startswith("embeddings/")
            for n in lowered
        ):
            return (
                "rejected",
                "macro-enabled/embedded-object DOCX rejected: active "
                "content (VBA project or embedded OLE objects) is never "
                "extracted or run",
                False,
            )
        if "word/document.xml" not in names or "[Content_Types].xml" not in names:
            return (
                "rejected",
                "unsupported ZIP-based format: only DOCX (word/document.xml "
                "with [Content_Types].xml) is extracted; other ZIP, "
                "spreadsheet (XLSX) and presentation (PPTX) containers "
                "are rejected",
                False,
            )

        # External relationships are never followed by the text extractor.
        # Reading .rels members here is bounded by the total-size guard
        # above; we only look for the external-target marker to warn.
        for info in infos:
            if info.filename.lower().endswith(".rels") and info.file_size <= 1024 * 1024:
                try:
                    rels = zf.read(info.filename).decode("utf-8", "replace")
                except Exception:
                    continue
                if 'TargetMode="External"' in rels:
                    warnings.append(
                        "DOCX contains external relationship(s); "
                        "external targets are ignored and never fetched"
                    )
                    break
    return "docx", None, False


# --------------------------------------------------------------------------
# Per-format extraction
# --------------------------------------------------------------------------

def _extract_pdf(data, declared, warnings, sha256, size_bytes):
    markers = [
        m.decode("ascii")
        for m in (b"/JavaScript", b"/OpenAction", b"/EmbeddedFile", b"/Launch")
        if m in data
    ]
    if markers:
        warnings.append(
            f"PDF contains active-content marker(s) {', '.join(markers)}; "
            f"markers are ignored -- this extractor reads text only and "
            f"executes nothing (presence in compressed object streams "
            f"cannot be ruled out by this byte scan)"
        )

    try:
        from pypdf import PdfReader
    except Exception as exc:  # pragma: no cover - dependency present in venv
        warnings.append(f"PDF text extraction unavailable (pypdf import failed: {exc})")
        return _result([], warnings, _PDF, sha256, size_bytes)

    try:
        reader = PdfReader(io.BytesIO(data))
    except Exception as exc:
        warnings.append(f"corrupt or unreadable PDF: {exc}")
        return _result([], warnings, _PDF, sha256, size_bytes)

    if getattr(reader, "is_encrypted", False):
        warnings.append(
            "encrypted PDF cannot be text-extracted; decrypt it with a "
            "trusted tool outside this module or transcribe it manually "
            "-- extracted absence must not be read as an absent clause"
        )
        return _result([], warnings, _PDF, sha256, size_bytes)

    try:
        total_pages = len(reader.pages)
    except Exception as exc:
        warnings.append(f"corrupt or unreadable PDF: {exc}")
        return _result([], warnings, _PDF, sha256, size_bytes)

    builder = _PageBuilder()
    truncated = False
    if total_pages == 0:
        warnings.append("PDF contains no pages")
        return _result([], warnings, _PDF, sha256, size_bytes)
    if total_pages > MAX_PAGES:
        warnings.append(
            f"PDF has {total_pages} pages, exceeding the {MAX_PAGES} "
            f"page limit; truncated to the first {MAX_PAGES} pages"
        )
        truncated = True

    scan_pages = []
    pages_to_read = min(total_pages, MAX_PAGES)
    for index in range(pages_to_read):
        page_no = index + 1
        # Locator uses the physical PDF page number; builder assigns its
        # own sequential page_no, which coincides while untruncated.
        try:
            text = reader.pages[index].extract_text() or ""
        except Exception as exc:
            warnings.append(
                f"PDF page {page_no} text extraction failed ({exc}); "
                f"page kept as empty text"
            )
            text = ""
        if not isinstance(text, str):
            text = str(text)
        if len(text.replace("\x00", "").strip()) < SCAN_PAGE_CHAR_THRESHOLD:
            scan_pages.append(page_no)
        # Patch the builder's sequential number to the physical page:
        # builder appends in order starting at 1, so stop-and-slice
        # truncation could desync them; instead add then fix page_no.
        before = len(builder.pages)
        builder.add(text, f"p.{page_no}", warnings)
        if len(builder.pages) > before:
            builder.pages[-1]["page_no"] = page_no
        if builder.truncated:
            truncated = True
            break

    is_scan = bool(scan_pages)
    if is_scan:
        warnings.append(_SCAN_WARNING)
        warnings.append(
            f"PDF page(s) with fewer than {SCAN_PAGE_CHAR_THRESHOLD} "
            f"characters of extracted text: {_display_list(scan_pages)}; "
            f"those pages need transcription -- sparse signature/cover "
            f"pages can also trigger this warning"
        )
    return _result(builder.pages, warnings, _PDF, sha256, size_bytes,
                   is_scan_suspected=is_scan, truncated=truncated or builder.truncated)


def _extract_docx(data, warnings, sha256, size_bytes):
    try:
        from docx import Document
    except Exception as exc:  # pragma: no cover - dependency present in venv
        warnings.append(f"DOCX extraction unavailable (python-docx import failed: {exc})")
        return _result([], warnings, _DOCX, sha256, size_bytes)

    try:
        document = Document(io.BytesIO(data))
    except Exception as exc:
        warnings.append(f"corrupt or unreadable DOCX: {exc}")
        return _result([], warnings, _DOCX, sha256, size_bytes)

    # DOCX has no fixed pagination in python-docx, so each paragraph /
    # table row is one segment: page_no is the sequential segment number
    # and locator carries the paragraph index (para.<n>, 1-based in
    # document order) or the table position (table.<t>.row.<r>).
    # NOTE: python-docx exposes paragraphs and tables as separate lists,
    # so the original interleaving of tables between paragraphs is not
    # preserved (paragraphs first, then tables).  Headers/footers,
    # footnotes/endnotes, comments, text boxes and nested tables are
    # not extracted -- see README limitations.
    segments = []
    for para_index, paragraph in enumerate(document.paragraphs, start=1):
        text = paragraph.text or ""
        if text.strip() == "":
            continue  # index preserved for later paragraphs via locator
        segments.append((text, f"para.{para_index}"))
    for table_index, table in enumerate(document.tables, start=1):
        for row_index, row in enumerate(table.rows, start=1):
            cells = [(cell.text or "") for cell in row.cells]
            text = " | ".join(cells)
            if text.strip() == "":
                continue
            segments.append((text, f"table.{table_index}.row.{row_index}"))

    builder = _PageBuilder()
    truncated = False
    if len(segments) > MAX_PAGES:
        warnings.append(
            f"DOCX has {len(segments)} paragraph/table segments, exceeding "
            f"the {MAX_PAGES} page limit; truncated to the first {MAX_PAGES}"
        )
        truncated = True
        segments = segments[:MAX_PAGES]
    if not segments:
        warnings.append("DOCX contains no extractable paragraph or table text")
    for text, locator in segments:
        if not builder.add(text, locator, warnings):
            truncated = True
            break
    return _result(builder.pages, warnings, _DOCX, sha256, size_bytes,
                   truncated=truncated or builder.truncated)


def _extract_text(text, warnings, sha256, size_bytes):
    builder = _PageBuilder()
    builder.add(text, "p.1", warnings)
    return _result(builder.pages, warnings, _TEXT, sha256, size_bytes,
                   truncated=builder.truncated)


_FORMULA_PREFIXES = ("=", "+", "-", "@")


def _csv_formula_risk_rows(rows):
    risky = []
    for row_number, row in enumerate(rows, start=1):
        for field in row:
            if field.lstrip(" \t").startswith(_FORMULA_PREFIXES):
                risky.append(row_number)
                break
    return risky


def _looks_like_csv(text) -> bool:
    """Heuristic for unlabelled text: >=2 comma-bearing rows of >=2 fields."""
    try:
        rows = list(csv.reader(io.StringIO(text, newline="")))
    except Exception:
        return False
    hits = 0
    for row in rows:
        if len(row) >= 2:
            hits += 1
        if hits >= 2:
            return True
    return False


def _extract_csv(text, warnings, sha256, size_bytes):
    try:
        rows = list(csv.reader(io.StringIO(text, newline="")))
    except Exception as exc:
        warnings.append(
            f"CSV parsing failed ({exc}); falling back to raw text lines as data"
        )
        builder = _PageBuilder()
        builder.add(text, "p.1", warnings)
        return _result(builder.pages, warnings, _CSV, sha256, size_bytes,
                       truncated=builder.truncated)

    risky_rows = _csv_formula_risk_rows(rows)
    if risky_rows:
        warnings.append(
            "CSV formula-injection risk: field(s) starting with =, +, - "
            f"or @ found in row(s) {_display_list(risky_rows)}; exporters "
            f"must prefix such fields (e.g. with a single quote) or "
            f"otherwise escape them before any spreadsheet export; "
            f"extracted text is unchanged DATA"
        )

    buffer = io.StringIO(newline="")
    writer = csv.writer(buffer, lineterminator="\n")
    writer.writerows(rows)
    rendered = buffer.getvalue()
    if rendered.strip() == "":
        warnings.append("CSV contains no rows of data")

    builder = _PageBuilder()
    builder.add(rendered, "p.1", warnings)
    return _result(builder.pages, warnings, _CSV, sha256, size_bytes,
                   truncated=builder.truncated)


def _decode_text(data, declared, warnings):
    """Decode UTF-8 (BOM-aware). Returns text or None when rejected.

    Undecodable bytes in a *declared text* upload are replaced with
    U+FFFD plus a warning; undecodable bytes in an unlabelled/generic
    upload are treated as unknown binary and rejected by the caller.
    """
    if data.startswith(b"\xef\xbb\xbf"):
        warnings.append("UTF-8 byte-order mark present and removed")
        encoding = "utf-8-sig"
    else:
        encoding = "utf-8"
    try:
        return data.decode(encoding)
    except UnicodeDecodeError:
        canonical = _canonical_declared(declared)
        if canonical in (_TEXT, _CSV) or declared.startswith("text/"):
            warnings.append(
                "input is not valid UTF-8; undecodable bytes replaced "
                "with U+FFFD (declared text assumed)"
            )
            return data.decode(encoding, errors="replace")
        return None


# --------------------------------------------------------------------------
# Public API
# --------------------------------------------------------------------------

def extract(data: bytes, content_type: str = "") -> dict:
    """Extract text/data from document bytes. Never raises for bad content.

    ``data`` is the raw document bytes (no filename is accepted, so
    traversal via filenames cannot occur).  ``content_type`` is the
    caller-declared MIME type; detection is by content magic bytes and
    a mismatch is warned and overridden by the detected content.
    See the module docstring for the return schema and limits.
    """
    warnings = []

    if isinstance(data, (bytearray, memoryview)):
        data = bytes(data)
    if not isinstance(data, bytes):
        warnings.append(
            f"input must be bytes, got {type(data).__name__}; rejected "
            f"without extraction"
        )
        return _result([], warnings, _REJECTED,
                       hashlib.sha256(b"").hexdigest(), 0)

    declared = _normalise_declared(content_type)
    size_bytes = len(data)
    sha256 = hashlib.sha256(data).hexdigest()

    if size_bytes == 0:
        warnings.append("empty input: no document content to extract")
        return _result([], warnings, _UNKNOWN, sha256, size_bytes)

    if size_bytes > MAX_INPUT_BYTES:
        warnings.append(
            f"input size {size_bytes} bytes exceeds the "
            f"{MAX_INPUT_BYTES} byte limit; rejected without parsing"
        )
        return _result([], warnings, _prefix_detected_type(data),
                       sha256, size_bytes, truncated=True)

    kind, reason = _sniff(data)

    if kind == "rejected":
        warnings.append(reason)
        return _result([], warnings, _REJECTED, sha256, size_bytes)

    if kind == "pdf":
        _mismatch_warning(warnings, declared, _PDF)
        return _extract_pdf(data, declared, warnings, sha256, size_bytes)

    if kind == "zip":
        status, zip_reason, zip_truncated = _inspect_zip(data, warnings)
        if status != "docx":
            warnings.append(zip_reason)
            return _result([], warnings, _REJECTED, sha256, size_bytes,
                           truncated=zip_truncated)
        _mismatch_warning(warnings, declared, _DOCX)
        return _extract_docx(data, warnings, sha256, size_bytes)

    # No recognised magic: text (or CSV) by decoding, subject to the
    # declared active-type policy above.
    if declared in _ACTIVE_DECLARED:
        warnings.append(
            f"declared active/unsupported content type '{declared}' "
            f"rejected; script and markup types are never extracted "
            f"or executed"
        )
        return _result([], warnings, _REJECTED, sha256, size_bytes)

    text = _decode_text(data, declared, warnings)
    if text is None:
        warnings.append(
            "unlabelled binary content (not valid UTF-8 text and no "
            "supported magic bytes); rejected as unknown binary"
        )
        return _result([], warnings, _UNKNOWN, sha256, size_bytes)
    text = _strip_nuls(text, warnings)

    canonical = _canonical_declared(declared)
    if canonical == _CSV:
        detected = _CSV
    elif canonical == _TEXT:
        detected = _TEXT
    else:
        if canonical is not None:
            _mismatch_warning(warnings, declared, _TEXT)
        detected = _CSV if _looks_like_csv(text) else _TEXT

    if detected == _CSV:
        return _extract_csv(text, warnings, sha256, size_bytes)
    return _extract_text(text, warnings, sha256, size_bytes)


def _ocr_result(page_no, locator, text, warnings, available):
    return {
        "page_no": page_no,
        "locator": locator,
        "text": text,
        "chars": len(text),
        "warnings": warnings,
        "available": bool(available),
    }


def ocr_pdf_page(pdf_data: bytes, page_no: int, timeout_s: float = 30.0) -> dict:
    """Opt-in OCR of a single PDF page. NOT called by :func:`extract`.

    Uses list-arg subprocess invocation only (``shell=False``) with
    fixed argument values -- no caller-controlled string is ever
    interpolated into a command:

    1. ``pdftoppm -png -r 200 -f <n> -l <n> -singlefile -q - <tmp/page>``
       with the PDF bytes fed on stdin (the PDF itself is never written
       to disk; only the rendered page PNG exists, inside a
       ``TemporaryDirectory`` that is deleted on exit).
    2. ``tesseract <tmp/page.png> stdout -l eng --psm 6``

    Returns ``{page_no, locator, text, chars, warnings, available}``.
    ``available`` is False (with an explanatory warning) when the tools
    are missing, the page is out of range, or a subprocess fails/times
    out.  OCR output is unverified data: a human must confirm any fact
    taken from it, and no date/deadline may be derived from unconfirmed
    OCR (spec section 5).  If poppler/tesseract are unavailable, fall
    back to manual transcription of the page with user confirmation
    (spec sections 4 and 7); absence of OCR text is not absence of a
    clause.
    """
    warnings = []
    locator = f"p.{page_no}" if isinstance(page_no, int) and not isinstance(page_no, bool) else "p.?"

    if isinstance(pdf_data, (bytearray, memoryview)):
        pdf_data = bytes(pdf_data)
    if not isinstance(pdf_data, bytes) or not pdf_data.startswith(b"%PDF-"):
        warnings.append("OCR input must be PDF bytes (magic '%PDF-'); manual transcription required")
        return _ocr_result(page_no if isinstance(page_no, int) else 0, locator, "", warnings, False)
    if isinstance(page_no, bool) or not isinstance(page_no, int) or page_no < 1:
        warnings.append(f"invalid OCR page number {page_no!r}; page numbers are positive integers")
        return _ocr_result(0, locator, "", warnings, False)
    if len(pdf_data) > MAX_INPUT_BYTES:
        warnings.append(f"OCR input exceeds the {MAX_INPUT_BYTES} byte limit; manual transcription required")
        return _ocr_result(page_no, locator, "", warnings, False)
    try:
        timeout_value = float(timeout_s)
    except (TypeError, ValueError):
        warnings.append("invalid OCR timeout; manual transcription required")
        return _ocr_result(page_no, locator, "", warnings, False)
    if isinstance(timeout_s, bool) or not (0 < timeout_value <= 120):
        warnings.append("OCR timeout must be in (0, 120] seconds; manual transcription required")
        return _ocr_result(page_no, locator, "", warnings, False)

    pdftoppm = shutil.which("pdftoppm")
    tesseract = shutil.which("tesseract")
    if not pdftoppm or not tesseract:
        missing = [n for n, p in (("pdftoppm", pdftoppm), ("tesseract", tesseract)) if not p]
        warnings.append(
            f"OCR unavailable (missing: {', '.join(missing)}); "
            f"transcribe page {page_no} manually with user confirmation"
        )
        return _ocr_result(page_no, locator, "", warnings, False)

    # Range-check against pypdf before invoking any subprocess.
    try:
        from pypdf import PdfReader
        reader = PdfReader(io.BytesIO(pdf_data))
        if getattr(reader, "is_encrypted", False):
            warnings.append("encrypted PDF cannot be OCR'd here; decrypt with a trusted tool or transcribe manually")
            return _ocr_result(page_no, locator, "", warnings, False)
        total_pages = len(reader.pages)
    except Exception as exc:
        warnings.append(f"OCR input is a corrupt/unreadable PDF ({exc}); manual transcription required")
        return _ocr_result(page_no, locator, "", warnings, False)
    if page_no > total_pages:
        warnings.append(f"OCR page {page_no} out of range: PDF has {total_pages} page(s)")
        return _ocr_result(page_no, locator, "", warnings, False)

    try:
        with tempfile.TemporaryDirectory(prefix="labourshield-ocr-") as tmp:
            prefix = str(Path(tmp) / "page")
            render = subprocess.run(
                [pdftoppm, "-png", "-r", "200",
                 "-f", str(page_no), "-l", str(page_no),
                 "-singlefile", "-q", "-", prefix],
                input=pdf_data, capture_output=True,
                timeout=timeout_value, shell=False,
            )
            png_path = prefix + ".png"
            if render.returncode != 0 or not Path(png_path).is_file():
                warnings.append(
                    "pdftoppm failed to render the page (exit "
                    f"{render.returncode}); manual transcription required"
                )
                return _ocr_result(page_no, locator, "", warnings, False)
            ocr = subprocess.run(
                [tesseract, png_path, "stdout", "-l", "eng", "--psm", "6"],
                capture_output=True, timeout=timeout_value, shell=False,
            )
            if ocr.returncode != 0:
                warnings.append(
                    f"tesseract failed (exit {ocr.returncode}); "
                    f"manual transcription required"
                )
                return _ocr_result(page_no, locator, "", warnings, False)
    except subprocess.TimeoutExpired:
        warnings.append("OCR timed out; manual transcription required for this page")
        return _ocr_result(page_no, locator, "", warnings, False)
    except OSError as exc:
        warnings.append(f"OCR subprocess could not be started ({exc}); manual transcription required")
        return _ocr_result(page_no, locator, "", warnings, False)

    text = ocr.stdout.decode("utf-8", errors="replace")
    if "�" in text:
        warnings.append("OCR output contained undecodable bytes, replaced with U+FFFD")
    text = _strip_nuls(text, warnings)
    if len(text) > MAX_EXTRACTED_CHARS:
        warnings.append(f"OCR text exceeds the {MAX_EXTRACTED_CHARS} character limit; truncated")
        text = text[:MAX_EXTRACTED_CHARS]
    warnings.append(
        "OCR text is unverified machine output; confirm any fact taken "
        "from it against the page image before relying on it"
    )
    return _ocr_result(page_no, locator, text, warnings, True)
