"""Encrypted backup/restore: roundtrip, tamper failure, atomicity."""
import hashlib
import uuid

import pytest

from app.core.store import Store
from app.vault import (
    BACKUP_MAGIC,
    Vault,
    VaultIntegrityError,
    export_encrypted_backup,
    restore_encrypted_backup,
)


def _flip(data: bytes, offset: int) -> bytes:
    buf = bytearray(data)
    buf[offset] ^= 0x01
    return bytes(buf)


def test_backup_roundtrip_payload(tmp_path, fast_kdf, backup_password):
    payload = f"synthetic-backup-payload-{uuid.uuid4().hex}".encode()
    backup = tmp_path / "backup.lshb"
    manifest = export_encrypted_backup(
        payload, backup_password, backup, kdf_params=fast_kdf)
    blob = backup.read_bytes()
    assert blob.startswith(BACKUP_MAGIC)
    assert payload not in blob  # plaintext payload never stored
    assert manifest["sha256"] == hashlib.sha256(payload).hexdigest()
    assert manifest["plaintext_size_bytes"] == len(payload)

    dest = tmp_path / "restored.bin"
    assert restore_encrypted_backup(backup, backup_password, dest) == payload
    assert dest.read_bytes() == payload


def test_backup_restore_sqlite_file_bytes(tmp_path, fast_kdf, backup_password):
    """Realistic path: close the Store, back up its file bytes, restore
    to a separate location, and reopen the restored database."""
    db_path = tmp_path / "app.db"
    store = Store(str(db_path))
    store.execute(
        "INSERT INTO organisations(id,name_enc,created_at) VALUES(?,?,?)",
        ("org-backup-test", b"encrypted-not-plaintext", "2026-12-15"))
    store.close()

    backup = tmp_path / "app.lshb"
    export_encrypted_backup(
        db_path.read_bytes(), backup_password, backup, kdf_params=fast_kdf)

    restored = tmp_path / "restored" / "app.db"
    restored_bytes = restore_encrypted_backup(backup, backup_password, restored)
    assert restored_bytes == db_path.read_bytes()
    store2 = Store(str(restored))
    rows = store2.query("SELECT id FROM organisations")
    assert [r["id"] for r in rows] == ["org-backup-test"]
    store2.close()


def test_backup_tampered_ciphertext_fails_and_dest_untouched(
        tmp_path, fast_kdf, backup_password):
    payload = b"synthetic payload to protect"
    backup = tmp_path / "backup.lshb"
    export_encrypted_backup(payload, backup_password, backup, kdf_params=fast_kdf)
    tampered = tmp_path / "tampered.lshb"
    tampered.write_bytes(_flip(backup.read_bytes(), -1))  # last tag byte

    dest = tmp_path / "restored.bin"
    dest.write_bytes(b"SENTINEL-keep-me")
    with pytest.raises((VaultIntegrityError, ValueError)):
        restore_encrypted_backup(tampered, backup_password, dest)
    assert dest.read_bytes() == b"SENTINEL-keep-me"  # fail closed: no write


def test_backup_tampered_header_fails(tmp_path, fast_kdf, backup_password):
    backup = tmp_path / "backup.lshb"
    export_encrypted_backup(b"payload", backup_password, backup,
                            kdf_params=fast_kdf)
    # Byte inside the header/salt region (authenticated as associated data).
    tampered = tmp_path / "tampered.lshb"
    tampered.write_bytes(_flip(backup.read_bytes(), 80))
    dest = tmp_path / "restored.bin"
    with pytest.raises((VaultIntegrityError, ValueError)):
        restore_encrypted_backup(tampered, backup_password, dest)
    assert not dest.exists()


def test_backup_wrong_password_fails(tmp_path, fast_kdf, backup_password):
    backup = tmp_path / "backup.lshb"
    export_encrypted_backup(b"payload", backup_password, backup,
                            kdf_params=fast_kdf)
    dest = tmp_path / "restored.bin"
    with pytest.raises((VaultIntegrityError, ValueError)):
        restore_encrypted_backup(backup, "synthetic WRONG backup password", dest)
    assert not dest.exists()


def test_backup_bad_magic_and_truncated_fail(tmp_path, fast_kdf, backup_password):
    backup = tmp_path / "backup.lshb"
    export_encrypted_backup(b"payload", backup_password, backup,
                            kdf_params=fast_kdf)
    raw = backup.read_bytes()
    dest = tmp_path / "restored.bin"

    bad_magic = tmp_path / "badmagic.lshb"
    bad_magic.write_bytes(_flip(raw, 0))
    with pytest.raises((VaultIntegrityError, ValueError)):
        restore_encrypted_backup(bad_magic, backup_password, dest)
    assert not dest.exists()

    truncated = tmp_path / "truncated.lshb"
    truncated.write_bytes(raw[:40])
    with pytest.raises((VaultIntegrityError, ValueError)):
        restore_encrypted_backup(truncated, backup_password, dest)
    assert not dest.exists()


def test_backup_success_replaces_destination_atomically(
        tmp_path, fast_kdf, backup_password):
    backup = tmp_path / "backup.lshb"
    export_encrypted_backup(b"new-payload", backup_password, backup,
                            kdf_params=fast_kdf)
    dest = tmp_path / "restored.bin"
    dest.write_bytes(b"old content to be replaced")
    assert restore_encrypted_backup(backup, backup_password, dest) == b"new-payload"
    assert dest.read_bytes() == b"new-payload"


def test_vault_export_encrypted_wrapper_uses_db_file(
        tmp_path, fast_kdf, test_password, backup_password):
    db_path = tmp_path / "vault.db"
    v = Vault(db_path=db_path, kdf_params=fast_kdf)
    v.unlock(test_password)
    v.set_meta("note", "synthetic non-sensitive note")
    v.close()  # closed DB file is the consistent backup snapshot

    expected = db_path.read_bytes()
    backup = tmp_path / "db.lshb"
    v.export_encrypted(backup, backup_password)  # payload=None -> db file bytes
    dest = tmp_path / "restored.db"
    assert restore_encrypted_backup(backup, backup_password, dest) == expected
