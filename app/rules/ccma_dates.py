"""CCMA/LRA date utilities (lead-implemented; Agent 5 stopped by free-tier limit).

Verified from primary PDF text:
- LRA 66/1995 s191(1)(b) (data/sources/LRA-66-1995.pdf p.155): dismissal referral
  within 30 days of dismissal (or later final-decision date); unfair labour
  practice within 90 days of the act/omission (or later knowledge date).
- CCMA Rules Gazette 55620 GN 4208 (23 Oct 2026): commencement NOT found in
  extracted text search — therefore every computed date from this module is
  labelled TENTATIVE and operative conclusions are 'unavailable'.
Counting convention (documented, versioned): calendar days excluding the
anchor day; deadline = anchor + N days. Weekend and holiday adjustments are tentative only.
"""
from __future__ import annotations

from datetime import date, timedelta

from app.core.findings import finding

RULE_VERSION = "ccma-dates/1.1.2-lead"
COMPUTATION_VERSION = "calendar-days-excl-anchor-fixed-holidays v2"
_SRC_LRA = [{"source_id": "LRA-66-1995", "section": "s191(1)(b)",
             "locator": "PDF p.155"}]

# Public Holidays Act 36 of 1994, Schedule 1 (fixed entries only).
_FIXED = {(1, 1), (3, 21), (4, 27), (5, 1), (6, 16), (8, 9),
          (9, 24), (12, 16), (12, 25), (12, 26)}
_SRC_HOLIDAYS = {"source_id": "Public-Holidays-Act-36-1994", "section": "s2(1), Schedule 1",
                 "locator": "Gazette 16136, printed pp. 3 and 7"}

CALENDAR_WARNING = ("Manual review required. The annual holiday calendar is incomplete. "
                    "The dates of movable and proclaimed holidays remain unverified.")
PERIODS = {"dismissal": 30, "unfair_labour_practice": 90}
NOTICE_ALIASES = {"forum": "forum_question", "trigger_date": "event_date",
                  "dismissal_date": "event_date", "trigger_disputed": "disputed_trigger"}


def notice_conflicts(facts):
    """Compare all recorded spellings, including blanks, before selecting an anchor."""
    def comparable(key, value):
        if key == "disputed_trigger":
            if value in ("no", "false"):
                return bool, False
            if value in ("yes", "true"):
                return bool, True
        if key == "event_date" and isinstance(value, date):
            value = value.isoformat()
        # In particular, the number 0 is not an explicit boolean False.
        return type(value), value

    seen = {}
    conflicts = set()
    for name, raw in facts.items():
        key = NOTICE_ALIASES.get(name, name)
        if key in NOTICE_ALIASES.values():
            value = comparable(key, raw)
            if seen.setdefault(key, value) != value:
                conflicts.add(key)
    return sorted(conflicts)


def add_calendar_days(anchor: date, n: int) -> date:
    """Anchor day excluded: anchor + n calendar days."""
    days = int(n)
    if not (date.min - anchor).days <= days <= (date.max - anchor).days:
        raise ValueError("Calculation exceeds the supported date range.")
    return anchor + timedelta(days=days)


def roll_forward(d: date, holidays=None) -> date:
    """CCMA Rules r3(2) (Gazette 55620, printed p.302; OCR-verified): if the last
    day falls on Sat/Sun/public holiday, move to the first working day after.
    NOTE r3 footnote: statutory periods (e.g. LRA s191) are governed by the
    Interpretation Act 33 of 1957 s4, not Rule 3 — hence results stay TENTATIVE."""
    hol = set(holidays or [])
    def holiday(day):
        return (day.month, day.day) in _FIXED or day in hol

    # Section 2(1) also covers the Monday following a Sunday holiday.
    while (d.weekday() >= 5 or holiday(d) or
           (d.weekday() == 0 and d > date.min and holiday(d - timedelta(days=1)))):
        d = add_calendar_days(d, 1)
    return d


def _to_date(v):
    if isinstance(v, date):
        return v
    if isinstance(v, str):
        try:
            return date.fromisoformat(v)
        except ValueError:
            return None
    return None


def assess_intake(facts):
    """Return (findings, assessment-dict consumed by Agent 12 workspace)."""
    findings = []
    dtype = facts.get("referral_type")
    anchor_raw = facts.get("trigger_date") or facts.get("event_date")
    anchor = _to_date(anchor_raw)
    assessment = {"deadline": None, "anchor_date": str(anchor) if anchor else None,
                  "computation_version": COMPUTATION_VERSION, "status": "tentative",
                  "counting_basis": "calendar_days_excluding_anchor_day",
                  "rule_version": RULE_VERSION}
    unverified = finding(
        "ccma:rules_commencement", RULE_VERSION, "unavailable",
        "CCMA Rules (Gazette 55620, GN 4208 of 23 Oct 2026) commencement/transitional "
        "provisions were not verified in the extracted text, so no computed date is "
        "presented as a confirmed legal deadline.",
        source_refs=[{"source_id": "CCMA-RULES-G55620-GN4208", "section": "commencement (unverified)",
                      "locator": "Gazette 55620 (23 Oct 2026), PDF text searched"}])
    findings.append(unverified)
    conflicts = notice_conflicts(facts)
    if conflicts:
        assessment["anchor_date"] = None
        findings.append(finding(
            "ccma:trigger_anchor", RULE_VERSION, "manual_review",
            "Conflicting recorded answers for " + ", ".join(conflicts) +
            ". Resolve the conflict before calculating a date.", conflicts=conflicts))
        return findings, assessment
    disputed = facts.get("disputed_trigger")
    # Check the representable range even when another dependency also blocks display.
    if anchor is not None and dtype in PERIODS:
        try:
            deadline = roll_forward(add_calendar_days(anchor, PERIODS[dtype]), facts.get("holidays"))
        except (ValueError, OverflowError):
            findings.append(finding(
                "ccma:trigger_anchor", RULE_VERSION, "manual_review",
                "Calculation exceeds the supported date range. Check the event date and obtain manual review.",
                source_refs=_SRC_LRA, inputs={"anchor_date": str(anchor)}, conflicts=["date range"]))
            return findings, assessment
    if disputed is not False or anchor is None:
        missing = [] if anchor else ["trigger_date"]
        if disputed is not True and disputed is not False:
            missing.append("disputed_trigger")
        findings.append(finding(
            "ccma:trigger_anchor", RULE_VERSION, "manual_review",
            "Trigger date is missing, disputed or unconfirmed. No deadline can be displayed.",
            source_refs=_SRC_LRA, missing=missing,
            conflicts=["trigger date disputed"] if disputed is True else []))
        return findings, assessment
    if dtype not in PERIODS:
        findings.append(finding(
            "ccma:referral_period", RULE_VERSION, "manual_review",
            "Referral type missing or unsupported. No period assumed.",
            missing=["referral_type"]))
        return findings, assessment
    assessment.update({"deadline": deadline, "calendar_warning": CALENDAR_WARNING, "status": "tentative",
                       "period_days": PERIODS[dtype], "referral_type": dtype})
    findings.append(finding(
        "ccma:referral_period", RULE_VERSION, "potential_concern",
        f"TENTATIVE date: {deadline}. Count {PERIODS[dtype]} calendar days from {anchor} "
        "(anchor excluded), rolling past weekends and known holidays. "
        f"{CALENDAR_WARNING} "
        "Verify statutory counting separately from CCMA Rule 3. Only the CCMA/court decides condonation.",
        source_refs=[*_SRC_LRA, _SRC_HOLIDAYS],
        inputs={"anchor_date": str(anchor), "period_days": str(PERIODS[dtype]),
                "computation_version": COMPUTATION_VERSION, "deadline_tentative": str(deadline)}))
    return findings, assessment
