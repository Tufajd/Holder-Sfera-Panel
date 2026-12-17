"""Сессионные cookie: текущий формат и совместимость со старым."""

from __future__ import annotations

import base64
import hashlib
import hmac

from web import security

TOKEN = "test-token"
NOW = 1_700_000_000


def _legacy(ts: int, token: str = TOKEN) -> str:
    mac = hmac.new(token.encode(), f"session:{ts}".encode(), hashlib.sha256).digest()
    raw = base64.urlsafe_b64encode(mac).decode().rstrip("=")
    return f"{ts}.{raw}"


def test_issue_session_uses_v2_nonce():
    value = security.issue_session(TOKEN, now=NOW)
    parts = value.split(".")
    assert len(parts) == 3
    assert parts[0] == str(NOW)
    assert len(parts[1]) >= 16
    assert security.verify_session(value, TOKEN, now=NOW)


def test_issue_session_has_unique_nonce():
    first = security.issue_session(TOKEN, now=NOW)
    second = security.issue_session(TOKEN, now=NOW)
    assert first != second


def test_legacy_session_is_still_valid():
    value = _legacy(NOW)
    assert security.verify_session(value, TOKEN, now=NOW)
    assert not security.verify_session(value, "other-token", now=NOW)


def test_session_rejects_expired_future_and_tampered():
    value = security.issue_session(TOKEN, now=NOW, ttl=60)
    assert not security.verify_session(value, TOKEN, ttl=60, now=NOW + 61)
    assert not security.verify_session(value, TOKEN, now=NOW - security.CLOCK_SKEW - 1)
    assert not security.verify_session(value, TOKEN, ttl=60, now=NOW, not_before=NOW + 1)
    assert not security.verify_session(value[:-1] + ("A" if value[-1] != "A" else "B"), TOKEN, now=NOW)


def test_session_rejects_bad_shape_and_nonce():
    assert not security.verify_session(None, TOKEN, now=NOW)
    assert not security.verify_session("", TOKEN, now=NOW)
    assert not security.verify_session(f"{NOW}.one.two.three", TOKEN, now=NOW)
    assert not security.verify_session(f"{NOW}.bad nonce.{_legacy(NOW).split('.')[1]}", TOKEN, now=NOW)
    assert not security.verify_session(f"not-a-time.nonce.{_legacy(NOW).split('.')[1]}", TOKEN, now=NOW)


def test_login_limiter_global_cap_blocks_key_rotation():
    limiter = security.LoginLimiter(window=300, max_fails=10)
    for i in range(30):
        assert not limiter.blocked(f"10.0.0.{i}")
        limiter.fail(f"10.0.0.{i}")
    assert limiter.blocked("10.0.0.99")
    assert limiter.blocked(security.LoginLimiter.GLOBAL_KEY)
