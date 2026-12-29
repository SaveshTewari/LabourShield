"""Guided UI tests (Agent 15).

Mounts ONLY the guided router on a fresh test app. Never imports app.main,
so these tests stay valid whatever the lead wires up in the real app.
"""
from __future__ import annotations

import html as html_lib

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.ui.guided import router
from app.ui.strings import t

_app = FastAPI()
_app.include_router(router)
client = TestClient(_app)

EXPECTED_CARDS = [
    "solve_problem",
    "check_contract",
    "check_pay",
    "handle_complaint",
    "ccma_notice",
    "review_case",
    "create_document",
    "todays_actions",
]
EXPECTED_HREFS = [
    "/guided/journey/warning",
    "/guided/journey/contract_help",
    "/guided/journey/underpaid",
    "/guided/journey/grievance_raise",
    "/guided/journey/ccma_prep",
    "/guided/journey/review_case",
    "/app/documents",
    "/guided/journey/todays_actions",
]


def _plain(response_text: str) -> str:
    """Unescape entities so text assertions match what a reader sees."""
    return html_lib.unescape(response_text)


def test_home_200_with_all_eight_cards():
    r = client.get("/guided")
    assert r.status_code == 200
    text = _plain(r.text)
    for key in EXPECTED_CARDS:
        assert t(key) in text, key
    for href in EXPECTED_HREFS:
        assert f'href="{href}"' in r.text
    assert r.text.count('class="card-link"') == 8


def test_home_plain_language_and_no_signup():
    r = client.get("/guided")
    text = _plain(r.text)
    assert t("prototype_banner") in text
    assert "Unknown is a valid answer" in text
    assert "No signup is needed" in text
    assert "concept" not in text.lower()  # sanity: plain wording only


def test_wizard_stub_pages_exist_and_are_honest():
    for slug in ("solve", "contract", "complaint", "ccma-notice",
                 "review-case", "create-document", "todays-actions"):
        r = client.get(f"/guided/wizard/{slug}")
        assert r.status_code == 200, slug
        text = _plain(r.text)
        assert "I don't know" in text
        assert "Starting page only" in text
        assert "<label for=" in r.text


def test_wizard_unknown_slug_is_404():
    assert client.get("/guided/wizard/nope").status_code == 404
    assert client.post("/guided/wizard/nope", data={}).status_code == 404


def test_wizard_post_echoes_note_escaped():
    r = client.post(
        "/guided/wizard/solve",
        data={"note_topic": "<script>alert(1)</script>", "note_date": "2026-03-01"},
    )
    assert r.status_code == 200
    assert "<script>" not in r.text
    assert "&lt;script&gt;" in r.text
    assert "Starting note only" in _plain(r.text)


def test_pay_form_renders_unknown_option_and_fields():
    r = client.get("/guided/pay")
    assert r.status_code == 200
    text = _plain(r.text)
    assert "I don't know" in text
    assert 'value="unsure"' in r.text
    for field in ("worker_category", "pay_amount", "pay_basis",
                  "ordinary_hours_per_week", "days_per_week", "assessment_date"):
        assert f'name="{field}"' in r.text, field
        assert f'for="{field}"' in r.text, field


def test_incident_form_narrative_label_and_chronology():
    r = client.get("/guided/incident")
    assert r.status_code == 200
    text = _plain(r.text)
    assert "your words are a note, not proof" in text
    for field in ("narrative", "incident_date", "incident_time",
                  "location", "people_present", "sequence"):
        assert f'name="{field}"' in r.text, field
        assert f'for="{field}"' in r.text, field
    assert "I don't know" in text


def test_accessibility_shell_on_all_get_pages():
    for path in ("/guided", "/guided/pay", "/guided/incident", "/guided/wizard/solve"):
        r = client.get(path)
        assert r.status_code == 200, path
        assert '<html lang="en">' in r.text, path
        assert 'name="viewport"' in r.text, path
        assert ":focus-visible" in r.text, path
    # Labelled controls apply to the pages that have inputs (home has none).
    for path in ("/guided/pay", "/guided/incident", "/guided/wizard/solve"):
        assert "<label for=" in client.get(path).text, path


def test_no_external_resources_anywhere():
    for path in ("/guided", "/guided/pay", "/guided/incident", "/guided/wizard/solve"):
        r = client.get(path)
        assert "http://" not in r.text, path
        assert "https://" not in r.text, path
        assert "<script" not in r.text.lower(), path
        assert "<link" not in r.text.lower(), path


def test_post_pay_echoes_inputs_and_deterministic_checker_note():
    r = client.post(
        "/guided/pay",
        data={
            "worker_category": "full-time-employee",
            "pay_amount": "6250",
            "pay_basis": "per-week",
            "ordinary_hours_per_week": "45",
            "days_per_week": "5",
            "assessment_date": "2026-03-01",
            "narrative": "Paid cash on Friday",
        },
    )
    assert r.status_code == 200
    text = _plain(r.text)
    assert "Full-time employee" in text
    assert "6250" in text
    assert "per week" in text
    assert "45" in text
    assert "2026-03-01" in text
    assert "Paid cash on Friday" in text
    assert "deterministic checker" in text
    assert "deterministic checker has run" in text
    assert "has not run" not in text and "only echoes" not in text
    assert "Hourly equivalent R138.89" in text


def test_quick_pay_other_is_unresolved_and_standard_is_checked():
    facts = {"pay_basis": "per-hour", "pay_amount": "40", "ordinary_hours_per_week": "30",
             "days_per_week": "5", "assessment_date": "2026-06-15"}
    for category in ("other", "unsure"):
        text = client.post("/guided/pay", data={**facts, "worker_category": category}).text
        assert "[unknown]" in text and "standard minimum" not in text
        assert "Status: Incomplete" in text
    facts["worker_category"] = "full-time-employee"
    text = client.post("/guided/pay", data=dict(facts, sector_scope="none_higher",
                       collective_scope="none_higher", wage_scope="ordinary_cash")).text
    assert "[no_issue_in_scope] Hourly equivalent R40.00" in text
    assert "checker has run" in text and "has not run" not in text
    daily = client.post("/guided/pay", data={**facts, "pay_basis": "per-day"}).text
    assert "could not be checked" in daily and "checker has run" not in daily


def test_post_pay_escapes_xss_probe_in_narrative():
    probe = "<script>alert(1)</script>"
    r = client.post(
        "/guided/pay",
        data={"narrative": probe, "worker_category": "unsure"},
    )
    assert r.status_code == 200
    assert "<script>" not in r.text
    assert "&lt;script&gt;" in r.text


def test_post_pay_unknown_is_missing_not_zero_or_cleared():
    r = client.post(
        "/guided/pay",
        data={"worker_category": "unsure", "pay_amount_unknown": "yes"},
    )
    assert r.status_code == 200
    text = _plain(r.text)
    assert "Status: Incomplete" in text
    assert "Not given" in text
    assert "cannot be cleared" in text
    assert "Missing information:" in text


def test_post_incident_echoes_chronology_and_escapes_narrative():
    probe = "<script>alert(2)</script>"
    r = client.post(
        "/guided/incident",
        data={
            "narrative": probe,
            "incident_date": "2026-12-10",
            "location": "Kitchen",
            "people_present": "Sam (shift lead)",
            "sequence": "First the delivery, then the short staffing.",
        },
    )
    assert r.status_code == 200
    assert "<script>" not in r.text
    assert "&lt;script&gt;" in r.text
    text = _plain(r.text)
    assert "2026-12-10" in text
    assert "Kitchen" in text
    assert "your words are a note, not proof" in text.lower()
    assert "Status: Note only" in text


def test_post_incident_blank_fields_are_unknown_not_invented():
    r = client.post("/guided/incident", data={"incident_date_unknown": "yes"})
    assert r.status_code == 200
    text = _plain(r.text)
    assert "Not given" in text
    assert "Not written" in text
