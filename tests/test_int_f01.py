"""Focused INT-F01 corrective regression tests for route-specific uncertainty handling.

Reconciles:
- Milestone 1 CR02 contract on `/guided/journey/ccma_prep`: a single uncertainty
  checkbox (`__unknown="yes"` or `__na="yes"`) overrides any field value (and any
  prior definitive answer), strictly suppressing deadline display throughout
  review, evaluation, persistence, reload, and subsequent correction.
- BDR-04 contract on `/guided/journey/dismissed`: combining a non-empty value with
  an uncertainty checkbox is rejected with HTTP 400 (nothing saved).
- Grievance journeys (`harassment`, `grievance_raise`): contradictory value +
  checkbox and cross-site Origin checks remain rejected with HTTP 400.
"""
from __future__ import annotations

import base64
import html
import json
import re
from urllib.parse import urlencode

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.rules import ccma_dates
from app.ui import case_facts, wflow, workspace as ws

DEMO = "?demo=1"
TARGET_DATE = "2026-12-17"


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("LS_DB", str(tmp_path / "vault.db"))
    monkeypatch.setenv("LS_DEMO_DB", str(tmp_path / "demo.db"))
    monkeypatch.setattr(ws, "DEMO_CASES", [])
    with TestClient(app) as tc:
        yield tc
    for mode in ("demo", "real"):
        path = ws._paths(mode)
        if path in ws._stores:
            ws._stores.pop(path).close()
        if path in ws._vaults:
            ws._vaults.pop(path).close()


def _state(page_text: str) -> str:
    match = re.search(r'name="state" value="([^"]+)"', page_text)
    assert match, "missing hidden state field"
    return html.unescape(match.group(1))


def _decode_state(encoded: str) -> dict:
    return json.loads(base64.urlsafe_b64decode(encoded.encode()).decode())


def _step(page_text: str) -> str:
    match = re.search(r'name="step" value="([^"]+)"', page_text)
    assert match, "missing hidden step field"
    return html.unescape(match.group(1))


def _post_raw(client: TestClient, path: str, pairs: list[tuple[str, str]]):
    return client.post(
        path,
        content=urlencode(pairs),
        headers={"content-type": "application/x-www-form-urlencoded"},
    )


def _walk_ccma_prep(client: TestClient, step_overrides: dict[int, dict[str, str]] | None = None):
    """Walk ccma_prep step 0 -> 1 -> 2 -> review -> result -> responses."""
    path = "/guided/journey/ccma_prep"
    defaults = {
        0: {"forum": "ccma", "referral_type": "dismissal"},
        1: {"dismissal_date": "2026-11-16", "trigger_disputed": "no"},
        2: {"service_date": "2026-11-17"},
    }
    if step_overrides:
        for idx, extra in step_overrides.items():
            defaults[idx] = {**defaults[idx], **extra}
    page = client.get(path)
    assert page.status_code == 200
    for idx in (0, 1, 2):
        page = client.post(
            path,
            data={"state": _state(page.text), "step": str(idx), "action": "next", **defaults[idx]},
        )
        assert page.status_code == 200, f"step {idx} returned {page.status_code}"
    review = page
    assert "review your answers" in review.text.lower()
    result = client.post(
        path,
        data={"state": _state(review.text), "step": "3", "action": "assess"},
    )
    assert result.status_code == 200
    return review, result


@pytest.mark.parametrize("option", ["unknown", "na"])
@pytest.mark.parametrize(
    "step_idx,field,value",
    [
        (0, "forum", "ccma"),
        (0, "referral_type", "dismissal"),
        (1, "dismissal_date", "2026-11-16"),
        (1, "trigger_disputed", "no"),
        (1, "trigger_disputed", "yes"),
        (2, "service_date", "2026-11-17"),
    ],
)
def test_ccma_prep_uncertainty_override_suppresses_deadline_and_persists(
    client, option, step_idx, field, value
):
    review, result = _walk_ccma_prep(
        client,
        {step_idx: {field: value, f"{field}__{option}": "yes"}},
    )
    answers = _decode_state(_state(review.text))["answers"]
    assert answers[field] == option
    assert TARGET_DATE not in review.text
    assert TARGET_DATE not in result.text
    assert "TENTATIVE" not in result.text

    # Save to demo vault and verify persistence + reload + reassessment.
    saved_resp = client.post(
        "/guided/journey/ccma_prep/save",
        data={"state": _state(result.text), "save_mode": "demo"},
    )
    assert saved_resp.status_code == 200
    cid = saved_resp.url.path.split("/")[-1]
    stored = ws.get_case("demo", cid)
    assert stored["facts"][field] == option
    assert TARGET_DATE not in saved_resp.text
    assert TARGET_DATE not in str(ws.load_latest_findings("demo", cid))

    # Reload and re-assess must preserve the override and keep deadline suppressed.
    reloaded = client.get(f"/app/cases/{cid}{DEMO}")
    assert reloaded.status_code == 200
    assert TARGET_DATE not in reloaded.text
    reassessed = client.post(f"/app/cases/{cid}/assess{DEMO}")
    assert reassessed.status_code == 200
    assert TARGET_DATE not in reassessed.text
    assert TARGET_DATE not in client.get(f"/app{DEMO}").text


def test_ccma_prep_override_replaces_stale_value_via_review_change_and_allows_later_correction(client):
    path = "/guided/journey/ccma_prep"
    # First complete with explicit undisputed "no" (eligible for tentative date).
    review_ok, result_ok = _walk_ccma_prep(client)
    assert TARGET_DATE in result_ok.text
    assert "TENTATIVE" in result_ok.text

    # Go back to review -> Change step 1 -> keep trigger_disputed="no" in form while checking __unknown.
    ch = client.post(
        path,
        data={"state": _state(review_ok.text), "step": _step(review_ok.text), "action": "change:1"},
    )
    assert ch.status_code == 200
    r2 = client.post(
        path,
        data={
            "state": _state(ch.text),
            "step": "1",
            "action": "next",
            "dismissal_date": "2026-11-16",
            "trigger_disputed": "no",
            "trigger_disputed__unknown": "yes",
        },
    )
    assert r2.status_code == 200
    assert _decode_state(_state(r2.text))["answers"]["trigger_disputed"] == "unknown"

    # When re-opening step 1 via Back, stale "no" must NOT be selected and __unknown must be checked.
    back = client.post(path, data={"state": _state(r2.text), "step": "2", "action": "back"})
    assert back.status_code == 200
    assert 'name="trigger_disputed__unknown" value="yes" checked' in back.text
    assert '<option value="no" selected>' not in back.text

    # Advance through step 2 -> review -> result -> save.
    review_u = client.post(
        path,
        data={"state": _state(r2.text), "step": "2", "action": "next", "service_date": "2026-11-17"},
    )
    assert review_u.status_code == 200
    assert "review your answers" in review_u.text.lower()
    result_u = client.post(
        path,
        data={"state": _state(review_u.text), "step": "3", "action": "assess"},
    )
    assert result_u.status_code == 200
    assert TARGET_DATE not in result_u.text
    assert "TENTATIVE" not in result_u.text

    saved_resp = client.post(
        f"{path}/save",
        data={"state": _state(result_u.text), "save_mode": "demo"},
    )
    assert saved_resp.status_code == 200
    cid = saved_resp.url.path.split("/")[-1]
    initial_history = ws.load_findings_history("demo", cid)
    assert len(initial_history) == 1
    assert TARGET_DATE not in str(initial_history)

    # Stale revision correction must be rejected with 409.
    stale = client.post(
        f"/app/cases/{cid}/correct{DEMO}",
        data={"case_revision": f"{cid}:99", "disputed_trigger": "no"},
    )
    assert stale.status_code == 409
    assert TARGET_DATE not in str(ws.load_latest_findings("demo", cid))

    # Explicit reviewed correction on current revision resolves uncertainty without altering prior run.
    rev = re.search(r'name="case_revision" value="([^"]+)"', saved_resp.text).group(1)
    corr = client.post(
        f"/app/cases/{cid}/correct{DEMO}",
        data={"case_revision": rev, "disputed_trigger": "no"},
    )
    assert corr.status_code == 200
    assert TARGET_DATE not in corr.text  # requires explicit reassessment
    assert ws.load_findings_history("demo", cid) == initial_history
    reassessed = client.post(f"/app/cases/{cid}/assess{DEMO}")
    assert reassessed.status_code == 200
    assert TARGET_DATE in reassessed.text
    assert "TENTATIVE" in reassessed.text
    assert len(ws.load_findings_history("demo", cid)) == 2
    assert ws.load_findings_history("demo", cid)[:1] == initial_history


def test_ccma_prep_malformed_date_overridden_by_uncertainty_and_calendar_preserved(client):
    # Malformed date string is safely discarded when __unknown="yes" is checked.
    review, result = _walk_ccma_prep(
        client,
        {1: {"dismissal_date": "not-a-date", "dismissal_date__unknown": "yes"}},
    )
    assert _decode_state(_state(review.text))["answers"]["dismissal_date"] == "unknown"
    assert TARGET_DATE not in result.text

    # CCMA calendar calculation remains intact for explicit undisputed dates.
    findings, assessment = ccma_dates.assess_intake(
        {"referral_type": "dismissal", "event_date": "2026-11-16", "disputed_trigger": False}
    )
    assert str(assessment["deadline"]) == TARGET_DATE
    assert assessment["status"] == "tentative"
    assert any(f["rule_id"] == "ccma:referral_period" for f in findings)
    # Disputed or unrecorded trigger suppresses deadline.
    for flag in (True, None, "unknown", "na"):
        _, blocked = ccma_dates.assess_intake(
            {"referral_type": "dismissal", "event_date": "2026-11-16", "disputed_trigger": flag}
        )
        assert blocked["deadline"] is None


def test_ccma_prep_rejects_ambiguous_flags_duplicates_stray_fields_and_stale_forms(client):
    path = "/guided/journey/ccma_prep"
    r0 = client.get(path)
    r1 = client.post(
        path,
        data={"state": _state(r0.text), "step": "0", "action": "next", "forum": "ccma", "referral_type": "dismissal"},
    )
    st = _state(r1.text)
    base = [("state", st), ("step", "1"), ("action", "next"), ("dismissal_date", "2026-11-16")]

    # Both __unknown and __na rejected.
    both = _post_raw(client, path, base + [("trigger_disputed__unknown", "yes"), ("trigger_disputed__na", "yes")])
    assert both.status_code == 400 and "Choose one uncertainty option" in both.text

    # Invalid checkbox values rejected.
    for bad_flag in ("no", "", "on", "true"):
        bad = _post_raw(client, path, base + [("trigger_disputed", "no"), ("trigger_disputed__unknown", bad_flag)])
        assert bad.status_code == 400 and "Choose one uncertainty option" in bad.text

    # Duplicate fields / checkboxes / state rejected.
    for extra in (
        [("trigger_disputed", "no"), ("trigger_disputed", "yes")],
        [("trigger_disputed__unknown", "yes"), ("trigger_disputed__unknown", "yes")],
        [("state", st)],
    ):
        dup = _post_raw(client, path, base + extra)
        assert dup.status_code == 400

    # Stray alias field on step 1 rejected.
    stray = _post_raw(client, path, base + [("disputed_trigger", "no")])
    assert stray.status_code == 400

    # Stray field on assess action rejected.
    rev, _ = _walk_ccma_prep(client)
    bad_assess = client.post(
        path,
        data={"state": _state(rev.text), "step": "3", "action": "assess", "trigger_disputed": "no"},
    )
    assert bad_assess.status_code == 400

    # Wrong-journey envelope and stale process token rejected.
    wrong_journey = base64.urlsafe_b64encode(
        json.dumps(
            {"journey": "dismissed", "process": wflow._PROCESS, "started": _decode_state(st)["started"],
             "answers": {"forum": "ccma"}}
        ).encode()
    ).decode()
    assert client.post(path, data={"state": wrong_journey, "step": "0", "action": "next"}).status_code == 400
    stale_proc = base64.urlsafe_b64encode(
        json.dumps(
            {"journey": "ccma_prep", "process": "stale-process-id", "started": _decode_state(st)["started"],
             "answers": {"forum": "ccma"}}
        ).encode()
    ).decode()
    assert client.post(path, data={"state": stale_proc, "step": "0", "action": "next"}).status_code == 400
    assert ws.list_cases("demo") == []


def test_dismissed_preserves_bdr04_contradictory_rejection_and_na_unknown_distinction(client):
    path = "/guided/journey/dismissed"
    r0 = client.get(path)
    r1 = client.post(
        path,
        data={"state": _state(r0.text), "step": "0", "action": "next",
              "dismissal_ground": "misconduct", "dismissal_date": "2026-05-21"},
    )
    r2 = client.post(
        path,
        data={"state": _state(r1.text), "step": "1", "action": "next",
              "notified": "yes", "opportunity": "yes", "representation": "yes"},
    )
    st = _state(r2.text)

    # Both __unknown and __na combined with non-empty value are rejected on dismissed.
    for opt in ("unknown", "na"):
        bad = client.post(
            path,
            data={"state": st, "step": "2", "action": "next",
                  "sanction_consideration": "yes", f"sanction_consideration__{opt}": "yes"},
        )
        assert bad.status_code == 400
        assert "Contradictory uncertainty answer" in bad.text

    # Blank value + __unknown vs __na remain distinct ("unknown" vs "not_applicable").
    r3 = client.post(
        path,
        data={"state": st, "step": "2", "action": "next",
              "language": "", "language__unknown": "yes",
              "investigation": "yes", "independent_dm": "yes",
              "sanction_consideration": "", "sanction_consideration__na": "yes",
              "exceptional_circumstances": "no"},
    )
    assert r3.status_code == 200
    answers = _decode_state(_state(r3.text))["answers"]
    assert answers["language"] == "unknown"
    assert answers["sanction_consideration"] == "na"
    proc = {f["rule_id"]: f["status"] for f in case_facts.procedure(case_facts.canonical(answers))}
    assert proc["dismissal:language_opportunity_recorded"] == "unknown"
    assert proc["dismissal:sanction_consideration_recorded"] == "not_applicable"
    assert proc["dismissal:procedure_overall"] == "unknown"
    assert ws.list_cases("demo") == []


def test_grievance_contradictory_and_origin_safeguards_preserved(client):
    path = "/guided/journey/harassment"
    r0 = client.get(path)
    st = _state(r0.text)
    bad = client.post(
        path,
        data={"state": st, "step": "0", "action": "next",
              "immediate_safety": "yes", "immediate_safety__unknown": "yes"},
    )
    assert bad.status_code == 400
    cross = client.post(
        path,
        data={"state": st, "step": "0", "action": "next", "immediate_safety": "yes"},
        headers={"Origin": "https://attacker.example", "Sec-Fetch-Site": "cross-site"},
    )
    assert cross.status_code == 400
    opaque_cross = client.post(
        path,
        data={"state": st, "step": "0", "action": "next", "immediate_safety": "yes"},
        headers={"Origin": "null", "Sec-Fetch-Site": "cross-site"},
    )
    assert opaque_cross.status_code == 400
