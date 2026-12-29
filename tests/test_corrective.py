"""Synthetic regression cases from the targeted Milestone 1 acceptance review."""
import base64
from datetime import datetime
from decimal import Decimal, Inexact, localcontext
import re
from urllib.parse import urlencode

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.rules import ccma_dates, pay
from app.ui import case_facts
from app.ui import workspace as ws

NOTICE = dict(forum_question="ccma", referral_type="dismissal", event_date="2026-11-16",
              service_date="2026-11-17", disputed_trigger="no")
DATE = "2026-12-17"
DEMO = "?demo=1"


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("LS_DEMO_DB", str(tmp_path / "demo.db"))
    monkeypatch.setenv("LS_DB", str(tmp_path / "real.db"))
    monkeypatch.setattr(ws, "DEMO_CASES", [])
    with TestClient(app) as session:
        yield session
    for mode in ("demo", "real"):
        path = ws._paths(mode)
        if path in ws._stores:
            ws._stores.pop(path).close()
        if path in ws._vaults:
            ws._vaults.pop(path).close()


def revision(page):
    form = page.text.split('/correct?demo=1">')[1].split("</form>")[0]
    return dict(re.findall(r'type="hidden" name="([^"]+)" value="([^"]*)"', form))


def repeated(client, path, pairs):
    return client.post(path, content=urlencode(pairs), headers={"Content-Type": "application/x-www-form-urlencoded"})


def test_two_tabs_service_only_edit_cannot_revert_dispute(client):
    cid = ws.create_case("demo", "ZZ-NA-763", "ccma", NOTICE)
    path = f"/app/cases/{cid}"
    correct, assess = path + "/correct" + DEMO, path + "/assess" + DEMO
    first = client.post(assess)
    assert DATE in first.text
    tab_a, tab_b = revision(first), revision(client.get(path + DEMO))
    intentional = dict(NOTICE, **tab_a, disputed_trigger="yes")
    assert client.post(correct, data=intentional).status_code == 200
    assert DATE not in client.post(assess).text
    current = ws.get_case("demo", cid)
    history = ws.load_findings_history("demo", cid)
    assert len(history) == 2 and DATE in str(history[0]) and DATE not in str(history[1])
    assert current["version"] == 2 and current["facts"]["disputed_trigger"] == "yes"
    stale = dict(NOTICE, **tab_b, service_date="2026-11-18")
    for form in (stale, stale, intentional, NOTICE):
        response = client.post(correct, data=form)
        assert response.status_code == 409
        assert "Reload" in response.text and path + DEMO in response.text and DATE not in response.text
        assert ws.get_case("demo", cid) == current
        assert ws.load_findings_history("demo", cid) == history
        assert DATE not in client.get("/app" + DEMO).text
    page = client.get(path + DEMO)
    assert DATE not in page.text
    updated = dict(current["facts"], **revision(page), service_date="2026-11-18")
    assert client.post(correct, data=updated).status_code == 200
    assert client.post(correct, data=updated).status_code == 409
    saved = ws.get_case("demo", cid)
    assert saved["version"] == 3 and saved["corrections"][-1]["changes"] == {"service_date": "2026-11-18"}
    assert saved["facts"]["disputed_trigger"] == "yes"
    assert DATE not in client.post(assess).text
    assert ws.load_findings_history("demo", cid)[:2] == history


def test_correction_bound_to_one_case_and_revision(client):
    for kind, field, value in [
        ("ccma", "disputed_trigger", "yes"), ("incident", "allegation", "Synthetic A"),
        ("misconduct", "opportunity_to_respond", "no"), ("contract", "contract_text", "Synthetic B"),
        ("grievance", "category", "harassment"), ("pay", "pay_amount", "20"),
    ]:
        cid = ws.create_case("demo", "Synthetic case", kind, {})
        path = f"/app/cases/{cid}"
        correct = path + "/correct" + DEMO
        token = revision(client.get(path + DEMO))
        assert token.keys() == {"case_revision"}
        other = ws.create_case("demo", "Another case", kind, {})
        body = {**token, field: value}
        assert client.post(f"/app/cases/{other}/correct" + DEMO, data=body).status_code == 409
        assert repeated(client, correct, [*body.items(), *token.items()]).status_code == 400
        assert ws.get_case("demo", other)["version"] == ws.get_case("demo", cid)["version"] == 1
        assert client.post(correct, data=body).status_code == 200
        assert client.post(correct, data=body).status_code == 409
        current = client.get(path + DEMO)
        assert revision(current) != token
        assert client.post(correct, data={**revision(current), field: value}).status_code == 200
        assert ws.get_case("demo", cid)["version"] == 2
        assert not ws.load_findings_history("demo", cid)


def test_intervening_write_after_correction_read(client, monkeypatch):
    cid = ws.create_case("demo", "Interleave", "ccma", NOTICE)
    path = f"/app/cases/{cid}"
    data = dict(revision(client.get(path + DEMO)), disputed_trigger="yes")
    store = ws._store("demo")
    execute = store.execute

    def interleave(sql, params=()):
        if sql.startswith("UPDATE cases"):
            monkeypatch.setattr(store, "execute", execute)
            ws._update_payload("demo", cid, lambda payload: payload["facts"].update(tasks=[{"title": "Keep"}]))
        return execute(sql, params)

    monkeypatch.setattr(store, "execute", interleave)
    assert client.post(path + "/correct" + DEMO, data=data).status_code == 409
    assert ws.get_case("demo", cid)["facts"] == dict(NOTICE, tasks=[{"title": "Keep"}])
    assert not ws.load_findings_history("demo", cid)


def test_duplicate_notice_fields_are_rejected_in_either_order(client, monkeypatch):
    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return cls(2026, 12, 10, 12, tzinfo=tz)

    monkeypatch.setattr(ws, "datetime", Clock)
    positive = client.post("/app/ccma", data=NOTICE)
    assert DATE in positive.text and "URGENT MANUAL REVIEW" in positive.text
    cid = ws.create_case("demo", "Synthetic notice", "ccma", NOTICE)
    for key, other in [
        ("disputed_trigger", "yes"), ("disputed_trigger", "unknown"), ("disputed_trigger", "no"),
        ("disputed_trigger", ""), ("disputed_trigger", "na"), ("disputed_trigger", "maybe"),
        ("forum_question", "unknown"), ("event_date", "2026-11-15"), ("service_date", ""),
        ("referral_type", "unfair_labour_practice"),
    ]:
        for pairs in ([*NOTICE.items(), (key, other)], [(key, other), *NOTICE.items()]):
            response = repeated(client, "/app/ccma" + DEMO, pairs + [("case_id", cid)])
            assert response.status_code == 400 and "Repeated field" in response.text
            assert "TENTATIVE date" not in response.text and "URGENT MANUAL REVIEW" not in response.text
            assert repeated(client, "/app/cases" + DEMO, pairs + [("kind", "ccma")]).status_code == 400
            assert repeated(client, f"/app/cases/{cid}/correct" + DEMO, pairs).status_code == 400
    assert len(ws.list_cases("demo")) == 1
    assert not ws.load_findings_history("demo", cid)
    assert ws.get_case("demo", cid)["version"] == 1


@pytest.mark.parametrize("extra", [
    {"trigger_disputed": "yes"}, {"trigger_disputed": "unknown"}, {"trigger_disputed": ""},
    {"trigger_disputed": "na"}, {"trigger_disputed": 0}, {"trigger_disputed": "maybe"},
    {"forum": "bargaining_council"}, {"trigger_date": "2026-10-01"}, {"dismissal_date": "2026-11-15"},
])
def test_conflicting_aliases_block_both_orders(extra):
    for facts in ({**NOTICE, **extra}, {**extra, **NOTICE}):
        review = case_facts.notice_review(facts)
        assert review["deadline_display"]["deadline"] is None
        assert any(f["status"] == "manual_review" and f["conflicts"] for f in review["findings"])
        assert DATE not in str(review)
        typed = dict(facts, disputed_trigger=False)
        _, raw = ccma_dates.assess_intake(typed)
        assert raw["deadline"] is None
        with pytest.raises(ValueError, match="Conflicting"):
            case_facts.capture_notice(typed)


def test_notice_input_states_and_alias_controls(client):
    for value in ("maybe", "0", " NO ", "on", "False"):
        assert client.post("/app/ccma", data=dict(NOTICE, disputed_trigger=value)).status_code == 400
    for key, value in [("trigger_disputed", "yes"), ("trigger_date", "2026-10-01"), ("forum", "unknown")]:
        for pairs in ([*NOTICE.items(), (key, value)], [(key, value), *NOTICE.items()]):
            result = repeated(client, "/app/ccma", pairs)
            assert result.status_code == 400 and "conflict" in result.text.lower() and DATE not in result.text
    for value in ("yes", "true", True, "", "unknown", "na", None):
        facts = dict(NOTICE, disputed_trigger=value)
        if value is None:
            del facts["disputed_trigger"]
        review = case_facts.notice_review(facts)
        assert review["deadline_display"]["deadline"] is None
        disputed = next(f for f in review["findings"] if f["rule_id"] == "ccma_workspace.disputed_trigger")
        assert disputed["inputs"]["recorded_answer"] == ("unrecorded" if value is None else str(value))
    for value in (False, "no", "false"):
        review = case_facts.notice_review(dict(NOTICE, trigger_disputed=value))
        assert review["deadline_display"]["deadline"] == DATE
    assert DATE in client.post("/app/ccma", data=dict(NOTICE, disputed_trigger="false")).text


def test_legacy_conflict_blocks_saved_date_until_explicitly_resolved(client, monkeypatch):
    captured = []
    summary = ws.build_dashboard_summary

    def observe(cases, findings, tasks, **kwargs):
        captured.append(([t["due_date"] for t in tasks], DATE in str(findings)))
        return summary(cases, findings, tasks, **kwargs)

    monkeypatch.setattr(ws, "build_dashboard_summary", observe)
    facts = dict(NOTICE, trigger_disputed="yes")
    cid = ws.create_case("demo", "Ambiguity-Q94", "ccma", facts)
    path = f"/app/cases/{cid}"
    assess, correct = path + "/assess" + DEMO, path + "/correct" + DEMO
    # Supply the complete eligible trace the old reader used to persist.
    ws.save_findings("demo", cid, case_facts.notice_review(NOTICE)["findings"])
    historical = ws.load_findings_history("demo", cid)
    for page in (client.get(path + DEMO), client.post(assess)):
        assert page.status_code == 200 and "Conflicting" in page.text
        assert DATE not in page.text and "17 Dec" not in page.text and "No deadline is displayed" in page.text
        assert DATE not in client.get("/app" + DEMO).text
        assert captured[-1] == ([], False)
    assert DATE not in str(ws.load_latest_findings("demo", cid))
    assert ws.get_case("demo", cid)["facts"] == facts
    assert client.post(correct, data=NOTICE).status_code == 409
    # An unrelated edit must not choose a side. The conflict control starts blank.
    patch = dict(revision(page), disputed_trigger="", service_date="2026-11-18")
    assert client.post(correct, data=patch).status_code == 200
    blocked = client.post(assess)
    assert DATE not in blocked.text and "Conflicting" in blocked.text
    assert ws.get_case("demo", cid)["corrections"][0]["changes"] == {"service_date": "2026-11-18"}
    # Explicitly reaffirming even the old canonical value is a reviewed edit.
    response = client.post(correct, data=dict(revision(blocked), disputed_trigger="no"))
    assert response.status_code == 200 and DATE not in response.text
    assert DATE in client.post(assess).text
    client.get("/app" + DEMO)
    assert captured[-1] == ([DATE], True)
    saved = ws.get_case("demo", cid)
    assert saved["facts"]["trigger_disputed"] == "yes"
    assert saved["corrections"][-1]["before"]["trigger_disputed"] == "yes"
    assert saved["corrections"][-1]["changes"] == {"disputed_trigger": "no"}
    assert ws.load_findings_history("demo", cid)[:1] == historical


def test_guided_duplicate_answers_and_uncertainty(client):
    path = "/guided/journey/ccma_prep"
    state = base64.urlsafe_b64encode(b'{"answers":{"forum":"ccma","referral_type":"dismissal"}}').decode()
    common = [("state", state), ("action", "next"), ("step", "1"), ("dismissal_date", "2026-11-16")]
    for other in ("trigger_disputed", "disputed_trigger"):
        for a, b in [("no", "yes"), ("yes", "no")]:
            assert repeated(client, path, common + [("trigger_disputed", a), (other, b)]).status_code == 400
    for option in ("unknown", "na"):
        page = repeated(client, path, common + [("trigger_disputed", "no"), ("trigger_disputed__" + option, "yes")])
        encoded = re.search(r'name="state" value="([^"]+)"', page.text)[1]
        assert b'"trigger_disputed": "' + option.encode() + b'"' in base64.urlsafe_b64decode(encoded)
    bad = base64.urlsafe_b64encode(b'{"answers":{"trigger_disputed":"yes","trigger_disputed":"no"}}').decode()
    assert client.post(path + "/save", data={"state": bad}).status_code == 400
    assert repeated(client, path + "/save", [("state", state), ("state", bad)]).status_code == 400
    assert ws.list_cases("demo") == []


@pytest.mark.parametrize("week,longest,days", [
    ("2", "0." + "9" * 29, 2), ("1", "0." + "9" * 29, 1), ("4", "0." + "9" * 29, 4),
    ("1", "0." + "3" * 29, 3), ("2", "0." + "9" * 80, 2),
    ("1." + "9" * 29, "0." + "9" * 29, 2),
    ("4", "8", 2), ("40", "6", 5), ("0", "0", 5), ("0", "1", 5), ("4", "0", 2),
])
def test_impossible_hours(week, longest, days):
    result = pay.ordinary_hours_screen(dict(ordinary_hours_per_week=week, ordinary_hours_per_day=longest,
                                            days_per_week=days))
    assert result["status"] == "unknown" and result["conflicts"]


@pytest.mark.parametrize("week,longest,days", [
    ("1." + "9" * 28 + "8", "0." + "9" * 29, 2),  # exact capacity
    ("1." + "9" * 28 + "7", "0." + "9" * 29, 2),  # one unit below
    ("2", "1." + "0" * 28 + "1", 2), ("1", "0." + "3" * 28 + "4", 3),
    ("0." + "9" * 29, "0." + "9" * 29, 1), ("40", "8", 5), ("45", "9", 5),
    ("45", "8", 6), ("3.5", "2", 2), ("2e-999999", "1e-999999", 2),
])
def test_feasible_hours(week, longest, days):
    with localcontext(prec=6) as context:
        result = pay.ordinary_hours_screen(dict(annual_earnings="200000", earnings_basis="statutory",
                                                assessment_date="2026-06-01", hours_scope="standard",
                                                ordinary_hours_per_week=Decimal(week),
                                                ordinary_hours_per_day=Decimal(longest), days_per_week=days))
        assert context.prec == 6
    assert result["status"] == "no_issue_in_scope" and not result["conflicts"]


def test_exact_capacity_in_http_and_explanation(client):
    longest = "0." + "9" * 29
    facts = dict(ordinary_hours_per_week="2", ordinary_hours_per_day=longest, days_per_week="2",
                 pay_amount="120.92", pay_basis="weekly", worker_category="standard", assessment_date="2026-06-15")
    response = client.post("/app/pay", data=facts)
    assert response.status_code == 200 and "Ordinary hours are within" not in response.text
    assert "cannot fit" in response.text and "1." + "9" * 28 + "8" in response.text
    assert longest in response.text and "R60.46" in response.text
    with localcontext(prec=8) as context:
        context.traps[Inexact] = True
        finding = pay.ordinary_hours_screen(facts)
        assert finding["status"] == "unknown" and context.prec == 8
