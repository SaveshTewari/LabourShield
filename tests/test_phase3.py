"""Phase 3: dashboard reconciliation, conditional forms, history, guards.
Self-authored by the single executing agent (not independent verification)."""
import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.ui import workspace
from app.core.security import host_ok

client = TestClient(app)


@pytest.fixture(autouse=True)
def _isolated(tmp_path, monkeypatch):
    monkeypatch.setenv("LS_DB", str(tmp_path / "real.db"))
    monkeypatch.setenv("LS_DEMO_DB", str(tmp_path / "demo.db"))
    yield


def _unlock():
    client.post("/app/settings/unlock", data={"password": "phase3-test-pw"})


def test_host_ok_strict():
    assert host_ok("127.0.0.1:8765") and host_ok("localhost")
    for bad in ("127.0.0.1:8765@evil.com", "127.0.0.1:notaport", "127.0.0.1:", "evil.com", ""):
        assert host_ok(bad) is False, bad


def test_dashboard_reconciles_with_repository():
    _unlock()
    for title in ("Case one", "Case two"):
        client.post("/app/cases", data={"title": title, "kind": "incident", "allegation": "Late"})
    r = client.get("/app")
    assert "2 supplied in scope" in r.text
    assert "Case one" in r.text and "Case two" in r.text
    assert workspace.list_cases("real") and len(workspace.list_cases("real")) == 2
    # Closing a case updates the dashboard scope counts.
    cid = workspace.list_cases("real")[0]["id"]
    client.post(f"/app/cases/{cid}/close")
    r = client.get("/app")
    assert "1 supplied in scope" not in r.text  # supplied total stays 2; open total drops
    assert ">1<" in r.text  # active-cases KPI now 1


def test_demo_dashboard_derived_from_demo_repo():
    r = client.get("/app?demo=1")
    demo = workspace.list_cases("demo")
    assert len(demo) == 4
    assert f"{len(demo)} case(s) in the isolated demo vault" in r.text
    assert "DEMO" in r.text
    assert workspace.list_cases("real") == []


def test_conditional_new_case_forms():
    _unlock()
    r = client.get("/app/cases/new?kind=misconduct")
    assert "pay_amount" not in r.text and "event_date" not in r.text
    assert "allegation" in r.text
    r = client.get("/app/cases/new?kind=pay")
    assert "pay_amount" in r.text and "allegation" not in r.text
    r = client.get("/app/cases/new?kind=ccma")
    assert "event_date" in r.text and "pay_amount" not in r.text


def test_cases_list_search_filter():
    _unlock()
    client.post("/app/cases", data={"title": "Alpha lateness", "kind": "incident", "allegation": "x"})
    client.post("/app/cases", data={"title": "Beta pay", "kind": "pay", "pay_amount": "30.23",
                                    "pay_basis": "hourly", "worker_category": "standard",
                                    "assessment_date": "2026-03-01"})
    r = client.get("/app/cases?q=alpha")
    assert "Alpha lateness" in r.text and "Beta pay" not in r.text
    r = client.get("/app/cases?kind=pay")
    assert "Beta pay" in r.text and "Alpha lateness" not in r.text


def test_assessment_version_history_preserved():
    _unlock()
    r = client.post("/app/cases", data={"title": "Hist case", "kind": "incident",
                                        "allegation": "Late", "policy_version": "v1"})
    cid = r.url.path.rstrip("/").rsplit("/", 1)[-1]
    client.post(f"/app/cases/{cid}/assess")
    client.post(f"/app/cases/{cid}/correct", data={"employee_response": "Explained", "policy_version": "v1", "allegation": "Late"})
    client.post(f"/app/cases/{cid}/assess")
    hist = workspace.load_findings_history("real", cid)
    assert len(hist) == 2
    r = client.get(f"/app/cases/{cid}")
    assert "Audit history" in r.text and "2 assessment run(s)" in r.text
    assert "Evidence checklist" in r.text and "Outstanding information" in r.text


def test_standalone_pay_attach_to_case():
    _unlock()
    r = client.post("/app/cases", data={"title": "Attach pay", "kind": "pay"})
    cid = r.url.path.rstrip("/").rsplit("/", 1)[-1]
    r = client.post("/app/pay", data={"pay_amount": "10", "pay_basis": "hourly",
                                      "worker_category": "standard", "assessment_date": "2026-03-01",
                                      "case_id": cid})
    assert "Findings saved to the case" in r.text
    assert workspace.load_latest_findings("real", cid)


def test_grievance_persists_as_confidential_case():
    _unlock()
    r = client.post("/app/grievances", data={"category": "harassment", "complainant_ref": "E1",
                                             "respondent_ref": "E2", "immediate_safety": "no"})
    assert "Confidential grievance case saved" in r.text
    cases = [c for c in workspace.list_cases("real") if c["kind"] == "grievance"]
    assert len(cases) == 1
    r = client.get(f"/app/cases/{cases[0]['id']}")
    assert "SENSITIVE" in r.text


def test_grievance_bundle_requires_confirmation():
    _unlock()
    r = client.post("/app/grievances", data={"category": "general", "complainant_ref": "E1", "respondent_ref": "E2"})
    cid = [c for c in workspace.list_cases("real") if c["kind"] == "grievance"][0]["id"]
    client.post(f"/app/cases/{cid}/evidence", files={"file": ("n.txt", b"note", "text/plain")})
    r = client.post("/app/reports/bundle", data={"case_id": cid, "fmt": "txt"})
    assert r.status_code == 400 and "never silently" in r.text
    r = client.post("/app/reports/bundle", data={"case_id": cid, "fmt": "txt", "confirm_grievance": "yes"})
    assert r.status_code == 200 and b"bundle_sha256" in r.content


def test_dismissal_na_and_radios():
    r = client.get("/app/dismissal")
    assert 'value="na"' in r.text and 'value="unknown"' in r.text
    r = client.post("/app/dismissal", data={"notified_of_allegations": "na",
                                            "opportunity_to_respond": "yes"})
    assert "not_applicable" in r.text


def test_ccma_invalid_date_preserves_input():
    r = client.post("/app/ccma", data={"event_date": "not-a-date", "forum_question": "unknown"})
    assert r.status_code == 400
    assert "not-a-date" in r.text  # preserved value shown back


def test_vault_create_confirm_and_mismatch(tmp_path, monkeypatch):
    monkeypatch.setenv("LS_DB", str(tmp_path / "fresh.db"))
    r = client.post("/app/settings/create", data={"new_password": "abcdefgh", "confirm_password": "abcdefgx"})
    assert r.status_code == 400 and "do not match" in r.text
    r = client.post("/app/settings/create", data={"new_password": "abcdefgh", "confirm_password": "abcdefgh"})
    assert r.status_code == 200
    r = client.post("/app/settings/create", data={"new_password": "abcdefgh", "confirm_password": "abcdefgh"})
    assert r.status_code == 400 and "already exists" in r.text


def test_threshold_page_and_sources_consistency():
    r = client.post("/app/pay", data={"pay_amount": "60000", "pay_basis": "monthly",
                                      "worker_category": "standard", "assessment_date": "2026-06-01",
                                      "ordinary_hours_per_week": "45", "days_per_week": "5",
                                      "annual_earnings": "720000", "earnings_basis": "statutory"})
    assert "269,600.90" in r.text or "269600.90" in r.text
    r = client.get("/app/sources")
    row = next(row for row in r.text.split("</tr>") if "Gazette 54544" in row)
    assert "Notice 7384" in row and ">verified</span>" in row and "269,600.90" in row
    assert "Van Wyk" in r.text and "gap" in r.text.lower()
