"""Agent 7 tests: incident chronology, intake assessment, progressive
history and corrective-alternative cards. Synthetic data only."""
import copy
import itertools
from datetime import date

from app.core.findings import STATUSES
from app.modules.incidents import (
    assess_incident,
    build_chronology,
    corrective_alternatives,
    progressive_history,
)

CLEARED = ("no_issue_in_scope", "supported_finding")


def _finding(findings, rule_id):
    matches = [f for f in findings if f["rule_id"] == rule_id]
    assert len(matches) == 1, rule_id
    return matches[0]


def _complete_case(**overrides):
    case = {
        "allegation": "Till records for 3 January were reported incomplete.",
        "policy_ref": "POL-DISC-2026 v2 (synthetic)",
        "witnesses": ["witness-1 (synthetic)"],
        "evidence_links": ["till-export-2026-01-03 (synthetic)"],
        "employee_response": "I was covering two tills; here is my note.",
        "disputed_facts": [],
        "events": [
            {"event_id": "E1", "title": "Reported incomplete",
             "date": "2026-01-03"},
            {"event_id": "E2", "title": "Response recorded",
             "date": "2026-01-05", "in_response_to": "E1"},
        ],
    }
    case.update(overrides)
    return case


# --- chronology: conflicting dates surfaced -------------------------------

def test_conflicting_dates_for_same_event_id_surfaced_and_nothing_dropped():
    events = [
        {"event_id": "E1", "title": "Incident reported", "date": "2026-01-10"},
        {"event_id": "E1", "title": "Incident reported", "date": "2026-01-12"},
        {"event_id": "E2", "title": "Response", "date": "2026-01-15"},
    ]
    out = build_chronology(events)
    assert len(out["events"]) == 3  # every record kept, none silently picked
    conflict = [c for c in out["conflicts"]
                if c["kind"] == "conflicting_dates_for_same_event"]
    assert len(conflict) == 1
    assert conflict[0]["event_id"] == "E1"
    assert conflict[0]["dates"] == ["2026-01-10", "2026-01-12"]


def test_conflicting_dates_title_only_records_surfaced():
    events = [
        {"title": "Late opening", "date": "2026-02-01"},
        {"title": "  late   OPENING ", "date": "2026-02-03"},
    ]
    out = build_chronology(events)
    kinds = [c["kind"] for c in out["conflicts"]]
    assert "conflicting_dates_for_same_event" in kinds
    entry = out["conflicts"][kinds.index("conflicting_dates_for_same_event")]
    assert entry["dates"] == ["2026-02-01", "2026-02-03"]


def test_distinct_event_ids_with_same_title_are_distinct_events():
    events = [
        {"event_id": "A", "title": "Late arrival", "date": "2026-02-01"},
        {"event_id": "B", "title": "Late arrival", "date": "2026-02-03"},
    ]
    out = build_chronology(events)
    assert not [c for c in out["conflicts"]
                if c["kind"] == "conflicting_dates_for_same_event"]


def test_duplicate_timestamps_and_duplicate_records_detected():
    events = [
        {"event_id": "E1", "title": "Statement taken", "date": "2026-03-01"},
        {"event_id": "E2", "title": "Record checked", "date": "2026-03-01"},
        {"event_id": "E1", "title": "Statement taken", "date": "2026-03-01"},
    ]
    out = build_chronology(events)
    kinds = [c["kind"] for c in out["conflicts"]]
    assert "duplicate_timestamp" in kinds
    assert "duplicate_record" in kinds
    assert len(out["events"]) == 3


def test_out_of_order_sequence():
    # sequence says E2 came first, but its date is after E1's date
    events = [
        {"event_id": "E1", "title": "Allegation", "date": "2026-04-08",
         "sequence": 2},
        {"event_id": "E2", "title": "Response", "date": "2026-04-10",
         "sequence": 1, "in_response_to": "E1"},
    ]
    out = build_chronology(events)
    kinds = [c["kind"] for c in out["conflicts"]]
    assert "out_of_order_sequence" in kinds
    assert "response_before_allegation" not in kinds
    # sorted by date, both records kept
    assert [e["event_id"] for e in out["events"]] == ["E1", "E2"]


def test_response_before_allegation():
    events = [
        {"event_id": "E1", "title": "Allegation", "date": "2026-04-10"},
        {"event_id": "E2", "title": "Response", "date": "2026-04-08",
         "in_response_to": "E1"},
    ]
    out = build_chronology(events)
    kinds = [c["kind"] for c in out["conflicts"]]
    assert "response_before_allegation" in kinds
    assert [e["event_id"] for e in out["events"]] == ["E2", "E1"]


def test_missing_date_not_invented_and_sorts_last():
    events = [
        {"event_id": "E1", "title": "Dated", "date": "2026-05-01"},
        {"event_id": "E2", "title": "Undated", "date": "unknown"},
        {"event_id": "E3", "title": "Also undated"},
    ]
    out = build_chronology(events)
    assert out["events"][0]["event_id"] == "E1"
    assert {e["event_id"] for e in out["events"][1:]} == {"E2", "E3"}
    assert any(c["kind"] == "missing_or_invalid_date" for c in out["conflicts"])


# --- chronology: order independence ----------------------------------------

def test_chronology_order_independence_all_permutations():
    events = [
        {"event_id": "E1", "title": "Reported", "date": "2026-01-03",
         "sequence": 1},
        {"event_id": "E2", "title": "Statement", "date": "2026-01-03"},
        {"event_id": "E1", "title": "Reported (copy)", "date": "2026-01-04"},
        {"event_id": "E3", "title": "Response", "date": "2026-01-06",
         "in_response_to": "E1"},
        {"event_id": "E4", "title": "Undated"},
    ]
    baseline = build_chronology(events)
    for perm in itertools.permutations(events):
        assert build_chronology(list(perm)) == baseline


def test_chronology_and_history_do_not_mutate_inputs():
    events = [{"event_id": "E1", "title": "X", "date": date(2026, 1, 1),
               "tags": ["a"]}]
    snapshot = copy.deepcopy(events)
    build_chronology(events)
    assert events == snapshot

    actions = [{"type": "counselling", "date": date(2026, 1, 1)}]
    snapshot = copy.deepcopy(actions)
    progressive_history(actions, as_at=date(2026, 2, 1))
    assert actions == snapshot


# --- assess_incident ---------------------------------------------------------

def test_all_findings_follow_contract_shape():
    for case in (_complete_case(), {}, {"allegation": "x"}):
        for f in assess_incident(case):
            assert set(f) == {"rule_id", "rule_version", "status",
                              "explanation_plain", "source_refs", "inputs",
                              "missing", "conflicts", "remediation"}
            assert f["status"] in STATUSES
            assert f["rule_version"]
            assert all(isinstance(v, str) for v in f["inputs"].values())


def test_complete_intake_has_no_blocking_findings():
    findings = assess_incident(_complete_case())
    blocks = [f for f in findings if f["status"] not in CLEARED]
    assert blocks == [], blocks


def test_missing_employee_response_blocks_clear():
    case = _complete_case()
    del case["employee_response"]
    f = _finding(assess_incident(case), "INCIDENT_EMPLOYEE_RESPONSE_RECORDED")
    assert f["status"] == "unknown"
    assert f["status"] not in CLEARED
    assert "employee_response" in f["missing"]
    assert f["remediation"]  # explicit next step recorded
    # present-but-empty behaves the same (never cleared)
    f2 = _finding(assess_incident(_complete_case(employee_response="")),
                  "INCIDENT_EMPLOYEE_RESPONSE_RECORDED")
    assert f2["status"] == "unknown"


def test_missing_policy_version_is_potential_concern():
    case = _complete_case()
    del case["policy_ref"]
    f = _finding(assess_incident(case), "INCIDENT_POLICY_VERSION_REFERENCED")
    assert f["status"] == "potential_concern"
    assert f["missing"] == ["policy_ref"]


def test_allegation_only_no_evidence_flagged():
    case = _complete_case()
    del case["evidence_links"]
    f = _finding(assess_incident(case), "INCIDENT_EVIDENCE_LINKED")
    assert f["status"] in ("unknown", "potential_concern")
    assert "evidence" in f["missing"][0]
    assert "allegation-only" in f["explanation_plain"]
    # explicitly empty evidence list is a potential concern, also flagged
    f2 = _finding(assess_incident(_complete_case(evidence_links=[])),
                  "INCIDENT_EVIDENCE_LINKED")
    assert f2["status"] == "potential_concern"


def test_missing_allegation_and_witnesses_are_unknown_not_false():
    case = _complete_case()
    del case["allegation"]
    del case["witnesses"]
    findings = assess_incident(case)
    assert _finding(findings, "INCIDENT_ALLEGATION_RECORDED")["status"] == "unknown"
    assert _finding(findings, "INCIDENT_WITNESSES_LISTED")["status"] == "unknown"


def test_chronology_conflicts_surface_in_assessment():
    case = _complete_case(events=[
        {"event_id": "E1", "title": "Reported", "date": "2026-01-03"},
        {"event_id": "E1", "title": "Reported", "date": "2026-01-09"},
    ])
    f = _finding(assess_incident(case), "INCIDENT_CHRONOLOGY_CONFLICTS")
    assert f["status"] == "potential_concern"
    assert any("conflicting_dates_for_same_event" in c for c in f["conflicts"])


def test_no_guilt_or_outcome_language_anywhere_in_outputs():
    outputs = []
    outputs.extend(assess_incident(_complete_case()))
    outputs.extend(assess_incident({}))
    outputs.extend(corrective_alternatives(_complete_case()))
    outputs.extend(corrective_alternatives({}))
    banned = ("guilt", "sanction", "dismiss", "punish", "misconduct proven")
    for item in outputs:
        text = " ".join(str(v) for v in item.values()).lower()
        for word in banned:
            assert word not in text, (word, item)


# --- progressive history ------------------------------------------------------

def _history_actions():
    return [
        {"action_id": "W1", "type": "written warning",
         "date": "2025-06-01", "expiry_date": "2025-12-01",
         "acknowledgement": "acknowledged"},
        {"action_id": "C1", "type": "counselling", "date": "2025-09-01",
         "acknowledgement": "refused to sign"},
        {"action_id": "W2", "type": "verbal warning", "date": "2026-01-10",
         "expiry_date": "2026-12-10", "contested": True},
        {"action_id": "W3", "type": "warning", "date": "2026-02-01",
         "expiry_date": "2026-08-01", "acknowledgement": True},
        {"type": "note to file", "date": "2026-03-01"},
        {"date": "2026-03-02"},
    ]


def test_expired_and_contested_history_distinguished():
    hist = progressive_history(_history_actions(), as_at=date(2026, 6, 1))
    assert [e["action_id"] for e in hist["expired"]] == ["W1"]
    assert "W2" in [e["action_id"] for e in hist["active"]]
    assert "W3" in [e["action_id"] for e in hist["active"]]
    # expiry never recorded -> literal 'expiry unknown', in neither list
    c1 = [e for e in hist["actions"] if e["action_id"] == "C1"][0]
    assert c1["expiry_status"] == "expiry unknown"
    assert "C1" not in [e["action_id"] for e in hist["expired"]]
    assert "C1" not in [e["action_id"] for e in hist["active"]]
    # contested flagged in its own list, still categorised as a warning
    assert [e["action_id"] for e in hist["contested"]] == ["W2"]
    assert "W2" in [e["action_id"] for e in hist["warnings"]]
    # counts reconcile
    assert hist["counts"]["expired"] == 1
    assert hist["counts"]["active"] == 2
    assert hist["counts"]["expiry_unknown"] == 3
    assert hist["counts"]["contested"] == 1


def test_counselling_vs_warnings_separated_by_type_and_date():
    hist = progressive_history(_history_actions(), as_at=date(2026, 6, 1))
    assert [e["action_id"] for e in hist["counselling"]] == ["C1"]
    assert [e["action_id"] for e in hist["warnings"]] == ["W1", "W2", "W3"]
    assert hist["counts"]["other"] == 1       # 'note to file'
    assert hist["counts"]["unknown_type"] == 1  # no type recorded, not guessed
    dates = [e["date"] for e in hist["actions"]]
    assert dates == sorted(dates)


def test_acknowledgement_and_refusal_recorded():
    hist = progressive_history(_history_actions(), as_at=date(2026, 6, 1))
    by_id = {e["action_id"]: e for e in hist["actions"] if e["action_id"]}
    assert by_id["W1"]["acknowledgement_status"] == "acknowledged"
    assert by_id["C1"]["acknowledgement_status"] == "refused"
    assert by_id["W2"]["acknowledgement_status"] == "not_recorded"
    assert by_id["W3"]["acknowledgement_status"] == "acknowledged"
    assert hist["counts"]["refused_acknowledgement"] == 1


def test_expiry_recorded_without_as_at_is_not_classified():
    hist = progressive_history(_history_actions())
    w1 = [e for e in hist["actions"] if e["action_id"] == "W1"][0]
    assert w1["expiry_status"] == "expiry recorded - as-at date needed"
    assert hist["expired"] == [] and hist["active"] == []


def test_history_order_independence():
    actions = _history_actions()
    baseline = progressive_history(actions, as_at=date(2026, 6, 1))
    shuffled = list(reversed(actions))
    assert progressive_history(shuffled, as_at=date(2026, 6, 1)) == baseline


def test_unparseable_as_at_raises():
    try:
        progressive_history([], as_at="not-a-date")
    except ValueError:
        pass
    else:
        raise AssertionError("expected ValueError for unparseable as_at")


# --- corrective alternatives ----------------------------------------------------

def test_do_nothing_card_only_when_facts_missing():
    complete_cards = corrective_alternatives(_complete_case())
    ids = [c["card_id"] for c in complete_cards]
    assert "do_nothing_pending_information" not in ids
    assert {"informal_resolution", "counselling_conversation",
            "investigation", "qualified_review"} <= set(ids)

    incomplete = corrective_alternatives({"allegation": "Something happened."})
    ids2 = [c["card_id"] for c in incomplete]
    assert ids2[0] == "do_nothing_pending_information"
    first = incomplete[0]
    assert "employee response" in first["evidence_needed"]
    assert "policy/rule version reference" in first["evidence_needed"]


def test_action_cards_have_contract_fields_and_are_not_a_ladder():
    for card in corrective_alternatives(_complete_case()):
        for key in ("card_id", "title", "summary", "when_to_consider",
                    "evidence_needed", "who_should_review",
                    "how_to_check_completion", "sequence_note"):
            assert card[key], (card["card_id"], key)
        assert "not steps in an automatic sequence" in card["sequence_note"]
