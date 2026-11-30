"""Получение кода входа из служебного чата Telegram.

Коды приходят в чат с аккаунтом 777000 (+427777). Кнопка в панели
запрашивает последние пять сообщений, ищет пятизначный код и показывает
его вместе со временем сообщения. Фонового чтения кодов нет: только
явное действие пользователя.

Сам код не пишется в журнал: он попадает в результат задачи и на
страницу аккаунта, а в событии остаются только факт находки и время.
"""

from __future__ import annotations

import json
import re
import sqlite3
from dataclasses import dataclass
from typing import Any

from core import accounts as repo
from core import jobs
from core.account_job import AccountJob
from core.auth_fsm import ServiceMessage, TelegramPort
from core.db import Database
from core.events import log_event
from core.worker import Job, Worker

SERVICE_LIMIT = 5
CODE_LENGTH = 5

_CODE_RE = re.compile(rf"(?<!\d)(\d{{{CODE_LENGTH}}})(?!\d)")


@dataclass(frozen=True)
class FoundCode:
    """Найденный код и время сообщения, в котором он пришёл."""

    code: str
    sent_at: str


def parse_code(messages: list[ServiceMessage]) -> FoundCode | None:
    """Найти пятизначный код в сообщениях служебного чата.

    Сообщения ожидаются от новых к старым: возвращается первый код, то
    есть самый свежий. Шестизначные числа, телефоны и даты не подходят
    из-за границ цифр в регулярном выражении.

    Args:
        messages: Последние сообщения чата 777000.

    Returns:
        Код и время сообщения или None, если кода нет.
    """
    for message in messages:
        match = _CODE_RE.search(message.text or "")
        if match is not None:
            return FoundCode(code=match.group(1), sent_at=message.sent_at)
    return None


class CodeHandler(AccountJob):
    """Обработчик задачи `codes_fetch`."""

    async def __call__(self, job: Job) -> dict[str, Any]:
        """Прочитать последние сообщения и вернуть найденный код.

        Args:
            job: Задача с заполненным `account_id`.

        Returns:
            `{"found": ..., "code": ..., "sent_at": ...}`; код равен None,
            если в последних сообщениях его нет.

        Raises:
            ConflictError: Аккаунт не готов или занят.
            FloodWait: Telegram просит подождать.
            SessionInvalidError: Сессия отозвана.
        """

        async def action(port: TelegramPort, account_id: int) -> FoundCode | None:
            found = parse_code(await port.service_messages(SERVICE_LIMIT))
            log_event(
                self._db.conn,
                "info",
                "code_checked",
                account_id=account_id,
                found=found is not None,
                sent_at=found.sent_at if found else None,
            )
            return found

        found = await self._with_port(job.account_id, action)
        return {
            "found": found is not None,
            "code": found.code if found else None,
            "sent_at": found.sent_at if found else None,
        }


@dataclass(frozen=True)
class CodeOutcome:
    """Итог ручного получения кода."""

    job_id: int
    status: str
    code: str | None = None
    sent_at: str | None = None

    @property
    def found(self) -> bool:
        """Задача выполнена и код найден."""
        return self.status == jobs.SUCCEEDED and self.code is not None

    @property
    def failed(self) -> bool:
        """Задача не выполнена или её исход неизвестен."""
        return self.status != jobs.SUCCEEDED


class CodeService:
    """Ручное получение кода: проверить вход, поставить задачу и выполнить."""

    def __init__(self, db: Database, worker: Worker) -> None:
        self._db = db
        self._worker = worker

    async def fetch(self, account_id: int) -> CodeOutcome:
        """Запросить код у готового аккаунта.

        Args:
            account_id: Аккаунт в состоянии READY без паузы.

        Returns:
            Итог задачи и найденный код, если он был.

        Raises:
            ConflictError: Аккаунт не готов или у него уже есть задача.
        """
        repo.require_ready(self._db, account_id)
        job_id = jobs.enqueue(self._db, "codes_fetch", account_id=account_id)
        log_event(
            self._db.conn, "info", "code_requested",
            account_id=account_id, job=job_id,
        )
        status = await self._worker.run_job(job_id)
        result = _job_result(self._db.conn, job_id)
        return CodeOutcome(
            job_id=job_id,
            status=status,
            code=_optional_text(result.get("code")),
            sent_at=_optional_text(result.get("sent_at")),
        )


def _job_result(conn: sqlite3.Connection, job_id: int) -> dict[str, Any]:
    """Разобрать JSON-результат задачи, переживая мусор в базе."""
    row = jobs.get_job(conn, job_id)
    if row is None or not row["result"]:
        return {}
    try:
        value = json.loads(row["result"])
    except (TypeError, json.JSONDecodeError):
        return {}
    return value if isinstance(value, dict) else {}


def _optional_text(value: Any) -> str | None:
    """Строка или None, без пустых значений."""
    text = str(value).strip() if value is not None else ""
    return text or None
