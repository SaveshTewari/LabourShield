"""Record-level crypto primitives: derive, encrypt/decrypt, tamper checks."""
import hashlib

import pytest

from app.vault import (
    DEFAULT_DKLEN,
    DEFAULT_SCRYPT_N,
    DEFAULT_SCRYPT_P,
    DEFAULT_SCRYPT_R,
    VaultIntegrityError,
    benchmark_scrypt,
    decrypt_record,
    derive_key,
    encrypt_record,
    sha256_hex,
)

FAST = {"n": 1024, "r": 8, "p": 1, "dklen": 32}
SALT = bytes(range(16))


def _key(password=b"synthetic-test-password-only", salt=SALT):
    return derive_key(password, salt, **FAST)


def test_derive_key_deterministic_and_salt_sensitive():
    k1 = _key()
    assert k1 == _key()
    assert len(k1) == 32
    assert k1 != _key(salt=bytes(range(15, -1, -1)))
    assert k1 != _key(password=b"different synthetic password")


def test_derive_key_rejects_bad_inputs():
    with pytest.raises(ValueError):
        derive_key("", SALT, **FAST)
    with pytest.raises(ValueError):
        derive_key(b"pw", b"", **FAST)
    with pytest.raises(ValueError):
        derive_key(b"pw", SALT, n=1000, r=8, p=1, dklen=32)  # not power of two


def test_encrypt_decrypt_roundtrip_record_level():
    key = _key()
    nonce, ct = encrypt_record(key, b"synthetic case payload", "case:abc:payload:v1")
    assert len(nonce) == 12
    assert len(ct) == len(b"synthetic case payload") + 16  # + GCM tag
    assert decrypt_record(key, nonce, ct, "case:abc:payload:v1") == \
        b"synthetic case payload"


def test_empty_plaintext_roundtrip():
    key = _key()
    nonce, ct = encrypt_record(key, b"", "case:abc:payload:v1")
    assert decrypt_record(key, nonce, ct, "case:abc:payload:v1") == b""


def test_wrong_context_fails():
    key = _key()
    nonce, ct = encrypt_record(key, b"data", "case:abc:payload:v1")
    with pytest.raises((VaultIntegrityError, ValueError)):
        decrypt_record(key, nonce, ct, "case:xyz:payload:v1")


def test_wrong_key_fails():
    nonce, ct = encrypt_record(_key(), b"data", "ctx")
    with pytest.raises((VaultIntegrityError, ValueError)):
        decrypt_record(_key(password=b"wrong synthetic password"), nonce, ct, "ctx")


def test_flipped_ciphertext_byte_fails():
    key = _key()
    nonce, ct = encrypt_record(key, b"synthetic payload bytes", "ctx")
    tampered = bytearray(ct)
    tampered[len(tampered) // 2] ^= 0x01
    with pytest.raises((VaultIntegrityError, ValueError)):
        decrypt_record(key, nonce, bytes(tampered), "ctx")
    # Flipping a nonce byte must fail too.
    bad_nonce = bytes([nonce[0] ^ 0x01]) + nonce[1:]
    with pytest.raises((VaultIntegrityError, ValueError)):
        decrypt_record(key, bad_nonce, ct, "ctx")


def test_bad_key_length_and_truncated_ciphertext_fail():
    key = _key()
    with pytest.raises(ValueError):
        encrypt_record(b"too-short-key", b"data", "ctx")
    nonce, ct = encrypt_record(key, b"data", "ctx")
    with pytest.raises((VaultIntegrityError, ValueError)):
        decrypt_record(key, nonce, ct[:8], "ctx")


def test_sha256_hex_known_vector():
    # NIST example: SHA-256 of "abc".
    assert sha256_hex(b"abc") == (
        "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad")
    assert sha256_hex(b"abc") == hashlib.sha256(b"abc").hexdigest()


def test_production_scrypt_params_benchmarked():
    # Production parameters chosen from the benchmark in README:
    # n=32768 derived in ~0.18-0.70s on this machine (< 2s ceiling).
    assert (DEFAULT_SCRYPT_N, DEFAULT_SCRYPT_R,
            DEFAULT_SCRYPT_P, DEFAULT_DKLEN) == (32768, 8, 1, 32)
    elapsed = benchmark_scrypt()  # one default-parameter derivation
    print(f"[vault-benchmark] scrypt n={DEFAULT_SCRYPT_N} r={DEFAULT_SCRYPT_R} "
          f"p={DEFAULT_SCRYPT_P} dklen={DEFAULT_DKLEN} elapsed={elapsed:.3f}s")
    # Loose sanity bound only (loaded swarm machines vary); not a tight SLA.
    assert elapsed < 10.0
