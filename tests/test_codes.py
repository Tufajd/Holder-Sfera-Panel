"""Коды из служебного чата: разбор, обработчик, сервис и пределы."""

from __future__ import annotations

import asyncio

import pytest

from core import accounts as account_repo
from core import jobs
from core.auth_fsm import ServiceMessage
from core.codes import CodeHandler, CodeService, parse_code
from core.errors import ConflictError, FloodWait, SessionInvalidError
from core.worker import Job, Worker


def run(coro):
    """Выполнить корутину без pytest-asyncio."""
    return asyncio.run(coro)


class ServicePort:
    """Транспорт, отдающий заранее заданные сообщения чата 777000."""

    def __init__(
        self,
        messages: list[ServiceMessage] | None = None,
        failure: str | None = None,
    ) -> None:
        self.messages = messages or []
        self.failure = failure
        self.closed = False

    async def connect(self) -> None:
        return None

    async def service_messages(self, limit: int = 5) -> list[ServiceMessage]:
        if self.failure == "flood":
            raise FloodWait(45)
        if self.failure == "revoked":
            raise SessionInvalidError("сессия отозвана")
        return self.messages[:limit]

    async def close(self) -> None:
        self.closed = True


def code_message(code: str = "52989", sent_at: str = "2026-10-16T15:42:03Z") -> ServiceMessage:
    return ServiceMessage(
        text=f"Your login code: {code}. Do not share this code with anyone.",
        sent_at=sent_at,
    )


def make_job(account_id: int) -> Job:
    return Job(id=1, kind="codes_fetch", account_id=account_id, payload={}, attempts=1)


def build_handler(db, vault, port: ServicePort) -> CodeHandler:
    return CodeHandler(db, vault, lambda session, account_id=None: port)


# --- разбор текста --------------------------------------------------


def test_parse_finds_code_in_newest_message():
    messages = [
        ServiceMessage("Your login code: 52989.", "2026-10-16T15:42:03Z"),
        ServiceMessage("Your login code: 11111.", "2026-10-16T15:40:00Z"),
    ]

    found = parse_code(messages)

    assert found is not None
    assert found.code == "52989"
    assert found.sent_at == "2026-10-16T15:42:03Z"


def test_parse_skips_messages_without_code():
    messages = [
        ServiceMessage("New login from a new device.", "2026-10-16T15:43:00Z"),
        ServiceMessage("Код для входа: 48213. Никому не сообщайте.", "2026-10-16T15:42:00Z"),
    ]

    found = parse_code(messages)

    assert found is not None
    assert found.code == "48213"


def test_parse_ignores_six_digit_numbers():
    messages = [ServiceMessage("Код: 123456", "2026-10-16T15:42:00Z")]

    assert parse_code(messages) is None


def test_parse_returns_none_for_empty_history():
    assert parse_code([]) is None


# --- обработчик -----------------------------------------------------


def test_handler_returns_code(db, vault, ready_account):
    port = ServicePort([code_message()])
    handler = build_handler(db, vault, port)

    result = run(handler(make_job(ready_account)))

    assert result == {
        "found": True,
        "code": "52989",
        "sent_at": "2026-10-16T15:42:03Z",
    }
    assert port.closed is True


def test_handler_reports_missing_code(db, vault, ready_account):
    handler = build_handler(db, vault, ServicePort([ServiceMessage("Hello", "2026-10-16T15:42:00Z")]))

    result = run(handler(make_job(ready_account)))

    assert result == {"found": False, "code": None, "sent_at": None}


def test_handler_logs_without_the_code(db, vault, ready_account):
    handler = build_handler(db, vault, ServicePort([code_message()]))

    run(handler(make_job(ready_account)))

    row = db.conn.execute(
        "SELECT meta FROM logs WHERE event = 'code_checked'"
    ).fetchone()
    assert row is not None
    assert row["meta"] is not None
    assert "52989" not in row["meta"]


def test_flood_wait_pauses_account(db, vault, ready_account):
    handler = build_handler(db, vault, ServicePort(failure="flood"))

    with pytest.raises(FloodWait):
        run(handler(make_job(ready_account)))

    row = account_repo.get_account(db.conn, ready_account)
    assert row["auth_state"] == account_repo.READY
    assert row["retry_after"] == 45


def test_revoked_session_marks_error(db, vault, ready_account):
    handler = build_handler(db, vault, ServicePort(failure="revoked"))

    with pytest.raises(SessionInvalidError):
        run(handler(make_job(ready_account)))

    assert account_repo.get_account(db.conn, ready_account)["auth_state"] == account_repo.ERROR


def test_not_ready_account_is_rejected(db, vault):
    account_id = account_repo.create_account(db, "+79990000001")
    handler = build_handler(db, vault, ServicePort([code_message()]))

    with pytest.raises(ConflictError):
        run(handler(make_job(account_id)))


# --- сервис ---------------------------------------------------------


def test_service_fetches_and_returns_result(db, vault, ready_account):
    handler = CodeHandler(db, vault, lambda session, account_id=None: ServicePort([code_message()]))
    service = CodeService(db, Worker(db, {"codes_fetch": handler}))

    outcome = run(service.fetch(ready_account))

    assert outcome.found is True
    assert outcome.code == "52989"
    assert outcome.sent_at == "2026-10-16T15:42:03Z"
    row = jobs.get_job(db.conn, outcome.job_id)
    assert row["status"] == jobs.SUCCEEDED


def test_service_reports_no_code(db, vault, ready_account):
    handler = CodeHandler(db, vault, lambda session, account_id=None: ServicePort([]))
    service = CodeService(db, Worker(db, {"codes_fetch": handler}))

    outcome = run(service.fetch(ready_account))

    assert outcome.status == jobs.SUCCEEDED
    assert outcome.found is False
    assert outcome.failed is False
