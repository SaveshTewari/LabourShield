# Dashboard metrics + Professional UI (Agent 16)

Owned files: `app/modules/dashboard/metrics.py`, `app/ui/pro.py`,
`tests/dashboard/`. Lead-owned `app/main.py` is **not** edited here; the
lead mounts the router (snippet below).

## `app/modules/dashboard/metrics.py` — pure functions

No I/O, no DB, no clock. Callers pass plain lists of dicts and, where dates
matter, an explicit `as_of`. Every rate is returned with its numerator and
denominator; a zero denominator yields `rate=None`, never `0`/`0%`. Missing
is never cast to false/zero. No employee risk scores, no probabilities, no
predicted outcomes are computed anywhere in this module.

| Function | Input shape (dict fields) | Returns |
|---|---|---|
| `open_cases_by_status(cases)` | `status` | `{status: count}` for non-closed cases, keys sorted. Closed = `closed`/`human_closed`. Missing status → `"unknown"` (counted, not dropped). |
| `tasks_due(tasks, as_of)` | `due_date` (or `due_on`/`deadline`/`due_at`), certainty via `certainty`/`deadline_certainty` or `verified: bool`, optional `status`, `id`/`task_id` | `{as_of, verified, tentative, unknown, split_note}`. **Tentative is never merged into verified**; unrecognised/missing certainty → `unknown`. Each bucket: `open_total`, `due` (on/before as-of, incl. overdue), `overdue`, `due_today`, `due_after`, `missing_due_date`, `completed_excluded`, sorted `task_ids_due`. Completed/done/cancelled tasks are excluded from open counts. Invalid/missing `as_of` raises `ValueError` (no clock is read). |
| `evidence_completeness(items)` | checklist items (`evidence_state`/`present`…) or Finding dicts (`status`, `missing`, `conflicts`) | `{numerator, denominator, rate, complete, missing, unknown, not_applicable, total_items}`. Unknowns and `unavailable` findings **are in the denominator**; `not_applicable` is excluded and reported separately. `rate=None` when denominator is 0. |
| `unsupported_coverage(findings)` | Finding dicts | `{count, total, denominator, rule_ids, unsupported_rule_ids}`. Counts `status="unavailable"` or `coverage_status="unsupported"`. |
| `median_admin_resolution_days(cases)` | closed cases with `resolution_days`-style numbers or opened/closed dates | `(median, n)` tuple; `(None, 0)` when no closed case has usable data. Closed cases only; missing/negative values excluded from `n`. Unit = days. |
| `correction_rate(items)` | `corrected: bool`, or `correction_status`, or before/after recheck pair (`before_status` issue + `after_status`) | `{corrected, total_assessed, denominator, rate, not_corrected, unknown, total_items}`. `rate=None` if denominator 0. Items without correction information are `unknown`, excluded from the denominator (not counted as uncorrected). A before/after pair counts corrected only when after is `no_issue_in_scope`; unknown/manual rechecks never clear an issue. Companion: `correction_counts(items) -> (corrected, total_assessed)`. |
| `aggregate_group_comparison(records, group_by, value_by=None)` | `group_by`/`value_by`: field names or callables | `{label: summary}` sorted by label. Groups with `n < 5` map to the exact string `"suppressed (n<5)"` with nothing else disclosed. Groups `n >= 5` map to `{n, values_n, missing_values, median}` (`median=None` when no numeric values / no `value_by`). Missing group label → `"unknown"`. |
| `build_dashboard_summary(cases, findings, tasks, *, as_of, correction_items=None, group_records=None, group_by=None, value_by=None)` | as above | One dict combining all of the above plus `formula_version` (`"dashboard-metrics/1.0"`), `as_of`, `open_cases_total`, `cases_total`, `closed_cases_total`, `median_admin_resolution_days: {median_days, n, unit, closed_only}`, and `group_comparison` (`None` unless `group_by` given). `correction_items` defaults to `findings`. |

`SUPPRESSED_LABEL = "suppressed (n<5)"`, `MIN_GROUP_N = 5`,
`METRICS_VERSION = "dashboard-metrics/1.0"` are exported.

## `app/ui/pro.py` — Professional UI router

`APIRouter(prefix="/pro")` exported as both `router` and `pro_router`.
Server-rendered HTML, Jinja2 autoescape on every template, inline CSS only,
no external assets, no scripts. All document/sample text is escaped.

- `GET /pro` — dashboard rendered from passed-in metrics. The route itself
  uses the empty zero state by default (counts 0, rates shown as `—` with
  "denominator 0", median "no closed cases"); `GET /pro?demo=1` renders
  fixed synthetic demo metrics (clearly labelled DEMO, fixed
  `DEMO_AS_OF = 2026-12-15`). Rendering helper for the lead/tests:
  `render_dashboard(metrics=None, *, demo=False)`,
  `empty_dashboard_metrics()`, `demo_dashboard_metrics()`.
- `GET /pro/findings/{sample}` — static **SAMPLE** trace of a Finding dict
  (`SAMPLE_FINDING`, CONTRACTS shape): rule/version, status (text), plain
  explanation, source refs, sorted input trace, missing, conflicts and
  remediation. Any `{sample}` label renders the canonical synthetic sample
  with the label echoed (escaped). The sample's source ref is labelled
  synthetic — not a legal citation. One input holds synthetic untrusted
  text (`<script>alert('xss')</script>`) which must appear as
  `&lt;script&gt;…` in the HTML; tests assert this.
  Helper: `render_finding(finding, sample="sample")`.

Lead integration (in lead-owned `app/main.py`):

```python
from app.ui.pro import router as pro_router
app.include_router(pro_router)
```

## Tests

```bash
.venv/bin/python -m pytest tests/dashboard -q
```

Covers: zero denominators → `None` (evidence, correction, median `(None, 0)`);
verified/tentative split (tentative never merged); suppression at `n=4` vs
`n=5`; median odd/even `n`, closed-only; pro routes return 200 including the
empty zero state; XSS escaping in the sample finding and in the URL label;
determinism under shuffled input; no risk/probability/score keys in summaries.
