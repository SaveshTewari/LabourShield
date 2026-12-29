"""Shared adapters for guided answers, saved facts and legacy case payloads."""
from app.core.findings import finding
from app.modules.ccma.workspace import capture_notice, review_notice
from app.modules.grievances.grievances import assess_grievance, intake_grievance
from app.rules import ccma_dates, dismissal

ALIASES = {
    "grievance_category": "category", "conflict": "conflict_of_interest",
    "notified": "notified_of_allegations", "opportunity": "opportunity_to_respond",
    "representation": "representation_offered", "language": "language_opportunity_recorded",
    "investigation": "investigation_held", "independent_dm": "decision_maker_independent",
    "sanction_consideration": "sanction_consideration_recorded",
    **ccma_dates.NOTICE_ALIASES,
}
UNRECORDED = (None, "", "unknown", "na")


def canonical(facts):
    """Fill absent names without discarding the original keys needed for conflict checks."""
    result = dict(facts)
    for source, target in ALIASES.items():
        if source in facts:
            result.setdefault(target, facts[source])
    return result


def current_facts(payload):
    """Ignore a superseded spelling only when the recorded edit accounts for it."""
    facts = dict(payload.get("facts") or {})
    for alias, key in ccma_dates.NOTICE_ALIASES.items():
        if alias not in facts or key not in facts:
            continue
        for edit in reversed(payload.get("corrections") or []):
            if key in edit["changes"]:
                before = edit["before"]
                if (alias in before and type(before[alias]) is type(facts[alias])
                        and before[alias] == facts[alias] and edit["changes"][key] == facts[key]):
                    del facts[alias]
                break
    return canonical(facts)


def answer(value):
    if isinstance(value, bool):
        return value
    if value in ("yes", "true"):
        return True
    if value in ("no", "false"):
        return False
    if value in UNRECORDED:
        return None
    raise ValueError("Choose yes, no, unknown or not applicable.")


def procedure(facts):
    values = {k: "na" if facts.get(k) == "na" else answer(facts.get(k)) for k, _ in dismissal._CHECKS}
    values["exceptional_circumstances"] = answer(facts.get("exceptional_circumstances"))
    if "dismissal_ground" in facts:
        raw_ground = facts.get("dismissal_ground")
        if raw_ground is None or (isinstance(raw_ground, str) and not raw_ground.strip()):
            values["dismissal_ground"] = "unknown"
        else:
            values["dismissal_ground"] = raw_ground
    return dismissal.assess_procedure(values)


def grievance(facts):
    fields = ("category", "complainant_ref", "respondent_ref", "conflict_of_interest",
              "description", "outcome_wanted", "immediate_safety", "other_text")
    data = {k: facts[k] for k in fields if facts.get(k) not in UNRECORDED}
    if data.get("category") == "other" and data.get("other_text"):
        # Preserve escalation for explicit other-category labels without copying
        # a narrative into the structured category or the finding trace.
        label = data["other_text"].casefold()
        data["alleges_harassment"] = "harassment" in label
        data["alleges_discrimination"] = "discrimination" in label
    conflict = data.get("conflict_of_interest")
    if isinstance(conflict, str) and conflict.strip().lower() in ("no", "none"):
        data["conflict_of_interest"] = False
    return assess_grievance(intake_grievance(data))


def notice_review(facts):
    """Only the reviewed display decision can release a date to a workflow."""
    facts = canonical(facts)
    conflicts = ccma_dates.notice_conflicts(facts)
    inputs = {k: v for k, v in facts.items() if v not in UNRECORDED
              and k not in conflicts and k not in ccma_dates.NOTICE_ALIASES}
    inputs["disputed_trigger"] = answer(inputs.get("disputed_trigger"))
    notice = capture_notice(inputs)
    raw, assessment = ccma_dates.assess_intake(facts if conflicts else notice)
    review = review_notice(notice, assessment)
    for item in review["findings"]:
        if item["rule_id"] == "ccma_workspace.disputed_trigger":
            item["inputs"]["recorded_answer"] = ("conflicting" if "disputed_trigger" in conflicts
                                                  else str(facts.get("disputed_trigger", "unrecorded")))
    if not review["deadline_display"]["deadline"]:
        raw = [f for f in raw if "deadline_tentative" not in f["inputs"]]
        if not any(f["status"] == "manual_review" for f in raw + review["findings"]):
            raw.append(finding("ccma:trigger_anchor", ccma_dates.RULE_VERSION, "manual_review",
                               "Manual review required before using a date. Check the notice and service information."))
    review["findings"] = raw + review["findings"]
    return review


def material_findings(kind, facts):
    facts = canonical(facts)
    if kind == "grievance":
        return grievance(facts)
    if kind == "ccma":
        return notice_review(facts)["findings"]
    findings = procedure(facts)
    if any(k in facts for k in ("event_date", "disputed_trigger", "service_date", "referral_type", "opportunity")):
        findings += notice_review(facts)["findings"]
    return findings
