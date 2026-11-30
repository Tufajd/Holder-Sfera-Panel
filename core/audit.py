"""Фильтры, экспорт и очистка журнала событий.

Журнал уже редактирует секреты на записи, поэтому фильтры работают только
по безопасным полям: уровню, событию, аккаунту, времени и тексту meta.
"""

from __future__ import annotations

import sqlite3
from typing import Any

LEVELS = ("debug", "info", "warn", "error")
PERIODS = (1, 7, 30, 90, 365)


def clean_filters(
    *,
    level: str = "",
    event: str = "",
    account: str = "",
    days: int = 7,
    query: str = "",
) -> dict[str, Any]:
    """Привести параметры страницы к безопасным значениям."""
    level = level if level in LEVELS else ""
    event = (event or "").strip()[:80]
    query = (query or "").strip()[:120]
    try:
        account_id = int(account) if str(account or "").strip() else None
    except ValueError:
        account_id = None
    if account_id is not None and account_id <= 0:
        account_id = None
    days = days if days in PERIODS else 7
    return {"level": level, "event": event, "account_id": account_id,
            "days": days, "query": query}


def _where(filters: dict[str, Any]) -> tuple[str, list[Any]]:
    clauses: list[str] = []
    params: list[Any] = []
    if filters["level"]:
        clauses.append("level = ?")
        params.append(filters["level"])
    if filters["event"]:
        clauses.append("event LIKE ?")
        params.append(f"%{filters['event']}%")
    if filters["account_id"] is not None:
        clauses.append("account_id = ?")
        params.append(filters["account_id"])
    if filters["days"]:
        clauses.append("ts >= datetime('now', ?)")
        params.append(f"-{filters['days']} days")
    if filters["query"]:
        clauses.append("(event LIKE ? OR meta LIKE ?)")
        like = f"%{filters['query']}%"
        params.extend([like, like])
    return (" WHERE " + " AND ".join(clauses)) if clauses else "", params


def search(
    conn: sqlite3.Connection,
    filters: dict[str, Any],
    *,
    limit: int = 200,
    offset: int = 0,
) -> tuple[list[sqlite3.Row], int]:
    """Страница журнала и общее число совпадений."""
    where, params = _where(filters)
    total = int(conn.execute(f"SELECT COUNT(*) FROM logs{where}", params).fetchone()[0])
    rows = conn.execute(
        f"SELECT * FROM logs{where} ORDER BY id DESC LIMIT ? OFFSET ?",
        [*params, max(1, min(limit, 1000)), max(0, offset)],
    ).fetchall()
    return rows, total


def export_rows(conn: sqlite3.Connection, filters: dict[str, Any]) -> list[sqlite3.Row]:
    """Выгрузка без пагинации, но с жёстким потолком."""
    where, params = _where(filters)
    return conn.execute(
        f"SELECT * FROM logs{where} ORDER BY id DESC LIMIT 10000", params
    ).fetchall()
