"""Milestone 3 deterministic regression tests for A01–A04 and V03.

Covers:
- A01: Two-tone high-contrast focus visibility on light and dark surfaces.
- A02: Removal of off-screen checkbox navigation toggle and presence of
  semantic zero-JS compact disclosure navigation.
- A03: Input boundary contrast >= 3:1 against adjacent light surfaces while
  preserving disabled-state semantics.
- A04: Explicit accessible hover/active button colours (>= 4.5:1 for normal
  text) without blanket CSS brightness filters.
- V03: PDF WinAnsi glyph rendering, South African multilingual Latin-script
  characters, AFM-measured word-boundary wrapping, long unbroken token
  wrapping, lossless fallback for non-WinAnsi characters, headers/footers,
  single-page counselling memo with intact appendix, all templates, and
  preserved export permissions.
"""
from __future__ import annotations

import io
import re

import pytest
from fastapi.testclient import TestClient
from pypdf import PdfReader

from app.core.pdfexport import text_to_pdf
from app.main import app
from app.modules.documents.studio import TEMPLATES
from app.ui import workspace


def _hex_to_rgb(hx: str) -> tuple[int, int, int]:
    hx = hx.strip().lstrip("#")
    if len(hx) == 3:
        hx = "".join(c * 2 for c in hx)
    return int(hx[0:2], 16), int(hx[2:4], 16), int(hx[4:6], 16)


def _contrast(hex1: str, hex2: str) -> float:
    def lum(rgb: tuple[int, int, int]) -> float:
        def ch(v: int) -> float:
            c = v / 255.0
            return c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4
        return 0.2126 * ch(rgb[0]) + 0.7152 * ch(rgb[1]) + 0.0722 * ch(rgb[2])

    l1, l2 = sorted((lum(_hex_to_rgb(hex1)), lum(_hex_to_rgb(hex2))), reverse=True)
    return round((l1 + 0.05) / (l2 + 0.05), 2)


def _css_vars(html_text: str) -> dict[str, str]:
    m = re.search(r":root\s*\{([^}]+)\}", html_text)
    assert m, "Missing :root CSS variables"
    return dict(re.findall(r"(--[a-z0-9-]+)\s*:\s*([^;}\s]+)", m.group(1)))


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("LS_DB", str(tmp_path / "real.db"))
    monkeypatch.setenv("LS_DEMO_DB", str(tmp_path / "demo.db"))
    return TestClient(app)


# ---------------------------------------------------------------------------
# A01 — Keyboard focus visibility
# ---------------------------------------------------------------------------

def test_a01_dark_surface_focus_rules_declared_with_high_contrast(client):
    app_html = client.get("/app?demo=1").text
    assert ".topbar :focus-visible" in app_html
    assert ".sidebar :focus-visible" in app_html
    assert ".hero :focus-visible" in app_html
    assert "summary:focus-visible" in app_html
    assert "box-shadow:0 0 0 2px #fff" in app_html
    assert "box-shadow:0 0 0 2px var(--navy)" in app_html

    vars_ = _css_vars(app_html)
    assert _contrast("#ffffff", vars_["--navy"]) >= 3.0
    assert _contrast("#ffffff", vars_["--navy2"]) >= 3.0
    assert _contrast("#ffffff", vars_["--teal"]) >= 3.0
    assert _contrast(vars_["--navy"], vars_["--bg"]) >= 3.0
    assert _contrast(vars_["--navy"], "#ffffff") >= 3.0

    guided_html = client.get("/guided").text
    assert "header.site-header :focus-visible" in guided_html
    assert "summary:focus-visible" in guided_html


# ---------------------------------------------------------------------------
# A02 — Invisible off-screen keyboard focus target removed
# ---------------------------------------------------------------------------

def test_a02_no_offscreen_checkbox_and_semantic_compact_disclosure(client):
    html_text = client.get("/app?demo=1").text
    assert 'class="mnav-toggle"' not in html_text
    assert 'type="checkbox" id="mnav"' not in html_text
    assert '<details class="mnav">' in html_text
    assert '<summary class="mnav-btn">' in html_text
    assert "Workspace menu" in html_text
    assert ".mnav{display:none}" in html_text
    assert "<script" not in html_text.lower()


# ---------------------------------------------------------------------------
# A03 — Input boundary contrast
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("path", ["/app/pay?demo=1", "/guided/pay"])
def test_a03_input_border_token_exceeds_3_to_1_on_card_and_page(client, path):
    html_text = client.get(path).text
    vars_ = _css_vars(html_text)
    assert "--input-border" in vars_, f"Missing --input-border token on {path}"
    border = vars_["--input-border"]
    assert _contrast(border, "#ffffff") >= 3.0
    assert _contrast(border, vars_["--bg"]) >= 3.0
    assert "border:1.5px solid var(--input-border)" in html_text
    assert ":disabled" in html_text
    assert ":user-invalid" in html_text
    assert "accent-color:var(--navy)" in html_text


# ---------------------------------------------------------------------------
# A04 — Hover-state button contrast
# ---------------------------------------------------------------------------

def test_a04_no_brightness_filter_and_accessible_button_state_colours(client):
    html_text = client.get("/app/cases?demo=1").text
    assert "brightness(" not in html_text
    vars_ = _css_vars(html_text)

    # Normal, hover, and active button contrasts must meet WCAG AA normal text (>= 4.5:1)
    assert _contrast("#ffffff", vars_["--navy"]) >= 4.5
    assert _contrast("#ffffff", vars_["--navy2"]) >= 4.5
    assert _contrast("#ffffff", vars_["--navy-act"]) >= 4.5

    assert _contrast("#ffffff", vars_["--teal"]) >= 4.5
    assert _contrast("#ffffff", vars_["--teal-h"]) >= 4.5
    assert _contrast("#ffffff", vars_["--teal-act"]) >= 4.5

    assert _contrast(vars_["--navy"], "#ffffff") >= 4.5
    assert _contrast(vars_["--navy"], vars_["--ghost-h"]) >= 4.5
    assert _contrast(vars_["--navy"], vars_["--ghost-act"]) >= 4.5

    # Distinct visual hover feedback preserved
    assert vars_["--teal-h"].lower() != vars_["--teal"].lower()
    assert vars_["--navy2"].lower() != vars_["--navy"].lower()
    assert vars_["--ghost-h"].lower() != "#ffffff"

    guided_html = client.get("/guided/pay").text
    gvars = _css_vars(guided_html)
    assert "brightness(" not in guided_html
    assert _contrast("#ffffff", gvars["--teal-h"]) >= 4.5
    assert _contrast("#ffffff", gvars["--teal-act"]) >= 4.5


# ---------------------------------------------------------------------------
# V03 — PDF export fidelity
# ---------------------------------------------------------------------------

def test_v03_counselling_memo_fixture_no_qmarks_no_broken_words_single_page(client):
    r = client.post(
        "/app/documents/download",
        data={
            "template": "counselling_memo",
            "employee_ref": "EMP-416",
            "subject": "Roster",
            "date": "2026-06-15",
            "fmt": "pdf",
        },
    )
    assert r.status_code == 200
    assert r.headers["content-type"].startswith("application/pdf")
    reader = PdfReader(io.BytesIO(r.content))
    assert len(reader.pages) == 1
    extracted = reader.pages[0].extract_text()
    assert "?" not in extracted
    assert "DRAFT \u2014 NOT SIGNED \u2014 REVIEW REQUIRED" in extracted
    assert "EMP-416" in extracted
    assert "2026-06-15" in extracted
    assert "Roster" in extracted
    assert "[MISSING: manager_name]" in extracted
    assert "Spec \u00a74" in extracted
    assert "Source appendix" in extracted
    assert "Page 1 of 1" in extracted
    for broken in ("before any u\nse", "no sanct\nion", "label: d\niscipline"):
        assert broken not in extracted


def test_v03_multilingual_sa_names_punctuation_and_lossless_fallback():
    sample = (
        "Names: Thabo Mokoena, Naledi Dlamini, Andr\u00e9-Fran\u00e7ois M\u00fcller, "
        "Ren\u00e9 Coetzee, Zo\u00eb van der Merwe, Chlo\u00e9 B\u00e9zier, S\u00ea-maar-so, Boitumelo \u0160ekgopo.\n"
        "Punctuation: em\u2014dash, en\u2013dash, \u2018single\u2019, \u201cdouble\u201d, \u2022 bullet, \u00a74, \u2026 ellipsis.\n"
        "Decomposed NFC: cafe\u0301.\n"
        "Extended non-WinAnsi Tshivenda: Mu\u1e13au."
    )
    pdf_bytes = text_to_pdf(sample, title="Multilingual \u2014 Verification")
    reader = PdfReader(io.BytesIO(pdf_bytes))
    assert len(reader.pages) == 1
    extracted = reader.pages[0].extract_text()
    assert "?" not in extracted
    for expected in (
        "Thabo Mokoena",
        "Andr\u00e9-Fran\u00e7ois M\u00fcller",
        "Ren\u00e9 Coetzee",
        "Zo\u00eb van der Merwe",
        "Chlo\u00e9 B\u00e9zier",
        "S\u00ea-maar-so",
        "Boitumelo \u0160ekgopo",
        "em\u2014dash",
        "en\u2013dash",
        "\u2018single\u2019",
        "\u201cdouble\u201d",
        "\u2022 bullet",
        "\u00a74",
        "\u2026 ellipsis",
        "caf\u00e9",
        "Mu[U+1E13]au",
        "Multilingual \u2014 Verification",
        "Page 1 of 1",
    ):
        assert expected in extracted, f"Missing {expected!r} in:\n{extracted}"


def test_v03_word_boundary_wrapping_and_long_unbroken_token():
    long_token = "TOKEN_" + ("0123456789abcdef" * 8) + "_END"
    sentence = (
        "This draft records what the user supplied for review. "
        "It makes no finding and proposes no sanction."
    )
    text = f"{sentence}\nIdentifier: {long_token} followed by trailing words."
    pdf_bytes = text_to_pdf(text, title="Wrapping check")
    reader = PdfReader(io.BytesIO(pdf_bytes))
    extracted = "\n".join(p.extract_text() for p in reader.pages)
    # Every normal word must stay intact without mid-word line breaks
    for word in ("records", "supplied", "finding", "proposes", "sanction.", "trailing"):
        assert word in extracted, f"Word split or missing: {word!r}\n{extracted}"
    assert "sanct\nion" not in extracted
    # Long unbroken token preserves every character in sequence across line wrap
    collapsed = re.sub(r"\s+", "", extracted)
    assert long_token in collapsed


def test_v03_all_existing_templates_export_clean_pdf(client):
    for tpl_id in TEMPLATES:
        r = client.post(
            "/app/documents/download",
            data={
                "template": tpl_id,
                "employee_ref": "EMP-416",
                "subject": "Synthetic check",
                "date": "2026-06-15",
                "fmt": "pdf",
            },
        )
        assert r.status_code == 200, tpl_id
        reader = PdfReader(io.BytesIO(r.content))
        extracted = "\n".join(p.extract_text() for p in reader.pages)
        assert "?" not in extracted, f"Unexpected '?' in template {tpl_id}:\n{extracted}"
        assert "DRAFT \u2014 NOT SIGNED \u2014 REVIEW REQUIRED" in extracted, tpl_id
        assert "Source appendix" in extracted, tpl_id
        assert f"Page 1 of {len(reader.pages)}" in extracted, tpl_id


def test_v03_preserves_grievance_template_restriction_on_pdf_download(client):
    r_cases = client.get("/app/cases?demo=1")
    m = re.search(r'href="/app/cases/([0-9a-f]{32})\?demo=1"[^>]*>Demo D', r_cases.text)
    assert m
    cid = m.group(1)
    r = client.post(
        "/app/documents/download?demo=1",
        data={"case_id": cid, "template": "counselling_memo", "fmt": "pdf"},
    )
    assert r.status_code == 400
    assert "Confidential grievance cases only use grievance templates" in r.text


def test_v03_html_to_pdf_text_strips_head_and_collapses_blank_lines():
    from app.core.pdfexport import html_to_pdf_text

    sample_html = (
        "<!DOCTYPE html><html><head><title>Memo \u2014 Draft</title></head>"
        "<body><header><p>Header line</p></header><main><p>Line 1<br>\nLine 2</p>"
        "<ul><li>Item A</li><li>Item B</li></ul></main></body></html>"
    )
    text, title = html_to_pdf_text(sample_html)
    assert title == "Memo \u2014 Draft"
    assert "Line 1\nLine 2" in text
    assert "\u2022 Item A" in text
    assert "\u2022 Item B" in text
    assert "\n\n\n" not in text


# ---------------------------------------------------------------------------
# M3-D01 — PDF /Info /Title UTF-16BE metadata encoding
# ---------------------------------------------------------------------------

def _assert_pdf_info_utf16be_title(pdf_bytes: bytes, expected_title: str) -> None:
    assert re.search(rb"/Title\s*<FEFF[0-9A-F]*>", pdf_bytes), (
        "PDF /Info /Title must be encoded as an ISO 32000-1 UTF-16BE hex string with FEFF BOM"
    )
    reader = PdfReader(io.BytesIO(pdf_bytes))
    assert reader.metadata is not None
    assert reader.metadata.get("/Title") == expected_title


def test_m3_d01_all_template_metadata_titles_exact(client):
    expected_prefix = {
        "counselling_memo": "Counselling Memo",
        "grievance_acknowledgement": "Grievance Acknowledgement",
        "ccma_bundle_index_cover": "CCMA Bundle Index Cover",
        "contract_amendment_proposal": "Contract Amendment Proposal",
        "incident_record": "Incident Record (administrative draft)",
        "employee_response_record": "Employee Response Record (draft)",
        "request_for_information": "Request for Information (draft)",
        "grievance_escalation_note": "Grievance Escalation Note (confidential draft)",
        "meeting_preparation_checklist": "Meeting Preparation Checklist (draft)",
        "contract_review_summary": "Contract Review Summary (draft)",
        "pay_assessment_summary": "Pay Assessment Summary (draft)",
        "dispute_preparation_summary": "Dispute Preparation Summary (draft)",
        "evidence_index": "Evidence Index (draft)",
    }
    assert set(expected_prefix) == set(TEMPLATES)
    for tpl_id, prefix in expected_prefix.items():
        r = client.post(
            "/app/documents/download",
            data={
                "template": tpl_id,
                "employee_ref": "EMP-416",
                "subject": "Roster",
                "date": "2026-06-15",
                "fmt": "pdf",
            },
        )
        assert r.status_code == 200, tpl_id
        expected_title = f"{prefix} \u2014 DRAFT \u2014 NOT SIGNED \u2014 REVIEW REQUIRED"
        _assert_pdf_info_utf16be_title(r.content, expected_title)


def test_m3_d01_bundle_index_metadata_title_exact(client):
    r_cases = client.get("/app/cases?demo=1")
    m = re.search(r'href="/app/cases/([0-9a-f]{32})\?demo=1"[^>]*>Demo A', r_cases.text)
    assert m
    cid = m.group(1)
    r = client.post("/app/reports/bundle?demo=1", data={"case_id": cid, "fmt": "pdf"})
    assert r.status_code == 200
    expected_title = f"Evidence bundle index \u2014 {cid[:8]}"
    _assert_pdf_info_utf16be_title(r.content, expected_title)


@pytest.mark.parametrize(
    "case_id,title,expected_metadata_title",
    [
        ("ascii", "Labour Shield ASCII Title", "Labour Shield ASCII Title"),
        ("dashes", "em\u2014dash en\u2013dash", "em\u2014dash en\u2013dash"),
        (
            "sa_names",
            "Andr\u00e9-Fran\u00e7ois M\u00fcller, Zo\u00eb van der Merwe, S\u00ea-maar-so, Boitumelo \u0160ekgopo",
            "Andr\u00e9-Fran\u00e7ois M\u00fcller, Zo\u00eb van der Merwe, S\u00ea-maar-so, Boitumelo \u0160ekgopo",
        ),
        (
            "quotes_punct",
            "single\u2018q\u2019 double\u201cq\u201d bullet\u2022 ellipsis\u2026 \u00a74",
            "single\u2018q\u2019 double\u201cq\u201d bullet\u2022 ellipsis\u2026 \u00a74",
        ),
        ("currency", "EUR \u20ac100 GBP \u00a350 JPY \u00a5500 ZAR R250", "EUR \u20ac100 GBP \u00a350 JPY \u00a5500 ZAR R250"),
        ("parens_backslash", r"Case (draft) \ path\file (unbalanced(", r"Case (draft) \ path\file (unbalanced("),
        (
            "tshivenda",
            "Mu\u1e13au \u1e3d \u1e4b \u1e71 \u1e45 \u1e12 \u1e3c \u1e4a \u1e70 \u1e44",
            "Mu\u1e13au \u1e3d \u1e4b \u1e71 \u1e45 \u1e12 \u1e3c \u1e4a \u1e70 \u1e44",
        ),
        ("non_bmp", "Record \U0001f4c4 Summary \U0001d11e", "Record \U0001f4c4 Summary \U0001d11e"),
        ("empty", "", "Labour Shield draft"),
    ],
)
def test_m3_d01_metadata_title_unicode_repertoire(case_id, title, expected_metadata_title):
    pdf_bytes = text_to_pdf("Body check: Mu\u1e13au \u2014 caf\u00e9.", title=title)
    _assert_pdf_info_utf16be_title(pdf_bytes, expected_metadata_title)
    reader = PdfReader(io.BytesIO(pdf_bytes))
    extracted = reader.pages[0].extract_text()
    # Visible page body keeps documented WinAnsi rendering + explicit [U+XXXX] fallback
    assert "Mu[U+1E13]au" in extracted
    assert "caf\u00e9" in extracted
    assert "\u2014" in extracted
    if case_id == "empty":
        assert "Labour Shield draft" not in extracted
    elif case_id == "tshivenda":
        assert "Mu[U+1E13]au" in extracted
    elif case_id == "non_bmp":
        assert "Record [U+1F4C4] Summary [U+1D11E]" in extracted
