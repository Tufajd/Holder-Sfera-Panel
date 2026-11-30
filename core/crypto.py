"""Ключ хранилища и шифрование полей.

Сессии Telegram никогда не лежат в базе открытым текстом: AES-GCM,
ключ выводится из пароля через scrypt. Соль и verifier хранятся в
таблице settings, сам пароль — нигде (AC-02: без пароля база бесполезна).

AAD привязывает шифротекст к месту: сессия аккаунта 7 не расшифруется,
если её подсунуть аккаунту 8.
"""

from __future__ import annotations

import os

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.scrypt import Scrypt

from core.errors import VaultError

VERSION = 0x01
SALT_LEN = 16
NONCE_LEN = 12
KEY_LEN = 32
MIN_BLOB_LEN = 1 + NONCE_LEN + 16  # версия + nonce + tag
VERIFIER_PLAINTEXT = b"tg-holder/vault/v1"
VERIFIER_AAD = "vault:verifier"


def new_salt() -> bytes:
    return os.urandom(SALT_LEN)


def derive_key(
    password: str,
    salt: bytes,
    *,
    n: int = 32768,
    r: int = 8,
    p: int = 1,
) -> bytes:
    """scrypt: n=2^15, r=8 — примерно 32 МБ памяти на один вывод."""
    if not password:
        raise VaultError("пустой пароль хранилища")
    if len(salt) != SALT_LEN:
        raise VaultError("неверная длина соли")
    kdf = Scrypt(salt=salt, length=KEY_LEN, n=n, r=r, p=p)
    return kdf.derive(password.encode("utf-8"))


class Vault:
    """Обёртка над AES-GCM с версией формата."""

    def __init__(self, key: bytes) -> None:
        if len(key) != KEY_LEN:
            raise VaultError("ключ должен быть 32 байта")
        self._aead = AESGCM(key)

    @classmethod
    def from_password(
        cls,
        password: str,
        salt: bytes,
        *,
        n: int = 32768,
        r: int = 8,
        p: int = 1,
    ) -> "Vault":
        return cls(derive_key(password, salt, n=n, r=r, p=p))

    def encrypt(self, plaintext: bytes, aad: str) -> bytes:
        nonce = os.urandom(NONCE_LEN)
        ct = self._aead.encrypt(nonce, plaintext, aad.encode("utf-8"))
        return bytes([VERSION]) + nonce + ct

    def decrypt(self, blob: bytes | memoryview | None, aad: str) -> bytes:
        if not blob:
            raise VaultError("нет данных для расшифровки")
        blob = bytes(blob)
        if len(blob) < MIN_BLOB_LEN:
            raise VaultError("повреждённый шифротекст")
        if blob[0] != VERSION:
            raise VaultError(f"неизвестная версия формата: {blob[0]}")
        nonce, ct = blob[1 : 1 + NONCE_LEN], blob[1 + NONCE_LEN :]
        try:
            return self._aead.decrypt(nonce, ct, aad.encode("utf-8"))
        except InvalidTag as exc:
            raise VaultError("неверный ключ или повреждённые данные") from exc

    def verifier(self) -> bytes:
        return self.encrypt(VERIFIER_PLAINTEXT, VERIFIER_AAD)

    def check_verifier(self, blob: bytes | None) -> bool:
        try:
            return self.decrypt(blob, VERIFIER_AAD) == VERIFIER_PLAINTEXT
        except VaultError:
            return False


def session_aad(account_id: int) -> str:
    """AAD для поля session_enc конкретного аккаунта."""
    return f"account:{account_id}:session"
