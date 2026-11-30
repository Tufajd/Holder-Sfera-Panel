"""@SpamBot: разбор ответов и запись результата в аккаунт."""

from __future__ import annotations

import asyncio

import pytest

from core import accounts as repo
from core.errors import FloodWait, SessionInvalidError
from core.spambot import FREE, LIMITED, UNKNOWN, SpamBotHandler, parse_spambot_reply
from core.worker import Job


def run(coro):
    """Выполнить корутину без pytest-asyncio."""
    return asyncio.run(coro)


FREE_EN = (
    "Good news, no limits are currently applied to your account. "
    "You're free as a bird!"
)
LIMITED_EN = (
    "I'm sorry to inform you that your account is limited. "
    "Reason: too many messages. This limitation will be lifted on 12 Jan 2027."
)
FREE_RU = "Хорошие новости: на ваш аккаунт не наложено никаких ограничений."
FREE_RU_BOT = "Ваш аккаунт свободен от каких-либо ограничений"
LIMITED_RU = (
    "К сожалению, на ваш аккаунт наложены ограничения. "
    "Причина: рассылка. Ограничения будут сняты 12 января 2027."
)


@pytest.mark.parametrize(
    ("text", "state"),
    [
        (FREE_EN, FREE),
        (FREE_RU, FREE),
        (FREE_RU_BOT, FREE),
        (LIMITED_EN, LIMITED),
        (LIMITED_RU, LIMITED),
        ("", UNKNOWN),
        ("Совсем непонятный ответ", UNKNOWN),
    ],
)
def test_parse_states(text, state):
    assert parse_spambot_reply(text).state == state


def test_free_reply_has_no_deadline():
    status = parse_spambot_reply(FREE_EN)
    assert status.until is None
    assert "no limits" in (status.details or "").lower()


def test_limited_reply_keeps_deadline():
    status = parse_spambot_reply(LIMITED_EN)
    assert status.until is not None
    assert "2027" in status.until


class BotPort:
    """Транспорт, который отдаёт заранее заготовленный ответ."""

    def __init__(self, reply: str = FREE_EN, failure: str | None = None) -> None:
        self.reply = reply
        self.failure = failure
        self.closed = False

    async def connect(self) -> None:
        return None

    async def spambot_message(self, timeout: float = 25.0) -> str:
        if self.failure == "flood":
            raise FloodWait(300)
        if self.failure == "revoked":
            raise SessionInvalidError("сессия отозвана")
        return self.reply

    async def close(self) -> None:
        self.closed = True


def make_job(account_id: int) -> Job:
    return Job(id=1, kind="spambot_check", account_id=account_id, payload={}, attempts=1)


def build_handler(db, vault, port):
    return SpamBotHandler(db, vault, lambda session, account_id=None: port)


def test_handler_stores_free_status(db, vault, ready_account):
    port = BotPort()
    handler = build_handler(db, vault, port)

    result = run(handler(make_job(ready_account)))

    assert result["state"] == FREE
    row = repo.get_account(db.conn, ready_account)
    assert row["spam_state"] == FREE
    assert row["spam_checked_at"] is not None
    assert port.closed is True


def test_handler_stores_limited_status(db, vault, ready_account):
    handler = build_handler(db, vault, BotPort(LIMITED_EN))

    result = run(handler(make_job(ready_account)))

    assert result["state"] == LIMITED
    assert result["until"]
    row = repo.get_account(db.conn, ready_account)
    assert row["spam_state"] == LIMITED
    assert "limited" in row["spam_details"].lower()


def test_flood_wait_pauses_account(db, vault, ready_account):
    handler = build_handler(db, vault, BotPort(failure="flood"))

    with pytest.raises(FloodWait):
        run(handler(make_job(ready_account)))

    row = repo.get_account(db.conn, ready_account)
    assert row["auth_state"] == repo.READY
    assert row["retry_after"] == 300
    assert row["sync_retry_at"] is not None


def test_revoked_session_marks_error(db, vault, ready_account):
    handler = build_handler(db, vault, BotPort(failure="revoked"))

    with pytest.raises(SessionInvalidError):
        run(handler(make_job(ready_account)))

    row = repo.get_account(db.conn, ready_account)
    assert row["auth_state"] == repo.ERROR


def test_unready_account_is_rejected(db, vault):
    account_id = repo.create_account(db, "+79990000077")
    handler = build_handler(db, vault, BotPort())

    with pytest.raises(Exception, match="не готов"):
        run(handler(make_job(account_id)))
