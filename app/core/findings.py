"""Shared Finding constructor — contract from docs/CONTRACTS.md."""
from __future__ import annotations

STATUSES = (
    "supported_finding", "potential_concern", "no_issue_in_scope",
    "unknown", "not_applicable", "unavailable", "manual_review",
)


def finding(rule_id, rule_version, status, explanation_plain, source_refs=None,
            inputs=None, missing=None, conflicts=None, remediation=None):
    assert status in STATUSES, status
    return {
        "rule_id": rule_id, "rule_version": rule_version, "status": status,
        "explanation_plain": explanation_plain,
        "source_refs": source_refs or [], "inputs": inputs or {},
        "missing": missing or [], "conflicts": conflicts or [],
        "remediation": remediation,
    }
