"""Фоновые задачи экспорта: состояние в SQLite и безопасная выдача файла."""

from __future__ import annotations

import time
import uuid
from pathlib import Path
from typing import Any

from core.db import Database

QUEUED = "queued"
PROCESSING = "processing"
COMPLETED = "completed"
FAILED = "failed"

ACTIVE = (QUEUED, PROCESSING)
ALL = (QUEUED, PROCESSING, COMPLETED, FAILED)


def create(db: Database, kind: str, total: int) -> str:
    job_id = uuid.uuid4().hex
    now = time.time()
    db.conn.execute(
        """INSERT INTO export_jobs(
               id, type, status, message, total, done, created, updated
           ) VALUES (?, ?, 'queued', '', ?, 0, ?, ?)""",
        (job_id, kind, int(total), now, now),
    )
    return job_id


def update(
    db: Database, job_id: str, *, status: str | None = None, message: str | None = None,
    done: int | None = None, error_code: str | None = None,
    file_path: str | None = None, expires_at: float | None = None,
) -> None:
    fields: list[str] = ["updated = ?"]
    values: list[Any] = [time.time()]
    for name, value in (
        ("status", status), ("message", message), ("done", done),
        ("error_code", error_code), ("file_path", file_path), ("expires_at", expires_at),
    ):
        if value is not None:
            fields.append(f"{name} = ?")
            values.append(value)
    values.append(job_id)
    db.conn.execute(
        f"UPDATE export_jobs SET {', '.join(fields)} WHERE id = ?", tuple(values)
    )


def get(conn, job_id: str):
    return conn.execute("SELECT * FROM export_jobs WHERE id = ?", (job_id,)).fetchone()


def recent(conn, limit: int = 30) -> list[Any]:
    return conn.execute(
        "SELECT * FROM export_jobs ORDER BY updated DESC LIMIT ?", (limit,)
    ).fetchall()


def public(row) -> dict[str, Any]:
    """Публичное состояние без пути к файлу."""
    return {
        "job_id": row["id"],
        "type": row["type"],
        "status": row["status"],
        "message": row["message"],
        "total": int(row["total"] or 0),
        "done": int(row["done"] or 0),
        "error_code": row["error_code"],
        "expires_at": row["expires_at"],
        "downloadable": bool(row["file_path"]) and row["status"] == COMPLETED,
        "created": row["created"],
        "updated": row["updated"],
    }


def cleanup(db: Database, now: float | None = None) -> int:
    """Удалить истёкшие задачи и их файлы."""
    moment = time.time() if now is None else now
    rows = db.conn.execute(
        "SELECT id, file_path FROM export_jobs WHERE expires_at IS NOT NULL AND expires_at <= ?",
        (moment,),
    ).fetchall()
    removed = 0
    for row in rows:
        if row["file_path"]:
            Path(str(row["file_path"])).unlink(missing_ok=True)
        db.conn.execute("DELETE FROM export_jobs WHERE id = ?", (row["id"],))
        removed += 1
    return removed
