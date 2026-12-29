"""Professional UI (Agent 16): dashboard + Finding trace view.

Lead mounts this router in ``app/main.py`` (lead-owned); this module does
not edit ``main``. Server-rendered HTML via Jinja2 with autoescape on for
every template. No external assets, no scripts.

Routes:
- ``GET /pro``          dashboard from passed-in metrics (empty by default;
                        ``?demo=1`` renders fixed synthetic demo metrics)
- ``GET /pro/findings/{sample}``  static SAMPLE finding trace. The sample
                        label is echoed (escaped); any label renders the
                        canonical synthetic sample finding.
"""
from __future__ import annotations

import json
from datetime import date

from fastapi import APIRouter
from fastapi.responses import HTMLResponse
from jinja2 import Environment
from markupsafe import Markup

from app.modules.dashboard.metrics import build_dashboard_summary
from app.ui.strings import t
from app.ui.theme import html_theme_attr

router = APIRouter(prefix="/pro", tags=["professional"])
pro_router = router

# Fixed synthetic "today" for the demo dashboard — no clock is read, and the
# date is labelled synthetic wherever it is shown as a demo fixture.
DEMO_AS_OF = date(2026, 12, 15)

# Canonical static SAMPLE finding (docs/CONTRACTS.md shape). The source ref
# is deliberately labelled synthetic — it is not a legal citation. The
# inputs trace contains one synthetic untrusted-text value to demonstrate
# that extracted/document text is escaped, never executed.
SAMPLE_FINDING = {
    "rule_id": "SAMPLE-TRACE-001",
    "rule_version": "sample/0.1",
    "status": "unknown",
    "explanation_plain": (
        "SAMPLE trace only: the employee response is missing from this "
        "synthetic record, so this sample check cannot be cleared on this "
        "record. Obtain the response before relying on the trace."
    ),
    "source_refs": [
        {
            "source_id": "SYNTHETIC-SAMPLE-SOURCE",
            "section": "Sample section 1 (synthetic — not a legal citation)",
            "locator": "Sample locator, synthetic page 1",
        }
    ],
    "inputs": {
        "employee_response": "missing (synthetic sample)",
        "sample_case_id": "CASE-SAMPLE-001",
        "untrusted_document_text": "<script>alert('xss')</script>",
    },
    "missing": ["employee_response"],
    "conflicts": [
        "Sample rota date differs between synthetic statement A and statement B."
    ],
    "remediation": (
        "Record the employee response and resolve the synthetic date "
        "conflict, then rerun the check. Synthetic example only."
    ),
}

SAMPLE_FINDINGS = {
    "sample": SAMPLE_FINDING,
    "sample-1": SAMPLE_FINDING,
    "demo": SAMPLE_FINDING,
    "missing-employee-response": SAMPLE_FINDING,
}

_DEMO_CASES = [
    {"id": "CASE-SAMPLE-001", "status": "intake",
     "opened_date": date(2026, 12, 1)},
    {"id": "CASE-SAMPLE-002", "status": "closed",
     "opened_date": date(2026, 11, 1), "closed_date": date(2026, 11, 11)},
    {"id": "CASE-SAMPLE-003", "status": "closed",
     "opened_date": date(2026, 11, 1), "closed_date": date(2026, 11, 21)},
    {"id": "CASE-SAMPLE-004", "status": "fact_review",
     "opened_date": date(2026, 12, 5)},
]

_DEMO_FINDINGS = [
    SAMPLE_FINDING,
    {
        "rule_id": "SAMPLE-TRACE-002",
        "rule_version": "sample/0.1",
        "status": "supported_finding",
        "explanation_plain": "Synthetic sample finding with no missing inputs.",
        "source_refs": [],
        "inputs": {"sample_case_id": "CASE-SAMPLE-004"},
        "missing": [],
        "conflicts": [],
        "remediation": None,
    },
    {
        "rule_id": "SAMPLE-TRACE-003",
        "rule_version": "sample/0.1",
        "status": "unavailable",
        "explanation_plain": "Synthetic unavailable-coverage sample.",
        "source_refs": [],
        "inputs": {},
        "missing": ["verified_source"],
        "conflicts": [],
        "remediation": None,
    },
]

_DEMO_TASKS = [
    {"id": "TASK-SAMPLE-001", "verified": True, "due_date": date(2026, 12, 14)},
    {"id": "TASK-SAMPLE-002", "verified": True, "due_date": date(2026, 12, 15)},
    {"id": "TASK-SAMPLE-003", "verified": True, "due_date": date(2026, 12, 20)},
    {"id": "TASK-SAMPLE-004", "verified": False, "due_date": date(2026, 12, 10)},
    {"id": "TASK-SAMPLE-005", "verified": False, "due_date": None},
    {"id": "TASK-SAMPLE-006", "verified": True, "status": "completed",
     "due_date": date(2026, 12, 1)},
]

_DEMO_CORRECTIONS = [
    {"corrected": True},
    {"corrected": False},
    {"corrected": True},
]


def empty_dashboard_metrics(as_of=DEMO_AS_OF):
    """Zero-state dashboard metrics: every denominator is 0, rates are None."""
    return build_dashboard_summary([], [], [], as_of=as_of)


def demo_dashboard_metrics(as_of=DEMO_AS_OF):
    """Fixed synthetic demo metrics (labelled DEMO wherever rendered)."""
    return build_dashboard_summary(
        _DEMO_CASES,
        _DEMO_FINDINGS,
        _DEMO_TASKS,
        as_of=as_of,
        correction_items=_DEMO_CORRECTIONS,
    )


# ---------------------------------------------------------------- rendering

_JINJA = Environment(autoescape=True)

_PARCHMENT_TOKENS = "--navy:#16242a;--teal:#175c5b;--teal-h:#114746;--bg:#e6e1d6;--card:#f6f3ec;--surface-alt:#dbd5c8;--ink:#1e2326;--heading:#16242a;--mut:#4d5357;--line:#c4bdb0;--line-strong:#888072;--rule-strong:#16242a;--copper:#7a4515;--copper-bg:#f1e4d4;--copper-bd:#8f531d;--warn:#6f4306;--warn-bg:#f2e6cb;--warn-bd:#87540b;--focus-ring:#16242a;--focus-halo:#f6f3ec;color-scheme:light"
_OBSIDIAN_TOKENS = "--navy:#243842;--teal:#58b8b3;--teal-h:#70cac5;--bg:#0c1013;--card:#151c21;--surface-alt:#1d262d;--ink:#e6e2da;--heading:#f0ece3;--mut:#a3aeb5;--line:#2b363e;--line-strong:#5c6f7c;--rule-strong:#5c6f7c;--copper:#e09f5e;--copper-bg:#291e14;--copper-bd:#b8793d;--warn:#e5b864;--warn-bg:#282012;--warn-bd:#b48636;--focus-ring:#6ecac5;--focus-halo:#0c1013;color-scheme:dark"

_CSS = f"""
:root{{{_PARCHMENT_TOKENS}}}
@media (prefers-color-scheme: dark){{
  :root:not([data-theme="parchment"]){{{_OBSIDIAN_TOKENS}}}
}}
[data-theme="obsidian"]{{{_OBSIDIAN_TOKENS}}}
[data-theme="parchment"]{{{_PARCHMENT_TOKENS}}}
*{{box-sizing:border-box}}
body{{font-family:system-ui,-apple-system,"Segoe UI",Roboto,"Helvetica Neue",Arial,sans-serif;margin:2rem auto;max-width:62rem;padding:0 1.25rem;line-height:1.52;background:var(--bg);color:var(--ink)}}
h1,h2{{font-family:Georgia,Cambria,"Times New Roman",Times,serif;color:var(--heading);letter-spacing:-0.01em}}
h1{{font-size:1.8rem;border-bottom:2px solid var(--rule-strong);padding-bottom:.35rem;margin-top:0}}
h2{{font-size:1.25rem;border-bottom:1px solid var(--line);padding-bottom:.2rem;margin-top:1.5rem}}
a{{color:var(--teal);text-underline-offset:2px}}
a:hover{{color:var(--teal-h)}}
table{{border-collapse:collapse;width:100%;margin:.6rem 0 1.4rem;background:var(--card);font-variant-numeric:tabular-nums}}
th,td{{border:1px solid var(--line);padding:.48rem .65rem;text-align:left;vertical-align:top}}
th{{background:var(--surface-alt);color:var(--heading);font-size:.78rem;font-weight:700;text-transform:uppercase;letter-spacing:.04em;border-top:2px solid var(--rule-strong);border-bottom:1px solid var(--line-strong)}}
.banner{{border:1px solid var(--warn-bd);border-left:4px solid var(--warn-bd);background:var(--warn-bg);color:var(--ink);border-radius:2px;padding:.68rem .95rem;margin-bottom:1rem}}
.sample{{border:1px solid var(--copper-bd);border-left:4px solid var(--copper-bd);background:var(--copper-bg);color:var(--ink);border-radius:2px;padding:.68rem .95rem;margin-bottom:1rem}}
:focus-visible{{outline:3px solid var(--focus-ring);outline-offset:2px;box-shadow:0 0 0 2px var(--focus-halo)}}
code{{font-family:ui-monospace,SFMono-Regular,Menlo,Monaco,Consolas,"Liberation Mono",monospace;font-size:.88em}}
@media print{{
  :root,[data-theme="obsidian"],[data-theme="parchment"]{{--bg:#fff;--card:#fff;--surface-alt:#f2f2f2;--ink:#111;--heading:#111;--mut:#333;--line:#999;--line-strong:#333;--rule-strong:#111;--teal:#111;--copper-bg:#fff;--copper-bd:#333;--warn-bg:#fff;--warn-bd:#333;color-scheme:light}}
  body{{background:#fff;color:#111;max-width:none;margin:0;padding:0;font-size:11pt}}
  table,.banner,.sample{{break-inside:avoid;background:#fff;color:#111;border-color:#555}}
  th{{background:#eee !important;color:#111 !important}}
  a{{color:#111;text-decoration:underline}}
}}
"""

_DASHBOARD_TEMPLATE = """<!doctype html>
<html lang="en"{{ theme_attr }}><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Professional dashboard — Labour Shield</title>
<style>""" + _CSS + """</style></head><body>
<h1>Professional dashboard</h1>
<p class="banner"><strong>{{ banner }}</strong><br>{{ english_fallback }}</p>
<p>Mode: <strong>{{ mode_label }}</strong> &middot; Formula version:
<code>{{ formula_version }}</code> &middot; As of: {{ as_of }}</p>
<p>No employee risk scores, probabilities or predicted outcomes are shown.
Every rate is displayed with its denominator; a rate with denominator 0 is
shown as &mdash;, never as 0%.</p>

<h2>Open cases by status</h2>
{% if case_rows %}
<table><thead><tr><th scope="col">Status</th><th scope="col">Open cases</th></tr></thead>
<tbody>{% for row in case_rows %}<tr><td>{{ row.status }}</td><td>{{ row.count }}</td></tr>{% endfor %}</tbody></table>
{% else %}
<p>No open cases in scope (0 cases supplied).</p>
{% endif %}
<p>Cases supplied: {{ cases_total }} &middot; Open: {{ open_cases_total }} &middot;
Closed (administrative): {{ closed_cases_total }}</p>

<h2>Tasks due &mdash; verified and tentative reported separately</h2>
<p>{{ tasks_note }}</p>
<table><thead><tr><th scope="col">Certainty</th><th scope="col">Open tasks</th>
<th scope="col">Due on/before as-of</th><th scope="col">Overdue</th>
<th scope="col">Due today</th><th scope="col">Due after as-of</th>
<th scope="col">Missing due date</th><th scope="col">Completed (excluded)</th></tr></thead>
<tbody>{% for row in task_rows %}
<tr><td>{{ row.label }}</td><td>{{ row.open_total }}</td><td>{{ row.due }}</td>
<td>{{ row.overdue }}</td><td>{{ row.due_today }}</td><td>{{ row.due_after }}</td>
<td>{{ row.missing_due_date }}</td><td>{{ row.completed_excluded }}</td></tr>
{% endfor %}</tbody></table>

<h2>Evidence completeness</h2>
<p>Complete: {{ evidence_complete }} of {{ evidence_denominator }} assessed
(including unknowns in the denominator).
Rate: <strong>{{ evidence_rate }}</strong>
{% if evidence_denominator == 0 %} (denominator 0 &mdash; no rate; not 0%){% endif %}<br>
Missing: {{ evidence_missing }} &middot; Unknown: {{ evidence_unknown }} &middot;
Not applicable (excluded from denominator): {{ evidence_not_applicable }}</p>

<h2>Unsupported coverage</h2>
<p>Unavailable/unsupported findings: {{ unsupported_count }} of
{{ unsupported_total }} supplied.
{% if unsupported_rule_ids %}Rule IDs: {% for rid in unsupported_rule_ids %}<code>{{ rid }}</code>{% if not loop.last %}, {% endif %}{% endfor %}{% else %}None recorded.{% endif %}</p>

<h2>Median administrative resolution time (closed cases only)</h2>
<p>{% if median_days is none %}No closed cases with usable dates
(n = {{ median_n }}) &mdash; no median; not 0 days.{% else %}Median:
{{ median_days }} days (n = {{ median_n }} closed cases).{% endif %}</p>

<h2>Correction rate</h2>
<p>Corrected: {{ corrected }} of {{ correction_denominator }} assessed.
Rate: <strong>{{ correction_rate_text }}</strong>
{% if correction_denominator == 0 %} (denominator 0 &mdash; no rate; not 0%){% endif %}<br>
Not corrected: {{ correction_not_corrected }} &middot; Unknown/not assessed:
{{ correction_unknown }}</p>

<p><a href="/pro/findings/sample">Open the SAMPLE finding trace</a></p>
</body></html>
"""

_FINDING_TEMPLATE = """<!doctype html>
<html lang="en"{{ theme_attr }}><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Finding trace (SAMPLE) — Labour Shield</title>
<style>""" + _CSS + """</style></head><body>
<h1>Finding trace</h1>
<p class="sample"><strong>SAMPLE &mdash; synthetic demo data only.
Not legal advice.</strong> Requested sample label: <code>{{ sample_label }}</code></p>

<h2>Finding</h2>
<table><tbody>
<tr><th scope="row">Rule</th><td><code>{{ rule_id }}</code> version <code>{{ rule_version }}</code></td></tr>
<tr><th scope="row">Status</th><td>{{ status }} (text label — status is never shown by colour alone)</td></tr>
</tbody></table>
<p>{{ explanation }}</p>

<h2>Source references</h2>
{% if source_rows %}
<table><thead><tr><th scope="col">Source ID</th><th scope="col">Section</th><th scope="col">Locator</th></tr></thead>
<tbody>{% for row in source_rows %}<tr><td><code>{{ row.source_id }}</code></td><td>{{ row.section }}</td><td>{{ row.locator }}</td></tr>{% endfor %}</tbody></table>
{% else %}
<p>No source references supplied in this sample. Treat coverage as
unverified/unavailable in scope; no citation is invented here.</p>
{% endif %}

<h2>Input trace (exact inputs supplied)</h2>
{% if input_rows %}
<table><thead><tr><th scope="col">Input</th><th scope="col">Value supplied</th></tr></thead>
<tbody>{% for row in input_rows %}<tr><td><code>{{ row.key }}</code></td><td>{{ row.value }}</td></tr>{% endfor %}</tbody></table>
{% else %}
<p>No inputs recorded in this sample.</p>
{% endif %}

<h2>Missing</h2>
{% if missing_items %}<ul>{% for item in missing_items %}<li>{{ item }}</li>{% endfor %}</ul>
{% else %}<p>None recorded in this sample (this records the sample only; it does not prove nothing is missing).</p>{% endif %}

<h2>Conflicts</h2>
{% if conflict_items %}<ul>{% for item in conflict_items %}<li>{{ item }}</li>{% endfor %}</ul>
{% else %}<p>None recorded in this sample.</p>{% endif %}

<h2>Remediation recorded</h2>
<p>{{ remediation }}</p>
<p><a href="/pro">Back to the professional dashboard</a></p>
</body></html>
"""


def _format_value(value):
    if value is None:
        return "— (None recorded; missing is not treated as false or zero)"
    if isinstance(value, (dict, list, tuple, set)):
        return json.dumps(value, sort_keys=True, default=str)
    return str(value)


def _format_rate(rate):
    return "—" if rate is None else f"{rate:.1%}"


def _format_number(value):
    if value is None:
        return None
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value)


def render_dashboard(metrics=None, *, demo=False):
    """Render the dashboard HTML from passed-in metrics (empty by default)."""
    if metrics is None:
        metrics = demo_dashboard_metrics() if demo else empty_dashboard_metrics()
    tasks = metrics.get("tasks_due") or {}
    evidence = metrics.get("evidence_completeness") or {}
    unsupported = metrics.get("unsupported_coverage") or {}
    median = metrics.get("median_admin_resolution_days") or {}
    correction = metrics.get("correction_rate") or {}
    case_rows = [
        {"status": status, "count": count}
        for status, count in sorted((metrics.get("open_cases_by_status") or {}).items())
    ]
    task_rows = []
    for key, label in (
        ("verified", "Verified deadlines"),
        ("tentative", "Tentative (never merged into verified)"),
        ("unknown", "Unknown certainty"),
    ):
        bucket = tasks.get(key) or {}
        task_rows.append({
            "label": label,
            "open_total": bucket.get("open_total", 0),
            "due": bucket.get("due", 0),
            "overdue": bucket.get("overdue", 0),
            "due_today": bucket.get("due_today", 0),
            "due_after": bucket.get("due_after", 0),
            "missing_due_date": bucket.get("missing_due_date", 0),
            "completed_excluded": bucket.get("completed_excluded", 0),
        })
    context = {
        "theme_attr": Markup(html_theme_attr()),
        "banner": t("prototype_banner"),
        "english_fallback": t("english_fallback"),
        "mode_label": (
            "DEMO — synthetic sample metrics only (not measurements)"
            if demo else "Empty (no cases supplied)"
        ),
        "formula_version": metrics.get("formula_version", "—"),
        "as_of": metrics.get("as_of") or "—",
        "case_rows": case_rows,
        "cases_total": metrics.get("cases_total", 0),
        "open_cases_total": metrics.get("open_cases_total", 0),
        "closed_cases_total": metrics.get("closed_cases_total", 0),
        "tasks_note": tasks.get("split_note", ""),
        "task_rows": task_rows,
        "evidence_complete": evidence.get("numerator", 0),
        "evidence_denominator": evidence.get("denominator", 0),
        "evidence_rate": _format_rate(evidence.get("rate")),
        "evidence_missing": evidence.get("missing", 0),
        "evidence_unknown": evidence.get("unknown", 0),
        "evidence_not_applicable": evidence.get("not_applicable", 0),
        "unsupported_count": unsupported.get("count", 0),
        "unsupported_total": unsupported.get("total", 0),
        "unsupported_rule_ids": unsupported.get("rule_ids") or [],
        "median_days": _format_number(median.get("median_days")),
        "median_n": median.get("n", 0),
        "corrected": correction.get("corrected", 0),
        "correction_denominator": correction.get("denominator", 0),
        "correction_rate_text": _format_rate(correction.get("rate")),
        "correction_not_corrected": correction.get("not_corrected", 0),
        "correction_unknown": correction.get("unknown", 0),
    }
    return _JINJA.from_string(_DASHBOARD_TEMPLATE).render(**context)


def render_finding(finding, sample="sample"):
    """Render one Finding dict (CONTRACTS shape) as a professional trace."""
    finding = finding or {}
    source_rows = []
    for ref in finding.get("source_refs") or []:
        if isinstance(ref, dict):
            source_rows.append({
                "source_id": ref.get("source_id") or "— not supplied",
                "section": ref.get("section") or "— not supplied",
                "locator": ref.get("locator") or "— not supplied",
            })
        else:
            source_rows.append({
                "source_id": str(ref),
                "section": "— not supplied",
                "locator": "— not supplied",
            })
    inputs = finding.get("inputs") or {}
    input_rows = [
        {"key": str(key), "value": _format_value(inputs[key])}
        for key in sorted(inputs, key=str)
    ]
    context = {
        "theme_attr": Markup(html_theme_attr()),
        "sample_label": str(sample),
        "rule_id": finding.get("rule_id") or "— not supplied",
        "rule_version": finding.get("rule_version") or "— not supplied",
        "status": finding.get("status") or "unknown",
        "explanation": finding.get("explanation_plain")
        or finding.get("explanation") or "— no explanation recorded in this sample.",
        "source_rows": source_rows,
        "input_rows": input_rows,
        "missing_items": [str(v) for v in (finding.get("missing") or [])],
        "conflict_items": [str(v) for v in (finding.get("conflicts") or [])],
        "remediation": finding.get("remediation")
        or "— none recorded in this sample.",
    }
    return _JINJA.from_string(_FINDING_TEMPLATE).render(**context)


# ---------------------------------------------------------------- routes

@router.get("", response_class=HTMLResponse)
@router.get("/", response_class=HTMLResponse)
def pro_dashboard(demo: bool = False):
    """Phase 2: the professional workspace overview (interactive dashboard).

    Metric semantics remain those of render_dashboard/build_dashboard_summary;
    the workspace renders them as KPI cards from the personal (or demo) synthetic vault.
    """
    from app.ui.workspace import render_overview

    return HTMLResponse(render_overview("demo" if demo else "real", demo))


@router.get("/findings/{sample:path}", response_class=HTMLResponse)
def pro_finding_sample(sample: str):
    """Static SAMPLE finding trace (any label renders the canonical sample)."""
    finding = SAMPLE_FINDINGS.get(sample, SAMPLE_FINDING)
    return HTMLResponse(render_finding(finding, sample=sample))


__all__ = [
    "router",
    "pro_router",
    "SAMPLE_FINDING",
    "SAMPLE_FINDINGS",
    "DEMO_AS_OF",
    "empty_dashboard_metrics",
    "demo_dashboard_metrics",
    "render_dashboard",
    "render_finding",
]
