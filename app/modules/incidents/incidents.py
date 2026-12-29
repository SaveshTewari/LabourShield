"""Agent 7 — incident intake, chronology and progressive-history recording.

Pure functions over plain dicts/dates (no I/O, no clock, no DB), per
docs/CONTRACTS.md. This module records what is present, missing or
conflicting in a case dict. Missing is never treated as false/zero, and
no output states whether alleged behaviour occurred or recommends any
outcome or penalty for a person. Legal sources are never invented:
findings carry empty ``source_refs`` unless the caller supplies them in
the case dict, and ``rule_version`` here is this module's own version,
not a legal rule-pack version.

Input conventions (all keys optional; see README.md for the full schema):
events/actions are dicts; dates are ``date``/``datetime`` objects or ISO
strings. Case fields are recognised under a small set of documented
aliases (e.g. ``allegation``/``allegations``, ``evidence``/
``evidence_links``).
"""
from __future__ import annotations

import copy
import json
from datetime import date, datetime, timezone
from decimal import Decimal

try:  # Lead-owned shared constructor; fall back to an identical local one.
    from app.core.findings import finding as _finding
except Exception:  # pragma: no cover - only when imported outside the repo
    _STATUSES = (
        "supported_finding", "potential_concern", "no_issue_in_scope",
        "unknown", "not_applicable", "unavailable", "manual_review",
    )

    def _finding(rule_id, rule_version, status, explanation_plain,
                 source_refs=None, inputs=None, missing=None, conflicts=None,
                 remediation=None):
        assert status in _STATUSES, status
        return {
            "rule_id": rule_id, "rule_version": rule_version, "status": status,
            "explanation_plain": explanation_plain,
            "source_refs": source_refs or [], "inputs": inputs or {},
            "missing": missing or [], "conflicts": conflicts or [],
            "remediation": remediation,
        }

RULE_VERSION = "incidents-1.0.0"

_DATE_KEYS = ("date", "event_date", "timestamp", "occurred_at",
              "occurred_on", "datetime")
_RESPONSE_LINK_KEYS = ("in_response_to", "responds_to", "response_to",
                       "responds_to_event_id")


# --------------------------------------------------------------------------
# Small deterministic helpers
# --------------------------------------------------------------------------

def _canonical(value):
    """Stable JSON rendering used only for deterministic tie-breaking."""

    def _default(obj):
        if isinstance(obj, (date, datetime)):
            return obj.isoformat()
        if isinstance(obj, Decimal):
            return str(obj)
        if isinstance(obj, (set, frozenset)):
            return sorted(str(x) for x in obj)
        return str(obj)

    return json.dumps(value, sort_keys=True, default=_default)


def _parse_date_value(value):
    """Return (sort_key, display_iso) for ISO date/datetime input, else None.

    Date-only values sort at midnight of that day. Timezones are
    normalised to UTC. Non-ISO strings and other types are unparseable:
    they are never guessed at (e.g. no ambiguous slash-date handling).
    """
    if isinstance(value, datetime):
        dt = value
        if dt.tzinfo is not None:
            dt = dt.astimezone(timezone.utc).replace(tzinfo=None)
        sort_key = dt.replace(microsecond=0).isoformat()
        return sort_key, dt.isoformat()
    if isinstance(value, date):
        return value.isoformat() + "T00:00:00", value.isoformat()
    if isinstance(value, str):
        text = value.strip()
        if not text:
            return None
        # Date-only strings keep date precision in the display form
        # (datetime.fromisoformat would otherwise read them as midnight).
        if "T" not in text and " " not in text:
            try:
                d = date.fromisoformat(text)
            except ValueError:
                return None
            return d.isoformat() + "T00:00:00", d.isoformat()
        candidate = text[:-1] + "+00:00" if text.endswith(("Z", "z")) else text
        try:
            dt = datetime.fromisoformat(candidate)
        except ValueError:
            return None
        if dt.tzinfo is not None:
            dt = dt.astimezone(timezone.utc).replace(tzinfo=None)
        return dt.replace(microsecond=0).isoformat(), dt.isoformat()
    return None


def _event_date(event):
    """First recognised date field present, parsed; (None, raw) if unusable."""
    for key in _DATE_KEYS:
        if key in event and event[key] is not None:
            return _parse_date_value(event[key]), event[key]
    return None, None


def _norm_title(value):
    return " ".join(str(value).lower().split())


def _event_id(event):
    for key in ("event_id", "id", "action_id"):
        value = event.get(key)
        if value is not None and str(value).strip() != "":
            return str(value)
    return None


def _identity_key(event):
    eid = _event_id(event)
    if eid is not None:
        return "event_id:" + eid
    title = event.get("title") or event.get("name")
    if title is not None and str(title).strip() != "":
        return "title:" + _norm_title(title)
    return "anon:" + _canonical(event)


def _sort_key(item):
    parsed, _raw = _event_date(item)
    title = _norm_title(item.get("title") or item.get("name") or "")
    return (
        0 if parsed else 1,          # undated events sort last, never invented
        parsed[0] if parsed else "",
        _identity_key(item),
        title,
        _canonical(item),
    )


def _require_dict(item, what):
    if not isinstance(item, dict):
        raise TypeError(f"{what} entries must be dicts, got {type(item).__name__}")


def _nonempty(value):
    if value is None:
        return False
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        return value.strip() != ""
    if isinstance(value, (list, tuple, set, frozenset, dict)):
        return len(value) > 0
    return True  # numbers (incl. 0), dates, other scalars count as present


def _field_state(case, keys):
    """Tri-state lookup across aliases: 'value' | 'empty' | 'none' | 'absent'.

    'value' = some alias holds a non-empty value (the first such wins).
    'empty' = an alias is present with an empty string/list/dict/False.
    'none'  = an alias is present but None. 'absent' = no alias present.
    Present-but-empty is reported, never silently merged with absent.
    """
    saw_empty = saw_none = False
    for key in keys:
        if key not in case:
            continue
        value = case[key]
        if value is None:
            saw_none = True
        elif _nonempty(value):
            return "value", value
        else:
            saw_empty = True
    if saw_empty:
        return "empty", None
    if saw_none:
        return "none", None
    return "absent", None


_ALLEGATION_KEYS = ("allegation", "allegations", "allegation_text")
_POLICY_KEYS = ("policy_ref", "policy_reference", "policy_version",
                "applicable_policy_version", "policy_id", "rule_ref",
                "rule_reference", "rule_version", "policy")
_WITNESS_KEYS = ("witnesses", "witness_refs", "witness_list")
_EVIDENCE_KEYS = ("evidence", "evidence_links", "evidence_refs",
                  "evidence_link_refs", "linked_evidence")
_RESPONSE_KEYS = ("employee_response", "employee_response_text",
                  "employee_reply", "response")
_DISPUTED_KEYS = ("disputed_facts", "disputed_fact_refs")
_EVENTS_KEYS = ("events", "chronology", "timeline")


def _count_label(value, keys_hint=""):
    if isinstance(value, (list, tuple, set, frozenset, dict)):
        return str(len(value))
    if isinstance(value, str):
        return "1"
    return "1"


def _policy_label(value):
    if isinstance(value, dict):
        for key in ("id", "version", "ref", "reference"):
            if _nonempty(value.get(key)):
                return str(value[key])
        return _canonical(value)
    return str(value)


def _source_refs(case):
    refs = case.get("source_refs")
    if isinstance(refs, list) and all(isinstance(r, dict) for r in refs):
        return copy.deepcopy(refs)
    return []


# --------------------------------------------------------------------------
# Chronology
# --------------------------------------------------------------------------

def build_chronology(events):
    """Sort events chronologically and surface date conflicts.

    Returns ``{"events": [...], "conflicts": [...]}``. Events keep every
    supplied record (deep copies; inputs are never mutated and no record
    is ever dropped or picked over another). Ordering is fully
    deterministic: shuffling the input yields identical output.

    Conflict kinds:
    - ``conflicting_dates_for_same_event`` — same ``event_id`` recorded
      with different dates, or same title (with no ``event_id``) recorded
      with different dates. Distinct ``event_id`` values are treated as
      distinct events even when titles repeat (e.g. recurring entries).
    - ``duplicate_timestamp`` — distinct events sharing one timestamp.
      Date-only precision cannot separate times within a day, so this is
      a prompt to check, not an assertion of error.
    - ``duplicate_record`` — the same event recorded more than once with
      the same date.
    - ``out_of_order_sequence`` — an explicit ``sequence``/``order``/``seq``
      field ordering disagrees with the date ordering.
    - ``response_before_allegation`` / ``response_link_unresolved`` —
      an event linking to the one it responds to (via ``in_response_to``
      etc.) is dated before it, or its link target is not in the input.
    - ``missing_or_invalid_date`` — no ISO date could be read; such
      events sort last and no date is invented for them.
    """
    if events is None:
        return {"events": [], "conflicts": [{
            "kind": "events_missing", "event_keys": [], "dates": [],
            "explanation_plain": ("No events were supplied, so no chronology "
                                  "can be built from missing input."),
        }]}
    events = list(events)
    for event in events:
        _require_dict(event, "event")

    ordered = sorted((copy.deepcopy(e) for e in events), key=_sort_key)
    conflicts = []

    # --- missing / invalid dates -------------------------------------------
    undated = [_identity_key(e) for e in ordered if _event_date(e)[0] is None]
    if undated:
        conflicts.append({
            "kind": "missing_or_invalid_date", "event_keys": sorted(undated),
            "dates": [],
            "explanation_plain": (
                "These events have no readable ISO date, so they are placed "
                "last and nothing is inferred about when they happened: "
                + ", ".join(sorted(undated)) + "."),
        })

    # --- conflicting dates for the same event ------------------------------
    by_id, by_title_no_id = {}, {}
    for event in ordered:
        parsed, _raw = _event_date(event)
        if not parsed:
            continue
        eid = _event_id(event)
        if eid is not None:
            by_id.setdefault(eid, []).append((event, parsed))
        else:
            title = _norm_title(event.get("title") or event.get("name") or "")
            if title:
                by_title_no_id.setdefault(title, []).append((event, parsed))
    for eid in sorted(by_id):
        rows = by_id[eid]
        dates = sorted({p[1] for _e, p in rows})
        if len(dates) > 1:
            conflicts.append({
                "kind": "conflicting_dates_for_same_event",
                "event_id": eid, "event_keys": ["event_id:" + eid],
                "dates": dates,
                "explanation_plain": (
                    f"Event {eid} is recorded with conflicting dates "
                    f"({', '.join(dates)}). No single date has been chosen; "
                    "both records are kept until the correct date is "
                    "confirmed from its source."),
            })
    for title in sorted(by_title_no_id):
        rows = by_title_no_id[title]
        dates = sorted({p[1] for _e, p in rows})
        if len(dates) > 1:
            conflicts.append({
                "kind": "conflicting_dates_for_same_event",
                "event_id": None, "title": title,
                "event_keys": sorted({ _identity_key(e) for e, _p in rows }),
                "dates": dates,
                "explanation_plain": (
                    f"Events with the same title '{title}' and no event_id "
                    f"are recorded with conflicting dates "
                    f"({', '.join(dates)}). No single date has been chosen; "
                    "confirm whether these are the same event or separate "
                    "events and add event_id values to tell them apart."),
            })

    # --- duplicate timestamps / duplicate records --------------------------
    by_stamp = {}
    for event in ordered:
        parsed, _raw = _event_date(event)
        if parsed:
            by_stamp.setdefault(parsed[0], []).append(event)
    for stamp in sorted(by_stamp):
        rows = by_stamp[stamp]
        identities = sorted({_identity_key(e) for e in rows})
        display = _event_date(rows[0])[0][1]
        if len(identities) > 1:
            conflicts.append({
                "kind": "duplicate_timestamp",
                "event_keys": identities, "dates": [display],
                "explanation_plain": (
                    f"Distinct events share the same timestamp {display} "
                    f"({', '.join(identities)}). With date-only precision "
                    "times within a day cannot be separated, so this is "
                    "flagged for checking rather than treated as an error."),
            })
        by_identity = {}
        for event in rows:
            by_identity.setdefault(_identity_key(event), []).append(event)
        for identity in sorted(by_identity):
            count = len(by_identity[identity])
            if count > 1:
                conflicts.append({
                    "kind": "duplicate_record", "event_keys": [identity],
                    "dates": [display],
                    "explanation_plain": (
                        f"Event {identity} is recorded {count} times with "
                        f"the same date {display}. All records are kept; "
                        "remove true duplicates only after checking the "
                        "sources."),
                })

    # --- explicit sequence disagreeing with dates --------------------------
    sequenced = []
    for event in ordered:
        seq = None
        for key in ("sequence", "order", "seq"):
            raw = event.get(key)
            if isinstance(raw, bool):
                continue
            try:
                seq = int(raw)
            except (TypeError, ValueError):
                seq = None
            if seq is not None:
                break
        parsed, _raw = _event_date(event)
        if seq is not None and parsed:
            sequenced.append((seq, parsed[0], _identity_key(event)))
    if len(sequenced) >= 2:
        sequenced.sort(key=lambda r: (r[0], r[1], r[2]))
        inversions = []
        for i in range(len(sequenced)):
            for j in range(i + 1, len(sequenced)):
                if sequenced[j][0] > sequenced[i][0] and sequenced[j][1] < sequenced[i][1]:
                    inversions.append({
                        "earlier_by_sequence": sequenced[i][2],
                        "later_by_sequence": sequenced[j][2],
                        "dates": [sequenced[i][1][:10], sequenced[j][1][:10]],
                    })
        if inversions:
            involved = sorted({inv[k] for inv in inversions
                               for k in ("earlier_by_sequence", "later_by_sequence")})
            conflicts.append({
                "kind": "out_of_order_sequence", "event_keys": involved,
                "dates": [], "inversions": inversions,
                "explanation_plain": (
                    "The recorded sequence order of these events disagrees "
                    "with their dates. The sequence has not been rewritten; "
                    "check which field (date or sequence) is wrong against "
                    "the source records."),
            })

    # --- response dated before the event it responds to --------------------
    by_event_id = {}
    for event in ordered:
        eid = _event_id(event)
        if eid is not None:
            by_event_id.setdefault(eid, []).append(event)
    for event in ordered:
        parsed, _raw = _event_date(event)
        for key in _RESPONSE_LINK_KEYS:
            target_id = event.get(key)
            if target_id is None or str(target_id).strip() == "":
                continue
            targets = by_event_id.get(str(target_id))
            if not targets:
                conflicts.append({
                    "kind": "response_link_unresolved",
                    "event_keys": [_identity_key(event)], "dates": [],
                    "explanation_plain": (
                        f"Event {_identity_key(event)} says it responds to "
                        f"{target_id}, but no event with that event_id is in "
                        "this chronology."),
                })
                continue
            if parsed:
                for target in targets:
                    tparsed, _t = _event_date(target)
                    if tparsed and parsed[0] < tparsed[0]:
                        conflicts.append({
                            "kind": "response_before_allegation",
                            "event_keys": sorted({_identity_key(event),
                                                   _identity_key(target)}),
                            "dates": sorted([parsed[1], tparsed[1]]),
                            "explanation_plain": (
                                f"Event {_identity_key(event)} is dated "
                                f"{parsed[1]}, before the event it responds "
                                f"to ({tparsed[1]}). One of the dates, or "
                                "the link, needs checking; neither has been "
                                "adjusted."),
                        })

    conflicts.sort(key=_canonical)
    return {"events": ordered, "conflicts": conflicts}


# --------------------------------------------------------------------------
# Incident intake assessment
# --------------------------------------------------------------------------

def assess_incident(case):
    """Assess intake completeness of one case dict; returns list[Finding].

    Each check is separate. ``no_issue_in_scope`` means only that the item
    is recorded in the input — never that an allegation is correct.
    Absent keys yield ``unknown`` (missing is not treated as false),
    present-but-empty yields ``potential_concern``, except: a missing
    policy/rule version is always ``potential_concern`` and a missing
    employee response is always ``unknown``, which blocks any cleared
    outcome for that check. A chronology finding is added only when the
    case supplies events.
    """
    if case is None:
        case = {}
    _require_dict(case, "case")
    refs = _source_refs(case)
    findings = []

    # Allegation recorded ---------------------------------------------------
    state, value = _field_state(case, _ALLEGATION_KEYS)
    if state == "value":
        findings.append(_finding(
            "INCIDENT_ALLEGATION_RECORDED", RULE_VERSION, "no_issue_in_scope",
            "An allegation is recorded in the case input. Recording it does "
            "not show that the alleged behaviour happened; it only means "
            "the claim has been written down to be checked.",
            source_refs=refs,
            inputs={"allegation_present": "true",
                    "entry_count": _count_label(value)}))
    elif state == "empty":
        findings.append(_finding(
            "INCIDENT_ALLEGATION_RECORDED", RULE_VERSION, "potential_concern",
            "The allegation field is present but empty, so there is no "
            "recorded claim to check against evidence or a response.",
            source_refs=refs, missing=["allegation"],
            remediation="Record the allegation in plain words: what is "
                        "alleged, when and where it is said to have "
                        "happened, and who reported it."))
    else:
        findings.append(_finding(
            "INCIDENT_ALLEGATION_RECORDED", RULE_VERSION, "unknown",
            "No allegation is recorded in the case input, so what is to be "
            "checked cannot be determined from this input.",
            source_refs=refs, missing=["allegation"],
            remediation="Record the allegation in plain words: what is "
                        "alleged, when and where it is said to have "
                        "happened, and who reported it."))

    # Policy / rule version referenced --------------------------------------
    state, value = _field_state(case, _POLICY_KEYS)
    if state == "value":
        findings.append(_finding(
            "INCIDENT_POLICY_VERSION_REFERENCED", RULE_VERSION,
            "no_issue_in_scope",
            "A policy or rule version is referenced in the case input, so "
            "the version relied on can be traced. This check does not say "
            "the referenced version covers this situation.",
            source_refs=refs,
            inputs={"policy_ref": _policy_label(value)}))
    else:
        findings.append(_finding(
            "INCIDENT_POLICY_VERSION_REFERENCED", RULE_VERSION,
            "potential_concern",
            "No policy or rule version is referenced in the case input, so "
            "it cannot be traced which version, if any, this intake relies "
            "on.",
            source_refs=refs, missing=["policy_ref"],
            remediation="Record the exact policy or rule version relied on "
                        "(identifier and version as provided by your policy "
                        "source). Do not guess a version; if none applies, "
                        "record that explicitly."))

    # Witnesses listed --------------------------------------------------------
    state, value = _field_state(case, _WITNESS_KEYS)
    if state == "value":
        findings.append(_finding(
            "INCIDENT_WITNESSES_LISTED", RULE_VERSION, "no_issue_in_scope",
            "Witnesses are listed in the case input. Listing a witness "
            "records who may be able to speak to the events; it does not "
            "show what they will say.",
            source_refs=refs,
            inputs={"witness_count": _count_label(value)}))
    elif state == "empty":
        findings.append(_finding(
            "INCIDENT_WITNESSES_LISTED", RULE_VERSION, "potential_concern",
            "The witnesses field is present but lists nobody, so there is "
            "no recorded witness account to check the allegation against.",
            source_refs=refs, missing=["witnesses"],
            remediation="Confirm whether anyone witnessed the events. List "
                        "each witness, or record explicitly that there were "
                        "no witnesses and how that was confirmed."))
    else:
        findings.append(_finding(
            "INCIDENT_WITNESSES_LISTED", RULE_VERSION, "unknown",
            "No witnesses information is present in the case input, so it "
            "cannot be determined from this input whether witnesses exist "
            "or have been listed.",
            source_refs=refs, missing=["witnesses"],
            remediation="Confirm whether anyone witnessed the events. List "
                        "each witness, or record explicitly that there were "
                        "no witnesses and how that was confirmed."))

    # Evidence links present --------------------------------------------------
    state, value = _field_state(case, _EVIDENCE_KEYS)
    allegation_state, _av = _field_state(case, _ALLEGATION_KEYS)
    if state == "value":
        findings.append(_finding(
            "INCIDENT_EVIDENCE_LINKED", RULE_VERSION, "no_issue_in_scope",
            "Evidence links are present in the case input. Presence of a "
            "link records that material has been attached for checking; "
            "it does not show what the material proves.",
            source_refs=refs,
            inputs={"evidence_link_count": _count_label(value)}))
    elif allegation_state == "value":
        findings.append(_finding(
            "INCIDENT_EVIDENCE_LINKED", RULE_VERSION,
            "potential_concern" if state == "empty" else "unknown",
            "An allegation is recorded but no evidence is linked to it, so "
            "this is an allegation-only intake: a statement has been "
            "recorded without material attached that could be checked "
            "against it. A statement is not, by itself, proof of the "
            "alleged behaviour.",
            source_refs=refs, missing=["evidence_links"],
            remediation="Link the evidence relied on (documents, records or "
                        "statements) to the allegation, or record "
                        "explicitly that no evidence is available and what "
                        "was done to look for it."))
    else:
        findings.append(_finding(
            "INCIDENT_EVIDENCE_LINKED", RULE_VERSION,
            "potential_concern" if state == "empty" else "unknown",
            "No evidence links are present in the case input."
            if state == "empty" else
            "No evidence information is present in the case input, so any "
            "material relied on cannot be traced from this input.",
            source_refs=refs, missing=["evidence_links"],
            remediation="Link each piece of evidence relied on to the "
                        "allegation it relates to, or record explicitly "
                        "that no evidence is available."))

    # Employee response present ------------------------------------------------
    state, value = _field_state(case, _RESPONSE_KEYS)
    if state == "value":
        findings.append(_finding(
            "INCIDENT_EMPLOYEE_RESPONSE_RECORDED", RULE_VERSION,
            "no_issue_in_scope",
            "An employee response is recorded in the case input. Recording "
            "a response does not show agreement or disagreement with the "
            "allegation; the content still has to be considered on its "
            "merits by a person.",
            source_refs=refs,
            inputs={"employee_response_present": "true"}))
    else:
        findings.append(_finding(
            "INCIDENT_EMPLOYEE_RESPONSE_RECORDED", RULE_VERSION, "unknown",
            "No employee response is recorded in the case input. Absence "
            "of a recorded response is not agreement with the allegation "
            "and not a refusal; it is missing information, and this intake "
            "cannot be cleared while it is missing.",
            source_refs=refs, missing=["employee_response"],
            remediation="Give the employee an opportunity to respond and "
                        "record the response in their own words, or record "
                        "explicitly that they declined to respond after "
                        "that opportunity. Until one of those is recorded, "
                        "this check stays unknown."))

    # Disputed facts recorded ----------------------------------------------------
    disputed_recorded = case.get("disputed_facts_recorded") is True
    state, value = _field_state(case, _DISPUTED_KEYS)
    if disputed_recorded or state in ("value", "empty"):
        count = _count_label(value) if state == "value" else "0"
        findings.append(_finding(
            "INCIDENT_DISPUTED_FACTS_RECORDED", RULE_VERSION,
            "no_issue_in_scope",
            "The disputed-facts position is recorded in the case input "
            f"({count} disputed fact(s) listed). Recording the position "
            "does not settle which account is correct.",
            source_refs=refs,
            inputs={"disputed_fact_count": count,
                    "disputed_facts_field": "completed"}))
    else:
        findings.append(_finding(
            "INCIDENT_DISPUTED_FACTS_RECORDED", RULE_VERSION, "unknown",
            "No disputed-facts recording is present in the case input, so "
            "it cannot be determined which facts, if any, are disputed.",
            source_refs=refs, missing=["disputed_facts"],
            remediation="Record which facts are disputed and by whom, or "
                        "record explicitly that no facts are disputed and "
                        "what that recording is based on."))

    # Chronology conflicts (only when events are supplied) ----------------------
    estate, evalue = _field_state(case, _EVENTS_KEYS)
    if estate == "value" and isinstance(evalue, (list, tuple)):
        chrono = build_chronology(list(evalue))
        if chrono["conflicts"]:
            findings.append(_finding(
                "INCIDENT_CHRONOLOGY_CONFLICTS", RULE_VERSION,
                "potential_concern",
                f"The supplied events produce {len(chrono['conflicts'])} "
                "chronology conflict(s) (for example conflicting dates for "
                "the same event). No date has been silently selected; every "
                "recorded version is kept until the source is checked.",
                source_refs=refs,
                inputs={"event_count": str(len(chrono["events"])),
                        "conflict_count": str(len(chrono["conflicts"]))},
                conflicts=[f"{c['kind']}: {c['explanation_plain']}"
                           for c in chrono["conflicts"]],
                remediation="Check each conflicting date or link against "
                            "its source record with the person able to "
                            "confirm it, then correct the record openly "
                            "(keeping the original) and re-run this check."))
        else:
            findings.append(_finding(
                "INCIDENT_CHRONOLOGY_CONFLICTS", RULE_VERSION,
                "no_issue_in_scope",
                "The supplied events form a chronology with no conflicting "
                "dates, duplicate timestamps or out-of-order links detected "
                "in this input. This covers date consistency only.",
                source_refs=refs,
                inputs={"event_count": str(len(chrono["events"])),
                        "conflict_count": "0"}))

    return findings


# --------------------------------------------------------------------------
# Progressive-history recording
# --------------------------------------------------------------------------

def _raw_first(item, keys):
    for key in keys:
        if key in item and item[key] is not None:
            return item[key], True
    return None, False


def _acknowledgement_status(action):
    raw, present = _raw_first(
        action, ("employee_acknowledgement", "employee_acknowledgment",
                 "acknowledgement", "acknowledgment", "acknowledged"))
    refused_raw, refused_present = _raw_first(
        action, ("acknowledgement_refused", "refused_to_acknowledge",
                 "employee_refused_acknowledgement"))
    if refused_present and _nonempty(refused_raw) and refused_raw is not False:
        return "refused", str(refused_raw)
    if not present:
        return "not_recorded", None
    if raw is True:
        return "acknowledged", "true"
    if raw is False:
        return "refused", "false"
    text = str(raw).strip()
    if not text:
        return "not_recorded", None
    low = text.lower()
    if any(w in low for w in ("refus", "declin", "not acknowledged",
                              "unsigned", "did not sign")):
        return "refused", text
    if any(w in low for w in ("acknowledg", "signed", "sign", "accept",
                              "agreed")):
        return "acknowledged", text
    return "unknown", text


def _contested(action):
    raw, present = _raw_first(
        action, ("contested", "disputed", "is_contested", "is_disputed"))
    if present:
        if isinstance(raw, bool):
            return raw, True
        if isinstance(raw, str):
            low = raw.strip().lower()
            if low in ("", "false", "no", "not contested", "undisputed"):
                return False, True
            return True, True
        return bool(raw), True
    status_raw, status_present = _raw_first(
        action, ("status", "contest_status", "dispute_status"))
    if status_present and isinstance(status_raw, str):
        low = status_raw.strip().lower()
        if any(w in low for w in ("contest", "disput", "challeng")):
            return True, True
        return False, True
    return False, False


def _category(action):
    raw, present = _raw_first(
        action, ("type", "action_type", "category", "kind", "action"))
    if not present or not _nonempty(raw):
        return "unknown", None
    text = str(raw)
    low = text.lower()
    if "counsell" in low or "counseling" in low:
        return "counselling", text
    if "warn" in low:
        return "warning", text
    return "other", text


def progressive_history(actions, as_at=None):
    """Summarise recorded counselling/warnings/other actions by date.

    Returns a dict with per-action entries (sorted by date, then
    deterministically — input order does not matter), separate lists for
    counselling, warnings, other/unknown types, contested actions,
    expired actions and active actions, plus counts.

    Expiry is classified ONLY from an expiry date explicitly recorded on
    the action (``expiry_date``/``expires_on``/``expiry``/``valid_until``)
    against the caller-supplied ``as_at`` date. Absent or unreadable
    expiry yields the literal status ``"expiry unknown"`` — no default
    duration is ever invented. With an expiry recorded but no ``as_at``,
    the status is ``"expiry recorded - as-at date needed"`` and the
    action appears in neither the expired nor the active list. An action
    whose expiry date is before ``as_at`` is expired; on or after
    ``as_at`` it is active. Contested actions stay in their counselling/
    warning lists and are also flagged in the separate contested list.

    Acknowledgement is normalised to ``acknowledged`` / ``refused`` /
    ``not_recorded`` / ``unknown``; a boolean False is read as refused
    (documented convention). ``as_at``/dates use the same ISO parsing as
    the chronology; an unparseable ``as_at`` raises ValueError.
    """
    if as_at is None:
        as_at_key = None
    else:
        parsed_as_at = _parse_date_value(as_at)
        if parsed_as_at is None:
            raise ValueError(f"as_at is not a readable ISO date: {as_at!r}")
        as_at_key = parsed_as_at[0]

    notes = []
    if actions is None:
        notes.append("No actions were supplied (missing input, not a "
                     "record of zero actions).")
        actions = []
    actions = list(actions)
    for action in actions:
        _require_dict(action, "action")

    entries = []
    for action in actions:
        category, raw_type = _category(action)
        parsed_date, _raw_date = _event_date(action)
        title_raw, _tp = _raw_first(action, ("title", "name", "description"))
        expiry_raw, expiry_present = _raw_first(
            action, ("expiry_date", "expires_on", "expiry", "valid_until",
                     "expire_date"))
        expiry_parsed = _parse_date_value(expiry_raw) if expiry_present else None
        if expiry_parsed is None:
            expiry_status = "expiry unknown"
            expiry_iso = None
        elif as_at_key is None:
            expiry_status = "expiry recorded - as-at date needed"
            expiry_iso = expiry_parsed[1]
        elif expiry_parsed[0] < as_at_key:
            expiry_status = "expired"
            expiry_iso = expiry_parsed[1]
        else:
            expiry_status = "active"
            expiry_iso = expiry_parsed[1]

        ack_status, ack_raw = _acknowledgement_status(action)
        contested, contested_recorded = _contested(action)
        entry = {
            "action_id": _event_id(action),
            "title": str(title_raw) if title_raw is not None else None,
            "type": raw_type,
            "category": category,
            "date": parsed_date[1] if parsed_date else None,
            "expiry_date": expiry_iso,
            "expiry_raw": (str(expiry_raw)
                           if expiry_present and expiry_parsed is None else None),
            "expiry_status": expiry_status,
            "acknowledgement_status": ack_status,
            "acknowledgement_raw": ack_raw,
            "contested": bool(contested),
            "contested_recorded": bool(contested_recorded),
        }
        entries.append(entry)

    entries.sort(key=lambda e: (
        0 if e["date"] else 1,
        (_parse_date_value(e["date"]) or ("", ""))[0] if e["date"] else "",
        e["action_id"] or "",
        e["title"] or "",
        _canonical(e),
    ))

    def _by(predicate):
        return [copy.deepcopy(e) for e in entries if predicate(e)]

    summary = {
        "actions": copy.deepcopy(entries),
        "counselling": _by(lambda e: e["category"] == "counselling"),
        "warnings": _by(lambda e: e["category"] == "warning"),
        "other_or_unknown_type": _by(
            lambda e: e["category"] in ("other", "unknown")),
        "contested": _by(lambda e: e["contested"]),
        "expired": _by(lambda e: e["expiry_status"] == "expired"),
        "active": _by(lambda e: e["expiry_status"] == "active"),
        "counts": {
            "total": len(entries),
            "counselling": sum(e["category"] == "counselling" for e in entries),
            "warnings": sum(e["category"] == "warning" for e in entries),
            "other": sum(e["category"] == "other" for e in entries),
            "unknown_type": sum(e["category"] == "unknown" for e in entries),
            "contested": sum(e["contested"] for e in entries),
            "expired": sum(e["expiry_status"] == "expired" for e in entries),
            "active": sum(e["expiry_status"] == "active" for e in entries),
            "expiry_unknown": sum(
                e["expiry_status"] == "expiry unknown" for e in entries),
            "expiry_recorded_not_classified": sum(
                e["expiry_status"] == "expiry recorded - as-at date needed"
                for e in entries),
            "acknowledged": sum(
                e["acknowledgement_status"] == "acknowledged" for e in entries),
            "refused_acknowledgement": sum(
                e["acknowledgement_status"] == "refused" for e in entries),
            "acknowledgement_not_recorded": sum(
                e["acknowledgement_status"] == "not_recorded" for e in entries),
            "acknowledgement_unknown": sum(
                e["acknowledgement_status"] == "unknown" for e in entries),
        },
        "as_at": as_at.isoformat() if isinstance(as_at, (date, datetime))
                 else (str(as_at) if as_at is not None else None),
        "notes": notes,
    }
    return summary


# --------------------------------------------------------------------------
# Corrective alternatives (action cards — options, never a ladder)
# --------------------------------------------------------------------------

def _missing_essentials(case):
    """Human-readable list of intake essentials not recorded in the case."""
    missing = []
    if _field_state(case, _ALLEGATION_KEYS)[0] != "value":
        missing.append("recorded allegation")
    if _field_state(case, _EVIDENCE_KEYS)[0] != "value":
        missing.append("linked evidence")
    if _field_state(case, _RESPONSE_KEYS)[0] != "value":
        missing.append("employee response")
    if _field_state(case, _POLICY_KEYS)[0] != "value":
        missing.append("policy/rule version reference")
    if _field_state(case, _WITNESS_KEYS)[0] != "value":
        missing.append("witness list")
    dstate, _dv = _field_state(case, _DISPUTED_KEYS)
    if case.get("disputed_facts_recorded") is not True and dstate == "absent":
        missing.append("disputed-facts recording")
    return missing


def _card(card_id, title, summary, when, evidence_needed, reviewer,
          check_completion, triggered_by):
    return {
        "card_id": card_id,
        "title": title,
        "summary": summary,
        "when_to_consider": when,
        "evidence_needed": list(evidence_needed),
        "who_should_review": reviewer,
        "how_to_check_completion": check_completion,
        "triggered_by": list(triggered_by),
        "sequence_note": ("This card is one alternative to consider; the "
                          "cards are not steps in an automatic sequence."),
    }


def corrective_alternatives(case):
    """Offer action-card alternatives for a case dict (options, not a ladder).

    Always returns informal-resolution, counselling, investigation and
    qualified-review cards, each noting what in this case triggered it.
    ``do_nothing_pending_information`` is included only when intake
    essentials are missing; it means deferring further steps until the
    missing items are recorded, and it is not a finding about any
    account. No card recommends an outcome or penalty for a person.
    """
    if case is None:
        case = {}
    _require_dict(case, "case")
    missing = _missing_essentials(case)
    has_disputed = _field_state(case, _DISPUTED_KEYS)[0] == "value"

    chronology_conflict = False
    estate, evalue = _field_state(case, _EVENTS_KEYS)
    if estate == "value" and isinstance(evalue, (list, tuple)):
        chronology_conflict = bool(build_chronology(list(evalue))["conflicts"])

    review_triggers = []
    if "policy/rule version reference" in missing:
        review_triggers.append("no policy/rule version reference recorded")
    if chronology_conflict:
        review_triggers.append("chronology date conflicts present")
    if has_disputed:
        review_triggers.append("disputed facts recorded")
    if not review_triggers:
        review_triggers.append(
            "available for checking the intake record and versions relied on")

    cards = []

    cards.append(_card(
        "informal_resolution",
        "Informal resolution conversation",
        "Talk the recorded allegation and the differing accounts through "
        "informally to clarify the facts and agree practical next steps, "
        "without assuming any one account is correct.",
        "Consider when the allegation and the employee response are both "
        "recorded and no disputed fact first needs fact-finding.",
        ["recorded allegation", "employee response",
         "note of what was agreed, dated and attributed"],
        "A manager who was not involved in the events described",
        "A dated, attributed note of the conversation is filed on the case "
        "and the intake checks are re-run.",
        (["allegation and employee response recorded"]
         if not missing else ["available as an alternative; essentials "
                              "still missing: " + ", ".join(missing)]),
    ))

    cards.append(_card(
        "counselling_conversation",
        "Counselling conversation",
        "A supportive conversation about expectations, support needs and "
        "anything agreed to help the situation improve. It records "
        "support and agreed actions; it does not decide whether any "
        "alleged behaviour happened.",
        "Consider where a supportive, forward-looking discussion is "
        "appropriate alongside clarifying the recorded facts.",
        ["recorded allegation", "employee response",
         "note of support offered and actions agreed, dated"],
        "A manager who was not involved in the events described",
        "The conversation is recorded with its date, who took part, and "
        "any support or actions agreed; the record is checked against "
        "the allegation it relates to.",
        ["supportive alternative to consider"],
    ))

    cards.append(_card(
        "investigation",
        "Fact-finding investigation",
        "Gather and test the available material (statements, records, "
        "witness accounts) so disputed facts can be separated from "
        "agreed facts before any further step is considered.",
        "Consider when facts are disputed, evidence is missing or "
        "accounts differ and cannot be reconciled from the current record.",
        (missing + ["statements from those involved", "source records for "
                    "each disputed date or fact"])
        if missing or has_disputed else
        ["statements from those involved", "source records for any fact "
         "that becomes disputed"],
        "A person not involved in the events, with no stake in the outcome "
        "of the fact-finding",
        "An investigation note lists each fact as agreed, disputed or "
        "still missing, with its source, and unresolved conflicts stay "
        "visible rather than being quietly resolved.",
        (["missing essentials: " + ", ".join(missing)] if missing else [])
        + (["disputed facts recorded"] if has_disputed else [])
        or ["available if facts become disputed"],
    ))

    cards.append(_card(
        "qualified_review",
        "Qualified review",
        "Have a suitably qualified or independent reviewer check the "
        "intake record, the versions relied on and any unresolved "
        "conflicts before further steps are taken.",
        "Consider when a policy/rule version is missing, dates conflict, "
        "facts are contested, or the matter is sensitive or unclear.",
        ["complete intake record", "policy/rule version relied on",
         "chronology with conflicts either resolved from source records "
         "or still listed openly"],
        "A qualified reviewer independent of those involved in the events",
        "The reviewer's check is recorded against each open finding, and "
        "any item they cannot confirm stays marked as missing or "
        "conflicting.",
        review_triggers,
    ))

    if missing:
        cards.insert(0, _card(
            "do_nothing_pending_information",
            "Do nothing pending information",
            "Pause further steps on this intake until the missing items "
            "are recorded. Deferring is not a finding about any account "
            "and protects against acting on an incomplete record.",
            "Applies while any of these is missing: " + ", ".join(missing) + ".",
            list(missing),
            "The case owner, checking the missing items are recorded "
            "before the intake is re-run",
            "Each listed item is either recorded or explicitly recorded "
            "as unavailable, the intake is re-run, and this card drops "
            "away once nothing essential is missing.",
            ["missing essentials: " + ", ".join(missing)],
        ))

    return cards


__all__ = [
    "RULE_VERSION",
    "build_chronology",
    "assess_incident",
    "progressive_history",
    "corrective_alternatives",
]
