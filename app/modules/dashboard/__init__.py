"""Dashboard metrics package (Agent 16). Pure functions, no I/O."""

from .metrics import (
    METRICS_VERSION,
    SUPPRESSED_LABEL,
    aggregate_group_comparison,
    build_dashboard_summary,
    correction_counts,
    correction_rate,
    evidence_completeness,
    median_admin_resolution_days,
    open_cases_by_status,
    tasks_due,
    unsupported_coverage,
)

__all__ = [
    "METRICS_VERSION",
    "SUPPRESSED_LABEL",
    "aggregate_group_comparison",
    "build_dashboard_summary",
    "correction_counts",
    "correction_rate",
    "evidence_completeness",
    "median_admin_resolution_days",
    "open_cases_by_status",
    "tasks_due",
    "unsupported_coverage",
]
