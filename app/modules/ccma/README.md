# CCMA workspace (Agent 12)

Prototype only, synthetic data only. Administrative capture/review of a
received CCMA/bargaining-council notice. **No filing/submission function
exists in this module** and none may be added here; deadlines are never
computed here.

## Files

- `workspace.py` — `capture_notice`, `review_notice`, `admin_checklist`,
  `checklist_summary`, `OFFICIAL_LINKS*` constants.
- Tests: `tests/ccma/test_workspace.py`
  (run: `.venv/bin/python -m pytest tests/ccma -q` from repo root).

## `capture_notice(data) -> dict`

Canonical fields: `forum_question` (`ccma` | `bargaining_council` |
`unknown`; missing/blank → `unknown`; aliases `Bargaining Council`,
`bargaining-council`, `CCMA` normalised), `referral_type` (trimmed
string preserved verbatim, missing → `None`; no taxonomy is imposed),
`event_date` / `service_date` / `received_date` (ISO `YYYY-MM-DD`
→ `date`, or a `date`/`datetime`; missing → `None`, never guessed),
`condonation_indicator` (`True`/`False`/`"unknown"`; missing →
`"unknown"`, never `False`), `disputed_trigger` (`True`/`False`/`None`;
missing → `None`, never `False`). Invalid values raise `ValueError`
naming the field (e.g. `service_date: invalid ISO date ...`).
Unknown extra keys are ignored — use canonical names.

## `review_notice(notice, date_assessment=None) -> dict`

Returns `{"findings": [Finding], "tasks": [...], "deadline_display":
{...}, "notice": <captured notice>}`. Findings use
`app.core.findings.finding` shape/version `ccma_workspace/v1`.
This workspace emits **no cleared outcome at all** (no
`supported_finding` / `no_issue_in_scope`):

| Condition | Finding |
|---|---|
| forum `unknown` | `manual_review` (`ccma_workspace.forum`) |
| `disputed_trigger=True` | `manual_review` (`…disputed_trigger`) |
| `disputed_trigger` unrecorded (`None`) | `unknown` |
| `event_date` missing | `unknown` |
| `service_date` missing | `potential_concern`, remediation `obtain proof of service` |
| `referral_type` missing | `unknown` |
| `condonation_indicator=True` | `manual_review` — CCMA/court decides, tool does not |
| `condonation_indicator="unknown"` | `unknown` |
| deadline | always an `unknown` passive-display finding (below) |

### Deadline display (Agent 5 pass-through)

At implementation time `app/rules/ccma_dates.py` (Agent 5) was **not
present**, so the assessment shape is read tolerantly. The workspace
only displays, never computes. Assessment keys read (top-level, then
nested `inputs`): deadline `deadline_date|deadline|computed_deadline|
tentative_deadline|calculated_deadline|due_date`; anchor
`anchor_date|anchor|anchor_basis|basis|trigger_date|event_date`;
versions `rule_version|rule_pack_version|pack_version` and
`computation_version|calculation_version|version`; verified-ness from
`verified`/`is_verified` booleans or `status`-like strings containing
`verified` (but not `unverified`). Label is `TENTATIVE` unless the
assessment explicitly says verified, then `VERIFIED` (per assessment).
Anchor/version are shown as supplied, or "not supplied" — never inferred.

The deadline value is **suppressed** (`deadline_display.deadline=None`,
finding `unknown`) when forum is unresolved, the trigger is disputed
or its status unrecorded, event/service dates are missing, or no
assessment/deadline was supplied.

## `admin_checklist(notice)` / `checklist_summary(tasks)`

Six tasks in order: Verify forum, Confirm trigger date, Locate service
proof, Identify referral type, Prepare index, Qualified review. Each is
`{title, done: bool, source}`. `done` = capture step present (forum
asserted; event date present **and** `disputed_trigger is False`;
service date present; referral type present) — not legal verification.
Prepare index / Qualified review are human steps, always `False`.
`checklist_summary` returns counts only (`done`/`total`/`remaining`/
`complete`), e.g. a full capture scores 4/6.

## Official links — unverified, intentionally empty

`OFFICIAL_LINKS = []`, `OFFICIAL_LINKS_STATUS = "unverified"`. Spec §5
lists `ccma.org.za` / `cmsonline.ccma.org.za` as leads; fetch was
attempted 2026-12-15 and failed (transport/SSL error in this
environment), so per instructions no link is enabled. Verify directly
before ever displaying them.

## Verification status

- Workspace rules: administrative fail-closed checks only; no legal
  rule is asserted here (deadline/forum/condonation law belongs to
  Agent 5 / qualified review). Findings carry no legal source refs
  except refs passed through on a supplied assessment.
- Tests: `tests/ccma` — run result in the Agent 12 report.
