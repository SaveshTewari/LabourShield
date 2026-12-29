"""Vault lock/unlock lifecycle, nonce uniqueness, canary leakage checks."""
import hashlib
import uuid

import pytest

from app.core.store import Store
from app.vault import Vault, VaultLockedError, derive_key, sha256_hex

CANARY_CONTEXT = "vault-canary-test-only-v1"


def test_vault_roundtrip_and_reopen(tmp_path, fast_kdf, test_password):
    db = tmp_path / "vault.db"
    v = Vault(db_path=db, kdf_params=fast_kdf)
    assert not v.is_unlocked
    v.unlock(test_password)
    assert v.is_unlocked
    nonce, ct = v.encrypt(b"synthetic case payload", "case:abc:payload:v1")
    text_nonce, text_ct = v.encrypt_text("synthetic ünïcode text", "case:abc:note:v1")
    assert v.decrypt(nonce, ct, "case:abc:payload:v1") == b"synthetic case payload"
    assert v.decrypt_text(text_nonce, text_ct, "case:abc:note:v1") == \
        "synthetic ünïcode text"
    v.lock()
    assert not v.is_unlocked

    # Reopen: salt/verifier load from the same file, data still decrypts.
    v2 = Vault(db_path=db, kdf_params=fast_kdf)
    v2.unlock(test_password)
    assert v2.decrypt(nonce, ct, "case:abc:payload:v1") == b"synthetic case payload"
    v2.close()


def test_wrong_password_fails_and_stays_locked(tmp_path, fast_kdf, test_password):
    db = tmp_path / "vault.db"
    v = Vault(db_path=db, kdf_params=fast_kdf)
    v.unlock(test_password)
    v.close()

    v2 = Vault(db_path=db, kdf_params=fast_kdf)
    with pytest.raises((VaultLockedError, ValueError)):
        v2.unlock("synthetic WRONG password")
    assert not v2.is_unlocked
    with pytest.raises(VaultLockedError):
        v2.encrypt(b"anything", "case:abc:payload:v1")
    # Correct password still works afterwards (verifier not overwritten).
    v2.unlock(test_password)
    assert v2.is_unlocked
    v2.close()


def test_locked_vault_denies_read_and_write(tmp_path, fast_kdf, test_password):
    db = tmp_path / "vault.db"
    v = Vault(db_path=db, kdf_params=fast_kdf)
    # Locked before first unlock.
    with pytest.raises(VaultLockedError):
        v.encrypt(b"x", "ctx")
    with pytest.raises(VaultLockedError):
        v.decrypt(b"\x00" * 12, b"\x00" * 16, "ctx")
    v.unlock(test_password)
    nonce, ct = v.encrypt_record(b"payload", "ctx")
    assert v.decrypt_record(nonce, ct, "ctx") == b"payload"
    v.lock()
    assert not v.is_unlocked
    with pytest.raises(VaultLockedError):
        v.decrypt_record(nonce, ct, "ctx")
    with pytest.raises(VaultLockedError):
        v.encrypt_canary("CANARY-SYNTHETIC-should-not-encrypt-while-locked")
    v.close()


def test_empty_password_rejected(fast_kdf):
    v = Vault(kdf_params=fast_kdf)
    with pytest.raises(ValueError):
        v.unlock("")
    assert not v.is_unlocked


def test_nonce_uniqueness_across_100_encryptions(fast_kdf, test_password):
    v = Vault(kdf_params=fast_kdf)
    v.unlock(test_password)
    pairs = [v.encrypt(b"same synthetic plaintext every time", "case:abc:payload:v1")
             for _ in range(100)]
    nonces = {nonce for nonce, _ in pairs}
    ciphertexts = {ct for _, ct in pairs}
    assert len(nonces) == 100
    assert len(ciphertexts) == 100
    v.lock()


def test_canary_absent_from_sqlite_file_and_blob(tmp_path, fast_kdf, test_password):
    """Synthetic canary must appear only as AES-GCM ciphertext on disk."""
    db_path = tmp_path / "app.db"
    canary = f"CANARY-SYNTHETIC-{uuid.uuid4().hex}-DO-NOT-USE-AS-REAL-DATA"
    store = Store(str(db_path))
    vault = Vault(store=store, kdf_params=fast_kdf)
    vault.unlock(test_password)
    nonce, ct = vault.encrypt_canary(canary)
    assert canary.encode() not in ct
    assert canary.encode() not in nonce
    store.execute(
        "INSERT INTO cases(id,org_id,kind,status,payload_enc,payload_nonce,"
        "created_at,updated_at,sensitive) VALUES(?,?,?,?,?,?,?,?,1)",
        ("case-canary", "org-1", "synthetic", "draft", ct, nonce,
         "2026-12-15", "2026-12-15"))
    # The derived key and the password are never persisted either. Re-derive
    # independently from the stored salt to check the raw key bytes.
    salt_hex = store.query("SELECT value FROM meta WHERE key='vault_salt_hex'")[0]["value"]
    raw_key = derive_key(test_password, bytes.fromhex(salt_hex),
                         n=fast_kdf["n"], r=fast_kdf["r"], p=fast_kdf["p"],
                         dklen=fast_kdf["dklen"])
    store.close()
    vault.close()

    file_bytes = db_path.read_bytes()
    # Non-vacuous: the encrypted blob really is in the file...
    assert ct in file_bytes
    # ...but no plaintext canary, password, or raw key appears anywhere.
    assert canary.encode() not in file_bytes
    assert test_password.encode() not in file_bytes
    assert raw_key not in file_bytes

    # And it decrypts correctly after a full reopen.
    store2 = Store(str(db_path))
    vault2 = Vault(store=store2, kdf_params=fast_kdf)
    vault2.unlock(test_password)
    row = store2.query(
        "SELECT payload_enc, payload_nonce FROM cases WHERE id='case-canary'")[0]
    plain = vault2.decrypt(row["payload_nonce"], row["payload_enc"], CANARY_CONTEXT)
    assert plain.decode() == canary
    store2.close()
    vault2.close()


def test_sha256_stored_plaintext_in_meta_is_integrity_expectation(
        tmp_path, fast_kdf, test_password):
    """Hash stored in plaintext metadata matches the original; a flipped
    original mismatches (integrity detection). The hash proves nothing
    about the truth of the content (see crypto.sha256_hex docstring)."""
    original = b"synthetic original bytes for hashing only"
    digest = sha256_hex(original)
    assert digest == hashlib.sha256(original).hexdigest()

    store = Store(str(tmp_path / "app.db"))
    vault = Vault(store=store, kdf_params=fast_kdf)
    vault.unlock(test_password)
    vault.set_meta("evidence:synthetic-1:sha256", digest)
    store.close()
    vault.close()

    store2 = Store(str(tmp_path / "app.db"))
    stored = store2.query(
        "SELECT value FROM meta WHERE key='evidence:synthetic-1:sha256'")[0]["value"]
    assert stored == digest
    assert stored == sha256_hex(original)
    assert stored != sha256_hex(original[:-1] + b"X")  # corruption detected
    store2.close()
