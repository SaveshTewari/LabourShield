"""Targeted synthetic regression tests for BDR-05."""
from datetime import date
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.rules import pay


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("LS_DB", str(tmp_path / "personal.db"))
    monkeypatch.setenv("LS_DEMO_DB", str(tmp_path / "demo.db"))
    return TestClient(app)


# --- Item 1: NEW-BENCH-DEF-01 (earnings_threshold_flag) ---

@pytest.mark.parametrize("basis,annual,relation,expected_display", [
    ("gross", "120000", "below", "120,000"),
    ("gross", "269600.89", "below", "269,600.89"),
    ("gross", "269600.90", "equal to", "269,600.90"),
    ("unknown", "200000", "below", "200,000"),
    ("unknown", "269600.90", "equal to", "269,600.90"),
])
def test_threshold_non_statutory_at_or_below_clears_safely(basis, annual, relation, expected_display):
    f = pay.earnings_threshold_flag({
        "annual_earnings": annual,
        "earnings_basis": basis,
        "assessment_date": "2026-05-01",
    })
    assert f["status"] == "no_issue_in_scope"
    assert f["inputs"]["relation"] == relation
    assert f["missing"] == []
    assert f["explanation_plain"].startswith(f"Gross/unconfirmed earnings of R{expected_display} are {relation} ")
    assert "only reduce countable earnings" in f["explanation_plain"]


@pytest.mark.parametrize("basis,annual", [
    ("gross", "269600.91"),
    ("gross", "315000"),
    ("unknown", "269600.91"),
    ("unknown", "269750"),
    ("gross", "269601"),
])
def test_threshold_non_statutory_above_stays_manual_review(basis, annual):
    f = pay.earnings_threshold_flag({
        "annual_earnings": annual,
        "earnings_basis": basis,
        "assessment_date": "2026-05-01",
    })
    assert f["status"] == "manual_review"
    assert "earnings_basis" in f["missing"]
    assert "relation" not in f["inputs"]


@pytest.mark.parametrize("basis", [None, "", "   "])
def test_threshold_missing_basis_remains_gated(basis):
    facts = {"annual_earnings": "200000", "assessment_date": "2026-05-01"}
    if basis is not None:
        facts["earnings_basis"] = basis
    f = pay.earnings_threshold_flag(facts)
    assert f["status"] == "manual_review"
    assert "earnings_basis" in f["missing"]


def test_threshold_prev_period_gross_boundary():
    at = pay.earnings_threshold_flag({
        "annual_earnings": "261748.45",
        "earnings_basis": "gross",
        "assessment_date": "2026-04-30",
    })
    above = pay.earnings_threshold_flag({
        "annual_earnings": "261748.46",
        "earnings_basis": "gross",
        "assessment_date": "2026-04-30",
    })
    assert at["status"] == "no_issue_in_scope" and at["inputs"]["relation"] == "equal to"
    assert above["status"] == "manual_review" and "earnings_basis" in above["missing"]


def test_threshold_missing_annual_does_not_clear():
    low_implied = pay.earnings_threshold_flag({
        "assessment_date": "2026-05-01",
        "pay_basis": "monthly",
        "pay_amount": "5000",
    })
    assert low_implied["status"] == "unknown"
    assert "annual_earnings" in low_implied["missing"]
    assert "R60,000.00" in low_implied["explanation_plain"]
    assert "not cleared" in low_implied["explanation_plain"]

    low_hourly = pay.earnings_threshold_flag({
        "assessment_date": "2026-05-01",
        "pay_basis": "hourly",
        "pay_amount": "30.23",
        "hours_per_week": "45",
    })
    assert low_hourly["status"] == "unknown"
    assert "annual_earnings" in low_hourly["missing"]
    assert "R70,738.20" in low_hourly["explanation_plain"]

    no_pay = pay.earnings_threshold_flag({"assessment_date": "2026-05-01"})
    assert no_pay["status"] == "unknown"
    assert "annual_earnings" in no_pay["missing"]
    assert "annualisation" not in no_pay["explanation_plain"]


def test_threshold_gross_below_unblocks_hours_screen_and_above_blocks(client):
    base = dict(
        assessment_date="2026-05-01",
        earnings_basis="gross",
        hours_scope="standard",
        days_per_week="5",
        ordinary_hours_per_week="50",
        ordinary_hours_per_day="10",
        worker_category="standard",
        pay_basis="monthly",
        pay_amount="15000",
    )
    below = pay.ordinary_hours_screen(dict(base, annual_earnings="180000"))
    assert below["status"] == "supported_finding"
    assert below["inputs"]["relation"] == "below"

    above = pay.ordinary_hours_screen(dict(base, annual_earnings="315000"))
    assert above["status"] == "manual_review"

    r_below = client.post("/app/pay", data=dict(base, annual_earnings="180000"))
    assert r_below.status_code == 200
    assert "Gross/unconfirmed earnings of R180,000" in r_below.text
    assert "45-hour weekly maximum" in r_below.text

    r_above = client.post("/app/pay", data=dict(base, annual_earnings="315000"))
    assert r_above.status_code == 200
    assert "45-hour weekly maximum" not in r_above.text


# --- Item 2: NEW-BENCH-DEF-02 (nmw_screen missing/unknown worker_category) ---

@pytest.mark.parametrize("cat", [None, "", "unknown", "hospitality"])
def test_nmw_missing_category_shows_indicative_rate_stays_unknown(cat):
    facts = {
        "assessment_date": "2026-05-01",
        "pay_amount": "4500",
        "pay_basis": "monthly",
        "hours_per_week": "45",
    }
    if cat is not None:
        facts["worker_category"] = cat
    f = pay.nmw_screen(facts)
    assert f["status"] == "unknown"
    assert "worker_category" in f["missing"]
    assert "R23.08/h" in f["explanation_plain"]
    assert f["inputs"]["indicative_hourly_rate"]
    assert Decimal(f["inputs"]["indicative_hourly_rate"]).quantize(Decimal("0.01")) == Decimal("23.08")
    assert "context only" in f["explanation_plain"]
    assert "30.23" not in f["explanation_plain"]
    assert "minimum" not in f["inputs"]
    assert "shortfall_per_hour" not in f["inputs"]


def test_nmw_missing_category_weekly_and_hourly_and_guards():
    wk = pay.nmw_screen({
        "assessment_date": "2026-05-01",
        "pay_amount": "1000",
        "pay_basis": "weekly",
        "hours_per_week": "40",
    })
    assert wk["status"] == "unknown" and "R25.00/h" in wk["explanation_plain"]

    hr = pay.nmw_screen({
        "assessment_date": "2026-05-01",
        "pay_amount": "35.5",
        "pay_basis": "hourly",
    })
    assert hr["status"] == "unknown" and "R35.50/h" in hr["explanation_plain"]

    no_hours = pay.nmw_screen({
        "assessment_date": "2026-05-01",
        "pay_amount": "4500",
        "pay_basis": "monthly",
    })
    assert no_hours["status"] == "unknown"
    assert "indicative_hourly_rate" not in no_hours["inputs"]

    conflict = pay.nmw_screen({
        "assessment_date": "2026-05-01",
        "pay_amount": "4500",
        "pay_basis": "monthly",
        "hours_per_week": "40",
        "ordinary_hours_per_week": "45",
    })
    assert conflict["status"] == "unknown"
    assert "indicative_hourly_rate" not in conflict["inputs"]

    zero_pay = pay.nmw_screen({
        "assessment_date": "2026-05-01",
        "pay_amount": "0",
        "pay_basis": "monthly",
        "hours_per_week": "45",
    })
    assert zero_pay["status"] == "unknown"
    assert "indicative_hourly_rate" not in zero_pay["inputs"]


def test_nmw_sd1_never_assumes_national_pass():
    # R30.50/h exceeds national R30.23 but is below SD1 Area A R33.27.
    sd1_breach = pay.nmw_screen({
        "worker_category": "standard",
        "assessment_date": "2026-05-15",
        "pay_amount": "30.50",
        "pay_basis": "hourly",
        "hours_per_week": "45",
        "sector_scope": "contract_cleaning",
        "cleaning_area": "A",
        "collective_scope": "none_higher",
        "wage_scope": "ordinary_cash",
    })
    assert sd1_breach["status"] == "supported_finding"
    assert sd1_breach["inputs"]["minimum"] == "33.27"
    assert sd1_breach["inputs"]["shortfall_per_hour"] == "2.77"
    assert sd1_breach["inputs"]["shortfall_per_week"] == "124.65"

    sd1_unresolved = pay.nmw_screen({
        "worker_category": "standard",
        "assessment_date": "2026-05-15",
        "pay_amount": "30.50",
        "pay_basis": "hourly",
        "sector_scope": "contract_cleaning",
        "wage_scope": "ordinary_cash",
    })
    assert sd1_unresolved["status"] == "unknown"
    assert "cleaning_area" in sd1_unresolved["missing"]


# --- Item 3: NMW shortfall Rand arithmetic + DEL / CCMA s73A next steps ---

def test_nmw_national_shortfall_arithmetic_and_next_steps():
    f = pay.nmw_screen({
        "worker_category": "standard",
        "assessment_date": "2026-05-01",
        "pay_amount": "25.00",
        "pay_basis": "hourly",
        "hours_per_week": "45",
        "sector_scope": "none_higher",
        "collective_scope": "none_higher",
        "wage_scope": "ordinary_cash",
    })
    assert f["status"] == "supported_finding"
    assert f["inputs"]["shortfall_per_hour"] == "5.23"
    assert f["inputs"]["shortfall_per_week"] == "235.35"
    assert "Shortfall R5.23/hour" in f["explanation_plain"]
    assert "R235.35/week at 45 h/week" in f["explanation_plain"]
    assert "Department of Employment and Labour (DEL)" in f["explanation_plain"]
    assert "CCMA BCEA s73A" in f["explanation_plain"]
    assert f["remediation"] and "DEL" in f["remediation"] and "s73A" in f["remediation"]


def test_nmw_monthly_shortfall_unrounded_and_hourly_without_hours():
    monthly = pay.nmw_screen({
        "worker_category": "standard",
        "assessment_date": "2026-05-01",
        "pay_amount": "4000",
        "pay_basis": "monthly",
        "hours_per_week": "45",
    })
    assert monthly["status"] == "supported_finding"
    expected_hr = Decimal("30.23") - (Decimal("4000") * 12 / (Decimal("45") * 52))
    assert Decimal(monthly["inputs"]["shortfall_per_hour"]) == expected_hr
    assert Decimal(monthly["inputs"]["shortfall_per_week"]) == expected_hr * Decimal("45")
    assert "before rounding" in monthly["explanation_plain"]
    assert "Department of Employment and Labour (DEL)" in monthly["explanation_plain"]

    no_h = pay.nmw_screen({
        "worker_category": "standard",
        "assessment_date": "2026-05-01",
        "pay_amount": "25.00",
        "pay_basis": "hourly",
    })
    assert no_h["status"] == "supported_finding"
    assert no_h["inputs"]["shortfall_per_hour"] == "5.23"
    assert "shortfall_per_week" not in no_h["inputs"]
    assert "weekly shortfall" not in no_h["explanation_plain"]


def test_nmw_non_breach_has_no_shortfall_or_del_next_steps():
    ok = pay.nmw_screen({
        "worker_category": "standard",
        "assessment_date": "2026-05-01",
        "pay_amount": "30.23",
        "pay_basis": "hourly",
        "hours_per_week": "45",
        "sector_scope": "none_higher",
        "collective_scope": "none_higher",
        "wage_scope": "ordinary_cash",
    })
    assert ok["status"] == "no_issue_in_scope"
    assert "shortfall_per_hour" not in ok["inputs"]
    assert "shortfall_per_week" not in ok["inputs"]
    assert "s73A" not in ok["explanation_plain"]
    assert ok["remediation"] is None

    mr = pay.nmw_screen({
        "worker_category": "standard",
        "assessment_date": "2026-05-01",
        "pay_amount": "25.00",
        "pay_basis": "hourly",
        "wage_scope": "exception_or_mixed",
    })
    assert mr["status"] == "manual_review"
    assert "shortfall_per_hour" not in mr["inputs"]
    assert "s73A" not in mr["explanation_plain"]


# --- Item 4: BCEA s10(1)(b) 10h/week overtime ceiling note ---

def test_hours_s10_overtime_ceiling_note():
    base = dict(
        annual_earnings="200000",
        earnings_basis="statutory",
        assessment_date="2026-05-01",
        hours_scope="standard",
        days_per_week="5",
        ordinary_hours_per_day="12",
    )
    over = pay.ordinary_hours_screen(dict(base, ordinary_hours_per_week="56"))
    assert over["status"] == "supported_finding"
    assert "BCEA s10(1)(b)" in over["explanation_plain"]
    assert "10-hour/week overtime ceiling" in over["explanation_plain"]
    assert "compressed-week" in over["explanation_plain"]
    assert "Sunday" in over["explanation_plain"]
    assert "night-work" in over["explanation_plain"]
    assert any(r.get("section") == "s10(1)(b)" and r.get("locator") == "PDF p.8 (printed p.14)"
               for r in over["source_refs"])

    # Gross earnings below threshold still gets s10(1)(b) ceiling note.
    gross_over = pay.ordinary_hours_screen(dict(base, earnings_basis="gross", ordinary_hours_per_week="60"))
    assert gross_over["status"] == "supported_finding"
    assert "BCEA s10(1)(b)" in gross_over["explanation_plain"]

    # Boundary: 55h/w exactly does NOT trigger the >55h s10(1)(b) note.
    at_55 = pay.ordinary_hours_screen(dict(base, ordinary_hours_per_week="55"))
    assert at_55["status"] == "supported_finding"
    assert "s10(1)(b)" not in at_55["explanation_plain"]

    # Excluded under s6(3): NO s9 or s10(1)(b) note.
    excluded = pay.ordinary_hours_screen(dict(base, annual_earnings="300000", ordinary_hours_per_week="60"))
    assert excluded["status"] == "not_applicable"
    assert "s10(1)(b)" not in excluded["explanation_plain"]

    # Unconfirmed scope: NO s10(1)(b) note.
    variation = pay.ordinary_hours_screen(dict(base, hours_scope="exception_or_variation", ordinary_hours_per_week="60"))
    assert variation["status"] == "manual_review"
    assert "s10(1)(b)" not in variation["explanation_plain"]


# --- Item 5: LRA Form 7.11 service & proof-of-service reminder ---

@pytest.mark.parametrize("method,path,data,expected_status", [
    ("GET", "/app/ccma", None, 200),
    ("POST", "/app/ccma", {"forum_question": "ccma", "referral_type": "dismissal",
                           "event_date": "2026-05-01", "disputed_trigger": "false"}, 200),
    ("POST", "/app/ccma", {"event_date": "not-a-date", "forum_question": "unknown"}, 400),
    ("GET", "/app/dismissal", None, 200),
    ("POST", "/app/dismissal", {"dismissal_ground": "misconduct", "notified_of_allegations": "yes"}, 200),
])
def test_form_711_reminder_present(client, method, path, data, expected_status):
    r = client.get(path) if method == "GET" else client.post(path, data=data)
    assert r.status_code == expected_status
    text = r.text.lower()
    assert "form 7.11" in text
    assert "served on the other party" in text
    assert "proof of service" in text
