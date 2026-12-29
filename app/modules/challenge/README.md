# Case challenger (Agent 9)

`challenge(case) -> list[Finding]` (`app/core/findings.py` contract: plain
dicts in, Finding dicts out — no I/O, no clock, input never mutated).
Findings are sorted by `rule_id`, so input order never changes output.

This is a *structured gap finder for a human reviewer*. It never determines
that any person did or did not do anything, never recommends an outcome for
a person, never orders/scores people, and never uses a sensitive flag as
evidence against anyone. All Findings carry empty `source_refs`: no legal
citation is asserted by these structural checks (per the no-fabrication
rule, unverified sources are not cited).

## Checks (10 substantive + 1 overall)

| rule_id | flags when |
|---|---|
| `CHA_ONE_SIDED_RECORD` | employer evidence/response present but employee side recorded empty, or vice versa → `potential_concern` ("one-sided record"); both recorded empty → concern; a side field absent → `unknown` |
| `CHA_HEARSAY_ONLY` | every statement hearsay-marked and no direct evidence item → `potential_concern` |
| `CHA_STATEMENT_CONTRADICTIONS` | structured `event_date`-like fields or `facts{}`/`assertions{}` values differ across statements → concern, with each pair listed in `Finding.conflicts`. Free text is **not** semantically compared |
| `CHA_RESPONSE_OPPORTUNITY` | recorded false → concern; field absent/None/unrecognisable → `unknown` |
| `CHA_REPRESENTATION_OFFERED` | recorded false → concern; field absent → `unknown` |
| `CHA_ALTERNATIVE_EXPLANATIONS` | `alternative_explanations` empty or absent → concern ("No alternatives recorded"); present → listed verbatim for human review, merits not weighed |
| `CHA_INVESTIGATOR_CONFLICT` | investigator == reporter (case-insensitive) → concern |
| `CHA_DECISION_MAKER_CONFLICT` | decision-maker == reporter → concern |
| `CHA_COMPARABLES_CONSISTENCY` | only matters **explicitly** marked comparable (`comparable: true`) whose recorded `outcome` values differ (subject case included via `outcome`) → concern asking for explanation text. Non-explicit matters are ignored; nobody is ordered |
| `CHA_SENSITIVE_CONTEXT` | pregnancy, illness/health, union/protected activity, or a harassment complaint by the same employee present in flags → `manual_review` escalation, **never** an adverse inference |
| `CHA_OVERALL_READINESS` | meta-finding excluded from its own denominator (see below) |

## Completeness / readiness

`checked/total` counts substantive checks whose status is not `unknown`
(`not_applicable` counts as checked — it was evaluated and is out of scope).
Unknowns stay in the denominator; they are never dropped or treated as
checked. Overall readiness:

- any sensitive `manual_review` → overall `manual_review`, `readiness=not_ready`
- else any `unknown` → overall `unknown`, `readiness=not_ready` (a critical unknown blocks any ready outcome, per spec §8/AGENTS)
- else any `potential_concern` → overall `potential_concern`, `not_ready`
- else → `no_issue_in_scope`, `readiness=ready_for_human_review` (10/10) — readiness for a human to review the record, not a determination on the merits

Inputs expose `completeness` (e.g. `"2/10"`), `checked`, `total`, and the
lists of unknown/concern/manual checks. The fraction is a completeness
count, not a score about any person.

## Input shape tolerated

Agent 7's `app/modules/incidents/` had not been delivered when this was
built, so the challenger accepts the documented aliases below (lead: please
confirm/normalise against the incident intake shape when integrating):

- Sides: `employer_evidence`, `employee_evidence`, `employee_response(s)`,
  or generic `evidence` items classifiable via `side`/`owner`/`provided_by`
- `statements[]`: `statement_id`/`id`, `author`, `event_date` (or
  `incident_date`, `allegation_date`, `date_of_incident`,
  `occurrence_date`), `facts`/`assertions` (dict or `{key,value}` list),
  `hearsay: true` or `kind/type: "hearsay"`
- `response_opportunity_recorded`, `representation_offered` (bool-like:
  bool, `"yes/no"`, recorded/offered dicts accepted)
- `alternative_explanations[]`
- `reporter`, `investigator`, `decision_maker` (string or `{id|name}`)
- `comparables[]`: `matter_id`, `comparable: true`, `outcome`,
  `explanation`; subject outcome via case `outcome`
- Sensitive: `sensitive_flags`/`sensitive_contexts`/`flags` (strings,
  dicts of booleans, or `{flag: ...}` items), or booleans
  `pregnancy`, `illness`, `union_activity`/`protected_activity`,
  `harassment_complaint`

Missing ≠ false: an absent field yields `unknown` (except alternatives,
where the brief specifies empty/absent → concern, and comparables, where
no explicit comparable in scope → `not_applicable`).

## Tests

`.venv/bin/python -m pytest tests/challenge -q` — adversarial one-sided
case, contradictory statements, missing both-sides evidence, hearsay-only,
conflicted investigator/decision-maker, protected-activity (and other
sensitive-flag) escalation, order-independence, non-mutation,
unknown-vs-recorded-false, comparables explicit-only, completeness
denominator including unknowns (`2/10` on `{}`), and a clean case reaching
`ready_for_human_review`.
