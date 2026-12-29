# Synthetic demo stories (seeded, resettable — no real people/employers)

All organisations/persons below are invented. Seeded into demo vault only;
personal vault starts empty and is also synthetic-data-only in this prototype.

## A. Repeated lateness (incident/discipline/challenge)
- Org: "Sizwe Retail (Pty) Ltd — fictional demo". Employee ref EMP-001 (no real name/ID).
- Allegation: 9 late arrivals in March 2026. Evidence: manager statement + roster export;
  employee response MISSING; one date conflicts (roster shows on-time 12 Mar).
- Expected: case challenger flags missing response + conflicting date; discipline checks
  cannot clear; action cards = obtain response, verify roster, correct chronology.
- Correction loop: user records employee response + corrected date → rerun → finding changes
  with before/after shown; original allegation retained.

## B. Contract/pay across March 2026 wage change
- Org: fictional hospitality employer. Monthly-paid employee, contract text pasted/uploaded.
- Pay screen spans 2026-02-28 → 2026-03-01 (NMW change) and earnings-threshold question
  (unknown category input first → unknown; then user confirms category → determinate screen).
- Expected: before confirmation `unknown`; after, threshold-exact comparison shown with
  formula/version; contract audit locates remuneration/hours clauses by page/paragraph.

## C. CCMA notice with disputed trigger date
- Fictional case: notice captured with two candidate trigger dates + service evidence gap.
- Expected: deadline shown TENTATIVE with anchor dispute → manual_review; bundle builder
  indexes exhibits, redacts one exhibit (export copy re-extracted to verify no hidden text),
  manifest hashes verify; no filing action exists in UI.

## D. Grievance / harassment (sensitive)
- Grievance intake flagged sensitive (no multi-user RBAC or restricted visibility in this
  single-user prototype — visible in the ordinary open case list); conflict-of-interest noted;
  escalation card mandatory; forced mediation explicitly NOT offered as required step.
- Expected: dashboard counts aggregate without exposing case narratives; single-user prototype
  marks the record sensitive, restricts document suggestions to grievance templates, requires
  explicit confirmation for bundle export, and records prospective `local-app` workflow audit
  events (not multi-user role enforcement).

Each story: create → run checks → correct → rerun → export draft/bundle → recheck. See README demo script.
