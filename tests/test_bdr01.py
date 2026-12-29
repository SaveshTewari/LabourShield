"""Synthetic statutory boundary and workflow controls for GG 52232 and GG 54544."""
import json
import re

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.rules import pay


BASE = dict(assessment_date="2026-05-01", annual_earnings="269600.90", earnings_basis="statutory",
            hours_scope="standard", days_per_week="5", ordinary_hours_per_week="50",
            ordinary_hours_per_day="10", worker_category="standard", pay_basis="monthly", pay_amount="22000")


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("LS_DB", str(tmp_path / "personal.db"))
    monkeypatch.setenv("LS_DEMO_DB", str(tmp_path / "demo.db"))
    return TestClient(app)


@pytest.mark.parametrize("day,amount,relation,figure", [
    ("2025-04-01", "261748.44", "below", "261,748.45"),
    ("2026-04-30", "261748.45", "equal to", "261,748.45"),
    ("2026-04-30", "261748.46", "above", "261,748.45"),
    ("2026-05-01", "269600.89", "below", "269,600.90"),
    ("2026-05-01", "269600.90", "equal to", "269,600.90"),
    ("2026-05-01", "269600.91", "above", "269,600.90"),
    ("2026-05-02", "269600.91", "above", "269,600.90"),
    ("2026-03-16", "265000", "above", "261,748.45"),
    ("2026-06-15", "265000", "below", "269,600.90"),
    ("2026-05-18", "285000", "above", "269,600.90"),
    ("2026-06-08", "269750", "above", "269,600.90"),
    ("2026-06-10", "269700", "above", "269,600.90"),
    ("2026-06-10", "260000", "below", "269,600.90"),
])
def test_statutory_boundary_http(client, day, amount, relation, figure):
    facts = dict(BASE, assessment_date=day, annual_earnings=amount)
    response = client.post("/app/pay", data=facts)
    assert response.status_code == 200
    text = response.text
    assert figure in text and "269,900.90" not in text
    assert f"are {relation} the Gazette" in text
    hours = pay.ordinary_hours_screen(facts)
    if relation == "above":
        assert hours["status"] == "not_applicable"
        assert "BCEA s9(1)" not in text and "45-hour weekly maximum" not in text
        assert "9–12, 14–16, 17(2) and 18(3)" in text and "Section 7" in text and "contractual" in text
    else:
        assert hours["status"] == "supported_finding" and "45-hour weekly maximum" in text
    assert hours["inputs"]["relation"] == relation


@pytest.mark.parametrize("changes,status", [
    (dict(annual_earnings="269750", earnings_basis="unknown"), "manual_review"),
    (dict(annual_earnings="315000", earnings_basis="gross"), "manual_review"),
    (dict(earnings_basis=""), "manual_review"),
    (dict(assessment_date=""), "unknown"),
    (dict(assessment_date="2025-03-31"), "unavailable"),
    (dict(annual_earnings=""), "unknown"),
    (dict(hours_scope=""), "manual_review"),
    (dict(hours_scope="exception_or_variation"), "manual_review"),
    (dict(ordinary_hours_per_day="8"), "unknown"),
])
def test_no_unqualified_hours(client, changes, status):
    facts = {**BASE, **changes}
    assert pay.ordinary_hours_screen(facts)["status"] == status
    text = client.post("/app/pay", data=facts).text
    assert "45-hour weekly maximum" not in text and "Ordinary hours are within" not in text
    if "earnings_basis" in changes:
        assert "cost-to-company" in text and "transport allowances" in text
        assert "are above" not in text and "are below" not in text


@pytest.mark.parametrize("key", ["annual_earnings", "assessment_date", "earnings_basis", "hours_scope"])
def test_missing_cannot_clear(key):
    facts = dict(BASE, ordinary_hours_per_week="40", ordinary_hours_per_day="8")
    del facts[key]
    finding = pay.ordinary_hours_screen(facts)
    assert finding["status"] in ("unknown", "manual_review") and key in finding["missing"]


@pytest.mark.parametrize("path", ["/guided/pay", "/app/pay"])
def test_pay_forms(client, path):
    form = client.get(path).text
    assert all(f'name="{key}"' in form for key in ("annual_earnings", "earnings_basis", "hours_scope"))
    assert "achievement awards" in form and "before employee deductions" in form
    facts = dict(BASE, annual_earnings="269700")
    if path == "/guided/pay":
        facts.update(pay_basis="per-month", worker_category="full-time-employee")
    r = client.post(path, data=facts)
    assert "269,600.90" in r.text and "No s9 assessment" in r.text
    duplicate = client.post(path, content="annual_earnings=260000&annual_earnings=300000")
    assert duplicate.status_code == 400


def test_unverified_registry_http(client, monkeypatch, tmp_path):
    from app.modules.pay import sources
    reg = json.loads(sources.REGISTRY.read_text())
    path = tmp_path / "registry.json"
    monkeypatch.setattr(sources, "REGISTRY", path)
    row = next(r for r in reg["entries"] if r.get("source_id") == "GG54544-7384")
    row["status"] = "unverified"
    path.write_text(json.dumps(reg))
    text = client.post("/app/pay", data=BASE).text
    assert text.count("applicable legal source is unverified") == 2
    assert "45-hour weekly maximum" not in text
    assert "261,748.45" in client.post("/app/pay", data=dict(BASE, assessment_date="2026-04-30")).text
    path.write_text("invalid")
    assert "unverified" in client.post("/app/pay", data=BASE).text


def test_guided_journey(client):
    path = "/guided/journey/excessive_hours"
    response = client.get(path)
    for step, fields in enumerate([("ordinary_hours_per_week", "ordinary_hours_per_day", "days_per_week"),
                                   ("annual_earnings", "assessment_date", "earnings_basis", "hours_scope", "worker_category"), ()]):
        state = re.search(r'name="state" value="([^"]+)"', response.text)[1]
        data = {k: BASE[k] for k in fields}
        if step == 1:
            data["annual_earnings"] = "269700"
        response = client.post(path, data=dict(data, state=state, step=str(step), action="next" if fields else "assess"))
        assert response.status_code == 200
    assert "269,600.90" in response.text and "45-hour weekly maximum" not in response.text


def test_conflicting_schedule_aliases(client):
    facts = dict(BASE, ordinary_hours_per_week="45", ordinary_hours_per_day="9", days_worked_per_week="6")
    text = client.post("/app/pay", data=facts).text
    assert "Conflicting days worked" in text and "Ordinary hours are within" not in text
    assert pay.ordinary_hours_screen(dict(facts, days_worked_per_week="5.0"))["status"] == "no_issue_in_scope"


def test_saved_case_basis_correction(client):
    from app.ui import workspace
    client.post("/app/settings/unlock", data={"password": "synthetic-only-bdr01"})
    facts = dict(BASE, annual_earnings="315000", earnings_basis="gross")
    case = workspace.create_case("real", "Synthetic gross package", "pay", facts)
    path = "/app/cases/" + case
    assert client.post(path + "/assess").status_code == 200
    assert client.post(path + "/correct", data={"annual_earnings": "260000", "earnings_basis": "statutory"}).status_code == 200
    assert client.post(path + "/assess").status_code == 200
    runs = workspace.load_findings_history("real", case)
    assert [f["status"] for _, run in runs for f in run if f["rule_id"] == "pay:ordinary_hours"] == [
        "manual_review", "supported_finding"]
