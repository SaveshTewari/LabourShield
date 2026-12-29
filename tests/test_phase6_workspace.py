import hashlib
import io
import json
import re
import tempfile

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.ui import workspace

PREFIX = "SYNTHETIC-TEST-ONLY-"
PASSWORD = PREFIX + "password123"


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("LS_DB", str(tmp_path / (PREFIX + "real.db")))
    monkeypatch.setenv("LS_DEMO_DB", str(tmp_path / (PREFIX + "demo.db")))
    with TestClient(app) as session:
        session.post("/app/settings/unlock", data={"password": PASSWORD})
        yield session


def test_portable_backup_and_restore(client, monkeypatch):
    original = tempfile.TemporaryDirectory

    def portable(*args, **kwargs):
        if kwargs.get("dir") == "/tmp/opencode":
            raise FileNotFoundError("/tmp/opencode")
        return original(*args, **kwargs)

    monkeypatch.setattr(tempfile, "TemporaryDirectory", portable)
    export = client.post("/app/settings/backup", data={"backup_password": PASSWORD})
    assert export.status_code == 200
    assert export.headers["content-type"] == "application/octet-stream"

    def restore(data, password):
        return client.post("/app/settings/restore-validated",
                           files={"backup_file": (PREFIX + "backup.enc", data)},
                           data={"restore_password": password}).text

    archive = export.content
    assert "Backup validated successfully" in restore(archive, PASSWORD)
    assert "Restore validation failed" in restore(archive, PREFIX + "wrong")
    damaged = archive[:-1] + bytes([archive[-1] ^ 1])
    assert "Restore validation failed" in restore(damaged, PASSWORD)


def test_bundle_pagination(client):
    from docx import Document
    from pypdf import PdfWriter
    from app.modules.bundles.bundles import verify_manifest

    client.post("/app/cases", data={"title": PREFIX + "case", "kind": "incident",
                                    "allegation": PREFIX + "incident"})
    cid = workspace.list_cases("real")[0]["id"]
    case = f"/app/cases/{cid}"
    pdf, doc = PdfWriter(), Document()
    for _ in range(3):
        pdf.add_blank_page(width=200, height=200)
    doc.add_paragraph(PREFIX + "first")
    doc.add_page_break()
    doc.add_paragraph(PREFIX + "second")
    actual = {}
    for ext, write, count in [("pdf", pdf.write, 3), ("docx", doc.save, 2)]:
        stream = io.BytesIO()
        write(stream)
        data = stream.getvalue()
        client.post(case + "/evidence", files={"file": (PREFIX + ext + "." + ext, data)})
        digest = hashlib.sha256(data).hexdigest()
        eid = workspace._store("real").query("SELECT id FROM evidence WHERE sha256=?", (digest,))[0][0]
        actual[eid] = {"sha256": digest, "pages": count}

    def outputs():
        ids = [e["id"] for e in workspace._bundle_evidence("real", cid)]
        return (client.post(case + "/bundle").text,
                client.post("/app/reports/bundle", data={"case_id": cid, "exhibit": ids}).text,
                client.get("/app/reports", params={"case_id": cid}).text)

    export, report, preview = outputs()
    for text in (export, report):
        manifest = json.loads(text[text.index("{"):])
        assert [e["page_range"] for e in manifest["exhibits"]] == [[1, 3], [4, 5]]
        assert verify_manifest(manifest, actual)["ok"]
    assert "[1, 3]" in preview and "[4, 5]" in preview
    client.post(case + "/evidence", files={"file": (PREFIX + "empty.txt", b"")})
    for text in outputs():
        assert "Pagination unavailable" in text


@pytest.mark.parametrize("basis,amount", [("monthly", "10400"), ("weekly", "2400")])
def test_workspace_hourly_conversion(client, basis, amount):
    response = client.post("/app/pay", data={
        "pay_basis": basis, "pay_amount": amount, "ordinary_hours_per_week": "40",
        "worker_category": "standard", "assessment_date": "2026-05-01", "days_per_week": "5",
    })
    assert "Hourly equivalent R60.00" in response.text


def test_saved_pay_uses_weekly_hours_on_assessment_and_correction(client):
    facts = {"pay_amount": "3900", "pay_basis": "monthly", "worker_category": "standard",
             "ordinary_hours_per_week": "30", "days_per_week": "5", "assessment_date": "2026-06-15"}
    cid = workspace.create_case("real", PREFIX + "case", "pay", facts)
    path = f"/app/cases/{cid}"
    client.post(path + "/assess")
    client.post(path + "/correct", data={"pay_basis": "weekly", "pay_amount": "900"})
    client.post(path + "/assess")
    history = workspace.load_findings_history("real", cid)
    for (_, run), basis in zip(history, ("monthly", "weekly"), strict=True):
        wage = next(f for f in run if f["rule_id"] == "pay:nmw_minimum_wage")
        assert wage["status"] == "supported_finding" and "R30.00" in wage["explanation_plain"]
        assert basis in wage["inputs"]["formula"] and "30" in wage["inputs"]["formula"]


@pytest.mark.parametrize("mode", ["real", "demo"])
@pytest.mark.parametrize("assessed", [False, True])
def test_dashboard_corrections(client, monkeypatch, mode, assessed):
    monkeypatch.setattr(workspace, "DEMO_CASES", [])
    q = "?demo=1" if mode == "demo" else ""
    cid = workspace.create_case(mode, PREFIX + "case", "incident", {"allegation": PREFIX + "late"})
    case = f"/app/cases/{cid}/"

    def overview():
        return client.get("/app" + q).text

    if not assessed:
        assert '—</div><div class="l">Corrected cases' in overview()
        assert "0 of 0 assessed" in overview()
        return
    client.post(case + "assess" + q)
    client.post(case + "close" + q)
    closed = overview()
    assert '0</div><div class="l">Active cases' in closed and "1 supplied in scope" in closed
    assert '0</div><div class="l">Median admin' in closed and "closed cases only, n=1" in closed
    assert "0 of 1 assessed" in closed
    reopened = client.post(case + "close" + q)
    revision = re.search(r'name="case_revision" value="([^"]+)"', reopened.text)[1]
    client.post(case + "correct" + q, data={"case_revision": revision, "admin_label": PREFIX + "shelf", "allegation": PREFIX + "late"})
    client.post(case + "assess" + q)
    assert "closed cases only, n=0" in overview() and "0 of 1 assessed" in overview()
    workspace.create_case(mode, PREFIX + "other", "incident", {})
    assert client.post(case + "correct" + q, data={
        "case_revision": revision, "employee_response": PREFIX + "response"}).status_code == 200
    client.post(case + "assess" + q)
    assert "1 of 1 assessed" in overview()


@pytest.mark.parametrize("ext,data,mime,warning", [
    ("txt", b"", "text/plain", "empty input"),
    ("pdf", PREFIX.encode(), "application/pdf", "does not match detected"),
    ("pdf", PREFIX.encode(), "text/plain", "extension"),
])
def test_upload_warning(client, ext, data, mime, warning):
    cid = workspace.create_case("real", PREFIX + "case", "incident", {})
    url = f"/app/cases/{cid}"
    response = client.post(url + "/evidence", files={"file": (PREFIX + "file." + ext, data, mime)})
    assert response.history[0].status_code == 303
    assert "Extraction warning" in response.text and warning in response.text
    if not data:
        assert "Pagination unavailable" in client.post(url + "/bundle").text


@pytest.mark.parametrize("mixed", [False, True])
def test_reports_missing_selection(client, mixed):
    cid = workspace.create_case("real", PREFIX + "case", "incident", {})
    missing = PREFIX + "deleted"
    ids = [missing]
    if mixed:
        client.post(f"/app/cases/{cid}/evidence", files={"file": (PREFIX + "note.txt", PREFIX.encode())})
        ids.append(workspace._bundle_evidence("real", cid)[0]["id"])
    response = client.post("/app/reports/bundle", data={"case_id": cid, "exhibit": ids})
    assert response.status_code == 400 and missing in response.text
    assert "bundle_sha256" not in response.text


def test_reports_pdf_index(client):
    from pypdf import PdfReader, PdfWriter

    cid = workspace.create_case("real", PREFIX + "case", "incident", {})
    for count in (3, 2):
        doc, stream = PdfWriter(), io.BytesIO()
        for _ in range(count):
            doc.add_blank_page(width=200, height=200)
        doc.write(stream)
        client.post(f"/app/cases/{cid}/evidence", files={"file": (PREFIX + "pages.pdf", stream.getvalue())})
    ids = [e["id"] for e in workspace._bundle_evidence("real", cid)]
    response = client.post("/app/reports/bundle", data={"case_id": cid, "fmt": "pdf", "exhibit": ids})
    text = "".join(page.extract_text() for page in PdfReader(io.BytesIO(response.content)).pages)
    assert "<" not in text and ">" not in text
    for row, span in zip(workspace._bundle_evidence("real", cid), ("1-3", "4-5"), strict=True):
        assert "Exhibit " + row["id"][:8] in text
        assert row["sha256"] in text and "pages " + span in text


@pytest.mark.parametrize("fmt", ["txt", "pdf"])
def test_reports_only_include_checked_exhibits(client, fmt):
    from pypdf import PdfReader

    cid = workspace.create_case("real", PREFIX + "case", "incident", {})
    for name in ("first", "second"):
        client.post(f"/app/cases/{cid}/evidence", files={"file": (name + ".txt", (PREFIX + name).encode())})
    rows = workspace._bundle_evidence("real", cid)
    assert len(rows) == 2
    for count in (0, 1, 2):
        ids = [row["id"] for row in rows[:count]]
        response = client.post("/app/reports/bundle", data={"case_id": cid, "fmt": fmt, "exhibit": ids})
        assert response.status_code == 200
        text = response.text if fmt == "txt" else "".join(
            page.extract_text() for page in PdfReader(io.BytesIO(response.content)).pages)
        assert ("No exhibits" in text) == (count == 0)
        for row in rows:
            assert (row["sha256"] in text) == (row["id"] in ids)
            assert (row["id"] in text) == (row["id"] in ids)


def test_grievance_case_export(client):
    note = PREFIX + "restricted"
    cid = workspace.create_case("real", PREFIX + "case", "grievance",
                                {"category": "harassment", "notes": note})
    url = f"/app/cases/{cid}"
    client.post(url + "/evidence", files={"file": (PREFIX + "note.txt", note.encode())})
    denied = client.post(url + "/bundle")
    assert denied.status_code == 400 and note not in denied.text
    for page, action in [(url, url + "/bundle"), ("/app/reports?case_id=" + cid, "/app/reports/bundle")]:
        form = client.get(page).text.split(f'action="{action}"', 1)[1].split("</form>", 1)[0]
        assert 'name="confirm_grievance" value="yes"' in form
        fields = {"case_id": cid, "confirm_grievance": "yes"}
        if action == "/app/reports/bundle":
            fields["exhibit"] = workspace._bundle_evidence("real", cid)[0]["id"]
        allowed = client.post(action, data=fields)
        assert allowed.status_code == 200 and "Exhibit " in allowed.text
        assert note not in allowed.text


def test_ccma_holiday_workspace(client):
    facts = {"event_date": "2026-11-25", "forum_question": "ccma", "referral_type": "dismissal"}
    incomplete = client.post("/app/ccma", data=facts)
    assert "2026-12-28" not in incomplete.text and "No deadline" in incomplete.text
    facts.update(disputed_trigger="no", service_date="2026-11-26")
    cid = workspace.create_case("real", PREFIX + "case", "ccma", facts)
    assert "proclaimed" in client.get(f"/app/cases/{cid}").text
    client.post(f"/app/cases/{cid}/assess")
    for text in (client.post("/app/ccma", data=facts).text, client.get(f"/app/cases/{cid}").text):
        assert "2026-12-28" in text and "TENTATIVE" in text
        assert "movable" in text and "proclaimed" in text and "unverified" in text
        assert "manual review" in text.lower()


def test_ccma_holiday_calendar():
    from datetime import date
    from app.rules.ccma_dates import roll_forward

    assert roll_forward(date(2026, 12, 25)) == date(2026, 12, 28)
    assert roll_forward(date(2026, 8, 9)) == date(2026, 8, 11)
    assert roll_forward(date(2026, 12, 25), [date(2026, 12, 28)]) == date(2026, 12, 29)


@pytest.mark.parametrize("tool", [False, True])
def test_stored_challenger_evidence(client, tool):
    facts = {
        "allegation": PREFIX + "late",
        "statements": [{"statement_id": PREFIX + answer, "event_date": "2026-10-01",
                        "hearsay": True, "facts": {"present": answer}} for answer in ("yes", "no")],
        "employer_evidence": [{"evidence_id": PREFIX + "report", "kind": "hearsay"}],
        "employee_evidence": [],
    }
    cid = workspace.create_case("real", PREFIX + "incident", "incident", facts)
    for _ in range(2):
        if tool:
            client.post("/app/challenge", data={"case_id": cid, "allegation": facts["allegation"]})
        else:
            client.post(f"/app/cases/{cid}/assess")
        statuses = {f["rule_id"]: f["status"] for f in workspace.load_latest_findings("real", cid)}
        keys = ("CHA_STATEMENT_CONTRADICTIONS", "CHA_HEARSAY_ONLY", "CHA_ONE_SIDED_RECORD")
        assert [statuses[key] for key in keys] == ["potential_concern"] * 3
    assert len(workspace.load_findings_history("real", cid)) == 2


@pytest.mark.parametrize("checked", [False, True])
def test_challenger_investigator_checkbox(client, checked):
    data = {"allegation": PREFIX + "roster discrepancy"}
    if checked:
        data["investigator_same_as_reporter"] = "yes"

    response = client.post("/app/challenge", data=data)
    assert response.status_code == 200
    row = next(row for row in response.text.split("<tr>")
               if "CHA_INVESTIGATOR_CONFLICT" in row)
    if checked:
        assert "Possible concern" in row
        assert "Investigator also reported the allegation" in row
    else:
        assert "Unknown" in row


def test_studio_restricts_grievance_preview_and_downloads(client):
    cid = workspace.create_case("real", "Confidential-G418", "grievance",
                                {"category": "harassment", "complainant_ref": "G418"})
    fields = {"case_id": cid, "template": "counselling_memo", "employee_ref": "G418",
              "subject": "Confidential-G418", "date": "2026-06-15"}
    page = client.get("/app/documents", params={"case_id": cid})
    assert "grievance_acknowledgement" in page.text and "counselling_memo" not in page.text
    for fmt in (None, "docx", "pdf"):
        url = "/app/documents/download" if fmt else "/app/documents"
        denied = client.post(url, data={**fields, "fmt": fmt} if fmt else fields)
        assert denied.status_code == 400 and "G418" not in denied.text
        assert "content-disposition" not in denied.headers
    assert not workspace.get_case("real", cid)["facts"].get("draft_history")
    fields["template"] = "grievance_acknowledgement"
    assert client.post("/app/documents", data=fields).status_code == 200
    assert "attachment" in client.post("/app/documents/download", data=fields).headers["content-disposition"]


def test_studio_counselling_form_reaches_downloads(client):
    from docx import Document
    from pypdf import PdfReader

    employee = PREFIX + "René van der Merwe"
    topic = PREFIX + "roster review"
    fields = {"template": "counselling_memo", "employee_ref": employee,
              "subject": topic, "date": "2026-11-25"}
    preview = client.post("/app/documents", data=fields)
    assert preview.status_code == 200
    draft_html = preview.text.split('<form method="post" action="/app/documents/download">')[0]
    assert all(value in draft_html for value in (employee, topic, "2026-11-25"))
    docx = client.post("/app/documents/download", data={**fields, "fmt": "docx"})
    pdf = client.post("/app/documents/download", data={**fields, "fmt": "pdf"})
    doc_text = "\n".join(p.text for p in Document(io.BytesIO(docx.content)).paragraphs)
    pdf_text = "\n".join(p.extract_text() for p in PdfReader(io.BytesIO(pdf.content)).pages)
    for content in (doc_text, pdf_text):
        assert all(value in content for value in (employee, topic, "2026-11-25"))
