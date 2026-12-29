"""Labour Shield vault (agent 11): encryption, lock, backup/restore.

See ``app/vault/README.md`` for parameters, benchmark results and the
threat model. No production (or demo) password is hard-coded here; the
caller supplies a password at runtime.
"""
from app.vault.crypto import (
    DEFAULT_DKLEN,
    DEFAULT_SCRYPT_N,
    DEFAULT_SCRYPT_P,
    DEFAULT_SCRYPT_R,
    VaultError,
    VaultIntegrityError,
    VaultLockedError,
    benchmark_scrypt,
    decrypt_record,
    derive_key,
    encrypt_record,
    sha256_hex,
)
from app.vault.vault import (
    BACKUP_MAGIC,
    BACKUP_VERSION,
    Vault,
    export_encrypted,
    export_encrypted_backup,
    restore_encrypted,
    restore_encrypted_backup,
)

__all__ = [
    "Vault",
    "VaultError",
    "VaultLockedError",
    "VaultIntegrityError",
    "derive_key",
    "encrypt_record",
    "decrypt_record",
    "sha256_hex",
    "benchmark_scrypt",
    "export_encrypted_backup",
    "restore_encrypted_backup",
    "export_encrypted",
    "restore_encrypted",
    "BACKUP_MAGIC",
    "BACKUP_VERSION",
    "DEFAULT_SCRYPT_N",
    "DEFAULT_SCRYPT_R",
    "DEFAULT_SCRYPT_P",
    "DEFAULT_DKLEN",
]
