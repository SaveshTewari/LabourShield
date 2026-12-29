# Security & privacy architecture summary

**Scope:** single-user, loopback-only (`127.0.0.1`) local prototype for **synthetic
data only, even after unlocking the personal vault**. Never enter real employee
information. This prototype is not production-ready, has no multi-user role-based
access control, and has **not** completed professional legal validation. This is an
engineering summary, not a security certification and not a POPIA compliance claim.

## Controls implemented & verified
- **Encryption & plaintext metadata boundary:** AES-256-GCM record blobs (unique
  12-byte random nonce, context-bound associated data), `hashlib.scrypt` KDF
  (`n=32768, r=8, p=1, dklen=32`, 16-byte random salt; ~0.18s idle on target);
  passwords and derived keys are never persisted; wrong password or corrupt
  verifier fails closed.
  - **Encrypted at rest (`*_enc` BLOBs):** stored case payloads (`cases.payload_enc`,
    including title, facts, tasks, correction history and draft history), stored
    assessment bundles (`findings.payload_enc`), and uploaded evidence originals
    (`evidence.original_enc`).
  - **Plaintext SQLite metadata (readable directly from the database file, even
    while the vault is locked):**
    - `meta`: `schema_version`, `vault_salt_hex`, `vault_kdf_params_json`,
      `vault_verifier_nonce_hex`, `vault_verifier_enc_hex`.
    - `cases`: `id`, `org_id` (workspace `'demo'` or `'real'`), `kind` (case type),
      `status`, `created_at`, `updated_at`, `sensitive` flag.
    - `evidence`: `id`, `case_id`, `org_id`, `sha256` (integrity only — not proof
      of truth), `size_bytes`, `content_type`, `created_at`, `page_count`
      (nullable; `NULL` when pagination is unknown).
    - `findings`: `id`, `case_id`, `rule_id`, `rule_version`, `status`, `created_at`.
    - `audit_events`: `id`, `actor`, `action`, `subject_id`, `created_at` (UTC),
      `prev_hash`, `hash`.
    - `organisations` and `backups` tables exist in the schema (`app/core/store.py`)
      and are currently unpopulated by the web UI.
- **Vault lifecycle & locked-vault behaviour:** separate Create (confirm + ≥8 chars)
  and Unlock states; explicit irreversible password-loss warning (no reset,
  recovery or backdoor; no password rotation). Locking zeroes and drops the
  in-memory key bytearray, blocking personal case decryption and withholding
  personal-vault counts across the app. Locking **cannot** hide pages already
  displayed in a browser tab or stop a direct database reader from viewing
  plaintext metadata. The separate demo database (`data/demo.db`) opens
  automatically with a built-in demo password; demo reset deletes only the demo
  database file (including its cases and audit history).
- **Single-user architecture & sensitive-record visibility:** one local user only;
  there is **no multi-user authentication or role-based access control (RBAC)**.
  Grievance cases carry a `sensitive` flag, appear in the ordinary case list, and
  are visible to anyone using an open workspace. `app/modules/grievances.can_view`
  is an isolated predicate helper, not enforced multi-user RBAC. Bundle export of a
  grievance requires an explicit confirmation checkbox; grievance document drafts
  are restricted to grievance templates; SA-ID/medical pattern rejection at
  grievance intake is a documented heuristic, not a guarantee of detection.
- **Network / HTTP & guided transport:** binds `127.0.0.1` only (`scripts/run.sh`);
  strict Host allowlist `^(localhost|127\.0\.0\.1|testserver)(:[0-9]{1,5})?$` in
  `app/main.py`; no CORS wildcard; no external assets/requests.
  - **Origin/CSRF/session limits:** `_origin_ok` (`Origin`/`Referer` loopback check)
    is enforced on `POST /app/cases`; `grievance_origin_ok` is additionally enforced
    on grievance creation (`POST /app/cases` with `kind=grievance`), grievance
    corrections (`POST /app/cases/{cid}/correct` with `kind=grievance`),
    `POST /app/grievances`, and guided harassment/grievance step and save routes
    (`POST /guided/journey/{jid}`, `POST /guided/journey/{jid}/save`). Only those
    guided grievance/harassment routes accept opaque `Origin: null`, and strictly
    when `Sec-Fetch-Site: same-origin` is present (and any co-present `Referer`
    matches the expected origin without userinfo). Older browsers omitting
    `Sec-Fetch-Site` fail closed (`400`). Non-guided grievance routes reject
    `Origin: null` unconditionally. There is no application-wide CSRF token or
    authenticated session middleware (`app/core/security.py` holds unintegrated token
    helpers only).
  - **Guided answer transport:** guided review, Change and save actions submit
    answers in POST form bodies rather than URLs, with `Cache-Control: no-store`
    and `Referrer-Policy: no-referrer` on `/guided*` responses. Forms are bound to
    the journey and server process and expire 30 minutes after journey start or
    upon application restart (freshness/binding only, not authentication). No
    guided draft is stored on the server. Browsers may still retain form values,
    history entries and POST bodies at browser discretion; closing or locking the
    vault does not clear pages already shown.
- **Prospective workflow audit & chain limits:** since Milestone 2, the local app
  appends hash-chained rows to `audit_events` in the same SQLite writer transaction
  as the mutated record (`case.created`, `case.assessed`, `case.reassessed`,
  `case.corrected`, `evidence.added`, `task.added`, `task.completed`,
  `task.reopened`, `case.closed`, `case.reopened`). Rejected, stale, unchanged or
  rolled-back requests write no audit row. Coverage is **prospective only** (no
  backfill of pre-Milestone 2 history). Reads, standalone unsaved tools, draft
  generation, clause annotations, exports, vault management, demo reset (which
  deletes the demo chain), backup/restore validation, failed attempts and direct
  database edits are outside this log. `actor` is the static process label
  `local-app` (no verified human identity), and rows hold no record payloads or
  external trust anchor. Hash verification detects silent edits to retained rows
  but cannot prevent a local administrator from rewriting history or detect valid
  prefix truncation without a separately stored trusted head hash.
- **Backup & restore validation:** authenticated encrypted format v1 (`LSHBACK1`,
  scrypt + AES-256-GCM + plaintext SHA-256). Settings backup downloads an
  encrypted copy of the personal SQLite file directly — even while the vault is
  locked (avoid concurrent changes during download). Both the backup password and
  the original vault password are required for any manual recovery. Settings
  restore validation decrypts and hash-checks the upload into a temporary copy and
  then discards it; it cannot install a backup over the live vault or recover a
  forgotten vault password.
- **Input handling & exports:** content-sniffed uploads (executables/markup/archives
  rejected), 10 MiB / 500-page / 2M-char caps, DOCX decompression-bomb and path-traversal
  guards, macro containers rejected; HTML output escaped (XSS tests incl. via
  document text); parameterized SQL only; source-viewer path traversal blocked.
  Document (DOCX/PDF) and bundle (TXT/PDF) exports are unencrypted files.

## Known limits (honest)
No protection against malware, an unlocked device or session, coerced passwords, OS
swap/hibernation, browser cache/history/POST-body/clipboard/temp-file residue, or a
determined local administrator/database reader. Single-user synthetic-data prototype:
do not enter real employee data even after unlocking, and do not share one vault
among multiple users. Key-in-memory rotation, password recovery, and secure disk
sanitisation are not implemented. Retention/deletion actions (demo reset, case
closure) are administrative only; POPIA data-subject workflows (access/correction/
deletion with legal hold), independent security hardening, and qualified legal
practitioner validation remain outstanding pre-production gates.
