"""Contract/policy auditor package (Agent 6)."""

from .audit import (
    EXTRA_CATEGORIES,
    PARTICULARS,
    RULE_VERSION,
    SOURCE_ID,
    SOURCE_LOCATOR,
    audit_contract,
    classify_clauses,
    propose_amendment,
)

__all__ = [
    "EXTRA_CATEGORIES",
    "PARTICULARS",
    "RULE_VERSION",
    "SOURCE_ID",
    "SOURCE_LOCATOR",
    "audit_contract",
    "classify_clauses",
    "propose_amendment",
]
