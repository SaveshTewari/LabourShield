"""Pay/hours screening (lead-implemented; Agent 4 stopped by free-tier limit).

Verified from primary PDF text in data/sources/:
- NMW Amendment, Gazette 54075 (3 Feb 2026), printed p.4 (PDF p.2): standard,
  farm and domestic workers R30.23 per ordinary hour; EPWP R16.62/hour;
  learnerships per Schedule 2 weekly allowances. Binding 1 March 2026 (PDF p.1).
- BCEA 75/1997 s9(1) (PDF p.8, printed p.14): max 45 ordinary hours/week;
  9h/day if working 5 days or fewer; 8h/day if more than 5 days.
NOT verified in downloaded corpus (therefore 'unavailable', never guessed):
pre-1-Mar-2026 NMW rates. Earnings determinations are listed in the source registry.
"""
from __future__ import annotations

from datetime import date
from decimal import Decimal, DecimalException, getcontext, localcontext

from app.core.findings import finding

RULE_VERSION = "pay/1.1.3-lead"
NMW_2026 = {
    "standard": Decimal("30.23"), "farm": Decimal("30.23"),
    "domestic": Decimal("30.23"), "epwp": Decimal("16.62"),
}
NMW_FROM = date(2026, 3, 1)
_SRC_BCEA9 = [{"source_id": "BCEA-75-1997", "section": "s9(1)",
              "locator": "PDF p.8 (printed p.14)"}]


def _dec(v):
    if v is None or isinstance(v, bool):
        return None
    try:
        value = Decimal(str(v))
        ctx = getcontext()
        if value.is_finite() and ctx.Emin <= value.adjusted() <= ctx.Emax:
            return value
    except (DecimalException, ValueError):
        return None
    return None


def hourly_equivalent(facts):
    """pay + basis -> hourly rate. Monthly needs explicit denominator inputs."""
    try:
        result = _convert_hourly(facts)
        if result["status"] != "ok" or (result["hourly_rate"].is_finite() and result["hourly_rate"] > 0):
            return result
    except DecimalException:
        pass
    return finding("pay:hourly_equivalent", RULE_VERSION, "unknown",
                   "Pay or hours are outside the supported numeric range. Check both inputs.")


def _convert_hourly(facts):
    pay, basis = _dec(facts.get("pay_amount")), facts.get("pay_basis")
    missing = [k for k, v in (("pay_amount", pay), ("pay_basis", basis)) if v is None]
    if missing:
        return finding("pay:hourly_equivalent", RULE_VERSION, "unknown",
                       "Cannot convert pay to an hourly rate: missing or invalid "
                       f"{', '.join(missing)}. Missing is never treated as zero.",
                       inputs={}, missing=missing)
    if pay <= 0:
        return finding("pay:hourly_equivalent", RULE_VERSION, "potential_concern",
                       "Pay amount is zero or negative; check the payroll input before relying on this screen.",
                       inputs={"pay_amount": str(pay)})
    weekly_hours = facts.get("hours_per_week", facts.get("ordinary_hours_per_week"))
    if basis == "hourly":
        rate, formula = pay, "direct hourly rate"
    elif basis == "weekly":
        h = _dec(weekly_hours)
        if h is None or h <= 0:
            return finding("pay:hourly_equivalent", RULE_VERSION, "unknown",
                           "Weekly-to-hourly conversion needs a positive hours_per_week input; none was supplied.",
                           missing=["hours_per_week"])
        rate, formula = pay / h, f"weekly pay / {h} ordinary hours per week"
    elif basis == "monthly":
        h = _dec(weekly_hours)
        if h is None or h <= 0:
            return finding("pay:hourly_equivalent", RULE_VERSION, "unknown",
                           "Monthly-to-hourly conversion needs an explicit hours_per_week input "
                           "(the denominator convention must be chosen and recorded, not assumed).",
                           missing=["hours_per_week"])
        rate, formula = pay * Decimal(12) / (h * Decimal(52)), f"monthly pay x 12 / ({h} h/week x 52 weeks)"
    else:
        return finding("pay:hourly_equivalent", RULE_VERSION, "unknown",
                       f"Unknown pay basis {basis!r}; supported bases: hourly, weekly, monthly.",
                       missing=["pay_basis"])
    return {"status": "ok", "hourly_rate": rate, "formula": formula}


_WAGE_VERSION = "pay/nmw-2.0"
NMW_CHECKED_THROUGH = date(2026, 12, 27)
NMW_ACT = "NMW-Act-9-2018"
NMW_NOTICE = "NMW-AMEND-2026-G54-54075"
_CLEANING = {"A": Decimal("33.27"), "C": Decimal("30.33")}
_ACT_REF = {"source_id": NMW_ACT, "section": "ss3–5", "locator": "GG 42060 printed pp.6, 8, 10"}


def _wage(status, text, inputs, *, section=None, cleaning=False, **kwargs):
    refs = []
    if section:
        refs = [{"source_id": NMW_NOTICE, "section": section,
                 "locator": "GG 54075 printed pp.3–4 (PDF pp.1–2), binding 1 March 2026"}, _ACT_REF]
    if cleaning:
        refs.append({"source_id": NMW_NOTICE, "section": "item 3, Sectoral Determination 1",
                     "locator": "GG 54075 printed p.5 (PDF p.3)"})
    return finding("pay:nmw_minimum_wage", _WAGE_VERSION, status, text,
                   inputs=inputs, source_refs=refs, **kwargs)


def _present(value):
    return value not in (None, "", "unknown", "na")


def nmw_screen(facts, *, verified_sources=None):
    """Pure pack comparison. Application callers supply the verified local source IDs."""
    cat = facts.get("worker_category")
    ad = facts.get("assessment_date")
    if isinstance(ad, str):
        try:
            ad = date.fromisoformat(ad)
        except ValueError:
            ad = None
    inputs = {k: str(facts[k]) for k in (
        "worker_category", "pay_amount", "pay_basis", "sector_scope", "collective_scope",
        "cleaning_area", "wage_scope", "learner_status", "nqf_level", "credits_earned"
    ) if _present(facts.get(k))}
    missing = []
    if cat not in (*NMW_2026, "learnership"):
        missing.append("worker_category")
    if type(ad) is not date:
        missing.append("assessment_date")
    if missing:
        text = "Confirm the worker category and assessment date before selecting a minimum."
        if "worker_category" in missing:
            h_a, h_b = facts.get("hours_per_week"), facts.get("ordinary_hours_per_week")
            hours_conflict = (
                facts.get("pay_basis") in ("weekly", "monthly")
                and _present(h_a) and _present(h_b)
                and _dec(h_a) != _dec(h_b)
            )
            if not hours_conflict:
                conv = hourly_equivalent(facts)
                if conv["status"] == "ok":
                    rate = conv["hourly_rate"]
                    displayed = f"{rate:.2f}" if rate.adjusted() < getcontext().prec else str(rate)
                    inputs["indicative_hourly_rate"] = str(rate)
                    inputs["formula"] = conv["formula"]
                    text += (
                        f" Indicative hourly equivalent only: R{displayed}/h ({conv['formula']}). "
                        "This figure is context only; no minimum rate comparison is made until "
                        "the worker category and assessment date are confirmed."
                    )
        return _wage("unknown", text, inputs, missing=missing)
    inputs["assessment_date"] = str(ad)
    if not NMW_FROM <= ad <= NMW_CHECKED_THROUGH:
        return _wage("unavailable", "No verified rate in this pack for that date. Check the operative Gazette "
                     "for the pay period. Coverage runs from 1 March through 27 December 2026.", inputs)
    if verified_sources is not None and not {NMW_ACT, NMW_NOTICE}.issubset(verified_sources):
        return _wage("unavailable", "The minimum wage Act or Gazette 54075 could not be verified. "
                     "Check the source pack before comparing rates.", inputs)

    cleaning = inputs.get("sector_scope") == "contract_cleaning"
    area = inputs.get("cleaning_area")
    learner = cat == "learnership"
    if (area and not cleaning) or (cleaning and cat != "standard"):
        return _wage("unknown", "Reconcile the worker category, confirmed Contract Cleaning coverage and area.",
                     inputs, conflicts=["worker_category", "sector_scope", "cleaning_area"])
    if not learner and any(k in inputs for k in ("learner_status", "nqf_level", "credits_earned")):
        return _wage("unknown", "Reconcile the worker category with the learnership information. "
                     "Clear learner fields when switching to ordinary pay.", inputs,
                     conflicts=["worker_category", "learner_status"])
    if learner:
        return _learnership(inputs)
    if inputs.get("wage_scope") not in (None, "ordinary_cash"):
        return _wage("manual_review", "Confirm covered work and ordinary cash pay. Review any exemption, "
                     "exclusion, mixed pay or conflicting allowance basis first.", inputs)
    if facts.get("pay_basis") in ("weekly", "monthly") and all(
            _present(facts.get(k)) for k in ("hours_per_week", "ordinary_hours_per_week")):
        if _dec(facts["hours_per_week"]) != _dec(facts["ordinary_hours_per_week"]):
            return _wage("unknown", "Reconcile the two weekly hours figures before conversion.", inputs,
                         conflicts=["hours_per_week", "ordinary_hours_per_week"])
    conv = hourly_equivalent(facts)
    if conv["status"] != "ok":
        return _wage(conv["status"], conv["explanation_plain"], inputs, missing=conv["missing"])
    rate = conv["hourly_rate"]
    national = NMW_2026[cat]
    inputs.update(hourly_rate=str(rate), minimum=str(national), formula=conv["formula"])
    displayed = f"{rate:.2f}" if rate.adjusted() < getcontext().prec else str(rate)
    operand = f"Hourly equivalent R{displayed}"
    if Decimal(displayed) != rate:
        operand += f" (rounded to cents for display). Before rounding, R{rate}"
    relation = "below" if rate < national else "at or above"
    text = f"{operand} is {relation} the national {cat} minimum R{national} per ordinary hour from 1 March 2026."
    floor = national
    if (cleaning and area in _CLEANING and inputs["pay_basis"] == "hourly"
            and inputs.get("collective_scope") == "none_higher"):
        floor = _CLEANING[area]
        inputs.update(national_minimum=str(national), minimum=str(floor))
        relation = "below" if rate < floor else "at or above"
        text += f" The rate is {relation} the Contract Cleaning Area {area} minimum of R{floor}/hour."
    if rate < floor:
        shortfall = floor - rate
        inputs["shortfall_per_hour"] = str(shortfall)
        sf_disp = f"{shortfall:.2f}" if shortfall.adjusted() < getcontext().prec else str(shortfall)
        sf_note = f"Shortfall R{sf_disp}/hour"
        if Decimal(sf_disp) != shortfall:
            sf_note += f" (before rounding: R{shortfall}/hour)"
        h_a, h_b = facts.get("hours_per_week"), facts.get("ordinary_hours_per_week")
        weekly_h = None
        if not (_present(h_a) and _present(h_b) and _dec(h_a) != _dec(h_b)):
            weekly_h = _dec(h_a if _present(h_a) else h_b)
        if weekly_h is not None and weekly_h > 0:
            try:
                weekly_shortfall = shortfall * weekly_h
                if weekly_shortfall.is_finite():
                    inputs["shortfall_per_week"] = str(weekly_shortfall)
                    ws_disp = (f"{weekly_shortfall:.2f}"
                               if weekly_shortfall.adjusted() < getcontext().prec else str(weekly_shortfall))
                    sf_note += f"; weekly shortfall R{ws_disp}/week at {weekly_h} h/week"
                    if Decimal(ws_disp) != weekly_shortfall:
                        sf_note += f" (before rounding: R{weekly_shortfall}/week)"
            except DecimalException:
                pass
        text += f" {sf_note}."
    return _compare_floor(inputs, text, rate < floor, "Schedule 1 items 1–2", cleaning)


def _compare_floor(inputs, text, below, section, cleaning=False):
    """Keep numerical shortfalls visible while blocking clearance on unresolved scope."""
    missing = []
    review = []
    sector, collective = inputs.get("sector_scope"), inputs.get("collective_scope")
    if not inputs.get("wage_scope"):
        missing.append("wage_scope")
        review.append("Confirm coverage, no exemption and eligible ordinary cash pay.")
    if cleaning:
        area = inputs.get("cleaning_area")
        if not area:
            missing.append("cleaning_area")
            review.append("Verify the work municipality and Contract Cleaning area.")
        elif area == "B":
            review.append("For KwaZulu-Natal check the operative BCCCI agreement and its extension.")
        elif collective != "none_higher":
            review.append("Check whether bargaining council coverage displaces SD1 before using its rates.")
        elif "national_minimum" not in inputs:
            review.append("Verify the area and applicable SD1 table. Only direct hourly Areas A and C are supported.")
    elif sector != "none_higher":
        if not sector:
            missing.append("sector_scope")
        review.append("Check the sector, region, grade and any higher sectoral minimum.")
    if collective != "none_higher":
        if not collective:
            missing.append("collective_scope")
        review.append("Verify the binding collective agreement, council scope, extensions and higher rate.")
    if review:
        text += " This comparison alone cannot establish compliance. " + " ".join(review)
    remediation = None
    if below:
        status = "supported_finding"
        remediation = (
            "Keep payslips and time records; if unresolved, consider reporting to a Department of "
            "Employment and Labour (DEL) inspector or referring a BCEA s73A payment claim to the "
            "CCMA (subject to applicable earnings-threshold and forum rules)."
        )
        text += (
            " Check the shortfall against all applicable terms and correct pay where required. "
            "Next steps: raise the discrepancy in writing with the employer, keep payslips and time "
            "records, and if unresolved consider a Department of Employment and Labour (DEL) "
            "inspection or a CCMA BCEA s73A claim (subject to applicable earnings-threshold and "
            "forum rules)."
        )
    elif missing:
        status = "unknown"
    elif review:
        status = "manual_review"
    else:
        status = "no_issue_in_scope"
        text += " Only the stated floor was checked on the confirmed facts."
    return _wage(status, text, inputs, section=section, cleaning=cleaning, missing=missing,
                 remediation=remediation)


# Schedule 2, GG 54075 p.4. The first band includes zero. Subsequent bands start
# one credit after the previous upper bound. Never extend the last published band.
_ALLOWANCES = {
    (1, 2): ("455.00", "909.94"),
    (3,): ("455.00", "856.94", "1402.87"),
    (4,): ("455.00", "910.04", "1402.87", "2047.41"),
    (5, 6, 7, 8): ("455.00", "985.76", "1474.90", "2077.79", "2654.04"),
}
_LEARNER_SECTION = "Schedule 1 item 2(d) and Schedule 2"


def _learnership(inputs):
    def unresolved(status, explanation, **details):
        return _wage(status, "Schedule 2 weekly allowance. " + explanation, inputs,
                     section=_LEARNER_SECTION, **details)

    if inputs.get("pay_basis") not in (None, "weekly"):
        return unresolved("manual_review", "Supply the actual full weekly allowance. No conversion from "
                          "daily, hourly or monthly pay. Confirm a registered section 17 agreement.")
    if inputs.get("learner_status") not in (None, "registered_new"):
        return unresolved("manual_review", "Check the section 17 agreement and prior employment. Preserve "
                          "existing employment terms. For ordinary work recheck the actual worker category "
                          "and wage without using the allowance table.")
    if inputs.get("wage_scope") not in (None, "full_week"):
        return unresolved("manual_review", "Verify a full week's eligible allowance, including training time. "
                          "Partial weeks, exceptions and mixed pay require review.")
    missing = [k for k in ("learner_status", "nqf_level", "credits_earned", "pay_amount",
                           "pay_basis", "wage_scope") if k not in inputs]
    if missing:
        return unresolved("unknown", "Confirm an active SETA-registered section 17 agreement for a new "
                          "employee, NQF exit level, credits already earned and full weekly allowance. "
                          "Missing information: " + ", ".join(missing) + ".", missing=missing)

    amount = _dec(inputs["pay_amount"])
    level = _dec(inputs["nqf_level"])
    credits = _dec(inputs["credits_earned"])
    if amount is None or amount < 0 or amount.adjusted() > 12:
        return unresolved("unknown", "Check the weekly amount.", conflicts=["pay_amount"])
    for key, value in (("nqf_level", level), ("credits_earned", credits)):
        if value is None or value < 0 or value != value.to_integral_value():
            return unresolved("unknown", "Use whole non-negative credits and a valid NQF level.", conflicts=[key])
    bands = next((row for levels, row in _ALLOWANCES.items() if level in levels), ())
    if not bands or credits > 120 * len(bands):
        return unresolved("manual_review", "No published band in this table for that NQF level and "
                          "credit count. Verify the qualification and credit record.")
    index = max(0, (int(credits) - 1) // 120)
    minimum = Decimal(bands[index])
    band = f"{120 * index + 1 if index else 0}–{120 * (index + 1)}"
    inputs.update(credit_band=band, minimum=str(minimum), unit="ZAR/week",
                  difference=str(amount - minimum), formula="weekly allowance minus Schedule 2 minimum")
    relation = "below" if amount < minimum else "at or above"
    text = (f"Schedule 2 from 1 March 2026. NQF level {int(level)}, {band} credits already earned. "
            f"R{amount} is {relation} R{minimum} per week. Difference R{amount - minimum}. "
            "Check any higher qualified wage percentage and more favourable terms separately.")
    return _compare_floor(inputs, text, amount < minimum, _LEARNER_SECTION)


def ordinary_hours_screen(facts, *, verified_sources=None):
    hours, days = _dec(facts.get("ordinary_hours_per_week")), facts.get("days_per_week", facts.get("days_worked_per_week"))
    daily = _dec(facts.get("ordinary_hours_per_day"))
    values = {"ordinary_hours_per_week": facts.get("ordinary_hours_per_week"),
              "ordinary_hours_per_day": facts.get("ordinary_hours_per_day"), "days_per_week": days}
    invalid = [k for k, v in values.items() if v not in (None, "", "unknown", "na") and _dec(v) is None]
    if invalid:
        return finding("pay:ordinary_hours", HOURS_VERSION, "unknown",
                       "Invalid numeric input for " + ", ".join(invalid) + ".",
                       source_refs=_SRC_BCEA9, conflicts=invalid)
    missing = [k for k in ("ordinary_hours_per_week", "days_per_week")
               if values[k] in (None, "", "unknown", "na")]
    if missing:
        return finding("pay:ordinary_hours", HOURS_VERSION, "unknown",
                       "Ordinary hours cannot be screened: missing " + ", ".join(missing) +
                       ". Missing values are never treated as zero.",
                       source_refs=_SRC_BCEA9, missing=missing)
    days = _dec(days)
    if "days_worked_per_week" in facts and days != _dec(facts["days_worked_per_week"]):
        return finding("pay:ordinary_hours", HOURS_VERSION, "unknown",
                       "Conflicting days worked per week. Confirm one schedule before applying s9.",
                       conflicts=["days_per_week", "days_worked_per_week"])
    if days is None or days > 7 or days != days.to_integral_value():
        return finding("pay:ordinary_hours", HOURS_VERSION, "unknown",
                       "days_per_week must be a whole number from 1 to 7; cannot apply the daily limit.",
                       source_refs=_SRC_BCEA9, conflicts=["days_per_week"])
    if hours < 0 or days <= 0 or (daily is not None and daily < 0):
        return finding("pay:ordinary_hours", HOURS_VERSION, "potential_concern",
                       "Negative or zero working-time input supplied; check the input before relying on this screen.",
                       source_refs=_SRC_BCEA9,
                       inputs={"hours_per_week": str(hours), "days_per_week": str(days)})
    days = int(days)
    inputs = {"hours_per_week": str(hours), "days_per_week": str(days)}
    if daily is not None:
        inputs["ordinary_hours_per_day"] = str(daily)
    if hours == 0 or daily == 0 or (daily is not None and daily > hours):
        conflict = ("Zero ordinary hours conflict with the recorded days worked."
                    if hours == 0 or daily == 0 else
                    f"The longest day ({daily} hours) exceeds the weekly total ({hours} hours).")
        return finding("pay:ordinary_hours", HOURS_VERSION, "unknown",
                       conflict + " Check the weekly hours, days worked and longest day.",
                       source_refs=_SRC_BCEA9, inputs=inputs, conflicts=[conflict])
    if daily is not None and daily.adjusted() < getcontext().Emax:
        # Multiplying by a whole day count (1–7) adds at most one coefficient digit.
        # Keep the exact product for both the comparison and its explanation.
        with localcontext() as ctx:
            ctx.prec = len(daily.as_tuple().digits) + 1
            reported_capacity = daily * days
        if hours > reported_capacity:
            conflict = (f"{hours} ordinary hours per week cannot fit into {days} days "
                        f"of at most {daily} hours each ({reported_capacity} hours in total).")
            return finding("pay:ordinary_hours", HOURS_VERSION, "unknown",
                           conflict + " Check the weekly hours, days worked and longest day.",
                           source_refs=_SRC_BCEA9, inputs=inputs, conflicts=[conflict])
    threshold = earnings_threshold_flag(facts, verified_sources=verified_sources)
    inputs.update(threshold["inputs"])
    refs = threshold["source_refs"] + _SRC_BCEA9
    if threshold["status"] != "no_issue_in_scope":
        return finding("pay:ordinary_hours", HOURS_VERSION, threshold["status"],
                       "No s9 assessment. " + threshold["explanation_plain"],
                       source_refs=refs, inputs=inputs, missing=threshold["missing"],
                       conflicts=threshold["conflicts"])
    scope = facts.get("hours_scope")
    inputs["hours_scope"] = scope
    if scope != "standard":
        return finding("pay:ordinary_hours", HOURS_VERSION, "manual_review",
                       "Confirm that ordinary s9 limits apply. " + SCOPE_HINT,
                       source_refs=refs, inputs=inputs, missing=["hours_scope"] if not scope else [])
    daily_limit = Decimal(9) if days <= 5 else Decimal(8)
    inputs["daily_limit"] = str(daily_limit)
    problems = []
    if hours > 45:
        problems.append(f"{hours} ordinary hours/week exceeds the 45-hour weekly maximum")
    capacity = Decimal(int(daily_limit) * days)
    if hours > capacity:
        problems.append(f"{hours} hours exceed {days} days × {daily_limit} hours = {capacity} hours")
    if daily is not None and daily > daily_limit:
        problems.append(f"{daily} ordinary hours/day exceeds the {daily_limit}-hour daily maximum for a {days}-day week")
    if problems:
        explanation = "; ".join(problems) + " (BCEA s9(1))."
        if hours > 55:
            refs = refs + [{"source_id": "BCEA-75-1997", "section": "s10(1)(b)",
                            "locator": "PDF p.8 (printed p.14)"}]
            explanation += (
                f" Note: {hours} hours/week also exceeds 55 hours (45 ordinary hours plus the "
                "10-hour/week overtime ceiling under BCEA s10(1)(b)). This screen does not "
                "calculate overtime, compressed-week, averaging, Sunday or night-work premiums."
            )
        return finding("pay:ordinary_hours", HOURS_VERSION, "supported_finding",
                       explanation, source_refs=refs,
                       inputs=inputs, remediation="Reduce ordinary hours (or record a lawful agreement/variation) and recheck.")
    if daily is None:
        return finding("pay:ordinary_hours", HOURS_VERSION, "unknown",
                       "Weekly hours fit the limits, but daily compliance needs the longest ordinary working day.",
                       source_refs=refs, inputs=inputs, missing=["ordinary_hours_per_day"])
    return finding("pay:ordinary_hours", HOURS_VERSION, "no_issue_in_scope",
                   "Ordinary hours are within the BCEA s9(1) limits on the facts supplied (within this screen's scope only).",
                   source_refs=refs, inputs=inputs)


HOURS_VERSION = "pay/hours-2.0"
THRESHOLD_2026 = Decimal("269600.90")
THRESHOLD_FROM = date(2026, 5, 1)
THRESHOLD_PREV_FROM = date(2025, 4, 1)
THRESHOLD_PREV = Decimal("261748.45")
EARNINGS_HINT = (
    "Under the Gazette earnings definition, use regular annual remuneration before employee deductions. Exclude employer contributions, "
    "subsistence and transport allowances, achievement awards and overtime pay. "
    "Check the breakdown of gross pay or cost-to-company before confirming statutory earnings."
)
SCOPE_HINT = (
    "Choose standard only after ruling out senior managerial employees, travelling sales staff who "
    "set their own hours, work under 24 hours a month for this employer, qualifying emergencies "
    "and any applicable variations, special arrangements or bargaining council rules."
)
DETERMINATIONS = {
    "GG52232-R5970": (THRESHOLD_PREV_FROM, THRESHOLD_PREV),
    "GG54544-7384": (THRESHOLD_FROM, THRESHOLD_2026),
}


def earnings_threshold_flag(facts, *, verified_sources=None):
    """Pure comparison against the checked pack. UI supplies registry-verified IDs."""
    annual = _dec(facts.get("annual_earnings"))
    basis = facts.get("earnings_basis")
    ad = facts.get("assessment_date")
    if isinstance(ad, str):
        try:
            ad = date.fromisoformat(ad)
        except ValueError:
            ad = None
    inputs = {"annual_earnings": str(annual) if annual is not None else None,
              "assessment_date": str(ad) if ad else None, "earnings_basis": basis}
    refs = [{"source_id": "BCEA-75-1997", "section": "ss6–7", "locator": "PDF pp.7–8"}]

    def result(status, text, **kwargs):
        return finding("pay:earnings_threshold", HOURS_VERSION, status, text,
                       source_refs=refs, inputs=inputs, **kwargs)

    if type(ad) is not date:
        return result("unknown", "Supply a valid assessment date for the earnings period.",
                      missing=["assessment_date"])
    if ad < THRESHOLD_PREV_FROM:
        return result("unavailable", "No verified threshold for this period.")
    source = "GG52232-R5970" if ad < THRESHOLD_FROM else "GG54544-7384"
    start, figure = DETERMINATIONS[source]
    refs.append({"source_id": source, "section": "BCEA s6(3) determination",
                 "locator": f"Government Gazette p.3, effective {start}"})
    if verified_sources is not None and source not in verified_sources:
        return result("unavailable", "The applicable legal source is unverified. Check the Gazette.")
    inputs["threshold"] = str(figure)
    label = f"Gazette threshold of R{figure:,.2f} from {start}"
    if annual is None or annual < 0:
        text = f"Annual earnings missing or invalid for the {label}. " + EARNINGS_HINT
        if annual is None and not _present(facts.get("annual_earnings")):
            implied = _implied_annual(facts)
            if implied is not None and 0 < implied < figure:
                implied_disp = f"{implied:,.2f}" if abs(implied.adjusted()) < 20 else str(implied)
                text += (
                    f" Note: indicative base-pay annualisation is R{implied_disp} (below the threshold), "
                    "but annual earnings remain unconfirmed and are not cleared; confirm total regular "
                    "remuneration before relying on this."
                )
        return result("unknown", text, missing=["annual_earnings"])
    basis_missing = not isinstance(basis, str) or not basis.strip()
    if basis != "statutory" and (basis_missing or annual > figure):
        return result("manual_review", f"Cannot classify this amount against the {label}. " + EARNINGS_HINT,
                      missing=["earnings_basis"])
    relation = "above" if annual > figure else "below" if annual < figure else "equal to"
    inputs["relation"] = relation
    # Avoid expanding compact exponent input into very large strings.
    display = f"{annual:,}" if abs(annual.adjusted()) < 20 else str(annual)
    if basis != "statutory":
        comparison = (
            f"Gross/unconfirmed earnings of R{display} are {relation} the {label}. "
            "Statutory exclusions can only reduce countable earnings, so the employee remains "
            "at or below the threshold on the amount supplied (assuming it is not net take-home "
            "pay after employee deductions). "
        )
    else:
        comparison = f"Statutory earnings of R{display} are {relation} the {label}. "
    if annual > figure:
        return result("not_applicable", comparison +
                      "The determination excludes only BCEA ss 9–12, 14–16, 17(2) and 18(3). "
                      "Check contractual and collective obligations. Section 7 health, safety and family "
                      "responsibility duties and other protections are not removed by this threshold.")
    return result("no_issue_in_scope", comparison +
                  "No earnings exclusion. Check other exceptions and any more favourable contract terms.")


def _implied_annual(facts):
    """Best-effort base-pay annualisation for non-clearing context only."""
    pay, basis = _dec(facts.get("pay_amount")), facts.get("pay_basis")
    if pay is None or pay <= 0 or basis not in ("hourly", "weekly", "monthly"):
        return None
    try:
        if basis == "monthly":
            return pay * Decimal(12)
        if basis == "weekly":
            return pay * Decimal(52)
        h_a, h_b = facts.get("hours_per_week"), facts.get("ordinary_hours_per_week")
        if _present(h_a) and _present(h_b) and _dec(h_a) != _dec(h_b):
            return None
        h = _dec(h_a if _present(h_a) else h_b)
        if h is None or h <= 0:
            return None
        return pay * h * Decimal(52)
    except DecimalException:
        return None
