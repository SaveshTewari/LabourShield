"""Step A Task 1: Guided CCMA_FORM711_NOTE parity on dismissed and ccma_prep journeys."""
from __future__ import annotations

import re

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.ui import wflow, workspace as ws
from app.ui.workspace import CCMA_FORM711_NOTE, DISMISSAL_SCOPE_BANNER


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


def _extract_state(html: str) -> str:
    m = re.search(r'name="state" value="([^"]+)"', html)
    assert m, "hidden state input missing"
    return m.group(1)


def _extract_step(html: str) -> int:
    m = re.search(r'name="step" value="(\d+)"', html)
    assert m, "hidden step input missing"
    return int(m.group(1))


def test_get_dismissed_includes_scope_banner_and_ccma_note_once(client):
    r = client.get("/guided/journey/dismissed")
    assert r.status_code == 200
    assert r.text.count(DISMISSAL_SCOPE_BANNER) == 1
    assert r.text.count(CCMA_FORM711_NOTE) == 1


def test_get_ccma_prep_includes_ccma_note_once(client):
    r = client.get("/guided/journey/ccma_prep")
    assert r.status_code == 200
    assert r.text.count(CCMA_FORM711_NOTE) == 1
    assert DISMISSAL_SCOPE_BANNER not in r.text


@pytest.mark.parametrize(
    ("jid", "step_payloads", "expect_dismissal_banner"),
    [
        (
            "dismissed",
            [
                {"dismissal_ground": "misconduct", "dismissal_date": "2026-05-21"},
                {"notified": "yes", "opportunity": "yes", "representation": "yes"},
                {
                    "language": "yes",
                    "investigation": "yes",
                    "independent_dm": "yes",
                    "sanction_consideration": "yes",
                    "exceptional_circumstances": "no",
                },
                {"referral_type": "dismissal", "trigger_disputed": "no", "service_date": "2026-05-21"},
            ],
            True,
        ),
        (
            "ccma_prep",
            [
                {"forum": "ccma", "referral_type": "dismissal"},
                {"dismissal_date": "2026-05-21", "trigger_disputed": "no"},
                {"service_date": "2026-05-21"},
            ],
            False,
        ),
    ],
)
def test_ccma_note_present_once_across_question_review_and_result(
    client, jid, step_payloads, expect_dismissal_banner
):
    r = client.get(f"/guided/journey/{jid}")
    assert r.status_code == 200
    html = r.text

    # Initial question view
    assert html.count(CCMA_FORM711_NOTE) == 1
    assert (html.count(DISMISSAL_SCOPE_BANNER) == 1) if expect_dismissal_banner else (
        DISMISSAL_SCOPE_BANNER not in html
    )

    # Subsequent question views through to review view
    for payload in step_payloads:
        r = client.post(
            f"/guided/journey/{jid}",
            data={
                "state": _extract_state(html),
                "step": str(_extract_step(html)),
                "action": "next",
                **payload,
            },
        )
        assert r.status_code == 200, r.text[:400]
        html = r.text
        assert html.count(CCMA_FORM711_NOTE) == 1
        assert (html.count(DISMISSAL_SCOPE_BANNER) == 1) if expect_dismissal_banner else (
            DISMISSAL_SCOPE_BANNER not in html
        )

    assert "review your answers" in html.lower()

    # Result view
    r = client.post(
        f"/guided/journey/{jid}",
        data={
            "state": _extract_state(html),
            "step": str(_extract_step(html)),
            "action": "assess",
        },
    )
    assert r.status_code == 200, r.text[:400]
    assert "— results" in r.text
    assert r.text.count(CCMA_FORM711_NOTE) == 1
    assert (r.text.count(DISMISSAL_SCOPE_BANNER) == 1) if expect_dismissal_banner else (
        DISMISSAL_SCOPE_BANNER not in r.text
    )


def test_unrelated_journeys_do_not_include_ccma_note(client):
    other_journeys = [jid for jid in wflow.JOURNEYS if jid not in ("dismissed", "ccma_prep")]
    assert "contract_help" in other_journeys
    for jid in other_journeys:
        r = client.get(f"/guided/journey/{jid}")
        assert r.status_code == 200, jid
        assert CCMA_FORM711_NOTE not in r.text, jid
