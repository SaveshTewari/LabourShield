"""SYNTHETIC-TEST-ONLY- pay rule fixtures (ZAR)."""
import pytest

from app.rules import pay


STANDARD = dict(annual_earnings="200000", earnings_basis="statutory",
                assessment_date="2026-06-01", hours_scope="standard")


@pytest.mark.parametrize("days_key", ["days_per_week", "days_worked_per_week"])
@pytest.mark.parametrize("weekly,days,status", [(45, 4, "supported_finding"), (40, 5, "unknown")])
def test_missing_daily_hours(days_key, weekly, days, status):
    result = pay.ordinary_hours_screen({**STANDARD, "ordinary_hours_per_week": weekly, days_key: days})
    assert result["status"] == status
    if status == "unknown":
        assert "ordinary_hours_per_day" in result["missing"]
    else:
        assert "36" in result["explanation_plain"]


def test_daily_hours_supplied():
    assert pay.ordinary_hours_screen({**STANDARD, "ordinary_hours_per_week": 40, "days_per_week": 5,
                                      "ordinary_hours_per_day": 8})["status"] == "no_issue_in_scope"


def test_weekly_hours_exceed_longest_day_times_days():
    facts = {**STANDARD, "ordinary_hours_per_week": 40, "days_per_week": 5, "ordinary_hours_per_day": 6}
    result = pay.ordinary_hours_screen(facts)
    assert result["status"] == "unknown" and result["conflicts"]
    assert "30 hours" in result["explanation_plain"]
    assert pay.ordinary_hours_screen({**facts, "ordinary_hours_per_week": 30})["status"] == "no_issue_in_scope"


@pytest.mark.parametrize("day", ["2001-01-01", "2025-03-31"])
def test_unsupported_history(day):
    result = pay.earnings_threshold_flag({"annual_earnings": "124800", "assessment_date": day})
    assert result["status"] == "unavailable"


@pytest.mark.parametrize("day,annual,relation,figure", [
    ("2025-04-01", "124800", "below", "261,748.45"),
    ("2026-04-30", "124800", "below", "261,748.45"),
    pytest.param("2026-05-01", "269900.89", "above", "269,600.90",
                 id="2026-05-01-269900.89-below-269,900.90"),
    pytest.param("2026-05-01", "269900.90", "above", "269,600.90",
                 id="2026-05-01-269900.90-equal to-269,900.90"),
    pytest.param("2026-05-01", "269900.91", "above", "269,600.90",
                 id="2026-05-01-269900.91-above-269,900.90"),
])
def test_announcement_only(day, annual, relation, figure):
    # Historical node IDs retained verbatim. The signed determinations govern expectations.
    result = pay.earnings_threshold_flag({"annual_earnings": annual, "assessment_date": day,
                                         "earnings_basis": "statutory"})
    assert result["status"] == ("not_applicable" if relation == "above" else "no_issue_in_scope")
    assert relation in result["explanation_plain"]
    assert figure in result["explanation_plain"]
    assert "Gazette" in result["explanation_plain"]


@pytest.mark.parametrize("bad", ["NaN", "sNaN", "Infinity", "-Infinity", "1e1000000"])
def test_invalid_decimal(bad):
    facts = {"pay_basis": "monthly", "pay_amount": "10400", "hours_per_week": "40",
             "assessment_date": "2026-05-01", "worker_category": "standard"}
    for key in ("pay_amount", "hours_per_week"):
        assert pay.nmw_screen({**facts, key: bad})["status"] == "unknown"
    assert pay.earnings_threshold_flag({**facts, "annual_earnings": bad})["status"] == "unknown"
    for key in ("ordinary_hours_per_week", "ordinary_hours_per_day", "days_per_week"):
        hours = {"ordinary_hours_per_week": 40, "ordinary_hours_per_day": 8, "days_per_week": 5}
        assert pay.ordinary_hours_screen({**hours, key: bad})["status"] == "unknown"


@pytest.mark.parametrize("basis", ["weekly", "monthly"])
def test_conversion_overflow(basis):
    result = pay.hourly_equivalent({"pay_basis": basis, "pay_amount": "9e999999",
                                    "hours_per_week": "0.1"})
    assert result["status"] == "unknown"
