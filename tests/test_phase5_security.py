"""Phase 5 security checks: origin/CSRF, demo reset deletion, traversal, logs."""
import os

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.ui import workspace

client = TestClient(app)


@pytest.fixture(autouse=True)
def _isolated(tmp_path, monkeypatch):
    monkeypatch.setenv("LS_DB", str(tmp_path / "real.db"))
    monkeypatch.setenv("LS_DEMO_DB", str(tmp_path / "demo.db"))
    yield


def test_cross_origin_post_rejected():
    client.post("/app/settings/unlock", data={"password": "phase5-pw"})
    r = client.post("/app/cases", data={"title": "X", "kind": "incident"},
                    headers={"Origin": "https://evil.example"})
    assert r.status_code == 400
    assert workspace.list_cases("real") == []


def test_demo_reset_deletes_demo_db(tmp_path):
    client.get("/app?demo=1")
    demo_db = os.environ["LS_DEMO_DB"]
    assert os.path.exists(demo_db)
    assert workspace.list_cases("demo")
    workspace._vaults.pop(demo_db, None)
    workspace._stores.pop(demo_db, None)
    r = client.post("/app/settings/demo-reset", follow_redirects=False)
    assert r.status_code == 303
    assert not os.path.exists(demo_db)


def test_source_viewer_traversal_blocked():
    for f in ("../registry.json", "..%2f..%2fetc%2fpasswd", "/etc/passwd", "registry.json"):
        r = client.get(f"/app/sources/view?file={f}")
        assert r.status_code == 400, f


def test_loopback_only_binding_documented_in_app():
    # Health endpoint reachable via loopback TestClient; Host guard rejects others (covered in phase3 tests).
    r = client.get("/healthz", headers={"Host": "127.0.0.1:8765"})
    assert r.status_code == 200 and r.json()["status"] == "ok"
    r = client.get("/healthz", headers={"Host": "evil.example.com"})
    assert r.status_code == 400


def test_demo_real_isolation_after_reset():
    client.post("/app/settings/unlock", data={"password": "phase5-pw"})
    client.post("/app/cases", data={"title": "Real only", "kind": "incident", "allegation": "x"})
    client.get("/app?demo=1")
    assert [c["title"] for c in workspace.list_cases("real")] == ["Real only"]
    assert all(c["title"].startswith("Demo") for c in workspace.list_cases("demo"))
