"""F09. Compete with the HTTP request through a separate SQLite connection."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
import json
import sqlite3
from threading import Event

from fastapi.testclient import TestClient
import pytest

from app.core.audit import verify_chain
from app.main import app
from app.ui import wflow, workspace as ws


@pytest.fixture
def client(tmp_path, monkeypatch):
    db = str(tmp_path / "personal.db")
    monkeypatch.setenv("LS_DB", db)
    monkeypatch.setenv("LS_DEMO_DB", str(tmp_path / "demo.db"))
    with TestClient(app, follow_redirects=False, raise_server_exceptions=False) as http:
        password = "Synthetic-F09-123"
        assert http.post("/app/settings/create", data={
            "new_password": password, "confirm_password": password}).status_code == 303
        ws._store("real")
        yield http
    ws._stores.pop(db).close()
    ws._vaults.pop(db).close()


def snapshot():
    with closing(sqlite3.connect(ws._paths("real"))) as reader:
        reader.row_factory = sqlite3.Row
        return {table: [dict(r) for r in reader.execute(f"SELECT * FROM {table} ORDER BY rowid")]
                for table in ("cases", "findings", "audit_events")}


def create(client):
    response = client.post("/app/cases", data={"title": "Synthetic incident", "kind": "incident"})
    assert response.status_code == 303
    return response.headers["location"].split("/")[-1]


def assess(client, cid):
    before = snapshot()
    assert client.post(f"/app/cases/{cid}/assess").status_code == 303
    after = snapshot()
    assert after["cases"] == before["cases"]
    assert after["findings"][:-1] == before["findings"]
    assert after["audit_events"][:-1] == before["audit_events"]
    bundle, event = after["findings"][-1], after["audit_events"][-1]
    assert bundle["case_id"] == cid and ws.load_latest_findings("real", cid)
    prior = any(r["case_id"] == cid for r in before["findings"])
    assert event["action"] == ("case.reassessed" if prior else "case.assessed")
    assert event["subject_id"] == cid + "/" + bundle["id"]
    assert verify_chain(after["audit_events"])


def test_missing_case_rejected_by_route_and_storage(client):
    before = snapshot()
    response = client.post("/app/cases/absent/assess")
    assert response.status_code == 400
    assert snapshot() == before
    with pytest.raises(ValueError):
        ws.save_findings("real", "absent", [])
    assert snapshot() == before
    assert not ws._store("real")._conn.in_transaction
    assess(client, create(client))


def test_assess_and_reassess_rejecting_a_stale_snapshot(client):
    cid = create(client)
    assess(client, cid)
    old = ws.get_case("real", cid)
    assert client.post(f"/app/cases/{cid}/correct", data={
        "employee_response": "Synthetic correction"}).status_code == 303
    before = snapshot()
    with pytest.raises(ValueError):
        ws.assess_case("real", cid, old)
    assert snapshot() == before
    assess(client, cid)
    assert len(ws.load_findings_history("real", cid)) == 2


@pytest.mark.parametrize("prior", [False, True], ids=["first", "repeat"])
@pytest.mark.parametrize("operation", ["delete", "edit", "attach"])
def test_competing_writer(client, prior, operation):
    cid = create(client)
    if prior:
        assess(client, cid)
    before = snapshot()
    path, data = f"/app/cases/{cid}/assess", {}
    if operation == "attach":
        path, data = "/app/dismissal", {"case_id": cid, "exceptional_circumstances": "yes"}

    # The handler can read the old committed case until the blocker commits.
    conn = ws._store("real")._conn
    waiting = Event()
    with ThreadPoolExecutor(1) as pool, closing(sqlite3.connect(ws._paths("real"))) as writer:
        writer.execute("BEGIN IMMEDIATE")
        if operation == "edit":
            payload = ws.get_case("real", cid)
            payload["facts"]["employee_response"] = "Fictional new information"
            nonce, ct = ws._vault("real").encrypt_record(
                json.dumps(payload).encode(), ws._case_ctx("real", cid))
            writer.execute("UPDATE cases SET payload_enc=?,payload_nonce=? WHERE id=?", (ct, nonce, cid))
        else:
            writer.execute("DELETE FROM cases WHERE id=?", (cid,))
        assert snapshot() == before
        conn.set_trace_callback(lambda sql: waiting.set() if sql == "BEGIN IMMEDIATE" else None)
        try:
            request = pool.submit(client.post, path, data=data)
            assert waiting.wait(5) and not request.done()
            writer.commit()
            response = request.result(timeout=10)
        finally:
            writer.rollback()
            conn.set_trace_callback(None)

    after = snapshot()
    assert after["findings"] == before["findings"]
    assert after["audit_events"] == before["audit_events"]
    assert verify_chain(after["audit_events"]) and not conn.in_transaction
    if operation == "attach":
        assert response.status_code == 200  # Standalone results remain available.
        assert "findings were not saved" in response.text.lower()
    else:
        assert response.status_code == 409
        assert "Assessment not saved" in response.text and 'href="/app/cases"' in response.text
    if operation == "edit":
        assert ws.get_case("real", cid) == payload
        assess(client, cid)
    else:
        assert after["cases"] == []
        assess(client, create(client))


@pytest.mark.parametrize("table", ["findings", "audit_events"])
@pytest.mark.parametrize("prior", [False, True], ids=["first", "repeat"])
def test_failed_write_rolls_back_and_allows_retry(client, table, prior):
    cid = create(client)
    if prior:
        assess(client, cid)
    before = snapshot()
    store = ws._store("real")
    store.execute(f"CREATE TEMP TRIGGER refuse BEFORE INSERT ON {table} BEGIN SELECT RAISE(IGNORE); END")
    response = client.post(f"/app/cases/{cid}/assess")
    assert response.status_code == 500
    assert snapshot() == before and verify_chain(before["audit_events"])
    assert not store._conn.in_transaction
    store.execute("DROP TRIGGER refuse")
    assess(client, cid)


@pytest.mark.parametrize("guided", [False, True], ids=["professional", "guided"])
def test_case_removed_between_intake_and_first_assessment(client, guided):
    # These two commits are intentionally separate. Delete after case.created
    # commits, just before SQLite takes the lock for the assessment.
    removed = []

    def remove_at_begin(sql):
        if sql == "BEGIN IMMEDIATE":
            with closing(sqlite3.connect(ws._paths("real"))) as writer:
                cid, = writer.execute("SELECT id FROM cases").fetchone()
                writer.execute("DELETE FROM cases WHERE id=?", (cid,))
                writer.commit()
                removed.append(cid)

    path, data = "/app/grievances", {"category": "general", "complainant_ref": "Fictional"}
    if guided:
        path = "/guided/journey/grievance_raise/save"
        data = {"save_mode": "real", "state": wflow._encode(
            "grievance_raise", {"answers": {"description": "Fictional"}})}
    conn = ws._store("real")._conn
    conn.set_trace_callback(remove_at_begin)
    try:
        response = client.post(path, data=data)
    finally:
        conn.set_trace_callback(None)
    after = snapshot()
    assert len(removed) == 1 and not after["cases"] and not after["findings"]
    assert [(e["action"], e["subject_id"]) for e in after["audit_events"]] == [
        ("case.created", removed[0])]
    assert verify_chain(after["audit_events"]) and not conn.in_transaction
    assert response.status_code == 409 and "Assessment not saved" in response.text
