"""Synthetic behavioural regressions for the pre-Docket integrity milestone."""
import base64
import json
import re
from datetime import date, timedelta

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.rules import ccma_dates, pay
from app.ui import wflow, workspace as ws

NOTICE = dict(forum_question="ccma", event_date="2026-11-16", service_date="2026-11-17",
              disputed_trigger="no", referral_type="dismissal")
GUIDED = dict(forum="ccma", dismissal_date="2026-11-16", service_date="2026-11-17",
              trigger_disputed="yes", referral_type="dismissal")
PROCEDURE = dict(notified="yes", opportunity="no", representation="yes", language="yes",
                 investigation="yes", independent_dm="yes")
PASSWORD = "fictional-4499"


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("LS_DB", str(tmp_path / "personal.db"))
    monkeypatch.setenv("LS_DEMO_DB", str(tmp_path / "demo.db"))
    with TestClient(app) as c:
        yield c
    for mode in ("real", "demo"):
        restart(mode)


def restart(mode):
    path = ws._paths(mode)
    if path in ws._stores:
        ws._stores.pop(path).close()
    if path in ws._vaults:
        ws._vaults.pop(path).close()


def save(client, jid, answers):
    state = base64.urlsafe_b64encode(json.dumps({"answers": answers}).encode()).decode()
    return client.post(f"/guided/journey/{jid}/save", data={"state": state, "save_mode": "demo"})


def by_id(run):
    return {f["rule_id"]: f for f in run}


@pytest.mark.parametrize("jid,answers,expected", [
    ("harassment", dict(grievance_category="harassment", immediate_safety="no", description="Roster note 42",
                        complainant_ref="EMP-416", conflict="Line manager"),
     {"GRV-HARASSMENT-ESCALATION": "manual_review", "GRV-CONFLICT-OF-INTEREST": "potential_concern"}),
    ("grievance_raise", dict(grievance_category="discrimination", description="Roster note 43",
                             complainant_ref="EMP-417", conflict="Line manager"),
     {"GRV-DISCRIMINATION-ESCALATION": "manual_review", "GRV-CONFLICT-OF-INTEREST": "potential_concern"}),
    ("dismissed", dict(PROCEDURE, dismissal_date="2026-11-16", service_date="2026-11-17",
                       trigger_disputed="yes", referral_type="dismissal"),
     {"dismissal:opportunity_to_respond": "potential_concern", "dismissal:notified_of_allegations": "no_issue_in_scope",
      "ccma_workspace.disputed_trigger": "manual_review"}),
    ("dismissed", dict(PROCEDURE, representation="na", language="unknown"),
     {"dismissal:representation_offered": "not_applicable", "dismissal:language_opportunity_recorded": "unknown"}),
    ("ccma_prep", GUIDED, {"ccma_workspace.disputed_trigger": "manual_review"}),
    ("ccma_prep", dict(GUIDED, trigger_disputed="unknown"), {"ccma_workspace.disputed_trigger": "unknown"}),
    ("ccma_prep", dict(GUIDED, trigger_disputed="no"), {"ccma:referral_period": "potential_concern"}),
])
def test_guided_round_trip(client, jid, answers, expected):
    initial = wflow._run_engine(jid, answers)
    r = save(client, jid, answers)
    assert r.status_code == 200
    cid = r.url.path.split("/")[-1]
    first = ws.load_findings_history("demo", cid)
    restart("demo")
    assert client.get(r.url).status_code == 200
    payload = ws.get_case("demo", cid)
    assert answers.items() <= payload["facts"].items()
    assert client.post(r.url.path + "/assess?demo=1").status_code == 200
    history = ws.load_findings_history("demo", cid)
    assert len(history) == 2 and history[:1] == first
    for run in [initial, first[0][1], history[1][1]]:
        findings = by_id(run)
        for rule, status in expected.items():
            assert findings[rule]["status"] == status
        if jid == "ccma_prep":
            trace = findings["ccma_workspace.deadline_display"]["inputs"]
            assert (trace["forum_question"], trace["event_date"], trace["service_date"]) == (
                "ccma", "2026-11-16", "2026-11-17")
            assert ("2026-12-17" in str(run)) == (answers["trigger_disputed"] == "no")
        if jid == "dismissed" and answers.get("language") == "yes":
            assert findings["dismissal:procedure_overall"]["inputs"]["items_recorded"] == "6"
        assert by_id(initial) == findings


@pytest.mark.parametrize("jid,answers", [
    ("ccma_prep", dict(GUIDED, forum="invalid")),
    ("ccma_prep", dict(GUIDED, dismissal_date="2026-02-29")),
    ("ccma_prep", dict(GUIDED, trigger_disputed="maybe")),
    ("dismissed", dict(PROCEDURE, representation="incorrect")),
    ("harassment", dict(grievance_category="harassment", description="1234567890123")),
    ("grievance_raise", dict(grievance_category="discrimination", conflict="1234567890123")),
    ("harassment", {"tasks": "invalid"}),
    ("ccma_prep", []),
])
def test_invalid_guided_state_never_saved(client, jid, answers):
    assert save(client, jid, answers).status_code == 400
    assert ws.list_cases("demo") == []


@pytest.mark.parametrize("change", [
    {"forum_question": "unknown"}, {"disputed_trigger": "yes"}, {"disputed_trigger": "unknown"},
    {"disputed_trigger": ""}, {"service_date": ""}, {"event_date": ""}, {"referral_type": ""},
    {"referral_type": "unsupported"}, {"forum_question": "bargaining_council"},
])
def test_no_leaked_date(client, change):
    facts = dict(NOTICE, **change)
    result = client.post("/app/ccma", data=facts)
    assert result.status_code == 200 and "Professional review required" in result.text
    assert "2026-12-17" not in result.text and "URGENT MANUAL REVIEW" not in result.text
    cid = ws.create_case("demo", "Synthetic notice", "ccma", facts)
    case = client.post(f"/app/cases/{cid}/assess?demo=1")
    assert case.status_code == 200
    assert "2026-12-17" not in case.text and "17 December 2026" not in case.text
    assert "deadline_tentative" not in str(ws.load_latest_findings("demo", cid))
    assert "2026-12-17" not in client.get("/app?demo=1").text


def test_date_correction_does_not_promote_old_run(client):
    cid = ws.create_case("demo", "Synthetic notice", "ccma", NOTICE)
    path = f"/app/cases/{cid}"
    assert "2026-12-17" in client.post(path + "/assess?demo=1").text
    first = ws.load_findings_history("demo", cid)
    for endpoint in ("correct", "assess"):
        html = client.post(path + "/" + endpoint + "?demo=1", data={"disputed_trigger": "yes"}).text
        assert "2026-12-17" not in html.split('id="tab-history"')[0]
        assert "2026-12-17" not in client.get("/app?demo=1").text
    assert ws.load_findings_history("demo", cid)[:1] == first


def test_legacy_disagreement_preserved_but_inactive(client):
    facts = dict(GUIDED, trigger_disputed="")
    cid = ws.create_case("demo", "Synthetic legacy", "ccma", facts)
    legacy = [{"rule_id": "ccma:referral_period", "status": "potential_concern",
               "inputs": {"deadline_tentative": "2026-12-17"}, "explanation_plain": "TENTATIVE date: 2026-12-17"}]
    ws.save_findings("demo", cid, legacy)
    path = f"/app/cases/{cid}"
    assert "2026-12-17" not in client.get(path + "?demo=1").text.split('id="tab-history"')[0]
    assert "2026-12-17" not in client.get("/app?demo=1").text
    client.post(path + "/assess?demo=1")
    runs = ws.load_findings_history("demo", cid)
    assert runs[0][1] == legacy and "2026-12-17" not in str(runs[1][1])
    assert ws.get_case("demo", cid)["facts"] == facts


@pytest.mark.parametrize("anchor,holidays", [("9999-12-30", []), ("9999-12-01", [date.max])])
def test_date_bounds(anchor, holidays):
    fs, a = ccma_dates.assess_intake(dict(NOTICE, event_date=anchor, disputed_trigger=False, holidays=holidays))
    assert a["deadline"] is None and "manual_review" in {f["status"] for f in fs}
    assert "supported date range" in str(fs)
    _, valid = ccma_dates.assess_intake(dict(NOTICE, event_date=date.max - timedelta(days=30), disputed_trigger=False))
    assert valid["deadline"] == date.max


def test_overflow_http(client):
    r = client.post("/app/ccma", data=dict(forum_question="ccma", referral_type="dismissal", event_date="9999-12-30"))
    assert r.status_code in (200, 400) and "supported date range" in r.text and "9999-12-30" in r.text
    assert "deadline_tentative" not in r.text


@pytest.mark.parametrize("week,day,days", [(4, 8, 2), (40, 6, 5), (0, 0, 5), (0, 1, 5), (4, 0, 2), (0, None, 5)])
def test_schedule_conflict(week, day, days):
    f = pay.ordinary_hours_screen(dict(ordinary_hours_per_week=week, ordinary_hours_per_day=day, days_per_week=days))
    assert f["status"] == "unknown" and f["conflicts"]


@pytest.mark.parametrize("week,day,days", [(40, 8, 5), (4, 2, 2), (4, 4, 1), ("3.5", "2", 2)])
def test_schedule_control(week, day, days):
    f = pay.ordinary_hours_screen(dict(annual_earnings="200000", earnings_basis="statutory",
                                     assessment_date="2026-06-01", hours_scope="standard",
                                     ordinary_hours_per_week=week, ordinary_hours_per_day=day, days_per_week=days))
    assert f["status"] == "no_issue_in_scope"


def test_missing_and_invalid_hours_differ():
    missing, invalid = [pay.ordinary_hours_screen(dict(ordinary_hours_per_week=v, days_per_week=2))
                        for v in (None, "wrong")]
    assert missing["missing"] and invalid["conflicts"] and missing != invalid


@pytest.mark.parametrize("amount,rate", [("120.91", "30.2275"), ("120.92", "30.23"), ("120.93", "30.2325")])
def test_operand_precision(amount, rate):
    f = pay.nmw_screen(dict(pay_amount=amount, pay_basis="weekly", ordinary_hours_per_week=4,
                            assessment_date="2026-06-15", worker_category="standard"))
    assert f["inputs"]["hourly_rate"] == rate and "R" + rate + " is " in f["explanation_plain"]
    assert ("below" in f["explanation_plain"]) == (amount == "120.91")
    if amount != "120.92":
        assert "round" in f["explanation_plain"]


def test_evidence_distinctions(client):
    cid = ws.create_case("demo", "Synthetic notice", "ccma", dict(NOTICE, forum_question="unknown"))
    path = f"/app/cases/{cid}"
    html = client.post(path + "/assess?demo=1").text
    assert "Forum confirmed" not in html and "Forum — unknown" in html
    assert "Proof of service unconfirmed" in html and "☑ Locate service proof" not in html
    uploaded = client.post(path + "/evidence?demo=1", files={"file": ("note.txt", b"fictional")}).text
    assert "Proof of service unconfirmed" in uploaded and "sha256" in uploaded and "self-reported" in uploaded


def test_locked_dashboard_and_unavailable(client, monkeypatch):
    client.post("/app/settings/create", data=dict(new_password=PASSWORD, confirm_password=PASSWORD))
    assert "No cases exist" in client.get("/app").text
    ws.create_case("real", "Synthetic record", "ccma", NOTICE)
    client.post("/app/settings/lock")
    for path in ("/app", "/pro"):
        r = client.get(path)
        assert "vault is locked" in r.text
        assert all(s not in r.text for s in ("Active cases", "No cases exist", "Synthetic record"))
    client.post("/app/settings/unlock", data={"password": PASSWORD})
    assert "1 supplied in scope" in client.get("/app").text
    monkeypatch.setattr(ws, "get_case", lambda *a: (_ for _ in ()).throw(OSError()))
    assert "unavailable" in client.get("/app").text and "Active cases" not in client.get("/app").text


@pytest.mark.parametrize("kind,old,new", [
    ("incident", {"employee_response": "Note"}, {"employee_response": "Another note"}),
    ("misconduct", {"opportunity_to_respond": "yes"}, {"opportunity_to_respond": "no"}),
    ("pay", {"assessment_date": "2026-03-01", "pay_amount": "39"}, {"pay_amount": "30"}),
    ("contract", {"contract_text": "First terms"}, {"contract_text": "Second terms"}),
    ("grievance", {"category": "harassment"}, {"category": "discrimination"}),
    ("ccma", NOTICE, {"disputed_trigger": "yes", "event_date": "2026-11-15"}),
])
def test_kind_correction(client, kind, old, new):
    cid = ws.create_case("demo", "Synthetic", kind, dict(old, tasks=[]))
    path = f"/app/cases/{cid}"
    original = client.post(path + "/assess?demo=1")
    form = original.text.split("/correct?demo=1")[1].split("</form>")[0]
    for key in new:
        assert f'name="{key}"' in form
    history = ws.load_findings_history("demo", cid)
    assert client.post(path + "/correct?demo=1", data=new).status_code == 200
    payload = ws.get_case("demo", cid)
    assert new.items() <= payload["facts"].items() and payload["facts"]["tasks"] == []
    assert payload["version"] == 2 and old.items() <= payload["corrections"][0]["before"].items()
    assert ws.load_findings_history("demo", cid) == history
    client.post(path + "/assess?demo=1")
    assert len(ws.load_findings_history("demo", cid)) == 2


@pytest.mark.parametrize("kind,patch", [
    ("ccma", {"service_date": "2026-02-29"}), ("pay", {"pay_amount": "NaN"}),
    ("pay", {"days_per_week": "1.5"}), ("pay", {"pay_basis": "some"}),
    ("grievance", {"complainant_ref": "1234567890123"}), ("incident", {"tasks": "bad"}),
])
def test_bad_correction(client, kind, patch):
    cid = ws.create_case("demo", "Synthetic", kind, {})
    before = ws.get_case("demo", cid)
    assert client.post(f"/app/cases/{cid}/correct?demo=1", data=patch).status_code == 400
    assert ws.get_case("demo", cid) == before


def test_pay_intake_and_grievance_templates(client):
    assert 'name="disputed_trigger"' not in client.get("/app/cases/new?kind=pay&demo=1").text
    assert 'name="disputed_trigger"' in client.get("/app/cases/new?kind=ccma&demo=1").text
    cid = ws.create_case("demo", "Synthetic", "grievance", dict(category="harassment"))
    path = f"/app/cases/{cid}"
    choices = re.findall('option value="([^"]+)"', client.get(path+"?demo=1").text.split('id="template"')[1].split("</select>")[0])
    assert set(choices) == {"grievance_acknowledgement", "grievance_escalation_note"}
    for template in choices + ["meeting_preparation_checklist", "request_for_information"]:
        result = client.post(path+"/document?demo=1", data={"template": template})
        assert result.status_code == (200 if template in choices else 400)


def test_urgency_follows_notice_decision(client, monkeypatch):
    class FixedClock:
        @staticmethod
        def now(tz):
            from datetime import datetime
            return datetime(2026, 12, 10, tzinfo=tz)

    monkeypatch.setattr(ws, "datetime", FixedClock)
    assert "URGENT MANUAL REVIEW" in client.post("/app/ccma", data=NOTICE).text
    for change in (dict(service_date=""), dict(forum_question="unknown"), dict(disputed_trigger="unknown")):
        assert "URGENT MANUAL REVIEW" not in client.post("/app/ccma", data=dict(NOTICE, **change)).text


def test_dashboard_deadlines_follow_latest_eligible_assessment(client, monkeypatch):
    seen = []
    original = ws.build_dashboard_summary

    def observe(cases, findings, tasks, **kwargs):
        seen.append(tasks)
        return original(cases, findings, tasks, **kwargs)

    monkeypatch.setattr(ws, "build_dashboard_summary", observe)
    monkeypatch.setattr(ws, "DEMO_CASES", [])
    cid = ws.create_case("demo", "Synthetic date", "ccma", NOTICE)
    path = f"/app/cases/{cid}/"
    for endpoint, patch, count in [("assess", {}, 1), ("correct", {"service_date": ""}, 0),
                                   ("assess", {}, 0), ("correct", {"service_date": NOTICE["service_date"]}, 0),
                                   ("assess", {}, 1)]:
        if endpoint == "correct":
            page = client.get(path.rstrip("/") + "?demo=1")
            patch = dict(patch, case_revision=re.search(r'name="case_revision" value="([^"]+)"', page.text)[1])
        assert client.post(path + endpoint + "?demo=1", data=patch).status_code == 200
        client.get("/app?demo=1")
        assert [t["due_date"] for t in seen[-1]] == ["2026-12-17"] * count


@pytest.mark.parametrize("jid,bad", [
    ("ccma_prep", "not-base64"), ("dismissed", "e30="),
    ("harassment", base64.urlsafe_b64encode(b'{"answers":{"conflict":false}}').decode()),
])
def test_malformed_save(client, jid, bad):
    response = client.post("/guided/journey/" + jid + "/save", data={"state": bad})
    assert response.status_code == 400 and ws.list_cases("demo") == []


def test_old_guided_grievance_no_backfill(client):
    original = {"grievance_category": "harassment", "conflict": "Line manager", "complainant_ref": ""}
    cid = ws.create_case("demo", "Synthetic legacy", "grievance", original)
    previous = [{"rule_id": "GRV-CONFLICT-UNKNOWN", "status": "unknown", "inputs": {}}]
    ws.save_findings("demo", cid, previous)
    path = f"/app/cases/{cid}"
    client.post(path + "/assess?demo=1")
    first, second = ws.load_findings_history("demo", cid)
    assert first[1] == previous
    assert {"GRV-HARASSMENT-ESCALATION", "GRV-CONFLICT-OF-INTEREST"} <= by_id(second[1]).keys()
    assert ws.get_case("demo", cid)["facts"] == original
    client.post(path + "/correct?demo=1", data={"category": "discrimination", "conflict_of_interest": ""})
    client.post(path + "/assess?demo=1")
    latest = by_id(ws.load_latest_findings("demo", cid))
    assert {"GRV-DISCRIMINATION-ESCALATION", "GRV-CONFLICT-UNKNOWN"} <= latest.keys()
    assert "GRV-HARASSMENT-ESCALATION" not in latest
    assert original.items() <= ws.get_case("demo", cid)["corrections"][0]["before"].items()


def test_uncertain_date_rule():
    for uncertain in (None, "unknown", "na", ""):
        fs, a = ccma_dates.assess_intake(dict(NOTICE, disputed_trigger=uncertain))
        assert a["deadline"] is None and "manual_review" in {f["status"] for f in fs}


def test_partial_storage_failure_is_visible(client, monkeypatch):
    def fail(*args):
        raise OSError("synthetic write failure")

    monkeypatch.setattr(ws, "save_findings", fail)
    result = save(client, "ccma_prep", GUIDED)
    assert "Case saved" in result.text and "assessment could not be stored" in result.text
    cid = ws.list_cases("demo")[0]["id"]
    assert cid in result.text and not ws.load_findings_history("demo", cid)


def test_legacy_procedure_and_new_four_state_correction(client):
    facts = dict(PROCEDURE, representation="", dismissal_date="2026-11-16", trigger_disputed="")
    cid = ws.create_case("demo", "Earlier guided case", "misconduct", facts)
    path = f"/app/cases/{cid}"
    client.post(path + "/assess?demo=1")
    first = ws.load_findings_history("demo", cid)
    assert by_id(first[0][1])["dismissal:representation_offered"]["status"] == "unknown"
    assert by_id(first[0][1])["dismissal:opportunity_to_respond"]["status"] == "potential_concern"
    patch = {"representation_offered": "na", "investigation_held": "unknown",
             "opportunity_to_respond": "yes", "language_opportunity_recorded": "no"}
    response = client.post(path + "/correct?demo=1", data=patch)
    assert "Re-run the assessment" in response.text
    restart("demo")
    assert ws.load_findings_history("demo", cid) == first
    client.post(path + "/assess?demo=1")
    latest = by_id(ws.load_latest_findings("demo", cid))
    assert [latest["dismissal:" + key]["status"] for key in patch] == [
        "not_applicable", "unknown", "no_issue_in_scope", "potential_concern"]
    assert facts.items() <= ws.get_case("demo", cid)["facts"].items()


def test_invalid_professional_intake(client):
    for facts in [dict(kind="ccma", event_date="2026-02-29"), dict(kind="grievance", complainant_ref="1234567890123")]:
        assert client.post("/app/cases?demo=1", data=facts).status_code == 400
    assert ws.list_cases("demo") == []
