# Typed contracts (lead-owned, Phase A)

Pure rules: no I/O, no DB, no clock. Inputs are plain dicts with `Decimal` money and `date` objects.

## Finding
```json
{"rule_id": str, "rule_version": str, "status": enum, "explanation_plain": str,
 "source_refs": [{"source_id": str, "section": str, "locator": str}],
 "inputs": {str: str}, "missing": [str], "conflicts": [str], "remediation": str|null}
```
status ∈ supported_finding | potential_concern | no_issue_in_scope | unknown | not_applicable | unavailable | manual_review

## Interfaces
- `extract(doc_bytes, content_type) -> {pages:[{page_no, text, locator*}], warnings:[str]}`
- `resolve_pack(context, event_date) -> {pack_id, status} | unknown`
- `evaluate(rule_id, facts: dict) -> Finding`  (facts values may be None = missing, never cast)
- `challenge(case: dict) -> list[Finding]` (evidence/fairness; never guilt)
- `plan(findings) -> list[ActionCard]`
- `export_bundle(case, selection) -> {manifest, files}` (atomic, hash-verified)

## Data
Single-user synthetic-data-only prototype (even after unlocking). SQLite plaintext metadata (`meta` schema/KDF/verifier keys, `cases` ID/workspace/type/status/timestamps/sensitivity, `evidence` ID/case/workspace/SHA-256/size/content_type/page_count/timestamps, `findings` ID/case/rule_id/rule_version/status/timestamps, and prospective `audit_events` chain rows; `organisations`/`backups` tables currently unused by UI) remains readable from the database file even while locked. AES-GCM encrypted payload blobs protect `cases.payload_enc` (including tasks and draft history), `findings.payload_enc`, and `evidence.original_enc`.
Money = Decimal, rendered ZAR. Dates ISO in data, human format in UI (Africa/Johannesburg).
