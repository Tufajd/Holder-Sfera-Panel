"""Остановка синхронизации: таймер замирает с остатком, проход прерывается, продолжение или сброс."""

from __future__ import annotations

import asyncio

from fastapi.testclient import TestClient

from core.auth_fsm import AuthService
from tests.test_sync import FakePort, build_service, run
from tests.test_web import FakePort as WebPort
from tests.test_web import login, make_settings
from web.app import create_app


def test_timer_freezes_with_remainder_and_continues(db, vault):
    service = build_service(db, vault, FakePort(), interval=600)

    async def scenario() -> None:
        task = asyncio.create_task(service._wait(5))  # noqa: SLF001
        await asyncio.sleep(0.2)
        service.pause()
        left = service.paused_left
        assert left is not None and 4.0 < left < 5.0
        assert service.next_run_at is None
        await asyncio.sleep(0.4)  # на паузе отсчёт не идёт
        assert abs(service.paused_left - left) < 0.001
        service.resume()
        await asyncio.sleep(0.05)
        assert service.paused is False and service.next_run_at is not None
        remaining = (service.next_run_at - __import__("datetime").datetime.now(
            __import__("datetime").timezone.utc)).total_seconds()
        assert 4.0 < remaining < 5.0  # продолжили с того же места, а не с 5 с
        service.request_stop()
        assert await task is True

    run(scenario())


def test_reset_starts_full_delay(db, vault):
    service = build_service(db, vault, FakePort(), interval=600, jitter=0)

    async def scenario() -> None:
        task = asyncio.create_task(service._wait(5))  # noqa: SLF001
        await asyncio.sleep(0.05)
        service.pause()
        service.resume(reset=True)
        await asyncio.sleep(0.05)
        remaining = (service.next_run_at - __import__("datetime").datetime.now(
            __import__("datetime").timezone.utc)).total_seconds()
        assert remaining > 500  # полный интервал, а не остаток
        service.request_stop()
        await task

    run(scenario())


def _two_accounts(db, vault):
    from core import accounts as repo
    ids = []
    for n, phone in enumerate(("+79991234567", "+79990000002"), start=1):
        account_id = repo.create_account(db, phone)
        repo.mark_ready(
            db, account_id, vault, session="s", dc_id=2,
            profile={"id": 100 + n, "username": f"u{n}", "first_name": "A", "last_name": "B"},
        )
        ids.append(account_id)
    return ids


def _pausing_service(db, vault):
    """Сервис, у которого «стоп» нажимают во время первого аккаунта."""
    port = FakePort()
    service = build_service(db, vault, port)
    original = port.get_me

    async def get_me():
        service.pause()
        return await original()

    port.get_me = get_me
    return service


def test_pause_during_pass_finishes_current_and_cancels_rest(db, vault):
    _two_accounts(db, vault)
    service = _pausing_service(db, vault)

    outcome = run(service.run_cycle("manual"))

    assert outcome.ok == 1  # текущий аккаунт доделан
    statuses = [r["status"] for r in db.conn.execute("SELECT status FROM jobs ORDER BY id")]
    assert sorted(statuses) == ["cancelled", "succeeded"]  # второй снят с очереди
    assert service.paused is True and service.interrupted is True
    assert service.paused_left == 0.0


def test_interrupted_pass_resumes_immediately_and_reset_waits(db, vault):
    _two_accounts(db, vault)
    service = _pausing_service(db, vault)
    run(service.run_cycle("manual"))

    service.resume()
    assert service._resume_delay == 0.0  # noqa: SLF001 — «продолжить» докручивает сразу
    assert service.paused is False

    service.pause()
    service.resume(reset=True)
    assert service._resume_delay > 1  # noqa: SLF001 — «сбросить» ждёт полный интервал
    assert service.interrupted is False


def test_autostart_off_waits_full_interval(db, vault, ready_account):
    port = FakePort()
    service = build_service(db, vault, port, interval=600)
    service._autostart = lambda: False  # noqa: SLF001

    async def scenario() -> None:
        task = asyncio.create_task(service.run())
        await asyncio.sleep(0.1)
        remaining = (service.next_run_at - __import__("datetime").datetime.now(
            __import__("datetime").timezone.utc)).total_seconds()
        assert remaining > 500  # не 30 с первого прохода
        service.request_stop()
        await task

    run(scenario())
    assert db.conn.execute("SELECT COUNT(*) FROM sync_runs").fetchone()[0] == 0


def _client(tmp_path, db, vault, peer="127.0.0.1"):
    app = create_app(make_settings(tmp_path), db, vault, AuthService(db, vault, WebPort))
    return app, TestClient(app, base_url="http://localhost", client=(peer, 5000), follow_redirects=False)


def test_sync_schedule_saved_admin_only(db, vault, tmp_path):
    app, admin = _client(tmp_path, db, vault)
    login(admin)
    page = admin.get("/settings", headers={"Accept": "text/html"}).text
    csrf = page.split('name="csrf" value="', 1)[1].split('"', 1)[0]
    response = admin.post(
        "/settings/sync-schedule",
        data={
            "csrf": csrf, "minutes": "5", "jitter": "10", "quiet": "1",
            "quiet_from": "22", "quiet_to": "6", "tz_minutes": "180",
        },
        headers={"Origin": "http://localhost"},
    )
    assert response.status_code == 200
    assert "Расписание синхронизации сохранено" in response.text
    from core import runtime_settings
    from core.db import get_setting
    assert get_setting(db.conn, runtime_settings.SYNC_MINUTES_KEY) == "5"
    assert get_setting(db.conn, runtime_settings.SYNC_JITTER_KEY) == "10"
    assert get_setting(db.conn, runtime_settings.QUIET_ON_KEY) == "1"
    assert get_setting(db.conn, runtime_settings.QUIET_FROM_KEY) == "22"
    assert get_setting(db.conn, runtime_settings.QUIET_TO_KEY) == "6"
    assert get_setting(db.conn, runtime_settings.QUIET_TZ_KEY) == "180"

    bad = admin.post(
        "/settings/sync-schedule",
        data={"csrf": csrf, "minutes": "5", "jitter": "10", "tz_minutes": "999"},
        headers={"Origin": "http://localhost"},
    )
    assert bad.status_code == 400
    assert get_setting(db.conn, runtime_settings.QUIET_TZ_KEY) == "180"


def test_sync_start_setting_admin_only(db, vault, tmp_path):
    app, admin = _client(tmp_path, db, vault)
    login(admin)
    page = admin.get("/settings", headers={"Accept": "text/html"}).text
    csrf = page.split('name="csrf" value="', 1)[1].split('"', 1)[0]
    ok = admin.post("/settings/sync-start", data={"csrf": csrf, "enabled": "1"}, headers={"Origin": "http://localhost"})
    assert ok.json() == {"ok": True, "enabled": True}
    assert 'id="syncstart-panel"' in admin.get("/settings", headers={"Accept": "text/html"}).text
    tunnel = {"x-forwarded-for": "203.0.113.5", "Origin": "http://localhost"}
    denied = admin.post("/settings/sync-start", data={"csrf": csrf, "enabled": "0"}, headers=tunnel)
    assert denied.status_code in (403, 400)
    from core.db import get_setting
    assert get_setting(db.conn, "sync_on_start") == "1"
