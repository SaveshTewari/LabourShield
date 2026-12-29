"""Phase 4: adaptive workflows, tasks, dashboard definitions, confidentiality.
Self-authored by the single executing agent (not independent verification)."""
import base64
import json

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.ui import workspace

client = TestClient(app)


@pytest.fixture(autouse=True)
def _isolated(tmp_path, monkeypatch):
    monkeypatch.setenv("LS_DB", str(tmp_path / "real.db"))
    monkeypatch.setenv("LS_DEMO_DB", str(tmp_path / "demo.db"))
    yield


def _state(perspective="employee", answers=None):
    return base64.urlsafe_b64encode(json.dumps(
        {"perspective": perspective, "answers": answers or {}}).encode()).decode()


def _post_step(jid, state, step, fields, action="next"):
    data = {"state": state, "step": str(step), "action": action}
    data.update(fields)
    return client.post(f"/guided/journey/{jid}", data=data)


def _extract_state(html):
    import re
    m = re.search(r'name="state" value="([^"]+)"', html)
    return m.group(1) if m else None


def test_guided_underpaid_branching_and_result():
    r = client.get("/guided/journey/underpaid?perspective=employee")
    assert r.status_code == 200 and "Step 1 of" in r.text and "Why we ask" in r.text
    st = _extract_state(r.text)
    r = _post_step("underpaid", st, 0, {"pay_amount": "5800", "pay_basis": "monthly"})
    assert "Worker category" in r.text or "worker" in r.text.lower()
    st = _extract_state(r.text)
    r = _post_step("underpaid", st, 1, {"worker_category": "standard"})
    st = _extract_state(r.text)
    r = _post_step("underpaid", st, 2, {"ordinary_hours_per_week": "45", "days_per_week": "5",
                                        "assessment_date": "2026-03-01"})
    assert "review your answers" in r.text
    st = _extract_state(r.text)
    r = _post_step("underpaid", st, 3, {}, action="assess")
    assert "Minimum wage" in r.text or "minimum" in r.text.lower()
    assert "Still missing" in r.text and "Evidence checklist" in r.text
    assert "Save as a case" in r.text


@pytest.mark.parametrize("basis,quick_basis,amount", [("monthly", "per-month", "3900"), ("weekly", "per-week", "900")])
def test_guided_pay_uses_supplied_weekly_hours(basis, quick_basis, amount):
    facts = {"pay_amount": amount, "pay_basis": basis, "worker_category": "standard",
             "ordinary_hours_per_week": "30", "days_per_week": "5", "assessment_date": "2026-06-15"}
    stepped = _post_step("underpaid", _state(answers=facts), 3, {}, action="assess")
    quick = client.post("/guided/pay", data={**facts, "pay_basis": quick_basis, "worker_category": "full-time-employee"})
    for result in (stepped, quick):
        assert "Hourly equivalent R30.00 is below" in result.text
    facts["ordinary_hours_per_week"] = "unknown"
    assert "conversion needs" in _post_step("underpaid", _state(answers=facts), 3, {}, action="assess").text


def test_guided_conditional_and_unknown_handling():
    r = client.get("/guided/journey/warning")
    st = _extract_state(r.text)
    r = _post_step("warning", st, 0, {"allegation": "Late shifts", "policy_version": "v1"})
    # response_obtained defaults unknown -> employee_response must NOT appear
    assert "Has the employee" in r.text or "response been obtained" in r.text
    assert "Employee response (as given)" not in r.text
    st = _extract_state(r.text)
    r = _post_step("warning", st, 1, {"response_obtained": "yes"})
    assert "Employee response (as given)" in r.text  # conditional follow-up appears


def test_guided_save_case_demo_persists():
    r = client.get("/guided/journey/underpaid")
    st = _extract_state(r.text)
    r = _post_step("underpaid", st, 0, {"pay_amount": "30.23", "pay_basis": "hourly"})
    st = _extract_state(r.text)
    r = _post_step("underpaid", st, 1, {"worker_category": "standard"})
    st = _extract_state(r.text)
    r = _post_step("underpaid", st, 2, {"assessment_date": "2026-03-01"})
    st = _extract_state(r.text)
    r = client.post("/guided/journey/underpaid/save", data={"state": st, "save_mode": "demo"})
    assert r.status_code == 200
    assert workspace.list_cases("demo"), "guided save must persist in demo vault"
    assert workspace.list_cases("real") == []


def test_guided_harassment_no_investigation_advice():
    r = client.get("/guided/journey/harassment")
    st = _extract_state(r.text)
    r = _post_step("harassment", st, 0, {"immediate_safety": "no"})
    st = _extract_state(r.text)
    r = _post_step("harassment", st, 1, {"grievance_category": "harassment", "description": "Unwanted comments"})
    st = _extract_state(r.text)
    r = _post_step("harassment", st, 2, {"complainant_ref": "E9"}, action="assess")
    assert "does not investigate" in r.text
    assert "qualified" in r.text.lower()
    assert "Professional review required" in r.text or "manual" in r.text.lower()


def test_task_lifecycle_and_dedupe():
    client.post("/app/settings/unlock", data={"password": "phase4-pw-test"})
    r = client.post("/app/cases", data={"title": "Task case", "kind": "incident", "allegation": "Late"})
    cid = r.url.path.rstrip("/").rsplit("/", 1)[-1]
    for _ in range(2):
        client.post(f"/app/cases/{cid}/tasks/add",
                    data={"title": "Get roster", "rule_id": "x:1", "owner_ref": "HR-1", "due_date": "2026-12-20"})
    payload = workspace.get_case("real", cid)
    tasks = payload["facts"]["tasks"]
    assert len(tasks) == 1 and tasks[0]["owner_ref"] == "HR-1"
    tid = tasks[0]["id"]
    client.post(f"/app/cases/{cid}/tasks/{tid}/toggle", data={"note": "Requested"})
    payload = workspace.get_case("real", cid)
    assert payload["facts"]["tasks"][0]["status"] == "done"
    assert payload["facts"]["tasks"][0]["notes"]
    client.post(f"/app/cases/{cid}/tasks/{tid}/toggle", data={})
    assert workspace.get_case("real", cid)["facts"]["tasks"][0]["status"] == "open"
    r = client.get("/app")
    assert "Open persisted tasks: 1" in r.text


def test_dashboard_definitions_separate():
    client.post("/app/settings/unlock", data={"password": "phase4-pw-test"})
    client.post("/app/cases", data={"title": "Dash case", "kind": "pay", "pay_amount": "10",
                                    "pay_basis": "hourly", "worker_category": "standard",
                                    "assessment_date": "2026-03-01"})
    cid = workspace.list_cases("real")[0]["id"]
    client.post(f"/app/cases/{cid}/assess")
    r = client.get("/app")
    assert "Findings needing action" in r.text
    assert "Professional review required" in r.text
    assert "Unknown / unavailable" in r.text
    assert "Verified deadlines due:" in r.text
    assert "Tentative (never merged into verified)" in r.text


def test_grievance_document_guard():
    client.post("/app/settings/unlock", data={"password": "phase4-pw-test"})
    client.post("/app/grievances", data={"category": "harassment", "complainant_ref": "E1", "respondent_ref": "E2"})
    cid = [c for c in workspace.list_cases("real") if c["kind"] == "grievance"][0]["id"]
    r = client.post(f"/app/cases/{cid}/document", data={"template": "counselling_memo"})
    assert r.status_code == 400
    r = client.post(f"/app/cases/{cid}/document", data={"template": "grievance_acknowledgement"})
    assert r.status_code == 200 and r.content[:2] == b"PK"
    r = client.get(f"/app/cases/{cid}")
    assert "grievance_escalation_note" in r.text  # suggested, not counselling defaults
    assert "counselling_memo" not in r.text.split("Suggested templates")[1].split("</select>")[0]


def test_case_tabs_and_human_labels():
    client.post("/app/settings/unlock", data={"password": "phase4-pw-test"})
    client.post("/app/grievances", data={"category": "general", "complainant_ref": "E1", "respondent_ref": "E2"})
    cid = [c for c in workspace.list_cases("real") if c["kind"] == "grievance"][0]["id"]
    r = client.get(f"/app/cases/{cid}")
    assert 'href="#tab-tasks"' in r.text and 'id="tab-tasks"' in r.text
    assert "Complainant reference" in r.text
    assert "Unknown — information missing" in r.text or "Professional review required" in r.text
    assert "complainant_ref" not in r.text.split("Parties and references")[1].split("</table>")[0].split("<td>")[0]


def test_sources_search_and_viewer():
    r = client.get("/app/sources?q=minimum+wage")
    assert "National Minimum Wage Amendment 2026" in r.text
    assert "Van Wyk" not in r.text
    r = client.get("/app/sources/view?file=NMW-Amendment-2026-Gazette-54075.pdf")
    assert r.status_code == 200 and r.content[:5] == b"%PDF-"
    r = client.get("/app/sources/view?file=../registry.json")
    assert r.status_code == 400
