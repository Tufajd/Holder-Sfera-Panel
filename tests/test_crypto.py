"""Крипто: AES-GCM, AAD и verifier хранилища."""

from __future__ import annotations

import pytest

from core.crypto import Vault, new_salt, session_aad
from core.errors import VaultError


def test_roundtrip(vault):
    blob = vault.encrypt(b"session-data", session_aad(1))
    assert vault.decrypt(blob, session_aad(1)) == b"session-data"
    assert b"session-data" not in blob


def test_wrong_password_fails():
    salt = new_salt()
    good = Vault.from_password("right", salt, n=1024)
    bad = Vault.from_password("wrong", salt, n=1024)
    blob = good.encrypt(b"secret", session_aad(1))
    with pytest.raises(VaultError):
        bad.decrypt(blob, session_aad(1))


def test_aad_binds_to_account(vault):
    blob = vault.encrypt(b"session-of-7", session_aad(7))
    with pytest.raises(VaultError):
        vault.decrypt(blob, session_aad(8))


def test_tampered_blob_rejected(vault):
    blob = bytearray(vault.encrypt(b"payload", session_aad(1)))
    blob[-1] ^= 0x01
    with pytest.raises(VaultError):
        vault.decrypt(bytes(blob), session_aad(1))


def test_verifier(vault):
    assert vault.check_verifier(vault.verifier()) is True
    other = Vault.from_password("nope", new_salt(), n=1024)
    assert other.check_verifier(vault.verifier()) is False
    assert vault.check_verifier(None) is False


def test_empty_password_rejected():
    with pytest.raises(VaultError):
        Vault.from_password("", new_salt(), n=1024)
