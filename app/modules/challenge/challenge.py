"""Independent adversarial case challenger (Agent 9, spec sections 4, 6, 8).

Pure function: no I/O, no clock, no mutation of the input ``case`` dict, and
no legal citations asserted (every Finding carries empty ``source_refs``).

The challenger only surfaces structured gaps for human review. It never
determines that any person did or did not do anything, it never recommends
an outcome for a person, it produces no numeric ordering of people, and it
never treats a sensitive flag as evidence against anyone.
"""
from __future__ import annotations

import re

from app.core.findings import finding

RULE_VERSION = "1.0.0"
TOTAL_SUBSTANTIVE_CHECKS = 10

_ABSENT = object()


# --------------------------------------------------------------------------
# Small deterministic helpers (no input mutation anywhere below)
# --------------------------------------------------------------------------

def _lookup(case, aliases):
    for alias in aliases:
        if alias in case:
            return case[alias]
    return _ABSENT


def _display(value):
    """Deterministic human-readable rendering of a scalar/container value."""
    if isinstance(value, dict):
        parts = []
        for key in sorted(value, key=str):
            parts.append(f"{key}={_display(value[key])}")
        return "; ".join(parts)
    if isinstance(value, (list, tuple, set)):
        return ", ".join(_display(v) for v in value)
    text = re.sub(r"\s+", " ", str(value)).strip()
    return text


def _norm(value):
    return _display(value).lower()


def _as_bool(value):
    """True/False for recognisable values, else None (never guessed)."""
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        if value == 1:
            return True
        if value == 0:
            return False
        return None
    if isinstance(value, str):
        low = _norm(value)
        if low in ("yes", "true", "recorded", "offered", "provided", "given",
                   "present", "1", "y"):
            return True
        if low in ("no", "false", "not_recorded", "not recorded",
                   "not_offered", "not offered", "not_provided", "absent",
                   "none", "0", "n"):
            return False
        return None
    if isinstance(value, dict):
        for key in ("recorded", "offered", "provided", "given", "present",
                    "value", "status"):
            if key in value:
                parsed = _as_bool(value[key])
                if parsed is not None:
                    return parsed
        return True if value else False
    if isinstance(value, (list, tuple, set)):
        return True if len(value) else False
    return None


def _collection_items(value):
    """Normalise a collection-ish value to a new list of raw items."""
    if value is _ABSENT or value is None:
        return []
    if isinstance(value, (list, tuple, set)):
        return list(value)
    if isinstance(value, dict):
        item_keys = {"evidence_id", "item_id", "id", "kind", "type", "side",
                     "hearsay", "label", "title"}
        if item_keys & set(value):
            return [value]
        return [value[k] for k in sorted(value, key=str)]
    if isinstance(value, bool):
        return [value] if value else []
    if isinstance(value, str):
        return [value] if value.strip() else []
    return [value]


def _item_label(item, keys=("evidence_id", "item_id", "matter_id",
                             "statement_id", "id", "label", "title", "name")):
    if isinstance(item, dict):
        for key in keys:
            if key in item:
                text = _display(item[key])
                if text:
                    return text[:120]
        return "unlabeled item"
    text = _display(item)
    return text[:120] if text else "unlabeled item"


def _join_sorted(labels):
    uniq = sorted(set(str(x) for x in labels))
    return "; ".join(uniq) if uniq else "none"


def _hearsay_marked(item):
    if not isinstance(item, dict):
        return False
    if "hearsay" in item and _as_bool(item["hearsay"]) is True:
        return True
    for key in ("kind", "type", "evidence_type", "classification", "category"):
        value = item.get(key)
        if isinstance(value, str) and "hearsay" in value.lower():
            return True
    return False


# --------------------------------------------------------------------------
# Evidence side extraction
# --------------------------------------------------------------------------

_EMPLOYER_ALIASES = ("employer_evidence", "employer_evidence_items")
_EMPLOYEE_ALIASES = ("employee_evidence", "employee_evidence_items",
                     "employee_response_evidence", "employee_response",
                     "employee_responses")
_GENERIC_EVIDENCE_ALIASES = ("evidence", "evidence_items", "exhibits")


def _side_class(item):
    if not isinstance(item, dict):
        return None
    for key in ("side", "owner", "provided_by", "submitted_by", "party",
                "source_party"):
        value = item.get(key)
        if isinstance(value, str):
            low = value.lower()
            if "employee" in low:
                return "employee"
            if "employer" in low:
                return "employer"
    return None


def _side_evidence(case, side):
    """Return (state, sorted labels, count); state in present/empty/absent.

    'empty' means a field was explicitly recorded as empty; 'absent' means
    no recognisable field was recorded at all (unknown, not empty).
    """
    aliases = _EMPLOYER_ALIASES if side == "employer" else _EMPLOYEE_ALIASES
    labels = []
    count = 0
    explicit = False
    for alias in aliases:
        if alias in case and case[alias] is not None:
            explicit = True
            items = _collection_items(case[alias])
            count += len(items)
            labels.extend(_item_label(it) for it in items)
    for alias in _GENERIC_EVIDENCE_ALIASES:
        if alias in case and case[alias] is not None:
            explicit = True
            for item in _collection_items(case[alias]):
                if _side_class(item) == side:
                    count += 1
                    labels.append(_item_label(item))
    if count:
        return "present", sorted(set(labels)), count
    if explicit:
        return "empty", [], 0
    return "absent", [], 0


def _direct_evidence_present(case):
    aliases = (_EMPLOYER_ALIASES + _EMPLOYEE_ALIASES +
               _GENERIC_EVIDENCE_ALIASES)
    for alias in aliases:
        if alias in case and case[alias] is not None:
            for item in _collection_items(case[alias]):
                if not _hearsay_marked(item):
                    return True
    return False


# --------------------------------------------------------------------------
# Statements / contradictions
# --------------------------------------------------------------------------

_STATEMENT_ALIASES = ("statements", "witness_statements")
_EVENT_DATE_FIELDS = ("event_date", "incident_date", "allegation_date",
                      "date_of_incident", "occurrence_date")


def _statements(case):
    value = _lookup(case, _STATEMENT_ALIASES)
    if value is _ABSENT or value is None:
        return "absent", []
    if isinstance(value, dict):
        stmt_keys = {"statement_id", "id", "author", "witness", "facts",
                     "event_date", "hearsay", "text", "claim"}
        if stmt_keys & set(value):
            items = [value]
        else:
            items = [value[k] for k in sorted(value, key=str)]
    elif isinstance(value, str):
        items = [{"text": value}] if value.strip() else []
    else:
        items = _collection_items(value)
    normalised = []
    for item in items:
        normalised.append(item if isinstance(item, dict)
                          else {"text": _display(item)})
    return "present", normalised


def _statement_label(stmt):
    for key in ("statement_id", "id", "author", "witness", "name"):
        if key in stmt:
            text = _display(stmt[key])
            if text:
                return text[:120]
    fingerprint = "; ".join(
        f"{k}={_display(stmt[k])}" for k in sorted(stmt, key=str))
    return ("statement:" + fingerprint)[:160] if fingerprint else "unlabeled statement"


def _add_fact_group(groups, key, label, value):
    if value is None:
        return
    display = _display(value)
    if not display:
        return
    groups.setdefault(key, set()).add((label, display, display.lower()))


def _statement_conflicts(case, statements):
    groups = {}
    for stmt in statements:
        label = _statement_label(stmt)
        date_fields = [f for f in _EVENT_DATE_FIELDS if f in stmt]
        if date_fields:
            # All event-date synonyms share one group so cross-field
            # disagreements are still detected.
            for field in date_fields:
                _add_fact_group(groups, "event_date", label, stmt[field])
        elif "date" in stmt:
            # Plain `date` with no event-date field: treat as the date
            # asserted by the statement (never when a statement_date-like
            # event field is present alongside it).
            _add_fact_group(groups, "event_date", label, stmt["date"])
        for source_key in ("facts", "assertions"):
            source = stmt.get(source_key)
            if isinstance(source, dict):
                for fkey in sorted(source, key=str):
                    _add_fact_group(groups, f"fact:{fkey}", label,
                                    source[fkey])
            elif isinstance(source, (list, tuple)):
                for entry in source:
                    if isinstance(entry, dict):
                        fkey = None
                        for cand in ("key", "fact", "field"):
                            if cand in entry:
                                fkey = _display(entry[cand])
                                break
                        fval = _ABSENT
                        for cand in ("value", "detail", "text"):
                            if cand in entry:
                                fval = entry[cand]
                                break
                        if fkey and fval is not _ABSENT:
                            _add_fact_group(groups, f"fact:{fkey}", label, fval)
    conflicts = set()
    for key in sorted(groups):
        entries = sorted(groups[key])  # by label, then displayed value
        for i in range(len(entries)):
            for j in range(i + 1, len(entries)):
                if entries[i][2] != entries[j][2]:
                    conflicts.add(
                        f"{key}: {entries[i][0]}={entries[i][1]} vs "
                        f"{entries[j][0]}={entries[j][1]}")
    # Explicitly disputed facts supplied at case level, if any.
    disputed = _lookup(case, ("disputed_facts", "contradictions",
                              "conflicting_facts"))
    if disputed is not _ABSENT and disputed is not None:
        for item in _collection_items(disputed):
            text = _item_label(item, keys=("fact", "description", "label",
                                           "text", "summary", "value"))
            if text and text != "unlabeled item":
                conflicts.add(f"disputed_fact: {text}")
    return sorted(conflicts)


# --------------------------------------------------------------------------
# Persons / comparables / sensitive contexts
# --------------------------------------------------------------------------

def _person(case, aliases):
    value = _lookup(case, aliases)
    if value is _ABSENT or value is None:
        return None
    if isinstance(value, dict):
        for key in ("id", "person_id", "name", "label", "value"):
            if key in value:
                text = _display(value[key])
                if text:
                    return text
        return None
    text = _display(value)
    return text if text else None


def _explicitly_comparable(item):
    if not isinstance(item, dict):
        return False
    for key in ("comparable", "explicitly_comparable", "explicit_comparable",
                "is_comparable"):
        if key in item and _as_bool(item[key]) is True:
            return True
    for key in ("comparability", "comparison_status"):
        value = item.get(key)
        if isinstance(value, str) and _norm(value) in (
                "explicit", "explicitly_comparable", "explicitly comparable"):
            return True
    return False


def _outcome_of(item):
    for key in ("outcome", "case_outcome", "decision_outcome", "result",
                "decision"):
        if key in item:
            text = _display(item[key])
            if text:
                return text
    return None


def _canonical_sensitive(token, specific=False):
    low = re.sub(r"[^a-z0-9]+", "_", _norm(token)).strip("_")
    if not low:
        return None
    parts = set(low.split("_"))
    if ("pregnan" in low or "maternity" in low or "pregnancy" in parts
            or "pregnant" in parts):
        return "pregnancy"
    if "harassment" in low:
        return "harassment_complaint"
    if "union" in parts or "protected_activity" in low or low == "protected":
        return "union_or_protected_activity"
    if (parts & {"ill", "illness", "sick", "medical", "health", "disability",
                 "disabled"}):
        return "illness_or_health"
    if specific:
        return low
    return None


def _parse_sensitive_value(value, specific, labels):
    if isinstance(value, dict):
        label_keys = ("flag", "label", "type", "context", "name")
        hit = [k for k in label_keys if k in value]
        if hit:
            canon = _canonical_sensitive(value[hit[0]], specific=specific)
            if canon:
                labels.add(canon)
            return
        for key in sorted(value, key=str):
            parsed = _as_bool(value[key])
            if parsed is True or (parsed is None and _display(value[key])):
                canon = _canonical_sensitive(key, specific=specific)
                if canon:
                    labels.add(canon)
        return
    if isinstance(value, (list, tuple, set)):
        for item in value:
            _parse_sensitive_value(item, specific, labels)
        return
    if isinstance(value, str):
        for token in re.split(r"[;,]", value):
            canon = _canonical_sensitive(token, specific=specific)
            if canon:
                labels.add(canon)
        return
    # Booleans/numbers alone carry no identifiable context; ignore.


# --------------------------------------------------------------------------
# The challenger
# --------------------------------------------------------------------------

def challenge(case):
    """Run adversarial structured checks on ``case`` -> list[Finding].

    Tolerated input shape (all keys optional; absent != empty):
      employer_evidence / employee_evidence / employee_response: lists
      evidence: items classifiable by side/owner/provided_by
      statements: [{statement_id, author, event_date, facts{...}, hearsay}]
      response_opportunity_recorded, representation_offered: bool-like
      alternative_explanations: list
      reporter / investigator / decision_maker: str or {id|name}
      comparables: [{matter_id, comparable: true, outcome, explanation}]
      outcome: subject-case outcome for comparable check
      sensitive_flags / sensitive_contexts / flags: flags (see README)
    Findings are sorted by rule_id, so input order does not change output.
    """
    if not isinstance(case, dict):
        case = {}
    findings = []

    # -- 1. Evidence both sides -------------------------------------------
    emp_state, emp_labels, emp_count = _side_evidence(case, "employer")
    ee_state, ee_labels, ee_count = _side_evidence(case, "employee")
    one_sided_inputs = {
        "employer_evidence": (
            f"present (n={emp_count}): {_join_sorted(emp_labels)}"
            if emp_state == "present" else emp_state),
        "employee_evidence": (
            f"present (n={ee_count}): {_join_sorted(ee_labels)}"
            if ee_state == "present" else ee_state),
    }
    if emp_state == "present" and ee_state == "present":
        findings.append(finding(
            "CHA_ONE_SIDED_RECORD", RULE_VERSION, "no_issue_in_scope",
            "Evidence/response is recorded for both sides within scope. "
            "No determination about any person is made by this check.",
            inputs=one_sided_inputs))
    elif (emp_state == "present" and ee_state == "empty") or \
            (ee_state == "present" and emp_state == "empty"):
        findings.append(finding(
            "CHA_ONE_SIDED_RECORD", RULE_VERSION, "potential_concern",
            "One-sided record: evidence/response is recorded for one side "
            "and recorded as empty for the other side. A human reviewer "
            "should seek the missing side before relying on the record.",
            inputs=one_sided_inputs,
            remediation="Record or explicitly note the absence of the "
                        "missing side's evidence/response, then rerun."))
    elif emp_state == "empty" and ee_state == "empty":
        findings.append(finding(
            "CHA_ONE_SIDED_RECORD", RULE_VERSION, "potential_concern",
            "Both employer and employee evidence/response are recorded as "
            "empty in the input; the record contains no evidence on either "
            "side within scope.",
            inputs=one_sided_inputs,
            remediation="Record evidence/response for each side, or an "
                        "explicit note that none exists, then rerun."))
    else:
        missing = []
        if emp_state == "absent":
            missing.append("employer_evidence")
        if ee_state == "absent":
            missing.append("employee_evidence_or_response")
        findings.append(finding(
            "CHA_ONE_SIDED_RECORD", RULE_VERSION, "unknown",
            "Cannot tell whether the record is one-sided: a side's "
            "evidence/response field is not recorded in the input. "
            "Missing input is not treated as an empty record.",
            inputs=one_sided_inputs, missing=sorted(missing),
            remediation="Record evidence/response per side (empty list if "
                        "none) so the check can be completed."))

    # -- 2. Hearsay-only ----------------------------------------------------
    stmt_state, statements = _statements(case)
    direct_evidence = _direct_evidence_present(case)
    hearsay_stmts = [s for s in statements if _hearsay_marked(s)]
    hearsay_inputs = {
        "statements": str(len(statements)) if stmt_state == "present" else "absent",
        "hearsay_statements": str(len(hearsay_stmts)),
        "direct_evidence_present": "yes" if direct_evidence else "no",
    }
    if stmt_state == "present" and statements:
        if len(hearsay_stmts) == len(statements) and not direct_evidence:
            findings.append(finding(
                "CHA_HEARSAY_ONLY", RULE_VERSION, "potential_concern",
                "Hearsay-only record within scope: every statement provided "
                "is marked hearsay and no direct evidence item is recorded. "
                "Accounts so recorded have not been tested by this checker.",
                inputs=hearsay_inputs,
                remediation="Seek direct evidence or direct accounts, or "
                            "record why none is available, then rerun."))
        else:
            findings.append(finding(
                "CHA_HEARSAY_ONLY", RULE_VERSION, "no_issue_in_scope",
                "The record is not hearsay-only within scope: direct "
                "evidence or a direct (not hearsay-marked) statement is "
                "recorded.",
                inputs=hearsay_inputs))
    elif direct_evidence:
        findings.append(finding(
            "CHA_HEARSAY_ONLY", RULE_VERSION, "not_applicable",
            "No statements are in scope for this check, and direct "
            "evidence is recorded; hearsay status is therefore not "
            "assessed here.",
            inputs=hearsay_inputs))
    else:
        missing = ["statements"] if stmt_state == "absent" else \
            ["statements", "direct_evidence"]
        findings.append(finding(
            "CHA_HEARSAY_ONLY", RULE_VERSION, "unknown",
            "Cannot tell whether the record relies only on hearsay: "
            "statements and/or direct evidence are not recorded in the "
            "input.",
            inputs=hearsay_inputs, missing=sorted(missing),
            remediation="Record statements (marking hearsay accounts) and "
                        "any direct evidence, then rerun."))

    # -- 3. Contradictions --------------------------------------------------
    conflicts = _statement_conflicts(case, statements)
    contra_inputs = {
        "statements": str(len(statements)) if stmt_state == "present" else "absent",
        "conflict_count": str(len(conflicts)),
    }
    if conflicts:
        findings.append(finding(
            "CHA_STATEMENT_CONTRADICTIONS", RULE_VERSION, "potential_concern",
            f"Contradictory structured dates or fact values were found "
            f"among the provided records ({len(conflicts)} conflict(s) "
            f"listed). The conflict is surfaced for a human reviewer; "
            f"free-text meaning has not been inferred.",
            inputs=contra_inputs, conflicts=conflicts,
            remediation="Ask the sources to clarify each listed "
                        "conflict and record the clarification path, "
                        "then rerun."))
    elif stmt_state == "absent":
        findings.append(finding(
            "CHA_STATEMENT_CONTRADICTIONS", RULE_VERSION, "unknown",
            "Cannot check for contradictions: no statements are recorded "
            "in the input.",
            inputs=contra_inputs, missing=["statements"],
            remediation="Record statements with structured dates/facts, "
                        "then rerun."))
    else:
        findings.append(finding(
            "CHA_STATEMENT_CONTRADICTIONS", RULE_VERSION, "no_issue_in_scope",
            f"No conflicting structured dates or fact values were found "
            f"among {len(statements)} statement(s) within scope. "
            f"Free-text meaning was not inferred.",
            inputs=contra_inputs))

    # -- 4/5. Fair opportunity ---------------------------------------------
    for rule_id, canonical, aliases, label in (
        ("CHA_RESPONSE_OPPORTUNITY", "response_opportunity_recorded",
         ("response_opportunity_recorded", "opportunity_to_respond_recorded",
          "response_opportunity", "employee_given_opportunity_to_respond"),
         "response opportunity"),
        ("CHA_REPRESENTATION_OFFERED", "representation_offered",
         ("representation_offered", "representative_offered",
          "employee_representation_offered", "offered_representation"),
         "representation"),
    ):
        raw = _lookup(case, aliases)
        inputs = {canonical: "absent" if raw is _ABSENT or raw is None
                  else _display(raw)[:120]}
        if raw is _ABSENT or raw is None or _as_bool(raw) is None:
            findings.append(finding(
                rule_id, RULE_VERSION, "unknown",
                f"Cannot tell whether {label} was recorded: the field is "
                f"absent or unrecognisable in the input. Missing input "
                f"is not treated as 'not offered'.",
                inputs=inputs, missing=[canonical],
                remediation=f"Record whether {label} was offered/recorded "
                            f"(true or false), then rerun."))
        elif _as_bool(raw) is True:
            findings.append(finding(
                rule_id, RULE_VERSION, "no_issue_in_scope",
                f"A {label} is recorded in the input.",
                inputs={**inputs, canonical: "true"}))
        else:
            findings.append(finding(
                rule_id, RULE_VERSION, "potential_concern",
                f"A {label} is recorded as not given in the input. "
                f"Human review should consider the opportunity for the "
                f"employee to respond / be represented.",
                inputs={**inputs, canonical: "false"},
                remediation="Record the {0} actually afforded (with date/"
                            "note if available), or record why none was "
                            "afforded, then rerun.".format(label)))

    # -- 6. Alternative explanations ---------------------------------------
    alt_raw = _lookup(case, ("alternative_explanations",
                             "alternative_explanation", "alternatives"))
    alt_items = [] if alt_raw is _ABSENT or alt_raw is None else \
        _collection_items(alt_raw)
    alt_labels = sorted(set(
        _item_label(it, keys=("text", "description", "summary", "label",
                              "explanation", "value", "name"))
        for it in alt_items))
    if not alt_labels:
        findings.append(finding(
            "CHA_ALTERNATIVE_EXPLANATIONS", RULE_VERSION, "potential_concern",
            "No alternatives recorded: alternative_explanations is empty "
            "or absent in the input.",
            inputs={"alternative_explanations": "none recorded"},
            missing=["alternative_explanations"],
            remediation="Record possible alternative explanations for "
                        "human review before relying on the record."))
    else:
        findings.append(finding(
            "CHA_ALTERNATIVE_EXPLANATIONS", RULE_VERSION, "no_issue_in_scope",
            "Alternative explanations are recorded for human review: "
            + "; ".join(alt_labels)
            + ". Their merit is not weighed by this checker.",
            inputs={"alternative_explanations": "; ".join(alt_labels)}))

    # -- 7/8. Conflicts of interest -----------------------------------------
    reporter = _person(case, ("reporter", "reporter_id", "reported_by",
                              "reporter_name"))
    role_specs = (
        ("CHA_INVESTIGATOR_CONFLICT", "investigator",
         ("investigator", "investigator_id", "investigator_name")),
        ("CHA_DECISION_MAKER_CONFLICT", "decision_maker",
         ("decision_maker", "decision_maker_id", "decision_maker_name",
          "deciding_officer", "decision_officer")),
    )
    for rule_id, canonical, aliases in role_specs:
        person = _person(case, aliases)
        inputs = {
            "reporter": reporter if reporter else "absent",
            canonical: person if person else "absent",
        }
        if person and reporter and _norm(person) == _norm(reporter):
            findings.append(finding(
                rule_id, RULE_VERSION, "potential_concern",
                f"The {canonical.replace('_', ' ')} is the same person as "
                f"the reporter in the input ({person}). Independence of "
                f"that role should be reviewed by a human.",
                inputs=inputs,
                conflicts=[f"{canonical} == reporter: {person}"],
                remediation="Use a different person for this role, or "
                            "record why the overlap is unavoidable and "
                            "how it was managed, then rerun."))
        elif person and reporter:
            findings.append(finding(
                rule_id, RULE_VERSION, "no_issue_in_scope",
                f"The {canonical.replace('_', ' ')} and the reporter are "
                f"recorded as different people in the input.",
                inputs=inputs))
        else:
            missing = []
            if not reporter:
                missing.append("reporter")
            if not person:
                missing.append(canonical)
            findings.append(finding(
                rule_id, RULE_VERSION, "unknown",
                "Cannot check this conflict of interest: reporter and/or "
                "role-holder identity is not recorded in the input.",
                inputs=inputs, missing=sorted(missing),
                remediation="Record reporter and role-holder identities, "
                            "then rerun."))

    # -- 9. Comparables (explicit only; no ordering of people) -------------
    comp_raw = _lookup(case, ("comparables", "comparable_matters",
                              "comparable_cases", "comparison_cases"))
    comp_items = [] if comp_raw is _ABSENT or comp_raw is None else \
        _collection_items(comp_raw)
    explicit = [it for it in comp_items if _explicitly_comparable(it)]
    outcomes = {}   # label -> displayed outcome
    explanation_present = False
    for item in explicit:
        label = _item_label(item)
        outcome = _outcome_of(item)
        if outcome:
            outcomes[label] = outcome
        for ekey in ("explanation", "explanation_text",
                     "reason_for_difference", "difference_explanation",
                     "justification"):
            if _display(item.get(ekey, "")):
                explanation_present = True
    subject_outcome = _outcome_of(case)
    if subject_outcome:
        outcomes["subject_case"] = subject_outcome
    comp_inputs = {
        "explicitly_comparable_matters": _join_sorted(
            [_item_label(it) for it in explicit]),
        "recorded_outcomes": _join_sorted(outcomes.values()),
        "explanation_text_present": "yes" if explanation_present else "no",
    }
    if not explicit:
        findings.append(finding(
            "CHA_COMPARABLES_CONSISTENCY", RULE_VERSION, "not_applicable",
            "No explicitly comparable matters are provided in the input, "
            "so no comparison is flagged within scope. Matters not "
            "explicitly marked comparable were ignored.",
            inputs=comp_inputs))
    else:
        distinct = sorted(set(outcomes.values()))
        if len(distinct) >= 2:
            findings.append(finding(
                "CHA_COMPARABLES_CONSISTENCY", RULE_VERSION,
                "potential_concern",
                "Explicitly comparable matters differ in recorded "
                "outcome: " + "; ".join(distinct)
                + ". The difference is flagged only among the explicitly "
                  "comparable matters provided; no ordering of people "
                  "is made. Record explanation text for the difference "
                  "for human review.",
                inputs=comp_inputs,
                remediation="Record explanation text addressing why the "
                            "explicitly comparable matters differ, then "
                            "rerun."))
        elif len(outcomes) >= 2:
            findings.append(finding(
                "CHA_COMPARABLES_CONSISTENCY", RULE_VERSION,
                "no_issue_in_scope",
                "Recorded outcomes among the explicitly comparable "
                "matters provided do not differ within scope.",
                inputs=comp_inputs))
        else:
            findings.append(finding(
                "CHA_COMPARABLES_CONSISTENCY", RULE_VERSION, "unknown",
                "Cannot compare explicitly comparable matters: fewer "
                "than two recorded outcomes are provided in the input.",
                inputs=comp_inputs, missing=["comparable_outcome"],
                remediation="Record the outcome for the subject case and "
                            "each explicitly comparable matter, then "
                            "rerun."))

    # -- 10. Sensitive contexts (escalation only, never adverse) ----------
    sensitive_labels = set()
    sensitive_explicit = False
    for alias in ("sensitive_flags", "sensitive_contexts",
                  "sensitive_context", "protected_flags"):
        if alias in case and case[alias] is not None:
            sensitive_explicit = True
            _parse_sensitive_value(case[alias], True, sensitive_labels)
    if "flags" in case and case["flags"] is not None:
        sensitive_explicit = True
        _parse_sensitive_value(case["flags"], False, sensitive_labels)
    bool_fields = (
        (("pregnancy", "pregnant", "is_pregnant"), "pregnancy"),
        (("illness", "is_ill", "medical_leave"), "illness_or_health"),
        (("union_activity", "protected_activity", "union_membership"),
         "union_or_protected_activity"),
        (("harassment_complaint",), "harassment_complaint"),
    )
    for aliases, canon in bool_fields:
        raw = _lookup(case, aliases)
        if raw is not _ABSENT and raw is not None:
            sensitive_explicit = True
            if _as_bool(raw) is True:
                sensitive_labels.add(canon)
    sensitive_inputs = {
        "sensitive_contexts": _join_sorted(sensitive_labels),
    }
    if sensitive_labels:
        findings.append(finding(
            "CHA_SENSITIVE_CONTEXT", RULE_VERSION, "manual_review",
            "Sensitive context flag(s) present: "
            + "; ".join(sorted(sensitive_labels))
            + ". Escalate for specialist human review. These flags must "
              "never be used as adverse evidence or as an adverse "
              "inference, and no determination about any person is made.",
            inputs=sensitive_inputs,
            remediation="Escalate to a qualified human reviewer through "
                        "the sensitive-matter channel; do not use the "
                        "flag in any assessment of a person."))
    elif sensitive_explicit:
        findings.append(finding(
            "CHA_SENSITIVE_CONTEXT", RULE_VERSION, "no_issue_in_scope",
            "No recognised sensitive context flag is recorded in the "
            "input within scope.",
            inputs=sensitive_inputs))
    else:
        findings.append(finding(
            "CHA_SENSITIVE_CONTEXT", RULE_VERSION, "unknown",
            "Cannot tell whether a sensitive context is present: no "
            "sensitive-context field is recorded in the input.",
            inputs=sensitive_inputs, missing=["sensitive_flags"],
            remediation="Record sensitive context flags (empty list if "
                        "none), then rerun."))

    # -- Overall readiness (meta-check; excluded from its own denominator) -
    checked = sum(1 for f in findings if f["status"] != "unknown")
    total = len(findings)
    unknowns = sorted(f["rule_id"] for f in findings
                      if f["status"] == "unknown")
    concerns = sorted(f["rule_id"] for f in findings
                      if f["status"] == "potential_concern")
    manuals = sorted(f["rule_id"] for f in findings
                     if f["status"] == "manual_review")
    completeness = f"{checked}/{total}"
    overall_inputs = {
        "completeness": completeness,
        "checked": str(checked),
        "total": str(total),
        "unknown_checks": _join_sorted(unknowns),
        "potential_concern_checks": _join_sorted(concerns),
        "manual_review_checks": _join_sorted(manuals),
    }
    overall_missing = sorted({
        m for f in findings if f["status"] == "unknown" for m in f["missing"]})
    overall_conflicts = sorted({
        c for f in findings for c in f["conflicts"]})
    if manuals:
        overall_inputs["readiness"] = "not_ready"
        overall = finding(
            "CHA_OVERALL_READINESS", RULE_VERSION, "manual_review",
            f"Not ready: a sensitive-context escalation requires manual "
            f"review. Completeness {completeness} (checked/total; "
            f"unknowns remain in the denominator). This readiness note "
            f"makes no determination about any person.",
            inputs=overall_inputs, missing=overall_missing,
            conflicts=overall_conflicts,
            remediation="Complete the manual sensitive-context review, "
                        "resolve missing fields/concerns, then rerun.")
    elif unknowns:
        overall_inputs["readiness"] = "not_ready"
        overall = finding(
            "CHA_OVERALL_READINESS", RULE_VERSION, "unknown",
            f"Not ready: {len(unknowns)} check(s) are unknown "
            f"({'; '.join(unknowns)}), and a critical unknown blocks any "
            f"ready outcome. Completeness {completeness} (checked/total; "
            f"unknowns remain in the denominator).",
            inputs=overall_inputs, missing=overall_missing,
            conflicts=overall_conflicts,
            remediation="Record the missing fields listed, then rerun.")
    elif concerns:
        overall_inputs["readiness"] = "not_ready"
        overall = finding(
            "CHA_OVERALL_READINESS", RULE_VERSION, "potential_concern",
            f"Not ready: potential concerns remain "
            f"({'; '.join(concerns)}). Completeness {completeness} "
            f"(checked/total). This readiness note makes no "
            f"determination about any person.",
            inputs=overall_inputs, missing=overall_missing,
            conflicts=overall_conflicts,
            remediation="Address each potential concern or record why it "
                        "stands, then rerun for human review.")
    else:
        overall_inputs["readiness"] = "ready_for_human_review"
        overall = finding(
            "CHA_OVERALL_READINESS", RULE_VERSION, "no_issue_in_scope",
            f"Ready for human review within the scope of these "
            f"structured checks (completeness {completeness}). This is "
            f"readiness for a human to review the record, not a "
            f"determination about any person or about the merits.",
            inputs=overall_inputs, missing=overall_missing,
            conflicts=overall_conflicts)

    return sorted(findings + [overall], key=lambda f: f["rule_id"])
