import sqlite3

from app.core.store import Store


def test_store_creates_schema_and_rejects_injection(tmp_path):
    s = Store(str(tmp_path / "t.db"))
    rows = s.query("SELECT value FROM meta WHERE key='schema_version'")
    assert rows[0]["value"] == "1"
    # Parameterized access: malicious string is data, not SQL.
    s.execute("INSERT INTO organisations(id,name_enc,created_at) VALUES(?,?,?)",
              ("x'; DROP TABLE organisations;--", b"enc", "2026-12-15"))
    assert len(s.query("SELECT id FROM organisations")) == 1
    s.close()
    # Reopen persists (restart persistence requirement, metadata layer).
    s2 = Store(str(tmp_path / "t.db"))
    assert len(s2.query("SELECT id FROM organisations")) == 1
    s2.close()
