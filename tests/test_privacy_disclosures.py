"""F13 behavioural regression tests: verify privacy and governance disclosures
match actual single-user, metadata, lock, audit, backup and guided transport behaviour."""
from pathlib import Path
import sqlite3

from fastapi.testclient import TestClient
import pytest

from app.main import app
from app.ui import workspace as ws

CANARY = "FICT-PRIVACY-CANARY-33901"


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("LS_DB", str(tmp_path / "personal.db"))
    monkeypatch.setenv("LS_DEMO_DB", str(tmp_path / "demo.db"))
    monkeypatch.setattr(ws, "DEMO_CASES", [])
    ws._vaults.clear()
    ws._stores.clear()
    with TestClient(app, follow_redirects=False) as http:
        yield http


def test_ui_disclosures_forbid_unlock_exception_and_fake_confidentiality(client):
    pages = {
        path: client.get(path)
        for path in (
            "/",
            "/guided",
            "/guided/incident",
            "/guided/journey/grievance_raise",
            "/guided/journey/harassment",
            "/app?demo=1",
            "/app/grievances?demo=1",
            "/app/settings",
            "/app/sources",
        )
    }
    forbidden = (
        "unless you unlock",
        "your vault (real records)",
        "only random ids",
        "stores no records in plaintext",
        "restricted visibility",
        "confidential handling",
        "docs/security/",
    )
    for path, resp in pages.items():
        assert resp.status_code == 200, path
        low = resp.text.lower()
        for phrase in forbidden:
            assert phrase not in low, f"{phrase!r} leaked on {path}"

    for path in ("/", "/guided", "/guided/journey/grievance_raise", "/app?demo=1", "/app/settings"):
        low = pages[path].text.lower()
        assert "synthetic data only, even after unlocking" in low, path
    assert "no role-based access controls" in pages["/app?demo=1"].text.lower()
    assert "without role-based access controls" in pages["/guided"].text.lower()
    assert "no role-based access controls" in pages["/app/settings"].text.lower()
    assert "professional legal validation is outstanding" in pages["/"].text.lower()
    assert "no production use" in pages["/"].text.lower()
    assert "use fictional names or roles only" in pages["/guided/incident"].text.lower()
    g_low = pages["/guided/journey/harassment"].text.lower()
    assert "anyone using an open workspace can see its grievances" in g_low
    assert "forms expire after 30 minutes or restart" in g_low
    assert "your browser may retain answers" in g_low
    assert "metadata is visible" in g_low

    # Walk harassment journey to result page to verify private-reporting and save disclosures.
    import re
    p = pages["/guided/journey/harassment"]
    for vals in (
        {"immediate_safety": "no", "grievance_category": "harassment", "description": "Fictional note"},
        {"complainant_ref": "EMP-416", "respondent_ref": "EMP-417", "conflict": "Line manager"},
    ):
        state = re.search('name="state" value="([^"]+)"', p.text)[1]
        step = re.search('name="step" value="([0-9]+)"', p.text)[1]
        p = client.post("/guided/journey/harassment", data=dict(state=state, step=step, action="next", **vals))
    assert "sensitive flag does not limit access" in p.text.lower() or "review your answers" in p.text.lower()
    state = re.search('name="state" value="([^"]+)"', p.text)[1]
    step = re.search('name="step" value="([0-9]+)"', p.text)[1]
    res = client.post("/guided/journey/harassment", data=dict(state=state, step=step, action="assess"))
    res_low = res.text.lower()
    assert "prioritise safety. this prototype cannot provide private reporting." in res_low
    assert "personal vault (synthetic only, unlock in settings first)" in res_low

    # Grievance intake discloses no RBAC and appears in the ordinary open case list.
    assert 'name="confidential"' not in pages["/app/grievances?demo=1"].text
    assert "sensitive flag only" in pages["/app/grievances?demo=1"].text.lower()
    submitted = client.post(
        "/app/grievances?demo=1",
        data={
            "category": "harassment",
            "complainant_ref": "EMP-416",
            "respondent_ref": "EMP-417",
            "conflict_of_interest": "Line manager",
            "immediate_safety": "no",
        },
    )
    assert submitted.status_code == 200
    low_sub = submitted.text.lower()
    assert "sensitive flag only, visible in the ordinary case list" in low_sub
    assert "restricted visibility" not in low_sub

    case_list = client.get("/app/cases?demo=1")
    assert case_list.status_code == 200
    assert "Grievance (sensitive)" in case_list.text
    cid = ws.list_cases("demo")[0]["id"]
    case_page = client.get(f"/app/cases/{cid}?demo=1")
    assert case_page.status_code == 200
    assert "visible to anyone using this open workspace" in case_page.text.lower()
    assert "assessment snapshots only" in case_page.text.lower()


def test_settings_disclosures_match_locked_database_and_backup_behaviour(client):
    r_create = client.post(
        "/app/settings/create",
        data={"new_password": "synthetic-pw-99", "confirm_password": "synthetic-pw-99"},
    )
    assert r_create.status_code == 303
    r_case = client.post(
        "/app/cases",
        data={
            "kind": "grievance",
            "title": f"Grievance {CANARY}",
            "category": "harassment",
            "complainant_ref": "EMP-901",
            "respondent_ref": "EMP-902",
            "conflict_of_interest": "Line manager",
            "immediate_safety": "no",
        },
    )
    assert r_case.status_code == 303
    cid = r_case.headers["location"].split("/")[-1]
    assert client.post(f"/app/cases/{cid}/assess").status_code == 303
    assert client.post(
        f"/app/cases/{cid}/evidence",
        files={"file": ("note.txt", f"Exhibit {CANARY}", "text/plain")},
    ).status_code == 303
    assert client.post(
        f"/app/cases/{cid}/tasks/add",
        data={"title": f"Task {CANARY}"},
    ).status_code == 303
    assert client.post(
        f"/app/cases/{cid}/document",
        data={"template": "grievance_acknowledgement"},
    ).status_code == 200

    # Lock the personal vault.
    assert client.post("/app/settings/lock").status_code == 303
    locked_dash = client.get("/app")
    locked_cases = client.get("/app/cases")
    assert "vault is locked" in locked_dash.text.lower()
    assert "vault is locked" in locked_cases.text.lower()
    assert CANARY not in locked_dash.text and CANARY not in locked_cases.text

    # Inspect raw database bytes and plaintext metadata while locked.
    db_path = Path(ws._paths("real"))
    assert CANARY.encode() not in db_path.read_bytes()
    with sqlite3.connect(db_path) as conn:
        conn.row_factory = sqlite3.Row
        case_row = dict(conn.execute("SELECT * FROM cases WHERE id=?", (cid,)).fetchone())
        ev_row = dict(conn.execute("SELECT * FROM evidence WHERE case_id=?", (cid,)).fetchone())
        finding_row = dict(conn.execute("SELECT * FROM findings WHERE case_id=?", (cid,)).fetchone())
        audit_rows = [dict(r) for r in conn.execute("SELECT * FROM audit_events ORDER BY rowid")]
        meta_keys = {r["key"] for r in conn.execute("SELECT key FROM meta")}
    # Settings screen must disclose all observed boundaries accurately.
    settings_low = client.get("/app/settings").text.lower()
    for required in (
        "personal vault (synthetic data only)",
        "synthetic data only, even after unlocking",
        "no role-based access controls",
        "cannot hide pages already displayed",
        "plaintext metadata includes ids, workspace, case type, status, sensitivity",
        "page count",
        "even while the vault is locked",
        "even while locked",
        "keep both passwords",
        "temporary copy and discards it",
        "cannot recover a password or install a backup",
        "since milestone 2",
        "no backfill or verified user identity",
        "reads, drafts, exports and failed attempts are outside this log",
        "cannot prevent rewriting",
        "guided answers travel in post bodies",
        "browsers may retain them",
        "no popia certification",
        "docs/security_summary.md",
    ):
        assert required in settings_low, f"Missing settings disclosure: {required}"

    # Verify disclosed plaintext metadata and prospective audit rows match the locked DB.
    assert case_row["org_id"] == "real" and case_row["kind"] == "grievance"
    assert case_row["status"] == "open" and case_row["sensitive"] == 1
    assert ev_row["content_type"] == "text/plain" and ev_row["page_count"] == 1 and ev_row["size_bytes"] > 0
    assert finding_row["rule_id"] == "bundle" and finding_row["rule_version"] == "ws/1"
    assert [r["action"] for r in audit_rows] == [
        "case.created", "case.assessed", "evidence.added", "task.added"
    ]
    assert {"schema_version", "vault_salt_hex", "vault_kdf_params_json"} <= meta_keys

    # Backup download works even while locked, and restore validation discards temporary copy.
    backup = client.post("/app/settings/backup", data={"backup_password": "backup-pw-99"})
    assert backup.status_code == 200 and len(backup.content) > 100
    assert CANARY.encode() not in backup.content
    validated = client.post(
        "/app/settings/restore-validated",
        data={"restore_password": "backup-pw-99"},
        files={"backup_file": ("vault.enc", backup.content, "application/octet-stream")},
    )
    assert validated.status_code == 200
    assert "temporary copy was discarded" in validated.text.lower()
    assert "live vault is unchanged" in validated.text.lower()


def test_docs_and_source_comments_reconcile_privacy_and_governance_boundaries():
    active_docs = [
        "README.md",
        "docs/SECURITY_SUMMARY.md",
        "docs/CONTRACTS.md",
        "docs/ARCHITECTURE.md",
        "docs/DEMO_STORIES.md",
        "docs/DEMO_INSTRUCTIONS.md",
        "docs/USER_MANUAL_GUIDED.md",
        "docs/USER_MANUAL_PROFESSIONAL.md",
        "docs/KNOWN_LIMITATIONS.md",
        "app/vault/README.md",
    ]
    source_files = [
        "app/core/store.py",
        "app/core/security.py",
        "app/core/audit.py",
        "app/vault/vault.py",
        "app/main.py",
    ]
    forbidden = (
        "unless you unlock",
        "only random ids",
        "stores no records in plaintext",
        "cross-origin posts rejected",
        "docs/security/",
        "your vault (real records)",
        "your real vault",
    )
    for rel in active_docs + source_files:
        text = Path(rel).read_text(encoding="utf-8").lower()
        for bad in forbidden:
            assert bad not in text, f"{bad!r} still present in {rel}"

    sec = " ".join(Path("docs/SECURITY_SUMMARY.md").read_text(encoding="utf-8").lower().split())
    for required in (
        "synthetic data only, even after unlocking",
        "no multi-user",
        "page_count",
        "audit_events",
        "prospective",
        "prefix truncation",
        "post /app/cases",
        "temporary copy",
        "post form bodies",
        "professional legal validation",
        "not production-ready",
    ):
        assert required in sec, f"Missing docs/SECURITY_SUMMARY.md disclosure: {required}"

    readme = " ".join(Path("README.md").read_text(encoding="utf-8").lower().split())
    assert "synthetic data only, even after unlocking" in readme
    assert "not production-ready" in readme
    assert "professional legal validation is outstanding" in readme
