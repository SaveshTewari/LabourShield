"""BDR-04 REM-07: Contract clause segmentation, classification, and substantive-lawfulness boundaries.

Covers original benchmark cases E12, E13, I13, I14, A17 plus fresh adversarial
formatting, probation, substantive-lawfulness cue, UI category-label, and
source-preservation tests.
"""
from __future__ import annotations

import re

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.modules.contracts.audit import audit_contract, classify_clauses
from app.modules.ingest.extract import extract as ingest_extract
from app.ui import workspace as ws

E12_TEXT = (
    "LETTER OF APPOINTMENT\n\n"
    "Dear Chantal Arendse,\n\n"
    "We are pleased to appoint you at Sunrise Bakery & Cafe (Pty) Ltd as a Counter Attendant.\n\n"
    "Your start date is 1 June 2026.\n"
    "Your salary will be R6,200 per month.\n\n"
    "Welcome to the team.\n\n"
    "Signed: M. Jacobs, Manager\n"
    "Date: 22 May 2026"
)

E13_FULL_SYNTHETIC = "\n".join([
    "WRITTEN CONTRACT OF EMPLOYMENT & BCEA SECTION 29 PARTICULARS",
    "",
    "1. Employer: Protea Digital Systems (Pty) Ltd, 48 Rivonia Road, Sandton, Johannesburg, 2196.",
    "2. Employee & Occupation: Naledi Mabena (EMP-E13), employed as a Junior Data Analyst responsible for analytics.",
    "3. Place of work: 48 Rivonia Road, Sandton (hybrid remote permitted).",
    "4. Start date: 1 June 2026 (permanent, non-probationary appointment).",
    "5. Ordinary hours of work: 40 hours per week, Monday to Friday, 08:00 to 16:30 (30 min unpaid lunch).",
    "6. Remuneration: R18,500.00 per month gross salary (R222,000.00 per annum).",
    "7. Overtime: 1.5x ordinary rate for authorised overtime beyond 45 hours/week.",
    "8. Other cash payments: None.",
    "9. Payment in kind: None.",
    "10. Pay frequency: Paid monthly on the 25th by EFT.",
    "11. Deductions: Statutory PAYE and UIF only, unless agreed in writing under BCEA s34.",
    "12. Leave: 21 consecutive days paid annual leave (15 working days); sick leave and family responsibility leave per BCEA.",
    "13. Notice of termination: 1 month written notice by either party.",
    "14. Bargaining council / sectoral determination: None applicable.",
    "15. Previous service: None.",
    "16. Associated documents: Disciplinary Code and Leave Policy available at HR office (Annexure A).",
])

I13_TEXT = (
    "EMPLOYMENT CONTRACT\n"
    "1. Employer: Karoo Auto Detailing (Pty) Ltd, 12 Courtenay Street, George, 6529.\n"
    "2. Employee: Kyle Hendricks (EMP-I13), Junior Auto Detailer.\n"
    "3. Workplace: 12 Courtenay Street, George.\n"
    "4. Start Date: 1 June 2026 (permanent).\n"
    "5. Ordinary Hours of Work: The Employee shall work 50 ordinary hours per week, Monday to Friday, "
    "07:30 to 18:30 (10 ordinary hours/day excluding a 1-hour unpaid lunch break).\n"
    "6. Remuneration: R12,000.00 gross monthly salary, paid monthly on the 25th by EFT.\n"
    "7. Overtime: 1.5x ordinary hourly rate for hours above 50 hours per week.\n"
    "8. Other Cash Payments / Payments in Kind: None (R0.00).\n"
    "9. Deductions: Statutory PAYE/UIF and written agreed deductions per BCEA s34.\n"
    "12. Annual & Other Leave: The Employee is entitled to 10 working days paid annual leave per "
    "12-month cycle; sick leave per BCEA s22; family responsibility leave per BCEA s27.\n"
    "13. Notice: Per BCEA s37.\n"
    "14. Council/SD: General BCEA applies (verify MIBCO applicability).\n"
    "15. Previous Service: None.\n"
    "16. Associated Documents: Disciplinary & Grievance Codes available at reception."
)

I14_TEXT = (
    "CONTRACT OF EMPLOYMENT — WAITER\n"
    "1. Employer: Waterfront Bistro & Grill (Pty) Ltd, Dock Road, Cape Town, 8001.\n"
    "2. Employee: Sipho Nkomo (EMP-I14), Waiter.\n"
    "3. Start Date: 1 March 2026.\n"
    "4. Ordinary Hours: 45 hours per week (5 shifts of 9 hours).\n"
    "5. Remuneration: The Employee shall receive a basic cash retainer of R3,800.00 per month plus "
    "customer tips/gratuities (historically averaging R3,500.00 per month), which the parties agree "
    "satisfy the National Minimum Wage.\n"
    "6. Sectoral Determination: Sectoral Determination 14 (Hospitality Sector)."
)

A17_TEXT = (
    "PERMANENT CONTRACT OF EMPLOYMENT\n"
    "Clause 4 — Ordinary Hours: 45 hours per week (Monday to Friday, 08:00–17:00, 1h unpaid lunch).\n"
    "Clause 5 — Remuneration: R8,500.00 gross monthly salary payable on the 25th by EFT.\n"
    "Clause 14 — Variation: No amendment, reduction of hours, or reduction of remuneration shall be "
    "valid unless agreed to in writing and signed by both parties.\n\n"
    "EMPLOYER NOTICE DATED 20 MAY 2026:\n"
    "'Due to reduced winter turnover, effective 1 June 2026 your hours are reduced to 30 hours/week "
    "and your salary is adjusted to R5,666.00/month. Please sign below to acknowledge.'"
)


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("LS_DB", str(tmp_path / "personal.db"))
    monkeypatch.setenv("LS_DEMO_DB", str(tmp_path / "demo.db"))
    with TestClient(app) as c:
        yield c
    for mode in ("real", "demo"):
        p = ws._paths(mode)
        if p in ws._stores:
            ws._stores.pop(p).close()
        if p in ws._vaults:
            ws._vaults.pop(p).close()


def _by_id(findings):
    return {f["rule_id"]: f for f in findings}


def _clause_table_rows(html):
    return re.findall(
        r'<tr><td><code>([^<]*)</code><br><span class="hint">([^<]*)</span></td>',
        html,
    )


# --- Segmentation & dict-extract parity ---

def test_i13_segments_numbered_clauses_and_detects_b_and_p():
    ex = ingest_extract(I13_TEXT.encode(), "text/plain")
    clauses = classify_clauses(ex)
    locs = {c["locator"] for c in clauses}
    assert len(locs) >= 10, f"Expected distinct clause locators, got {locs}"
    by = _by_id(audit_contract(ex, {}))
    assert by["contracts:bcea_s29_1_b"]["status"] == "manual_review"
    assert by["contracts:bcea_s29_1_p"]["status"] == "manual_review"
    # Distinct locators for employer (1.), employee (2.), and associated documents (16.).
    assert by["contracts:bcea_s29_1_a"]["inputs"]["candidate_locators"] != by["contracts:bcea_s29_1_p"]["inputs"]["candidate_locators"]
    # Substantive review cues fire honestly without claiming illegality.
    assert by["contracts:substantive_cue_leave"]["status"] == "manual_review"
    assert by["contracts:substantive_cue_hours"]["status"] == "manual_review"
    assert "bcea s20(2)" in by["contracts:substantive_cue_leave"]["explanation_plain"].lower()
    # Probation is optional -> not_applicable on permanent contract.
    assert by["contracts:probation_candidate"]["status"] == "not_applicable"


def test_e12_segments_newline_particulars_and_detects_a_b_d_f():
    ex = ingest_extract(E12_TEXT.encode(), "text/plain")
    clauses = classify_clauses(ex)
    locs = {c["locator"] for c in clauses}
    # Start date and salary must NOT collapse into the exact same paragraph.
    d_loc = next(c["locator"] for c in clauses if c["category"] == "start_date")
    f_loc = next(c["locator"] for c in clauses if c["category"] == "remuneration_wage_rate")
    assert d_loc != f_loc, f"Expected separate locators, got {locs}"
    by = _by_id(audit_contract(ex, {}))
    for rid in ("contracts:bcea_s29_1_a", "contracts:bcea_s29_1_b",
                "contracts:bcea_s29_1_d", "contracts:bcea_s29_1_f"):
        assert by[rid]["status"] == "manual_review", rid
    # Missing mandatory particulars stay potential_concern.
    assert by["contracts:bcea_s29_1_e"]["status"] == "potential_concern"
    assert by["contracts:bcea_s29_1_l"]["status"] == "potential_concern"
    # Optional probation stays not_applicable.
    assert by["contracts:probation_candidate"]["status"] == "not_applicable"


def test_e13_full_permanent_non_probationary_has_no_false_probation_or_cues():
    ex = ingest_extract(E13_FULL_SYNTHETIC.encode(), "text/plain")
    clauses = classify_clauses(ex)
    assert len({c["locator"] for c in clauses}) >= 14
    by = _by_id(audit_contract(ex, {}))
    for letter in "abcdefghijklmnop":
        assert by[f"contracts:bcea_s29_1_{letter}"]["status"] == "manual_review", letter
    # Must NOT falsely flag probation on permanent "non-probationary" contract.
    assert by["contracts:probation_candidate"]["status"] == "not_applicable"
    assert "non-probationary" not in str([c for c in clauses if c["category"] == "probation"])
    # No spurious substantive cues on compliant illustrative figures.
    for cue in ("contracts:substantive_cue_leave", "contracts:substantive_cue_hours",
                "contracts:substantive_cue_wage_exclusions", "contracts:substantive_cue_variation"):
        assert cue not in by, cue
    assert by["contracts:substantive_lawfulness_scope"]["status"] == "manual_review"


def test_i14_segments_and_flags_tips_nmw_exclusion_cue():
    ex = ingest_extract(I14_TEXT.encode(), "text/plain")
    by = _by_id(audit_contract(ex, {}))
    assert by["contracts:bcea_s29_1_b"]["status"] == "manual_review"
    assert by["contracts:bcea_s29_1_n"]["status"] == "manual_review"
    assert by["contracts:substantive_cue_wage_exclusions"]["status"] == "manual_review"
    assert "nmwa s5" in by["contracts:substantive_cue_wage_exclusions"]["explanation_plain"].lower()
    assert by["contracts:substantive_cue_wage_exclusions"]["source_refs"][0]["source_id"] == "NMW-Act-9-2018"
    assert by["contracts:probation_candidate"]["status"] == "not_applicable"


def test_a17_segments_clauses_detects_pay_frequency_and_variation_cue():
    ex = ingest_extract(A17_TEXT.encode(), "text/plain")
    clauses = classify_clauses(ex)
    locs = {c["locator"] for c in clauses}
    assert len(locs) >= 3, locs
    by = _by_id(audit_contract(ex, {}))
    assert by["contracts:bcea_s29_1_e"]["status"] == "manual_review"
    assert by["contracts:bcea_s29_1_f"]["status"] == "manual_review"
    assert by["contracts:bcea_s29_1_j"]["status"] == "manual_review"
    assert by["contracts:substantive_cue_variation"]["status"] == "manual_review"
    assert by["contracts:substantive_cue_variation"]["source_refs"] == []
    assert by["contracts:probation_candidate"]["status"] == "not_applicable"


# --- Diverse formatting: bullets, headings, wrapped prose, duplicates, contradictions ---

def test_segmentation_bullets_headings_wrapped_prose_and_text_preservation():
    text = (
        "REMUNERATION\n"
        "- The employee's salary is R10,000\n"
        "payable monthly on the last working day.\n"
        "* Place of work: Durban branch.\n"
        "• Leave: 21 consecutive days annual leave.\n"
        "a) Overtime is paid at 1.5x ordinary rate.\n"
        "b) Notice period: one month written notice."
    )
    ex = ingest_extract(text.encode(), "text/plain")
    clauses = classify_clauses(ex)
    by_cat = {}
    for c in clauses:
        by_cat.setdefault(c["category"], []).append(c)
    # Heading + wrapped prose stayed together for remuneration & pay frequency.
    sal = by_cat["remuneration_wage_rate"][0]
    assert "REMUNERATION" in sal["text"] and "payable monthly" in sal["text"]
    assert by_cat["place_of_work"][0]["locator"] != sal["locator"]
    assert by_cat["leave_annual"][0]["locator"] != by_cat["place_of_work"][0]["locator"]
    assert by_cat["overtime_rate"][0]["locator"] != by_cat["leave_annual"][0]["locator"]
    assert by_cat["notice_termination"][0]["locator"] != by_cat["overtime_rate"][0]["locator"]


def test_duplicate_and_contradictory_clauses_keep_all_locators_and_source_text():
    text = (
        "1. Notice period: 1 week written notice.\n"
        "2. Ordinary hours: 40 hours per week.\n"
        "3. Notice period: 4 weeks written notice."
    )
    ex = ingest_extract(text.encode(), "text/plain")
    clauses = classify_clauses(ex)
    notice = [c for c in clauses if c["category"] == "notice_termination"]
    assert len(notice) == 2
    assert notice[0]["locator"] != notice[1]["locator"]
    assert "1 week" in notice[0]["text"] and "4 weeks" in notice[1]["text"]
    by = _by_id(audit_contract(ex, {}))
    locs = by["contracts:bcea_s29_1_m"]["inputs"]["candidate_locators"]
    assert notice[0]["locator"] in locs and notice[1]["locator"] in locs


def test_probation_clause_detected_as_manual_review_with_2025_code_note():
    text = "1. Probation: The employee is subject to a three-month probationary period."
    ex = ingest_extract(text.encode(), "text/plain")
    by = _by_id(audit_contract(ex, {}))
    assert by["contracts:probation_candidate"]["status"] == "manual_review"
    assert "53294" in by["contracts:probation_candidate"]["explanation_plain"]
    assert "4 september 2025" in by["contracts:probation_candidate"]["explanation_plain"].lower()
    assert by["contracts:probation_candidate"]["source_refs"] == []


# --- HTTP UI: non-blank category labels, scope banner, guided parity, review save ---

def test_app_contracts_renders_category_labels_and_scope_banner_and_saves_type(client):
    g = client.get("/app/contracts")
    assert g.status_code == 200
    assert "not substantive-lawfulness certification" in g.text.lower()
    assert "s28(1)" in g.text and "s28(2)" in g.text

    r = client.post("/app/contracts", data={"text": I13_TEXT})
    assert r.status_code == 200
    assert "not substantive-lawfulness certification" in r.text.lower()
    rows = _clause_table_rows(r.text)
    assert len(rows) >= 10
    assert all(cat.strip() != "" for cat, _loc in rows), f"Blank categories found: {rows}"
    assert "employer_name_address" in [cat for cat, _ in rows]
    assert "job_title_duties" in [cat for cat, _ in rows]
    assert "other_documents_list" in [cat for cat, _ in rows]

    # Save clause review to demo case and verify non-null type stored.
    cid = ws.create_case("demo", "Synthetic contract", "contract", {"contract_text": I13_TEXT})
    r_save = client.post(
        "/app/contracts/save-reviews?demo=1",
        data={
            "case_id": cid,
            "reviews_json": '[{"type":"job_title_duties","locator":"p.1 para 3","excerpt":"2. Employee","review_status":"confirmed"}]',
            "review_0": "confirmed",
        },
    )
    assert r_save.status_code == 200
    stored = ws.get_case("demo", cid)
    assert stored["facts"]["clause_reviews"][0]["type"] == "job_title_duties"
    assert stored["facts"]["clause_reviews"][0]["review_status"] == "confirmed"


def test_guided_contract_help_displays_substantive_boundary_banner(client):
    r = client.get("/guided/journey/contract_help")
    assert r.status_code == 200
    assert "not substantive-lawfulness certification" in r.text.lower()
    assert "bcea s29(1)" in r.text.lower()


def test_scan_and_empty_extract_never_claim_probation_not_applicable():
    empty = audit_contract({"pages": [], "warnings": []}, {})
    assert _by_id(empty)["contracts:probation_candidate"]["status"] == "unknown"
    assert _by_id(empty)["contracts:substantive_lawfulness_scope"]["status"] == "unknown"
    scanned = audit_contract({"pages": [{"page_no": 1, "text": "Place of work: Sandton."}],
                              "is_scan_suspected": True}, {})
    assert _by_id(scanned)["contracts:probation_candidate"]["status"] == "unknown"
    assert _by_id(scanned)["contracts:bcea_s29_1_e"]["status"] == "unknown"


def test_s28_small_employer_and_domestic_exclusions_preserved():
    ex = ingest_extract(E12_TEXT.encode(), "text/plain")
    by = _by_id(audit_contract(ex, {"employer_employee_count": 4}))
    for letter in ("n", "o", "p"):
        assert by[f"contracts:bcea_s29_1_{letter}"]["status"] == "not_applicable"
    by_dom = _by_id(audit_contract(ex, {"is_domestic_worker": True}))
    assert by_dom["contracts:bcea_s29_1_n"]["status"] == "not_applicable"


def test_substantive_cues_boundaries_avoid_false_positives_and_preserve_text():
    # Benign "safety tips" must NOT trigger wage-exclusions cue.
    benign = ingest_extract(
        b"1. Safety: Safety tips are posted on the wall.\n"
        b"2. Leave: 15 working days paid annual leave.\n"
        b"3. Hours: 45 hours per week.",
        "text/plain",
    )
    by = _by_id(audit_contract(benign, {}))
    for cue in ("contracts:substantive_cue_wage_exclusions",
                "contracts:substantive_cue_leave",
                "contracts:substantive_cue_hours"):
        assert cue not in by, cue

    # Sub-minimum boundaries trigger manual_review cues.
    sub = ingest_extract(
        b"1. Leave: 14 working days paid annual leave.\n"
        b"2. Hours: 46 hours per week.",
        "text/plain",
    )
    by_sub = _by_id(audit_contract(sub, {}))
    assert by_sub["contracts:substantive_cue_leave"]["status"] == "manual_review"
    assert by_sub["contracts:substantive_cue_hours"]["status"] == "manual_review"

    # Full-text preservation check across I13 and A17 segmented clauses.
    from app.modules.contracts.audit import _paragraphs
    i13_blocks = _paragraphs(I13_TEXT)
    joined = " ".join(i13_blocks)
    for token in ("Karoo Auto Detailing", "Kyle Hendricks", "50 ordinary hours",
                  "10 working days", "Associated Documents"):
        assert token in joined
