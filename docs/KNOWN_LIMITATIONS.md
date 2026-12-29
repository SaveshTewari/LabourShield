# Known limitations register (Phase 5)

Classification: **portfolio/synthetic-data demonstration — development snapshot**.
**Synthetic data only, even after unlocking the personal vault** (never enter
real employee data). Not production-ready; pending independent security review,
qualified legal practitioner validation, and human usability testing.

## Legal coverage gaps (dependent features stay unavailable/tentative/manual-review)
- BCEA earnings-threshold determinations are verified from primary signed Gazettes (`GG 52232`, Notice `R.5970`, operative 1 April 2025–30 April 2026: R261,748.45; `GG 54544`, Notice `7384`, operative from 1 May 2026: R269,600.90; excluding ss 9–12, 14–16, 17(2) and 18(3) only on strict excess; s 13 is not excluded), though practitioner validation remains outstanding and the Gazette PDFs remain archived externally in BDR-01 evidence with SHA-256 digests in `data/sources/registry.json`. Dates before 1 April 2025 remain `unavailable`.
- CCMA Rules **commencement & transitional provisions** unverified → all computed dates tentative.
- **Van Wyk [2025] ZACC 20** operative order not retrieved → no parental-leave calculators.
- **Historic NMW rates** (pre-1 Mar 2026) not in corpus → pre-change pay screens `unavailable`.
- Official **CCMA forms** not held/reproduced (links only once verified); nothing is filed.
- EEA Harassment Code items 10–11 technically checked for escalation only. Grievance screening can miss clinical details or flag benign language. Use synthetic workplace facts and minimal references only.
- General sector/collective-agreement applicability unsupported → `unknown`, never an assumed national pass (confirmed SD1 Contract Cleaning direct hourly rates for Area A R33.27/h and Area C R30.33/h are supported under GG 54075 item 3; KZN Area B requires BCCCI review).

## Functional limitations
- Guided “review an existing case” and “today's actions” are preparation/manual journeys.
- Contract audit classifies candidates by deterministic patterns (presence of BCEA s29(1) written particulars only, NOT substantive-lawfulness certification or enforceability review; non-conclusive risk cues require manual verification); human confirmation required.
- Dismissal checklist (`/app/dismissal` and `/guided/journey/dismissed`) covers misconduct procedure only (Gazette 53294, effective 4 September 2025). Incapacity, probation, operational-requirements retrenchment (s189/s189A), constructive dismissal and automatically unfair dismissals (s187) are routed to manual/qualified review.
- OCR is opt-in and unverified by default; scanned pages need manual transcription.
- PDF export is a minimal stdlib text layout; DOCX is the richer export.
- Vault & privacy: single-user local prototype with no password rotation, no
  password recovery, and no multi-user RBAC (sensitive grievances remain visible
  in the ordinary open workspace). Plaintext SQLite metadata (`cases`, `evidence`
  incl. `page_count`, `findings`, `audit_events`, `meta`) remains readable in the
  database file even while locked; locking cannot hide already-rendered pages.
- Workflow audit: prospective hash-chained `audit_events` begin in Milestone 2
  with static `local-app` actor and no historical backfill. Reads, drafts,
  exports, vault operations, demo reset, backups and failures are outside this
  log. Hash checks detect silent edits to retained rows but cannot prevent a
  local administrator from rewriting history or detect valid prefix truncation
  without an external trusted head hash.
- Backup & restore UI: backup download reads the personal SQLite file even while
  locked (avoid concurrent changes; manual recovery requires both backup and
  vault passwords); UI restore checks a temporary copy and discards it without
  installing over the live vault.
- Guided transport & HTTP guards: guided answers travel in POST form bodies with
  `no-store`/`no-referrer` and 30-minute/process-bound expiry, but browsers may
  still retain form values, history entries and POST bodies. `_origin_ok` is
  enforced on `POST /app/cases`, and `grievance_origin_ok` is enforced on
  `POST /app/cases` (when `kind=grievance`), `POST /app/cases/{cid}/correct`
  (when `kind=grievance`), `POST /app/grievances`, and guided
  harassment/grievance step and save routes (`POST /guided/journey/{jid}`,
  `POST /guided/journey/{jid}/save`). Only those guided grievance/harassment
  routes accept opaque `Origin: null`, strictly when
  `Sec-Fetch-Site: same-origin` is present (and any co-present `Referer`
  matches the expected origin without userinfo); older browsers omitting
  `Sec-Fetch-Site` on `Origin: null` fail closed (`400`). There is no app-wide
  CSRF/session middleware.
- Deletion/retention workflows are administrative (demo reset, case closure); full
  POPIA data-subject workflows are a pre-production gate. See `docs/SECURITY_SUMMARY.md`.
- Browser tests run Chromium + a Firefox smoke test; no human usability pilot yet.

## Assurance limitations
All tests are self-authored by the single executing agent (no independent lane in
Phases 3–5; the Phase 1 blind-reference agent was stopped by provider limits).
Mutation testing covered 9 targeted mutations (8 detected; 1 survivor explained by
a redundant host-validation layer). No penetration test or legal sign-off exists.
