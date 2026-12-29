"""End-to-end demo stories (docs/DEMO_STORIES.md) through real modules + HTTP."""
from fastapi.testclient import TestClient

from app.main import app
from app.modules.incidents.incidents import assess_incident, build_chronology
from app.modules.challenge.challenge import challenge
from app.rules import pay, dismissal, ccma_dates
from app.modules.grievances.grievances import intake_grievance, assess_grievance, can_view
from app.modules.bundles.bundles import build_bundle, verify_manifest
from app.modules.ccma.workspace import capture_notice, review_notice

client = TestClient(app)


def test_http_guided_and_pro_and_host_guard():
    assert client.get("/guided").status_code == 200
    assert client.get("/pro").status_code == 200
    assert client.get("/pro?demo=1").status_code == 200
    assert client.get("/healthz", headers={"Host": "evil.example"}).status_code == 400


def test_story_a_lateness_conflict_then_correction():
    case = {"allegation": "9 late arrivals March 2026", "policy_version": "demo-v1",
            "witnesses": ["supervisor"], "evidence_links": ["roster"],
            "employee_response": None,
            "events": [{"event_id": "e1", "title": "late arrival", "date": "2026-03-12"},
                       {"event_id": "e1", "title": "late arrival", "date": "2026-03-13"}]}
    chrono = build_chronology(case["events"])
    assert chrono["conflicts"], "conflicting dates must surface"
    findings = assess_incident(case) + challenge(case)
    assert any(f["status"] in ("unknown", "potential_concern") for f in findings)
    assert not any(f["status"] == "no_issue_in_scope" and "response" in f["rule_id"] for f in findings)
    # Correction loop: record response + resolve conflict, rerun.
    case2 = {**case, "employee_response": "bus breakdown evidenced", "events": case["events"][:1],
             "alternative_explanations": ["public transport disruption 12 Mar"]}
    build_chronology(case2["events"])
    f2 = assess_incident(case2)
    assert any("EMPLOYEE_RESPONSE" in f["rule_id"] and f["status"] != "unknown" for f in f2)


def test_story_b_pay_across_march_change():
    before = pay.nmw_screen({"worker_category": "standard", "assessment_date": "2026-02-28",
                             "pay_amount": "30.23", "pay_basis": "hourly"})
    after = pay.nmw_screen({"worker_category": "standard", "assessment_date": "2026-03-01",
                            "sector_scope": "none_higher", "collective_scope": "none_higher",
                            "wage_scope": "ordinary_cash", "pay_amount": "30.23", "pay_basis": "hourly"})
    assert before["status"] == "unavailable" and after["status"] == "no_issue_in_scope"
    unk = pay.ordinary_hours_screen({"ordinary_hours_per_week": "45"})
    assert unk["status"] == "unknown"


def test_story_c_ccma_disputed_trigger_and_bundle_manifest():
    notice = capture_notice({"forum_question": "unknown", "referral_type": "dismissal",
                             "event_date": "2026-11-01", "disputed_trigger": True})
    _, assessment = ccma_dates.assess_intake({"referral_type": "dismissal", "disputed_trigger": True,
                                              "trigger_date": "2026-11-01"})
    review = review_notice(notice, assessment)
    dd = review["deadline_display"]
    assert dd is None or dd.get("deadline") is None  # disputed trigger: no deadline shown
    bundle = build_bundle({"id": "CASE-DEMO-C"}, [{"id": "ex1", "title": "Roster", "sha256": "a" * 64,
                                                   "pages": 3, "case_id": "CASE-DEMO-C"}])
    ok, problems = verify_manifest(bundle["manifest"], {"ex1": {"pages": 3, "sha256": "a" * 64}})
    assert ok, problems


def test_story_d_grievance_confidential_escalation():
    g = intake_grievance({"category": "harassment", "complainant_ref": "EMP-002",
                          "respondent_ref": "EMP-003", "conflict_of_interest": None})
    assert g["sensitive"] is True and g["confidential"] is True
    out = assess_grievance(g)
    assert any("escalat" in (f["explanation_plain"] + (f.get("remediation") or "")).lower() for f in out)
    assert can_view(g, "manager") is False
    assert can_view(g, "owner") is True


def test_dismissal_procedure_story():
    out = dismissal.assess_procedure({"notified_of_allegations": True,
                                      "opportunity_to_respond": True})
    assert out[-1]["status"] == "unknown"  # remainder missing -> cannot clear
