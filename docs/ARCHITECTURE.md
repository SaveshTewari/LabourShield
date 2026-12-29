# Architecture (lead)

Single-user, synthetic-data-only local prototype (even after unlocking; not production-ready;
no multi-user RBAC; professional legal validation outstanding).
Python 3.12 + FastAPI, loopback-only (127.0.0.1), server-rendered Jinja/HTML,
SQLite plaintext metadata + AES-GCM encrypted blobs (`app/vault`). No Node, no cloud, no AI calls.
Pure rules in `app/rules/` (no I/O). Modules in `app/modules/<name>/` consume/produce
Finding dicts (`docs/CONTRACTS.md`). Lead owns `app/main.py` (router mounting, loopback host
allowlist middleware, and `/guided` `no-store`/`no-referrer` headers; no app-wide session or
CSRF middleware), `app/core/` (store/security helpers/audit/findings), migrations, builds, Git.

Resource budget (Acer i5-6200U, 4GB, HDD): serial builds/tests, bounded ingest
(10MiB/500p/2M chars), no concurrent OCR, single uvicorn worker.

Data dictionary: see `app/core/store.py` schema (`organisations`, `cases`, `evidence`,
`findings`, `audit_events`, `backups`, `meta`). `cases.payload_enc` (including tasks and
draft history), `findings.payload_enc` and `evidence.original_enc` are AES-256-GCM encrypted.
Non-blob columns — including IDs, workspace (`org_id`), case `kind`, `status`, `sensitive`,
timestamps, evidence `sha256`/`size_bytes`/`content_type`/`page_count`, findings `rule_id`/
`rule_version`/`status`, `audit_events` (prospective Milestone 2+ local-app workflow hash
chain written in the same SQLite transaction as mutations), and `meta` — are plaintext and
readable from the DB file even while locked. `organisations` and `backups` tables are
presently unpopulated by the UI. See `docs/SECURITY_SUMMARY.md` for full limits.
