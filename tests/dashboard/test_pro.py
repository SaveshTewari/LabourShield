"""Professional UI route tests (Agent 16) — spec sections 3, 6, 8.

The router is mounted on a fresh app here because ``app/main.py`` is
lead-owned and does not yet mount it.
"""
from datetime import date

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.modules.dashboard.metrics import build_dashboard_summary
from app.ui.pro import (
    SAMPLE_FINDING,
    render_dashboard,
    render_finding,
    router,
)


@pytest.fixture()
def client():
    app = FastAPI()
    app.include_router(router)
    return TestClient(app)


def test_pro_dashboard_empty_zero_state_200(client, tmp_path, monkeypatch):
    from app.ui import workspace
    monkeypatch.setenv("LS_DB", str(tmp_path / "empty.db"))
    locked = client.get("/pro")
    assert "vault is locked" in locked.text and "0 cases supplied" not in locked.text
    workspace._vault("real").unlock("synthetic-empty")
    response = client.get("/pro")
    assert response.status_code == 200
    assert "Professional dashboard" in response.text
    # Zero denominators degrade gracefully: em-dash + explanation, never 0%.
    assert "No open cases in scope (0 cases supplied)" in response.text
    assert "denominator 0" in response.text
    assert "Rate:" in response.text
    assert "0.0%" not in response.text


def test_pro_dashboard_demo_mode_is_labelled_synthetic(client):
    response = client.get("/pro?demo=1")
    assert response.status_code == 200
    assert "DEMO" in response.text
    assert "synthetic" in response.text.lower()
    # Verified and tentative are separate rows; tentative is never merged in.
    assert "Verified deadlines" in response.text
    assert "Tentative (never merged into verified)" in response.text
    assert "TASK-SAMPLE" not in response.text  # ids are metrics-only, not rendered


def test_pro_finding_sample_route_200_with_trace_sections(client):
    response = client.get("/pro/findings/sample")
    assert response.status_code == 200
    text = response.text
    assert "SAMPLE" in text
    assert SAMPLE_FINDING["rule_id"] in text
    assert SAMPLE_FINDING["rule_version"] in text
    assert "unknown" in text
    # Source refs, input trace, missing and conflicts are all rendered.
    assert "SYNTHETIC-SAMPLE-SOURCE" in text
    assert "Sample section 1" in text
    assert "employee_response" in text
    assert "missing (synthetic sample)" in text
    assert "employee response is missing from the sample record" in text.lower() or \
        "employee response is missing" in text.lower()
    assert "Sample rota date differs" in text
    assert "Record the employee response" in text  # remediation


def test_pro_finding_sample_alias_and_unknown_label_still_render_sample(client):
    for label in ("missing-employee-response", "anything-else"):
        response = client.get(f"/pro/findings/{label}")
        assert response.status_code == 200
        assert SAMPLE_FINDING["rule_id"] in response.text


def test_sample_finding_text_is_escaped_not_executed(client):
    response = client.get("/pro/findings/sample")
    assert response.status_code == 200
    # The synthetic untrusted document text is escaped by Jinja autoescape.
    assert "&lt;script&gt;alert" in response.text
    assert "<script>alert" not in response.text
    assert "<script" not in response.text.lower()


def test_sample_label_from_url_is_escaped(client):
    response = client.get("/pro/findings/%3Cscript%3Ealert(1)%3C%2Fscript%3E")
    assert response.status_code == 200
    assert "&lt;script&gt;" in response.text
    assert "<script>alert" not in response.text


def test_render_helpers_accept_passed_in_metrics_and_findings():
    empty = build_dashboard_summary([], [], [], as_of=date(2026, 12, 15))
    html = render_dashboard(empty)
    assert "No open cases in scope" in html
    assert "denominator 0" in html

    hostile = dict(SAMPLE_FINDING)
    hostile["explanation_plain"] = "<img src=x onerror=alert(1)>"
    html = render_finding(hostile, sample="<b>label</b>")
    assert "&lt;img" in html
    assert "<img src=x" not in html
    assert "&lt;b&gt;label&lt;/b&gt;" in html


def test_no_external_assets_in_pro_pages(client):
    for url in ("/pro", "/pro?demo=1", "/pro/findings/sample"):
        text = client.get(url).text.lower()
        assert "<script" not in text
        assert "<link" not in text
        assert "src=" not in text
        assert "http://" not in text
        assert "https://" not in text
