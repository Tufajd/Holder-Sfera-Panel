"""Журнал событий с редакцией секретов.

В meta никогда не попадают коды, пароли, ключи, сессии и содержимое
прокси-ссылок: такие поля вырезаются по имени, а длинные hex-строки
маскируются даже внутри свободного текста (AC-15).
"""

from __future__ import annotations

import json
import re
import sqlite3
from typing import Any

LEVELS = {"debug", "info", "warn", "error"}

SENSITIVE_KEYS = {
    "code",
    "sms_code",
    "password",
    "pass",
    "pwd",
    "session",
    "session_string",
    "api_hash",
    "token",
    "secret",
    "proxy_secret",
    "phone_code_hash",
    "auth_key",
    "key",
}

_HEX_RE = re.compile(r"\b[0-9a-fA-F]{24,}\b")


def redact(value: Any, *, key: str = "") -> Any:
    if key.lower() in SENSITIVE_KEYS:
        return "***"
    if isinstance(value, str):
        return _HEX_RE.sub("***", value)
    if isinstance(value, dict):
        return {k: redact(v, key=k) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [redact(v) for v in value]
    return value


def log_event(
    conn: sqlite3.Connection,
    level: str,
    event: str,
    *,
    account_id: int | None = None,
    **meta: Any,
) -> None:
    if level not in LEVELS:
        level = "info"
    safe = {k: redact(v, key=k) for k, v in meta.items()}
    conn.execute(
        "INSERT INTO logs(level, event, account_id, meta) VALUES (?, ?, ?, ?)",
        (
            level,
            event,
            account_id,
            json.dumps(safe, ensure_ascii=False, default=str) if safe else None,
        ),
    )


def tail(conn: sqlite3.Connection, limit: int = 50) -> list[sqlite3.Row]:
    return conn.execute(
        "SELECT * FROM logs ORDER BY id DESC LIMIT ?", (limit,)
    ).fetchall()
