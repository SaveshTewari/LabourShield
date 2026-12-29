"""ICA-F02 targeted corrective verification tests (NEW-DEF-01 & NEW-DEF-02).

Covers:
- NEW-DEF-01: Blank/unset dismissal_ground on POST /app/dismissal and
  /guided/journey/dismissed is treated as "unknown" (emits dismissal:ground_scope
  with status="unknown", adds "dismissal_ground" to missing, blocks
  no_issue_in_scope), while preserving legacy omitted-key pure-rule contract,
  na (FIND-01), unknown, misconduct, non-misconduct routing, exceptional
  circumstances, and contradictory-answer rejection.
- NEW-DEF-02: _referer_ok() catches ValueError on malformed IPv6 URLs and
  returns False, so all grievance_origin_ok HTTP routes return 400 (not 500).
"""
from __future__ import annotations

import base64
import json
import re

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.rules import dismissal
from app.ui import wflow, workspace as ws

ALL_YES_RULE = {k: True for k, _ in dismissal._CHECKS}
ALL_YES_PRO = {k: "yes" for k, _ in dismissal._CHECKS}
ALL_YES_GUIDED_STEP1 = {"notified": "yes", "opportunity": "yes", "representation": "yes"}
ALL_YES_GUIDED_STEP2 = {
    "language": "yes",
    "investigation": "yes",
    "independent_dm": "yes",
    "sanction_consideration": "yes",
    "exceptional_circumstances": "no",
}
ALL_YES_GUIDED_STEP3 = {
    "referral_type": "dismissal",
    "trigger_disputed": "no",
    "service_date": "2026-06-02",
}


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


def _extract_state(html):
    m = re.search(r'name="state" value="([^"]+)"', html)
    assert m, "hidden state field missing"
    return m.group(1)


def _extract_step(html):
    m = re.search(r'name="step" value="([^"]+)"', html)
    assert m, "hidden step field missing"
    return m.group(1)


def _parse_pro_findings(html):
    out = {}
    for badge, rid, expl in re.findall(
        r'<span class="badge [^"]+">([^<]+)</span><br><code class="hint">([^<]+)</code></td><td>([^<]*)',
        html,
    ):
        out[rid] = (badge, expl)
    return out


def _parse_guided_findings(html):
    out = {}
    for status, rule_id, body in re.findall(
        r"<details open><summary><strong>([^<]+)</strong> — ([^<]+)</summary>(.*?)</details>",
        html,
        flags=re.S,
    ):
        out[rule_id.strip()] = (status.strip(), re.sub(r"<[^>]+>", " ", body))
    return out


def _walk_dismissed(client, step0_payload, perspective="employer"):
    r = client.get(f"/guided/journey/dismissed?perspective={perspective}")
    assert r.status_code == 200
    payloads = [step0_payload, ALL_YES_GUIDED_STEP1, ALL_YES_GUIDED_STEP2, ALL_YES_GUIDED_STEP3]
    for idx, payload in enumerate(payloads):
        r = client.post(
            f"/guided/journey/dismissed?perspective={perspective}",
            data={"state": _extract_state(r.text), "step": str(idx), "action": "next", **payload},
        )
        assert r.status_code == 200, f"step {idx} returned {r.status_code}: {r.text[:400]}"
    review_html = r.text
    r_assess = client.post(
        f"/guided/journey/dismissed?perspective={perspective}",
        data={"state": _extract_state(review_html), "step": _extract_step(review_html), "action": "assess"},
    )
    assert r_assess.status_code == 200
    return review_html, r_assess.text


# ---------------------------------------------------------------------------
# NEW-DEF-01: Blank/unset dismissal_ground UI false-clear prevention
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("ground_payload", [
    {"dismissal_ground": ""},
    {"dismissal_ground": "   "},
    {},
])
def test_pro_dismissal_blank_or_omitted_ground_blocks_clearance(client, ground_payload):
    r = client.post("/app/dismissal", data={**ground_payload, **ALL_YES_PRO})
    assert r.status_code == 200
    pf = _parse_pro_findings(r.text)
    assert "dismissal:ground_scope" in pf
    assert pf["dismissal:ground_scope"][0] == "Unknown — information missing"
    assert "unknown or unestablished" in pf["dismissal:ground_scope"][1].lower()
    assert pf["dismissal:procedure_overall"][0] == "Unknown — information missing"
    assert pf["dismissal:procedure_overall"][0] != "No issue identified in scope checked"
    assert "dismissal_ground" in r.text


def test_pro_dismissal_preserves_explicit_grounds_and_exceptional_circumstances(client):
    # na (FIND-01)
    r_na = client.post("/app/dismissal", data={"dismissal_ground": "na", **ALL_YES_PRO})
    pf_na = _parse_pro_findings(r_na.text)
    assert pf_na["dismissal:ground_scope"][0] == "Unknown — information missing"
    assert "not applicable" in pf_na["dismissal:ground_scope"][1].lower()
    assert pf_na["dismissal:procedure_overall"][0] == "Unknown — information missing"

    # unknown
    r_unk = client.post("/app/dismissal", data={"dismissal_ground": "unknown", **ALL_YES_PRO})
    pf_unk = _parse_pro_findings(r_unk.text)
    assert pf_unk["dismissal:ground_scope"][0] == "Unknown — information missing"
    assert pf_unk["dismissal:procedure_overall"][0] == "Unknown — information missing"

    # misconduct
    r_mc = client.post("/app/dismissal", data={"dismissal_ground": "misconduct", **ALL_YES_PRO})
    pf_mc = _parse_pro_findings(r_mc.text)
    assert pf_mc["dismissal:ground_scope"][0] == "No issue identified in scope checked"
    assert pf_mc["dismissal:procedure_overall"][0] == "No issue identified in scope checked"

    # non-misconduct routing
    for g in ("incapacity", "operational_requirements", "other_or_disputed"):
        r_nm = client.post("/app/dismissal", data={"dismissal_ground": g, **ALL_YES_PRO})
        pf_nm = _parse_pro_findings(r_nm.text)
        assert pf_nm["dismissal:ground_scope"][0] == "Professional review required"
        assert pf_nm["dismissal:procedure_overall"][0] == "Professional review required"
        assert "dismissal:notified_of_allegations" not in pf_nm

    # exceptional circumstances with blank ground still blocks clearance and flags manual_review
    r_exc = client.post(
        "/app/dismissal",
        data={"dismissal_ground": "", **ALL_YES_PRO, "exceptional_circumstances": "yes"},
    )
    pf_exc = _parse_pro_findings(r_exc.text)
    assert pf_exc["dismissal:ground_scope"][0] == "Unknown — information missing"
    assert pf_exc["dismissal:exceptional_circumstances"][0] == "Professional review required"
    assert pf_exc["dismissal:procedure_overall"][0] == "Unknown — information missing"


@pytest.mark.parametrize("step0", [
    {"dismissal_ground": "", "dismissal_date": "2026-06-01"},
    {"dismissal_ground": "   ", "dismissal_date": "2026-06-01"},
    {"dismissal_date": "2026-06-01"},
])
def test_guided_dismissed_blank_ground_blocks_clearance_and_persists_unknown(client, step0):
    review_html, result_html = _walk_dismissed(client, step0)
    review_state = json.loads(base64.urlsafe_b64decode(_extract_state(review_html).encode()).decode())
    assert review_state["answers"]["dismissal_ground"] == "unknown"

    gf = _parse_guided_findings(result_html)
    assert "dismissal:ground_scope" in gf
    assert gf["dismissal:ground_scope"][0] == "unknown"
    assert "dismissal_ground" in gf["dismissal:ground_scope"][1]
    assert gf["dismissal:procedure_overall"][0] == "unknown"
    assert gf["dismissal:procedure_overall"][0] != "no_issue_in_scope"
    assert "dismissal_ground" in gf["dismissal:procedure_overall"][1]

    r_save = client.post(
        "/guided/journey/dismissed/save",
        data={"state": _extract_state(result_html), "save_mode": "demo"},
        follow_redirects=False,
    )
    assert r_save.status_code == 303
    cid = r_save.headers["location"].split("/app/cases/")[1].split("?")[0]
    stored = ws.get_case("demo", cid)
    assert stored["facts"]["dismissal_ground"] == "unknown"
    persisted = _by_id(ws.load_latest_findings("demo", cid))
    assert persisted["dismissal:ground_scope"]["status"] == "unknown"
    assert persisted["dismissal:procedure_overall"]["status"] == "unknown"
    assert "dismissal_ground" in persisted["dismissal:procedure_overall"]["missing"]


def test_guided_dismissed_direct_state_blank_or_omitted_ground_blocks_clearance(client):
    base_answers = {
        "notified": "yes",
        "opportunity": "yes",
        "representation": "yes",
        "language": "yes",
        "investigation": "yes",
        "independent_dm": "yes",
        "sanction_consideration": "yes",
        "exceptional_circumstances": "no",
    }
    for extra in ({"dismissal_ground": ""}, {}):
        answers = {**base_answers, **extra}
        out = _by_id(wflow._run_engine("dismissed", answers))
        assert out["dismissal:ground_scope"]["status"] == "unknown"
        assert "dismissal_ground" in out["dismissal:ground_scope"]["missing"]
        assert out["dismissal:procedure_overall"]["status"] == "unknown"
        assert "dismissal_ground" in out["dismissal:procedure_overall"]["missing"]

        encoded = base64.urlsafe_b64encode(json.dumps({"answers": answers}).encode()).decode()
        r_save = client.post(
            "/guided/journey/dismissed/save",
            data={"state": encoded, "save_mode": "demo"},
            follow_redirects=False,
        )
        assert r_save.status_code == 303
        cid = r_save.headers["location"].split("/app/cases/")[1].split("?")[0]
        assert ws.get_case("demo", cid)["facts"]["dismissal_ground"] == "unknown"
        persisted = _by_id(ws.load_latest_findings("demo", cid))
        assert persisted["dismissal:ground_scope"]["status"] == "unknown"
        assert persisted["dismissal:procedure_overall"]["status"] == "unknown"


def test_guided_dismissed_preserves_explicit_grounds_and_contradiction_rejection(client):
    # na (FIND-01)
    _, res_na = _walk_dismissed(client, {"dismissal_ground__na": "yes", "dismissal_date": "2026-06-01"})
    gf_na = _parse_guided_findings(res_na)
    assert gf_na["dismissal:ground_scope"][0] == "unknown"
    assert "not applicable" in gf_na["dismissal:ground_scope"][1].lower()
    assert gf_na["dismissal:procedure_overall"][0] == "unknown"

    # unknown
    _, res_unk = _walk_dismissed(client, {"dismissal_ground__unknown": "yes", "dismissal_date": "2026-06-01"})
    gf_unk = _parse_guided_findings(res_unk)
    assert gf_unk["dismissal:ground_scope"][0] == "unknown"
    assert gf_unk["dismissal:procedure_overall"][0] == "unknown"

    # misconduct
    _, res_mc = _walk_dismissed(client, {"dismissal_ground": "misconduct", "dismissal_date": "2026-06-01"})
    gf_mc = _parse_guided_findings(res_mc)
    assert gf_mc["dismissal:ground_scope"][0] == "no_issue_in_scope"
    assert gf_mc["dismissal:procedure_overall"][0] == "no_issue_in_scope"

    # non-misconduct routing
    for g in ("incapacity", "operational_requirements", "other_or_disputed"):
        _, res_nm = _walk_dismissed(client, {"dismissal_ground": g, "dismissal_date": "2026-06-01"})
        gf_nm = _parse_guided_findings(res_nm)
        assert gf_nm["dismissal:ground_scope"][0] == "manual_review"
        assert gf_nm["dismissal:procedure_overall"][0] == "manual_review"
        assert "dismissal:notified_of_allegations" not in gf_nm

    # contradictory value + __unknown checkbox still rejected with 400
    r0 = client.get("/guided/journey/dismissed")
    bad = client.post(
        "/guided/journey/dismissed",
        data={
            "state": _extract_state(r0.text),
            "step": "0",
            "action": "next",
            "dismissal_ground": "misconduct",
            "dismissal_ground__unknown": "yes",
        },
    )
    assert bad.status_code == 400


def test_pure_rule_omitted_key_legacy_contract_preserved():
    out = _by_id(dismissal.assess_procedure(ALL_YES_RULE))
    assert "dismissal:ground_scope" not in out
    assert out["dismissal:procedure_overall"]["status"] == "no_issue_in_scope"
    assert out["dismissal:procedure_overall"]["missing"] == []


# ---------------------------------------------------------------------------
# NEW-DEF-02: Malformed IPv6 Referer fails closed cleanly (False / HTTP 400)
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("bad_referer", [
    "http://[::1/p",
    "http://[bad]/p",
    "https://[2001:db8::1/path",
    "http://[::1]:badport/p",
])
def test_referer_ok_malformed_ipv6_returns_false(bad_referer):
    assert ws._referer_ok(bad_referer, "http://testserver") is False


def test_referer_ok_valid_and_rejected_cases():
    assert ws._referer_ok("http://testserver/app/grievances", "http://testserver") is True
    assert ws._referer_ok("http://evil.example/app/grievances", "http://testserver") is False
    assert ws._referer_ok("http://user:pass@testserver/app/grievances", "http://testserver") is False
    assert ws._referer_ok("not-a-url", "http://testserver") is False


@pytest.mark.parametrize("bad_referer", ["http://[::1/p", "http://[bad]/p"])
def test_grievance_origin_routes_return_400_not_500_for_malformed_ipv6_referer(client, bad_referer):
    # POST /app/grievances (no Origin)
    r1 = client.post(
        "/app/grievances?demo=1",
        data={"category": "general", "complainant_ref": "EMP-1"},
        headers={"Referer": bad_referer},
    )
    assert r1.status_code == 400

    # POST /app/cases (kind=grievance)
    r2 = client.post(
        "/app/cases?demo=1",
        data={"title": "Synthetic grievance", "kind": "grievance", "category": "general"},
        headers={"Referer": bad_referer},
    )
    assert r2.status_code == 400

    # POST /app/cases/{cid}/correct (kind=grievance)
    cid = ws.create_case("demo", "Synthetic grievance", "grievance", {"category": "general"})
    r3 = client.post(
        f"/app/cases/{cid}/correct?demo=1",
        data={"case_revision": f"{cid}:1", "description": "Updated note"},
        headers={"Referer": bad_referer},
    )
    assert r3.status_code == 400

    # Guided grievance routes: without Origin AND with opaque Origin: null + Sec-Fetch-Site: same-origin
    for jid in ("harassment", "grievance_raise"):
        r0 = client.get(f"/guided/journey/{jid}")
        assert r0.status_code == 200
        state = _extract_state(r0.text)
        for headers in (
            {"Referer": bad_referer},
            {"Origin": "null", "Sec-Fetch-Site": "same-origin", "Referer": bad_referer},
        ):
            r_step = client.post(
                f"/guided/journey/{jid}",
                data={"state": state, "step": "0", "action": "next"},
                headers=headers,
            )
            assert r_step.status_code == 400
            r_save = client.post(
                f"/guided/journey/{jid}/save",
                data={"state": state, "save_mode": "demo"},
                headers=headers,
            )
            assert r_save.status_code == 400
