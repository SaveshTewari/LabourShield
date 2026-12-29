"""Dashboard metrics tests (Agent 16) — spec sections 3, 6, 8."""
from datetime import date

import pytest

from app.modules.dashboard.metrics import (
    SUPPRESSED_LABEL,
    aggregate_group_comparison,
    build_dashboard_summary,
    correction_counts,
    correction_rate,
    evidence_completeness,
    median_admin_resolution_days,
    open_cases_by_status,
    tasks_due,
    unsupported_coverage,
)

AS_OF = date(2026, 12, 15)


# ---------------------------------------------------------- open cases

def test_open_cases_by_status_excludes_closed_and_buckets_missing():
    cases = [
        {"status": "intake"},
        {"status": "Intake"},
        {"status": "fact_review"},
        {"status": "closed"},
        {"status": "human_closed"},
        {"status": "reopened"},
        {},  # missing status -> unknown, never dropped, never assumed closed
    ]
    result = open_cases_by_status(cases)
    assert result == {"fact_review": 1, "intake": 2, "reopened": 1, "unknown": 1}
    assert list(result) == sorted(result)  # deterministic key order
    assert sum(result.values()) + 2 == len(cases)  # reconciles with input


def test_open_cases_by_status_empty():
    assert open_cases_by_status([]) == {}
    assert open_cases_by_status(None) == {}


# ---------------------------------------------------------- tasks due

def _task(task_id, due, verified="verified", status=None):
    task = {"id": task_id, "due_date": due, "verified": verified}
    if status is not None:
        task["status"] = status
    return task


def test_tasks_due_verified_tentative_split_never_merged():
    tasks = [
        _task("V-OVERDUE", date(2026, 12, 14), True),
        _task("V-TODAY", AS_OF, True),
        _task("V-FUTURE", date(2026, 12, 20), True),
        _task("T-OVERDUE", date(2026, 12, 10), False),
        _task("T-TODAY", AS_OF, False),
        {"id": "T-NODATE", "certainty": "tentative", "due_date": None},
        {"id": "U-1", "due_date": date(2026, 12, 1)},  # no certainty -> unknown
        _task("V-DONE", date(2026, 12, 1), True, status="completed"),
    ]
    result = tasks_due(tasks, AS_OF)
    verified, tentative, unknown = (
        result["verified"], result["tentative"], result["unknown"]
    )
    assert (verified["open_total"], verified["due"], verified["overdue"],
            verified["due_today"], verified["due_after"],
            verified["completed_excluded"]) == (3, 2, 1, 1, 1, 1)
    assert verified["task_ids_due"] == ["V-OVERDUE", "V-TODAY"]
    # Tentative overdue/today stay in the tentative bucket only.
    assert (tentative["open_total"], tentative["due"], tentative["overdue"],
            tentative["due_today"], tentative["missing_due_date"]) == (3, 2, 1, 1, 1)
    assert tentative["task_ids_due"] == ["T-OVERDUE", "T-TODAY"]
    assert "T-OVERDUE" not in verified["task_ids_due"]
    assert (unknown["open_total"], unknown["due"]) == (1, 1)
    assert result["as_of"] == "2026-12-15"


def test_tasks_due_certainty_field_and_iso_strings():
    tasks = [
        {"task_id": "A", "certainty": "verified", "due_date": "2026-12-15"},
        {"task_id": "B", "certainty": "tentative", "deadline": "2026-12-14"},
        {"task_id": "C", "certainty": "something-else", "due_date": "2026-12-14"},
    ]
    result = tasks_due(tasks, "2026-12-15")
    assert result["verified"]["due_today"] == 1
    assert result["tentative"]["overdue"] == 1
    assert result["unknown"]["overdue"] == 1  # unrecognised certainty, fail-closed


def test_tasks_due_requires_explicit_as_of_no_clock():
    with pytest.raises(ValueError):
        tasks_due([], None)
    with pytest.raises(ValueError):
        tasks_due([], "not-a-date")


# ---------------------------------------------------------- evidence completeness

def test_evidence_completeness_zero_denominator_is_none_not_zero_percent():
    for items in ([], [{"status": "not_applicable"}, {"status": "not_applicable"}]):
        result = evidence_completeness(items)
        assert result["denominator"] == 0
        assert result["rate"] is None
        assert result["numerator"] == 0


def test_evidence_completeness_includes_unknowns_in_denominator():
    items = [
        {"status": "supported_finding", "missing": [], "conflicts": []},   # complete
        {"status": "no_issue_in_scope", "missing": []},                    # complete
        {"status": "potential_concern", "missing": ["employee_response"]},  # missing
        {"status": "unknown"},                                             # unknown
        {"status": "unavailable"},                                         # unknown
        {"status": "manual_review", "conflicts": ["date conflict"]},       # unknown
        {"present": False},                                                # missing
        {"present": True},                                                 # complete
        {"status": "not_applicable"},                                      # excluded
        "not-a-dict",                                                      # unknown
    ]
    result = evidence_completeness(items)
    assert result["complete"] == 3
    assert result["missing"] == 2
    assert result["unknown"] == 4
    assert result["not_applicable"] == 1
    assert result["numerator"] == 3
    assert result["denominator"] == 9  # unknowns included, NA excluded
    assert result["rate"] == pytest.approx(3 / 9)
    assert result["total_items"] == 10


def test_evidence_completeness_unknown_only_rate_is_zero_over_denominator():
    result = evidence_completeness([{"status": "unknown"}])
    assert result["denominator"] == 1
    assert result["rate"] == 0.0  # 0/1 assessed — distinct from denominator-0 None


# ---------------------------------------------------------- unsupported coverage

def test_unsupported_coverage_counts_unavailable_with_rule_ids():
    findings = [
        {"rule_id": "R-2", "status": "unavailable"},
        {"rule_id": "R-1", "status": "unavailable"},
        {"rule_id": "R-1", "status": "coverage_status: x"},  # not counted
        {"rule_id": "R-3", "status": "supported_finding"},
        {"rule_id": "R-4", "coverage_status": "unsupported"},
    ]
    result = unsupported_coverage(findings)
    assert result["count"] == 3
    assert result["total"] == 5
    assert result["denominator"] == 5
    assert result["rule_ids"] == ["R-1", "R-2", "R-4"]
    assert unsupported_coverage([]) == {
        "count": 0, "total": 0, "denominator": 0,
        "rule_ids": [], "unsupported_rule_ids": [],
    }


# ---------------------------------------------------------- median resolution

def _closed(days, opened=date(2026, 11, 1)):
    from datetime import timedelta
    return {"status": "closed", "opened_date": opened,
            "closed_date": opened + timedelta(days=days)}


def test_median_admin_resolution_days_odd_and_even_n():
    odd = [_closed(10), _closed(30), _closed(20)]
    assert median_admin_resolution_days(odd) == (20, 3)
    even = [_closed(10), _closed(20), _closed(30), _closed(41)]
    median, n = median_admin_resolution_days(even)
    assert n == 4
    assert median == pytest.approx(25.0)  # mean of two middle values


def test_median_admin_resolution_days_closed_only_and_empty():
    assert median_admin_resolution_days([]) == (None, 0)
    cases = [
        _closed(10),
        {"status": "intake", "resolution_days": 999},  # open: ignored
        {"status": "closed", "resolution_days": 20},   # explicit numeric days
        {"status": "closed"},                          # no data: excluded from n
        {"status": "closed", "opened_date": date(2026, 12, 10),
         "closed_date": date(2026, 12, 1)},            # negative: excluded
    ]
    median, n = median_admin_resolution_days(cases)
    assert (median, n) == (15.0, 2)


# ---------------------------------------------------------- correction rate

def test_correction_rate_carries_denominator_and_none_on_zero():
    items = [{"corrected": True}, {"corrected": True}, {"corrected": False}]
    result = correction_rate(items)
    assert result["corrected"] == 2
    assert result["total_assessed"] == 3
    assert result["denominator"] == 3
    assert result["rate"] == pytest.approx(2 / 3)
    assert correction_counts(items) == (2, 3)

    for empty_items in ([], [{"corrected": None}], [{"status": "unknown"}],
                        [{"status": "supported_finding"}]):  # no correction info
        result = correction_rate(empty_items)
        assert result["denominator"] == 0
        assert result["rate"] is None
        assert correction_counts(empty_items) == (0, 0)


def test_correction_rate_before_after_recheck_never_clears_on_unknown():
    items = [
        {"before_status": "supported_finding", "after_status": "no_issue_in_scope"},
        {"before_status": "supported_finding", "after_status": "unknown"},
        {"before_status": "potential_concern", "after_status": "manual_review"},
        {"correction_status": "corrected"},
        {"correction_status": "outstanding"},
    ]
    result = correction_rate(items)
    assert result["corrected"] == 2
    assert result["total_assessed"] == 5
    assert result["rate"] == pytest.approx(2 / 5)


# ---------------------------------------------------------- group suppression

def test_aggregate_group_comparison_suppresses_n4_but_not_n5():
    records = (
        [{"group": "small", "value": 100}] * 4
        + [{"group": "large", "value": v} for v in (10, 20, 30, 40, 50)]
    )
    result = aggregate_group_comparison(records, "group", "value")
    assert result["small"] == SUPPRESSED_LABEL == "suppressed (n<5)"
    assert isinstance(result["small"], str)  # no median/count leaked for the group
    assert result["large"] == {"n": 5, "values_n": 5, "missing_values": 0, "median": 30}
    assert list(result) == sorted(result)


def test_aggregate_group_comparison_counts_only_missing_labels_and_values():
    records = [{"value": 7}] * 5 + [{"group": "g", "value": "not-numeric"}] * 5
    result = aggregate_group_comparison(records, "group", "value")
    assert result["unknown"]["n"] == 5
    assert result["unknown"]["median"] == 7
    assert result["g"]["values_n"] == 0
    assert result["g"]["missing_values"] == 5
    assert result["g"]["median"] is None
    # Without value_by there is no invented median.
    counts_only = aggregate_group_comparison(records, "group")
    assert counts_only["unknown"] == {
        "n": 5, "values_n": 0, "missing_values": 0, "median": None}


def test_aggregate_group_comparison_rejects_bad_keys():
    with pytest.raises(TypeError):
        aggregate_group_comparison([], group_by=123)


# ---------------------------------------------------------- summary / determinism

def _summary_inputs():
    cases = [
        {"id": "C1", "status": "intake", "opened_date": date(2026, 12, 1)},
        {"id": "C2", "status": "closed", "opened_date": date(2026, 11, 1),
         "closed_date": date(2026, 11, 11)},
        {"id": "C3", "status": "closed", "opened_date": date(2026, 11, 1),
         "closed_date": date(2026, 11, 21)},
        {"id": "C4", "status": "fact_review"},
    ]
    findings = [
        {"rule_id": "R1", "status": "supported_finding", "missing": [], "conflicts": []},
        {"rule_id": "R2", "status": "unavailable"},
        {"rule_id": "R3", "status": "unknown"},
    ]
    tasks = [
        {"id": "T1", "verified": True, "due_date": date(2026, 12, 14)},
        {"id": "T2", "verified": False, "due_date": date(2026, 12, 14)},
    ]
    corrections = [{"corrected": True}, {"corrected": False}]
    return cases, findings, tasks, corrections


def test_build_dashboard_summary_reconciles_and_zero_state_rates_are_none():
    cases, findings, tasks, corrections = _summary_inputs()
    summary = build_dashboard_summary(
        cases, findings, tasks, as_of=AS_OF, correction_items=corrections)
    assert summary["open_cases_by_status"] == {"fact_review": 1, "intake": 1}
    assert summary["open_cases_total"] == 2
    assert summary["cases_total"] == 4
    assert summary["closed_cases_total"] == 2
    assert summary["median_admin_resolution_days"] == {
        "median_days": 15.0, "n": 2, "unit": "days", "closed_only": True}
    assert summary["evidence_completeness"]["denominator"] == 3
    assert summary["unsupported_coverage"]["count"] == 1
    assert summary["correction_rate"]["rate"] == pytest.approx(0.5)
    assert summary["tasks_due"]["verified"]["overdue"] == 1
    assert summary["tasks_due"]["tentative"]["overdue"] == 1
    assert summary["group_comparison"] is None

    empty = build_dashboard_summary([], [], [], as_of=AS_OF)
    assert empty["evidence_completeness"]["rate"] is None
    assert empty["correction_rate"]["rate"] is None
    assert empty["median_admin_resolution_days"]["median_days"] is None
    assert empty["median_admin_resolution_days"]["n"] == 0
    assert empty["open_cases_total"] == 0


def test_build_dashboard_summary_has_no_risk_probability_or_score_keys():
    cases, findings, tasks, corrections = _summary_inputs()
    summary = build_dashboard_summary(
        cases, findings, tasks, as_of=AS_OF, correction_items=corrections)

    def keys(obj):
        if isinstance(obj, dict):
            for key, value in obj.items():
                yield str(key).lower()
                yield from keys(value)
        elif isinstance(obj, (list, tuple)):
            for value in obj:
                yield from keys(value)

    found = set(keys(summary))
    assert not any(word in key for key in found
                   for word in ("risk", "probab", "score", "predict"))


def test_metrics_are_deterministic_under_shuffled_input():
    cases, findings, tasks, corrections = _summary_inputs()
    forward = build_dashboard_summary(
        cases, findings, tasks, as_of=AS_OF, correction_items=corrections,
        group_records=cases, group_by="status")
    shuffled = build_dashboard_summary(
        list(reversed(cases)), list(reversed(findings)), list(reversed(tasks)),
        as_of=AS_OF, correction_items=list(reversed(corrections)),
        group_records=list(reversed(cases)), group_by="status")
    assert forward == shuffled
    assert list(forward["open_cases_by_status"]) == list(shuffled["open_cases_by_status"])
    assert tasks_due(tasks, AS_OF) == tasks_due(list(reversed(tasks)), AS_OF)
