"""Исполнитель очереди задач.

Забирает `queued`-задачи по одной, вызывает обработчик своего типа и
фиксирует исход. Границы ошибок:

  * `UnknownOutcome` → статус `unknown`, автоповтора нет;
  * `FloodWait` и прочие доменные ошибки → `failed`;
  * необработанное исключение → `failed` с текстом без секретов.

Обработчики регистрируются по типу задачи, поэтому новый тип (например
`spambot_check`) добавляется одной строкой в `handlers`.
"""

from __future__ import annotations

import json
import sqlite3
from dataclasses import dataclass
from typing import Any, Awaitable, Callable, Collection, Mapping

from core import jobs
from core.db import Database
from core.errors import FloodWait, HolderError, UnknownOutcome
from core.events import log_event, redact

MAX_ERROR_LEN = 300


@dataclass(frozen=True)
class Job:
    """Задача, уже переведённая в `running`."""

    id: int
    kind: str
    account_id: int | None
    payload: dict[str, Any]
    attempts: int


JobHandler = Callable[[Job], Awaitable[dict[str, Any]]]


@dataclass(frozen=True)
class DrainResult:
    """Итог одного прохода по очереди."""

    ok: int = 0
    failed: int = 0
    unknown: int = 0

    @property
    def done(self) -> int:
        """Сколько задач выполнено за проход."""
        return self.ok + self.failed + self.unknown

    def __add__(self, other: "DrainResult") -> "DrainResult":
        """Сложить итоги двух проходов по очереди."""
        return DrainResult(
            ok=self.ok + other.ok,
            failed=self.failed + other.failed,
            unknown=self.unknown + other.unknown,
        )

    @classmethod
    def from_status(cls, status: str) -> "DrainResult":
        """Собрать результат из одиночного статуса задачи."""
        return cls(
            ok=int(status == jobs.SUCCEEDED),
            failed=int(status == jobs.FAILED),
            unknown=int(status == jobs.UNKNOWN),
        )


class Worker:
    """Выполняет задачи из очереди обработчиками по типу."""

    def __init__(self, db: Database, handlers: Mapping[str, JobHandler]) -> None:
        self._db = db
        self._handlers = dict(handlers)

    async def drain(
        self, *, limit: int = 20, kinds: Collection[str] | None = None,
        should_stop: Callable[[], bool] | None = None,
    ) -> DrainResult:
        """Выполнить до `limit` задач, необязательно только заданных типов.

        Args:
            limit: Максимум задач за проход.
            kinds: Ограничение по типам, по умолчанию любые.
            should_stop: Проверяется между задачами; True прерывает проход.
                Текущая задача всегда доделывается до конца.

        Returns:
            Счётчики исходов.
        """
        ok = failed = unknown = 0
        for _ in range(max(0, limit)):
            if should_stop is not None and should_stop():
                break
            row = self._next(kinds)
            if row is None:
                break
            if not jobs.claim(self._db, int(row["id"])):
                continue
            status = await self._execute(row)
            ok += status == jobs.SUCCEEDED
            unknown += status == jobs.UNKNOWN
            failed += status == jobs.FAILED
        return DrainResult(ok=ok, failed=failed, unknown=unknown)

    async def run_job(self, job_id: int) -> str:
        """Выполнить конкретную задачу, если она ещё в очереди.

        Нужен для кнопок «сделать сейчас»: не хочется, чтобы проход по
        одному аккаунту забирал чужую задачу.

        Args:
            job_id: Задача, поставленная вызывающим кодом.

        Returns:
            Итоговый статус или `cancelled`, если задачу уже забрали.
        """
        row = self._db.conn.execute(
            "SELECT * FROM jobs WHERE id = ?", (job_id,)
        ).fetchone()
        if row is None or row["status"] != jobs.QUEUED:
            return jobs.CANCELLED
        if not jobs.claim(self._db, job_id):
            return jobs.CANCELLED
        return await self._execute(row)

    def _next(self, kinds: Collection[str] | None) -> sqlite3.Row | None:
        """Самая старая задача в очереди, при необходимости — нужного типа."""
        sql = "SELECT * FROM jobs WHERE status = 'queued'"
        params: list[Any] = []
        if kinds:
            placeholders = ",".join("?" for _ in kinds)
            sql += f" AND kind IN ({placeholders})"
            params.extend(sorted(kinds))
        sql += " ORDER BY id LIMIT 1"
        return self._db.conn.execute(sql, params).fetchone()

    async def _execute(self, row: sqlite3.Row) -> str:
        """Выполнить одну задачу и записать её исход."""
        job = _to_job(row)
        handler = self._handlers.get(job.kind)
        if handler is None:
            return self._finish(job, jobs.FAILED, error=f"нет обработчика: {job.kind}")

        try:
            result = await handler(job)
        except FloodWait as exc:
            return self._finish(job, jobs.FAILED, error=str(exc))
        except UnknownOutcome as exc:
            return self._finish(job, jobs.UNKNOWN, error=str(exc))
        except HolderError as exc:
            return self._finish(job, jobs.FAILED, error=str(exc))
        except Exception as exc:  # noqa: BLE001 — граница задач
            return self._finish(
                job, jobs.FAILED, error=f"{type(exc).__name__}: {exc}"
            )
        return self._finish(job, jobs.SUCCEEDED, result=result)

    def _finish(
        self,
        job: Job,
        status: str,
        *,
        result: dict[str, Any] | None = None,
        error: str | None = None,
    ) -> str:
        """Записать исход задачи и событие в журнал."""
        safe = _clean(error)
        jobs.finish(self._db, job.id, status, result=result, error=safe)
        if status != jobs.SUCCEEDED:
            log_event(
                self._db.conn, "warn", "job_failed",
                account_id=job.account_id, kind=job.kind, status=status, error=safe,
            )
        return status


def _to_job(row: sqlite3.Row) -> Job:
    """Превратить строку базы в задачу, разобрав JSON-полезную нагрузку."""
    return Job(
        id=int(row["id"]),
        kind=str(row["kind"]),
        account_id=_optional_int(row["account_id"]),
        payload=_payload(row["payload"]),
        attempts=int(row["attempts"] or 0),
    )


def _optional_int(value: Any) -> int | None:
    """None остаётся None, число приводится к int."""
    return None if value is None else int(value)


def _payload(raw: str | None) -> dict[str, Any]:
    """Разобрать payload, переживая мусор в базе."""
    try:
        value = json.loads(raw or "{}")
    except json.JSONDecodeError:
        return {}
    return value if isinstance(value, dict) else {}


def _clean(error: str | None) -> str | None:
    """Убрать возможные секреты и обрезать текст ошибки."""
    if error is None:
        return None
    return str(redact(error))[:MAX_ERROR_LEN]
