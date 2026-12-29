"""Minimal stdlib text-PDF writer (lead-owned integration scope).

Deliberately tiny: fixed-layout Type 1 Helvetica text pages with explicit
WinAnsiEncoding, AFM-measured word-boundary wrapping, headers/footers, and
zero external dependencies on a 4GB machine. Input is plain text; caller
escapes for HTML elsewhere. Output is a valid single/multi-page PDF.

Characters natively representable in Windows-1252 / PDF WinAnsiEncoding
(ASCII, South African Latin-1/Afrikaans/Sesotho/Setswana/Sepedi diacritics,
em/en dashes, typographic quotes, bullets, ellipsis, section sign) render
directly as WinAnsi glyphs. Unsupported characters are identified by explicit
Unicode codepoint markers such as ``[U+XXXX]``. Literal marker-shaped text
can look identical, so the representation is not unambiguously reversible.
"""
from __future__ import annotations

import html as _html
import re
import unicodedata

MAX_LINES_PER_PAGE = 48
MAX_PAGES = 200

_PAGE_WIDTH = 595.0
_PAGE_HEIGHT = 842.0
_MARGIN_X = 50.0
_MAX_TEXT_WIDTH = _PAGE_WIDTH - 2.0 * _MARGIN_X - 5.0  # 490 pt safe printable width
_BODY_SIZE = 10.5
_BODY_LEADING = 14.0
_BODY_TOP_Y = 784.0
_HEADER_SIZE = 8.5
_HEADER_Y = 812.0
_HEADER_RULE_Y = 803.0
_FOOTER_SIZE = 8.5
_FOOTER_Y = 34.0
_FOOTER_RULE_Y = 47.0
_MAX_INDENT_PT = 120.0

# Adobe Helvetica / URW NimbusSans-Regular AFM character widths (1/1000 em)
# indexed by WinAnsi byte offset (byte - 32) for bytes 32..255.
_HELVETICA_WINANSI_WIDTHS: tuple[int, ...] = (
     278,  278,  355,  556,  556,  889,  667,  191,  333,  333,  389,  584,  278,  333,  278,  278,
     556,  556,  556,  556,  556,  556,  556,  556,  556,  556,  278,  278,  584,  584,  584,  556,
    1015,  667,  667,  722,  722,  667,  611,  778,  722,  278,  500,  667,  556,  833,  722,  778,
     667,  778,  722,  667,  611,  722,  667,  944,  667,  667,  611,  278,  278,  278,  469,  556,
     333,  556,  556,  500,  556,  556,  278,  556,  556,  222,  222,  500,  222,  833,  556,  556,
     556,  556,  333,  500,  278,  556,  500,  722,  500,  500,  500,  334,  260,  334,  584,  556,
     556,  556,  222,  556,  333, 1000,  556,  556,  333, 1000,  667,  333, 1000,  556,  611,  556,
     556,  222,  222,  333,  333,  350,  556, 1000,  333, 1000,  500,  333,  944,  556,  500,  667,
     278,  333,  556,  556,  556,  556,  260,  556,  333,  737,  370,  556,  584,  333,  737,  333,
     400,  584,  333,  333,  333,  556,  537,  278,  333,  333,  365,  556,  834,  834,  834,  611,
     667,  667,  667,  667,  667,  667, 1000,  722,  667,  667,  667,  667,  278,  278,  278,  278,
     722,  722,  778,  778,  778,  778,  778,  584,  778,  722,  722,  722,  722,  667,  667,  611,
     556,  556,  556,  556,  556,  556,  889,  500,  556,  556,  556,  556,  278,  278,  278,  278,
     556,  556,  556,  556,  556,  556,  556,  584,  611,  556,  556,  556,  556,  500,  556,  500,
)

# Direct typographic/whitespace equivalents into WinAnsi (no meaning lost).
_UNICODE_EQUIV = str.maketrans({
    "\u2002": " ",
    "\u2003": " ",
    "\u2004": " ",
    "\u2005": " ",
    "\u2006": " ",
    "\u2007": " ",
    "\u2008": " ",
    "\u2009": " ",
    "\u200a": " ",
    "\u202f": " ",
    "\u205f": " ",
    "\u2010": "-",
    "\u2011": "-",
    "\u2212": "-",
    "\u2012": "\u2013",
    "\u2015": "\u2014",
})


def _to_winansi_text(line: str) -> str:
    """Normalise one line for WinAnsi display.

    NFC-composes combining sequences so accented Latin characters map cleanly
    into WinAnsi. Explicit ``[U+XXXX]`` markers identify unsupported Unicode
    codepoints. Literal markers can make the result ambiguous, so reversal
    is not guaranteed.
    """
    normalized = unicodedata.normalize("NFC", line).replace("\t", "    ").translate(_UNICODE_EQUIV)
    out: list[str] = []
    for ch in normalized:
        cp = ord(ch)
        if cp < 32 or cp == 127:
            out.append(f"[U+{cp:04X}]")
            continue
        try:
            ch.encode("cp1252")
            out.append(ch)
        except UnicodeEncodeError:
            out.append(f"[U+{cp:04X}]")
    return "".join(out)


def _measure_pt(winansi_text: str, font_size: float) -> float:
    raw = winansi_text.encode("cp1252")
    total = 0
    for b in raw:
        total += _HELVETICA_WINANSI_WIDTHS[b - 32] if 32 <= b <= 255 else 556
    return total * font_size / 1000.0


def _pdf_literal(winansi_text: str) -> bytes:
    """Encode WinAnsi text as a 7-bit-safe PDF literal string body."""
    raw = winansi_text.encode("cp1252")
    parts: list[bytes] = []
    for b in raw:
        if b == 0x5C:  # backslash
            parts.append(b"\\\\")
        elif b == 0x28:  # (
            parts.append(b"\\(")
        elif b == 0x29:  # )
            parts.append(b"\\)")
        elif 0x20 <= b <= 0x7E:
            parts.append(bytes([b]))
        else:
            parts.append(f"\\{b:03o}".encode("ascii"))
    return b"".join(parts)


def _pdf_info_text_string(text: str) -> bytes:
    """Encode a PDF /Info text string as ISO 32000-1 §7.9.2.2 UTF-16BE hex."""
    return b"<FEFF" + text.encode("utf-16-be").hex().upper().encode("ascii") + b">"


def _break_long_token(token: str, max_width_pt: float, font_size: float) -> list[str]:
    """Break a single unbroken token cleanly at the widest fitting glyph boundary."""
    chunks: list[str] = []
    start = 0
    n = len(token)
    while start < n:
        end = start + 1
        while end < n and _measure_pt(token[start:end + 1], font_size) <= max_width_pt:
            end += 1
        chunks.append(token[start:end])
        start = end
    return chunks


def _wrap_line(raw: str, max_width_pt: float = _MAX_TEXT_WIDTH, font_size: float = _BODY_SIZE) -> list[str]:
    """Wrap one logical line at word boundaries using measured Helvetica widths."""
    if raw == "":
        return [""]
    text = _to_winansi_text(raw)
    stripped = text.lstrip(" ")
    if not stripped:
        return [""]

    lead_len = len(text) - len(stripped)
    indent = text[:lead_len]
    while indent and _measure_pt(indent, font_size) > _MAX_INDENT_PT:
        indent = indent[:-1]

    if _measure_pt(indent + stripped, font_size) <= max_width_pt:
        return [indent + stripped]

    # Hanging indent for bulleted lines ("• ...")
    cont_indent = indent + "  " if stripped.startswith("\u2022 ") else indent
    words = stripped.split(" ")

    out: list[str] = []
    cur_indent = indent
    cur = cur_indent
    has_word = False

    for word in words:
        if word == "":
            continue
        candidate = f"{cur} {word}" if has_word else f"{cur}{word}"
        if _measure_pt(candidate, font_size) <= max_width_pt:
            cur = candidate
            has_word = True
            continue

        if has_word:
            out.append(cur)
            cur_indent = cont_indent
            cur = cur_indent
            has_word = False
            if _measure_pt(f"{cur}{word}", font_size) <= max_width_pt:
                cur = f"{cur}{word}"
                has_word = True
                continue

        # Single token exceeds available width even on a fresh line.
        avail = max(font_size, max_width_pt - _measure_pt(cur_indent, font_size))
        chunks = _break_long_token(word, avail, font_size)
        for chunk in chunks[:-1]:
            out.append(f"{cur_indent}{chunk}")
            cur_indent = cont_indent
        cur = f"{cur_indent}{chunks[-1]}"
        has_word = True

    if has_word:
        out.append(cur)
    return out or [""]


def _fit_single_line(raw: str, max_width_pt: float, font_size: float) -> str:
    """Normalise and trim a single-line header/footer string with ellipsis if needed."""
    text = " ".join(_to_winansi_text(raw).split())
    if _measure_pt(text, font_size) <= max_width_pt:
        return text
    ellipsis = "\u2026"
    while text and _measure_pt(text + ellipsis, font_size) > max_width_pt:
        text = text[:-1].rstrip()
    return (text + ellipsis) if text else ellipsis


def html_to_pdf_text(html_doc: str) -> tuple[str, str]:
    """Convert rendered document-studio HTML into clean plain text and title.

    Strips ``<head>`` metadata (returning ``<title>`` separately for the PDF
    header/info dictionary), preserves paragraph spacing and list bullets,
    unescapes HTML entities, and collapses redundant blank lines left by
    container tags.
    """
    title_match = re.search(r"<title>(.*?)</title>", html_doc, flags=re.IGNORECASE | re.DOTALL)
    title = " ".join(_html.unescape(re.sub(r"<[^>]+>", "", title_match.group(1))).split()) if title_match else "Labour Shield draft"

    body = re.sub(r"<head\b[^>]*>.*?</head>", "", html_doc, flags=re.IGNORECASE | re.DOTALL)
    body = re.sub(r"<br\s*/?>[ \t]*\n?", "\n", body, flags=re.IGNORECASE)
    body = re.sub(r"<li\b[^>]*>", "\n\u2022 ", body, flags=re.IGNORECASE)
    body = re.sub(r"</li>", "\n", body, flags=re.IGNORECASE)
    body = re.sub(r"</(p|div|h1|h2|h3|h4|tr|header|section|footer)>", "\n\n", body, flags=re.IGNORECASE)
    body = re.sub(r"<[^>]+>", "", body)
    body = _html.unescape(body)

    cleaned: list[str] = []
    prev_blank = True
    for raw_line in body.replace("\r\n", "\n").replace("\r", "\n").split("\n"):
        line = " ".join(raw_line.split())
        if not line:
            if not prev_blank:
                cleaned.append("")
                prev_blank = True
        else:
            cleaned.append(line)
            prev_blank = False
    while cleaned and cleaned[-1] == "":
        cleaned.pop()
    return "\n".join(cleaned), title


class PdfPageLimitError(ValueError):
    """The complete wrapped document exceeds the PDF page limit."""

    def __init__(self, logical_pages: int, max_pages: int):
        self.logical_pages = logical_pages
        self.max_pages = max_pages
        super().__init__(f"PDF requires {logical_pages} pages and exceeds the {max_pages}-page limit.")


def text_to_pdf(text: str, title: str = "Labour Shield draft") -> bytes:
    lines: list[str] = []
    normalized = text.replace("\r\n", "\n").replace("\r", "\n")
    for raw in normalized.split("\n"):
        lines.extend(_wrap_line(raw))
    # Avoid an orphan trailing blank line from a trailing newline.
    while len(lines) > 1 and lines[-1] == "":
        lines.pop()

    pages = [lines[i:i + MAX_LINES_PER_PAGE] for i in range(0, len(lines), MAX_LINES_PER_PAGE)] or [[]]
    total_pages = len(pages)
    if total_pages > MAX_PAGES:
        raise PdfPageLimitError(total_pages, MAX_PAGES)

    header_text = _fit_single_line(title or "", _MAX_TEXT_WIDTH, _HEADER_SIZE) if title else ""

    objects: list[bytes] = []

    def add(body: bytes) -> int:
        objects.append(body)
        return len(objects)  # 1-based object number

    # Reserve: 1 catalog, 2 pages, 3 font, 4 info. Content/page objects follow.
    catalog_id, pages_id, font_id, info_id = 1, 2, 3, 4
    objects.extend([
        b"",
        b"",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>",
        b"<< /Title " + _pdf_info_text_string(title or "Labour Shield draft")
        + b" /Producer (Labour Shield prototype) >>",
    ])

    page_ids: list[int] = []
    for page_no, page_lines in enumerate(pages, start=1):
        cmds: list[bytes] = []
        # Header
        if header_text:
            cmds.append(
                f"BT /F1 {_HEADER_SIZE:.1f} Tf {_MARGIN_X:.0f} {_HEADER_Y:.0f} Td (".encode("ascii")
                + _pdf_literal(header_text) + b") Tj ET"
            )
            cmds.append(
                f"0.75 G 0.5 w {_MARGIN_X:.0f} {_HEADER_RULE_Y:.0f} m "
                f"{_PAGE_WIDTH - _MARGIN_X:.0f} {_HEADER_RULE_Y:.0f} l S 0 G".encode("ascii")
            )

        # Body
        cmds.append(
            f"BT /F1 {_BODY_SIZE:.1f} Tf {_MARGIN_X:.0f} {_BODY_TOP_Y:.0f} Td {_BODY_LEADING:.1f} TL".encode("ascii")
        )
        for ln in page_lines:
            cmds.append(b"(" + _pdf_literal(ln) + b") Tj T*")
        cmds.append(b"ET")

        # Footer
        footer_text = f"Page {page_no} of {total_pages}"
        footer_w = _measure_pt(footer_text, _FOOTER_SIZE)
        footer_x = _PAGE_WIDTH - _MARGIN_X - footer_w
        cmds.append(
            f"0.75 G 0.5 w {_MARGIN_X:.0f} {_FOOTER_RULE_Y:.0f} m "
            f"{_PAGE_WIDTH - _MARGIN_X:.0f} {_FOOTER_RULE_Y:.0f} l S 0 G".encode("ascii")
        )
        cmds.append(
            f"BT /F1 {_FOOTER_SIZE:.1f} Tf {footer_x:.1f} {_FOOTER_Y:.0f} Td (".encode("ascii")
            + _pdf_literal(footer_text) + b") Tj ET"
        )

        stream = b"\n".join(cmds)
        content_id = add(
            b"<< /Length " + str(len(stream)).encode("ascii") + b" >>\nstream\n" + stream + b"\nendstream"
        )
        page_id = add(
            b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Contents "
            + str(content_id).encode("ascii")
            + b" 0 R /Resources << /Font << /F1 3 0 R >> >> >>"
        )
        page_ids.append(page_id)

    kids = " ".join(f"{i} 0 R" for i in page_ids)
    objects[catalog_id - 1] = f"<< /Type /Catalog /Pages {pages_id} 0 R >>".encode("ascii")
    objects[pages_id - 1] = f"<< /Type /Pages /Kids [{kids}] /Count {len(page_ids)} >>".encode("ascii")

    out = bytearray(b"%PDF-1.4\n")
    offsets: list[int] = [0]
    for idx, body in enumerate(objects, start=1):
        offsets.append(len(out))
        out += f"{idx} 0 obj\n".encode("ascii") + body + b"\nendobj\n"
    xref = len(out)
    out += f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n".encode("ascii")
    for off in offsets[1:]:
        out += f"{off:010d} 00000 n \n".encode("ascii")
    out += (
        f"trailer\n<< /Size {len(objects) + 1} /Root {catalog_id} 0 R /Info {info_id} 0 R >>\n"
        f"startxref\n{xref}\n%%EOF\n"
    ).encode("ascii")
    return bytes(out)
