"""Agent 9 challenger tests: spec s4/s6/s8 adversarial cases (synthetic)."""
import copy

from app.core.findings import STATUSES
from app.modules.challenge.challenge import challenge


def by_id(findings):
    return {f["rule_id"]: f for f in findings}


def clean_case():
    return {
        "employer_evidence": [{"evidence_id": "E1", "kind": "document"}],
        "employee_evidence": [{"evidence_id": "EE1"}],
        "statements": [
            {"statement_id": "S1", "author": "Witness A",
             "event_date": "2026-01-10", "facts": {"location": "Warehouse"}},
            {"statement_id": "S2", "author": "Witness B",
             "event_date": "2026-01-10", "facts": {"location": "Warehouse"}},
        ],
        "response_opportunity_recorded": True,
        "representation_offered": True,
        "alternative_explanations": ["Shift-swap recorded in roster"],
        "reporter": "Manager One",
        "investigator": "Investigator Two",
        "decision_maker": "Decision Maker Three",
        "outcome": "Coaching recorded",
        "comparables": [
            {"matter_id": "C1", "comparable": True,
             "outcome": "Coaching recorded"},
            {"matter_id": "C2", "comparable": True,
             "outcome": "Coaching recorded"},
        ],
        "sensitive_flags": [],
    }


def adversarial_case():
    return {
        "employer_evidence": [{"evidence_id": "E1", "kind": "document"}],
        "employee_evidence": [],
        "employee_response": [],
        "statements": [
            {"statement_id": "S1", "author": "Supervisor",
             "event_date": "2026-02-01", "facts": {"time": "08:00"}},
        ],
        "response_opportunity_recorded": False,
        "representation_offered": False,
        "alternative_explanations": [],
        "reporter": "Manager One",
        "investigator": "Manager One",
        "decision_maker": "Manager One",
        "sensitive_flags": [],
    }


# --- required: adversarial one-sided case -----------------------------------

def test_adversarial_one_sided_case():
    findings = by_id(challenge(adversarial_case()))
    one_sided = findings["CHA_ONE_SIDED_RECORD"]
    assert one_sided["status"] == "potential_concern"
    assert "one-sided record" in one_sided["explanation_plain"].lower()
    assert findings["CHA_RESPONSE_OPPORTUNITY"]["status"] == "potential_concern"
    assert findings["CHA_REPRESENTATION_OFFERED"]["status"] == "potential_concern"
    assert findings["CHA_ALTERNATIVE_EXPLANATIONS"]["status"] == "potential_concern"
    assert "no alternatives recorded" in \
        findings["CHA_ALTERNATIVE_EXPLANATIONS"]["explanation_plain"].lower()
    assert findings["CHA_OVERALL_READINESS"]["status"] != "no_issue_in_scope"
    assert findings["CHA_OVERALL_READINESS"]["inputs"]["readiness"] == "not_ready"


def test_no_guilt_language_or_scores_anywhere():
    for case in (adversarial_case(), clean_case(), {}):
        for f in challenge(case):
            assert f["status"] in STATUSES
            text = f["explanation_plain"].lower() + " " + \
                " ".join(f["inputs"].keys()).lower()
            assert "guilty" not in text
            assert "risk score" not in text
            assert "score" not in " ".join(f["inputs"].keys()).lower()


# --- required: contradictory statements -------------------------------------

def test_contradictory_statements_listed_in_conflicts():
    case = clean_case()
    case["statements"] = [
        {"statement_id": "S1", "author": "Witness A",
         "event_date": "2026-01-10", "facts": {"location": "Warehouse"}},
        {"statement_id": "S2", "author": "Witness B",
         "event_date": "2026-01-11", "facts": {"location": "Office"}},
    ]
    f = by_id(challenge(case))["CHA_STATEMENT_CONTRADICTIONS"]
    assert f["status"] == "potential_concern"
    assert f["conflicts"] == sorted(f["conflicts"])
    assert len(f["conflicts"]) >= 2
    assert any(c.startswith("event_date:") for c in f["conflicts"])
    assert any(c.startswith("fact:location:") for c in f["conflicts"])
    assert any("S1" in c and "S2" in c for c in f["conflicts"])


# --- required: missing both-sides evidence ----------------------------------

def test_missing_both_sides_evidence_explicit_empty():
    case = adversarial_case()
    case["employer_evidence"] = []
    f = by_id(challenge(case))["CHA_ONE_SIDED_RECORD"]
    assert f["status"] == "potential_concern"
    assert "no evidence on either side" in f["explanation_plain"].lower()


def test_absent_evidence_fields_are_unknown_not_empty():
    f = by_id(challenge({}))["CHA_ONE_SIDED_RECORD"]
    assert f["status"] == "unknown"
    assert "employer_evidence" in f["missing"]
    assert "employee_evidence_or_response" in f["missing"]


def test_hearsay_only_flagged():
    case = clean_case()
    case["employer_evidence"] = [{"evidence_id": "E9", "kind": "hearsay"}]
    case["employee_evidence"] = []
    case["statements"] = [
        {"statement_id": "S1", "hearsay": True, "author": "Witness A"},
        {"statement_id": "S2", "kind": "hearsay", "author": "Witness B"},
    ]
    f = by_id(challenge(case))["CHA_HEARSAY_ONLY"]
    assert f["status"] == "potential_concern"
    assert "hearsay-only" in f["explanation_plain"].lower()


# --- required: conflicted investigator --------------------------------------

def test_conflicted_investigator_and_decision_maker():
    findings = by_id(challenge(adversarial_case()))
    inv = findings["CHA_INVESTIGATOR_CONFLICT"]
    assert inv["status"] == "potential_concern"
    assert inv["conflicts"] and "investigator == reporter" in inv["conflicts"][0]
    assert findings["CHA_DECISION_MAKER_CONFLICT"]["status"] == "potential_concern"


def test_absence_of_identity_is_unknown_not_missing_opportunity():
    case = clean_case()
    del case["investigator"]
    f = by_id(challenge(case))["CHA_INVESTIGATOR_CONFLICT"]
    assert f["status"] == "unknown"
    assert f["missing"] == ["investigator"]


# --- required: protected-activity flag escalation ---------------------------

def test_protected_activity_flag_escalates_to_manual_review():
    case = clean_case()
    case["sensitive_flags"] = ["protected activity"]
    findings = by_id(challenge(case))
    sensitive = findings["CHA_SENSITIVE_CONTEXT"]
    assert sensitive["status"] == "manual_review"
    assert "union_or_protected_activity" in sensitive["inputs"]["sensitive_contexts"]
    assert "escalate" in sensitive["explanation_plain"].lower()
    assert "never be used as adverse" in sensitive["explanation_plain"].lower()
    overall = findings["CHA_OVERALL_READINESS"]
    assert overall["status"] == "manual_review"
    assert overall["inputs"]["readiness"] == "not_ready"


def test_sensitive_flags_never_adverse_status():
    for flag in ("pregnancy", "illness", "union activity",
                 "harassment complaint"):
        case = clean_case()
        case["sensitive_flags"] = [flag]
        sensitive = by_id(challenge(case))["CHA_SENSITIVE_CONTEXT"]
        assert sensitive["status"] == "manual_review", flag


# --- required: order-independence -------------------------------------------

def test_order_independence_of_findings():
    case = clean_case()
    case["statements"] = [
        {"statement_id": "S1", "author": "Witness A",
         "event_date": "2026-01-10", "facts": {"location": "Warehouse"}},
        {"statement_id": "S2", "author": "Witness B",
         "event_date": "2026-01-12", "facts": {"location": "Office"}},
        {"statement_id": "S3", "author": "Witness C",
         "event_date": "2026-01-10", "facts": {"time": "08:00"}},
    ]
    case["alternative_explanations"] = ["Zeta explanation", "Alpha explanation"]
    case["sensitive_flags"] = []
    reversed_case = copy.deepcopy(case)
    reversed_case["statements"] = list(reversed(case["statements"]))
    reversed_case["alternative_explanations"] = \
        list(reversed(case["alternative_explanations"]))
    reversed_case["comparables"] = list(reversed(case["comparables"]))
    reversed_case["employer_evidence"] = list(reversed(case["employer_evidence"]))
    # also reverse top-level key insertion order
    reversed_case = dict(reversed(list(reversed_case.items())))
    assert challenge(case) == challenge(reversed_case)


def test_input_not_mutated():
    case = adversarial_case()
    snapshot = copy.deepcopy(case)
    challenge(case)
    assert case == snapshot


# --- required: completeness denominator includes unknowns -------------------

def test_completeness_denominator_includes_unknowns():
    findings = by_id(challenge({}))
    overall = findings["CHA_OVERALL_READINESS"]
    # Of the 10 substantive checks on an empty case: alternatives records a
    # concern (absent => potential_concern per spec) and comparables are
    # not_applicable; the other 8 are unknown and stay in the denominator.
    assert overall["inputs"]["total"] == "10"
    assert overall["inputs"]["checked"] == "2"
    assert overall["inputs"]["completeness"] == "2/10"
    assert overall["status"] == "unknown"
    assert overall["inputs"]["readiness"] == "not_ready"
    unknowns = [r for r, f in findings.items()
                if r != "CHA_OVERALL_READINESS" and f["status"] == "unknown"]
    assert len(unknowns) == 8


# --- fair opportunity: absent field (unknown) vs recorded false (concern) ---

def test_fair_opportunity_unknown_vs_recorded_missing():
    case = clean_case()
    del case["response_opportunity_recorded"]
    del case["representation_offered"]
    findings = by_id(challenge(case))
    assert findings["CHA_RESPONSE_OPPORTUNITY"]["status"] == "unknown"
    assert findings["CHA_REPRESENTATION_OFFERED"]["status"] == "unknown"
    case["response_opportunity_recorded"] = False
    case["representation_offered"] = False
    findings = by_id(challenge(case))
    assert findings["CHA_RESPONSE_OPPORTUNITY"]["status"] == "potential_concern"
    assert findings["CHA_REPRESENTATION_OFFERED"]["status"] == "potential_concern"


# --- alternatives present are listed for the human ---------------------------

def test_alternative_explanations_listed_for_human_review():
    f = by_id(challenge(clean_case()))["CHA_ALTERNATIVE_EXPLANATIONS"]
    assert f["status"] == "no_issue_in_scope"
    assert "Shift-swap recorded in roster" in f["explanation_plain"]
    assert "human review" in f["explanation_plain"].lower()
    empty = clean_case()
    del empty["alternative_explanations"]
    f2 = by_id(challenge(empty))["CHA_ALTERNATIVE_EXPLANATIONS"]
    assert f2["status"] == "potential_concern"


# --- comparables: explicit-only differences, explanation asked ---------------

def test_comparables_flag_only_explicit_differences():
    case = clean_case()
    case["comparables"] = [
        {"matter_id": "C9", "comparable": False, "outcome": "Other outcome"},
    ]
    f = by_id(challenge(case))["CHA_COMPARABLES_CONSISTENCY"]
    assert f["status"] == "not_applicable"

    case["comparables"] = [
        {"matter_id": "C1", "comparable": True, "outcome": "Written warning"},
    ]
    case["outcome"] = "Coaching recorded"
    f = by_id(challenge(case))["CHA_COMPARABLES_CONSISTENCY"]
    assert f["status"] == "potential_concern"
    assert "explanation text" in f["explanation_plain"].lower()
    assert "C1" in f["inputs"]["explicitly_comparable_matters"]
    assert "Written warning" in f["inputs"]["recorded_outcomes"]


# --- clean complete case can be ready for human review ----------------------

def test_clean_case_ready_for_human_review():
    findings = challenge(clean_case())
    assert len(findings) == 11  # 10 substantive + overall
    for f in findings:
        assert f["status"] == "no_issue_in_scope", f
        assert f["status"] in STATUSES
    overall = by_id(findings)["CHA_OVERALL_READINESS"]
    assert overall["inputs"]["completeness"] == "10/10"
    assert overall["inputs"]["readiness"] == "ready_for_human_review"
    assert set(overall["inputs"]) >= {"checked", "total", "completeness"}


def test_findings_sorted_and_deterministic():
    first = challenge(adversarial_case())
    second = challenge(copy.deepcopy(adversarial_case()))
    assert first == second
    assert [f["rule_id"] for f in first] == \
        sorted(f["rule_id"] for f in first)
    for f in first:
        assert all(isinstance(v, str) for v in f["inputs"].values())
        assert f["source_refs"] == []
