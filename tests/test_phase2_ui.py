"""Phase 2 interface integration: every nav page functional + persistence."""
import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.ui import workspace

client = TestClient(app)


@pytest.fixture(autouse=True)
def _isolated_dbs(tmp_path, monkeypatch):
    monkeypatch.setenv("LS_DB", str(tmp_path / "real.db"))
    monkeypatch.setenv("LS_DEMO_DB", str(tmp_path / "demo.db"))
    yield


def test_homepage_branded_no_dev_refs():
    r = client.get("/")
    assert r.status_code == 200
    assert "Workplace problems, worked through properly" in r.text
    assert "Guided mode" in r.text and "Professional workspace" in r.text
    assert "Demonstration workspace" in r.text
    assert "docs/SCOPE" not in r.text and "README" not in r.text


def test_all_nav_pages_render():
    client.post("/app/settings/unlock", data={"password": "test-pw-phase2"})
    pages = ["/app", "/app/cases", "/app/pay", "/app/contracts", "/app/dismissal",
             "/app/grievances", "/app/ccma", "/app/challenge", "/app/documents",
             "/app/reports", "/app/sources", "/app/settings"]
    for p in pages:
        r = client.get(p)
        assert r.status_code == 200, p
        assert "Labour Shield" in r.text
        # No external resources (scripts/fonts/CDN). Official-source *links*
        # (gov.za/labour.gov.za) on the Sources page are user-facing references, not fetches.
        assert 'src="http' not in r.text and "fonts.g" not in r.text and "cdn" not in r.text.lower(), p


def test_case_create_assess_correct_rerun_persists():
    client.post("/app/settings/unlock", data={"password": "test-pw-phase2"})
    r = client.post("/app/cases", data={
        "title": "Late shifts case", "kind": "incident",
        "allegation": "Repeated late arrivals", "policy_version": "demo-policy-v1",
        "witnesses": "supervisor", "evidence_links": "roster"})
    assert r.status_code == 200
    assert "Late shifts case" in r.text
    cid = r.url.path.rsplit("/", 1)[-1]
    r2 = client.post(f"/app/cases/{cid}/assess")
    assert "EMPLOYEE_RESPONSE" in r2.text and "unknown" in r2.text
    r3 = client.post(f"/app/cases/{cid}/correct", data={
        "employee_response": "Bus disruption evidenced for the dates",
        "policy_version": "demo-policy-v1", "allegation": "Repeated late arrivals"})
    assert "Record version 2" in r3.text
    r4 = client.post(f"/app/cases/{cid}/assess")
    assert "version 2" in r4.text.lower()
    # Persistence: fresh store over same file sees the case.
    cases = workspace.list_cases("real")
    assert any(c["id"] == cid for c in cases)


def test_demo_isolated_from_real():
    client.get("/app?demo=1")
    demo_cases = workspace.list_cases("demo")
    assert len(demo_cases) >= 4
    assert workspace.list_cases("real") == []


def test_tool_pages_run_engines():
    r = client.post("/app/pay", data={"pay_amount": "30.23", "pay_basis": "hourly",
                                      "worker_category": "standard", "assessment_date": "2026-03-01",
                                      "sector_scope": "none_higher", "collective_scope": "none_higher",
                                      "wage_scope": "ordinary_cash",
                                      "ordinary_hours_per_week": "45", "days_per_week": "5"})
    assert "No issue identified in scope checked" in r.text
    r = client.post("/app/pay", data={"pay_amount": "10", "pay_basis": "hourly",
                                      "worker_category": "standard", "assessment_date": "2026-03-01"})
    assert "Issue identified on supplied facts" in r.text
    r = client.post("/app/contracts", data={"text": "The employee will be paid R9000 per month for 45 hours per week. Annual leave is 21 days."})
    assert r.status_code == 200 and "Checks" in r.text
    r = client.post("/app/grievances", data={"category": "harassment", "complainant_ref": "E1", "respondent_ref": "E2"})
    assert "escalat" in r.text.lower()
    r = client.post("/app/grievances", data={"category": "general", "complainant_ref": "1234567890123", "respondent_ref": "E2"})
    assert r.status_code == 400  # SA ID pattern rejected
    r = client.post("/app/ccma", data={"forum_question": "unknown", "referral_type": "dismissal",
                                       "event_date": "2026-11-01", "disputed_trigger": "yes"})
    assert "Professional review required" in r.text and "TENTATIVE" in r.text
    r = client.post("/app/dismissal", data={"notified_of_allegations": "yes"})
    assert "opportunity_to_respond" in r.text
    r = client.post("/app/challenge", data={"allegation": "Misconduct"})
    assert "employee" in r.text.lower()
    r = client.post("/guided/pay", data={"worker_category": "full-time-employee", "pay_amount": "6250",
                                         "pay_basis": "per-week", "ordinary_hours_per_week": "45",
                                         "days_per_week": "5", "assessment_date": "2026-03-01"})
    assert "Minimum wage check" in r.text


def test_upload_evidence_document_and_bundle_downloads():
    client.post("/app/settings/unlock", data={"password": "test-pw-phase2"})
    r = client.post("/app/cases", data={"title": "Evidence case", "kind": "incident", "allegation": "Late"})
    cid = r.url.path.rsplit("/", 1)[-1]
    r = client.post(f"/app/cases/{cid}/evidence",
                    files={"file": ("note.txt", b"Supervisor note: employee arrived late.", "text/plain")})
    assert r.status_code == 200
    ev = workspace._store("real").query("SELECT sha256 FROM evidence WHERE case_id=?", (cid,))
    assert len(ev) == 1
    r = client.post(f"/app/cases/{cid}/bundle")
    assert r.status_code == 200 and b"bundle_sha256" in r.content.lower()
    r = client.post("/app/documents/download", data={"template": "counselling_memo", "fmt": "docx",
                                                     "employee_ref": "EMP-1", "subject": "Counselling"})
    assert r.content[:2] == b"PK"  # DOCX zip magic
    r = client.post("/app/documents/download", data={"template": "counselling_memo", "fmt": "pdf",
                                                     "employee_ref": "EMP-1", "subject": "Counselling"})
    assert r.content.startswith(b"%PDF-")


def test_sources_page_lists_registry():
    r = client.get("/app/sources")
    assert "National Minimum Wage Amendment 2026" in r.text
    assert "unavailable" in r.text
    assert "gov.za" in r.text
