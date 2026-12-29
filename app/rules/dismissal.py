"""Procedural-fairness checklist for misconduct dismissal (lead-implemented).

Application checklist based on the scanned Code of Practice: Dismissal,
Gazette 53294 (4 Sep 2025), data/sources/...53294....pdf:
- item 5(1): fair dismissal = fair reason + fair procedure.
- item 11(2): fair procedure = adequate and reasonable opportunity to respond.
- item 11(4): usually before dismissal the employee should be notified of
  allegations (preferably in writing), given reasonable time to prepare and
  make representations on allegation AND sanction, allowed a fellow-employee
  or trade-union representative, and where reasonably possible use a
  comfortable language. No fixed notice period is stated — none is coded.
- item 11(6): exceptional circumstances may justify departing from guidelines.
- items 9-10: sanction factors/consistency are decision-maker considerations;
  this module records whether they were considered, never recommends a sanction.
See the page map in the source registry. Professional validation is outstanding.
"""
from __future__ import annotations

from app.core.findings import finding

RULE_VERSION = "dismissal-procedure/1.1.1-icaf01"
_SRC = [{"source_id": "CODE-DISMISSAL-G53294-2025",
         "section": "Part C item 5(1), Part D items 9-11",
         "locator": "Gazette 53294 (4 Sep 2025): item 5(1) printed p.6 (PDF p.4), items 9-10 printed p.8 "
                    "(PDF p.6), item 11 printed p.9 (PDF p.7). Effective 4 September 2025; "
                    "application interpretation pending practitioner review."}]

DISMISSAL_GROUNDS = (
    ("misconduct", "Misconduct"),
    ("incapacity", "Incapacity (poor performance, ill-health, injury or probation)"),
    ("operational_requirements", "Operational requirements / retrenchment (LRA s189 / s189A)"),
    ("other_or_disputed", "Other or disputed ground (incl. possible LRA s187 / constructive dismissal)"),
)
_VALID_GROUNDS = {k for k, _ in DISMISSAL_GROUNDS}

_GROUND_GUIDANCE = {
    "incapacity": (
        "Dismissal ground recorded as incapacity (poor performance, ill-health, injury, "
        "incompatibility or probation). This misconduct checklist does NOT apply to incapacity "
        "or probation suitability dismissals. Under the Code of Practice: Dismissal (Gazette 53294, "
        "effective 4 September 2025), incapacity and probation require distinct guidance, evaluation, "
        "support or reasonable-accommodation inquiries (and probation dismissal disputes may attract "
        "compulsory CCMA con-arb under LRA s191(5A)(a)). Obtain qualified labour-law review."
    ),
    "operational_requirements": (
        "Dismissal ground recorded as operational requirements (retrenchment). This misconduct "
        "checklist does NOT apply to retrenchments. Operational-requirements dismissals are governed "
        "by LRA s189 (and s189A for large-scale retrenchments where statutory thresholds apply) and "
        "BCEA s41 severance considerations. Never pre-select employees before genuine consultation. "
        "Obtain qualified labour-law review."
    ),
    "other_or_disputed": (
        "Dismissal ground is recorded as another or disputed ground (such as suspected automatically "
        "unfair dismissal under LRA s187 — e.g. pregnancy, age, transfer-related s197/s187(1)(g), "
        "discrimination or protected disclosure — or constructive dismissal). This misconduct "
        "checklist does NOT apply. Automatically unfair dismissal disputes generally fall under "
        "exclusive Labour Court jurisdiction (LRA s191(5)(b)(i)) with higher statutory compensation "
        "caps (LRA s194(3)). Obtain urgent qualified legal review."
    ),
}

_CHECKS = [
    ("notified_of_allegations", "Code item 11(4)(a): notified of the allegations, preferably in writing"),
    ("opportunity_to_respond", "Code item 11(2): adequate and reasonable opportunity to respond (reasonable time to prepare and make representations, item 11(4)(b))"),
    ("representation_offered", "Code item 11(4)(c): allowed assistance of a fellow employee or trade union representative"),
    ("language_opportunity_recorded", "Code item 11(4)(d): where reasonably possible, opportunity to converse in a comfortable language"),
    ("investigation_held", "Code item 11(3): an investigation or enquiry appropriate to the circumstances (need not be formal)"),
    ("decision_maker_independent", "Separate record that the decision-maker was not the complainant/investigator (fairness record-keeping)"),
    ("sanction_consideration_recorded", "Code items 9-10: sanction factors and consistency recorded as considered (this tool never recommends a sanction)"),
]


def _normalise_ground(raw):
    if raw in (None, ""):
        return None
    val = str(raw).strip().lower()
    if val in ("unknown", "na"):
        return val
    if val in _VALID_GROUNDS:
        return val
    raise ValueError(
        "Choose a valid dismissal ground: misconduct, incapacity, "
        "operational_requirements, other_or_disputed, unknown or na."
    )


def assess_procedure(facts):
    """Return one Finding per checklist item plus an overall trace finding.

    If ``dismissal_ground`` is supplied and is outside misconduct scope
    (``incapacity``, ``operational_requirements``, ``other_or_disputed``),
    misconduct-specific checklist items are NOT applied indiscriminately; a
    scope-limitation ``manual_review`` finding is returned instead.
    If ``dismissal_ground`` is explicitly ``unknown`` or ``na``, misconduct items are
    recorded as gathered but overall status cannot clear as ``no_issue_in_scope``."""
    ground = _normalise_ground(facts.get("dismissal_ground"))
    findings = []
    if ground in _GROUND_GUIDANCE:
        findings.append(finding(
            "dismissal:ground_scope", RULE_VERSION, "manual_review",
            _GROUND_GUIDANCE[ground],
            source_refs=_SRC,
            inputs={"dismissal_ground": ground},
            remediation="Do not use the misconduct checklist for this ground. Obtain qualified "
                        "labour-law advice on the applicable procedure, forum and time limits."))
        findings.append(finding(
            "dismissal:procedure_overall", RULE_VERSION, "manual_review",
            "Misconduct procedural checklist not applied because the recorded dismissal ground "
            f"({ground}) is outside this tool's misconduct-only scope. This is not a finding of "
            "fairness, unfairness, guilt, or recommended sanction.",
            source_refs=_SRC,
            inputs={"dismissal_ground": ground, "items_recorded": "0", "items_total": "7",
                    "checklist_applied": "false"},
            remediation="Seek qualified review under the applicable legal framework for this ground."))
        return findings

    if ground in ("unknown", "na"):
        label = "not applicable" if ground == "na" else "unknown or unestablished"
        findings.append(finding(
            "dismissal:ground_scope", RULE_VERSION, "unknown",
            f"The dismissal ground is recorded as {label}. It cannot be treated as an "
            "established misconduct ground. Confirm whether the reason is misconduct, "
            "incapacity (including probation), operational requirements (s189/s189A) or "
            "another/disputed ground (including s187) before relying on this misconduct-only "
            "checklist.",
            source_refs=_SRC,
            inputs={"dismissal_ground": ground},
            missing=["dismissal_ground"],
            remediation="Establish the stated and disputed reason for dismissal (or confirm "
                        "whether a dismissal occurred) before relying on misconduct procedural checks."))
    elif ground == "misconduct":
        findings.append(finding(
            "dismissal:ground_scope", RULE_VERSION, "no_issue_in_scope",
            "Recorded dismissal ground is misconduct — within this checklist's procedural scope "
            "only. Substantive fairness, employee guilt, and sanction appropriateness are NOT "
            "assessed by this tool.",
            source_refs=_SRC,
            inputs={"dismissal_ground": "misconduct"}))

    missing_all = []
    if ground in ("unknown", "na"):
        missing_all.append("dismissal_ground")
    if facts.get("exceptional_circumstances") is True:
        findings.append(finding(
            "dismissal:exceptional_circumstances", RULE_VERSION, "manual_review",
            "Exceptional circumstances are recorded (Code item 11(6) allows departure from the "
            "guidelines where justified, but routine operational busyness does not automatically "
            "justify omitting core fairness steps and any departure must be justified if referred). "
            "Small-business flexibility is context-specific. Qualified review required; this tool "
            "draws no conclusion.",
            source_refs=_SRC))
    for key, label in _CHECKS:
        val = facts.get(key)
        if isinstance(val, str) and val == "na":
            findings.append(finding(
                f"dismissal:{key}", RULE_VERSION, "not_applicable",
                f"Recorded as not applicable: {label}. The reason/evidence reference should be kept on file.",
                source_refs=_SRC, inputs={key: "not_applicable"}))
            continue
        if val is None:
            missing_all.append(key)
            findings.append(finding(
                f"dismissal:{key}", RULE_VERSION, "unknown",
                f"Not recorded: {label}. Missing is never treated as done or not done.",
                source_refs=_SRC, missing=[key]))
        elif val is True:
            findings.append(finding(
                f"dismissal:{key}", RULE_VERSION, "no_issue_in_scope",
                f"Recorded as done: {label}. This records completeness only; it does not judge quality or guilt.",
                source_refs=_SRC, inputs={key: "true"}))
        else:
            findings.append(finding(
                f"dismissal:{key}", RULE_VERSION, "potential_concern",
                f"Recorded as NOT done: {label}. Obtain qualified review before proceeding.",
                source_refs=_SRC, inputs={key: "false"},
                remediation="Complete the step or record a justified reason, then recheck."))
    missing_items = [m for m in missing_all if m != "dismissal_ground"]
    overall_status = "unknown" if missing_all else (
        "potential_concern" if any(f["status"] == "potential_concern" for f in findings) else "no_issue_in_scope")
    overall_inputs = {"items_recorded": str(7 - len(missing_items)), "items_total": "7"}
    if ground is not None:
        overall_inputs["dismissal_ground"] = ground
    findings.append(finding(
        "dismissal:procedure_overall", RULE_VERSION, overall_status,
        "Procedural checklist completeness only (7 items): "
        f"{7 - len(missing_items)} recorded, {len(missing_items)} unknown. This is not a finding of guilt, "
        "not a sanction recommendation, not a determination of substantive fairness, and not a prediction "
        "of any dispute outcome.",
        source_refs=_SRC, missing=missing_all,
        inputs=overall_inputs))
    return findings
