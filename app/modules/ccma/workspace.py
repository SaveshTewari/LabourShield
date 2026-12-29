"""CCMA workspace: notice capture, administrative review, checklist.

Prototype only. Synthetic/administrative data only. This module never
computes legal deadlines, never decides forum or condonation, and has
no filing/submission function: any deadline shown comes verbatim from
a date assessment supplied by the caller (Agent 5, app/rules/
ccma_dates.py) and is labelled TENTATIVE unless that assessment says
verified. Missing values are recorded as None / "unknown", never
guessed or coerced to False/zero.
"""
from __future__ import annotations

import re
from collections.abc import Mapping
from datetime import date, datetime

from app.rules.ccma_dates import notice_conflicts

try:  # lead-owned contract; fallback keeps shape if used standalone
    from app.core.findings import finding as _contract_finding
except Exception:  # pragma: no cover - core is present in this repo
    _contract_finding = None

WORKSPACE_RULE_VERSION = "ccma_workspace/v1.1"

# Spec section 5 lists ccma.org.za / cmsonline.ccma.org.za as leads,
# but fetch verification failed here (transport/SSL error), so no link
# is enabled. Do not present these as verified official links.
OFFICIAL_LINKS: list[str] = []
OFFICIAL_LINKS_STATUS = "unverified"
OFFICIAL_LINKS_NOTE = (
    "Spec section 5 lists https://www.ccma.org.za/ and "
    "https://cmsonline.ccma.org.za/ as leads only. Fetch verification "
    "was attempted on 2026-12-15 and failed (transport/SSL error in "
    "this environment), so OFFICIAL_LINKS is intentionally empty and "
    "unverified. Verify the URLs directly before ever displaying them."
)

FORUM_CCMA = "ccma"
FORUM_BARGAINING_COUNCIL = "bargaining_council"
FORUM_UNKNOWN = "unknown"
FORUM_VALUES = (FORUM_CCMA, FORUM_BARGAINING_COUNCIL, FORUM_UNKNOWN)

__all__ = [
    "WORKSPACE_RULE_VERSION",
    "OFFICIAL_LINKS",
    "OFFICIAL_LINKS_STATUS",
    "OFFICIAL_LINKS_NOTE",
    "FORUM_CCMA",
    "FORUM_BARGAINING_COUNCIL",
    "FORUM_UNKNOWN",
    "FORUM_VALUES",
    "capture_notice",
    "review_notice",
    "admin_checklist",
    "checklist_summary",
]

_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")

_FORUM_ALIASES = {
    "ccma": FORUM_CCMA,
    "commission_for_conciliation_mediation_and_arbitration": FORUM_CCMA,
    "bargaining_council": FORUM_BARGAINING_COUNCIL,
    "unknown": FORUM_UNKNOWN,
}


def _finding(rule_id, status, explanation, inputs=None, missing=None,
             conflicts=None, remediation=None, source_refs=None):
    if _contract_finding is not None:
        return _contract_finding(
            rule_id, WORKSPACE_RULE_VERSION, status, explanation,
            source_refs=source_refs or [], inputs=inputs or {},
            missing=missing or [], conflicts=conflicts or [],
            remediation=remediation,
        )
    return {  # pragma: no cover - mirrors app/core/findings.py shape
        "rule_id": rule_id, "rule_version": WORKSPACE_RULE_VERSION,
        "status": status, "explanation_plain": explanation,
        "source_refs": source_refs or [], "inputs": inputs or {},
        "missing": missing or [], "conflicts": conflicts or [],
        "remediation": remediation,
    }


def _parse_date(value, field):
    """ISO YYYY-MM-DD string (or date) -> date; missing -> None."""
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    if isinstance(value, str):
        text = value.strip()
        if not text:
            return None
        if not _DATE_RE.match(text):
            raise ValueError(
                f"{field}: invalid ISO date {value!r} (expected YYYY-MM-DD)")
        try:
            return date.fromisoformat(text)
        except ValueError:
            raise ValueError(
                f"{field}: invalid ISO date {value!r} (expected YYYY-MM-DD)"
            ) from None
    raise ValueError(f"{field}: invalid date value {value!r} (expected ISO date string)")


def _parse_forum(value):
    field = "forum_question"
    if value is None:
        return FORUM_UNKNOWN
    if not isinstance(value, str):
        raise ValueError(f"{field}: invalid forum_question {value!r}")
    key = "_".join(value.strip().lower().replace("-", " ").split())
    if not key:
        return FORUM_UNKNOWN
    try:
        return _FORUM_ALIASES[key]
    except KeyError:
        raise ValueError(
            f"{field}: invalid forum_question {value!r} "
            f"(expected one of {', '.join(FORUM_VALUES)})"
        ) from None


def _parse_referral(value):
    if value is None:
        return None
    if not isinstance(value, str):
        raise ValueError(f"referral_type: invalid referral_type {value!r} (expected string)")
    text = value.strip()
    return text or None


def _parse_bool_or_unknown(value, field, unknown_value):
    """bool stays bool; 'unknown'/missing -> unknown_value; else error."""
    if value is None:
        return unknown_value
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        text = value.strip().lower()
        if text in ("", "unknown"):
            return unknown_value
        if text == "true":
            return True
        if text == "false":
            return False
    raise ValueError(f"{field}: invalid {field} {value!r} (expected true/false/unknown)")


def capture_notice(data):
    """Validate raw notice data into the canonical notice dict.

    Fields: forum_question ("ccma"|"bargaining_council"|"unknown",
    missing -> "unknown"), referral_type (str|None, preserved verbatim),
    event_date/service_date/received_date (date|None from ISO strings;
    missing -> None, never guessed), condonation_indicator
    (True|False|"unknown"; missing -> "unknown", never False),
    disputed_trigger (True|False|None; missing -> None, never False).
    Invalid dates/values raise ValueError naming the field. Unknown
    extra keys are ignored. Conflicting known spellings are rejected.
    """
    if not isinstance(data, Mapping):
        raise ValueError(f"data: capture_notice expects a dict, got {type(data).__name__}")
    if notice_conflicts(data):
        raise ValueError("Conflicting notice answers. Review the original information.")
    return {
        "forum_question": _parse_forum(data.get("forum_question")),
        "referral_type": _parse_referral(data.get("referral_type")),
        "event_date": _parse_date(data.get("event_date"), "event_date"),
        "service_date": _parse_date(data.get("service_date"), "service_date"),
        "received_date": _parse_date(data.get("received_date"), "received_date"),
        "condonation_indicator": _parse_bool_or_unknown(
            data.get("condonation_indicator"), "condonation_indicator", "unknown"),
        "disputed_trigger": _parse_bool_or_unknown(
            data.get("disputed_trigger"), "disputed_trigger", None),
    }


def _iso(value):
    return value.isoformat() if isinstance(value, date) else "not_recorded"


def _bool_input(value):
    if value is True:
        return "true"
    if value is False:
        return "false"
    return "unknown"


def _display_value(value):
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.date().isoformat()
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, str):
        text = value.strip()
        return text or None
    return str(value)


def _assessment_value(assessment, keys):
    """First present key, top-level then nested Finding-style inputs."""
    if not isinstance(assessment, Mapping):
        return None
    for key in keys:
        if assessment.get(key) is not None:
            return assessment.get(key)
    inputs = assessment.get("inputs")
    if isinstance(inputs, Mapping):
        for key in keys:
            if inputs.get(key) is not None:
                return inputs.get(key)
    return None


def _assessment_verified(assessment):
    """True only if the supplied assessment explicitly says verified."""
    if not isinstance(assessment, Mapping):
        return False
    for key in ("verified", "is_verified"):
        if isinstance(assessment.get(key), bool):
            return assessment[key]
    for key in ("status", "verification_status", "verification", "label", "labelled"):
        value = assessment.get(key)
        if isinstance(value, str):
            text = value.strip().lower()
            if "unverified" in text or "not_verified" in text or "not verified" in text:
                return False
            if "tentative" in text:
                return False
            if "verified" in text:
                return True
    return False


def admin_checklist(notice):
    """Administrative tasks derived from a captured notice.

    Each task is {title, done, source}. ``done`` means the capture step
    for that item is present (not legally verified): forum asserted,
    trigger date present and undisputed, service date present, referral
    type recorded. "Prepare index" and "Qualified review" are human
    steps and are always False here.
    """
    n = capture_notice(notice)
    forum_done = n["forum_question"] in (FORUM_CCMA, FORUM_BARGAINING_COUNCIL)
    trigger_done = n["event_date"] is not None and n["disputed_trigger"] is False
    if trigger_done:
        trigger_source = "notice.event_date and notice.disputed_trigger=false"
    elif n["event_date"] is None:
        trigger_source = "notice.event_date (missing)"
    elif n["disputed_trigger"] is True:
        trigger_source = "notice.event_date present but disputed_trigger=true"
    else:
        trigger_source = "notice.event_date present but disputed_trigger unknown"
    return [
        {"title": "Verify forum", "done": forum_done,
         "source": "notice.forum_question" if forum_done else "notice.forum_question=unknown"},
        {"title": "Confirm trigger date", "done": trigger_done, "source": trigger_source},
        {"title": "Locate service proof", "done": n["service_date"] is not None,
         "source": "notice.service_date" if n["service_date"] is not None
         else "notice.service_date (missing)"},
        {"title": "Identify referral type", "done": n["referral_type"] is not None,
         "source": "notice.referral_type" if n["referral_type"] is not None
         else "notice.referral_type (missing)"},
        {"title": "Prepare index", "done": False,
         "source": "not derivable from notice; bundle/human step"},
        {"title": "Qualified review", "done": False,
         "source": "human step; not derivable from notice"},
    ]


def checklist_summary(tasks):
    """Completeness counts only (done/total/remaining); no assurance."""
    total = len(tasks)
    done = sum(1 for t in tasks if isinstance(t, Mapping) and t.get("done") is True)
    return {"done": done, "total": total, "remaining": total - done,
            "complete": total > 0 and done == total}


def _review_tasks(notice):
    # admin_checklist tracks capture only. Keep human checks open in the review.
    labels = {"Verify forum": "Forum recorded (self-reported)",
              "Confirm trigger date": "Trigger recorded as undisputed (self-reported)",
              "Locate service proof": "Service date recorded (self-reported)"}
    tasks = admin_checklist(notice)
    for task in tasks:
        task["title"] = labels.get(task["title"], task["title"])
    for title in ("Verify forum and trigger date", "Locate service proof"):
        tasks.append({"title": title, "done": False, "source": "requires human verification"})
    return tasks


def review_notice(notice, date_assessment=None):
    """Review a captured notice plus an optional Agent 5 assessment.

    Returns {"findings": [Finding, ...], "tasks": [...],
    "deadline_display": {...}, "notice": <captured notice>}.
    This workspace emits no cleared/supported outcome: disputed
    trigger and unresolved forum are manual_review, missing service
    evidence is a potential_concern, and any supplied deadline is
    displayed passively (TENTATIVE unless the assessment says
    verified) with its anchor and version(s). The deadline value is
    suppressed entirely when forum is unresolved, the trigger is
    disputed or its status unrecorded, or event/service dates miss.
    """
    n = capture_notice(notice)
    if date_assessment is not None and not isinstance(date_assessment, Mapping):
        raise ValueError("date_assessment: expected a dict or None")

    findings = []
    base_inputs = {
        "forum_question": n["forum_question"],
        "event_date": _iso(n["event_date"]),
        "service_date": _iso(n["service_date"]),
        "received_date": _iso(n["received_date"]),
        "referral_type": n["referral_type"] or "not_recorded",
        "condonation_indicator": _bool_input(n["condonation_indicator"])
        if isinstance(n["condonation_indicator"], bool) else "unknown",
        "disputed_trigger": _bool_input(n["disputed_trigger"]),
    }

    # Forum: unresolved blocks any conclusion.
    if n["forum_question"] == FORUM_UNKNOWN:
        findings.append(_finding(
            "ccma_workspace.forum", "manual_review",
            "Forum is unresolved (unknown): it is not established whether "
            "this matter belongs with the CCMA or a bargaining council. "
            "This blocks any conclusion and the matter is not cleared. "
            "Verify the forum through qualified review.",
            inputs=dict(base_inputs), missing=["forum_question"],
            remediation="verify forum (CCMA or bargaining council) with qualified review"))

    # Disputed trigger: manual review, never cleared.
    if n["disputed_trigger"] is True:
        findings.append(_finding(
            "ccma_workspace.disputed_trigger", "manual_review",
            "The trigger/event date is disputed. Until the correct anchor "
            "date is resolved through qualified review, no deadline can "
            "be relied on and the matter is not cleared.",
            inputs=dict(base_inputs), conflicts=["disputed_trigger"],
            remediation="resolve the disputed trigger date with qualified review"))
    elif n["disputed_trigger"] is None:
        findings.append(_finding(
            "ccma_workspace.disputed_trigger", "unknown",
            "Whether the trigger/event date is disputed is not recorded "
            "(unknown). Record it explicitly; an unrecorded trigger "
            "status blocks any cleared outcome.",
            inputs=dict(base_inputs), missing=["disputed_trigger"],
            remediation="record whether the trigger date is disputed"))

    # Trigger/event date itself: missing is never guessed.
    if n["event_date"] is None:
        findings.append(_finding(
            "ccma_workspace.event_date", "unknown",
            "Trigger/event date is not recorded. It is recorded as missing "
            "and never guessed, so no date anchor can be relied on.",
            inputs=dict(base_inputs), missing=["event_date"],
            remediation="record the trigger/event date from source evidence"))

    # Service evidence.
    if n["service_date"] is None:
        findings.append(_finding(
            "ccma_workspace.service_evidence", "potential_concern",
            "Service date/proof is missing. Without proof of service no "
            "deadline computed from service can be relied on.",
            inputs=dict(base_inputs), missing=["service_date"],
            remediation="obtain proof of service"))

    # Referral type.
    if n["referral_type"] is None:
        findings.append(_finding(
            "ccma_workspace.referral_type", "unknown",
            "Referral/dispute type is not recorded (unknown). Identify it "
            "before any date assessment can be matched to this matter.",
            inputs=dict(base_inputs), missing=["referral_type"],
            remediation="identify the referral type"))

    # Condonation: the tool never decides this.
    if n["condonation_indicator"] is True:
        findings.append(_finding(
            "ccma_workspace.condonation", "manual_review",
            "Condonation is indicated. Whether condonation is granted is "
            "decided by the CCMA/court, not by this tool; obtain qualified "
            "review. This tool does not decide condonation.",
            inputs=dict(base_inputs), conflicts=["condonation_indicator"],
            remediation="obtain qualified review; condonation is for the CCMA/court to decide"))
    elif n["condonation_indicator"] == "unknown":
        findings.append(_finding(
            "ccma_workspace.condonation", "unknown",
            "Whether condonation is indicated is not recorded (unknown). "
            "Record it; if the referral may be late, condonation is for "
            "the CCMA/court to decide, not this tool.",
            inputs=dict(base_inputs), missing=["condonation_indicator"],
            remediation="record whether condonation is indicated; obtain qualified review if referral may be late"))

    # Deadline: passive display of supplied assessment only.
    verified = _assessment_verified(date_assessment)
    supplied_deadline = _display_value(_assessment_value(
        date_assessment,
        ("deadline_date", "deadline", "computed_deadline",
         "tentative_deadline", "calculated_deadline", "due_date")))
    anchor = _display_value(_assessment_value(
        date_assessment,
        ("anchor_date", "anchor", "anchor_basis", "basis",
         "trigger_date", "event_date")))
    rule_version = _display_value(_assessment_value(
        date_assessment,
        ("rule_version", "rule_pack_version", "pack_version")))
    computation_version = _display_value(_assessment_value(
        date_assessment, ("computation_version", "calculation_version", "version")))
    assessment_status = _display_value(_assessment_value(
        date_assessment, ("status", "verification_status")))
    assessment_refs = date_assessment.get("source_refs") if isinstance(date_assessment, Mapping) else None

    reasons, missing_dl, remediation_dl = [], [], None
    if n["forum_question"] == FORUM_UNKNOWN:
        reasons.append("forum is unresolved")
        missing_dl.append("forum_question")
        remediation_dl = "verify forum (CCMA or bargaining council) with qualified review"
    if n["disputed_trigger"] is True:
        reasons.append("trigger date is disputed")
        remediation_dl = remediation_dl or "resolve the disputed trigger date with qualified review"
    elif n["disputed_trigger"] is None:
        reasons.append("disputed-trigger status is not recorded")
        missing_dl.append("disputed_trigger")
        remediation_dl = remediation_dl or "record whether the trigger date is disputed"
    if n["event_date"] is None:
        reasons.append("trigger/event date is not recorded")
        missing_dl.append("event_date")
        remediation_dl = remediation_dl or "record the trigger/event date from source evidence"
    if n["service_date"] is None:
        reasons.append("service date/proof is missing")
        missing_dl.append("service_date")
        remediation_dl = remediation_dl or "obtain proof of service"
    if n["forum_question"] == FORUM_BARGAINING_COUNCIL:
        reasons.append("bargaining council calendars are outside this CCMA screen")
    if not n["referral_type"] or n["referral_type"] == "unknown":
        reasons.append("referral type is unresolved")
        missing_dl.append("referral_type")
    if date_assessment is None:
        reasons.append("no date assessment was supplied")
        missing_dl.append("date_assessment")
        remediation_dl = remediation_dl or "obtain a date assessment before relying on any deadline"

    label = None
    if not reasons and supplied_deadline is not None:
        label = "VERIFIED" if verified else "TENTATIVE"
    deadline_display = {
        "label": label,
        "is_tentative": label == "TENTATIVE",
        "deadline": supplied_deadline if label else None,
        "anchor": anchor if label else None,
        "rule_version": rule_version if label else None,
        "computation_version": computation_version if label else None,
        "assessment_status": assessment_status,
        "verified_per_assessment": bool(verified),
        "suppressed_reason": "; ".join(reasons) if reasons else None,
        "source": "supplied date_assessment (Agent 5); workspace does not compute deadlines",
    }

    dl_inputs = dict(base_inputs)
    dl_inputs.update({
        "deadline": deadline_display["deadline"] or "not_displayed",
        "deadline_label": label or "none",
        "anchor": deadline_display["anchor"] or "not_supplied",
        "rule_version": deadline_display["rule_version"] or "not_supplied",
        "computation_version": deadline_display["computation_version"] or "not_supplied",
        "assessment_status": assessment_status or "not_supplied",
    })
    if reasons:
        explanation = (
            "No deadline is displayed: " + "; ".join(reasons) + ". "
            "This workspace does not compute a deadline from missing, "
            "disputed or unresolved inputs.")
        findings.append(_finding(
            "ccma_workspace.deadline_display", "unknown", explanation,
            inputs=dl_inputs, missing=missing_dl, remediation=remediation_dl,
            source_refs=assessment_refs if isinstance(assessment_refs, list) else []))
    elif supplied_deadline is None:
        findings.append(_finding(
            "ccma_workspace.deadline_display", "unknown",
            "A date assessment was supplied but it contains no deadline "
            "date, so no deadline is displayed. This workspace does not "
            "compute one from the notice itself.",
            inputs=dl_inputs, missing=["date_assessment.deadline"],
            remediation="obtain a date assessment stating a deadline, anchor and version",
            source_refs=assessment_refs if isinstance(assessment_refs, list) else []))
    else:
        findings.append(_finding(
            "ccma_workspace.deadline_display", "unknown",
            f"{label} deadline (as supplied by the date assessment; not "
            f"computed or verified by this workspace): {supplied_deadline}. "
            f"Anchor: {anchor or 'not supplied in assessment'}. "
            f"Rule version: {rule_version or 'not supplied'}. "
            f"Computation version: {computation_version or 'not supplied'}. "
            f"Assessment status: {assessment_status or 'not supplied'}. "
            f"Forum is recorded as {n['forum_question']} (assertion, not "
            "verified by this workspace). Qualified review is required "
            "before acting on this deadline.",
            inputs=dl_inputs,
            remediation="treat as tentative; qualified review required before acting on this deadline"
            if label == "TENTATIVE" else
            "qualified review required before acting on this deadline",
            source_refs=assessment_refs if isinstance(assessment_refs, list) else []))

    return {
        "findings": findings,
        "tasks": _review_tasks(n),
        "deadline_display": deadline_display,
        "notice": n,
    }
