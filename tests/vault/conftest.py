"""Shared fixtures for vault tests.

TEST_PASSWORD / BACKUP_PASSWORD below are synthetic test-only strings used
by these tests. They are not production or demo credentials (see
app/vault/README.md: demo-mode password handling is the lead's decision).
"""
import pytest

FAST_KDF = {"n": 1024, "r": 8, "p": 1, "dklen": 32, "salt_len": 16}
TEST_PASSWORD = "synthetic-test-password-only-not-a-real-credential"
BACKUP_PASSWORD = "synthetic-backup-test-password-not-a-real-credential"


@pytest.fixture()
def fast_kdf():
    return dict(FAST_KDF)


@pytest.fixture()
def test_password():
    return TEST_PASSWORD


@pytest.fixture()
def backup_password():
    return BACKUP_PASSWORD
