"""Synthetic privacy and workplace-intake controls through the actual HTTP routes."""
import base64
import io
import json
import re
import sqlite3
import tempfile
import zipfile
from urllib.parse import urlencode

import pytest
from fastapi.testclient import TestClient

from app.core.audit import verify_chain
from app.main import app
from app.modules.grievances.grievances import (
    assess_grievance, intake_grievance, record_resolution_step, record_response,
)
from app.ui import workspace as ws

STANDARD = "/app/grievances"
URGENT = "/guided/journey/harassment"
RAISE = "/guided/journey/grievance_raise"
MARK = "FICT-CEDAR-QZ"
CLINICAL = "Medical record: " + MARK


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("LS_DB", str(tmp_path / "personal.db"))
    monkeypatch.setenv("LS_DEMO_DB", str(tmp_path / "demo.db"))
    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path))
    monkeypatch.setattr(ws, "DEMO_CASES", [])
    ws._vault("real").unlock("fictional-passphrase")
    ws._store("real")  # Initialise case tables even when validation prevents the first write.
    with TestClient(app, follow_redirects=False) as http:
        yield http
    for mode in ("real", "demo"):
        for cache in (ws._stores, ws._vaults):
            item = cache.pop(ws._paths(mode), None)
            if item:
                item.close()


def rows():
    with sqlite3.connect(ws._paths("real")) as conn:
        conn.row_factory = sqlite3.Row
        return {name: [dict(r) for r in conn.execute(f"SELECT * FROM {name} ORDER BY rowid")]
                for name in ("cases", "findings", "audit_events", "evidence")}


def state(**answers):
    return base64.urlsafe_b64encode(json.dumps({"answers": answers}).encode()).decode()


def advance(client, path, page, action="next", **values):
    hidden = dict(re.findall(r'name="(step|state)" value="([^"]+)"', page.text))
    assert set(hidden) == {"state", "step"}
    return client.post(path, data=dict(hidden, action=action, **values))


def assert_private(response):
    assert response.status_code == 400
    assert MARK not in response.text and 'name="state"' not in response.text
    assert "content-disposition" not in response.headers


def test_category_and_unfair_treatment_account_persist_conflict(client):
    account = "I received unfair treatment at work for raising scheduling concerns."
    response = client.post(STANDARD, data=dict(category="unfair_treatment", description=account,
                           conflict_of_interest="Roster officer", immediate_safety="no"))
    assert response.status_code == 200 and "GRV-CONFLICT-OF-INTEREST" in response.text
    record, = rows()["cases"]
    assert record["sensitive"] == 1
    facts = ws.get_case("real", record["id"])["facts"]
    assert facts["description"] == account and facts["category"] == "unfair_treatment"
    assert "Immediate safety concern recorded" not in response.text


def test_guided_unfair_category_needs_no_narrative(client):
    page = advance(client, RAISE, client.get(RAISE), grievance_category="unfair_treatment")
    page = advance(client, RAISE, page, outcome_wanted="Review by a different handler")
    review = advance(client, RAISE, page, conflict="Team lead")
    result = advance(client, RAISE, review, "assess")
    assert result.status_code == 200 and "GRV-CONFLICT-OF-INTEREST" in result.text
    assert not rows()["cases"]


@pytest.mark.parametrize("account", [
    "Hospitality staff were excluded from the shift ballot.",
    "Unfair TREATMENT: allocation of weekends at a district HOSPITAL.",
    "The medical records clerk reported unfair rostering at the hospital admissions desk.",
    "The medical-device warehouse and medical centre share a supervisor.",
    "Disability harassment after I requested reasonable accommodation.",
    "Mental-health disability-related discrimination and a breach of medical confidentiality.",
    "Water treatment plant staff report unequal treatment for union duties.",
], ids=["hospitality", "hospital", "institutional-role", "medical-sector", "accommodation", "confidentiality", "plant"])
def test_workplace_context_preserved(account):
    case = intake_grievance({"description": account, "category": "discrimination"})
    assert case["allegation_summary"] == account
    assert assess_grievance(case)[0]["status"] == "manual_review"


def test_guided_hospital_safety_then_explicit_save(client):
    page = advance(client, URGENT, client.get(URGENT), immediate_safety="yes")
    assert "10111" in page.text and "before the next shift" in page.text
    account = "Unwanted sexual comments on night shift at a private hospital."
    page = advance(client, URGENT, page, grievance_category="harassment", description=account)
    review = advance(client, URGENT, page, conflict="Shift lead")
    result = advance(client, URGENT, review, "assess")
    assert "GRV-HARASSMENT-ESCALATION" in result.text and "manual_review" in result.text
    assert not rows()["cases"]
    encoded = re.search('name="state" value="([^"]+)"', result.text)[1]
    saved = client.post(URGENT + "/save", data=dict(state=encoded, save_mode="real"))
    assert saved.status_code == 303
    cid = saved.headers["location"].split("/")[-1]
    facts = ws.get_case("real", cid)["facts"]
    assert facts["description"] == account and facts["immediate_safety"] == "yes"
    assert facts["category"] == "harassment" and facts["conflict_of_interest"] == "Shift lead"
    events = rows()["audit_events"]
    assert [r["action"] for r in events] == ["case.created", "case.assessed"]
    assert verify_chain(events)


def test_disability_guidance_without_clinical_disclosure(client):
    response = client.post(STANDARD, data=dict(category="discrimination",
                           conflict_of_interest="Officer breached medical confidentiality",
                           description="Disability harassment after requesting flexible hours"))
    assert response.status_code == 200
    assert "GRV-DISCRIMINATION-ESCALATION" in response.text
    assert "GRV-CONFLICT-OF-INTEREST" in response.text
    assert "accommodation" in response.text and "adjustments" in response.text
    assert "decide liability" in response.text


@pytest.mark.parametrize("text", [
    "Unfair treatment. Ongoing treatment plan", "HosPital—admission",
    "Medical  \n RECORD", "DiAGNoSIS", "prescription", "patient_number",
    "Medical aid membership number", "medica\u200btion", "dose 15 mg", "123456 7890 123", "１２３４５６７８９０１２３",
], ids=["mixed", "admission", "record", "diagnosis", "prescription", "patient-id",
        "membership", "format-character", "dose", "spaced-id", "wide-id"])
def test_nested_details_rejected_without_echo(text):
    case = intake_grievance({"category": "harassment"})
    value = text + " " + MARK
    for fn, arg in [(record_response, value), (record_resolution_step, {"note": value})]:
        with pytest.raises(ValueError) as caught:
            fn(case, arg)
        assert MARK not in str(caught.value)
    assert not case["steps"] and not case["response_recorded"]


def test_prohibited_key_never_interpolated():
    with pytest.raises(ValueError) as caught:
        intake_grievance({"steps": [{"medical_record_" + MARK: "x"}]})
    assert MARK not in str(caught.value)


def test_urgent_mixed_input_rejected_before_review(client):
    page = advance(client, URGENT, client.get(URGENT), immediate_safety="yes")
    response = advance(client, URGENT, page, grievance_category="harassment",
                       description="Hospital roster. " + CLINICAL)
    assert_private(response)
    assert "Nothing was saved" in response.text and "10111" in response.text
    assert "Preserve original" in response.text and "confidential" in response.text
    assert response.headers["cache-control"] == "no-store"
    assert not any(rows().values())


def test_direct_guided_state_cannot_reflect_on_back_or_save(client):
    encoded = state(grievance_category="harassment", description=CLINICAL)
    for path, fields in [(RAISE, dict(step=1, action="back")), (RAISE + "/save", dict(save_mode="real"))]:
        response = client.post(path, data=dict(state=encoded, **fields))
        assert_private(response)
        assert encoded not in response.text and "emergency" in response.text
    assert not any(rows().values())


def test_unsaved_urgent_guidance_has_no_side_effects(client, tmp_path, caplog, capsys):
    before = rows()
    sql = []
    conn = ws._store("real")._conn
    conn.set_trace_callback(sql.append)
    result = client.post(STANDARD, data=dict(category="harassment", immediate_safety="yes",
                         conflict_of_interest="Hospital supervisor", complainant_ref=CLINICAL))
    conn.set_trace_callback(None)
    assert_private(result)
    assert rows() == before
    assert not any(re.search(r"(?i)\b(insert|update|delete|replace)\b", query) for query in sql)
    assert "Nothing was saved" in result.text and "10111" in result.text
    assert "case saved" not in result.text and "GRV-" not in result.text
    assert MARK not in caplog.text + str(capsys.readouterr())
    for path in tmp_path.rglob("*"):
        if path.is_file():
            assert MARK.encode() not in path.read_bytes()


def test_unknown_conflict_cannot_clear(client):
    result = client.post(STANDARD, data=dict(category="general", immediate_safety=""))
    assert "GRV-CONFLICT-UNKNOWN" in result.text and "GRV-RESPONSE-MISSING" in result.text
    assert "no_issue_in_scope" not in result.text


def test_ambiguous_or_injected_form_never_commits(client):
    for pairs in [[("immediate_safety", "yes"), ("immediate_safety", "no")],
                  [("medical_record", MARK)], [(MARK, "x"), (MARK, "y")],
                  [("category", "harassment"), ("category", "general")]]:
        result = client.post(STANDARD, content=urlencode(pairs),
                             headers={"Content-Type": "application/x-www-form-urlencoded"})
        assert_private(result)
        assert "10111" in result.text
    assert not any(rows().values())


def test_guided_conflicting_safety_answers_do_not_hide_danger(client):
    result = advance(client, URGENT, client.get(URGENT), immediate_safety="yes", immediate_safety__unknown="yes")
    assert_private(result)
    assert "10111" in result.text


def test_grievance_title_cannot_bypass_screen(client):
    assert_private(client.post("/app/cases", data=dict(kind="grievance", title=CLINICAL)))
    assert not any(rows().values())


def test_other_category_does_not_copy_free_text_to_findings(client):
    result = client.post(STANDARD, data=dict(category="other", other_text="Harassment " + MARK))
    assert "GRV-HARASSMENT-ESCALATION" in result.text
    record, = rows()["cases"]
    assert MARK in ws.get_case("real", record["id"])["facts"]["other_text"]
    findings = ws.load_latest_findings("real", record["id"])
    assert findings[0]["inputs"]["allegation_categories"] == "other, harassment"
    assert "cedar" not in result.text.casefold()


def test_rejected_correction_cannot_reach_history_doc_or_bundle(client):
    client.post(STANDARD, data=dict(category="general", complainant_ref="SYN-R"))
    before = rows()
    cid = before["cases"][0]["id"]
    case = "/app/cases/" + cid
    assert_private(client.post(case + "/correct", data=dict(description=CLINICAL)))
    assert rows() == before
    assert MARK not in str(ws.get_case("real", cid)) + str(ws.load_findings_history("real", cid))
    assert client.post(case + "/bundle", data={}).status_code == 400
    draft = client.post(case + "/document", data=dict(template="grievance_acknowledgement"))
    with zipfile.ZipFile(io.BytesIO(draft.content)) as archive:
        assert all(MARK.encode() not in archive.read(n) for n in archive.namelist())
    bundle = client.post("/app/reports/bundle", data=dict(case_id=cid, fmt="txt", confirm_grievance="yes"))
    assert bundle.status_code == 200 and "bundle_sha256" in bundle.text and MARK not in bundle.text
    assert verify_chain(rows()["audit_events"])


def test_grievance_tasks_and_studio_cannot_launder_details(client):
    client.post(STANDARD, data=dict(category="harassment"))
    before = rows()
    cid = before["cases"][0]["id"]
    assert_private(client.post(f"/app/cases/{cid}/tasks/add", data=dict(title=CLINICAL)))
    for path in ("/app/documents", "/app/documents/download"):
        assert_private(client.post(path, data=dict(case_id=cid, template="grievance_acknowledgement",
                                                    subject=CLINICAL)))
    assert rows() == before


def test_locked_vault_blocks_protected_content_and_save(client):
    client.post(STANDARD, data=dict(category="harassment", complainant_ref=MARK))
    before = rows()
    cid = before["cases"][0]["id"]
    ws._vault("real").lock()
    for path, fields in [(f"/app/cases/{cid}/correct", dict(description=CLINICAL)),
                         ("/app/documents", dict(case_id=cid, template="grievance_acknowledgement")),
                         (URGENT + "/save", dict(state=state(description="Roster"), save_mode="real"))]:
        response = client.post(path, data=fields)
        assert "vault is locked" in response.text and MARK not in response.text
    result = client.post(STANDARD, data=dict(category="harassment", immediate_safety="yes"))
    assert "not saved" in result.text and "emergency" in result.text and MARK not in result.text
    assert rows() == before


def test_unauthorised_host_and_origin_cannot_create(client):
    for headers in [
        {"host": "invalid.example"},
        {"origin": "https://127.0.0.1.invalid.example"},
        {"origin": "null", "sec-fetch-site": "same-origin"},
        {"origin": "null"},
        {"origin": " NULL ", "sec-fetch-site": "same-origin"},
        {"origin": "http://testserver/extra"},
        {"origin": "https://testserver"},
        {"origin": "http://localhost"},
        {"origin": "http://testserver", "sec-fetch-site": "cross-site"},
        {"sec-fetch-site": "cross-site"},
        {"sec-fetch-site": "same-site"},
        {"sec-fetch-site": "none"},
        {"referer": "https://invalid.example/page"},
        {"referer": "http://user@testserver/page"},
        [("origin", "http://testserver"), ("origin", "https://invalid.example")],
        [("sec-fetch-site", "same-origin"), ("sec-fetch-site", "cross-site")],
    ]:
        result = client.post(STANDARD, headers=headers, data={"category": "harassment", "description": MARK})
        assert result.status_code == 400, headers
        assert MARK not in result.text
        assert not any(rows().values())


def test_guided_null_origin_requires_same_origin_fetch_metadata(client):
    start = client.get(URGENT)
    assert start.headers["referrer-policy"] == "no-referrer"
    hidden = dict(re.findall(r'name="(step|state)" value="([^"]+)"', start.text))
    step1 = client.post(
        URGENT,
        data=dict(hidden, action="next", immediate_safety="yes"),
        headers={"origin": "null", "sec-fetch-site": "same-origin"},
    )
    assert step1.status_code == 200 and "before the next shift" in step1.text
    for bad_headers in [
        {"origin": "null"},
        {"origin": "null", "sec-fetch-site": "cross-site"},
        {"origin": "null", "sec-fetch-site": "same-site"},
        {"origin": "null", "sec-fetch-site": "none"},
        {"origin": "https://invalid.example", "sec-fetch-site": "same-origin"},
        {"origin": "http://testserver", "sec-fetch-site": "cross-site"},
        {"sec-fetch-site": "cross-site"},
        {"referer": "https://invalid.example/page"},
    ]:
        denied = client.post(
            URGENT,
            data=dict(hidden, action="next", immediate_safety="yes", description=CLINICAL),
            headers=bad_headers,
        )
        assert_private(denied)
    hidden1 = dict(re.findall(r'name="(step|state)" value="([^"]+)"', step1.text))
    step2 = client.post(
        URGENT,
        data=dict(hidden1, action="next", grievance_category="harassment", description="Night shift at a hospital"),
        headers={"origin": "null", "sec-fetch-site": "same-origin"},
    )
    hidden2 = dict(re.findall(r'name="(step|state)" value="([^"]+)"', step2.text))
    review = client.post(
        URGENT,
        data=dict(hidden2, action="next", conflict="Shift lead"),
        headers={"origin": "null", "sec-fetch-site": "same-origin"},
    )
    hidden3 = dict(re.findall(r'name="(step|state)" value="([^"]+)"', review.text))
    result = client.post(
        URGENT,
        data=dict(hidden3, action="assess"),
        headers={"origin": "null", "sec-fetch-site": "same-origin"},
    )
    assert result.status_code == 200 and "GRV-HARASSMENT-ESCALATION" in result.text
    encoded = re.search(r'name="state" value="([^"]+)"', result.text)[1]
    denied_save = client.post(
        URGENT + "/save",
        data={"state": encoded, "save_mode": "real"},
        headers={"origin": "null", "sec-fetch-site": "cross-site"},
    )
    assert_private(denied_save)
    assert not any(rows().values())
    saved = client.post(
        URGENT + "/save",
        data={"state": encoded, "save_mode": "real"},
        headers={"origin": "null", "sec-fetch-site": "same-origin"},
    )
    assert saved.status_code == 303
    assert len(rows()["cases"]) == 1


def test_matching_origin_with_uppercase_host_accepted(client):
    result = client.post(
        STANDARD,
        headers={"host": "LOCALHOST:8765", "origin": "http://localhost:8765", "sec-fetch-site": "same-origin"},
        data={"category": "unfair_treatment", "description": "Roster dispute"},
    )
    assert result.status_code == 200 and "GRV-CONFLICT-UNKNOWN" in result.text


def test_guided_save_requires_explicit_valid_destination(client):
    encoded = state(grievance_category="harassment", description="Unwanted comments")
    for extra in ({}, {"save_mode": "other"}):
        result = client.post(URGENT + "/save", data=dict(state=encoded, **extra))
        assert_private(result)
    assert not any(rows().values()) and not ws.list_cases("demo")
