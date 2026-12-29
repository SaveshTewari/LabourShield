"""Synthetic form navigation, with no answer-bearing URLs or shared drafts."""
import re
from urllib.parse import urlsplit

from fastapi.testclient import TestClient
import pytest

from app.main import app
from app.ui import wflow, workspace as ws

PATH = "/guided/journey/grievance_raise"
A = "FICT-CRANE-654782"
B = "FICT-ORCHID-257411"


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("LS_DEMO_DB", str(tmp_path / "demo.db"))
    monkeypatch.setenv("LS_DB", str(tmp_path / "personal.db"))
    monkeypatch.setattr(ws, "DEMO_CASES", [])
    with TestClient(app, follow_redirects=False) as http:
        yield http


def hidden(page):
    return re.search('name="state" value="([^"]+)"', page.text)[1]


def send(client, page, action="next", **values):
    step = re.search('name="step" value="([0-9]+)"', page.text)[1]
    return client.post(PATH, data=dict(state=hidden(page), step=step, action=action, **values))


def review(client, value):
    p = send(client, client.get(PATH), description=value, grievance_category="harassment")
    p = send(client, p, outcome_wanted="sample")
    p = send(client, p, complainant_ref="EMP-416")
    assert value in p.text and "review your answers" in p.text
    return p


def test_change_uses_one_post_body_and_independent_snapshots(client):
    a, b = review(client, A), review(client, B)
    assert "state=" not in a.text and 'value="change:0"' in a.text
    assert a.text.count('name="state"') == 1
    assert a.headers["cache-control"] == "no-store"
    assert a.headers["referrer-policy"] == "no-referrer"
    assert all(not urlsplit(t).query for t in re.findall(r'(?:href|action)="([^"]+)"', a.text))
    p = send(client, a, "change:0")
    assert A in p.text and B not in p.text
    p = send(client, p, description=A + "-edit", grievance_category="harassment")
    p = send(client, send(client, p, outcome_wanted="second"), complainant_ref="EMP-416")
    p = send(client, p, "change:1")
    assert 'value="second"' in p.text
    p = send(client, send(client, p, outcome_wanted="final"), complainant_ref="EMP-416")
    assert A + "-edit" in p.text and "final" in p.text and B not in p.text
    other = send(client, b, "change:0")
    assert B in other.text and A not in other.text
    assert ws.list_cases("demo") == []


def test_bad_or_expired_state_is_never_saved(client, monkeypatch):
    p = review(client, A)
    assert client.get(PATH + "?step=bad&state=x").status_code == 400
    for value in ("", "e30=", "!", hidden(p) + "!"):
        assert client.post(PATH, data={"state": value}).status_code == 400
    for action in ("change:-1", "change:3", "change:invalid"):
        assert send(client, p, action).status_code == 400
    assert client.post("/guided/journey/harassment", data={"state": hidden(p)}).status_code == 400
    now = wflow.monotonic()
    monkeypatch.setattr(wflow, "monotonic", lambda: now + 1801)
    assert send(client, p, "change:0").status_code == 400
    assert client.post(PATH + "/save", data={"state": hidden(p)}).status_code == 400
    monkeypatch.setattr(wflow, "monotonic", lambda: now)
    monkeypatch.setattr(wflow, "_PROCESS", "restarted")
    assert send(client, p, "assess").status_code == 400
    assert ws.list_cases("demo") == []


def test_explicit_destination_and_redirection(client):
    result = send(client, review(client, A), "assess")
    def save(mode):
        return client.post(PATH + "/save", data={"state": hidden(result), "save_mode": mode})
    assert save("invalid").status_code == 400
    assert "vault is locked" in save("real").text
    assert ws.list_cases("demo") == [] and ws.list_cases("real") == []
    for mode, suffix in (("demo", r"\?demo=1"), ("real", "")):
        if mode == "real":
            ws._vault(mode).unlock("fictional-passphrase")
        saved = save(mode)
        assert saved.status_code == 303
        assert re.fullmatch(r"/app/cases/[a-f0-9]{32}" + suffix, saved.headers["location"])
        assert len(ws.list_cases(mode)) == 1
        assert [r["action"] for r in ws._store(mode).query("SELECT action FROM audit_events ORDER BY rowid")] == [
            "case.created", "case.assessed"]
