"""Grievance intake, escalation-only assessment and visibility predicate.

Prototype, synthetic data only. Pure functions: no I/O, no clock, no DB.
This module never makes an outcome finding about whether an allegation
occurred, and never recommends a resolution route (including mediation).
See README.md in this directory for limits, especially prototype
single-user limits and the scope of the harassment guidance.
"""
from __future__ import annotations

import copy
import re
import unicodedata
from datetime import date, datetime

from app.core.findings import finding

RULE_VERSION = "0.2.0"

HARASSMENT_ESCALATION_REMEDIATION = (
    "refer to qualified HR/IR professional immediately; "
    "do not investigate beyond safety needs in this tool"
)

RETALIATION_PROTECTION_NOTE = (
    "Recorded: no one may be retaliated against for raising this grievance "
    "or taking part in it. Record any alleged retaliation as a new sensitive "
    "case and escalate it for qualified review."
)

ALLOWED_SENSITIVE_ROLES = frozenset({"owner", "ir_practitioner"})
_KNOWN_ROLES = frozenset({"owner", "ir_practitioner", "manager"})
HARASSMENT_CODE_SOURCE_REF = {
    "source_id": "EEA-Harassment-Code-Gazette-46056.pdf",
    "section": "GN R1890, effective 18 March 2022, items 10–11 (pp. 38–44), procedural guidance",
    "locator": (
        "https://www.gov.za/documents/notices/employment-equity-act-"
        "code-good-practice-prevention-and-elimination-harassment"
    ),
}
_SPEC_REF = {
    "source_id": "labour-shield-spec",
    "section": "section 4 (grievance) and section 6 (sensitive handling)",
    "locator": "Labour_Shield_Master_Build_Spec.md",
}

# Categories are controlled choices in both forms. Do not exempt arbitrary
# category values, legacy inputs, nested notes or keys from the privacy check.
CATEGORIES = frozenset({
    "general", "harassment", "discrimination", "bullying", "unfair_treatment", "other",
})
_SA_ID_RE = re.compile(r"\d(?:[\s.-]*\d){12}")
_FORBIDDEN_FIELD = re.compile(
    r"\b(?:sa id|id ?(?:number|no)|identity number|passport number|health (?:records?|data)|"
    r"medical\w*|hospital\w*|treatment\w*|doctor\w*|mental ?health|sick ?leave|clinical|medication)\b"
)
_CLINICAL = re.compile(
    r"\b(?:diagnos\w*|prognos\w*|prescri\w*|medication\w*|dos(?:e|age)s?|"
    r"therap(?:y|ies|eutic)|symptoms?|illness(?:es)?|diseases?|depression|"
    r"bipolar|diabet\w*|epilepsy|asthma|cancer|hiv|psychiatric|"
    r"health conditions?|sick leave(?! (?:polic(?:y|ies)|procedures?|rules?|administration|guidelines?|entitlements?|process(?:es)?)\b)|treated for|under medical|medically managed|"
    r"medical(?:record|condition|history)\w*|hospitali[sz]\w*|inpatient|outpatient|"
    r"medical aid (?:membership |member |policy )?(?:no|id|number)|"
    r"(?:test|lab|scan) results?|(?:patient|health|clinical) (?:id|numbers?|records?|files?|notes?|data|history)|"
    r"(?:medical|clinical) (?:records?(?! (?:clerk|officer|department|team)\b)|"
    r"reports?|conditions?|certificates?|notes?|files?|summar(?:y|ies)|"
    r"data|details?|history|information|tests?|results?|problems?|issues?|treatment|leave|appointments?|care)|"
    r"mental health(?! (?:awareness|policy|stigma|support)\b)"
    r"(?! (?:disability )?(?:related )?(?:harassment|discrimination|accommodation)\b)|"
    r"(?:my|his|her|their) (?:mental health|doctor|treatment for)|"
    r"doctor (?:s )?(?:notes?|reports?|certificates?)|"
    r"treatment (?:plans?|records?|details?|regimen|history|course|started|includes?)|"
    r"(?:receiv\w*|undergo\w*|underwent|ongoing|taking|needs?|requires?|on) (?:regular |daily |weekly )?treatment|"
    r"(?:admit\w*|admission|discharg\w*|treated|stayed|patient) (?:\w+ ){0,4}hospital|"
    r"hospital (?:admissions?(?! (?:desk|clerk|officer|department|team)\b)|"
    r"discharge\w*|stay|records?|reports?|treatment|appointments?|numbers?|files?|patient|visits?))\b"
    r"|\b\d+ *(?:mg|mcg|ml)\b"
)
# An employment qualifier changes the meaning of "treatment for/with".
# Keep scanning the rest of the same field for clinical facts.
_WORKPLACE_TREATMENT = re.compile(
    r"\b(?:unfair|fair|equal|unequal|poor|preferential|different|differential|adverse|"
    r"discriminatory|hostile|inconsistent|special|bad|water|waste) treatment\b"
)
_TREATMENT_DETAIL = re.compile(r"\btreatment (?:for|with)\b")
_CLINICAL_LABEL = re.compile(r"(?:\b(?:medical|mental health)|^\s*treatment)\s*[:=]")
_PRIVACY_ERROR = (
    "Rejected. Use minimal synthetic references and workplace facts only. "
    "Leave out ID numbers, diagnoses, clinical records and treatment details."
)

_REF_ALIASES = {
    "complainant": ("complainant_ref", "complainant_person_ref", "complainant"),
    "respondent": ("respondent_ref", "respondent_person_ref", "respondent"),
}
_CATEGORY_KEYS = (
    "allegation_categories", "allegation_category", "categories", "category",
    "allegation_type", "allegation_types", "grievance_category",
)
_RESPONSE_KEYS = (
    "response_recorded", "employee_response_recorded",
    "complainant_response_recorded",
)


class GrievancePrivacyError(ValueError):
    """A grievance field is unsuitable for storage or display."""


def check_grievance_input(value, *, field_name=False) -> None:
    """Screen structured input recursively. This is a heuristic, not a classifier."""
    if isinstance(value, dict):
        for key, item in value.items():
            check_grievance_input(key, field_name=True)
            if (key in _CATEGORY_KEYS and isinstance(item, str)
                    and _normalise_category_token(item) in CATEGORIES):
                continue
            check_grievance_input(item)
    elif isinstance(value, (list, tuple, set)):
        for item in value:
            check_grievance_input(item)
    elif isinstance(value, (str, int, float)):
        text = unicodedata.normalize("NFKC", str(value)).casefold()
        text = "".join(ch for ch in text if unicodedata.category(ch) != "Cf")
        words = re.sub(r"[\W_]+", " ", text).strip()
        if (_SA_ID_RE.search(text) or _CLINICAL_LABEL.search(text)
                or _CLINICAL.search(words)
                or _TREATMENT_DETAIL.search(_WORKPLACE_TREATMENT.sub("", words))
                or (field_name and _FORBIDDEN_FIELD.search(words))):
            # Never interpolate a matched fragment or an untrusted field name.
            raise GrievancePrivacyError(_PRIVACY_ERROR)


def _first_present(data: dict, keys):
    for key in keys:
        if key in data and data[key] is not None:
            return data[key], True
    return None, False


def _normalise_ref(value, field: str):
    if value is None:
        return None
    if isinstance(value, dict):
        for key in ("ref", "person_ref", "reference"):
            if value.get(key) is not None:
                return _normalise_ref(value[key], field)
        raise ValueError(f"'{field}' must be a minimal ref string, not an object.")
    text = str(value).strip()
    return text or None


def _normalise_category_token(token) -> str:
    return re.sub(r"[\s\-]+", "_", str(token).strip().lower())


def _categories_from(container) -> list:
    categories = []
    if not isinstance(container, dict):
        return categories
    for key in _CATEGORY_KEYS:
        raw = container.get(key)
        if raw is None:
            continue
        values = raw if isinstance(raw, (list, tuple, set)) else [raw]
        for value in values:
            token = _normalise_category_token(value)
            if token and token not in categories:
                categories.append(token)
    for key, token in (("alleges_harassment", "harassment"),
                       ("harassment_alleged", "harassment"),
                       ("alleges_discrimination", "discrimination"),
                       ("discrimination_alleged", "discrimination")):
        if container.get(key) is True and token not in categories:
            categories.append(token)
    allegations = container.get("allegations")
    if isinstance(allegations, (list, tuple)):
        for item in allegations:
            if isinstance(item, dict):
                categories.extend(_categories_from(item))
            elif isinstance(item, str):
                token = _normalise_category_token(item)
                if token and token not in categories:
                    categories.append(token)
    return categories


def _iso_date(value):
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.date().isoformat()
    if isinstance(value, date):
        return value.isoformat()
    return str(value).strip() or None


def _parse_conflict(data: dict):
    """Return (declared, resolved, recorded, note). Missing != False."""
    raw, present = _first_present(
        data, ("conflict_of_interest", "conflict_flag", "has_conflict_of_interest"))
    if not present:
        return None, None, False, ""
    if isinstance(raw, dict):
        declared = raw.get("flag", raw.get("declared", raw.get("conflict")))
        resolved = raw.get("resolved")
        note = str(raw.get("note", "") or "")
        if declared is None:
            return None, None, False, note
        return bool(declared), (bool(resolved) if resolved is not None else None), True, note
    resolved_raw, _ = _first_present(
        data, ("conflict_of_interest_resolved", "conflict_resolved"))
    return (bool(raw), (bool(resolved_raw) if resolved_raw is not None else None),
            True, str(data.get("conflict_of_interest_note", "") or ""))


def _conflict_state(case: dict):
    """Tolerant reader for assess_grievance (bool or dict shapes)."""
    if case.get("conflict_of_interest_recorded") is False:
        return None, None, False
    declared, resolved, recorded, _note = _parse_conflict(case)
    if declared is None:
        return None, None, False
    return declared, resolved, recorded


def _response_recorded(case: dict) -> bool:
    for key in _RESPONSE_KEYS:
        if case.get(key) is True:
            return True
    return False


def _normalise_steps(raw_steps, warnings: list) -> list:
    if raw_steps is None:
        return []
    if not isinstance(raw_steps, (list, tuple)):
        raise ValueError("'steps' must be a list of step objects.")
    steps = []
    for index, raw in enumerate(raw_steps):
        if not isinstance(raw, dict):
            raise ValueError(f"steps[{index}] must be an object with a date.")
        step_date = _iso_date(raw.get("date", raw.get("step_date")))
        if step_date is None:
            warnings.append(f"steps[{index}] has no date; add a date or remove the step.")
        action = str(raw.get("action", raw.get("step", raw.get("description", ""))) or "")
        steps.append({
            "date": step_date,
            "action": action,
            "step": action,
            "status": str(raw.get("status", "") or ""),
            "note": str(raw.get("note", "") or ""),
        })
    return steps


def intake_grievance(data: dict) -> dict:
    """Validate grievance input into a case dict.

    Raises ValueError (with a warning in the message) if the input contains
    an ID pattern, prohibited field or clinical detail indicator, including nested
    steps. Missing complainant/respondent refs are recorded in ``missing``
    with warnings rather than being silently treated as cleared.
    """
    if not isinstance(data, dict):
        raise TypeError("intake_grievance expects a dict of grievance fields.")
    check_grievance_input(data)

    warnings: list = []
    missing: list = []

    kind_raw = data.get("kind", "grievance")
    kind = str(kind_raw).strip().lower() or "grievance"
    is_grievance = kind == "grievance"

    if "confidential" in data and data["confidential"] is not None:
        confidential = bool(data["confidential"])
    else:
        confidential = True if is_grievance else False
    sensitive = True if is_grievance else bool(data.get("sensitive", False))

    refs = {}
    for field, aliases in _REF_ALIASES.items():
        raw, present = _first_present(data, aliases)
        refs[field] = _normalise_ref(raw, field) if present else None
        if refs[field] is None:
            missing.append(field)
            warnings.append(f"No {field} ref supplied; record a minimal ref (e.g. 'E-104').")

    summary_raw, _ = _first_present(
        data, ("allegation_summary", "description", "summary", "narrative"))
    allegation_summary = str(summary_raw or "").strip()

    categories = _categories_from(data)

    declared, resolved, recorded, conflict_note = _parse_conflict(data)
    if not recorded:
        warnings.append("Conflict of interest not recorded; missing is not 'no conflict'.")
    conflict_of_interest = bool(declared)
    conflict_resolved = True if declared is False else resolved
    conflict_unresolved = bool(conflict_of_interest and conflict_resolved is not True)

    retaliation_note = str(
        data.get("protection_against_retaliation_note",
                 data.get("retaliation_protection_note", "")) or "").strip()
    if not retaliation_note:
        retaliation_note = RETALIATION_PROTECTION_NOTE

    response_raw, response_supplied = _first_present(data, _RESPONSE_KEYS)
    response_recorded = bool(response_raw) if response_supplied else False

    steps = _normalise_steps(data.get("steps"), warnings)

    case_ref_raw, _ = _first_present(data, ("case_ref", "case_id"))
    received_raw, _ = _first_present(data, ("received_date", "date_received"))

    return {
        "kind": kind,
        "confidential": confidential,
        "sensitive": sensitive,
        "case_ref": _normalise_ref(case_ref_raw, "case_ref") if case_ref_raw is not None else None,
        "received_date": _iso_date(received_raw),
        "complainant_ref": refs["complainant"],
        "respondent_ref": refs["respondent"],
        "allegation_summary": allegation_summary,
        "allegation_categories": categories,
        "conflict_of_interest": conflict_of_interest,
        "conflict_of_interest_recorded": recorded,
        "conflict_of_interest_resolved": conflict_resolved,
        "conflict_of_interest_unresolved": conflict_unresolved,
        "conflict_of_interest_note": conflict_note,
        "protection_against_retaliation_note": retaliation_note,
        "retaliation_protection_recorded": True,
        "response_recorded": response_recorded,
        "response_note": str(data.get("response_note", "") or ""),
        "steps": steps,
        "role_restricted": bool(sensitive),
        "access_control_implemented": bool(data.get("access_control_implemented", False)),
        "warnings": warnings,
        "missing": missing,
    }


def assess_grievance(case: dict) -> list:
    """Escalation/process findings only. Never an outcome finding."""
    if not isinstance(case, dict):
        raise TypeError("assess_grievance expects a case dict.")
    findings = []
    categories = _categories_from(case)
    category_text = ", ".join(categories) or "(none recorded)"

    if any("harassment" in token for token in categories):
        findings.append(finding(
            "GRV-HARASSMENT-ESCALATION", RULE_VERSION, "manual_review",
            "A harassment allegation is recorded (category as supplied; not "
            "investigated or proved by this tool, and no finding is made on "
            "whether it occurred). Escalate promptly for confidential handling, "
            "consultation and protective steps. Guard against retaliation.",
            source_refs=[dict(HARASSMENT_CODE_SOURCE_REF)],
            inputs={"allegation_categories": category_text, "sensitive": str(bool(case.get("sensitive")))},
            remediation=HARASSMENT_ESCALATION_REMEDIATION,
        ))
    if any("discrimination" in token for token in categories):
        findings.append(finding(
            "GRV-DISCRIMINATION-ESCALATION", RULE_VERSION, "manual_review",
            "A discrimination allegation is recorded (category as supplied; "
            "not investigated or proved by this tool, and no finding is made "
            "on whether it occurred). Escalation only.",
            source_refs=[dict(_SPEC_REF)],
            inputs={"allegation_categories": category_text, "sensitive": str(bool(case.get("sensitive")))},
            remediation=HARASSMENT_ESCALATION_REMEDIATION,
        ))

    declared, resolved, recorded = _conflict_state(case)
    if declared is True and resolved is not True:
        findings.append(finding(
            "GRV-CONFLICT-OF-INTEREST", RULE_VERSION, "potential_concern",
            "A conflict of interest is recorded as unresolved. Someone "
            "handling this grievance may be conflicted; no finding is made "
            "about any person.",
            source_refs=[dict(_SPEC_REF)],
            inputs={
                "conflict_of_interest": "True",
                "conflict_of_interest_resolved": str(resolved),
            },
            remediation=(
                "Record how the conflict is resolved before further steps: "
                "use a handler/reviewer with no conflict and note the "
                "arrangement on the case."
            ),
        ))
    elif declared is None or not recorded:
        findings.append(finding(
            "GRV-CONFLICT-UNKNOWN", RULE_VERSION, "unknown",
            "Whether anyone handling this grievance has a conflict of "
            "interest is not recorded. Missing information is not treated "
            "as 'no conflict'.",
            source_refs=[dict(_SPEC_REF)],
            inputs={},
            missing=["conflict_of_interest"],
            remediation="Record whether a conflict of interest exists and, if so, how it is resolved.",
        ))

    if not _response_recorded(case):
        findings.append(finding(
            "GRV-RESPONSE-MISSING", RULE_VERSION, "unknown",
            "No employee/complainant response is recorded. Missing "
            "information is not treated as an answer, and this case cannot "
            "be treated as cleared on that basis.",
            source_refs=[dict(_SPEC_REF)],
            inputs={"response_recorded": "False"},
            missing=["response_recorded"],
            remediation=(
                "Record the response, or record that it was sought and not "
                "provided, before relying on the account in this case."
            ),
        ))
    return findings


def _normalise_role(role) -> str:
    return re.sub(r"[\s\-]+", "_", str(role or "").strip().lower())


def can_view(case: dict, role) -> bool:
    """Fail-closed visibility predicate for grievance cases.

    Sensitive grievances are visible only to ``owner`` and
    ``ir_practitioner``; every other role (including ``manager``) is denied.
    This is a pure predicate only: it does not authenticate the caller and
    does not by itself enforce access in a running server. See README.md
    on prototype single-user limits.
    """
    if not isinstance(case, dict):
        return False
    role_norm = _normalise_role(role)
    kind = str(case.get("kind", "grievance") or "grievance").strip().lower()
    is_sensitive_grievance = bool(case.get("sensitive")) or kind == "grievance"
    if is_sensitive_grievance:
        return role_norm in ALLOWED_SENSITIVE_ROLES
    return role_norm in _KNOWN_ROLES


def record_resolution_step(case: dict, step: dict) -> dict:
    """Return a copy of ``case`` with one dated resolution step appended."""
    if not isinstance(case, dict):
        raise TypeError("record_resolution_step expects a case dict.")
    if not isinstance(step, dict):
        raise TypeError("record_resolution_step expects a step dict.")
    check_grievance_input(step)
    new_case = copy.deepcopy(case)
    warnings = list(new_case.get("warnings") or [])
    normalised = _normalise_steps([step], warnings)
    new_case["warnings"] = warnings
    steps = list(new_case.get("steps") or [])
    steps.extend(normalised)
    new_case["steps"] = steps
    return new_case


def record_response(case: dict, note: str = "") -> dict:
    """Return a copy of ``case`` with the response-recorded flag set."""
    if not isinstance(case, dict):
        raise TypeError("record_response expects a case dict.")
    check_grievance_input({"response_note": note})
    new_case = copy.deepcopy(case)
    new_case["response_recorded"] = True
    if note:
        new_case["response_note"] = str(note)
    return new_case
