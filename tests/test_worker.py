"""Исполнитель очереди: статусы, границы ошибок, фильтр по типам."""

from __future__ import annotations

import asyncio

import pytest

from core import jobs
from core.errors import UnknownOutcome
from core.worker import Worker


def run(coro):
    """Выполнить корутину без pytest-asyncio."""
    return asyncio.run(coro)


async def ok_handler(job):
    return {"done": job.id}


async def failing_handler(job):
    raise ValueError("сломалось")


async def unknown_handler(job):
    raise UnknownOutcome("соединение оборвалось после отправки")


def status_of(db, job_id: int) -> str:
    row = db.conn.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)).fetchone()
    return str(row["status"])


def test_missing_handler_marks_failed(db):
    job_id = jobs.enqueue(db, "sync")
    worker = Worker(db, {})

    result = run(worker.drain())

    assert result.failed == 1
    assert status_of(db, job_id) == "failed"
    row = db.conn.execute("SELECT error FROM jobs WHERE id = ?", (job_id,)).fetchone()
    assert "нет обработчика" in row["error"]


def test_handler_result_is_stored(db):
    job_id = jobs.enqueue(db, "sync")
    worker = Worker(db, {"sync": ok_handler})

    result = run(worker.drain())

    assert result.ok == 1
    assert status_of(db, job_id) == "succeeded"


def test_unknown_outcome_is_not_failed(db):
    job_id = jobs.enqueue(db, "send_text", auto_retry=0)
    worker = Worker(db, {"send_text": unknown_handler})

    result = run(worker.drain())

    assert result.unknown == 1
    assert status_of(db, job_id) == "unknown"


def test_exception_marks_failed_with_type(db):
    job_id = jobs.enqueue(db, "sync")
    worker = Worker(db, {"sync": failing_handler})

    result = run(worker.drain())

    assert result.failed == 1
    row = db.conn.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)).fetchone()
    assert row["error"] == "ValueError: сломалось"


def test_kind_filter_runs_only_requested(db):
    sync_id = jobs.enqueue(db, "sync")
    other_id = jobs.enqueue(db, "spambot_check")
    worker = Worker(db, {"sync": ok_handler, "spambot_check": ok_handler})

    result = run(worker.drain(kinds={"sync"}))

    assert result.ok == 1
    assert status_of(db, sync_id) == "succeeded"
    assert status_of(db, other_id) == "queued"


def test_limit_caps_processed_jobs(db):
    for _ in range(3):
        jobs.enqueue(db, "sync")
    worker = Worker(db, {"sync": ok_handler})

    result = run(worker.drain(limit=2))

    assert result.done == 2
    queued = db.conn.execute(
        "SELECT COUNT(*) FROM jobs WHERE status = 'queued'"
    ).fetchone()[0]
    assert queued == 1


def test_cancelled_job_is_not_taken(db):
    job_id = jobs.enqueue(db, "sync")
    jobs.cancel(db, job_id)
    worker = Worker(db, {"sync": ok_handler})

    result = run(worker.drain())

    assert result.done == 0
    assert status_of(db, job_id) == "cancelled"


@pytest.mark.parametrize("kind", ["send_text", "send_media"])
def test_send_jobs_do_not_autoretry(db, kind):
    jobs.enqueue(db, kind, account_id=None)
    row = db.conn.execute("SELECT auto_retry FROM jobs ORDER BY id DESC").fetchone()
    assert row["auto_retry"] == 0
