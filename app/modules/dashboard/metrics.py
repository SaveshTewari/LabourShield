"""Pure dashboard metrics (Agent 16) — spec sections 3, 6 and 8.

No I/O, no DB, no clock: callers pass ``as_of`` explicitly. Inputs are plain
lists of dicts (cases / findings / tasks / checklist or correction items).
Every rate is returned together with its numerator and denominator; a zero
denominator yields ``rate is None``, never ``0`` or ``0.0``. Missing/unknown
values are counted in the open (fail-closed), never cast to false/zero.

This module computes no employee risk scores, no probabilities and no
predicted outcomes. Group aggregates with ``n < 5`` are suppressed.
"""
from __future__ import annotations

import statistics
from datetime import date, datetime
from decimal import Decimal, InvalidOperation

METRICS_VERSION = "dashboard-metrics/1.0"
SUPPRESSED_LABEL = "suppressed (n<5)"
MIN_GROUP_N = 5

CLOSED_CASE_STATUSES = frozenset({"closed", "human_closed"})
_COMPLETED_TASK_STATUSES = frozenset(
    {"done", "completed", "complete", "closed", "cancelled", "canceled"}
)
_CORRECTED_VALUES = frozenset(
    {"corrected", "remediated", "complete", "completed", "verified_corrected"}
)
_NOT_CORRECTED_VALUES = frozenset(
    {"not_corrected", "uncorrected", "outstanding", "open", "pending", "in_progress"}
)
_ISSUE_STATUSES = frozenset({"supported_finding", "potential_concern"})

__all__ = [
    "METRICS_VERSION",
    "SUPPRESSED_LABEL",
    "MIN_GROUP_N",
    "CLOSED_CASE_STATUSES",
    "open_cases_by_status",
    "tasks_due",
    "evidence_completeness",
    "unsupported_coverage",
    "median_admin_resolution_days",
    "correction_rate",
    "correction_counts",
    "aggregate_group_comparison",
    "build_dashboard_summary",
]


def _status(item, *keys):
    """Lower-cased status from the first present key, else ''."""
    if not isinstance(item, dict):
        return ""
    for key in keys:
        if key in item and item[key] is not None:
            return str(item[key]).strip().lower()
    return ""


def _parse_date(value):
    """date/datetime/ISO-str -> date, else None. Never raises."""
    if value is None or value == "":
        return None
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    if isinstance(value, str):
        text = value.strip()
        if not text:
            return None
        try:
            return date.fromisoformat(text)
        except ValueError:
            pass
        try:
            return datetime.fromisoformat(text.replace("Z", "+00:00")).date()
        except ValueError:
            return None
    return None


def _first_date(item, keys):
    if not isinstance(item, dict):
        return None
    for key in keys:
        if key in item:
            parsed = _parse_date(item[key])
            if parsed is not None:
                return parsed
    return None


def _numeric(value):
    """int/float/Decimal/numeric-str -> int|float, else None (bools excluded)."""
    if isinstance(value, bool) or value is None or value == "":
        return None
    try:
        dec = Decimal(str(value))
    except (InvalidOperation, ValueError):
        return None
    if not dec.is_finite():
        return None
    return int(dec) if dec == dec.to_integral_value() else float(dec)


def _list_length(value):
    if isinstance(value, (list, tuple, set, frozenset)):
        return len(value)
    if isinstance(value, str):
        return 1 if value.strip() else 0
    return 1 if value else 0


def _sorted_counts(items):
    return {key: items[key] for key in sorted(items)}


# ---------------------------------------------------------------- cases

def open_cases_by_status(cases):
    """Count non-closed cases by status: ``{status: count}`` (keys sorted).

    Closed statuses are ``closed``/``human_closed`` (spec section 6 workflow;
    closure is administrative). A missing/blank status counts under
    ``"unknown"`` rather than being dropped, so counts reconcile with the
    number of cases supplied.
    """
    counts = {}
    for case in cases or ():
        status = _status(case, "status") or "unknown"
        if status in CLOSED_CASE_STATUSES:
            continue
        counts[status] = counts.get(status, 0) + 1
    return _sorted_counts(counts)


def median_admin_resolution_days(cases):
    """Median days to close, closed cases only. Returns ``(median, n)``.

    ``(None, 0)`` when no closed case has usable data. Days come from an
    explicit ``resolution_days``-style numeric field if present, else from
    ``closed_* - opened_*`` dates. Missing/unparseable/negative values are
    excluded from ``n`` (they are not treated as zero days).
    """
    days = []
    for case in cases or ():
        if _status(case, "status") not in CLOSED_CASE_STATUSES:
            continue
        value = None
        if isinstance(case, dict):
            for key in (
                "resolution_days",
                "admin_resolution_days",
                "administrative_resolution_days",
                "resolution_time_days",
            ):
                if key in case and case[key] is not None and case[key] != "":
                    value = _numeric(case[key])
                    break
        if value is None and isinstance(case, dict):
            opened = _first_date(
                case,
                ("opened_at", "opened_date", "opened_on", "created_at",
                 "created_date", "date_opened", "start_date"),
            )
            closed = _first_date(
                case,
                ("closed_at", "closed_date", "closed_on", "resolved_at",
                 "resolved_date", "resolution_date", "end_date"),
            )
            if opened is not None and closed is not None:
                value = (closed - opened).days
        if value is not None and value >= 0:
            days.append(value)
    if not days:
        return (None, 0)
    return (statistics.median(days), len(days))


# ---------------------------------------------------------------- tasks

def _certainty(task):
    """'verified' | 'tentative' | 'unknown' — explicit fields only."""
    if not isinstance(task, dict):
        return "unknown"
    for key in ("certainty", "deadline_certainty", "certainty_level", "verified_status"):
        if key in task and task[key] is not None and str(task[key]).strip():
            value = str(task[key]).strip().lower()
            if value == "verified":
                return "verified"
            if value == "tentative":
                return "tentative"
            return "unknown"
    for key in ("verified", "is_verified"):
        if key in task:
            if task[key] is True:
                return "verified"
            if task[key] is False:
                return "tentative"
            return "unknown"
    return "unknown"


def _task_id(task):
    if not isinstance(task, dict):
        return None
    for key in ("id", "task_id", "task_ref"):
        if task.get(key) not in (None, ""):
            return str(task[key])
    return None


def tasks_due(tasks, as_of):
    """Open tasks due on/before ``as_of``, split verified vs tentative.

    Tentative tasks are NEVER merged into the verified bucket. Tasks with
    no recognised certainty land in ``unknown`` (fail-closed). ``as_of``
    is required (no clock is read); an invalid value raises ``ValueError``.

    Each bucket: ``open_total``, ``due`` (due on/before as_of incl. overdue),
    ``overdue`` (due < as_of), ``due_today``, ``due_after``, ``missing_due_date``,
    ``completed_excluded`` and sorted ``task_ids_due``.
    """
    as_of_date = _parse_date(as_of)
    if as_of_date is None:
        raise ValueError("tasks_due requires a valid as_of date (no clock is read)")

    buckets = {
        name: {
            "open_total": 0,
            "due": 0,
            "overdue": 0,
            "due_today": 0,
            "due_after": 0,
            "missing_due_date": 0,
            "completed_excluded": 0,
            "task_ids_due": [],
        }
        for name in ("verified", "tentative", "unknown")
    }
    for task in tasks or ():
        bucket = buckets[_certainty(task)]
        if _status(task, "status") in _COMPLETED_TASK_STATUSES:
            bucket["completed_excluded"] += 1
            continue
        bucket["open_total"] += 1
        due = _first_date(task, ("due_date", "due_on", "deadline", "due_at"))
        if due is None:
            bucket["missing_due_date"] += 1
            continue
        if due < as_of_date:
            bucket["overdue"] += 1
            bucket["due"] += 1
            task_id = _task_id(task)
            if task_id is not None:
                bucket["task_ids_due"].append(task_id)
        elif due == as_of_date:
            bucket["due_today"] += 1
            bucket["due"] += 1
            task_id = _task_id(task)
            if task_id is not None:
                bucket["task_ids_due"].append(task_id)
        else:
            bucket["due_after"] += 1
    for bucket in buckets.values():
        bucket["task_ids_due"] = sorted(bucket["task_ids_due"])
    return {
        "as_of": as_of_date.isoformat(),
        "verified": buckets["verified"],
        "tentative": buckets["tentative"],
        "unknown": buckets["unknown"],
        "split_note": "verified, tentative and unknown are reported separately; "
                      "tentative tasks are never merged into verified",
    }


# ---------------------------------------------------------------- findings

def evidence_completeness(items):
    """Evidence/checklist completeness with numerator and denominator.

    Denominator includes unknowns (and unavailable findings); ``not_applicable``
    items are excluded from the denominator and reported separately. Returns
    ``rate=None`` when the denominator is 0 — never 0%.

    Classification (first match wins): explicit state fields
    (``evidence_state``/``completeness``/``state``/``checklist_state``), then a
    ``present``/``complete`` bool, then Finding-like fields — a non-empty
    ``missing`` list counts as missing, ``unknown``/``unavailable`` (or
    unresolved ``conflicts``) counts as unknown, ``not_applicable`` is
    excluded, and an assessed status with no missing/conflicts is complete.
    Anything unrecognised counts as unknown (fail-closed).
    """
    complete = missing = unknown = not_applicable = 0
    items = list(items or ())
    for item in items:
        if not isinstance(item, dict):
            unknown += 1
            continue
        state = _status(item, "evidence_state", "completeness", "state", "checklist_state")
        if state in ("present", "complete", "completed", "verified", "confirmed", "available"):
            complete += 1
            continue
        if state in ("missing", "absent", "not_present", "incomplete"):
            missing += 1
            continue
        if state in ("not_applicable", "na", "n/a"):
            not_applicable += 1
            continue
        if state:
            unknown += 1
            continue
        bool_key = next((k for k in ("present", "complete") if k in item), None)
        if bool_key is not None:
            if item[bool_key] is True:
                complete += 1
            elif item[bool_key] is False:
                missing += 1
            else:
                unknown += 1
            continue
        status = _status(item, "status")
        if status == "not_applicable":
            not_applicable += 1
        elif status in ("unknown", "unavailable", ""):
            unknown += 1
        elif _list_length(item.get("missing")) > 0:
            missing += 1
        elif _list_length(item.get("conflicts")) > 0:
            unknown += 1
        elif status in ("supported_finding", "potential_concern",
                        "no_issue_in_scope", "manual_review"):
            complete += 1
        else:
            unknown += 1
    denominator = complete + missing + unknown
    return {
        "numerator": complete,
        "denominator": denominator,
        "rate": (complete / denominator) if denominator else None,
        "complete": complete,
        "missing": missing,
        "unknown": unknown,
        "not_applicable": not_applicable,
        "total_items": len(items),
    }


def unsupported_coverage(findings):
    """Count findings with no usable rule coverage (``unavailable``).

    Counts status ``unavailable`` or an explicit ``coverage_status`` of
    ``unsupported``. Returns count, denominator (findings supplied) and the
    sorted rule_ids counted.
    """
    findings = list(findings or ())
    rule_ids = set()
    count = 0
    for finding in findings:
        if not isinstance(finding, dict):
            continue
        if _status(finding, "status") == "unavailable" or \
                _status(finding, "coverage_status") == "unsupported":
            count += 1
            rule_id = finding.get("rule_id")
            if rule_id not in (None, ""):
                rule_ids.add(str(rule_id))
    return {
        "count": count,
        "total": len(findings),
        "denominator": len(findings),
        "rule_ids": sorted(rule_ids),
        "unsupported_rule_ids": sorted(rule_ids),
    }


def _correction_class(item):
    """'corrected' | 'not_corrected' | 'unknown' (not assessed)."""
    if not isinstance(item, dict):
        return "unknown"
    if "before_status" in item or "after_status" in item:
        before = _status(item, "before_status")
        after = _status(item, "after_status")
        if before in _ISSUE_STATUSES:
            return "corrected" if after == "no_issue_in_scope" else "not_corrected"
        return "unknown"
    if "corrected" in item:
        if item["corrected"] is True:
            return "corrected"
        if item["corrected"] is False:
            return "not_corrected"
        return "unknown"
    correction = _status(item, "correction_status", "correction_state", "remediation_status")
    if correction in _CORRECTED_VALUES:
        return "corrected"
    if correction in _NOT_CORRECTED_VALUES:
        return "not_corrected"
    if correction:
        return "unknown"
    status = _status(item, "status")
    if status in _CORRECTED_VALUES:
        return "corrected"
    if status in _NOT_CORRECTED_VALUES:
        return "not_corrected"
    return "unknown"


def correction_counts(items):
    """``(corrected, total_assessed)`` — assessed excludes unknowns."""
    result = correction_rate(items)
    return (result["corrected"], result["total_assessed"])


def correction_rate(items):
    """Correction rate with denominator. ``rate=None`` if denominator is 0.

    Assessed items are those carrying correction information: a ``corrected``
    bool, a ``correction_status``, a corrected-style ``status``, or a
    before/after recheck pair (issue before, ``no_issue_in_scope`` after =
    corrected; anything else after an issue = not corrected, since an
    unknown/manual/unavailable recheck never clears a finding). Items with
    no correction information (e.g. freshly generated Findings) are reported
    as ``unknown`` and excluded from the denominator — they are not silently
    counted as uncorrected.
    """
    items = list(items or ())
    corrected = not_corrected = unknown = 0
    for item in items:
        cls = _correction_class(item)
        if cls == "corrected":
            corrected += 1
        elif cls == "not_corrected":
            not_corrected += 1
        else:
            unknown += 1
    denominator = corrected + not_corrected
    return {
        "corrected": corrected,
        "total_assessed": denominator,
        "denominator": denominator,
        "rate": (corrected / denominator) if denominator else None,
        "not_corrected": not_corrected,
        "unknown": unknown,
        "total_items": len(items),
    }


# ---------------------------------------------------------------- groups

def aggregate_group_comparison(records, group_by, value_by=None):
    """Per-group aggregate, suppressing small cells (``n < 5``).

    ``group_by``/``value_by`` are field names or callables taking a record.
    A group with fewer than 5 records maps to the exact string
    ``'suppressed (n<5)'`` and nothing about that group (not even its median)
    is disclosed. Groups with ``n >= 5`` map to
    ``{n, values_n, missing_values, median}`` — ``median`` over the numeric
    ``value_by`` values (``None`` if none), or over counts when ``value_by``
    is omitted (median is then ``None`` and ``values_n`` is 0). Missing group
    labels bucket under ``"unknown"``. Keys are sorted for determinism.
    """
    if not (isinstance(group_by, str) or callable(group_by)):
        raise TypeError("group_by must be a field name or a callable")
    if value_by is not None and not (isinstance(value_by, str) or callable(value_by)):
        raise TypeError("value_by must be a field name, a callable or None")

    def extract(record, key):
        if callable(key):
            try:
                return key(record)
            except Exception:
                return None
        return record.get(key) if isinstance(record, dict) else None

    groups = {}
    for record in records or ():
        raw_label = extract(record, group_by)
        label = str(raw_label).strip() if raw_label not in (None, "") else "unknown"
        bucket = groups.setdefault(label, {"n": 0, "values": [], "missing_values": 0})
        bucket["n"] += 1
        if value_by is not None:
            number = _numeric(extract(record, value_by))
            if number is None:
                bucket["missing_values"] += 1
            else:
                bucket["values"].append(number)

    result = {}
    for label in sorted(groups):
        bucket = groups[label]
        if bucket["n"] < MIN_GROUP_N:
            result[label] = SUPPRESSED_LABEL
        else:
            result[label] = {
                "n": bucket["n"],
                "values_n": len(bucket["values"]),
                "missing_values": bucket["missing_values"],
                "median": statistics.median(bucket["values"]) if bucket["values"] else None,
            }
    return result


# ---------------------------------------------------------------- summary

def build_dashboard_summary(cases=(), findings=(), tasks=(), *, as_of,
                            correction_items=None, group_records=None,
                            group_by=None, value_by=None):
    """Aggregate every dashboard metric into one reconcileable dict.

    ``correction_items`` defaults to ``findings``. ``group_comparison`` is
    ``None`` unless ``group_by`` is supplied. No risk scores, probabilities
    or predicted outcomes are included.
    """
    cases = list(cases or ())
    findings = list(findings or ())
    tasks = list(tasks or ())
    open_by_status = open_cases_by_status(cases)
    median, median_n = median_admin_resolution_days(cases)
    return {
        "formula_version": METRICS_VERSION,
        "as_of": _parse_date(as_of).isoformat() if _parse_date(as_of) else None,
        "open_cases_by_status": open_by_status,
        "open_cases_total": sum(open_by_status.values()),
        "cases_total": len(cases),
        "closed_cases_total": len(cases) - sum(open_by_status.values()),
        "tasks_due": tasks_due(tasks, as_of),
        "evidence_completeness": evidence_completeness(findings),
        "unsupported_coverage": unsupported_coverage(findings),
        "median_admin_resolution_days": {
            "median_days": median,
            "n": median_n,
            "unit": "days",
            "closed_only": True,
        },
        "correction_rate": correction_rate(
            findings if correction_items is None else correction_items
        ),
        "group_comparison": (
            aggregate_group_comparison(
                cases if group_records is None else group_records, group_by, value_by
            )
            if group_by is not None else None
        ),
    }
