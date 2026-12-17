"""Активный backend AES-IGE и опциональный cryptg."""

from __future__ import annotations

from core import crypto_backend


def test_aes_backend_detects_cryptg(monkeypatch):
    from telethon.crypto import aes

    monkeypatch.setattr(aes, "cryptg", object(), raising=False)
    assert crypto_backend.aes_backend() == "cryptg"
    overview = crypto_backend.crypto_overview()
    assert overview == {
        "aes_backend": "cryptg",
        "accelerated": True,
        "cryptg_installed": True,
    }


def test_aes_backend_uses_libssl_when_available(monkeypatch):
    from telethon.crypto import aes

    monkeypatch.setattr(aes, "cryptg", None, raising=False)
    libssl = type(
        "LibSslStub",
        (),
        {"encrypt_ige": lambda *a: b"", "decrypt_ige": lambda *a: b""},
    )
    monkeypatch.setattr(aes, "libssl", libssl(), raising=False)
    assert crypto_backend.aes_backend() == "libssl"
    overview = crypto_backend.crypto_overview()
    assert overview["accelerated"] is True and overview["cryptg_installed"] is False


def test_aes_backend_falls_back_to_pyaes(monkeypatch):
    from telethon.crypto import aes

    monkeypatch.setattr(aes, "cryptg", None, raising=False)
    libssl = type("LibSslStub", (), {"encrypt_ige": None, "decrypt_ige": None})
    monkeypatch.setattr(aes, "libssl", libssl(), raising=False)
    assert crypto_backend.aes_backend() == "pyaes"
    overview = crypto_backend.crypto_overview()
    assert overview["accelerated"] is False and overview["cryptg_installed"] is False
