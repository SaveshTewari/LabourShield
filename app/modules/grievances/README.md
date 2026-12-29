# Grievance module (Agent 8)

Prototype only, synthetic data only. This module records grievance intake,
applies escalation/process checks, and provides a visibility predicate. It
makes **no finding on whether any allegation occurred**, recommends **no
sanction or outcome**, and recommends or requires **no mediation** (mediation
is never a finding/remediation of `assess_grievance`; if parties ever choose
it outside this tool, that choice is theirs, not this tool's recommendation).

Lead-owned contracts: `docs/CONTRACTS.md`, `app/core/findings.py`. Spec:
`Labour_Shield_Master_Build_Spec.md` §4 (grievance row), §6, §7, §8.

## Files

- `grievances.py` — `intake_grievance(data)`, `assess_grievance(case)`,
  `can_view(case, role)`, plus pure `record_resolution_step` /
  `record_response` helpers returning copies.
- Tests: `tests/grievances/test_grievances.py` —
  `.venv/bin/python -m pytest tests/grievances -q`

## Intake: `intake_grievance(data) -> case dict`

Pure validation (no I/O/clock). Case fields:

| Field | Meaning |
|---|---|
| `kind` | Defaults to `"grievance"` |
| `confidential` | Defaults `True` for grievance kind (explicit input honoured) |
| `sensitive` | Always `True` for grievance kind; caller cannot downgrade it |
| `complainant_ref` / `respondent_ref` | Minimal refs only (e.g. `"E-104"`); missing refs are listed in `missing`/`warnings`, not assumed away |
| `allegation_categories` | Normalised explicit categories (`harassment`, `discrimination`, …) from `allegation_category(ies)`, `category`, `allegation_type(s)`, `alleges_*` booleans, or `allegations` items |
| `allegation_summary` | Supplied summary text as-is |
| `conflict_of_interest` (+ `_recorded`, `_resolved`, `_unresolved`, `_note`) | Accepts bool or `{"flag","resolved","note"}`. Not recorded ≠ none: `_recorded=False` until supplied |
| `protection_against_retaliation_note`, `retaliation_protection_recorded=True` | Supplied note kept, otherwise the standard recorded note |
| `response_recorded`, `response_note` | Resolution-tracking response flag (default `False`) |
| `steps` | List of `{"date","action","step","status","note"}`; dates as ISO strings (`date` objects converted); a dateless step adds a warning |
| `received_date`, `case_ref` | Optional, as supplied (ISO-normalised dates) |
| `role_restricted`, `access_control_implemented`, `warnings`, `missing` | See visibility below |

**Synthetic information only.** Choose the category, describe workplace conduct,
a conflict or adjustment request, and use minimal references. Omit names,
government IDs, diagnoses and clinical details. The application cannot provide
private reporting or notify the employer. Seek help directly, especially in danger.

The recursive guard checks keys and values before intake, including steps and
responses. Known category identifiers are distinct from prose. It normalises
case, compatibility forms and separators for comparison only, looks for ID
patterns, prohibited fields and selected clinical terms and combinations.
A hospital workplace, unfair treatment and breached medical confidentiality
can be described without supplying health records. Checks continue across mixed
input. Rejected text must stay out of guided review, hidden state and storage.
The English heuristics can miss unfamiliar conditions, obfuscation, split
details and indirect disclosures, or flag benign phrases. They cannot sanitise
uploads, historical records, browser history, exports or other workflows.

## Assessment: `assess_grievance(case) -> list[Finding]`

Findings use `app.core.findings.finding`, rule version `0.2.0`, in this order:

1. `GRV-HARASSMENT-ESCALATION` / `GRV-DISCRIMINATION-ESCALATION` —
   **mandatory escalation** when a harassment or discrimination allegation
   category is present: status `manual_review`, remediation exactly
   *"refer to qualified HR/IR professional immediately; do not investigate
   beyond safety needs in this tool"*. Allegation ≠ proved fact.
2. `GRV-CONFLICT-OF-INTEREST` — `potential_concern` when a conflict is
   recorded and not resolved. `GRV-CONFLICT-UNKNOWN` — `unknown` when the
   conflict question was never recorded.
3. `GRV-RESPONSE-MISSING` — `unknown` when no employee/complainant response
   is recorded. Missing is never treated as cleared.

A case with none of these conditions returns `[]`. There are deliberately
no guilt/outcome/sanction/mediation findings.

## Visibility: `can_view(case, role)`

Sensitive grievances are visible **only** to `owner` and `ir_practitioner`;
`manager` (and any other/blank role) is denied. Role spelling variants
(`"IR Practitioner"`, `"Owner"`) are normalised. Non-sensitive,
non-grievance cases are visible to `owner`/`ir_practitioner`/`manager`.
Malformed cases fail closed (`False`).

**Prototype/single-user limits (important):** `can_view` is a pure predicate
over a caller-supplied role string. It does not authenticate anyone and does
not by itself enforce access in a running server — this prototype has no
multi-user RBAC implemented (`access_control_implemented` defaults `False`
and is recorded on the case for honesty). The lead/UI integration must call
`can_view` on every route that exposes a case and must add real auth before
the app is shared with multiple managers/employees; until then it is a
single-user local tool (owner/operator only) and must not be shared.
The predicate itself is fail-closed for sensitive grievances regardless of
that flag, so wiring it in later cannot accidentally widen access.

## Scope of legal guidance

[EEA harassment Code, GN R1890 GG 46056](https://www.gov.za/documents/notices/employment-equity-act-code-good-practice-prevention-and-elimination-harassment)
applies from publication on 18 March 2022 (p14). Items 10 and 11 (pp38–44)
inform prompt, fair and confidential handling, support and protection.
Read with EEA ss6, 51 and 60. Allegations do not establish liability.
[Disability Code, GN 1085 GG 39383](https://www.gov.za/sites/default/files/gcis_document/201511/39383gon1085.pdf)
published 9 November 2015, items 6 and 14, supports individual consultation
about barriers, reasonable accommodation and confidential handling. No
diagnosis, disability status, feasibility or incapacity decision is made here.

[POPIA](https://www.gov.za/documents/protection-personal-information-act)
ss9–11, 13–15, 19, 26–27 and 32 (from 1 July 2020) require lawful,
purpose-limited and secure processing in scope. Health data require special
authorisation, which can exist in defined circumstances. This prototype
excludes clinical detail as a product policy. Its controls do not establish
compliance. Technical source checks only. Professional validation is outstanding.
