"""Фоновая синхронизация: пауза, отозванная сессия, одна задача на аккаунт."""

from __future__ import annotations

import asyncio
import random

import pytest

from core import accounts as repo
from core import jobs
from core.auth_fsm import Profile
from core.errors import ConflictError, FloodWait, SessionInvalidError
from core.sync import SyncJobHandler, SyncService
from core.spambot import SpamBotHandler
from core.worker import Worker


def run(coro):
    """Выполнить корутину без pytest-asyncio."""
    return asyncio.run(coro)

PHONE = "+79991234567"


class FakePort:
    """Транспорт, который ничего не знает про сеть."""

    def __init__(self, session: str = "", *, failure: str | None = None) -> None:
        self.session = session
        self.failure = failure
        self.closed = False

    async def connect(self) -> None:
        if self.failure == "connect":
            raise ConnectionError("нет маршрута")

    async def get_me(self) -> Profile:
        if self.failure == "flood":
            raise FloodWait(120)
        if self.failure == "revoked":
            raise SessionInvalidError("сессия отозвана")
        return Profile(id=42, username="tester", first_name="Test", last_name="User")

    async def spambot_message(self, timeout: float = 25.0) -> str:
        if self.failure == "flood":
            raise FloodWait(120)
        if self.failure == "revoked":
            raise SessionInvalidError("сессия отозвана")
        return "Good news, no limits are currently applied to your account."

    async def close(self) -> None:
        self.closed = True


def build_service(
    db, vault, port: FakePort, *, interval: int = 600, jitter: int = 0, with_spam: bool = False
) -> SyncService:
    factory = lambda session, account_id=None: port  # noqa: E731 — фабрика на один тест
    handlers = {"sync": SyncJobHandler(db, vault, factory)}
    if with_spam:
        handlers["spambot_check"] = SpamBotHandler(db, vault, factory)
    worker = Worker(db, handlers)
    return SyncService(
        db, worker,
        interval=interval, jitter=jitter, rng=random.Random(1),
    )


def job_status(db, account_id: int) -> str:
    row = db.conn.execute(
        "SELECT status FROM jobs WHERE account_id = ? ORDER BY id DESC LIMIT 1",
        (account_id,),
    ).fetchone()
    return str(row["status"])


def test_next_run_at_is_visible_while_waiting(db, vault):
    service = build_service(db, vault, FakePort(), interval=600)

    async def scenario() -> None:
        task = asyncio.create_task(service._wait(5))  # noqa: SLF001
        await asyncio.sleep(0.01)
        assert service.next_run_at is not None
        service.request_stop()
        assert await task is True
        assert service.next_run_at is None

    run(scenario())


def test_cycle_updates_profile(db, vault, ready_account):
    port = FakePort()
    service = build_service(db, vault, port)

    outcome = run(service.run_cycle())

    assert outcome.status == "succeeded"
    assert (outcome.ok, outcome.failed, outcome.enqueued) == (1, 0, 1)
    row = repo.get_account(db.conn, ready_account)
    assert row["username"] == "tester"
    assert row["synced_at"] is not None
    assert row["last_error"] is None
    assert job_status(db, ready_account) == "succeeded"
    assert port.closed is True

    run_row = db.conn.execute("SELECT * FROM sync_runs ORDER BY id DESC").fetchone()
    assert run_row["status"] == "succeeded"
    assert run_row["accounts_ok"] == 1
    assert run_row["finished_at"] is not None


def test_cycle_skips_accounts_that_are_not_ready(db, vault):
    repo.create_account(db, PHONE)
    service = build_service(db, vault, FakePort())

    outcome = run(service.run_cycle())

    assert (outcome.ok, outcome.enqueued) == (0, 0)


def test_pause_blocks_next_cycle(db, vault, ready_account):
    repo.note_flood_pause(db, ready_account, 300)
    service = build_service(db, vault, FakePort())

    outcome = run(service.run_cycle())

    assert outcome.enqueued == 0
    row = repo.get_account(db.conn, ready_account)
    assert row["retry_after"] == 300
    assert row["sync_retry_at"] is not None


def test_flood_wait_pauses_account(db, vault, ready_account):
    service = build_service(db, vault, FakePort(failure="flood"))

    outcome = run(service.run_cycle())

    assert outcome.status == "failed"
    row = repo.get_account(db.conn, ready_account)
    assert row["auth_state"] == repo.READY
    assert row["retry_after"] == 120
    assert row["sync_retry_at"] is not None
    assert "FLOOD_WAIT" in (row["last_error"] or "")


def test_revoked_session_requires_reauth(db, vault, ready_account):
    service = build_service(db, vault, FakePort(failure="revoked"))

    outcome = run(service.run_cycle())

    assert outcome.status == "failed"
    row = repo.get_account(db.conn, ready_account)
    assert row["auth_state"] == repo.ERROR
    assert "сессия" in (row["last_error"] or "").lower()
    # Профиль больше не отдаётся: в карточке остаётся заглушка.
    assert repo.is_fallback_avatar(row["avatar_path"])


def test_network_error_keeps_ready(db, vault, ready_account):
    service = build_service(db, vault, FakePort(failure="connect"))

    outcome = run(service.run_cycle())

    assert outcome.failed == 1
    row = repo.get_account(db.conn, ready_account)
    assert row["auth_state"] == repo.READY
    assert job_status(db, ready_account) == "failed"


def test_run_account_rejects_busy_account(db, vault, ready_account):
    jobs.enqueue(db, "spambot_check", account_id=ready_account)
    service = build_service(db, vault, FakePort())

    with pytest.raises(ConflictError, match="активная задача"):
        run(service.run_account(ready_account))


def test_run_account_syncs_one(db, vault, ready_account):
    service = build_service(db, vault, FakePort())

    outcome = run(service.run_account(ready_account))

    assert (outcome.ok, outcome.failed) == (1, 0)


def test_second_cycle_is_allowed(db, vault, ready_account):
    async def scenario() -> tuple[int, int]:
        service = build_service(db, vault, FakePort())
        first = await service.run_cycle()
        second = await service.run_cycle()
        return first.ok, second.ok

    assert run(scenario()) == (1, 1)


def test_next_delay_stays_in_jitter_window(db, vault):
    service = build_service(db, vault, FakePort(), interval=600, jitter=60)

    delays = [service.next_delay() for _ in range(50)]

    assert all(540 <= delay <= 660 for delay in delays)


def test_first_cycle_does_not_wait_full_interval(db, vault):
    service = build_service(db, vault, FakePort(), interval=1800, jitter=300)

    assert service.first_delay() == 30.0


def test_schedule_provider_updates_interval_without_restart(db, vault):
    values = [(600.0, 0.0)]
    service = SyncService(
        db, Worker(db, {"sync": SyncJobHandler(db, vault, lambda *_: FakePort())}),
        interval=600, schedule=lambda: values[0], rng=random.Random(1),
    )

    assert service.next_delay() == 600.0
    values[0] = (60.0, 0.0)
    assert service.next_delay() == 60.0

    service.schedule_changed()
    assert service._schedule_changed is True  # noqa: SLF001


def test_quiet_hours_skip_background_cycle(db, vault, ready_account, monkeypatch):
    quiet = {"on": True}
    handler = SyncJobHandler(db, vault, lambda *_: FakePort())
    service = SyncService(
        db, Worker(db, {"sync": handler}), interval=1, jitter=0,
        quiet=lambda: quiet["on"], rng=random.Random(1),
    )
    service.first_delay = lambda: 0.01  # noqa: SLF001
    monkeypatch.setattr("core.sync.QUIET_POLL_SECONDS", 0.02)

    async def scenario() -> None:
        task = asyncio.create_task(service.run())
        await asyncio.sleep(0.12)
        assert db.conn.execute("SELECT COUNT(*) FROM sync_runs").fetchone()[0] == 0
        quiet["on"] = False
        await asyncio.sleep(1.2)
        assert db.conn.execute("SELECT COUNT(*) FROM sync_runs").fetchone()[0] > 0
        service.request_stop()
        await task

    run(scenario())


def test_background_cycle_never_checks_spambot(db, vault, ready_account):
    service = build_service(db, vault, FakePort(), with_spam=True)

    first = run(service.run_cycle())
    second = run(service.run_cycle())

    assert (first.ok, second.ok) == (1, 1)
    kinds = {row[0] for row in db.conn.execute("SELECT kind FROM jobs")}
    assert kinds == {"sync"}
    row = repo.get_account(db.conn, ready_account)
    assert row["spam_state"] is None
    assert row["spam_checked_at"] is None


def test_spambot_check_still_works_manually(db, vault, ready_account):
    service = build_service(db, vault, FakePort(), with_spam=True)

    outcome = run(service.run_spam_check(ready_account))

    assert outcome.ok == 1
    row = repo.get_account(db.conn, ready_account)
    assert row["spam_state"] == "free"
    assert row["spam_checked_at"] is not None


def test_paused_account_gets_no_job(db, vault, ready_account):
    repo.note_flood_pause(db, ready_account, 600)
    service = build_service(db, vault, FakePort())

    outcome = run(service.run_cycle())

    assert outcome.enqueued == 0
    assert db.conn.execute("SELECT COUNT(*) FROM jobs").fetchone()[0] == 0


class PhonePort(FakePort):
    phone = "79991112233"

    async def get_me(self) -> Profile:
        base = await super().get_me()
        return Profile(
            id=base.id, username="renamed", first_name=base.first_name,
            last_name=base.last_name, phone=self.phone,
        )


def test_sync_updates_phone_username_and_id(db, vault, ready_account):
    service = build_service(db, vault, PhonePort())

    run(service.run_account(ready_account))

    row = repo.get_account(db.conn, ready_account)
    assert row["phone"] == "+79991112233"
    assert row["username"] == "renamed"
    assert row["tg_user_id"] == 42


def test_sync_skips_phone_already_used_by_another_account(db, vault, ready_account):
    other = repo.create_account(db, "+79991112233")
    service = build_service(db, vault, PhonePort())

    run(service.run_account(ready_account))

    assert repo.get_account(db.conn, ready_account)["phone"] != "+79991112233"
    assert repo.get_account(db.conn, other)["phone"] == "+79991112233"
    assert repo.get_account(db.conn, ready_account)["username"] == "renamed"


def test_busy_cycle_is_rejected_while_running(db, vault, ready_account):
    service = build_service(db, vault, FakePort())
    service._lock = _LockedLock()  # имитируем идущий проход

    with pytest.raises(ConflictError, match="уже идёт"):
        run(service.run_cycle())


class _LockedLock:
    """Замок, который всегда считает себя занятым."""

    def locked(self) -> bool:
        return True
