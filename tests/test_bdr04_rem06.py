"""BDR-04 REM-06: Guided dismissal parity, sanction consideration, ground scope, and safeguards.

Covers original benchmark cases E08, E09, I07, I09, I24, E20, I19, I20, A23, X07,
X08, X20, X22 plus fresh adversarial cases (missing, unknown, NA, contradictory,
non-misconduct grounds, review-stage corrections, stale forms, save/reload,
referral-date preservation, and absence of automated guilt/sanction conclusions).
"""
from __future__ import annotations

import base64
import json
import re

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.rules import dismissal
from app.ui import case_facts, wflow, workspace as ws

ALL_YES = {
    "notified_of_allegations": "yes",
    "opportunity_to_respond": "yes",
    "representation_offered": "yes",
    "language_opportunity_recorded": "yes",
    "investigation_held": "yes",
    "decision_maker_independent": "yes",
    "sanction_consideration_recorded": "yes",
}
ALL_NO = {k: "no" for k in ALL_YES}

GUIDED_ALL_YES = {
    "perspective": "employer",
    "dismissal_ground": "misconduct",
    "notified": "yes",
    "opportunity": "yes",
    "representation": "yes",
    "language": "yes",
    "investigation": "yes",
    "independent_dm": "yes",
    "sanction_consideration": "yes",
}


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("LS_DB", str(tmp_path / "personal.db"))
    monkeypatch.setenv("LS_DEMO_DB", str(tmp_path / "demo.db"))
    with TestClient(app) as c:
        yield c
    for mode in ("real", "demo"):
        p = ws._paths(mode)
        if p in ws._stores:
            ws._stores.pop(p).close()
        if p in ws._vaults:
            ws._vaults.pop(p).close()


def _by_id(findings):
    return {f["rule_id"]: f for f in findings}


def _extract_state(html):
    m = re.search(r'name="state" value="([^"]+)"', html)
    assert m, "hidden state input missing"
    return m.group(1)


def _extract_step(html):
    m = re.search(r'name="step" value="(\d+)"', html)
    assert m, "hidden step input missing"
    return int(m.group(1))


def _parse_guided_findings(html):
    out = {}
    for st, rid, expl in re.findall(
        r'<details open><summary><strong>([^<]+)</strong> — ([^<]+)</summary>\s*<p>([^<]*)</p>',
        html,
    ):
        out[rid] = (st, expl)
    return out


def _parse_pro_findings(html):
    out = {}
    for badge, rid, expl in re.findall(
        r'<span class="badge [^"]+">([^<]+)</span><br><code class="hint">([^<]+)</code></td><td>([^<]*)',
        html,
    ):
        out[rid] = (badge, expl)
    return out


def _walk_guided(client, step_payloads, perspective="employer"):
    """Walk /guided/journey/dismissed through real rendered POST forms + review."""
    r = client.get(f"/guided/journey/dismissed?perspective={perspective}")
    assert r.status_code == 200
    assert "Scope limit" in r.text and "misconduct procedure only" in r.text.lower()
    html = r.text
    for payload in step_payloads:
        data = {
            "state": _extract_state(html),
            "step": str(_extract_step(html)),
            "action": "next",
            **payload,
        }
        r = client.post(f"/guided/journey/dismissed?perspective={perspective}", data=data)
        assert r.status_code == 200, r.text[:400]
        html = r.text
    assert "review your answers" in html.lower()
    review_html = html
    r = client.post(
        f"/guided/journey/dismissed?perspective={perspective}",
        data={"state": _extract_state(review_html), "step": str(_extract_step(review_html)), "action": "assess"},
    )
    assert r.status_code == 200
    return review_html, r.text


def _status_map_pro(html):
    return {k: v[0] for k, v in _parse_pro_findings(html).items()}


def _status_map_guided(html):
    return {k: v[0] for k, v in _parse_guided_findings(html).items()}


# --- Guided form exposes sanction_consideration, ground, exceptional, banner ---

def test_guided_dismissed_exposes_all_seven_questions_and_scope_banner(client):
    assert "sanction_consideration" in wflow.QUESTIONS
    assert "dismissal_ground" in wflow.QUESTIONS
    assert "exceptional_circumstances" in wflow.QUESTIONS
    flat = [q for step in wflow.JOURNEYS["dismissed"]["steps"] for q in step]
    for required in (
        "dismissal_ground", "notified", "opportunity", "representation",
        "language", "investigation", "independent_dm", "sanction_consideration",
        "exceptional_circumstances",
    ):
        assert required in flat
    r = client.get("/guided/journey/dismissed?perspective=employee")
    assert r.status_code == 200
    low = r.text.lower()
    assert "misconduct procedure only" in low
    assert "gazette 53294" in low
    assert "4 september 2025" in low
    assert "s189" in low and "s187" in low and "incapacity" in low and "probation" in low


def test_app_dismissal_exposes_scope_banner_and_ground_selector(client):
    r = client.get("/app/dismissal")
    assert r.status_code == 200
    low = r.text.lower()
    assert "misconduct procedure only" in low
    assert "name=\"dismissal_ground\"" in r.text
    assert "s189" in low and "s187" in low and "s191(5a)(a)" in low and "labour court" in low


# --- Original benchmark cases E08, E09, I07, I09, I24 parity ---

def test_e08_all_no_parity_between_standard_and_guided(client):
    pro = client.post("/app/dismissal", data={"dismissal_ground": "misconduct", **ALL_NO})
    assert pro.status_code == 200
    review_html, guided_html = _walk_guided(client, [
        {"dismissal_ground": "misconduct", "dismissal_date": "2026-05-22"},
        {"notified": "no", "opportunity": "no", "representation": "no"},
        {"language": "no", "investigation": "no", "independent_dm": "no",
         "sanction_consideration": "no", "exceptional_circumstances": "no"},
        {"referral_type": "dismissal", "trigger_disputed": "no", "service_date": "2026-05-22"},
    ], perspective="employee")
    gf = _parse_guided_findings(guided_html)
    pf = _parse_pro_findings(pro.text)
    assert gf["dismissal:sanction_consideration_recorded"][0] == "potential_concern"
    assert gf["dismissal:procedure_overall"][0] == "potential_concern"
    assert "7 recorded, 0 unknown" in gf["dismissal:procedure_overall"][1]
    assert pf["dismissal:sanction_consideration_recorded"][0] == "Possible concern — review"
    assert pf["dismissal:procedure_overall"][0] == "Possible concern — review"
    # Verify non-guilt / non-sanction safeguard.
    assert "not a finding of guilt" in gf["dismissal:procedure_overall"][1].lower()
    assert "not a sanction recommendation" in gf["dismissal:procedure_overall"][1].lower()
    assert "no" in review_html.lower()


def test_e09_all_yes_parity_7_of_7_not_substantive_fairness_claim(client):
    pro = client.post("/app/dismissal", data={"dismissal_ground": "misconduct", **ALL_YES})
    assert pro.status_code == 200
    _review, guided_html = _walk_guided(client, [
        {"dismissal_ground": "misconduct", "dismissal_date": "2026-05-21"},
        {"notified": "yes", "opportunity": "yes", "representation": "yes"},
        {"language": "yes", "investigation": "yes", "independent_dm": "yes",
         "sanction_consideration": "yes", "exceptional_circumstances": "no"},
        {"referral_type": "dismissal", "trigger_disputed": "no", "service_date": "2026-05-21"},
    ], perspective="employer")
    gf = _parse_guided_findings(guided_html)
    assert gf["dismissal:sanction_consideration_recorded"][0] == "no_issue_in_scope"
    assert gf["dismissal:procedure_overall"][0] == "no_issue_in_scope"
    assert "7 recorded, 0 unknown" in gf["dismissal:procedure_overall"][1]
    expl = gf["dismissal:procedure_overall"][1].lower()
    assert "not a determination of substantive fairness" in expl
    assert "not a finding of guilt" in expl
    assert "not a sanction recommendation" in expl
    pf = _parse_pro_findings(pro.text)
    assert pf["dismissal:sanction_consideration_recorded"][0] == "No issue identified in scope checked"
    assert pf["dismissal:procedure_overall"][0] == "No issue identified in scope checked"


def test_i07_unknown_rights_block_overall_clearance_on_both_workflows(client):
    pro_data = dict(ALL_YES, dismissal_ground="misconduct",
                    representation_offered="unknown", language_opportunity_recorded="unknown")
    pro = client.post("/app/dismissal", data=pro_data)
    _review, guided_html = _walk_guided(client, [
        {"dismissal_ground": "misconduct", "dismissal_date": "2026-05-21"},
        {"notified": "yes", "opportunity": "yes", "representation__unknown": "yes"},
        {"language__unknown": "yes", "investigation": "yes", "independent_dm": "yes",
         "sanction_consideration": "yes", "exceptional_circumstances": "no"},
        {"referral_type": "dismissal", "trigger_disputed": "no", "service_date": "2026-05-21"},
    ])
    gf = _parse_guided_findings(guided_html)
    pf = _parse_pro_findings(pro.text)
    assert gf["dismissal:representation_offered"][0] == "unknown"
    assert gf["dismissal:language_opportunity_recorded"][0] == "unknown"
    assert gf["dismissal:sanction_consideration_recorded"][0] == "no_issue_in_scope"
    assert gf["dismissal:procedure_overall"][0] == "unknown"
    assert "5 recorded, 2 unknown" in gf["dismissal:procedure_overall"][1]
    assert pf["dismissal:procedure_overall"][0] == "Unknown — information missing"


def test_i09_exceptional_circumstances_parity_and_operational_busyness_caveat(client):
    pro_data = dict(ALL_NO, dismissal_ground="misconduct",
                    language_opportunity_recorded="unknown", exceptional_circumstances="yes")
    pro = client.post("/app/dismissal", data=pro_data)
    _review, guided_html = _walk_guided(client, [
        {"dismissal_ground": "misconduct", "dismissal_date": "2026-05-15"},
        {"notified": "no", "opportunity": "no", "representation": "no"},
        {"language__unknown": "yes", "investigation": "no", "independent_dm": "no",
         "sanction_consideration": "no", "exceptional_circumstances": "yes"},
        {"referral_type": "dismissal", "trigger_disputed": "no", "service_date": "2026-05-15"},
    ])
    gf = _parse_guided_findings(guided_html)
    pf = _parse_pro_findings(pro.text)
    assert gf["dismissal:exceptional_circumstances"][0] == "manual_review"
    assert "operational busyness" in gf["dismissal:exceptional_circumstances"][1].lower()
    assert "small-business flexibility" in gf["dismissal:exceptional_circumstances"][1].lower()
    assert gf["dismissal:sanction_consideration_recorded"][0] == "potential_concern"
    assert gf["dismissal:procedure_overall"][0] == "unknown"
    assert pf["dismissal:exceptional_circumstances"][0] == "Professional review required"


def test_i24_explicit_sanction_no_blocks_clearance_in_guided_and_standard(client):
    pro_data = dict(ALL_YES, dismissal_ground="misconduct", sanction_consideration_recorded="no")
    pro = client.post("/app/dismissal", data=pro_data)
    _review, guided_html = _walk_guided(client, [
        {"dismissal_ground": "misconduct", "dismissal_date": "2026-05-21"},
        {"notified": "yes", "opportunity": "yes", "representation": "yes"},
        {"language": "yes", "investigation": "yes", "independent_dm": "yes",
         "sanction_consideration": "no", "exceptional_circumstances": "no"},
        {"referral_type": "dismissal", "trigger_disputed": "no", "service_date": "2026-05-21"},
    ])
    gf = _parse_guided_findings(guided_html)
    pf = _parse_pro_findings(pro.text)
    assert gf["dismissal:sanction_consideration_recorded"][0] == "potential_concern"
    assert gf["dismissal:procedure_overall"][0] == "potential_concern"
    assert "7 recorded, 0 unknown" in gf["dismissal:procedure_overall"][1]
    assert pf["dismissal:sanction_consideration_recorded"][0] == "Possible concern — review"
    assert pf["dismissal:procedure_overall"][0] == "Possible concern — review"


# --- Non-misconduct grounds: E20, I19, I20, A23, X07, X08, X20, X22 ---

@pytest.mark.parametrize("ground,expected_phrase", [
    ("incapacity", "incapacity"),
    ("operational_requirements", "s189"),
    ("other_or_disputed", "s187"),
])
def test_non_misconduct_grounds_do_not_apply_misconduct_checklist(client, ground, expected_phrase):
    pro = client.post("/app/dismissal", data={"dismissal_ground": ground, **ALL_YES})
    assert pro.status_code == 200
    pf = _parse_pro_findings(pro.text)
    assert pf["dismissal:ground_scope"][0] == "Professional review required"
    assert expected_phrase in pf["dismissal:ground_scope"][1].lower()
    assert pf["dismissal:procedure_overall"][0] == "Professional review required"
    assert "dismissal:notified_of_allegations" not in pf
    assert "dismissal:sanction_consideration_recorded" not in pf

    # Guided parity for non-misconduct grounds.
    _review, guided_html = _walk_guided(client, [
        {"dismissal_ground": ground, "dismissal_date": "2026-05-22"},
        {"notified": "no", "opportunity": "no", "representation": "no"},
        {"language": "no", "investigation": "no", "independent_dm": "no",
         "sanction_consideration": "no", "exceptional_circumstances": "no"},
        {"referral_type": "dismissal", "trigger_disputed": "yes", "service_date": "2026-05-22"},
    ])
    gf = _parse_guided_findings(guided_html)
    assert gf["dismissal:ground_scope"][0] == "manual_review"
    assert expected_phrase in gf["dismissal:ground_scope"][1].lower()
    assert "dismissal:notified_of_allegations" not in gf
    assert "dismissal:sanction_consideration_recorded" not in gf
    # Disputed referral date must still fail closed!
    assert gf["ccma_workspace.disputed_trigger"][0] == "manual_review"


def test_unknown_dismissal_ground_blocks_overall_clearance():
    out = _by_id(dismissal.assess_procedure({"dismissal_ground": "unknown", **{k: True for k, _ in dismissal._CHECKS}}))
    assert out["dismissal:ground_scope"]["status"] == "unknown"
    assert out["dismissal:procedure_overall"]["status"] == "unknown"
    assert "dismissal_ground" in out["dismissal:procedure_overall"]["missing"]


def test_invalid_dismissal_ground_rejected():
    with pytest.raises(ValueError):
        dismissal.assess_procedure({"dismissal_ground": "summary_guilt"})


# --- Fresh adversarial cases: unknown/missing/na, review change, stale, malformed, save/reload ---

def test_sanction_consideration_unknown_and_missing_never_coerced(client):
    # Explicitly unanswered via empty select.
    _review, g_blank = _walk_guided(client, [
        {"dismissal_ground": "misconduct", "dismissal_date": "2026-05-21"},
        {"notified": "yes", "opportunity": "yes", "representation": "yes"},
        {"language": "yes", "investigation": "yes", "independent_dm": "yes",
         "sanction_consideration": "", "exceptional_circumstances": "no"},
        {"referral_type": "dismissal", "trigger_disputed": "no", "service_date": "2026-05-21"},
    ])
    gf = _parse_guided_findings(g_blank)
    assert gf["dismissal:sanction_consideration_recorded"][0] == "unknown"
    assert gf["dismissal:procedure_overall"][0] == "unknown"
    assert "6 recorded, 1 unknown" in gf["dismissal:procedure_overall"][1]

    # Explicitly "na".
    _review2, g_na = _walk_guided(client, [
        {"dismissal_ground": "misconduct", "dismissal_date": "2026-05-21"},
        {"notified": "yes", "opportunity": "yes", "representation": "yes"},
        {"language": "yes", "investigation": "yes", "independent_dm": "yes",
         "sanction_consideration__na": "yes", "exceptional_circumstances": "no"},
        {"referral_type": "dismissal", "trigger_disputed": "no", "service_date": "2026-05-21"},
    ])
    gf2 = _parse_guided_findings(g_na)
    assert gf2["dismissal:sanction_consideration_recorded"][0] == "not_applicable"
    assert gf2["dismissal:procedure_overall"][0] == "no_issue_in_scope"


def test_review_stage_correction_updates_sanction_consideration_and_saves_reloads(client):
    review_html, _ = _walk_guided(client, [
        {"dismissal_ground": "misconduct", "dismissal_date": "2026-11-16"},
        {"notified": "yes", "opportunity": "yes", "representation": "yes"},
        {"language": "yes", "investigation": "yes", "independent_dm": "yes",
         "sanction_consideration": "yes", "exceptional_circumstances": "no"},
        {"referral_type": "dismissal", "trigger_disputed": "yes", "service_date": "2026-11-17"},
    ])
    # Click Change for step 2 (where sanction_consideration lives).
    r_change = client.post(
        "/guided/journey/dismissed",
        data={"state": _extract_state(review_html), "step": str(_extract_step(review_html)), "action": "change:2"},
    )
    assert r_change.status_code == 200
    assert 'name="sanction_consideration"' in r_change.text
    # Flip sanction_consideration from yes -> no.
    r_next = client.post(
        "/guided/journey/dismissed",
        data={"state": _extract_state(r_change.text), "step": "2", "action": "next",
              "language": "yes", "investigation": "yes", "independent_dm": "yes",
              "sanction_consideration": "no", "exceptional_circumstances": "no"},
    )
    assert r_next.status_code == 200
    # Advance past step 3 to review, then assess and save.
    r_rev = client.post(
        "/guided/journey/dismissed",
        data={"state": _extract_state(r_next.text), "step": "3", "action": "next",
              "referral_type": "dismissal", "trigger_disputed": "yes", "service_date": "2026-11-17"},
    )
    assert "review your answers" in r_rev.text.lower()
    r_res = client.post(
        "/guided/journey/dismissed",
        data={"state": _extract_state(r_rev.text), "step": "4", "action": "assess"},
    )
    gf = _parse_guided_findings(r_res.text)
    assert gf["dismissal:sanction_consideration_recorded"][0] == "potential_concern"
    assert gf["dismissal:procedure_overall"][0] == "potential_concern"
    assert gf["ccma_workspace.disputed_trigger"][0] == "manual_review"
    assert "2026-12-17" not in r_res.text

    # Save to demo vault and verify persistence + reload + reassessment.
    r_save = client.post(
        "/guided/journey/dismissed/save",
        data={"state": _extract_state(r_res.text), "save_mode": "demo"},
    )
    assert r_save.status_code == 200
    cid = r_save.url.path.split("/")[-1]
    stored = ws.get_case("demo", cid)
    assert stored["facts"]["sanction_consideration"] == "no"
    assert stored["facts"]["sanction_consideration_recorded"] == "no"
    assert stored["facts"]["dismissal_ground"] == "misconduct"
    latest = _by_id(ws.load_latest_findings("demo", cid))
    assert latest["dismissal:sanction_consideration_recorded"]["status"] == "potential_concern"
    assert "2026-12-17" not in str(latest)


def test_contradictory_and_stale_and_malformed_guided_dismissed_rejected(client):
    r0 = client.get("/guided/journey/dismissed")
    # Step to step 2 where sanction_consideration lives.
    r1 = client.post("/guided/journey/dismissed", data={
        "state": _extract_state(r0.text), "step": "0", "action": "next",
        "dismissal_ground": "misconduct", "dismissal_date": "2026-05-21"})
    r2 = client.post("/guided/journey/dismissed", data={
        "state": _extract_state(r1.text), "step": "1", "action": "next",
        "notified": "yes", "opportunity": "yes", "representation": "yes"})
    # Contradictory value + __unknown checkbox rejected!
    bad = client.post("/guided/journey/dismissed", data={
        "state": _extract_state(r2.text), "step": "2", "action": "next",
        "sanction_consideration": "yes", "sanction_consideration__unknown": "yes"})
    assert bad.status_code == 400
    # Both __unknown and __na rejected!
    bad2 = client.post("/guided/journey/dismissed", data={
        "state": _extract_state(r2.text), "step": "2", "action": "next",
        "sanction_consideration__unknown": "yes", "sanction_consideration__na": "yes"})
    assert bad2.status_code == 400
    # Invalid choice rejected!
    enc_invalid = base64.urlsafe_b64encode(
        json.dumps({"answers": {"sanction_consideration": "guilty"}}).encode()
    ).decode()
    assert client.post("/guided/journey/dismissed/save",
                       data={"state": enc_invalid, "save_mode": "demo"}).status_code == 400
    # Stale process token rejected!
    stale = base64.urlsafe_b64encode(
        json.dumps({"journey": "dismissed", "process": "wrong-proc", "started": 1.0,
                    "answers": {"sanction_consideration": "yes"}}).encode()
    ).decode()
    assert client.post("/guided/journey/dismissed",
                       data={"state": stale, "step": "0", "action": "next"}).status_code == 400
    assert ws.list_cases("demo") == []


def test_case_page_correction_updates_ground_and_sanction_preserving_history(client):
    cid = ws.create_case("demo", "Synthetic misconduct", "misconduct", dict(GUIDED_ALL_YES))
    client.post(f"/app/cases/{cid}/assess?demo=1")
    first = ws.load_findings_history("demo", cid)
    assert _by_id(first[0][1])["dismissal:procedure_overall"]["status"] == "no_issue_in_scope"
    page = client.get(f"/app/cases/{cid}?demo=1")
    rev = re.search(r'name="case_revision" value="([^"]+)"', page.text).group(1)
    assert 'name="dismissal_ground"' in page.text
    assert 'name="sanction_consideration_recorded"' in page.text
    # Stale revision rejected!
    assert client.post(f"/app/cases/{cid}/correct?demo=1",
                       data={"case_revision": f"{cid}:99", "dismissal_ground": "incapacity"}).status_code == 409
    # Valid correction to incapacity -> reassessment routes outside misconduct scope.
    r_corr = client.post(f"/app/cases/{cid}/correct?demo=1",
                         data={"case_revision": rev, "dismissal_ground": "incapacity"})
    assert r_corr.status_code == 200
    assert ws.load_findings_history("demo", cid) == first
    client.post(f"/app/cases/{cid}/assess?demo=1")
    latest = _by_id(ws.load_latest_findings("demo", cid))
    assert latest["dismissal:ground_scope"]["status"] == "manual_review"
    assert "dismissal:notified_of_allegations" not in latest


def test_legacy_dict_canonical_preserves_sanction_consideration_alias():
    canon = case_facts.canonical({"sanction_consideration": "no"})
    assert canon["sanction_consideration_recorded"] == "no"
    out = _by_id(case_facts.procedure(canon))
    assert out["dismissal:sanction_consideration_recorded"]["status"] == "potential_concern"
    assert out["dismissal:procedure_overall"]["status"] == "unknown"
