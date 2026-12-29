"""Agent 6 contract-auditor tests (synthetic text only).

Expected results are derived from the module's documented contract:
- classify_clauses: candidate_unconfirmed for every hit, with
  page_no + paragraph_index (0-based) / paragraph_no (1-based).
- audit_contract: found -> manual_review (never a compliance claim),
  missing w/o scan -> potential_concern, missing with scan -> unknown,
  no text -> unknown. BCEA particulars cite verified s29(1)(a)-(p)
  (Gazette 18491, printed p.28 / PDF p.15); s31 is NOT cited for
  particulars (in the fetched text s31 is "Keeping of records").
"""
import copy

from app.core.findings import finding  # noqa: F401  (contract sanity)
from app.modules.contracts import (
    audit_contract,
    classify_clauses,
    propose_amendment,
)

# Page 1 para 0: intro; para 1: place of work; para 2: probation.
# Page 2 para 0: remuneration; para 1: notice. Para indices are
# 0-based within each page; paragraph_no is 1-based.
EXTRACT = {
    "pages": [
        {"page_no": 1, "text": (
            "Synthetic contract of employment.\n\n"
            "The place of work is the Cape Town warehouse, and the "
            "employee may be required to work at various places.\n\n"
            "The first three months are a probation period."
        )},
        {"page_no": 2, "text": (
            "The employee's salary is R 7 500 per month. Basic pay "
            "means the monthly salary before overtime.\n\n"
            "Either party may terminate employment on one month's "
            "written notice."
        )},
    ],
    "warnings": [],
    "is_scan_suspected": False,
}

MINIMAL = {
    "pages": [{"page_no": 1, "text": (
        "This agreement is between Acme Widgets (Pty) Ltd "
        "(the Employer) and Jane Synthetic (the Employee).\n\n"
        "The place of work is the Cape Town warehouse."
    )}],
    "warnings": [],
    "is_scan_suspected": False,
}

FULL = {
    "pages": [
        {"page_no": 1, "text": "\n\n".join([
            "This agreement is between Acme Widgets (Pty) Ltd, "
            "1 Synthetic Street, Cape Town (the Employer) and the "
            "Employee, Jane Synthetic (the Employee).",
            "The employee's job title is Picker; her occupation is "
            "warehouse picker. Her duties are picking and packing.",
            "The place of work is the Cape Town warehouse, and the "
            "employee may be required to work at various places.",
            "The date on which the employment began is 1 January 2026.",
            "Ordinary hours of work are 08:00 to 17:00, Monday to "
            "Friday, being 45 hours per week.",
            "The employee's wage is R 7 500 per month. Basic pay "
            "means the monthly wage before overtime and allowances.",
        ])},
        {"page_no": 2, "text": "\n\n".join([
            "Overtime work is paid at the rate of one and a half "
            "times the ordinary rate for overtime.",
            "Other cash payments: a transport allowance may be paid.",
            "Payment in kind: accommodation is provided, valued at "
            "the amount stated in the offer letter.",
            "Remuneration will be paid monthly in arrears.",
            "Deductions may be made for salary advances.",
            "Leave: annual leave, sick leave, and maternity and "
            "family responsibility leave as applicable.",
            "Either party may terminate employment on one month's "
            "written notice.",
            "A sectoral determination and bargaining council "
            "determination cover the employer's business.",
            "Any period of employment with a previous employer "
            "counts towards the period of employment.",
            "Other documents that form part of this contract are "
            "listed in Annexure A; a copy of each may be obtained "
            "at the employer's office.",
            "Disciplinary rules are in the separate Disciplinary "
            "Code and the Code of Conduct policy.",
            "The first three months are a probation period.",
        ])},
    ],
    "warnings": [],
    "is_scan_suspected": False,
}


def _by_rule(findings):
    return {f["rule_id"]: f for f in findings}


def _particular_findings(findings):
    return [f for f in findings
            if f["rule_id"].startswith("contracts:bcea_s29_")]


# --- classify_clauses: locators, flags -------------------------------------

def test_classify_locators_known_page_and_paragraph():
    cands = classify_clauses(EXTRACT)
    place = [c for c in cands if c["category"] == "place_of_work"]
    assert len(place) == 1
    assert place[0]["page_no"] == 1
    assert place[0]["paragraph_index"] == 1
    assert place[0]["paragraph_no"] == 2
    assert place[0]["locator"] == "p.1 para 2"
    assert "Cape Town warehouse" in place[0]["text"]

    probation = [c for c in cands if c["category"] == "probation"]
    assert probation[0]["page_no"] == 1
    assert probation[0]["paragraph_index"] == 2

    pay = [c for c in cands if c["category"] == "remuneration_wage_rate"]
    assert pay[0]["page_no"] == 2
    assert pay[0]["paragraph_index"] == 0
    assert pay[0]["has_monetary_amount_or_rate"] is True
    assert pay[0]["basic_pay_phrase_present"] is True

    notice = [c for c in cands if c["category"] == "notice_termination"]
    assert notice[0]["page_no"] == 2
    assert notice[0]["paragraph_index"] == 1


def test_every_candidate_marked_candidate_unconfirmed():
    for extract in (EXTRACT, MINIMAL, FULL):
        cands = classify_clauses(extract)
        assert cands
        assert all(c["confidence"] == "candidate_unconfirmed"
                   for c in cands)
        assert all(c["locator"] == f"p.{c['page_no']} para "
               f"{c['paragraph_no']}" for c in cands)


def test_classify_accepts_plain_text():
    text = ("The place of work is the warehouse.\n\n"
            "Deductions may be made for advances.")
    cands = classify_clauses(text)
    cats = {c["category"] for c in cands}
    assert "place_of_work" in cats and "deductions" in cats
    assert all(c["page_no"] == 1 for c in cands)
    # Line-only plain text (no blank lines) also splits per line.
    cands2 = classify_clauses("The place of work is the warehouse.\n"
                              "Probation applies for three months.")
    cats2 = {c["category"] for c in cands2}
    assert "place_of_work" in cats2 and "probation" in cats2


def test_classify_deterministic_and_ordered():
    a = classify_clauses(FULL)
    b = classify_clauses(FULL)
    assert a == b
    keys = [(c["page_no"], c["paragraph_index"]) for c in a]
    assert keys == sorted(keys)


def test_classify_full_synthetic_coverage():
    cats = {c["category"] for c in classify_clauses(FULL)}
    for expected in (
            "parties_employer_employee", "job_title_duties",
            "place_of_work", "start_date", "working_hours",
            "remuneration_wage_rate", "basic_pay_definition",
            "overtime_rate", "other_cash_payments", "payment_in_kind",
            "pay_frequency", "deductions", "leave", "leave_annual",
            "leave_sick", "leave_maternity_family", "notice_termination",
            "council_sectoral_determination", "prior_service",
            "other_documents_list", "disciplinary_rules_reference",
            "probation"):
        assert expected in cats, expected


# --- audit_contract: with / without clauses --------------------------------

def test_audit_full_contract_all_particulars_manual_review_not_cleared():
    findings = audit_contract(FULL, {})
    particulars = _particular_findings(findings)
    assert len(particulars) == 16
    # A keyword hit is never a compliance clearance.
    assert all(f["status"] == "manual_review" for f in particulars)
    assert not any(f["status"] == "no_issue_in_scope" for f in findings)
    assert all("candidate_unconfirmed" in f["explanation_plain"]
               for f in particulars)


def test_audit_minimal_missing_is_potential_concern_with_exact_phrase():
    findings = audit_contract(MINIMAL, {})
    by_rule = _by_rule(findings)
    place = by_rule["contracts:bcea_s29_1_c"]
    assert place["status"] == "manual_review"  # candidate found
    for letter in "defghijklmnop":
        pass  # explicit checks below (keeps intent readable)
    for rid in ("contracts:bcea_s29_1_d", "contracts:bcea_s29_1_e",
                "contracts:bcea_s29_1_f", "contracts:bcea_s29_1_g",
                "contracts:bcea_s29_1_h", "contracts:bcea_s29_1_i",
                "contracts:bcea_s29_1_j", "contracts:bcea_s29_1_k",
                "contracts:bcea_s29_1_l", "contracts:bcea_s29_1_m",
                "contracts:bcea_s29_1_n", "contracts:bcea_s29_1_o",
                "contracts:bcea_s29_1_p"):
        f = by_rule[rid]
        assert f["status"] == "potential_concern", rid
        assert ("not found in extracted text \u2014 confirm manually, "
                "scanned pages excluded") in f["explanation_plain"]
        assert f["missing"]


def test_audit_scanned_missing_is_unknown_not_absent_compliant():
    scanned = copy.deepcopy(MINIMAL)
    scanned["is_scan_suspected"] = True
    scanned["warnings"] = ["page 2 suspected scan: little text"]
    findings = audit_contract(scanned, {})
    by_rule = _by_rule(findings)
    missing = by_rule["contracts:bcea_s29_1_l"]
    assert missing["status"] == "unknown"
    assert "scanned pages excluded" in missing["explanation_plain"]
    assert "cannot be concluded" in missing["explanation_plain"]
    # Nothing missing-with-scan may be potential_concern or cleared.
    assert not any(f["status"] == "potential_concern" for f in findings)
    assert not any(f["status"] == "no_issue_in_scope" for f in findings)
    # The found place-of-work candidate is still only manual_review.
    assert by_rule["contracts:bcea_s29_1_c"]["status"] == "manual_review"


def test_audit_scan_warning_and_page_flag_also_unknown():
    by_warning = copy.deepcopy(MINIMAL)
    by_warning["warnings"] = ["Possible scanned page detected"]
    by_warning.pop("is_scan_suspected")
    f = _by_rule(audit_contract(by_warning, {}))
    assert f["contracts:bcea_s29_1_l"]["status"] == "unknown"

    by_page = copy.deepcopy(MINIMAL)
    by_page["pages"][0]["is_scan_suspected"] = True
    f2 = _by_rule(audit_contract(by_page, {}))
    assert f2["contracts:bcea_s29_1_l"]["status"] == "unknown"


def test_audit_plain_text_and_empty_extract():
    findings = audit_contract("The place of work is the warehouse.", {})
    by_rule = _by_rule(findings)
    assert by_rule["contracts:bcea_s29_1_c"]["status"] == "manual_review"
    assert by_rule["contracts:bcea_s29_1_e"]["status"] == "potential_concern"

    empty = audit_contract({"pages": [], "warnings": []}, {})
    assert empty
    assert all(f["status"] == "unknown" for f in empty)
    assert all(f["missing"] for f in empty)


def test_audit_citations_are_s29_not_s31_and_locator_present():
    findings = audit_contract(MINIMAL, {})
    for f in _particular_findings(findings):
        assert f["source_refs"], f["rule_id"]
        ref = f["source_refs"][0]
        assert ref["source_id"] == "BCEA-75-1997"
        assert ref["section"].startswith("BCEA s29(1)(")
        assert "18491" in ref["locator"]
        assert "printed p.28" in ref["locator"]
        assert "s31" not in ref["section"]
    # Classify-only extras: no fabricated citation.
    by_rule = _by_rule(findings)
    for rid in ("contracts:disciplinary_rules_reference_candidate",
                "contracts:probation_candidate"):
        assert by_rule[rid]["source_refs"] == []
        assert "unverified" in by_rule[rid]["inputs"]["verification"]


def test_audit_s28_exception_only_when_facts_state_it():
    findings = audit_contract(MINIMAL, {"employer_employee_count": 3})
    by_rule = _by_rule(findings)
    for rid in ("contracts:bcea_s29_1_n", "contracts:bcea_s29_1_o",
                "contracts:bcea_s29_1_p"):
        assert by_rule[rid]["status"] == "not_applicable", rid
        sections = [r["section"] for r in by_rule[rid]["source_refs"]]
        assert "BCEA s28(2)" in sections
    # Other missing particulars are unaffected by the exception facts.
    assert by_rule["contracts:bcea_s29_1_l"]["status"] == "potential_concern"

    findings2 = audit_contract(MINIMAL, {"is_domestic_worker": True})
    assert _by_rule(findings2)["contracts:bcea_s29_1_n"]["status"] == \
        "not_applicable"
    # Without exception facts, (n) is a normal potential_concern.
    assert _by_rule(audit_contract(MINIMAL, {}))[
        "contracts:bcea_s29_1_n"]["status"] == "potential_concern"


# --- pay cross-check delegation --------------------------------------------

def test_pay_hook_delegates_and_never_assesses_rate():
    # No rate facts -> no pay finding at all.
    plain = audit_contract(MINIMAL, {})
    assert not any("pay" in f["rule_id"] for f in plain)

    # Rate facts but no pay-module result -> unknown, missing result.
    with_rate = audit_contract(MINIMAL, {"hourly_rate": "30.23"})
    pay = [f for f in with_rate if f["rule_id"].endswith(
        "pay_amount_crosscheck_delegated")]
    assert len(pay) == 1
    assert pay[0]["status"] == "unknown"
    assert pay[0]["missing"] == ["pay_module_result"]
    assert pay[0]["source_refs"] == []
    assert "pay module" in pay[0]["explanation_plain"].lower()
    assert "does not reimplement" in pay[0]["explanation_plain"] or \
        "not re-assessed" in pay[0]["explanation_plain"]

    # Pay-module results supplied -> manual_review summarising them.
    supplied = [{"rule_id": "pay:nmw_check", "status": "manual_review"}]
    delegated = audit_contract(
        MINIMAL, {"hourly_rate": "30.23", "pay_module_results": supplied})
    pay2 = [f for f in delegated if f["rule_id"].endswith(
        "pay_amount_crosscheck_delegated")][0]
    assert pay2["status"] == "manual_review"
    assert "pay:nmw_check:manual_review" in \
        pay2["inputs"]["pay_module_results_supplied"]


# --- propose_amendment ------------------------------------------------------

def test_proposed_amendment_marks_draft_and_original_unchanged_dict():
    clause = {"category": "notice_termination",
              "text": "Either party may terminate on one month's notice.",
              "page_no": 2, "paragraph_index": 1}
    snapshot = copy.deepcopy(clause)
    proposal = propose_amendment(clause, "29(1)(m)")
    assert clause == snapshot  # original dict untouched
    assert "PROPOSED" in proposal and "UNREVIEWED" in proposal
    assert "EDITABLE" in proposal
    assert clause["text"] in proposal  # verbatim reference copy
    assert "unchanged" in proposal
    assert "[INSERT" in proposal


def test_proposed_amendment_original_string_unchanged_and_no_invention():
    original = "Salary is discussed with management."
    proposal = propose_amendment(original, "contracts:bcea_s29_1_f")
    assert original == "Salary is discussed with management."
    assert original in proposal
    assert "PROPOSED" in proposal and "UNREVIEWED" in proposal
    # No invented monetary amount is smuggled into the template:
    # any "R <number>" in the proposal would be an invented amount.
    import re
    assert not re.search(r"\bR\s*\d", proposal)


def test_proposed_amendment_for_missing_clause_is_placeholder_only():
    proposal = propose_amendment(None, "29(1)(k)")
    assert "PROPOSED" in proposal and "UNREVIEWED" in proposal
    assert "Proposed new clause" in proposal
    assert "[INSERT" in proposal
    assert "Original clause" not in proposal


def test_audit_does_not_mutate_inputs():
    extract = copy.deepcopy(FULL)
    facts = {"hourly_rate": "30.23",
             "pay_module_results": [{"rule_id": "pay:x",
                                     "status": "unknown"}]}
    e_snap, f_snap = copy.deepcopy(extract), copy.deepcopy(facts)
    audit_contract(extract, facts)
    classify_clauses(extract)
    assert extract == e_snap and facts == f_snap
