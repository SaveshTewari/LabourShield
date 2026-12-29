"""Agent 8 grievance tests: intake, escalation, conflict, visibility."""
import re
from datetime import date

import pytest

from app.core.findings import STATUSES
from app.modules.grievances.grievances import (
    HARASSMENT_ESCALATION_REMEDIATION,
    assess_grievance,
    can_view,
    intake_grievance,
    record_resolution_step,
    record_response,
)


def base(**overrides):
    data = {
        "complainant_ref": "E-101",
        "respondent_ref": "E-202",
        "allegation_summary": "Workload allocation dispute (synthetic).",
        "allegation_categories": ["working_conditions"],
        "conflict_of_interest": False,
        "response_recorded": True,
    }
    data.update(overrides)
    return data


def statuses(findings, rule_id):
    return [f["status"] for f in findings if f["rule_id"] == rule_id]


# --- intake defaults -------------------------------------------------------

def test_sensitive_and_confidential_default_true_for_grievance():
    case = intake_grievance(base())
    assert case["kind"] == "grievance"
    assert case["sensitive"] is True
    assert case["confidential"] is True
    assert case["role_restricted"] is True


def test_confidential_defaults_true_even_when_omitted_minimal_input():
    case = intake_grievance({"complainant_ref": "E-1", "respondent_ref": "E-2"})
    assert case["confidential"] is True
    assert case["sensitive"] is True


def test_refs_and_retaliation_note_recorded():
    case = intake_grievance(base())
    assert case["complainant_ref"] == "E-101"
    assert case["respondent_ref"] == "E-202"
    assert case["protection_against_retaliation_note"]
    assert "retaliated against" in case["protection_against_retaliation_note"]
    assert case["retaliation_protection_recorded"] is True


def test_custom_retaliation_note_kept():
    case = intake_grievance(base(protection_against_retaliation_note="Custom note."))
    assert case["protection_against_retaliation_note"] == "Custom note."


def test_steps_and_response_flag_normalised():
    case = intake_grievance(base(steps=[{"date": date(2026, 12, 1), "action": "Intake call"}]))
    assert case["steps"] == [{
        "date": "2026-12-01", "action": "Intake call", "step": "Intake call",
        "status": "", "note": "",
    }]
    assert case["response_recorded"] is True


def test_missing_refs_recorded_as_missing_not_cleared():
    case = intake_grievance({"allegation_categories": ["working_conditions"]})
    assert case["missing"] == ["complainant", "respondent"]
    assert case["warnings"]


# --- forbidden data rejection ----------------------------------------------

@pytest.mark.parametrize("payload", [
    {"complainant_ref": "1234567890123"},
    {"allegation_summary": "Contact me on 1234567890123 please"},
    {"respondent_ref": "E-2", "steps": [{"date": "2026-12-01", "action": "ref 1234567890123"}]},
    {"id_number": "E-9"},
    {"complainant_ref": "E-1", "medical_note": "fit note supplied"},
    {"allegation_summary": "diagnosis attached"},
    {"allegation_summary": "ongoing treatment plan"},
])
def test_id_and_medical_input_rejected_with_warning(payload):
    with pytest.raises(ValueError, match=r"Rejected|Warning"):
        intake_grievance({**base(), **payload})


def test_minimal_refs_accepted():
    case = intake_grievance(base(complainant_ref="E-101", respondent_ref="MGR-07"))
    assert case["complainant_ref"] == "E-101"
    assert case["respondent_ref"] == "MGR-07"


# --- assessment: harassment/discrimination escalation ------------------------

def test_harassment_escalation_is_mandatory_manual_review():
    case = intake_grievance(base(allegation_categories=["harassment"]))
    findings = assess_grievance(case)
    esc = [f for f in findings if f["rule_id"] == "GRV-HARASSMENT-ESCALATION"]
    assert len(esc) == 1
    assert esc[0]["status"] == "manual_review"
    assert esc[0]["remediation"] == HARASSMENT_ESCALATION_REMEDIATION
    assert esc[0]["remediation"] == (
        "refer to qualified HR/IR professional immediately; "
        "do not investigate beyond safety needs in this tool"
    )
    assert esc[0]["source_refs"][0]["locator"].startswith("https://www.gov.za/")
    assert statuses(findings, "GRV-HARASSMENT-ESCALATION") == ["manual_review"]


def test_discrimination_escalation_is_mandatory_manual_review():
    case = intake_grievance(base(allegation_categories=["discrimination"]))
    findings = assess_grievance(case)
    assert statuses(findings, "GRV-DISCRIMINATION-ESCALATION") == ["manual_review"]


def test_harassment_in_handbuilt_case_also_escalates():
    findings = assess_grievance({"kind": "grievance", "sensitive": True,
                                   "category": "sexual harassment",
                                   "conflict_of_interest": False,
                                   "response_recorded": True})
    assert statuses(findings, "GRV-HARASSMENT-ESCALATION") == ["manual_review"]


def test_no_outcome_or_guilt_findings():
    case = intake_grievance(base(allegation_categories=["harassment", "discrimination"]))
    for f in assess_grievance(case):
        assert f["status"] != "supported_finding"
        text = (f["explanation_plain"] + " " + (f["remediation"] or "")).lower()
        for forbidden in ("guilty", "perpetrator", "misconduct occurred",
                          "harassment occurred", "discrimination occurred"):
            assert forbidden not in text


# --- assessment: conflict of interest ----------------------------------------

def test_conflict_flag_true_unresolved_is_potential_concern():
    case = intake_grievance(base(conflict_of_interest=True))
    assert case["conflict_of_interest"] is True
    assert case["conflict_of_interest_unresolved"] is True
    assert statuses(assess_grievance(case), "GRV-CONFLICT-OF-INTEREST") == ["potential_concern"]


def test_conflict_dict_resolved_is_not_potential_concern():
    case = intake_grievance(base(
        conflict_of_interest={"flag": True, "resolved": True, "note": "Reassigned."}))
    assert case["conflict_of_interest_unresolved"] is False
    assert "GRV-CONFLICT-OF-INTEREST" not in [f["rule_id"] for f in assess_grievance(case)]


def test_conflict_missing_is_unknown_not_assumed_clear():
    case = intake_grievance({"complainant_ref": "E-1", "respondent_ref": "E-2",
                             "response_recorded": True})
    assert case["conflict_of_interest_recorded"] is False
    assert statuses(assess_grievance(case), "GRV-CONFLICT-UNKNOWN") == ["unknown"]


def test_no_conflict_recorded_gives_no_conflict_finding():
    case = intake_grievance(base(conflict_of_interest=False))
    ids = [f["rule_id"] for f in assess_grievance(case)]
    assert "GRV-CONFLICT-OF-INTEREST" not in ids
    assert "GRV-CONFLICT-UNKNOWN" not in ids


# --- assessment: response missing ---------------------------------------------

def test_response_missing_is_unknown():
    case = intake_grievance(base(response_recorded=False))
    assert statuses(assess_grievance(case), "GRV-RESPONSE-MISSING") == ["unknown"]


def test_response_missing_when_omitted():
    data = base()
    del data["response_recorded"]
    case = intake_grievance(data)
    assert case["response_recorded"] is False
    assert statuses(assess_grievance(case), "GRV-RESPONSE-MISSING") == ["unknown"]


def test_clean_case_has_no_findings():
    # No harassment/discrimination, conflict recorded as none, response recorded.
    assert assess_grievance(intake_grievance(base())) == []


def test_all_findings_use_contract_statuses_and_shape():
    case = intake_grievance({"complainant_ref": "E-1", "respondent_ref": "E-2",
                             "allegation_categories": ["harassment"]})
    for f in assess_grievance(case):
        assert f["status"] in STATUSES
        assert set(f) == {"rule_id", "rule_version", "status", "explanation_plain",
                          "source_refs", "inputs", "missing", "conflicts", "remediation"}


# --- no forced mediation -------------------------------------------------------

def test_no_forced_mediation_in_recommendations():
    cases = [
        intake_grievance(base(allegation_categories=["harassment"])),
        intake_grievance(base(conflict_of_interest=True, response_recorded=False)),
        intake_grievance(base(response_recorded=False)),
    ]
    forbidden = re.compile(
        r"recommend\w*\s+mediation|must\s+mediate|forced\s+mediation|"
        r"refer\w*\s+.*mediation|mediation\s+(is\s+)?(required|mandatory)",
        re.IGNORECASE)
    for case in cases:
        for f in assess_grievance(case):
            assert "mediation" not in (f["remediation"] or "").lower()
            assert not forbidden.search(f["explanation_plain"])


# --- visibility ------------------------------------------------------------------

def test_manager_denied_sensitive_grievance_owner_and_ir_allowed():
    case = intake_grievance(base())
    assert can_view(case, "manager") is False
    assert can_view(case, "owner") is True
    assert can_view(case, "ir_practitioner") is True
    assert can_view(case, "employee") is False
    assert can_view(case, "") is False


def test_role_spelling_variants_normalised():
    case = intake_grievance(base())
    assert can_view(case, "IR Practitioner") is True
    assert can_view(case, "Owner") is True


def test_non_grievance_non_sensitive_visible_to_manager():
    case = {"kind": "note", "sensitive": False}
    assert can_view(case, "manager") is True
    assert can_view(case, "owner") is True


def test_can_view_fails_closed_on_bad_case():
    assert can_view(None, "owner") is False
    assert can_view({}, "manager") is False  # missing kind defaults to grievance


# --- resolution tracking helpers ---------------------------------------------------

def test_record_step_and_response_do_not_mutate_original():
    case = intake_grievance(base(response_recorded=False))
    stepped = record_resolution_step(case, {"date": "2026-12-05", "action": "Response sought"})
    assert case["steps"] == []
    assert stepped["steps"][0]["date"] == "2026-12-05"
    responded = record_response(stepped, note="Response received.")
    assert responded["response_recorded"] is True
    assert "GRV-RESPONSE-MISSING" not in [f["rule_id"] for f in assess_grievance(responded)]


def test_record_step_rejects_id_numbers():
    case = intake_grievance(base())
    with pytest.raises(ValueError):
        record_resolution_step(case, {"date": "2026-12-05", "action": "1234567890123"})
