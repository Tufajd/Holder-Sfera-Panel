"""Диспетчер задач: статусы и восстановление после перезапуска.

Правила:
  * статусы queued / running / succeeded / failed / cancelled / unknown;
  * на аккаунт — не больше одной активной задачи (держит частичный
    уникальный индекс в БД, а не только код);
  * операция отправки с неизвестным исходом никогда не повторяется
    автоматически: у send-задач auto_retry = 0.
"""

from __future__ import annotations

import json
import sqlite3
from typing import Any, Collection

from core.db import Database
from core.errors import ConflictError

QUEUED = "queued"
RUNNING = "running"
SUCCEEDED = "succeeded"
FAILED = "failed"
CANCELLED = "cancelled"
UNKNOWN = "unknown"

ALL_STATUSES = {QUEUED, RUNNING, SUCCEEDED, FAILED, CANCELLED, UNKNOWN}
ACTIVE = (QUEUED, RUNNING)

KINDS = {
    "sync",
    "send_text",
    "send_media",
    "spambot_check",
    "codes_fetch",
    "avatar_update",
}
SEND_KINDS = {"send_text", "send_media"}

_TS = "strftime('%Y-%m-%dT%H:%M:%fZ','now')"


def _default_retry(kind: str) -> int:
    """Повторять ли задачу автоматически: отправки — никогда."""
    return 0 if kind in SEND_KINDS else 1


def enqueue(
    db: Database,
    kind: str,
    *,
    account_id: int | None = None,
    payload: dict[str, Any] | None = None,
    idempotency_key: str | None = None,
    auto_retry: int | None = None,
) -> int:
    """Поставить задачу в очередь.

    Args:
        db: Открытая база.
        kind: Тип задачи из `KINDS`.
        account_id: Аккаунт-исполнитель, если нужен.
        payload: Параметры задачи, сохраняются как JSON.
        idempotency_key: Ключ, защищающий от дублей.
        auto_retry: Переопределить политику повтора. По умолчанию
            отправки не повторяются, остальные повторяются.

    Returns:
        id задачи.

    Raises:
        ConflictError: Неизвестный тип, дубль или занятый аккаунт.
    """
    if kind not in KINDS:
        raise ConflictError(f"неизвестный тип задачи: {kind}")

    retry = _default_retry(kind) if auto_retry is None else int(auto_retry)
    with db.transaction() as tx:
        try:
            cursor = tx.execute(
                """INSERT INTO jobs(account_id, kind, payload, idempotency_key, auto_retry)
                   VALUES (?, ?, ?, ?, ?)""",
                (
                    account_id,
                    kind,
                    json.dumps(payload or {}, ensure_ascii=False),
                    idempotency_key,
                    retry,
                ),
            )
        except sqlite3.IntegrityError as exc:
            raise ConflictError(
                "у аккаунта уже есть активная задача или такой ключ идемпотентности"
            ) from exc
        return int(cursor.lastrowid or 0)


def claim(db: Database, job_id: int) -> bool:
    """queued → running. False, если задачу уже забрали."""
    with db.transaction() as tx:
        cur = tx.execute(
            f"UPDATE jobs SET status = 'running', started_at = {_TS}, attempts = attempts + 1 "
            "WHERE id = ? AND status = 'queued'",
            (job_id,),
        )
        return cur.rowcount == 1


def finish(
    db: Database,
    job_id: int,
    status: str,
    *,
    result: dict[str, Any] | None = None,
    error: str | None = None,
) -> None:
    """Зафиксировать исход задачи.

    Args:
        db: Открытая база.
        job_id: Задача.
        status: Один из `ALL_STATUSES`.
        result: Результат для журнала.
        error: Текст ошибки без секретов.

    Raises:
        ConflictError: Неизвестный статус.
    """
    if status not in ALL_STATUSES:
        raise ConflictError(f"неизвестный статус задачи: {status}")
    with db.transaction() as tx:
        tx.execute(
            f"""UPDATE jobs SET status = ?, result = ?, error = ?, finished_at = {_TS}
                 WHERE id = ?""",
            (
                status,
                None if result is None else json.dumps(result, ensure_ascii=False),
                error,
                job_id,
            ),
        )


def cancel(db: Database, job_id: int) -> bool:
    """Отменить задачу, если она ещё не завершена."""
    with db.transaction() as tx:
        cur = tx.execute(
            f"""UPDATE jobs SET status = 'cancelled', finished_at = {_TS}
                 WHERE id = ? AND status IN ('queued','running')""",
            (job_id,),
        )
        return cur.rowcount == 1


def recover_interrupted(db: Database) -> int:
    """При старте: всё, что было running, стало неизвестным.

    Не failed: мы не знаем, доехало ли сообщение. Именно поэтому такие
    задачи не повторяются сами.
    """
    with db.transaction() as tx:
        cur = tx.execute(
            f"""UPDATE jobs
                   SET status = 'unknown',
                       error = COALESCE(error, 'прервано перезапуском ядра'),
                       finished_at = {_TS}
                 WHERE status = 'running'"""
        )
        return cur.rowcount


def requeue_recoverable(db: Database) -> tuple[int, int]:
    """Возвращает в очередь только безопасное: не-отправки с auto_retry.

    Возвращает (вернули, пропустили).
    """
    requeued = skipped = 0
    rows = db.conn.execute(
        "SELECT id, account_id FROM jobs WHERE status = 'unknown' AND auto_retry = 1 "
        "AND kind NOT IN ('send_text','send_media')"
    ).fetchall()
    for row in rows:
        try:
            with db.transaction() as tx:
                tx.execute("UPDATE jobs SET status = 'queued' WHERE id = ?", (row["id"],))
            requeued += 1
        except sqlite3.IntegrityError:
            skipped += 1  # у аккаунта уже есть активная задача
    return requeued, skipped


def active_for_account(conn: sqlite3.Connection, account_id: int) -> sqlite3.Row | None:
    """Активная задача аккаунта: одна на аккаунт по инварианту базы."""
    return conn.execute(
        "SELECT * FROM jobs WHERE account_id = ? AND status IN ('queued','running')",
        (account_id,),
    ).fetchone()


def list_jobs(conn: sqlite3.Connection, limit: int = 50) -> list[sqlite3.Row]:
    """Последние задачи в обратном порядке добавления."""
    return conn.execute(
        "SELECT * FROM jobs ORDER BY id DESC LIMIT ?", (limit,)
    ).fetchall()


def get_job(conn: sqlite3.Connection, job_id: int) -> sqlite3.Row | None:
    """Одна задача по id или None."""
    return conn.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)).fetchone()


def recent(
    conn: sqlite3.Connection, kinds: Collection[str], limit: int = 20
) -> list[sqlite3.Row]:
    """Последние задачи указанных типов."""
    placeholders = ",".join("?" for _ in kinds)
    return conn.execute(
        f"""SELECT * FROM jobs WHERE kind IN ({placeholders})
             ORDER BY id DESC LIMIT ?""",
        (*sorted(kinds), limit),
    ).fetchall()


def last_for_account(
    conn: sqlite3.Connection, account_id: int, kind: str | None = None
) -> sqlite3.Row | None:
    """Последняя задача аккаунта, при необходимости — нужного типа."""
    sql = "SELECT * FROM jobs WHERE account_id = ?"
    params: list[Any] = [account_id]
    if kind is not None:
        sql += " AND kind = ?"
        params.append(kind)
    sql += " ORDER BY id DESC LIMIT 1"
    return conn.execute(sql, params).fetchone()
