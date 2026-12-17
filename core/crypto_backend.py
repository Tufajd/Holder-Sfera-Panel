"""Активный backend AES-IGE для Telethon.

Telethon сам выбирает реализацию: `cryptg` (нативный модуль, если
установлен), `libssl` (OpenSSL через ctypes) или чистый Python `pyaes`.
Установка `cryptg` опциональна — она лишь заметно ускоряет чтение и
запись TData и расшифровку медиа. Панель показывает backend в диагностике.
"""

from __future__ import annotations

from typing import Any


def aes_backend() -> str:
    """Вернуть имя активного backend'а: `cryptg`, `libssl` или `pyaes`."""
    from telethon.crypto import aes as telethon_aes

    if getattr(telethon_aes, "cryptg", None) is not None:
        return "cryptg"
    libssl = getattr(telethon_aes, "libssl", None)
    if getattr(libssl, "encrypt_ige", None) and getattr(libssl, "decrypt_ige", None):
        return "libssl"
    return "pyaes"


def crypto_overview() -> dict[str, Any]:
    """Сводка для диагностики: backend и доступность ускорения."""
    backend = aes_backend()
    return {
        "aes_backend": backend,
        "accelerated": backend != "pyaes",
        "cryptg_installed": backend == "cryptg",
    }
