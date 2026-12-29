"""Synthetic BDR-02 controls. Expected figures transcribed from GG 54075 pp.4–5."""
import json
import re
import shutil

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.modules.pay import sources
from app.rules import pay
from app.ui import workspace


X02 = dict(worker_category="standard", assessment_date="2026-05-15", pay_basis="hourly",
           pay_amount="30.5", ordinary_hours_per_week="45", ordinary_hours_per_day="9", days_per_week="5")
I02 = dict(worker_category="learnership", assessment_date="2026-04-15", pay_basis="weekly", pay_amount="1200")
ORDINARY = dict(X02, wage_scope="ordinary_cash", sector_scope="none_higher", collective_scope="none_higher")
CLEAN = dict(ORDINARY, sector_scope="contract_cleaning", cleaning_area="A")
LEARN = dict(I02, learner_status="registered_new", nqf_level="2", credits_earned="150",
             wage_scope="full_week", sector_scope="none_higher", collective_scope="none_higher")


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("LS_DB", str(tmp_path / "personal.db"))
    monkeypatch.setenv("LS_DEMO_DB", str(tmp_path / "demo.db"))
    with TestClient(app) as c:
        yield c
    for mode in ("real", "demo"):
        path = workspace._paths(mode)
        for cache in (workspace._stores, workspace._vaults):
            if path in cache:
                cache.pop(path).close()


def test_x02_no_assumed_clearance():
    f = pay.nmw_screen(X02)
    assert f["status"] == "unknown"
    assert {"sector_scope", "collective_scope", "wage_scope"} <= set(f["missing"])
    assert "R30.23" in f["explanation_plain"] and "R33.27" not in f["explanation_plain"]
    assert pay.nmw_screen(dict(X02, job_title="Contract cleaner", employer="Johannesburg Cleaning")) == f


@pytest.mark.parametrize("category,minimum", [
    ("standard", "30.23"), ("domestic", "30.23"), ("farm", "30.23"), ("epwp", "16.62")])
def test_preserve_national_boundaries(category, minimum):
    facts = dict(ORDINARY, worker_category=category, assessment_date="2026-03-01", pay_amount=minimum)
    f = pay.nmw_screen(facts)
    assert f["status"] == "no_issue_in_scope" and f["inputs"]["minimum"] == minimum
    assert pay.nmw_screen(dict(facts, pay_amount="45"))["status"] == "no_issue_in_scope"
    assert pay.nmw_screen(dict(facts, pay_amount="16.61"))["status"] == "supported_finding"


@pytest.mark.parametrize("field", ["sector_scope", "collective_scope", "wage_scope", "assessment_date"])
def test_above_floor_missing(field):
    facts = dict(ORDINARY, pay_amount="70")
    del facts[field]
    f = pay.nmw_screen(facts)
    assert f["status"] == "unknown" and field in f["missing"]


@pytest.mark.parametrize("patch,reason", [
    (dict(collective_scope="higher_applies"), "collective agreement"),
    (dict(sector_scope="other_higher"), "sectoral"),
    (dict(wage_scope="exception_or_mixed"), "exemption"),
    (dict(cleaning_area="B", sector_scope="contract_cleaning"), "BCCCI"),
    (dict(cleaning_area="A", sector_scope="contract_cleaning", pay_basis="weekly", pay_amount="1497.15"), "SD1"),
    (dict(cleaning_area="C", sector_scope="contract_cleaning", collective_scope="higher_applies"), "council"),
])
def test_unsupported_higher_or_special_terms(patch, reason):
    f = pay.nmw_screen({**ORDINARY, **patch})
    assert f["status"] == "manual_review" and reason in f["explanation_plain"]


def test_shortfall_even_if_other_terms_open():
    f = pay.nmw_screen(dict(X02, pay_amount="30.22"))
    assert f["status"] == "supported_finding" and "below" in f["explanation_plain"]
    assert "collective_scope" in f["missing"] and "wage_scope" in f["missing"]


@pytest.mark.parametrize("area,amount,status,minimum", [
    ("A", "30.50", "supported_finding", "33.27"),
    ("A", "33.2699", "supported_finding", "33.27"),
    ("A", "33.27", "no_issue_in_scope", "33.27"),
    ("C", "30.32", "supported_finding", "30.33"),
    ("C", "30.33", "no_issue_in_scope", "30.33"),
])
def test_sd1(area, amount, status, minimum):
    f = pay.nmw_screen(dict(CLEAN, cleaning_area=area, pay_amount=amount))
    assert f["status"] == status and f["inputs"]["minimum"] == minimum
    assert f["inputs"]["national_minimum"] == "30.23"
    assert "p.5" in f["source_refs"][-1]["locator"]
    if amount == "30.50":
        assert f["inputs"]["shortfall_per_hour"] == "2.77"


@pytest.mark.parametrize("field", ["cleaning_area", "collective_scope"])
def test_sd1_scope_unresolved(field):
    f = pay.nmw_screen(dict(CLEAN, **{field: ""}))
    assert f["status"] == "unknown" and field in f["missing"]
    assert "33.27" not in f["explanation_plain"]


@pytest.mark.parametrize("patch", [dict(worker_category="epwp"), dict(sector_scope="none_higher"),
                                    dict(learner_status="registered_new"),
                                    dict(hours_per_week="40", pay_basis="weekly", pay_amount="1500")])
def test_conflicting_classification_or_hours(patch):
    f = pay.nmw_screen({**CLEAN, **patch})
    assert f["status"] == "unknown" and f["conflicts"]


@pytest.mark.parametrize("day", ["2026-02-28", "2027-03-01"])
def test_uninstalled_periods(day):
    for facts in (ORDINARY, CLEAN, LEARN):
        assert pay.nmw_screen(dict(facts, assessment_date=day))["status"] == "unavailable"


def test_i02_no_hourly_gate():
    f = pay.nmw_screen(I02)
    assert f["status"] == "unknown" and "hours_per_week" not in f["missing"]
    assert {"credits_earned", "nqf_level", "learner_status", "wage_scope"} <= set(f["missing"])
    assert "Schedule 2" in f["explanation_plain"]


@pytest.mark.parametrize("level,limits", [
    (1, ["455.00", "909.94"]), (2, ["455.00", "909.94"]),
    (3, ["455.00", "856.94", "1402.87"]), (4, ["455.00", "910.04", "1402.87", "2047.41"]),
    (5, ["455.00", "985.76", "1474.90", "2077.79", "2654.04"]),
    (8, ["455.00", "985.76", "1474.90", "2077.79", "2654.04"]),
])
def test_schedule_2_closed_intervals(level, limits):
    low = 0
    for upper, amount in zip((120, 240, 360, 480, 600), limits):
        for credits in (low, upper):
            facts = dict(LEARN, nqf_level=level, credits_earned=credits, pay_amount=amount)
            f = pay.nmw_screen(facts)
            assert f["status"] == "no_issue_in_scope" and f["inputs"]["minimum"] == amount
            assert f["inputs"]["unit"] == "ZAR/week" and "Schedule 2" in f["source_refs"][0]["section"]
        low = upper + 1
    assert pay.nmw_screen(dict(LEARN, nqf_level=level, credits_earned=low))["status"] == "manual_review"


@pytest.mark.parametrize("field", ["learner_status", "credits_earned", "nqf_level", "assessment_date",
                                   "pay_amount", "pay_basis", "wage_scope", "sector_scope", "collective_scope"])
def test_learner_missing(field):
    f = pay.nmw_screen(dict(LEARN, **{field: ""}))
    assert f["status"] == "unknown" and field in f["missing"]


@pytest.mark.parametrize("field,value", [
    ("pay_amount", "-1"), ("pay_amount", "NaN"), ("pay_amount", "1e1000000"),
    ("nqf_level", "2.1"), ("credits_earned", "-1"), ("credits_earned", "120.5"), ("credits_earned", True)])
def test_invalid_weekly_facts(field, value):
    f = pay.nmw_screen(dict(LEARN, **{field: value}))
    assert f["status"] == "unknown" and field in f["conflicts"]


@pytest.mark.parametrize("patch", [
    dict(learner_status="no_agreement_or_other"), dict(learner_status="existing_employee"),
    dict(wage_scope="ordinary_cash"), dict(nqf_level="9"), dict(pay_basis="monthly"),
    dict(collective_scope="higher_applies"), dict(sector_scope="other_higher")])
def test_no_allowance_clearance(patch):
    f = pay.nmw_screen({**LEARN, **patch})
    assert f["status"] == "manual_review" and "Schedule 2" in f["explanation_plain"]


def test_weekly_not_hourly():
    for hours in (None, "0", "45"):
        facts = dict(LEARN, ordinary_hours_per_week=hours)
        f = pay.nmw_screen(facts)
        assert f["status"] == "no_issue_in_scope" and f["inputs"]["difference"] == "290.06"
        for amount in ("909.93", "0"):
            assert pay.nmw_screen(dict(facts, pay_amount=amount))["status"] == "supported_finding"


@pytest.mark.parametrize("facts,expected,absent", [
    (X02, "higher sectoral minimum", "No issue identified in scope checked"),
    (CLEAN, "Shortfall R2.77/hour", "No issue identified in scope checked"),
    (I02, "Schedule 2 weekly allowance", "Weekly-to-hourly"),
    (LEARN, "R909.94 per week", "Weekly-to-hourly")])
def test_professional_http(client, facts, expected, absent):
    r = client.post("/app/pay", data=facts)
    assert r.status_code == 200
    row = next(row for row in r.text.split("</tr>") if "pay:nmw_minimum_wage" in row)
    assert expected in row and absent not in row


@pytest.mark.parametrize("facts,category,basis,status,amount", [
    (X02, "full-time-employee", "per-hour", "unknown", "30.23"),
    (CLEAN, "full-time-employee", "per-hour", "supported_finding", "33.27"),
    (LEARN, "learnership", "per-week", "no_issue_in_scope", "909.94")])
def test_quick_http(client, facts, category, basis, status, amount):
    r = client.post("/guided/pay", data=dict(facts, worker_category=category, pay_basis=basis))
    assert r.status_code == 200
    wage = r.text.split("Minimum wage check", 1)[1].split("</dd>", 1)[0]
    assert f"[{status}]" in wage and f"R{amount}" in wage


@pytest.mark.parametrize("path", ["/app/pay", "/guided/pay", "/app/cases/new?kind=pay&demo=1"])
def test_controls_available(client, path):
    form = client.get(path)
    assert form.status_code == 200
    for key in ("sector_scope", "cleaning_area", "collective_scope", "wage_scope",
                "learner_status", "credits_earned", "nqf_level"):
        assert f'name="{key}"' in form.text


def test_guided_to_saved_case_transition(client):
    url = "/guided/journey/underpaid"
    r = client.get(url)
    for step in range(4):
        state = re.search(r'name="state" value="([^"]+)"', r.text)[1]
        fields = {k: v for k, v in LEARN.items() if f'name="{k}"' in r.text}
        r = client.post(url, data=dict(fields, state=state, step=step, action="assess" if step == 3 else "next"))
        assert r.status_code == 200
    assert "R909.94 per week" in r.text and "Weekly-to-hourly" not in r.text
    state = re.search(r'name="state" value="([^"]+)"', r.text)[1]
    saved = client.post(url + "/save", data={"state": state, "save_mode": "demo"})
    path = saved.url.path
    cid = path.split("/")[-1]

    def assess(expected):
        assert client.post(path + "/assess?demo=1").status_code == 200
        f = next(f for f in workspace.load_latest_findings("demo", cid) if f["rule_id"] == "pay:nmw_minimum_wage")
        assert f["status"] == expected
        return f["inputs"]

    assert assess("no_issue_in_scope")["minimum"] == "909.94"
    for changes, expected in [
        (dict(worker_category="standard", pay_basis="hourly", pay_amount="31"), "unknown"),
        (dict(learner_status="", credits_earned="", nqf_level="", wage_scope="ordinary_cash"), "no_issue_in_scope"),
        (dict(LEARN, pay_amount="909.93"), "supported_finding")]:
        form = client.get(path + "?demo=1").text
        revision = re.search(r'name="case_revision" value="([^"]+)"', form)[1]
        result = client.post(path + "/correct?demo=1", data=dict(changes, case_revision=revision))
        assert result.status_code == 200
        assess(expected)


@pytest.mark.parametrize("fault", ["duplicate", "unverified", "effective", "bytes"])
def test_wage_pack_http(client, monkeypatch, tmp_path, fault):
    root = sources.REGISTRY.parent
    reg = json.loads(sources.REGISTRY.read_text())
    for pdf in root.glob("NMW*.pdf"):
        shutil.copy(pdf, tmp_path)
    path = tmp_path / "registry.json"
    monkeypatch.setattr(sources, "REGISTRY", path)
    row = next(r for r in reg["entries"] if "NMW-Amendment" in str(r.get("file")))
    if fault == "duplicate":
        reg["entries"].append(row)
    elif fault == "unverified":
        row["status"] = "unverified"
    elif fault == "effective":
        row["effective_from"] = "2026-01-01"
    else:
        (tmp_path / "NMW-Act-9-2018.pdf").write_bytes(b"changed")
    path.write_text(json.dumps(reg))
    for facts in (ORDINARY, LEARN):
        text = client.post("/app/pay", data=facts).text
        assert "Unavailable — not verified yet" in text and "could not be verified" in text
        assert "R909.94" not in text and "R30.23" not in text
