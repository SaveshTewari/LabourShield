# Vault — encryption, lock, backup/restore (agent 11)

Prototype crypto for sensitive Labour Shield records, implementing the
security requirements in spec §7. **Synthetic data only in this phase.**
This module hard-codes **no** production or demo password: the caller
supplies a password at runtime. Demo-mode password handling is the
lead's decision (the vault's test code uses clearly synthetic test-only
strings). If the lead enables a synthetic demo password in the UI, the
build must be labelled synthetic-only and real-data import blocked, per
spec §7.

## Files

| File | Purpose |
|---|---|
| `app/vault/crypto.py` | Pure primitives: scrypt key derivation, AES-256-GCM record encrypt/decrypt, SHA-256 helper, benchmark helper. No I/O, stores nothing. |
| `app/vault/vault.py` | `Vault` lock/unlock lifecycle bound to meta storage, plus encrypted backup/restore of a bytes payload. |
| `app/vault/__init__.py` | Public re-exports. |
| `tests/vault/` | See "Tests" below. |

## API summary

```python
from app.vault import Vault, encrypt_record, decrypt_record, sha256_hex

vault = Vault(store=store)            # or Vault(db_path=path), or Vault()
vault.unlock(password)                # runtime-supplied; creates salt+verifier first time
nonce, ct = vault.encrypt(payload_bytes, "case:<case_id>:payload:v1")
# store ct in cases.payload_enc, nonce in cases.payload_nonce (store.py schema)
plain = vault.decrypt(nonce, ct, "case:<case_id>:payload:v1")
vault.lock()                          # key dropped/zeroed; reads/writes denied

digest = sha256_hex(original_bytes)   # store plaintext in evidence.sha256 / meta
```

- `encrypt_record(key, plaintext, context) -> (nonce, ciphertext)` and
  `decrypt_record(key, nonce, ciphertext, context)` are the record-level
  primitives; `Vault.encrypt/decrypt` (aliases `encrypt_record` /
  `decrypt_record`, plus `encrypt_text`/`decrypt_text`) are locked-state
  aware conveniences. The ciphertext includes the 16-byte GCM tag.
- `context` is AES-GCM associated data. Decryption under any other
  context fails closed, so a blob cannot be transplanted between
  records. Use a stable, non-empty context naming the record and format
  version. Changing a context orphans the old ciphertext.
- `Vault.encrypt_canary(...)` is a **tests-only** helper for planting a
  synthetic canary string; never use it for real data.
- Backup helpers:
  `export_encrypted_backup(payload, password, dest, kdf_params=None)`,
  `restore_encrypted_backup(src, password, dest)`, plus the aliases
  `export_encrypted` / `restore_encrypted`. `Vault.export_encrypted(dest,
  password, payload=None)` defaults the payload to the bound SQLite
  file's bytes. **Close/checkpoint the database first** so the file is a
  consistent snapshot.

## Key derivation (benchmarked on this machine)

- Algorithm: `hashlib.scrypt` (stdlib/OpenSSL), random 16-byte salt per
  vault and per backup file, `dklen=32` (AES-256).
- Production parameters: **n=32768, r=8, p=1** (≈32 MiB of scrypt memory:
  `128·n·r·p`; an explicit `maxmem` is passed because OpenSSL's default
  cap rejects these parameters here).
- Benchmark (Intel Core i5-6200U @ 2.30 GHz, ~3.7 GB RAM, the target
  Acer from `requirements.txt`; `crypto.benchmark_scrypt()`):

  | Run | Time for n=32768, r=8, p=1 |
  |---|---|
  | Isolated first run | 0.175 s |
  | Repeat trials under swarm load | 0.440 s, 0.514 s, 0.701 s |

  All observations are well under the 2 s ceiling, so **n=32768 stands**
  (no reduction to 16384 needed; that fallback would have been recorded
  here if triggered). `tests/vault/test_crypto.py` re-benchmarks once,
  prints the timing (visible with `pytest -s`), and asserts only a loose
  <10 s sanity bound.
- `kdf_params=` overrides on `Vault`/`export_encrypted_backup` exist for
  fast tests (n=1024). **Production callers must not pass them** — they
  weaken derivation. Parameter sets read back from stored meta or backup
  headers are validated (power-of-two n in [1024, 2²⁰], bounded r/p,
  ≤256 MiB estimated memory) before any derivation.

## Vault storage and lock semantics

- Persisted (plaintext meta, non-sensitive): random salt (hex), scrypt
  params (JSON), verifier nonce+ciphertext (hex). The verifier is an
  AES-GCM encryption of a fixed known string under the derived key with
  context `vault-verifier-v1`; unlocking checks it. **The password and
  derived key are never persisted.**
- `lock()` zeroes and drops the in-memory key bytearray; `close()` also
  closes a vault-owned connection (a caller-supplied `Store` is not
  closed). While locked, every encrypt/decrypt/canary operation raises
  `VaultLockedError`. Wrong password or corrupt verifier raises
  `VaultLockedError` and leaves the vault locked (fail closed; existing
  metadata is never overwritten with a fresh salt).
- **No recovery backdoor.** A forgotten password makes existing
  ciphertexts unrecoverable. Password rotation is *not* implemented
  (rotation would require re-encrypting every record under a new key);
  treat vault creation as a deliberate act.
- `unlock()` is idempotent while already unlocked; lock first to switch
  passwords/vaults.

## Backup format v1 and restore

Byte layout (72-byte fixed header, then salt, then ciphertext):

```
offset  size  field
0       8     magic b"LSHBACK1"
8       2     version = 1 (uint16 BE)
10      2     salt_len = 16 (uint16 BE)
12      4     scrypt n (uint32 BE)
16      4     scrypt r (uint32 BE)
20      4     scrypt p (uint32 BE)
24      4     scrypt dklen = 32 (uint32 BE)
28      12    AES-GCM nonce (fresh random per backup)
40      32    SHA-256 of the plaintext payload (raw bytes)
72      16    salt (random per backup)
88      ...   AES-GCM ciphertext incl. tag, key=scrypt(password, salt),
              associated data = header||salt (bytes 0..87)
```

- Fresh salt *and* nonce per backup file; the backup key is derived
  independently of the vault's record key.
- Export and restore both write via a same-(destination-)directory temp
  file (`0600`) + `os.replace`, flushed/fsynced before the rename, so an
  interrupted write never leaves a partial destination.
- Restore validates **before writing anything**: minimum length, magic,
  version, salt length, scrypt parameter bounds, AES-GCM tag (over the
  header-bound ciphertext), and plaintext SHA-256. Any failure —
  wrong password, flipped header/salt/ciphertext/tag byte, truncation —
  raises `VaultIntegrityError` and leaves the destination untouched.
- Record the manifest's `sha256`/`size_bytes` in the `backups` table if
  desired; full-database backups are just this format applied to the
  closed SQLite file's bytes (see the integration test).

## Integrity hashes

`sha256_hex(data)` is for storing an original's hash in plaintext
metadata (`evidence.sha256`, meta, backup manifests). A hash detects
corruption and mismatch against a stored original. **A hash is NOT
proof of truth, completeness, authorship, or timeline accuracy**, and
anyone who can rewrite both an original and its stored hash defeats it
(see threat model).

## Threat model — what this does and does not protect against

Protects (within its scope): stored case payloads (`cases.payload_enc`,
including tasks and draft history), stored assessment bundles
(`findings.payload_enc`), uploaded evidence originals (`evidence.original_enc`),
and encrypted backup files are AES-256-GCM ciphertexts with per-record nonces
and context binding. A locked vault denies decryption through this API; wrong
passwords and tampering fail closed. **Synthetic data only, even after unlocking
the personal vault** — no multi-user RBAC exists in this single-user prototype.

Does **not** protect against:

- **Malware, a compromised/unlocked device or session, or a local
  administrator/root user** — they can read memory, capture the password
  as it is typed, or copy plaintext after legit unlock. Spec §7 forbids
  claiming otherwise, and this README does not.
- **Weak passwords**: scrypt slows offline guessing but a backup file
  contains its salt/parameters, enabling offline attack. Use a strong,
  unique password. An attacker with the DB/backup files can brute-force
  at leisure.
- **Memory exposure**: while unlocked, key material (and transient
  copies made by Python/`cryptography`, which cannot be reliably wiped)
  resides in process memory and may reach swap/hibernation dumps.
  `lock()` zeroes our master key copy; it cannot erase every transient
  copy or the OS paging it out earlier.
- **Data outside the vault**: exports, clipboard, browser cache,
  temp/print files, screenshots, and anything a user decrypts and saves
  unencrypted are out of scope and must be handled/warned about by the
  UI/export paths (spec §7).
- **Metadata leakage**: in `app/core/store.py`, plaintext columns include
  `meta` (`schema_version`, salt, KDF params, verifier nonce/ciphertext),
  `cases` (`id`, `org_id` workspace, `kind`, `status`, `created_at`,
  `updated_at`, `sensitive` flag), `evidence` (`id`, `case_id`, `org_id`,
  `sha256`, `size_bytes`, `content_type`, `created_at`, `page_count`),
  `findings` (`id`, `case_id`, `rule_id`, `rule_version`, `status`,
  `created_at`), and `audit_events` (`id`, `actor`, `action`, `subject_id`,
  `created_at`, `prev_hash`, `hash`). (`organisations` and `backups` tables
  exist in the schema and are currently unpopulated by the UI.) All of this
  metadata is readable directly from the SQLite file even while the vault
  is locked, and locking cannot hide pages already rendered in a browser.
- **A local admin rewriting history**: prospective Milestone 2+ `audit_events`
  hash chains (static `local-app` actor, no historical backfill, no coverage of
  reads/drafts/exports/vault actions/failures) are tamper-evident only against
  silent edits to retained rows; a local admin can rewrite the chain or truncate
  a valid prefix undetected unless an external trusted head hash is held.
- **UI backup and restore validation limits**: Settings backup downloads an
  encrypted copy of the live personal SQLite file directly, even while locked
  (avoid concurrent changes; manual recovery requires both the backup password
  and the original vault password). Settings restore validation decrypts and
  hash-checks the upload into a temporary file and discards it — it never
  installs a backup over the live vault or recovers a forgotten vault password.
- Denial of service (deleted/corrupted files, forgotten password —
  permanent data loss), side channels, and parser/UI vulnerabilities in
  other modules.

Other limitations: payloads and backup files are processed in memory
(prototype scale; no streaming); only AES-256 keys are accepted in the
record API; `Vault` keeps one password-derived key for all records
(no per-record keys or re-keying); the vault's own SQLite connection is
made `0600` on a best-effort basis, but file permissions for DBs created
by `Store` are the lead's responsibility.

## Tests

```bash
.venv/bin/python -m pytest tests/vault -q
```

Coverage: scrypt derivation determinism/salt-sensitivity and bad-input
rejection; record roundtrip (incl. empty plaintext) and text helpers;
wrong password, wrong key, wrong context, flipped ciphertext/nonce byte,
and truncation all failing; locked vault denying read/write; nonce and
ciphertext uniqueness over 100 encryptions; a synthetic canary (and the
test password and re-derived raw key) asserted absent from the encrypted
blob **and** the SQLite file bytes, with the blob non-vacuously present
and decryptable after reopen; SHA-256 stored in plaintext meta matching
the original and detecting a flipped byte; default-parameter benchmark
(printed, loosely bounded); backup roundtrip of a payload and of real
closed-SQLite file bytes with reopen; tampered header/ciphertext,
corrupted magic, truncation, and wrong backup password all failing
restore with the destination left untouched; successful restore
atomically replacing a destination; the `Vault.export_encrypted`
db-file wrapper.
