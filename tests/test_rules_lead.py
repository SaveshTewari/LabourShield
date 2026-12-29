"""Lead-derived golden tests (independence reduced: Agent 18 stopped by
free-tier limit; expectations derived directly from primary PDF texts in
data/sources/ with locators recorded in the rule modules)."""
from datetime import date

from app.rules import pay, dismissal, ccma_dates


def test_nmw_boundary_exact():
    base = {"worker_category": "standard", "assessment_date": date(2026, 3, 15)}
    below = pay.nmw_screen({**base, "pay_amount": "29.99", "pay_basis": "hourly"})
    base.update(sector_scope="none_higher", collective_scope="none_higher", wage_scope="ordinary_cash")
    at = pay.nmw_screen({**base, "pay_amount": "30.23", "pay_basis": "hourly"})
    above = pay.nmw_screen({**base, "pay_amount": "30.24", "pay_basis": "hourly"})
    assert below["status"] == "supported_finding"
    assert at["status"] == "no_issue_in_scope"
    assert above["status"] == "no_issue_in_scope"


def test_nmw_effective_date_and_categories():
    before = pay.nmw_screen({"worker_category": "standard", "assessment_date": date(2026, 2, 28),
                             "pay_amount": "30.23", "pay_basis": "hourly"})
    assert before["status"] == "unavailable"  # pre-Mar-2026 rates unverified in corpus
    epwp = pay.nmw_screen({"worker_category": "epwp", "assessment_date": date(2026, 3, 1),
                           "sector_scope": "none_higher", "collective_scope": "none_higher",
                           "wage_scope": "ordinary_cash", "pay_amount": "16.62", "pay_basis": "hourly"})
    assert epwp["status"] == "no_issue_in_scope"
    unknown_cat = pay.nmw_screen({"worker_category": "hospitality", "assessment_date": date(2026, 3, 1),
                                  "pay_amount": "99", "pay_basis": "hourly"})
    assert unknown_cat["status"] == "unknown"


def test_pay_monthly_needs_denominator_and_invalid_rejected():
    missing = pay.hourly_equivalent({"pay_amount": "6000", "pay_basis": "monthly"})
    assert missing["status"] == "unknown"
    neg = pay.nmw_screen({"worker_category": "standard", "assessment_date": date(2026, 3, 1),
                          "pay_amount": "-5", "pay_basis": "hourly"})
    assert neg["status"] == "potential_concern"
    ok = pay.hourly_equivalent({"pay_amount": "12489.40", "pay_basis": "monthly",
                                "hours_per_week": "45"})
    assert ok["status"] == "ok"


def test_hours_screen():
    context = dict(annual_earnings="200000", earnings_basis="statutory",
                   assessment_date="2026-06-01", hours_scope="standard")
    assert pay.ordinary_hours_screen({**context, "ordinary_hours_per_week": "45", "days_per_week": 5})["status"] == "unknown"
    assert pay.ordinary_hours_screen({**context, "ordinary_hours_per_week": "46", "days_per_week": 5})["status"] == "supported_finding"
    assert pay.ordinary_hours_screen({**context, "ordinary_hours_per_week": "40", "days_per_week": 6,
                                      "ordinary_hours_per_day": "9"})["status"] == "supported_finding"
    assert pay.ordinary_hours_screen({**context, "ordinary_hours_per_week": "40"})["status"] == "unknown"


def test_threshold_unavailable():
    # A date and a verified earnings basis are required.
    assert pay.earnings_threshold_flag({"annual_earnings": "300000"})["status"] == "unknown"
    assert pay.earnings_threshold_flag({"annual_earnings": "300000",
                                        "assessment_date": "2026-06-01"})["status"] == "manual_review"
    assert pay.earnings_threshold_flag({"annual_earnings": "200000",
                                        "assessment_date": "2026-06-01"})["status"] == "manual_review"
    # Unconfirmed totals at the former announcement boundary still require review.
    assert pay.earnings_threshold_flag({"annual_earnings": "269900.90",
                                        "assessment_date": "2026-06-01"})["status"] == "manual_review"
    assert pay.earnings_threshold_flag({"annual_earnings": "269900.91",
                                        "assessment_date": "2026-06-01"})["status"] == "manual_review"


def test_dismissal_procedure():
    full = {k: True for k, _ in dismissal._CHECKS}
    out = dismissal.assess_procedure(full)
    assert out[-1]["status"] == "no_issue_in_scope"
    partial = dismissal.assess_procedure({"notified_of_allegations": True})
    assert partial[-1]["status"] == "unknown"
    assert "opportunity_to_respond" in partial[-1]["missing"]
    assert not any("dismiss" in (f["explanation_plain"] or "").lower().split("recommend")[0]
                   and f["status"] == "supported_finding" for f in out)


def test_ccma_dates_tentative_and_disputed():
    _, missing = ccma_dates.assess_intake({"referral_type": "dismissal", "trigger_date": date(2026, 1, 1)})
    assert missing["deadline"] is None
    findings, a = ccma_dates.assess_intake({"referral_type": "dismissal", "disputed_trigger": False,
                                            "trigger_date": date(2026, 1, 1)})
    # Jan 1 + 30d = Jan 31 2026 (Saturday) -> Rule 3 weekend roll-forward to Mon Feb 2.
    assert a["deadline"] == date(2026, 2, 2) and a["status"] == "tentative"
    assert any(f["status"] == "unavailable" for f in findings)  # commencement unverified
    f2, a2 = ccma_dates.assess_intake({"referral_type": "dismissal", "trigger_date": date(2026, 1, 1),
                                      "disputed_trigger": True})
    assert a2["deadline"] is None
    assert any(f["status"] == "manual_review" for f in f2)
    assert ccma_dates.add_calendar_days(date(2024, 2, 28), 2) == date(2024, 3, 1)  # leap year
