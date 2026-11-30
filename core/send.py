"""Отправка текста и файла с одного аккаунта.

Отправка — единственная операция, у которой исход может быть неизвестен:
соединение могло оборваться уже после того, как Telegram принял сообщение.
`TelethonPort` переводит такие обрывы в `UnknownOutcome`, задача получает
статус `unknown` и не повторяется автоматически.

Файл живёт во временном каталоге до конца задачи и удаляется в `finally`,
чтобы не занимать память телефона.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from core import accounts as repo
from core import jobs
from core.account_job import AccountJob
from core.auth_fsm import TelegramPort
from core.db import Database
from core.errors import SendError
from core.events import log_event
from core.files import describe_file
from core.targets import Target, parse_target
from core.worker import Job, Worker

MAX_TEXT = 4096
PARSE_MODES = {"", "html", "md"}
_UPLOAD_DIR_RE = re.compile(r"^holder-[0-9a-f]{32}$")


@dataclass(frozen=True)
class SendOutcome:
    """Итог одной отправки."""

    job_id: int
    status: str

    @property
    def ok(self) -> bool:
        """Сообщение отправлено."""
        return self.status == jobs.SUCCEEDED

    @property
    def unknown(self) -> bool:
        """Неизвестно, доехало ли сообщение."""
        return self.status == jobs.UNKNOWN


def remove_upload(path: str | Path | None) -> None:
    """Удалить временный файл и его каталог, если он наш.

    Args:
        path: Путь из payload задачи. None и отсутствующий файл допустимы.
    """
    if not path:
        return
    file_path = Path(path)
    try:
        file_path.unlink(missing_ok=True)
    except OSError:
        return
    parent = file_path.parent
    if not _UPLOAD_DIR_RE.match(parent.name):
        return
    try:
        parent.rmdir()
    except OSError:
        pass


class SendHandler(AccountJob):
    """Обработчик задач `send_text` и `send_media`."""

    async def __call__(self, job: Job) -> dict[str, Any]:
        """Отправить сообщение и вернуть id сообщения.

        Args:
            job: Задача с payload `target`, `text`, при файле — `file_path`.

        Returns:
            `{"chat": ..., "message_id": ..., "file": bool}`.

        Raises:
            SendError: Получатель или текст не подходят.
            FloodWait: Telegram просит подождать.
            UnknownOutcome: Связь оборвалась во время отправки.
            SessionInvalidError: Сессия отозвана.
        """
        target = parse_target(str(job.payload.get("target") or ""))
        text = str(job.payload.get("text") or "")
        file_path = _optional_text(job.payload.get("file_path"))
        file_name = _optional_text(job.payload.get("file_name"))
        parse_mode = _parse_mode(job.payload.get("format"))
        file_kind = describe_file(file_name or _file_name(file_path)) if file_path else None
        try:
            message_id = await self._with_port(
                job.account_id,
                lambda port, account_id: self._deliver(
                    port, account_id, target, text, file_path, parse_mode, file_kind
                ),
            )
        finally:
            remove_upload(file_path)
        return {
            "chat": target.value,
            "message_id": message_id,
            "file": file_path is not None,
            "file_kind": file_kind,
            "format": parse_mode or "plain",
        }

    async def _deliver(
        self,
        port: TelegramPort,
        account_id: int,
        target: Target,
        text: str,
        file_path: str | None,
        parse_mode: str | None,
        file_kind: str | None,
    ) -> int:
        """Отправить через транспорт и записать событие без текста сообщения."""
        message_id = await port.send_message(
            target.entity, text, file_path=file_path, parse_mode=parse_mode
        )
        log_event(
            self._db.conn, "info", "message_sent",
            account_id=account_id, chat=target.value,
            message_id=message_id, file=file_path is not None,
            file_kind=file_kind, parse_mode=parse_mode,
        )
        return message_id


class SendService:
    """Ручная отправка: проверить вход, поставить задачу и сразу выполнить."""

    def __init__(self, db: Database, worker: Worker) -> None:
        self._db = db
        self._worker = worker

    async def send(
        self,
        account_id: int,
        target: str,
        text: str,
        *,
        file_path: str | None = None,
        file_name: str | None = None,
        parse_mode: str = "",
    ) -> SendOutcome:
        """Отправить сообщение с одного аккаунта.

        Args:
            account_id: Готовый аккаунт (READY, без паузы).
            target: Получатель в любом поддерживаемом виде.
            text: Текст или подпись к файлу; может быть пустым при файле.
            file_path: Путь к временному файлу или None.
            file_name: Имя файла для журнала и карточки задачи.
            parse_mode: `html`, `md` или пусто — без форматирования.

        Returns:
            id задачи и её итоговый статус.

        Raises:
            SendError: Нет текста и файла, текст слишком длинный,
                неизвестный формат.
            ConflictError: Аккаунт не готов или занят другой задачей.
        """
        parsed = parse_target(target)
        body = (text or "").strip()
        mode = _parse_mode(parse_mode) or ""
        if not body and not file_path:
            raise SendError("нужен текст или файл")
        if len(body) > MAX_TEXT:
            raise SendError(f"текст длиннее {MAX_TEXT} символов")

        repo.require_ready(self._db, account_id)
        kind = "send_media" if file_path else "send_text"
        payload = _payload(parsed, body, file_path, file_name, mode)
        job_id = jobs.enqueue(self._db, kind, account_id=account_id, payload=payload)
        log_event(
            self._db.conn, "info", "send_enqueued",
            account_id=account_id, job=job_id, chat=parsed.value,
        )
        status = await self._worker.run_job(job_id)
        return SendOutcome(job_id=job_id, status=status)


def _payload(
    target: Target,
    text: str,
    file_path: str | None,
    file_name: str | None,
    parse_mode: str,
) -> dict[str, Any]:
    """Собрать payload задачи, не записывая текст в журнал."""
    payload: dict[str, Any] = {
        "target": target.value,
        "text": text,
        "format": parse_mode,
    }
    if file_path:
        payload["file_path"] = str(file_path)
        payload["file_name"] = file_name or Path(file_path).name
    return payload


def _parse_mode(value: Any) -> str | None:
    """Проверить режим разметки и привести к виду Telethon.

    Raises:
        SendError: Неизвестный режим.
    """
    mode = str(value or "").strip().lower()
    if mode == "markdown":
        mode = "md"
    if mode not in PARSE_MODES:
        raise SendError("формат: html, md или без формата")
    return mode or None


def _file_name(file_path: str | None) -> str | None:
    """Имя файла из пути, если оно не пришло в payload."""
    return Path(file_path).name if file_path else None


def _optional_text(value: Any) -> str | None:
    """Строка или None, без пустых значений."""
    text = str(value).strip() if value is not None else ""
    return text or None
