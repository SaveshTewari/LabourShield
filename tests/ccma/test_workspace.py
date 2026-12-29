"""Agent 12 CCMA workspace tests. Synthetic dates only.

The assessment deadlines below are pass-through fixtures: this
workspace must display them verbatim, never compute them.
"""
import inspect
from datetime import date

import pytest

from app.modules.ccma import workspace as ws
from app.modules.ccma.workspace import (
    admin_checklist,
    capture_notice,
    checklist_summary,
    review_notice,
)

DEADLINE = "2027-01-15"  # unique synthetic pass-through value


def base_notice(**over):
    notice = {
        "forum_question": "ccma",
        "referral_type": "dismissal dispute",
        "event_date": "2026-12-01",
        "service_date": "2026-12-03",
        "received_date": "2026-12-05",
        "condonation_indicator": False,
        "disputed_trigger": False,
    }
    notice.update(over)
    return notice


def assessment(**over):
    a = {
        "deadline_date": DEADLINE,
        "anchor_date": "2026-12-03",
        "rule_version": "agent5-rules/synthetic",
        "computation_version": "computation/synthetic",
        "status": "tentative",
    }
    a.update(over)
    return a


def by_rule(result, rule_id):
    return [f for f in result["findings"] if f["rule_id"] == rule_id]


def assert_never_cleared(result):
    assert all(f["status"] not in ("supported_finding", "no_issue_in_scope")
               for f in result["findings"])


# --- capture_notice -------------------------------------------------

def test_capture_parses_iso_dates_to_date_objects():
    n = capture_notice(base_notice())
    assert n["event_date"] == date(2026, 12, 1)
    assert n["service_date"] == date(2026, 12, 3)
    assert n["received_date"] == date(2026, 12, 5)
    assert n["forum_question"] == "ccma"
    assert n["referral_type"] == "dismissal dispute"


def test_capture_missing_trigger_and_service_are_none_never_guessed():
    n = capture_notice({})
    assert n["event_date"] is None
    assert n["service_date"] is None
    assert n["received_date"] is None
    assert n["referral_type"] is None
    assert n["forum_question"] == "unknown"


def test_capture_missing_is_not_false():
    n = capture_notice({})
    assert n["condonation_indicator"] == "unknown"
    assert n["condonation_indicator"] is not False
    assert n["disputed_trigger"] is None
    assert n["disputed_trigger"] is not False


@pytest.mark.parametrize("field,value", [
    ("event_date", "2026-13-01"),
    ("event_date", "2026-02-30"),
    ("event_date", "not-a-date"),
    ("service_date", "15/12/2026"),
    ("service_date", "2026/12/03"),
    ("received_date", "5 Dec 2026"),
])
def test_invalid_date_rejected_with_field_name(field, value):
    with pytest.raises(ValueError, match=field):
        capture_notice(base_notice(**{field: value}))


def test_invalid_forum_rejected_with_field_name():
    with pytest.raises(ValueError, match="forum_question"):
        capture_notice(base_notice(forum_question="magistrates court"))


def test_forum_aliases_normalised():
    assert capture_notice({"forum_question": "Bargaining Council"})["forum_question"] \
        == "bargaining_council"
    assert capture_notice({"forum_question": "bargaining-council"})["forum_question"] \
        == "bargaining_council"
    assert capture_notice({"forum_question": "CCMA"})["forum_question"] == "ccma"


def test_capture_rejects_non_dict():
    with pytest.raises(ValueError, match="data"):
        capture_notice(None)


# --- review_notice: required blocking behaviours --------------------

def test_disputed_trigger_manual_review_never_cleared():
    result = review_notice(base_notice(disputed_trigger=True), assessment())
    hits = by_rule(result, "ccma_workspace.disputed_trigger")
    assert len(hits) == 1 and hits[0]["status"] == "manual_review"
    assert_never_cleared(result)
    # Contested anchor: supplied deadline must not be displayed.
    assert result["deadline_display"]["deadline"] is None
    assert DEADLINE not in str(result["findings"])


def test_missing_service_date_unknown_not_computed_deadline():
    result = review_notice(base_notice(service_date=None), assessment())
    svc = by_rule(result, "ccma_workspace.service_evidence")
    assert len(svc) == 1
    assert svc[0]["status"] == "potential_concern"
    assert svc[0]["remediation"] == "obtain proof of service"
    dl = by_rule(result, "ccma_workspace.deadline_display")
    assert len(dl) == 1 and dl[0]["status"] == "unknown"
    assert result["deadline_display"]["deadline"] is None
    assert result["deadline_display"]["label"] is None
    assert DEADLINE not in str(result["findings"])
    assert_never_cleared(result)


def test_forum_unknown_blocks_conclusion():
    result = review_notice(base_notice(forum_question="unknown"), assessment())
    hits = by_rule(result, "ccma_workspace.forum")
    assert len(hits) == 1 and hits[0]["status"] == "manual_review"
    assert_never_cleared(result)
    assert result["deadline_display"]["deadline"] is None
    assert DEADLINE not in str(result["findings"])


def test_missing_disputed_status_is_unknown_not_assumed_false():
    result = review_notice(base_notice(disputed_trigger=None), assessment())
    hits = by_rule(result, "ccma_workspace.disputed_trigger")
    assert hits and hits[0]["status"] == "unknown"
    assert result["deadline_display"]["deadline"] is None


def test_condonation_true_manual_review_tool_does_not_decide():
    result = review_notice(base_notice(condonation_indicator=True), assessment())
    hits = by_rule(result, "ccma_workspace.condonation")
    assert len(hits) == 1 and hits[0]["status"] == "manual_review"
    text = hits[0]["explanation_plain"].lower()
    assert "ccma/court" in text or "ccma" in text
    assert "not by this tool" in text
    assert_never_cleared(result)


def test_missing_referral_type_unknown():
    result = review_notice(base_notice(referral_type=None), assessment())
    hits = by_rule(result, "ccma_workspace.referral_type")
    assert hits and hits[0]["status"] == "unknown"


# --- review_notice: deadline display --------------------------------

def test_tentative_deadline_displayed_with_anchor_and_version():
    result = review_notice(base_notice(), assessment())
    dl = by_rule(result, "ccma_workspace.deadline_display")
    assert len(dl) == 1
    expl = dl[0]["explanation_plain"]
    assert "TENTATIVE" in expl
    assert DEADLINE in expl
    assert "2026-12-03" in expl  # anchor
    assert "agent5-rules/synthetic" in expl
    assert "computation/synthetic" in expl
    assert dl[0]["status"] == "unknown"  # passive display, not a conclusion
    disp = result["deadline_display"]
    assert disp["label"] == "TENTATIVE" and disp["is_tentative"] is True
    assert disp["deadline"] == DEADLINE
    assert disp["anchor"] == "2026-12-03"
    assert disp["rule_version"] == "agent5-rules/synthetic"
    assert disp["computation_version"] == "computation/synthetic"


def test_verified_assessment_not_labelled_tentative():
    result = review_notice(base_notice(), assessment(status="verified", verified=True))
    disp = result["deadline_display"]
    assert disp["label"] == "VERIFIED" and disp["is_tentative"] is False
    expl = by_rule(result, "ccma_workspace.deadline_display")[0]["explanation_plain"]
    assert "VERIFIED" in expl
    assert "TENTATIVE deadline" not in expl


def test_unverified_status_stays_tentative():
    result = review_notice(base_notice(), assessment(status="unverified"))
    assert result["deadline_display"]["label"] == "TENTATIVE"


def test_no_assessment_no_deadline_computed():
    result = review_notice(base_notice(), None)
    dl = by_rule(result, "ccma_workspace.deadline_display")
    assert dl and dl[0]["status"] == "unknown"
    assert result["deadline_display"]["deadline"] is None
    assert_never_cleared(result)


def test_review_accepts_raw_iso_string_notice():
    # base_notice is raw ISO strings; review must normalise via capture.
    result = review_notice(base_notice(), assessment())
    assert result["notice"]["event_date"] == date(2026, 12, 1)
    assert result["deadline_display"]["deadline"] == DEADLINE


def test_review_finding_shape_matches_contract():
    result = review_notice(base_notice(), assessment())
    for f in result["findings"]:
        assert set(f) == {"rule_id", "rule_version", "status", "explanation_plain",
                          "source_refs", "inputs", "missing", "conflicts", "remediation"}
        assert f["status"] in ws.__dict__.get("STATUSES", (
            "supported_finding", "potential_concern", "no_issue_in_scope",
            "unknown", "not_applicable", "unavailable", "manual_review"))
        assert all(isinstance(v, str) for v in f["inputs"].values())


# --- admin_checklist -------------------------------------------------

def test_checklist_titles_and_shape():
    tasks = admin_checklist(base_notice())
    assert [t["title"] for t in tasks] == [
        "Verify forum", "Confirm trigger date", "Locate service proof",
        "Identify referral type", "Prepare index", "Qualified review",
    ]
    assert all(set(t) == {"title", "done", "source"} for t in tasks)
    assert all(isinstance(t["done"], bool) and t["source"] for t in tasks)


def test_checklist_completeness_counts_full_capture():
    tasks = admin_checklist(base_notice())
    summary = checklist_summary(tasks)
    # prepare-index + qualified-review are human steps: 4 of 6 capture items.
    assert summary == {"done": 4, "total": 6, "remaining": 2, "complete": False}
    assert sum(1 for t in tasks if t["done"]) == 4


def test_checklist_completeness_counts_empty_notice():
    summary = checklist_summary(admin_checklist({}))
    assert summary["done"] == 0 and summary["total"] == 6 and summary["remaining"] == 6


def test_checklist_partial_counts_and_disputed_trigger():
    tasks = admin_checklist(base_notice(service_date=None, referral_type=None))
    assert checklist_summary(tasks)["done"] == 2  # forum + trigger only
    disputed = admin_checklist(base_notice(disputed_trigger=True))
    confirm = [t for t in disputed if t["title"] == "Confirm trigger date"][0]
    assert confirm["done"] is False


# --- safety rails -----------------------------------------------------

def test_no_filing_or_submission_function_exists():
    banned = ("submit", "file", "lodge", "send", "upload", "serve")
    offenders = [
        name for name, obj in vars(ws).items()
        if inspect.isfunction(obj) and any(b in name.lower() for b in banned)
    ]
    assert offenders == []


def test_official_links_empty_and_unverified():
    assert ws.OFFICIAL_LINKS == []
    assert ws.OFFICIAL_LINKS_STATUS == "unverified"
    assert "unverified" in ws.OFFICIAL_LINKS_NOTE.lower()
