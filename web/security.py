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
import secrets
import time

COOKIE_SESSION = "holder_session"
COOKIE_CSRF = "holder_csrf"
SESSION_TTL = 12 * 3600
CLOCK_SKEW = 300


def _b64(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).decode().rstrip("=")


def _unb64(value: str) -> bytes:
    return base64.urlsafe_b64decode(value + "=" * (-len(value) % 4))


def _session_mac(token: str, payload: str) -> bytes:
    return hmac.new(token.encode("utf-8"), payload.encode(), hashlib.sha256).digest()


def _fresh(ts_raw: str, *, ttl: int, now: int | None, not_before: int) -> bool:
    if not ts_raw.isdigit():
        return False
    ts = int(ts_raw)
    current = int(now if now is not None else time.time())
    return (
        ts <= current + CLOCK_SKEW
        and current - ts <= ttl
        and ts >= not_before
    )


def issue_session(token: str, *, ttl: int = SESSION_TTL, now: int | None = None) -> str:
    ts = str(int(now if now is not None else time.time()))
    nonce = secrets.token_urlsafe(16)
    mac = _session_mac(token, f"session:v2:{ts}:{nonce}")
    return f"{ts}.{nonce}.{_b64(mac)}"


def verify_session(
    value: str | None, token: str, *, ttl: int = SESSION_TTL,
    now: int | None = None, not_before: int = 0,
) -> bool:
    if not value or not token:
        return False
    parts = value.split(".")
    if len(parts) == 3:
        ts_raw, nonce, mac_raw = parts
        if not 16 <= len(nonce) <= 64:
            return False
        if not all(ch.isalnum() or ch in "-_" for ch in nonce):
            return False
        payload = f"session:v2:{ts_raw}:{nonce}"
    elif len(parts) == 2:
        ts_raw, mac_raw = parts
        payload = f"session:{ts_raw}"
    else:
        return False
    if not _fresh(ts_raw, ttl=ttl, now=now, not_before=not_before):
        return False
    expected = _session_mac(token, payload)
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
    """Счётчик неудачных попыток входа по адресу клиента и общий по процессу.

    На телефоне все запросы идут с 127.0.0.1, поэтому лимит фактически
    защищает от перебора токена одним и тем же процессом. Общий счётчик не
    даёт обойти лимит, подставляя разные X-Forwarded-For через доверенный прокси.
    """

    GLOBAL_KEY = "*"

    def __init__(self, *, window: int = 300, max_fails: int = 10) -> None:
        self._window = window
        self._max_fails = max_fails
        self._global_max = max_fails * 3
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
        return (
            len(self._recent(key)) >= self._max_fails
            or len(self._recent(self.GLOBAL_KEY)) >= self._global_max
        )

    def fail(self, key: str) -> None:
        """Записать неудачную попытку в личный и общий счётчики."""
        now = time.time()
        self._fails.setdefault(key, []).append(now)
        self._fails.setdefault(self.GLOBAL_KEY, []).append(now)

    def reset(self, key: str) -> None:
        """Сбросить счётчик после успешного входа."""
        self._fails.pop(key, None)
