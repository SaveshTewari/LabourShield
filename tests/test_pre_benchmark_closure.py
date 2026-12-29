"""CP-PREBENCH-01 behavioural controls for the writer and workspace routes."""
from datetime import date, datetime, timedelta, timezone
from hashlib import sha256
from io import BytesIO
import json
from unittest.mock import patch

import pytest
from docx import Document
from fastapi.testclient import TestClient
from pypdf import PdfReader

from app.core import pdfexport
from app.main import app
from app.rules import ccma_dates
from app.ui import workspace as ws


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("LS_DB", str(tmp_path / "vault.db"))
    monkeypatch.setenv("LS_DEMO_DB", str(tmp_path / "demo.db"))
    monkeypatch.setattr(ws, "_stores", {})
    monkeypatch.setattr(ws, "_vaults", {})
    with TestClient(app) as http:
        password = "Synthetic-Only-123!"
        http.post("/app/settings/create", data={"new_password": password, "confirm_password": password})
        assert ws._ok(ws._ensure("real"))
        yield http
    for vault in ws._vaults.values():
        vault.close()
    for store in ws._stores.values():
        store.close()


@pytest.mark.parametrize("pages", [1, 199, 200])
def test_complete_pdf(pages):
    lines = [f"Row {i}" for i in range(48 * pages)]
    pdf = PdfReader(BytesIO(pdfexport.text_to_pdf("\r\n".join(lines) + "\r\n\r\n")))
    assert len(pdf.pages) == pages
    for i, page in enumerate(pdf.pages):
        body = page.extract_text().splitlines()
        assert [s for s in body if s.startswith("Row ")] == lines[i*48:(i+1)*48]
        assert f"Page {i+1} of {pages}" in body


@pytest.mark.parametrize("count,width,pages", [(9601, 1, 201), (12000, 1, 250), (4801, 80, 201)])
def test_reject_after_wrapping(count, width, pages):
    line = "W" * width
    assert len(pdfexport._wrap_line(line)) == (2 if width == 80 else 1)
    with pytest.raises(ValueError) as caught:
        pdfexport.text_to_pdf("\r".join([line] * count))
    assert isinstance(caught.value, pdfexport.PdfPageLimitError)
    assert (caught.value.logical_pages, caught.value.max_pages) == (pages, 200)


def _draft(lines):
    return {"template": "counselling_memo", "employee_ref": "Synthetic",
            "subject": "row\n" * lines + "END-SUBJECT", "fmt": "pdf"}


def _bundle(count):
    cid = ws.create_case("real", "Private synthetic", "grievance", {})
    vault = ws._ensure("real")
    ids = []
    with ws._store("real").transaction() as store:
        for i in range(count):
            eid = ws.Store.new_id()
            ids.append(eid)
            data = f"Exhibit {i}".encode()
            nonce, encrypted = vault.encrypt_record(data, f"case:{cid}:evidence:{eid}:v1")
            store.execute(
                "INSERT INTO evidence(id,case_id,org_id,sha256,size_bytes,content_type,"
                "original_enc,nonce,created_at,page_count) VALUES(?,?,?,?,?,?,?,?,?,?)",
                (eid, cid, "real", sha256(data).hexdigest(), len(data), "text/plain",
                 encrypted, nonce, ws._now(), 1))
    return {"case_id": cid, "exhibit": ids, "confirm_grievance": "yes", "fmt": "pdf"}


DOCUMENT = "/app/documents/download"
BUNDLE = "/app/reports/bundle"


@pytest.mark.parametrize("route", [DOCUMENT, BUNDLE])
def test_route_at_limit(client, route):
    fields = _draft(9564) if route == DOCUMENT else _bundle(737)
    result = client.post(route, data=fields)
    assert result.status_code == 200
    assert result.headers["content-type"] == "application/pdf"
    pdf = PdfReader(BytesIO(result.content))
    assert len(pdf.pages) == 200
    assert "DRAFT" in pdf.pages[0].extract_text()
    tail = pdf.pages[-1].extract_text()
    assert "Page 200 of 200" in tail
    if route == DOCUMENT:
        assert "END-SUBJECT" in tail and "Signature:" in tail and "Source appendix" in tail
        assert "No legal conclusion" in tail
    else:
        assert fields["exhibit"][-1] in tail
        assert sha256(b"Exhibit 736").hexdigest() in tail
        assert tail.split("Page 200")[0].rstrip().endswith("}")


@pytest.mark.parametrize("route,alternative", [(DOCUMENT, "docx"), (BUNDLE, "txt")])
def test_oversize_response_and_alternative(client, route, alternative):
    fields = _draft(9601) if route == DOCUMENT else _bundle(850)
    store = ws._store("real")
    before = store.query("SELECT total_changes()")[0][0]
    response = client.post(route, data=fields)
    assert store.query("SELECT total_changes()")[0][0] == before
    assert response.status_code == 400
    assert "content-disposition" not in response.headers
    assert "pdf" not in response.headers["content-type"] and b"%PDF" not in response.content
    for phrase in ("200", "limit", "no complete pdf", "shorten", "." + alternative):
        assert phrase in response.text.lower()


@pytest.mark.parametrize("route,alternative", [(DOCUMENT, "docx"), (BUNDLE, "txt")])
def test_oversize_non_pdf(client, route, alternative):
    fields = _draft(9601) if route == DOCUMENT else _bundle(850)
    other = client.post(route, data={**fields, "fmt": alternative})
    assert other.status_code == 200 and "." + alternative in other.headers["content-disposition"]
    if route == DOCUMENT:
        text = "\n".join(p.text for p in Document(BytesIO(other.content)).paragraphs)
        assert "END-SUBJECT" in text and "Source appendix" in text and "Signature:" in text
    else:
        manifest = json.loads(other.text.split("Manifest:\n")[1])
        assert [e["id"] for e in manifest["exhibits"]] == fields["exhibit"]


def test_oversize_access_checks_first(client):
    bundle = _bundle(850)
    del bundle["confirm_grievance"]
    draft = dict(_draft(9601), case_id=bundle["case_id"])
    for locked in (False, True):
        if locked:
            client.post("/app/settings/lock")
        for route, fields in [(DOCUMENT, draft), (BUNDLE, bundle)]:
            response = client.post(route, data=fields)
            assert ("vault is locked" if locked else "Confidential grievance") in response.text
            assert "content-disposition" not in response.headers
            assert "page limit" not in response.text.lower()
            assert "END-SUBJECT" not in response.text and bundle["exhibit"][-1] not in response.text


def _notice(event):
    return {"forum_question": "ccma", "referral_type": "dismissal", "event_date": event,
            "service_date": event, "disputed_trigger": "no"}


@pytest.mark.parametrize("midnight", ["2026-06-17", "2026-07-01", "2027-01-01"])
@pytest.mark.parametrize("seconds", [-1, 0, 1800, 7199, 7200, 43200])
def test_sast_workflows(client, monkeypatch, midnight, seconds):
    due = date.fromisoformat(midnight)
    instant = datetime.fromisoformat(midnight + "T00:00:00+02:00") + timedelta(seconds=seconds)

    class Frozen(datetime):
        @classmethod
        def now(cls, tz=None):
            assert tz is not None
            return instant.astimezone(tz)

    monkeypatch.setattr(ws, "datetime", Frozen)
    facts = _notice((due - timedelta(days=30)).isoformat())
    cid = ws.create_case("real", "Synthetic deadline", "ccma", facts)
    case = ws.get_case("real", cid)
    assert case["created"] == instant.astimezone(timezone.utc).isoformat()
    assert ws._store("real").query("SELECT created_at FROM cases WHERE id=?", (cid,))[0][0] == case["created"]
    # The existing fixed-holiday rule rolls New Year's Day to Monday.
    expected_date = date(2027, 1, 4) if midnight == "2027-01-01" else due
    findings = ws.case_findings(case)
    assert any(f["inputs"].get("deadline_tentative") == str(expected_date) for f in findings)
    ws.save_findings("real", cid, findings)
    with patch.object(ws, "build_dashboard_summary", wraps=ws.build_dashboard_summary) as summary:
        dashboard = client.get("/app")
    summary.assert_called_once()
    as_of = summary.call_args.kwargs["as_of"]
    assert dashboard.status_code == 200
    due_today = "Tentative (never merged into verified): 1 " in dashboard.text
    assert due_today or "Tentative (never merged into verified): 0 " in dashboard.text
    event = (due - timedelta(days=16)).isoformat()
    _, calculation = ccma_dates.assess_intake({"referral_type": "dismissal", "event_date": event,
                                              "disputed_trigger": False})
    assert calculation["deadline"] == due + timedelta(days=14)
    review = client.post("/app/ccma", data=_notice(event))
    assert review.status_code == 200 and str(calculation["deadline"]) in review.text
    urgent = "URGENT MANUAL REVIEW:" in review.text
    assert (as_of, due_today, urgent) == (instant.date(), expected_date <= instant.date(), seconds >= 0)


def test_urgent_includes_today_excludes_past_deadline(client, monkeypatch):
    class Frozen(datetime):
        @classmethod
        def now(cls, tz=None):
            return datetime(2026, 6, 17, 22, 30, tzinfo=timezone.utc).astimezone(tz)

    monkeypatch.setattr(ws, "datetime", Frozen)
    for event, expected in [("2026-05-19", True), ("2026-05-18", False)]:
        review = client.post("/app/ccma", data=_notice(event))
        assert review.status_code == 200
        assert ("URGENT MANUAL REVIEW:" in review.text) is expected
