"""Токен панели, сессионная cookie и CSRF.

Панель слушает только loopback, но это не отменяет токен: на телефоне в
loopback ходят и другие приложения. Cookie подписана HMAC-ом от токена,
срок жизни ограничен, сравнение — constant-time.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import os
import time

COOKIE_SESSION = "holder_session"
COOKIE_CSRF = "holder_csrf"
SESSION_TTL = 12 * 3600
CLOCK_SKEW = 300


def _b64(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).decode().rstrip("=")


def _unb64(value: str) -> bytes:
    return base64.urlsafe_b64decode(value + "=" * (-len(value) % 4))


def issue_session(token: str, *, ttl: int = SESSION_TTL, now: int | None = None) -> str:
    ts = str(int(now if now is not None else time.time()))
    mac = hmac.new(token.encode("utf-8"), f"session:{ts}".encode(), hashlib.sha256).digest()
    return f"{ts}.{_b64(mac)}"


def verify_session(
    value: str | None, token: str, *, ttl: int = SESSION_TTL,
    now: int | None = None, not_before: int = 0,
) -> bool:
    if not value or not token or "." not in value:
        return False
    ts_raw, mac_raw = value.split(".", 1)
    if not ts_raw.isdigit():
        return False
    ts = int(ts_raw)
    current = int(now if now is not None else time.time())
    if ts > current + CLOCK_SKEW or current - ts > ttl or ts < not_before:
        return False
    expected = hmac.new(
        token.encode("utf-8"), f"session:{ts_raw}".encode(), hashlib.sha256
    ).digest()
    try:
        got = _unb64(mac_raw)
    except Exception:  # noqa: BLE001
        return False
    return hmac.compare_digest(expected, got)


def new_csrf() -> str:
    return _b64(os.urandom(32))


def csrf_ok(cookie_value: str | None, form_value: str | None) -> bool:
    if not cookie_value or not form_value:
        return False
    return hmac.compare_digest(cookie_value.encode(), form_value.encode())


def token_ok(expected: str, provided: str) -> bool:
    if not expected or not provided:
        return False
    return hmac.compare_digest(expected.encode(), provided.encode())


def mask_token(token: str) -> str:
    return f"{token[:4]}…{token[-4:]}" if len(token) > 10 else "***"


class LoginLimiter:
    """Счётчик неудачных попыток входа по адресу клиента.

    На телефоне все запросы идут с 127.0.0.1, поэтому лимит фактически
    защищает от перебора токена одним и тем же процессом.
    """

    def __init__(self, *, window: int = 300, max_fails: int = 10) -> None:
        self._window = window
        self._max_fails = max_fails
        self._fails: dict[str, list[float]] = {}

    def _recent(self, key: str) -> list[float]:
        now = time.time()
        recent = [ts for ts in self._fails.get(key, []) if now - ts < self._window]
        if recent:
            self._fails[key] = recent
        else:
            self._fails.pop(key, None)
        return recent

    def blocked(self, key: str) -> bool:
        """Пора ли отказывать без проверки токена."""
        return len(self._recent(key)) >= self._max_fails

    def fail(self, key: str) -> None:
        """Записать неудачную попытку."""
        self._fails.setdefault(key, []).append(time.time())

    def reset(self, key: str) -> None:
        """Сбросить счётчик после успешного входа."""
        self._fails.pop(key, None)
