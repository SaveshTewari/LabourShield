# Professional workspace — user manual

> **Synthetic data only, even after unlocking the personal vault.** Never enter
> real employee data. Single-user local prototype without multi-user role-based
> access controls; not production-ready; professional legal validation is
> outstanding. See `docs/SECURITY_SUMMARY.md` for full privacy and audit limits.

## Vault first
Settings & privacy: **Create vault** once (password + confirmation; minimum 8
characters — there is **no password recovery, reset or rotation**), then
Unlock/Lock as needed. Locking blocks personal case decryption and withholds
personal dashboard counts across the app, but cannot hide already-displayed
browser pages or stop direct database readers from seeing plaintext metadata
(IDs, workspace, case type, status, sensitivity, timestamps, evidence hashes/
sizes/types/page counts, rule/version fields and audit rows).
Demo data lives in a separate demo vault that opens automatically with a
built-in password: open `/app?demo=1` or “Demo data”. Demo reset deletes its
cases and audit history.

## Dashboard (`/app`)
Six KPI cards derived live from the selected vault's latest assessment runs:
active cases, findings needing action, professional-review items, unknown/
unavailable counts (shown separately), corrected cases, median administrative
resolution time (closed cases only, with n). Deadlines and **persisted tasks**
are reported separately; tentative dates are never merged with verified ones.
Every rate shows its denominator; denominator 0 shows “—”, never 0%.

## Cases
List-first with search and type/status filters. **+ New case** opens a
kind-specific form (only relevant fields). Case page sections: Overview,
Parties & references, Chronology, Evidence checklist, Evidence uploads,
Findings (latest), Outstanding information, Tasks & deadlines, Documents,
Correction form, Audit history (all previous assessment snapshots preserved; see
Settings for prospective Milestone 2+ local-app workflow audit events and their
verification limits — no backfill or verified user identity).
Sensitive grievance cases appear in the ordinary open case list with a sensitive
flag only; there are no multi-user role restrictions.
Close/Reopen is administrative only.

## Assessments
Run from the case page or standalone tools (pay & hours, contracts, dismissal
procedure, grievances, CCMA, challenger). Standalone results can be **attached
to a case** from the result page; reassessment appends a new run — history is
never overwritten. Unknown/missing inputs stay unknown.

## Tasks
Create tasks from findings (“+ Task from …”) or manually (title, optional owner
reference, optional *your* target date — administrative only, never a statutory
deadline). Reassessment never duplicates an identical open task. Complete with a
note, or reopen. Completing a task never changes a legal finding.

## Evidence, documents, bundles
Upload PDF/DOCX/TXT/CSV (≤10 MiB, content-checked; originals stored encrypted
and immutable; scanned pages flagged for transcription). Documents: context-aware
administrative draft templates (never official forms), `[MISSING:]` markers for
absent facts, editable preview, DOCX/PDF export, draft history per case.
Reports: preview the bundle index, select exhibits, export TXT/PDF with hash
manifest. **Grievance bundles require explicit confirmation** and grievance
cases only generate grievance templates. All exports are unencrypted files —
handle them as sensitive.

## Backup & restore
Settings → download an encrypted backup of the personal database file (separate
backup password; works even while the vault is locked — avoid concurrent writes
and keep **both** the backup password and vault password). Restore validation
decrypts and hash-checks the uploaded file into a **temporary copy and discards
it**; it never installs a backup over the live vault and cannot recover a
forgotten vault password. Demo reset deletes only the demo DB (including its
cases and audit history).

## Legal source library
Searchable register of official texts with per-source verification levels,
dependent rules, outstanding checks, official links and a safe local viewer.
“Independent legal review” and “practitioner validation” are **not yet done** —
see `LEGAL_REGISTER.md`.
