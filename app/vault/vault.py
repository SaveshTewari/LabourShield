"""Vault: password lock/unlock around AES-GCM record encryption, plus
encrypted backup/restore of a bytes payload (agent 11).

Storage model: when bound to a database this class persists ONLY a random
salt, the scrypt parameters, and an encrypted verifier blob (an AES-GCM
encryption of a fixed known string under the derived key, bound to a fixed
context). The password and the derived key are never written to disk; the
key lives in memory only while unlocked and is zeroed on lock()/close().
Ciphertexts produced here are stored in the encrypted blob columns in
``app/core/store.py`` (``cases.payload_enc``, ``findings.payload_enc``,
``evidence.original_enc``). Other SQLite columns — IDs, workspace, case type,
status, sensitivity, timestamps, evidence hashes/sizes/types/page_count,
findings rule/version/status, ``audit_events``, and ``meta`` — remain plaintext
and readable to database readers even while the vault is locked.

A SHA-256 of an original may be stored in plaintext metadata
(``evidence.sha256`` / meta) via :func:`sha256_hex`. That hash is an
integrity check against corruption/mismatch, NOT proof of truth,
completeness, or authorship (see crypto.py module docstring).

Backup format v1 (see README for the byte layout): magic, version,
salt length, scrypt params, nonce, SHA-256 of the plaintext, salt, then
AES-GCM ciphertext. The whole header is authenticated as associated data,
and restore re-validates magic, parameters, GCM tag and plaintext hash
before writing anything, then writes the destination atomically
(tmp file in the same directory + os.replace).
"""
from __future__ import annotations

import hashlib
import json
import os
import sqlite3
import struct
import tempfile
import threading
from pathlib import Path

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from app.vault.crypto import (
    DEFAULT_DKLEN,
    DEFAULT_SCRYPT_N,
    DEFAULT_SCRYPT_P,
    DEFAULT_SCRYPT_R,
    KEY_LEN,
    NONCE_LEN,
    SALT_LEN,
    VaultError,
    VaultIntegrityError,
    VaultLockedError,
    _password_bytes,
    decrypt_record,
    derive_key,
    encrypt_record,
    new_salt,
    sha256_hex,
)

__all__ = [
    "Vault",
    "VaultError",
    "VaultLockedError",
    "VaultIntegrityError",
    "sha256_hex",
    "export_encrypted_backup",
    "restore_encrypted_backup",
    "export_encrypted",
    "restore_encrypted",
    "BACKUP_MAGIC",
    "BACKUP_VERSION",
    "BACKUP_HEADER_SIZE",
]

# -- verifier (proves a supplied password matches, without storing it) --
_VERIFIER_PLAINTEXT = b"LABOURSHIELD-VAULT-VERIFIER-V1"
_VERIFIER_CONTEXT = "vault-verifier-v1"
_CANARY_CONTEXT = "vault-canary-test-only-v1"
_META_SALT = "vault_salt_hex"
_META_PARAMS = "vault_kdf_params_json"
_META_VERIFIER_NONCE = "vault_verifier_nonce_hex"
_META_VERIFIER_ENC = "vault_verifier_enc_hex"

# -- backup format v1 --
BACKUP_MAGIC = b"LSHBACK1"
BACKUP_VERSION = 1
# magic(8) version(H) salt_len(H) n(I) r(I) p(I) dklen(I) nonce(12) sha256(32)
_BACKUP_HEADER = struct.Struct(">8sHHIIII12s32s")
BACKUP_HEADER_SIZE = _BACKUP_HEADER.size

_DEFAULT_KDF = {
    "n": DEFAULT_SCRYPT_N, "r": DEFAULT_SCRYPT_R, "p": DEFAULT_SCRYPT_P,
    "dklen": DEFAULT_DKLEN, "salt_len": SALT_LEN,
}
_KDF_KEYS = frozenset(_DEFAULT_KDF)


def _normalize_kdf_params(params) -> dict:
    """Validate a (possibly stored/untrusted) scrypt parameter set.

    Stricter than crypto.derive_key's sanity check: this gates values read
    back from meta or a backup header, so bounds are enforced before any
    key derivation allocates memory. ``kdf_params`` overrides exist for
    fast tests; production callers should pass nothing.
    """
    if params is None:
        merged = dict(_DEFAULT_KDF)
    elif isinstance(params, dict):
        unknown = set(params) - _KDF_KEYS
        if unknown:
            raise ValueError(f"unknown scrypt parameter(s): {sorted(unknown)}")
        merged = {**_DEFAULT_KDF, **params}
    else:
        raise TypeError("kdf_params must be a dict or None")
    for name, val in merged.items():
        if type(val) is not int:
            raise TypeError(f"scrypt {name} must be an int")
    n, r, p = merged["n"], merged["r"], merged["p"]
    if n < 1024 or n > 2**20 or (n & (n - 1)) != 0:
        raise ValueError("stored scrypt n must be a power of two in [1024, 2^20]")
    if not (1 <= r <= 32 and 1 <= p <= 16):
        raise ValueError("stored scrypt r/p out of allowed range")
    if merged["dklen"] != KEY_LEN:
        raise ValueError("vault/backup dklen must be 32 (AES-256)")
    if merged["salt_len"] != SALT_LEN:
        raise ValueError("vault/backup salt_len must be 16")
    if 128 * n * r * p > 256 * 1024 * 1024:
        raise ValueError("stored scrypt parameters exceed maximum memory")
    return merged


def _atomic_write_bytes(dest: Path, data: bytes) -> None:
    """Write ``data`` to ``dest`` via a same-directory tmp file + os.replace."""
    dest = Path(dest)
    dest.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(
        prefix=dest.name + ".", suffix=".tmp", dir=str(dest.parent))
    tmp = Path(tmp_name)
    try:
        try:
            os.fchmod(fd, 0o600)
        except OSError:
            pass
        with os.fdopen(fd, "wb") as fh:
            fh.write(data)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, dest)
    except BaseException:
        try:
            tmp.unlink(missing_ok=True)
        except OSError:
            pass
        raise


class Vault:
    """Locked/unlocked record encryption bound to optional meta storage.

    Bind exactly one of:

    - ``store=`` an ``app.core.store.Store`` (uses its meta table through
      its parameterized execute/query), or
    - ``db_path=`` a SQLite file path (this class opens its own connection
      and creates the same meta table if absent), or
    - neither: in-memory meta only (salt/verifier kept for this instance).

    ``unlock(password)`` creates the salt+verifier on first use and loads
    them afterwards. A wrong password raises VaultLockedError and leaves
    the vault locked. There is no recovery backdoor: a forgotten password
    makes existing ciphertexts unrecoverable. Password rotation is not
    implemented (it would require re-encrypting every record).
    """

    def __init__(self, db_path=None, *, store=None, kdf_params=None):
        if store is not None and db_path is not None:
            raise ValueError("bind either store or db_path, not both")
        self._lock = threading.RLock()
        self._key: bytearray | None = None
        self._mem_meta: dict[str, str] = {}
        self._store = store
        self._conn: sqlite3.Connection | None = None
        self._db_path: Path | None = None
        self._new_kdf = _normalize_kdf_params(kdf_params)
        if db_path is not None:
            self._db_path = Path(db_path)
            self._db_path.parent.mkdir(parents=True, exist_ok=True)
            self._conn = sqlite3.connect(
                str(self._db_path), check_same_thread=False)
            self._conn.execute(
                "CREATE TABLE IF NOT EXISTS meta "
                "(key TEXT PRIMARY KEY, value TEXT NOT NULL)")
            self._conn.commit()
            try:
                os.chmod(self._db_path, 0o600)
            except OSError:
                pass

    # -- meta storage adapter (non-sensitive values only) --
    def _meta_get(self, key: str):
        if self._store is not None:
            rows = self._store.query(
                "SELECT value FROM meta WHERE key=?", (key,))
            return rows[0]["value"] if rows else None
        if self._conn is not None:
            with self._lock:
                row = self._conn.execute(
                    "SELECT value FROM meta WHERE key=?", (key,)).fetchone()
            return row[0] if row else None
        return self._mem_meta.get(key)

    def _meta_set(self, key: str, value: str) -> None:
        if self._store is not None:
            self._store.execute(
                "INSERT OR REPLACE INTO meta(key,value) VALUES(?,?)",
                (key, value))
        elif self._conn is not None:
            with self._lock:
                self._conn.execute(
                    "INSERT OR REPLACE INTO meta(key,value) VALUES(?,?)",
                    (key, value))
                self._conn.commit()
        else:
            self._mem_meta[key] = value

    def get_meta(self, key: str):
        """Read a non-sensitive meta value. Never store secrets/plaintext
        sensitive data here; sensitive payloads belong in encrypted blobs."""
        with self._lock:
            return self._meta_get(key)

    def set_meta(self, key: str, value: str) -> None:
        """Store a non-sensitive meta value (e.g. an integrity sha256 hex)."""
        if not isinstance(value, str):
            raise TypeError("meta values must be str")
        with self._lock:
            self._meta_set(key, value)

    # -- lock lifecycle --
    @property
    def is_unlocked(self) -> bool:
        return self._key is not None

    def unlock(self, password) -> None:
        """Create (first time) or load the vault with ``password``.

        Idempotent while already unlocked. Wrong password, or corrupt
        salt/verifier metadata, raises VaultLockedError/VaultError and
        leaves the vault locked (fail closed; existing data is not
        overwritten with a fresh salt).
        """
        pw = _password_bytes(password)
        with self._lock:
            if self._key is not None:
                return
            salt_hex = self._meta_get(_META_SALT)
            if salt_hex is not None:
                self._key = self._unlock_existing(pw, salt_hex)
                return
            if any(self._meta_get(k) is not None for k in
                   (_META_PARAMS, _META_VERIFIER_NONCE, _META_VERIFIER_ENC)):
                raise VaultError(
                    "partial vault metadata found; refusing to overwrite")
            params = self._new_kdf
            salt = new_salt(params["salt_len"])
            key = bytearray(derive_key(
                pw, salt, n=params["n"], r=params["r"], p=params["p"],
                dklen=params["dklen"]))
            nonce, enc = encrypt_record(
                bytes(key), _VERIFIER_PLAINTEXT, _VERIFIER_CONTEXT)
            self._meta_set(_META_SALT, salt.hex())
            self._meta_set(_META_PARAMS, json.dumps(params, sort_keys=True))
            self._meta_set(_META_VERIFIER_NONCE, nonce.hex())
            self._meta_set(_META_VERIFIER_ENC, enc.hex())
            self._key = key

    def _unlock_existing(self, pw: bytes, salt_hex: str) -> bytearray:
        try:
            salt = bytes.fromhex(salt_hex)
            raw_params = self._meta_get(_META_PARAMS)
            params = _normalize_kdf_params(
                json.loads(raw_params) if raw_params else None)
            v_nonce = bytes.fromhex(self._meta_get(_META_VERIFIER_NONCE) or "")
            v_enc = bytes.fromhex(self._meta_get(_META_VERIFIER_ENC) or "")
        except (ValueError, TypeError) as exc:
            raise VaultLockedError(
                "stored vault metadata is corrupt; vault stays locked") from exc
        if len(salt) != SALT_LEN or not v_nonce or not v_enc:
            raise VaultLockedError(
                "stored vault metadata is corrupt; vault stays locked")
        key = bytearray(derive_key(
            pw, salt, n=params["n"], r=params["r"], p=params["p"],
            dklen=params["dklen"]))
        try:
            plain = decrypt_record(
                bytes(key), v_nonce, v_enc, _VERIFIER_CONTEXT)
        except VaultIntegrityError:
            _zero(key)
            raise VaultLockedError(
                "wrong password or corrupted vault verifier") from None
        if plain != _VERIFIER_PLAINTEXT:
            _zero(key)
            raise VaultLockedError("wrong password or corrupted vault verifier")
        return key

    def lock(self) -> None:
        """Drop and zero the in-memory key. Idempotent."""
        with self._lock:
            if self._key is not None:
                _zero(self._key)
                self._key = None

    def close(self) -> None:
        """Lock, and close our own connection if we opened one.

        A caller-supplied Store is NOT closed (its owner manages it).
        """
        self.lock()
        with self._lock:
            if self._conn is not None:
                self._conn.close()
                self._conn = None

    def __enter__(self) -> "Vault":
        return self

    def __exit__(self, *exc) -> None:
        self.close()

    # -- record encryption (convenience over crypto.py) --
    def _require_key(self) -> bytes:
        if self._key is None:
            raise VaultLockedError("vault is locked")
        return bytes(self._key)

    def encrypt(self, plaintext: bytes, context) -> tuple[bytes, bytes]:
        """Returns ``(nonce, ciphertext)`` for storage in *_enc/*_nonce BLOBs."""
        with self._lock:
            return encrypt_record(self._require_key(), plaintext, context)

    def decrypt(self, nonce, ciphertext, context) -> bytes:
        with self._lock:
            return decrypt_record(self._require_key(), nonce, ciphertext, context)

    # Aliases matching the crypto.py record-level names.
    def encrypt_record(self, plaintext: bytes, context) -> tuple[bytes, bytes]:
        return self.encrypt(plaintext, context)

    def decrypt_record(self, nonce, ciphertext, context) -> bytes:
        return self.decrypt(nonce, ciphertext, context)

    def encrypt_text(self, text: str, context) -> tuple[bytes, bytes]:
        if not isinstance(text, str):
            raise TypeError("text must be str")
        return self.encrypt(text.encode("utf-8"), context)

    def decrypt_text(self, nonce, ciphertext, context) -> str:
        return self.decrypt(nonce, ciphertext, context).decode("utf-8")

    def encrypt_canary(self, canary) -> tuple[bytes, bytes]:
        """TEST ONLY: encrypt a synthetic canary string for leakage tests.

        Tests insert the result into the app database and then assert the
        canary plaintext appears nowhere in the database file bytes or the
        encrypted blob. Never use this for real data.
        """
        if isinstance(canary, str):
            canary_b = canary.encode("utf-8")
        elif isinstance(canary, (bytes, bytearray, memoryview)):
            canary_b = bytes(canary)
        else:
            raise TypeError("canary must be str or bytes")
        return self.encrypt(canary_b, _CANARY_CONTEXT)

    # -- backup / restore --
    def _db_file_path(self):
        if self._db_path is not None:
            return self._db_path
        store_path = getattr(self._store, "path", None) if self._store else None
        return Path(store_path) if store_path else None

    def export_encrypted(self, dest_path, password, payload: bytes | None = None) -> dict:
        """Write an encrypted backup to ``dest_path`` (see module function).

        If ``payload`` is None, the bound SQLite file's bytes are backed
        up; close/checkpoint that database first so the file is a
        consistent snapshot. The backup uses a fresh salt and its own
        password-derived key, independent of the unlocked vault key.
        """
        if payload is None:
            src = self._db_file_path()
            if src is None:
                raise ValueError(
                    "payload required: vault is not bound to a database file")
            payload = Path(src).read_bytes()
        return export_encrypted_backup(
            payload, password, dest_path, kdf_params=self._new_kdf)

    def restore_encrypted(self, src_path, password, dest_path=None) -> bytes:
        """Restore a backup (see module function) and return the payload.

        If ``dest_path`` is None, restores over the bound SQLite file:
        only valid after close() (own-connection vaults), and callers
        using a Store must close that Store first and reopen afterwards.
        """
        if dest_path is None:
            if self._conn is not None:
                raise VaultError(
                    "close the vault before restoring over its database file")
            dest_path = self._db_file_path()
            if dest_path is None:
                raise ValueError(
                    "dest_path required: vault is not bound to a database file")
        return restore_encrypted_backup(src_path, password, dest_path)


def _zero(buf: bytearray) -> None:
    for i in range(len(buf)):
        buf[i] = 0


# ----------------------------------------------------------------------
# Encrypted backup of a bytes payload (for example, SQLite file bytes
# read after the database was closed, or any single record blob).
# ----------------------------------------------------------------------

def export_encrypted_backup(payload: bytes, password, dest_path, *,
                            kdf_params=None) -> dict:
    """Encrypt ``payload`` to ``dest_path`` atomically. Returns a manifest.

    Format v1: BACKUP_HEADER (magic/version/salt_len/scrypt params/nonce/
    plaintext-sha256) || salt || AESGCM ciphertext(key=scrypt(password,
    salt), associated_data=header||salt). Fresh salt and nonce per file.
    ``kdf_params`` exists for fast tests; production uses the defaults.
    """
    if not isinstance(payload, (bytes, bytearray, memoryview)):
        raise TypeError("payload must be bytes-like")
    payload_b = bytes(payload)
    params = _normalize_kdf_params(kdf_params)
    salt = new_salt(params["salt_len"])
    nonce = os.urandom(NONCE_LEN)
    digest = hashlib.sha256(payload_b).digest()
    header = _BACKUP_HEADER.pack(
        BACKUP_MAGIC, BACKUP_VERSION, params["salt_len"],
        params["n"], params["r"], params["p"], params["dklen"],
        nonce, digest) + salt
    key = derive_key(_password_bytes(password), salt,
                     n=params["n"], r=params["r"], p=params["p"],
                     dklen=params["dklen"])
    blob = header + AESGCM(key).encrypt(nonce, payload_b, header)
    _atomic_write_bytes(Path(dest_path), blob)
    return {
        "path": str(dest_path),
        "version": BACKUP_VERSION,
        "size_bytes": len(blob),
        "plaintext_size_bytes": len(payload_b),
        "sha256": digest.hex(),
        "scrypt": {k: params[k] for k in ("n", "r", "p", "dklen")},
    }


def restore_encrypted_backup(src_path, password, dest_path) -> bytes:
    """Validate and decrypt a backup, then atomically write ``dest_path``.

    Validation (magic, version, parameter bounds, AES-GCM tag over the
    header-bound ciphertext, plaintext SHA-256) all happens BEFORE any
    write: on any failure VaultIntegrityError is raised and the
    destination is left untouched (fail closed, no partial restore).
    Returns the restored payload bytes.
    """
    data = Path(src_path).read_bytes()
    min_len = _BACKUP_HEADER.size + 8 + 16  # header + min salt + GCM tag
    if len(data) < min_len:
        raise VaultIntegrityError("backup too short / truncated")
    try:
        (magic, version, salt_len, n, r, p, dklen,
         nonce, digest) = _BACKUP_HEADER.unpack_from(data, 0)
    except struct.error as exc:
        raise VaultIntegrityError("backup header truncated") from exc
    if magic != BACKUP_MAGIC:
        raise VaultIntegrityError("bad backup magic")
    if version != BACKUP_VERSION:
        raise VaultIntegrityError(f"unsupported backup version: {version}")
    if not (8 <= salt_len <= 64) or len(data) < _BACKUP_HEADER.size + salt_len + 16:
        raise VaultIntegrityError("backup salt length invalid / truncated")
    header = data[:_BACKUP_HEADER.size + salt_len]
    salt = data[_BACKUP_HEADER.size:_BACKUP_HEADER.size + salt_len]
    ciphertext = data[_BACKUP_HEADER.size + salt_len:]
    try:
        params = _normalize_kdf_params(
            {"n": n, "r": r, "p": p, "dklen": dklen, "salt_len": SALT_LEN})
    except (ValueError, TypeError) as exc:
        raise VaultIntegrityError(f"backup scrypt parameters invalid: {exc}") from exc
    if salt_len != SALT_LEN:
        raise VaultIntegrityError("backup salt length invalid")
    key = derive_key(_password_bytes(password), salt,
                     n=params["n"], r=params["r"], p=params["p"],
                     dklen=params["dklen"])
    try:
        plaintext = AESGCM(key).decrypt(nonce, ciphertext, header)
    except InvalidTag:
        raise VaultIntegrityError(
            "backup authentication failed: wrong password or tampered backup"
        ) from None
    if hashlib.sha256(plaintext).digest() != digest:
        raise VaultIntegrityError("backup plaintext hash mismatch")
    _atomic_write_bytes(Path(dest_path), plaintext)
    return plaintext


# Task-worded aliases for the module-level helpers.
export_encrypted = export_encrypted_backup
restore_encrypted = restore_encrypted_backup
