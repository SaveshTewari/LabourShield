"""Audit contract at the HTTP boundary and through a separate SQLite reader."""
from datetime import datetime
import sqlite3

from fastapi.testclient import TestClient
import pytest

from app.core.audit import verify_chain
from app.main import app
from app.ui import workspace as ws


SECRET = "fictional-pearl-77615"
DEMO = "?demo=1"


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("LS_DEMO_DB", str(tmp_path / "demo.db"))
    monkeypatch.setenv("LS_DB", str(tmp_path / "personal.db"))
    monkeypatch.setattr(ws, "DEMO_CASES", [])
    with TestClient(app, follow_redirects=False, raise_server_exceptions=False) as http:
        yield http


def rows(table):
    with sqlite3.connect(ws._paths("demo")) as conn:
        conn.row_factory = sqlite3.Row
        return [dict(r) for r in conn.execute(f"SELECT * FROM {table} ORDER BY rowid")]


def snapshot():
    return {t: rows(t) for t in ("cases", "findings", "audit_events", "evidence")}


def post(client, path, **fields):
    response = client.post("/app/cases" + path + DEMO, data=fields)
    assert response.status_code == 303
    return response.headers["location"].split("?")[0].split("/")[-1]


def test_actual_chain_and_tampering(client):
    cid = post(client, "", kind="incident", title=SECRET)
    path = "/" + cid
    post(client, path + "/assess")
    first = rows("findings")[0]
    post(client, path + "/correct", employee_response=SECRET)
    post(client, path + "/assess")
    assert rows("findings")[0] == first
    result = client.post("/app/cases" + path + "/evidence" + DEMO,
                         files={"file": ("fiction.pdf", SECRET, "text/plain")})
    assert result.status_code == 303
    post(client, path + "/tasks/add", title=SECRET)
    tid = ws.get_case("demo", cid)["facts"]["tasks"][0]["id"]
    for _ in range(2):
        post(client, path + f"/tasks/{tid}/toggle", note=SECRET)
    post(client, path + "/close")
    # Drop every application handle. Reopening must continue the persisted chain.
    db = ws._paths("demo")
    ws._stores.pop(db).close()
    ws._vaults.pop(db).close()
    post(client, path + "/close")
    assert ws.get_case("demo", cid)["status"] == "open"
    events = rows("audit_events")
    assert [e["action"] for e in events] == [
        "case.created", "case.assessed", "case.corrected", "case.reassessed",
        "evidence.added", "task.added", "task.completed", "task.reopened", "case.closed", "case.reopened"]
    links = [None, first["id"], None, rows("findings")[1]["id"], rows("evidence")[0]["id"],
             tid, tid, tid, None, None]
    assert [e["subject_id"] for e in events] == [cid + ("/" + key if key else "") for key in links]
    assert all(e["actor"] == "local-app" and datetime.fromisoformat(e["created_at"]).tzinfo for e in events)
    assert SECRET not in repr(events)
    assert verify_chain(events)
    with sqlite3.connect(db) as conn:
        conn.execute("UPDATE audit_events SET action='edited' WHERE id=?", (events[2]["id"],))
    assert not verify_chain(rows("audit_events"))


def test_no_audit_or_mutation_on_noop_rejection_or_stale_input(client):
    cid = post(client, "", kind="incident", title=SECRET)
    path = "/app/cases/" + cid
    post(client, "/" + cid + "/tasks/add", title=SECRET)
    old = snapshot()
    assert client.post(path + "/correct" + DEMO, data={"case_revision": cid + ":0"}).status_code == 409
    assert client.post(path + "/correct" + DEMO, data={"extra": SECRET}).status_code == 400
    assert client.post(path + "/tasks/add" + DEMO, data={"title": ""}).status_code == 400
    assert client.post(path + "/evidence" + DEMO).status_code == 400
    assert client.post("/app/cases/absent/evidence" + DEMO, files={"file": ("x.txt", SECRET)}).status_code == 400
    assert client.post(path + "/correct" + DEMO).status_code == 200
    post(client, "/" + cid + "/tasks/add", title=SECRET)
    post(client, "/" + cid + "/tasks/absent/toggle", note=SECRET)
    assert snapshot() == old


def test_abort_and_silent_audit_failure_roll_back_business_writes(client):
    cid = post(client, "", kind="incident", title=SECRET)
    post(client, "/" + cid + "/tasks/add", title=SECRET)
    tid = ws.get_case("demo", cid)["facts"]["tasks"][0]["id"]
    before = snapshot()
    store = ws._store("demo")
    store.execute("""CREATE TRIGGER reject_audit BEFORE INSERT ON audit_events
                     BEGIN SELECT RAISE(ABORT,'fixture audit failure'); END""")
    for path, kwargs in [
        ("", {"data": {"title": SECRET}}), ("/assess", {}),
        ("/correct", {"data": {"employee_response": SECRET}}),
        ("/tasks/add", {"data": {"title": "second"}}),
        (f"/tasks/{tid}/toggle", {"data": {"note": SECRET}}), ("/close", {}),
        ("/evidence", {"files": {"file": ("synthetic.pdf", SECRET, "text/plain")}}),
    ]:
        url = "/app/cases" + ("/" + cid + path if path else "") + DEMO
        assert client.post(url, **kwargs).status_code == 500
        assert snapshot() == before and not store._conn.in_transaction
    store.execute("DROP TRIGGER reject_audit")
    store.execute("""CREATE TRIGGER ignore_audit BEFORE INSERT ON audit_events
                     BEGIN SELECT RAISE(IGNORE); END""")
    assert client.post("/app/cases/" + cid + "/assess" + DEMO).status_code == 500
    assert snapshot() == before
    store.execute("DROP TRIGGER ignore_audit")
    store.execute("""CREATE TRIGGER reject_record BEFORE INSERT ON findings
                     BEGIN SELECT RAISE(ABORT,'fixture record failure'); END""")
    assert client.post("/app/cases/" + cid + "/assess" + DEMO).status_code == 500
    assert snapshot() == before and verify_chain(rows("audit_events"))
