"""Отправка сообщения: обработчик, сервис, неизвестный исход и чистка файла."""

from __future__ import annotations

import asyncio
import tempfile
import uuid
from pathlib import Path

import pytest

from core import accounts as account_repo
from core import jobs
from core.errors import (
    ConflictError,
    FloodWait,
    SendError,
    SessionInvalidError,
    UnknownOutcome,
)
from core.send import SendHandler, SendService, remove_upload
from core.worker import Job, Worker


def run(coro):
    """Выполнить корутину без pytest-asyncio."""
    return asyncio.run(coro)


class SendingPort:
    """Транспорт, который запоминает отправленное."""

    def __init__(self, message_id: int = 77, failure: str | None = None) -> None:
        self.message_id = message_id
        self.failure = failure
        self.sent: list[tuple[str, str, str | None]] = []
        self.modes: list[str | None] = []
        self.closed = False

    async def connect(self) -> None:
        return None

    async def send_message(
        self, target: str, text: str, *, file_path=None, parse_mode=None
    ) -> int:
        if self.failure == "flood":
            raise FloodWait(30)
        if self.failure == "revoked":
            raise SessionInvalidError("сессия отозвана")
        if self.failure == "unknown":
            raise UnknownOutcome("связь оборвалась")
        if self.failure == "forbidden":
            raise SendError("в этот чат нельзя писать")
        self.sent.append((target, text, file_path))
        self.modes.append(parse_mode)
        return self.message_id

    async def close(self) -> None:
        self.closed = True


def build_handler(db, vault, port: SendingPort) -> SendHandler:
    return SendHandler(db, vault, lambda session, account_id=None: port)


def make_job(account_id: int, **payload) -> Job:
    data = {"target": "@durov", "text": "привет"}
    data.update(payload)
    return Job(id=1, kind="send_text", account_id=account_id, payload=data, attempts=1)


def temp_upload(name: str = "note.txt", body: bytes = b"hello") -> Path:
    """Файл во временном каталоге того же вида, что делает панель."""
    folder = Path(tempfile.gettempdir()) / f"holder-{uuid.uuid4().hex}"
    folder.mkdir()
    path = folder / name
    path.write_bytes(body)
    return path


def test_handler_sends_text(db, vault, ready_account):
    port = SendingPort()
    handler = build_handler(db, vault, port)

    result = run(handler(make_job(ready_account)))

    assert result == {
        "chat": "@durov",
        "message_id": 77,
        "file": False,
        "file_kind": None,
        "format": "plain",
    }
    assert port.sent == [("@durov", "привет", None)]
    assert port.closed is True


def test_handler_sends_file_and_removes_it(db, vault, ready_account):
    path = temp_upload()
    port = SendingPort()
    handler = build_handler(db, vault, port)

    result = run(handler(make_job(
        ready_account, text="", file_path=str(path), file_name="note.txt"
    )))

    assert result["file"] is True
    assert port.sent == [("@durov", "", str(path))]
    assert not path.exists()
    assert not path.parent.exists()


def test_handler_removes_file_after_failure(db, vault, ready_account):
    path = temp_upload()
    handler = build_handler(db, vault, SendingPort(failure="forbidden"))

    with pytest.raises(SendError):
        run(handler(make_job(
            ready_account, text="", file_path=str(path), file_name="note.txt"
        )))

    assert not path.exists()


def test_flood_wait_pauses_account(db, vault, ready_account):
    handler = build_handler(db, vault, SendingPort(failure="flood"))

    with pytest.raises(FloodWait):
        run(handler(make_job(ready_account)))

    row = account_repo.get_account(db.conn, ready_account)
    assert row["auth_state"] == account_repo.READY
    assert row["retry_after"] == 30


def test_revoked_session_marks_error(db, vault, ready_account):
    handler = build_handler(db, vault, SendingPort(failure="revoked"))

    with pytest.raises(SessionInvalidError):
        run(handler(make_job(ready_account)))

    row = account_repo.get_account(db.conn, ready_account)
    assert row["auth_state"] == account_repo.ERROR


def test_unknown_outcome_is_not_hidden(db, vault, ready_account):
    handler = build_handler(db, vault, SendingPort(failure="unknown"))

    with pytest.raises(UnknownOutcome):
        run(handler(make_job(ready_account)))


def test_handler_rejects_bad_target(db, vault, ready_account):
    handler = build_handler(db, vault, SendingPort())

    with pytest.raises(SendError):
        run(handler(make_job(ready_account, target="t.me/joinchat/AAAA")))


def test_handler_requires_ready_account(db, vault):
    account_id = account_repo.create_account(db, "+79990000201")
    handler = build_handler(db, vault, SendingPort())

    with pytest.raises(ConflictError, match="не готов"):
        run(handler(make_job(account_id)))


def build_service(db, vault, port: SendingPort) -> SendService:
    handler = build_handler(db, vault, port)
    worker = Worker(db, {"send_text": handler, "send_media": handler})
    return SendService(db, worker)


def test_service_sends_and_records_job(db, vault, ready_account):
    port = SendingPort()
    service = build_service(db, vault, port)

    outcome = run(service.send(ready_account, "@durov", "привет"))

    assert outcome.ok is True
    assert outcome.unknown is False
    job = jobs.get_job(db.conn, outcome.job_id)
    assert job["status"] == jobs.SUCCEEDED
    assert job["kind"] == "send_text"
    assert port.sent == [("@durov", "привет", None)]


def test_service_marks_unknown_outcome(db, vault, ready_account):
    service = build_service(db, vault, SendingPort(failure="unknown"))

    outcome = run(service.send(ready_account, "@durov", "привет"))

    assert outcome.unknown is True
    assert jobs.get_job(db.conn, outcome.job_id)["status"] == jobs.UNKNOWN


def test_service_requires_text_or_file(db, vault, ready_account):
    service = build_service(db, vault, SendingPort())

    with pytest.raises(SendError, match="текст или файл"):
        run(service.send(ready_account, "@durov", "   "))


def test_service_rejects_long_text(db, vault, ready_account):
    service = build_service(db, vault, SendingPort())

    with pytest.raises(SendError, match="длиннее"):
        run(service.send(ready_account, "@durov", "я" * 4097))


def test_service_rejects_bad_target(db, vault, ready_account):
    service = build_service(db, vault, SendingPort())

    with pytest.raises(SendError):
        run(service.send(ready_account, "@x", "привет"))


def test_service_rejects_busy_account(db, vault, ready_account):
    jobs.enqueue(db, "sync", account_id=ready_account)
    service = build_service(db, vault, SendingPort())

    with pytest.raises(ConflictError):
        run(service.send(ready_account, "@durov", "привет"))


def test_service_sends_by_numeric_id(db, vault, ready_account):
    port = SendingPort()
    service = build_service(db, vault, port)

    outcome = run(service.send(ready_account, "123456789", "привет"))

    assert outcome.ok is True
    assert port.sent == [(123456789, "привет", None)]


def test_service_passes_html_mode(db, vault, ready_account):
    port = SendingPort()
    service = build_service(db, vault, port)

    run(service.send(ready_account, "@durov", "<b>привет</b>", parse_mode="html"))

    assert port.modes == ["html"]


def test_service_rejects_unknown_mode(db, vault, ready_account):
    service = build_service(db, vault, SendingPort())

    with pytest.raises(SendError, match="формат"):
        run(service.send(ready_account, "@durov", "привет", parse_mode="xml"))


def test_handler_describes_file_type(db, vault, ready_account):
    path = temp_upload("photo.JPG")
    port = SendingPort()
    handler = build_handler(db, vault, port)

    result = run(handler(make_job(
        ready_account, text="", file_path=str(path), file_name="photo.JPG"
    )))

    assert result["file_kind"] == "Фото: .jpg"
    assert port.sent[0][0] == "@durov"


def test_handler_logs_type_without_caption(db, vault, ready_account):
    path = temp_upload("report.pdf")
    handler = build_handler(db, vault, SendingPort())

    run(handler(make_job(
        ready_account, text="секретная подпись", file_path=str(path),
        file_name="report.pdf",
    )))

    row = db.conn.execute(
        "SELECT meta FROM logs WHERE event = 'message_sent'"
    ).fetchone()
    assert row is not None
    assert "report.pdf" not in (row["meta"] or "")
    assert "секретная подпись" not in (row["meta"] or "")
    assert "Документ: .pdf" in (row["meta"] or "")


def test_remove_upload_keeps_foreign_directory():
    folder = Path(tempfile.gettempdir()) / f"ordinary-{uuid.uuid4().hex}"
    folder.mkdir()
    path = folder / "file.txt"
    path.write_text("x")

    remove_upload(path)

    assert not path.exists()
    assert folder.exists()
    folder.rmdir()
