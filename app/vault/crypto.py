"""Cryptographic primitives for the Labour Shield vault (agent 11).

AES-256-GCM authenticated encryption with a fresh random 96-bit nonce per
record, and password key derivation via stdlib ``hashlib.scrypt``.

This module performs no I/O and never stores passwords or keys. Callers
(they must never hard-code a production password) pass a runtime password
to :mod:`app.vault.vault`, which derives a key and keeps it only in memory
while unlocked.

Integrity hashes prepared here (e.g. :func:`sha256_hex`, normally stored
by the caller in plaintext metadata such as ``evidence.sha256``) detect
bit corruption or mismatch against a stored original. A hash is integrity
evidence ONLY: it is NOT proof that the original is true, complete,
authentic, or unforgeable. Anyone who can rewrite both the file/blob and
its stored hash can defeat it (see ``app/vault/README.md`` threat model).
"""
from __future__ import annotations

import hashlib
import os
import time

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

__all__ = [
    "VaultError",
    "VaultLockedError",
    "VaultIntegrityError",
    "KEY_LEN",
    "SALT_LEN",
    "NONCE_LEN",
    "DEFAULT_SCRYPT_N",
    "DEFAULT_SCRYPT_R",
    "DEFAULT_SCRYPT_P",
    "DEFAULT_DKLEN",
    "scrypt_maxmem",
    "derive_key",
    "encrypt_record",
    "decrypt_record",
    "sha256_hex",
    "new_salt",
    "benchmark_scrypt",
]

KEY_LEN = 32        # AES-256
SALT_LEN = 16       # random per vault / per backup file
NONCE_LEN = 12      # NIST-recommended AES-GCM nonce size

# Benchmarked on the target machine (see README): n=32768 derives in
# well under the 2s ceiling, so these production defaults stand.
DEFAULT_SCRYPT_N = 32768
DEFAULT_SCRYPT_R = 8
DEFAULT_SCRYPT_P = 1
DEFAULT_DKLEN = 32

# Upper bound on scrypt memory for any parameter set this module accepts.
# Stored/backup-header parameters are untrusted input, so absurd values
# must be rejected before OpenSSL allocates memory for them.
_MAX_SCRYPT_MEMORY_BYTES = 256 * 1024 * 1024
_GCM_TAG_LEN = 16


class VaultError(ValueError):
    """Base vault failure. Subclasses ValueError so callers may catch either."""


class VaultLockedError(VaultError):
    """Vault is locked, or the supplied password does not unlock it."""


class VaultIntegrityError(VaultError):
    """Authentication/integrity check failed (tamper, wrong key/context)."""


def scrypt_maxmem(n: int, r: int, p: int) -> int:
    """``maxmem`` value for hashlib.scrypt covering approx. 128*n*r*p bytes.

    OpenSSL's default scrypt memory cap rejects the production parameters
    on this machine, so an explicit cap is required.
    """
    return 128 * n * r * p + 8 * 1024 * 1024


def _password_bytes(password) -> bytes:
    if isinstance(password, str):
        data = password.encode("utf-8")
    elif isinstance(password, (bytes, bytearray, memoryview)):
        data = bytes(password)
    else:
        raise TypeError("password must be str or bytes")
    if not data:
        raise ValueError("password must not be empty")
    return data


def _check_scrypt_sanity(n, r, p, dklen) -> None:
    for name, val in (("n", n), ("r", r), ("p", p), ("dklen", dklen)):
        if type(val) is not int:
            raise TypeError(f"scrypt {name} must be an int")
    if n < 2 or (n & (n - 1)) != 0:
        raise ValueError("scrypt n must be a power of two >= 2")
    if r < 1 or p < 1:
        raise ValueError("scrypt r and p must be >= 1")
    if dklen < 16:
        raise ValueError("scrypt dklen must be >= 16")
    if 128 * n * r * p > _MAX_SCRYPT_MEMORY_BYTES:
        raise ValueError("scrypt parameters exceed the maximum allowed memory")


def derive_key(password, salt, *, n=DEFAULT_SCRYPT_N, r=DEFAULT_SCRYPT_R,
               p=DEFAULT_SCRYPT_P, dklen=DEFAULT_DKLEN) -> bytes:
    """Derive a key with hashlib.scrypt. Pure function; stores nothing.

    Parameters for production are the module defaults (benchmarked, see
    README). Smaller ``n`` values are accepted only so tests can call this
    low-level primitive quickly; stored/restored parameter sets are
    validated more strictly in :mod:`app.vault.vault`.
    """
    _check_scrypt_sanity(n, r, p, dklen)
    if not isinstance(salt, (bytes, bytearray, memoryview)) or len(salt) == 0:
        raise ValueError("salt must be non-empty bytes")
    return hashlib.scrypt(
        _password_bytes(password), salt=bytes(salt),
        n=n, r=r, p=p, dklen=dklen, maxmem=scrypt_maxmem(n, r, p),
    )


def _key_bytes(key) -> bytes:
    if not isinstance(key, (bytes, bytearray, memoryview)):
        raise TypeError("key must be bytes-like")
    data = bytes(key)
    if len(data) != KEY_LEN:
        raise ValueError(f"key must be {KEY_LEN} bytes (AES-256)")
    return data


def _associated_data(context) -> bytes:
    if isinstance(context, str):
        return context.encode("utf-8")
    if isinstance(context, (bytes, bytearray, memoryview)):
        return bytes(context)
    raise TypeError("context must be str or bytes")


def encrypt_record(key, plaintext: bytes, context) -> tuple[bytes, bytes]:
    """Encrypt one record. Returns ``(nonce, ciphertext_including_tag)``.

    A fresh random 12-byte nonce is generated per record. ``context`` is
    AES-GCM associated data: decryption with any other context fails, so
    ciphertexts cannot be transplanted between records/types. Callers
    should use a stable, non-empty context naming the record, e.g.
    ``f"case:{case_id}:payload:v1"``.
    """
    if not isinstance(plaintext, (bytes, bytearray, memoryview)):
        raise TypeError("plaintext must be bytes-like")
    nonce = os.urandom(NONCE_LEN)
    ciphertext = AESGCM(_key_bytes(key)).encrypt(
        nonce, bytes(plaintext), _associated_data(context))
    return nonce, ciphertext


def decrypt_record(key, nonce, ciphertext, context) -> bytes:
    """Decrypt a record produced by :func:`encrypt_record`.

    Wrong key, wrong context, flipped nonce/ciphertext/tag bytes, or a
    truncated ciphertext all fail closed with VaultIntegrityError (a
    ValueError); no partial plaintext is ever returned.
    """
    key_b = _key_bytes(key)
    if not isinstance(nonce, (bytes, bytearray, memoryview)) \
            or len(nonce) != NONCE_LEN:
        raise VaultIntegrityError("invalid nonce length")
    if not isinstance(ciphertext, (bytes, bytearray, memoryview)) \
            or len(ciphertext) < _GCM_TAG_LEN:
        raise VaultIntegrityError("ciphertext too short / truncated")
    try:
        return AESGCM(key_b).decrypt(
            bytes(nonce), bytes(ciphertext), _associated_data(context))
    except InvalidTag:
        raise VaultIntegrityError(
            "decryption failed: wrong key/context or tampered record") from None


def new_salt(length: int = SALT_LEN) -> bytes:
    """Fresh random salt for a new vault or backup file."""
    return os.urandom(length)


def sha256_hex(data: bytes) -> str:
    """Hex SHA-256 of ``data``, for storage in plaintext metadata.

    Integrity only, NOT proof of truth/authenticity (see module docstring).
    """
    if not isinstance(data, (bytes, bytearray, memoryview)):
        raise TypeError("data must be bytes-like")
    return hashlib.sha256(bytes(data)).hexdigest()


def benchmark_scrypt(*, n=DEFAULT_SCRYPT_N, r=DEFAULT_SCRYPT_R,
                     p=DEFAULT_SCRYPT_P, dklen=DEFAULT_DKLEN) -> float:
    """Seconds for one derivation with the given parameters. Benchmark only.

    Uses a fixed synthetic non-secret password; never use this as a real
    credential path.
    """
    start = time.perf_counter()
    derive_key(b"labourshield-benchmark-synthetic-not-a-secret",
               os.urandom(SALT_LEN), n=n, r=r, p=p, dklen=dklen)
    return time.perf_counter() - start
