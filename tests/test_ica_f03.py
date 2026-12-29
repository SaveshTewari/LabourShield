"""ICA-F03 targeted corrective verification tests (NEW-DEF-03).

Covers residual blank/whitespace/omitted dismissal_ground normalization gaps:
- POST /app/cases (kind="misconduct") with "", "   ", or omitted dismissal_ground
  persists "unknown" and reassessment emits dismissal:ground_scope (unknown)
  with "dismissal_ground" in missing, never no_issue_in_scope.
- POST /app/cases/{cid}/correct (kind="misconduct") starting from misconduct,
  unknown, and incapacity (manual_review) cases with "" or "   " persists
  "unknown" (never "") and reassessment emits dismissal:ground_scope (unknown),
  never flipping to no_issue_in_scope.
- Legacy/stored facts with blank/whitespace/None dismissal_ground passed through
  case_facts.procedure() (and saved-case /assess) normalize to "unknown" and
  block no_issue_in_scope.
- Preservation of misconduct, incapacity, operational_requirements,
  other_or_disputed, na (FIND-01), and omitted-key legacy pure-rule contract.
"""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.rules import dismissal
from app.ui import case_facts, workspace as ws

ALL_YES_RULE = {k: True for k, _ in dismissal._CHECKS}
ALL_YES_FORM = {k: "yes" for k, _ in dismissal._CHECKS}


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("LS_DB", str(tmp_path / "personal.db"))
    monkeypatch.setenv("LS_DEMO_DB", str(tmp_path / "demo.db"))
    monkeypatch.setenv("LS_DATA", str(tmp_path))
    monkeypatch.setattr(ws, "DEMO_CASES", [])
    with TestClient(app, raise_server_exceptions=False) as tc:
        yield tc
    for mode in ("demo", "real"):
        path = ws._paths(mode)
        if path in ws._stores:
            ws._stores.pop(path).close()
        if path in ws._vaults:
            ws._vaults.pop(path).close()


def _by_id(findings):
    return {f["rule_id"]: f for f in findings}


def _create_via_post(client, extra):
    r = client.post(
        "/app/cases?demo=1",
        data={
            "title": "Synthetic misconduct case",
            "kind": "misconduct",
            **ALL_YES_FORM,
            **extra,
        },
        follow_redirects=False,
    )
    assert r.status_code == 303, f"POST /app/cases returned {r.status_code}: {r.text[:400]}"
    return r.headers["location"].split("/app/cases/")[1].split("?")[0]


def _assess_via_post(client, cid):
    r = client.post(f"/app/cases/{cid}/assess?demo=1", follow_redirects=False)
    assert r.status_code == 303, f"POST /assess returned {r.status_code}: {r.text[:400]}"
    return _by_id(ws.load_latest_findings("demo", cid))


# ---------------------------------------------------------------------------
# 1. POST /app/cases (kind="misconduct") blank / whitespace / omitted ground
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("ground_payload", [
    {"dismissal_ground": ""},
    {"dismissal_ground": "   "},
    {"dismissal_ground": "\t\n"},
    {},
])
def test_create_misconduct_case_blank_or_omitted_ground_blocks_clearance(client, ground_payload):
    cid = _create_via_post(client, ground_payload)
    stored = ws.get_case("demo", cid)
    assert stored["facts"]["dismissal_ground"] == "unknown"

    findings = _assess_via_post(client, cid)
    assert "dismissal:ground_scope" in findings
    gs = findings["dismissal:ground_scope"]
    assert gs["status"] == "unknown"
    assert gs["inputs"]["dismissal_ground"] == "unknown"
    assert "dismissal_ground" in gs["missing"]

    ov = findings["dismissal:procedure_overall"]
    assert ov["status"] == "unknown"
    assert ov["status"] != "no_issue_in_scope"
    assert "dismissal_ground" in ov["missing"]


def test_create_misconduct_case_invalid_ground_rejected(client):
    r = client.post(
        "/app/cases?demo=1",
        data={
            "title": "Invalid ground",
            "kind": "misconduct",
            "dismissal_ground": "summary_guilt",
            **ALL_YES_FORM,
        },
        follow_redirects=False,
    )
    assert r.status_code == 400


# ---------------------------------------------------------------------------
# 2. POST /app/cases/{cid}/correct (kind="misconduct") blank / whitespace ground
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("initial_ground,expected_before", [
    ("misconduct", "no_issue_in_scope"),
    ("unknown", "unknown"),
    ("incapacity", "manual_review"),
])
@pytest.mark.parametrize("submitted_ground", ["", "   ", "\t "])
def test_correct_misconduct_case_blank_or_ws_ground_persists_unknown(
    client, initial_ground, expected_before, submitted_ground
):
    cid = _create_via_post(client, {"dismissal_ground": initial_ground})
    before = _assess_via_post(client, cid)
    assert before["dismissal:procedure_overall"]["status"] == expected_before

    # Confirm the rendered correction form still exposes the blank "I don't know" option.
    page = client.get(f"/app/cases/{cid}?demo=1")
    assert page.status_code == 200
    assert '<option value="">I don’t know</option>' in page.text

    payload = ws.get_case("demo", cid)
    rev = f"{cid}:{payload.get('version', 1)}"
    r_corr = client.post(
        f"/app/cases/{cid}/correct?demo=1",
        data={"case_revision": rev, "dismissal_ground": submitted_ground},
        follow_redirects=False,
    )
    # Submitting "" / whitespace onto an already-"unknown" case is a no-op 200;
    # changing from misconduct or incapacity saves a new version (303).
    if initial_ground == "unknown":
        assert r_corr.status_code == 200
    else:
        assert r_corr.status_code == 303
        corrected = ws.get_case("demo", cid)
        assert corrected["corrections"][-1]["changes"]["dismissal_ground"] == "unknown"

    stored = ws.get_case("demo", cid)
    assert stored["facts"]["dismissal_ground"] == "unknown"

    after = _assess_via_post(client, cid)
    assert "dismissal:ground_scope" in after
    assert after["dismissal:ground_scope"]["status"] == "unknown"
    assert after["dismissal:ground_scope"]["inputs"]["dismissal_ground"] == "unknown"
    assert "dismissal_ground" in after["dismissal:ground_scope"]["missing"]
    assert after["dismissal:procedure_overall"]["status"] == "unknown"
    assert after["dismissal:procedure_overall"]["status"] != "no_issue_in_scope"
    assert "dismissal_ground" in after["dismissal:procedure_overall"]["missing"]


def test_correct_legacy_blank_ground_repairs_to_unknown(client):
    cid = ws.create_case(
        "demo",
        "Legacy blank ground case",
        "misconduct",
        {"dismissal_ground": "", **ALL_YES_FORM},
    )
    # Even before correction, assessing legacy stored "" must block clearance.
    initial = _assess_via_post(client, cid)
    assert initial["dismissal:ground_scope"]["status"] == "unknown"
    assert initial["dismissal:procedure_overall"]["status"] == "unknown"
    assert "dismissal_ground" in initial["dismissal:procedure_overall"]["missing"]

    # Correcting with blank "" upgrades stored fact from "" to "unknown".
    r_corr = client.post(
        f"/app/cases/{cid}/correct?demo=1",
        data={"case_revision": f"{cid}:1", "dismissal_ground": ""},
        follow_redirects=False,
    )
    assert r_corr.status_code == 303
    assert ws.get_case("demo", cid)["facts"]["dismissal_ground"] == "unknown"


# ---------------------------------------------------------------------------
# 3. case_facts.procedure() legacy blank/whitespace/None dismissal_ground
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("blank_val", ["", "   ", "\t\n", None])
def test_case_facts_procedure_normalizes_present_blank_ground(blank_val):
    facts = {"dismissal_ground": blank_val, **ALL_YES_FORM}
    out = _by_id(case_facts.procedure(facts))
    assert "dismissal:ground_scope" in out
    assert out["dismissal:ground_scope"]["status"] == "unknown"
    assert out["dismissal:ground_scope"]["inputs"]["dismissal_ground"] == "unknown"
    assert "dismissal_ground" in out["dismissal:ground_scope"]["missing"]
    assert out["dismissal:procedure_overall"]["status"] == "unknown"
    assert out["dismissal:procedure_overall"]["status"] != "no_issue_in_scope"
    assert "dismissal_ground" in out["dismissal:procedure_overall"]["missing"]


# ---------------------------------------------------------------------------
# 4. Preservation of explicit grounds, FIND-01 (na), and omitted-key contract
# ---------------------------------------------------------------------------

def test_preservation_explicit_grounds_and_omitted_key_contracts(client):
    # Omitted-key pure-rule contract preserved on dismissal.assess_procedure and case_facts.procedure
    pure = _by_id(dismissal.assess_procedure(ALL_YES_RULE))
    assert "dismissal:ground_scope" not in pure
    assert pure["dismissal:procedure_overall"]["status"] == "no_issue_in_scope"
    assert pure["dismissal:procedure_overall"]["missing"] == []

    cf_omitted = _by_id(case_facts.procedure(ALL_YES_FORM))
    assert "dismissal:ground_scope" not in cf_omitted
    assert cf_omitted["dismissal:procedure_overall"]["status"] == "no_issue_in_scope"
    assert cf_omitted["dismissal:procedure_overall"]["missing"] == []

    # misconduct
    cid_mc = _create_via_post(client, {"dismissal_ground": "misconduct"})
    out_mc = _assess_via_post(client, cid_mc)
    assert out_mc["dismissal:ground_scope"]["status"] == "no_issue_in_scope"
    assert out_mc["dismissal:procedure_overall"]["status"] == "no_issue_in_scope"

    # na (FIND-01)
    cid_na = _create_via_post(client, {"dismissal_ground": "na"})
    assert ws.get_case("demo", cid_na)["facts"]["dismissal_ground"] == "na"
    out_na = _assess_via_post(client, cid_na)
    assert out_na["dismissal:ground_scope"]["status"] == "unknown"
    assert "not applicable" in out_na["dismissal:ground_scope"]["explanation_plain"].lower()
    assert out_na["dismissal:procedure_overall"]["status"] == "unknown"
    assert "dismissal_ground" in out_na["dismissal:procedure_overall"]["missing"]

    # non-misconduct routing
    for g in ("incapacity", "operational_requirements", "other_or_disputed"):
        cid_nm = _create_via_post(client, {"dismissal_ground": g})
        out_nm = _assess_via_post(client, cid_nm)
        assert out_nm["dismissal:ground_scope"]["status"] == "manual_review"
        assert out_nm["dismissal:ground_scope"]["inputs"]["dismissal_ground"] == g
        assert out_nm["dismissal:procedure_overall"]["status"] == "manual_review"
        assert "dismissal:notified_of_allegations" not in out_nm
