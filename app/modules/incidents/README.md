# Agent 7 — Incident intake + progressive discipline

Pure functions over plain dicts/`date`s (no I/O, no clock, no DB), per `docs/CONTRACTS.md`.
Synthetic data only. This module records what is present, missing, or conflicting in a
case dict. It never states whether alleged behaviour occurred, never treats an
allegation as proof, and never recommends an outcome or penalty for a person.
Cards/history are options and records, not steps in a ladder.

## API (`app/modules/incidents/incidents.py`, re-exported from the package)

### `build_chronology(events) -> {"events": [...], "conflicts": [...]}`
- Events are dicts; date read from the first present of `date`, `event_date`,
  `timestamp`, `occurred_at`, `occurred_on`, `datetime` (ISO string or
  `date`/`datetime`). Identity is `event_id`/`id`/`action_id`, else normalised title.
- Returns deep copies sorted by (date, identity, title, canonical content);
  undated events sort last. **Shuffling the input yields identical output**
  (verified over all permutations in tests); inputs are never mutated and no
  record is ever dropped.
- Conflicts (all records kept; nothing silently picked):
  - `conflicting_dates_for_same_event` — same `event_id` with different dates, or
    same title with no `event_id` and different dates. Distinct `event_id`s are
    distinct events even if titles repeat (e.g. recurring lateness).
  - `duplicate_timestamp` — distinct events sharing one timestamp (date-only
    precision cannot separate times within a day, so this is "check", not "error").
  - `duplicate_record` — same event recorded repeatedly with the same date.
  - `out_of_order_sequence` — explicit `sequence`/`order`/`seq` disagrees with dates.
  - `response_before_allegation` / `response_link_unresolved` — an event linking via
    `in_response_to`/`responds_to`/`response_to`/`responds_to_event_id` is dated
    before its target, or the target `event_id` is absent.
  - `missing_or_invalid_date` — no readable ISO date; no date is invented.
  - `events_missing` — `events is None` (missing input is not an empty chronology).

### `assess_incident(case) -> list[Finding]`
Findings use `app.core.findings.finding` (contract shape; statuses from `STATUSES`).
One finding per check, in fixed order:
`INCIDENT_ALLEGATION_RECORDED`, `INCIDENT_POLICY_VERSION_REFERENCED`,
`INCIDENT_WITNESSES_LISTED`, `INCIDENT_EVIDENCE_LINKED`,
`INCIDENT_EMPLOYEE_RESPONSE_RECORDED`, `INCIDENT_DISPUTED_FACTS_RECORDED`, plus
`INCIDENT_CHRONOLOGY_CONFLICTS` only when the case supplies events.

Case aliases recognised: allegation (`allegation`, `allegations`, `allegation_text`);
policy (`policy_ref`, `policy_reference`, `policy_version`,
`applicable_policy_version`, `policy_id`, `rule_ref`, `rule_reference`,
`rule_version`, `policy`); witnesses (`witnesses`, `witness_refs`, `witness_list`);
evidence (`evidence`, `evidence_links`, `evidence_refs`, `evidence_link_refs`,
`linked_evidence`); response (`employee_response`, `employee_response_text`,
`employee_reply`, `response`); disputed facts (`disputed_facts`,
`disputed_fact_refs`, or `disputed_facts_recorded: true`); events (`events`,
`chronology`, `timeline`); optional caller-supplied `source_refs` are passed through.

Status semantics (the heart of the module):
- Key absent/`None` → `unknown` with the field in `missing` (missing ≠ false).
- Present but empty → `potential_concern` — except a missing policy/rule version,
  which is always `potential_concern`, and a missing employee response, which is
  always `unknown`: absence is *not* agreement or refusal, and the case cannot be
  cleared on that check until a response (or an explicit recorded refusal after
  being given the opportunity) is present.
- Recorded/present → `no_issue_in_scope`, meaning only "recorded in this input",
  never "the allegation is correct" (`supported_finding` is never emitted here).
- An allegation with no linked evidence is flagged as allegation-only: a statement
  is not proof. A present-but-empty `disputed_facts: []` counts as a completed
  recording (count 0); an absent disputed-facts field is `unknown`.
- `rule_version` is this module's version (`incidents-1.0.0`), not a legal
  rule-pack version; no legal citations are asserted here.

### `progressive_history(actions, as_at=None) -> dict`
- Entries sorted by date (deterministic, order-independent); split into
  `counselling` / `warnings` / `other_or_unknown_type` by type text
  (`counsell*` → counselling, `warn*` → warning, other text → `other`, no type →
  `unknown`; types are never guessed). US spelling `counseling` also recognised.
- Acknowledgement normalised to `acknowledged` / `refused` / `not_recorded` /
  `unknown` from `employee_acknowledgement`/`employee_acknowledgment`/
  `acknowledgement`/`acknowledgment`/`acknowledged` (bool `True`→acknowledged,
  `False`→refused by documented convention) or explicit refusal keys.
- Contested (`contested`/`disputed` flags or `status` containing
  contest/disput/challeng) entries also appear in the separate `contested` list.
- **Expiry only from an explicitly recorded expiry date**
  (`expiry_date`/`expires_on`/`expiry`/`valid_until`/`expire_date`) judged against
  caller-supplied `as_at` (before → `expired`; on/after → `active`). There is no
  universal/default warning duration. Absent/unreadable expiry →
  `"expiry unknown"`; expiry recorded but no `as_at` →
  `"expiry recorded - as-at date needed"` (in neither list). Unparseable `as_at`
  raises `ValueError`. Pure function: no clock is read.

### `corrective_alternatives(case) -> list[action-card dicts]`
Cards: `informal_resolution`, `counselling_conversation`, `investigation`,
`qualified_review` (always, each with `triggered_by`), plus
`do_nothing_pending_information` **only** when intake essentials are missing
(allegation, evidence, employee response, policy reference, witnesses, or a
disputed-facts recording — an absent disputed-facts field counts as missing).
Each card states when to consider it, evidence needed, who should review, and how
to check completion, and carries the note that the cards are alternatives, not an
automatic sequence.

## Limits
- Intake/recording quality only: whether a recorded response is adequate, whether
  evidence supports anything, alternative explanations and fairness are Agent 9's
  (`app/modules/challenge/`) checks; substantive dismissal procedure is Agent 3's.
  `app/rules/dismissal.py` was not present when this module was written, so only
  the shared Finding statuses from `app/core/findings.py` are reused.
- Only ISO dates are read; ambiguous formats are treated as missing, not guessed.
- "Recorded" means present and non-empty in the supplied dict; provenance of the
  dict itself (who entered it) is out of scope here.

## Tests
`.venv/bin/python -m pytest tests/incidents -q` — conflicting dates surfaced,
missing response blocks clear, allegation-only flagged, expired/contested history
distinguished, chronology order-independence over all permutations, no
guilt/outcome language in any output, inputs never mutated.
