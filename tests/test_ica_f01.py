"""ICA-F01 corrective verification tests (FIND-01 through FIND-05).

Covers:
- FIND-01: dismissal_ground="na" (and unknown/missing/invalid/misconduct/non-misconduct)
  across pure rules, /app/dismissal, /guided/journey/dismissed (review, change, save,
  reload, case correction), plus INT-F01 preservation.
- FIND-02: grievance_origin_ok co-present Referer consistency when Origin is "null"
  and Sec-Fetch-Site is "same-origin", preserving legitimate browser policy and
  fail-closed rejection of non-guided/cross-site/duplicate/malformed headers.
- FIND-03: narrow sick-leave policy administrative-noun refinement while preserving
  all clinical, ID, forbidden-field, mixed-narrative, locked-vault, urgent-safety,
  and non-persistence/non-reflection guarantees.
- FIND-04: documentation consistency with signed Gazettes, SD1 support, and
  grievance_origin_ok routes (retaining all genuine limitations).
- FIND-05: source registry metadata consistency and practitioner_validated=false.
"""
from __future__ import annotations

import json
import re
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.modules.grievances import grievances as grv
from app.rules import dismissal
from app.ui import workspace as ws


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("LS_DB", str(tmp_path / "personal.db"))
    monkeypatch.setenv("LS_DEMO_DB", str(tmp_path / "demo.db"))
    monkeypatch.setenv("LS_DATA", str(tmp_path))
    return TestClient(app)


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


def _parse_guided_findings(html):
    out = {}
    for status, rule_id, body in re.findall(
        r"<details open><summary><strong>([^<]+)</strong> — ([^<]+)</summary>(.*?)</details>",
        html,
        flags=re.S,
    ):
        out[rule_id.strip()] = (status.strip(), re.sub(r"<[^>]+>", " ", body))
    return out


def _parse_pro_findings(html):
    out = {}
    for badge, rid, expl in re.findall(
        r'<span class="badge [^"]+">([^<]+)</span><br><code class="hint">([^<]+)</code></td><td>([^<]*)',
        html,
    ):
        out[rid] = (badge, expl)
    return out


ALL_YES_RULE = {k: True for k, _ in dismissal._CHECKS}
ALL_YES_PRO = {k: "yes" for k, _ in dismissal._CHECKS}


def _walk_dismissed_guided(client, step_payloads, perspective="employer"):
    r = client.get(f"/guided/journey/dismissed?perspective={perspective}")
    assert r.status_code == 200
    for idx, payload in enumerate(step_payloads):
        data = {
            "state": _extract_state(r.text),
            "step": str(idx),
            "action": "next",
            **payload,
        }
        r = client.post(f"/guided/journey/dismissed?perspective={perspective}", data=data)
        assert r.status_code == 200, f"step {idx} returned {r.status_code}: {r.text[:400]}"
    review_html = r.text
    r_assess = client.post(
        f"/guided/journey/dismissed?perspective={perspective}",
        data={"state": _extract_state(review_html), "step": _extract_step(review_html), "action": "assess"},
    )
    assert r_assess.status_code == 200
    return review_html, r_assess.text


# ---------------------------------------------------------------------------
# FIND-01: dismissal_ground="na" and scope-safety verification
# ---------------------------------------------------------------------------

def test_find01_pure_rule_ground_na_blocks_clearance():
    out = _by_id(dismissal.assess_procedure({"dismissal_ground": "na", **ALL_YES_RULE}))
    assert "dismissal:ground_scope" in out
    gs = out["dismissal:ground_scope"]
    assert gs["status"] == "unknown"
    assert gs["inputs"]["dismissal_ground"] == "na"
    assert "dismissal_ground" in gs["missing"]
    assert "not applicable" in gs["explanation_plain"].lower()
    assert "cannot be treated as an established misconduct" in gs["explanation_plain"].lower()
    ov = out["dismissal:procedure_overall"]
    assert ov["status"] == "unknown"
    assert ov["status"] != "no_issue_in_scope"
    assert "dismissal_ground" in ov["missing"]
    assert ov["inputs"]["dismissal_ground"] == "na"
    assert "not a finding of guilt" in ov["explanation_plain"].lower()
    assert "not a sanction recommendation" in ov["explanation_plain"].lower()


def test_find01_pure_rule_ground_na_with_item_concern_keeps_item_concern():
    facts = {"dismissal_ground": "na", **ALL_YES_RULE, "notified_of_allegations": False}
    out = _by_id(dismissal.assess_procedure(facts))
    assert out["dismissal:ground_scope"]["status"] == "unknown"
    assert out["dismissal:notified_of_allegations"]["status"] == "potential_concern"
    assert out["dismissal:procedure_overall"]["status"] == "unknown"


def test_find01_pure_rule_ground_variants_and_invalid():
    # unknown
    unk = _by_id(dismissal.assess_procedure({"dismissal_ground": "unknown", **ALL_YES_RULE}))
    assert unk["dismissal:ground_scope"]["status"] == "unknown"
    assert unk["dismissal:procedure_overall"]["status"] == "unknown"
    assert "dismissal_ground" in unk["dismissal:procedure_overall"]["missing"]
    # omitted key preserves legacy pure-rule misconduct checklist behaviour
    omitted = _by_id(dismissal.assess_procedure(ALL_YES_RULE))
    assert omitted["dismissal:procedure_overall"]["status"] == "no_issue_in_scope"
    # misconduct
    mc = _by_id(dismissal.assess_procedure({"dismissal_ground": "misconduct", **ALL_YES_RULE}))
    assert mc["dismissal:ground_scope"]["status"] == "no_issue_in_scope"
    assert mc["dismissal:procedure_overall"]["status"] == "no_issue_in_scope"
    # non-misconduct routing preserved
    for g in ("incapacity", "operational_requirements", "other_or_disputed"):
        nm = _by_id(dismissal.assess_procedure({"dismissal_ground": g, **ALL_YES_RULE}))
        assert nm["dismissal:ground_scope"]["status"] == "manual_review"
        assert nm["dismissal:procedure_overall"]["status"] == "manual_review"
        assert "dismissal:notified_of_allegations" not in nm
    # invalid ground rejected
    for bad in ("summary_guilt", "not_applicable", "automatic"):
        with pytest.raises(ValueError, match="valid dismissal ground"):
            dismissal.assess_procedure({"dismissal_ground": bad, **ALL_YES_RULE})


def test_find01_guided_ground_na_review_save_reload_and_correction(client):
    review_html, result_html = _walk_dismissed_guided(client, [
        {"dismissal_ground__na": "yes", "dismissal_date": "2026-06-01"},
        {"notified": "yes", "opportunity": "yes", "representation": "yes"},
        {"language": "yes", "investigation": "yes", "independent_dm": "yes",
         "sanction_consideration": "yes", "exceptional_circumstances": "no"},
        {"referral_type": "dismissal", "trigger_disputed": "no", "service_date": "2026-06-02"},
    ])
    gf = _parse_guided_findings(result_html)
    assert "dismissal:ground_scope" in gf
    assert gf["dismissal:ground_scope"][0] == "unknown"
    assert "not applicable" in gf["dismissal:ground_scope"][1].lower()
    assert gf["dismissal:procedure_overall"][0] == "unknown"
    assert gf["dismissal:procedure_overall"][0] != "no_issue_in_scope"

    # Save & reload fidelity
    r_save = client.post(
        "/guided/journey/dismissed/save",
        data={"state": _extract_state(result_html), "save_mode": "demo"},
        follow_redirects=False,
    )
    assert r_save.status_code == 303
    case_url = r_save.headers["location"]
    cid = case_url.split("/app/cases/")[1].split("?")[0]
    stored = ws.get_case("demo", cid)
    assert stored["facts"]["dismissal_ground"] == "na"
    persisted = _by_id(ws.load_latest_findings("demo", cid))
    assert persisted["dismissal:ground_scope"]["status"] == "unknown"
    assert persisted["dismissal:procedure_overall"]["status"] == "unknown"
    assert "dismissal_ground" in persisted["dismissal:procedure_overall"]["missing"]

    page = client.get(case_url)
    assert page.status_code == 200
    assert "dismissal:ground_scope" in page.text
    assert "Unknown — information missing" in page.text

    # Correct dismissal_ground from na -> incapacity -> routes outside misconduct scope
    rev = re.search(r'name="case_revision" value="([^"]+)"', page.text).group(1)
    r_corr = client.post(
        f"/app/cases/{cid}/correct?demo=1",
        data={"case_revision": rev, "dismissal_ground": "incapacity"},
    )
    assert r_corr.status_code == 200
    client.post(f"/app/cases/{cid}/assess?demo=1")
    updated = _by_id(ws.load_latest_findings("demo", cid))
    assert updated["dismissal:ground_scope"]["status"] == "manual_review"
    assert "dismissal:notified_of_allegations" not in updated

    # Guided review-stage Change on step 0 from na -> misconduct restores misconduct scope
    r_change = client.post(
        "/guided/journey/dismissed",
        data={"state": _extract_state(review_html), "step": _extract_step(review_html), "action": "change:0"},
    )
    assert r_change.status_code == 200
    r_fixed = client.post(
        "/guided/journey/dismissed",
        data={"state": _extract_state(r_change.text), "step": "0", "action": "next",
              "dismissal_ground": "misconduct", "dismissal_date": "2026-06-01"},
    )
    assert r_fixed.status_code == 200
    # Re-advance through steps 1-3 to review then assess
    cur = r_fixed
    for idx, payload in enumerate([
        {"notified": "yes", "opportunity": "yes", "representation": "yes"},
        {"language": "yes", "investigation": "yes", "independent_dm": "yes",
         "sanction_consideration": "yes", "exceptional_circumstances": "no"},
        {"referral_type": "dismissal", "trigger_disputed": "no", "service_date": "2026-06-02"},
    ], start=1):
        cur = client.post(
            "/guided/journey/dismissed",
            data={"state": _extract_state(cur.text), "step": str(idx), "action": "next", **payload},
        )
        assert cur.status_code == 200
    r_reassess = client.post(
        "/guided/journey/dismissed",
        data={"state": _extract_state(cur.text), "step": _extract_step(cur.text), "action": "assess"},
    )
    assert r_reassess.status_code == 200
    gf2 = _parse_guided_findings(r_reassess.text)
    assert gf2["dismissal:ground_scope"][0] == "no_issue_in_scope"
    assert gf2["dismissal:procedure_overall"][0] == "no_issue_in_scope"


def test_find01_pro_route_ground_na_and_exceptional_circumstances(client):
    r = client.post(
        "/app/dismissal",
        data={"dismissal_ground": "na", **ALL_YES_PRO, "exceptional_circumstances": "yes"},
    )
    assert r.status_code == 200
    assert "dismissal:ground_scope" in r.text
    assert "dismissal:exceptional_circumstances" in r.text
    assert "not applicable" in r.text.lower()
    assert "No issue identified in scope checked" not in r.text.split("dismissal:procedure_overall")[0][-120:]
    pf = _parse_pro_findings(r.text)
    assert pf.get("dismissal:ground_scope", (None,))[0] == "Unknown — information missing", f"pf={pf}"
    assert pf.get("dismissal:exceptional_circumstances", (None,))[0] == "Professional review required", f"pf={pf}"
    assert pf.get("dismissal:procedure_overall", (None,))[0] == "Unknown — information missing", f"pf={pf}"


def test_find01_preserves_dismissed_contradictory_and_ccma_override(client):
    # dismissed still rejects value + __na / __unknown
    d0 = client.get("/guided/journey/dismissed")
    bad = client.post(
        "/guided/journey/dismissed",
        data={"state": _extract_state(d0.text), "step": "0", "action": "next",
              "dismissal_ground": "misconduct", "dismissal_ground__na": "yes"},
    )
    assert bad.status_code == 400
    assert "Contradictory uncertainty answer" in bad.text

    # ccma_prep still overrides stale trigger_disputed=no with single __unknown checkbox
    c0 = client.get("/guided/journey/ccma_prep")
    c1 = client.post("/guided/journey/ccma_prep", data={
        "state": _extract_state(c0.text), "step": "0", "action": "next",
        "forum": "ccma", "referral_type": "dismissal",
    })
    c2 = client.post("/guided/journey/ccma_prep", data={
        "state": _extract_state(c1.text), "step": "1", "action": "next",
        "dismissal_date": "2026-11-16", "trigger_disputed": "no", "trigger_disputed__unknown": "yes",
    })
    assert c2.status_code == 200
    c3 = client.post("/guided/journey/ccma_prep", data={
        "state": _extract_state(c2.text), "step": "2", "action": "next",
        "service_date": "2026-11-17",
    })
    res = client.post("/guided/journey/ccma_prep", data={
        "state": _extract_state(c3.text), "step": _extract_step(c3.text), "action": "assess",
    })
    assert res.status_code == 200
    assert "2026-12-17" not in res.text
    assert "TENTATIVE" not in res.text


# ---------------------------------------------------------------------------
# FIND-02: opaque-Origin Referer consistency defense-in-depth
# ---------------------------------------------------------------------------

class _FakeHeaders:
    def __init__(self, pairs):
        self._pairs = [(k.lower(), v) for k, v in pairs]

    def getlist(self, key):
        key = key.lower()
        return [v for k, v in self._pairs if k == key]


def _fake_req(pairs, scheme="http"):
    return SimpleNamespace(headers=_FakeHeaders(pairs), url=SimpleNamespace(scheme=scheme))


@pytest.mark.parametrize("extra_headers,allow_opaque,expected", [
    # Co-present mismatched / malformed / userinfo Referer rejected on Origin: null + SFS: same-origin
    ([("referer", "http://evil.example/p")], True, False),
    ([("referer", "http://user:pass@testserver/guided/journey/harassment")], True, False),
    ([("referer", "https://testserver/guided/journey/harassment")], True, False),
    ([("referer", "not-a-url")], True, False),
    ([("referer", "")], True, False),
    # Duplicate Referer rejected
    ([("referer", "http://testserver/a"), ("referer", "http://testserver/b")], True, False),
    # Co-present matching same-origin Referer accepted strictly when allow_opaque=True & SFS=same-origin
    ([("referer", "http://testserver/guided/journey/harassment")], True, True),
    # Absent Referer (no-referrer browser policy) still accepted strictly on guided route
    ([], True, True),
    # Non-guided route rejects Origin: null even with matching Referer & SFS=same-origin
    ([("referer", "http://testserver/app/grievances")], False, False),
    ([], False, False),
])
def test_find02_opaque_origin_referer_consistency_unit(extra_headers, allow_opaque, expected):
    base = [("host", "testserver"), ("origin", "null"), ("sec-fetch-site", "same-origin")]
    assert ws.grievance_origin_ok(_fake_req(base + extra_headers), allow_opaque_same_origin=allow_opaque) is expected


def test_find02_guided_http_rejects_mismatched_referer_with_null_origin(client):
    start = client.get("/guided/journey/harassment")
    assert start.headers["referrer-policy"] == "no-referrer"
    assert "no-store" in start.headers["cache-control"]
    state = _extract_state(start.text)
    # Cross-origin co-present Referer rejected
    bad = client.post(
        "/guided/journey/harassment",
        data={"state": state, "step": "0", "action": "next", "immediate_safety": "yes"},
        headers={"origin": "null", "sec-fetch-site": "same-origin", "referer": "http://evil.example/p"},
    )
    assert bad.status_code == 400
    assert "Nothing was saved" in bad.text
    assert "10111" in bad.text
    # Empty Referer policy remains accepted
    ok = client.post(
        "/guided/journey/harassment",
        data={"state": state, "step": "0", "action": "next", "immediate_safety": "no"},
        headers={"origin": "null", "sec-fetch-site": "same-origin"},
    )
    assert ok.status_code == 200
    # Cross-site SFS still rejected
    cross = client.post(
        "/guided/journey/harassment",
        data={"state": state, "step": "0", "action": "next", "immediate_safety": "no"},
        headers={"origin": "null", "sec-fetch-site": "cross-site"},
    )
    assert cross.status_code == 400


# ---------------------------------------------------------------------------
# FIND-03: narrow sick-leave policy refinement & privacy preservation
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("narrative", [
    "Manager inconsistently applied the company sick leave policy.",
    "Concern about sick leave policies and unfair rostering.",
    "Sick leave procedure was applied differently across teams.",
    "Request to clarify sick leave administration and sick leave guidelines.",
    "Manager denied access to written sick leave rules during accommodation review.",
    "Sick leave entitlement process applied inconsistently to shift workers.",
])
def test_find03_benign_sick_leave_policy_accepted(narrative):
    grv.check_grievance_input({"category": "general", "description": narrative})


@pytest.mark.parametrize("narrative", [
    "Employee took five days sick leave FICT-ICAF01-SYNTH-9401.",
    "Submitted sick leave certificate FICT-ICAF01-SYNTH-9401.",
    "Manager inconsistently applied the sick leave policy after employee took sick leave FICT-ICAF01-SYNTH-9401.",
    "Manager applied the sick leave policy for depression FICT-ICAF01-SYNTH-9401.",
    "Sick leave policy query with diagnosis attached FICT-ICAF01-SYNTH-9401.",
    "Sick leave policy query — prescription 50mg FICT-ICAF01-SYNTH-9401.",
    "Sick leave policy dispute, ref 0000000000000 FICT-ICAF01-SYNTH-9401.",
    "Sick leave policy complaint and hospitalised as inpatient FICT-ICAF01-SYNTH-9401.",
    "Sick leave policy note: doctor's certificate attached FICT-ICAF01-SYNTH-9401.",
    "Sick leave balance is exhausted for FICT-ICAF01-SYNTH-9401.",
])
def test_find03_prohibited_and_mixed_narratives_still_rejected(narrative):
    with pytest.raises(grv.GrievancePrivacyError):
        grv.check_grievance_input({"category": "general", "description": narrative})


def test_find03_forbidden_field_key_still_rejected():
    with pytest.raises(grv.GrievancePrivacyError):
        grv.check_grievance_input({"sick_leave_policy": "reviewed"})


def test_find03_http_accepted_and_rejected_zero_persistence_zero_leak(client, tmp_path):
    # Accepted benign narrative works end-to-end
    ok = client.post(
        "/app/grievances?demo=1",
        data={
            "category": "unfair_treatment",
            "description": "Manager inconsistently applied the company sick leave policy across shifts.",
            "conflict_of_interest": "Shift lead",
            "immediate_safety": "no",
        },
    )
    assert ok.status_code == 200
    assert "GRV-CONFLICT-OF-INTEREST" in ok.text

    # Rejected mixed narrative with synthetic sentinel on locked personal vault
    sentinel = "FICT-ICAF01-SENTINEL-8824"
    before_cases = len(ws.list_cases("demo"))
    bad = client.post(
        "/app/grievances",
        data={
            "category": "harassment",
            "description": f"Sick leave policy dispute and diagnosis {sentinel}.",
            "immediate_safety": "yes",
        },
    )
    assert bad.status_code == 400
    assert sentinel not in bad.text
    assert "10111" in bad.text
    assert "Nothing was saved" in bad.text
    assert 'name="state"' not in bad.text
    assert len(ws.list_cases("demo")) == before_cases
    # Raw disk scan across disposable tmp_path
    for p in tmp_path.rglob("*"):
        if p.is_file():
            assert sentinel.encode() not in p.read_bytes(), f"sentinel leaked to {p}"


# ---------------------------------------------------------------------------
# FIND-04 & FIND-05: docs and source registry consistency
# ---------------------------------------------------------------------------

def test_find04_documentation_reconciled_and_limitations_preserved():
    known = Path("docs/KNOWN_LIMITATIONS.md").read_text(encoding="utf-8")
    sec = Path("docs/SECURITY_SUMMARY.md").read_text(encoding="utf-8")
    # Outdated claims removed
    assert "Gazette text** outstanding (announcement-verified only)" not in known
    assert "_origin_ok` is only\n  enforced on `POST /app/cases`" not in known
    assert "enforced on `POST /app/cases` only" not in sec
    # Verified Gazette & origin routes documented
    for text in (known, sec):
        assert "grievance_origin_ok" in text
        assert "Sec-Fetch-Site: same-origin" in text
        assert "Origin: null" in text
        assert "no app-wide" in text.lower() or "no application-wide" in text.lower()
    assert "GG 52232" in known and "R.5970" in known
    assert "GG 54544" in known and "7384" in known
    assert "R261,748.45" in known and "R269,600.90" in known
    assert "SD1 Contract Cleaning" in known
    assert "practitioner validation" in known.lower()
    assert "single-user local prototype" in known.lower()


def test_find05_registry_entries_consistent_and_unvalidated():
    reg = json.loads(Path("data/sources/registry.json").read_text(encoding="utf-8"))
    entries = reg["entries"]
    assert len(entries) == 13
    assert all(e["verification"]["practitioner_validated"] is False for e in entries)
    by_id = {e["source_id"]: e for e in entries if e.get("source_id")}
    assert by_id["GG52232-R5970"]["sha256"] == "629567659ae05858657649190115ab536a2bd561340f54bef4d74dfefefab2e1"
    assert by_id["GG52232-R5970"]["amount"] == "261748.45"
    assert by_id["GG52232-R5970"]["effective_from"] == "2025-04-01"
    assert by_id["GG54544-7384"]["sha256"] == "1b75eee97e920faf3f835741b19fc4f6e3bf4855a9616a9e9e5cbaa1088fd24e"
    assert by_id["GG54544-7384"]["amount"] == "269600.90"
    assert by_id["GG54544-7384"]["effective_from"] == "2026-05-01"
