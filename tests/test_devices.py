"""Устройства панели: cookie, роли, блокировка, уведомления, страница."""

from __future__ import annotations

import asyncio
import json
import re
import time

import pytest
from fastapi.testclient import TestClient

from core import devices as repo
from core.auth_fsm import AuthService
from tests.test_web import FakePort, TOKEN, client, csrf, login, make_settings  # noqa: F401
from web.app import create_app
from web.routes import events


@pytest.fixture()
def panel(db, vault, tmp_path):
    """Одна панель на всех: разные клиенты отличаются только адресом."""

    settings = make_settings(tmp_path, access_mode="external")
    app = create_app(settings, db, vault, AuthService(db, vault, FakePort))

    def make(ip: str) -> TestClient:
        return TestClient(
            app, base_url="http://localhost", client=(ip, 50000), follow_redirects=False
        )

    return make


def _login(client: TestClient) -> None:
    client.get("/login")
    csrf = client.cookies.get("holder_csrf")
    reply = client.post(
        "/login", data={"token": TOKEN, "csrf": csrf},
        headers={"Accept": "text/html"},
    )
    assert reply.status_code == 303


def _csrf(client: TestClient) -> str:
    return client.cookies.get("holder_csrf")


def _device_id(client: TestClient) -> str:
    value = client.cookies.get("holder_dev")
    parsed = repo.read_cookie(value, client.app.state.deps.devices.key)
    assert parsed is not None
    return parsed[0]


def _post(client: TestClient, path: str, data: dict[str, str]):
    payload = {"csrf": _csrf(client)}
    payload.update(data)
    return client.post(path, data=payload)


class _Request:
    """Минимальный Request: «клиент жив» на заданное число проверок."""

    def __init__(self, alive_checks: int) -> None:
        self._left = alive_checks

    async def is_disconnected(self) -> bool:
        self._left -= 1
        return self._left < 0


# ---------- cookie и реестр ----------


def test_device_cookie_roundtrip_and_forgery(db, vault):
    key = repo.device_key(db.conn, vault)
    device_id = repo.new_id()
    value = repo.issue(device_id, key, now=1_700_000_000)

    assert repo.read_cookie(value, key) == (device_id, 1_700_000_000)
    assert repo.read_cookie(None, key) is None
    assert repo.read_cookie("d1.broken", key) is None

    forged = value.rsplit(".", 1)[0] + "." + "0" * 64
    assert repo.read_cookie(forged, key) is None
    other_key = repo.device_key(db.conn, vault)
    assert other_key == key
    foreign = repo.issue(repo.new_id(), "f" * 64)
    assert repo.read_cookie(foreign, key) is None


def test_device_key_is_persistent(db, vault):
    first = repo.device_key(db.conn, vault)
    assert repo.device_key(db.conn, vault) == first
    assert len(first) == 64


def test_touch_keeps_first_seen_and_counts_logins(db, vault):
    device_id = repo.new_id()
    repo.touch(db.conn, device_id, ip="10.0.0.1", ua="Chrome", now=100.0)
    repo.touch(db.conn, device_id, ip="10.0.0.2", login=True, now=200.0)

    device = repo.get(db.conn, device_id)
    assert device is not None
    assert device.first_seen == 100.0 and device.last_seen == 200.0
    assert device.last_ip == "10.0.0.2" and device.login_count == 1
    assert device.seen_login is False


def test_role_and_block_survive_new_read(db, vault):
    device_id = repo.new_id()
    repo.touch(db.conn, device_id)
    repo.set_role(db.conn, device_id, repo.ROLE_ADMIN)
    repo.set_blocked(db.conn, device_id, True)

    fresh = repo.get(db.conn, device_id)
    assert fresh.role == repo.ROLE_ADMIN and fresh.blocked is True and fresh.blocked_at

    repo.set_blocked(db.conn, device_id, False)
    assert repo.get(db.conn, device_id).blocked is False


def test_meta_is_cleaned_and_limited(db, vault):
    device_id = repo.new_id()
    repo.touch(db.conn, device_id)
    repo.set_meta(db.conn, device_id, {
        "screen": "1920×1080", "cores": 8, "tz": "Europe/Moscow",
        "unknown": "x", "lang": "ru-RU",
    })
    meta = repo.get(db.conn, device_id).meta
    assert meta["screen"] == "1920×1080" and meta["cores"] == 8
    assert "unknown" not in meta


def test_owner_defaults_to_nobody(db):
    assert repo.owner_id(db.conn) is None


# ---------- User-Agent ----------


@pytest.mark.parametrize("ua,browser,system", [
    ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/131.0.0.0 Safari/537.36",
     "Chrome 131", "Windows 10.0"),
    ("Mozilla/5.0 (iPhone; CPU iPhone OS 17_1 like Mac OS X) AppleWebKit/605.1.15 Version/17.1 Mobile/15E148 Safari/604.1",
     "Safari 17", "iOS 17"),
    ("Mozilla/5.0 (Linux; Android 14; Pixel 8) AppleWebKit/537.36 Chrome/120.0.0.0 Mobile Safari/537.36",
     "Chrome 120", "Android 14"),
    ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Edg/131.0.0.0 Chrome/131.0.0.0",
     "Edge 131", "Windows 10.0"),
])
def test_parse_ua_recognises_major_browsers(ua, browser, system):
    parsed = repo.parse_ua(ua)
    assert parsed["browser"] == browser
    assert parsed["os"] == system
    assert parsed["type"] in {"компьютер", "телефон", "планшет"}


def test_parse_ua_unknown_returns_empty():
    assert repo.parse_ua("") == {}
    parsed = repo.parse_ua("curl/8.2.1")
    assert "browser" not in parsed and "os" not in parsed
    assert parsed["type"] == "компьютер"


# ---------- выборы главного ----------


def test_first_login_becomes_owner_and_page_renders(panel):
    owner = panel("192.168.10.10")
    _login(owner)

    registry = owner.app.state.deps.devices
    assert repo.owner_id(registry.conn) == _device_id(owner)

    page = owner.get("/devices", headers={"Accept": "text/html"})
    assert page.status_code == 200
    assert "Устройства" in page.text
    assert "главный" in page.text

    board = owner.get("/", headers={"Accept": "text/html"})
    assert 'data-page="devices"' in board.text


def test_devices_page_keeps_capsule_next_to_address(panel):
    """Капсула роли и адрес — одна группа у правого края строки."""
    owner = panel("192.168.10.10")
    _login(owner)

    page = owner.get("/devices", headers={"Accept": "text/html"})

    assert page.status_code == 200
    side = re.search(
        r'<div class="dev-side">\s*'
        r'<span class="role-chip (owner|admin|guest|blocked)">[^<]*</span>\s*'
        r'<span class="dev-ip">[^<]*</span>\s*</div>',
        page.text,
    )
    assert side is not None
    assert "role-chip owner" in side.group(0)


def test_login_screen_and_icons_do_not_create_devices(panel, db):
    """Экран входа и служебные файлы не плодят пустые записи устройств."""
    fresh = panel("10.1.2.3")

    fresh.get("/login")
    fresh.get("/favicon.ico")
    fresh.get("/healthz")

    assert fresh.cookies.get(repo.COOKIE) is None
    assert repo.list_devices(db.conn) == []

    _login(fresh)

    devices = repo.list_devices(db.conn)
    assert len(devices) == 1
    assert devices[0].login_count == 1


def test_scripted_token_login_does_not_take_ownership(panel, db):
    """Служебный вход с тем же токеном не должен отбирать роль главного.

    Регрессия: `curl`/PowerShell-вход после перезапуска панели становился
    главным, и все настоящие браузеры оставались админами.
    """
    browser = panel("192.168.10.10")
    _login(browser)
    first = _device_id(browser)
    assert repo.owner_id(db.conn) == first

    script = panel("127.0.0.1")
    script.get("/login")
    csrf_value = script.cookies.get("holder_csrf")
    reply = script.post("/login", data={"token": TOKEN, "csrf": csrf_value})
    assert reply.status_code == 303

    assert repo.owner_id(db.conn) == first
    assert _device_id(script) != first


def test_second_device_is_guest_and_devices_page_is_closed(panel):
    owner = panel("192.168.10.10")
    guest = panel("192.168.10.20")
    _login(owner)
    _login(guest)

    assert _device_id(guest) != _device_id(owner)
    denied = guest.get("/devices", headers={"Accept": "text/html"})
    assert denied.status_code == 403
    assert "только администратору" in denied.text
    assert 'data-page="devices"' not in guest.get("/", headers={"Accept": "text/html"}).text

    assert guest.get("/api/devices").status_code == 403


def test_restart_keeps_the_same_owner(panel, db):
    """Перезапуск не передаёт роль первому, кто открыл страницу.

    Главный остаётся прежним, пока его не переведут руками или пока его
    запись не исчезнет.
    """
    owner = panel("192.168.10.10")
    guest = panel("192.168.10.20")
    _login(owner)
    _login(guest)
    first = _device_id(owner)

    registry = owner.app.state.deps.devices
    registry.elected = False  # как после перезапуска: владелец в базе, выборов ещё не было

    _login(guest)
    assert repo.owner_id(db.conn) == first
    assert repo.get(db.conn, first).role == repo.ROLE_GUEST
    assert repo.get(db.conn, _device_id(guest)).role == repo.ROLE_GUEST
    assert guest.get("/devices").status_code == 403
    assert owner.get("/devices", headers={"Accept": "text/html"}).status_code == 200


def test_election_takes_over_after_owner_is_blocked(panel, db):
    owner = panel("192.168.10.10")
    guest = panel("192.168.10.20")
    _login(owner)
    _login(guest)
    first = _device_id(owner)

    registry = owner.app.state.deps.devices
    repo.set_blocked(db.conn, first, True)
    registry.elected = False

    _login(guest)

    assert repo.owner_id(db.conn) == _device_id(guest)
    assert guest.get("/devices", headers={"Accept": "text/html"}).status_code == 200


def test_election_takes_over_after_owner_is_removed(panel, db):
    owner = panel("192.168.10.10")
    guest = panel("192.168.10.20")
    _login(owner)
    _login(guest)
    first = _device_id(owner)

    registry = owner.app.state.deps.devices
    repo.remove(db.conn, first)
    registry.elected = False

    _login(guest)

    assert repo.owner_id(db.conn) == _device_id(guest)


def test_assign_admin_requires_confirmation(panel):
    owner = panel("192.168.10.10")
    guest = panel("192.168.10.20")
    _login(owner)
    _login(guest)
    target = _device_id(guest)

    reply = _post(owner, f"/api/devices/{target}/role", {"role": "admin"})
    assert reply.status_code == 400
    assert "подтвержд" in reply.json()["error"]


def test_assigned_admin_gets_full_access_but_not_devices(panel):
    owner = panel("192.168.10.10")
    guest = panel("192.168.10.20")
    _login(owner)
    _login(guest)
    target = _device_id(guest)

    reply = _post(owner, f"/api/devices/{target}/role", {"role": "admin", "confirm": "1"})
    assert reply.status_code == 200
    assert reply.json()["ok"] is True

    assert guest.get("/api/status").status_code == 200
    assert guest.get("/diagnostics", headers={"Accept": "text/html"}).status_code == 200
    assert guest.get("/devices", headers={"Accept": "text/html"}).status_code == 403

    demote = _post(owner, f"/api/devices/{target}/role", {"role": "guest"})
    assert demote.status_code == 200
    assert guest.get("/diagnostics", headers={"Accept": "text/html"}).status_code == 403


def test_devices_page_hidden_for_guest_and_assigned_admin(panel):
    owner = panel("192.168.10.10")
    guest = panel("192.168.10.20")
    _login(owner)
    _login(guest)
    _post(owner, f"/api/devices/{_device_id(guest)}/role", {"role": "admin", "confirm": "1"})
    assert 'data-page="devices"' not in guest.get("/", headers={"Accept": "text/html"}).text


# ---------- блокировка ----------


def test_remove_device_drops_row(panel):
    owner = panel("192.168.10.10")
    guest = panel("192.168.10.20")
    _login(owner)
    _login(guest)
    target = _device_id(guest)

    reply = _post(owner, f"/api/devices/{target}/remove", {})
    assert reply.status_code == 200
    assert reply.json()["ok"] is True
    assert target not in [row["id"] for row in reply.json()["devices"]]
    page = owner.get("/devices", headers={"Accept": "text/html"})
    assert page.status_code == 200 and target not in page.text


def test_cannot_remove_self_or_owner(panel):
    owner = panel("192.168.10.10")
    guest = panel("192.168.10.20")
    _login(owner)
    _login(guest)

    self_reply = _post(owner, f"/api/devices/{_device_id(owner)}/remove", {})
    assert self_reply.status_code == 400
    guest_reply = _post(guest, f"/api/devices/{_device_id(owner)}/remove", {})
    assert guest_reply.status_code == 403


def test_block_and_unblock_restores_access(panel):
    owner = panel("192.168.10.10")
    guest = panel("192.168.10.20")
    _login(owner)
    _login(guest)
    target = _device_id(guest)

    blocked = _post(owner, f"/api/devices/{target}/block", {"blocked": "1"})
    assert blocked.status_code == 200

    page = guest.get("/", headers={"Accept": "text/html"})
    assert page.status_code == 403
    assert "Устройство заблокировано" in page.text
    assert guest.cookies.get("holder_session") is None

    listing = owner.get("/devices", headers={"Accept": "text/html"})
    assert listing.status_code == 200 and target in listing.text
    assert "Разблокировать" in listing.text

    restored = _post(owner, f"/api/devices/{target}/block", {"blocked": "0"})
    assert restored.status_code == 200
    _login(guest)
    assert guest.get("/", headers={"Accept": "text/html"}).status_code == 200


def test_blocked_device_events_stream_reports_blocked(panel):
    owner = panel("192.168.10.10")
    guest = panel("192.168.10.20")
    _login(owner)
    _login(guest)
    _post(owner, f"/api/devices/{_device_id(guest)}/block", {"blocked": "1"})

    stream = guest.get("/events")
    assert stream.status_code == 200
    assert "device.blocked" in stream.text


def test_owner_cannot_block_self(panel):
    owner = panel("192.168.10.10")
    _login(owner)
    reply = _post(owner, f"/api/devices/{_device_id(owner)}/block", {"blocked": "1"})
    assert reply.status_code == 400


def test_cannot_block_device_issuing_the_request(panel):
    owner = panel("192.168.10.10")
    _login(owner)
    reply = _post(owner, f"/api/devices/{_device_id(owner)}/block", {"blocked": "1"})
    assert reply.status_code == 400
    assert "идёт управление" in reply.json()["error"]


def test_loopback_device_is_never_blocked(client, db):
    """Машина панели не получает 403, но и главным по одному loopback не становится."""
    login(client)
    repo.set_blocked(db.conn, _device_id(client), True)
    assert client.get("/", headers={"Accept": "text/html"}).status_code == 200
    repo.set_blocked(db.conn, _device_id(client), False)
    assert client.get("/api/devices").status_code == 200


# ---------- уведомления ----------


def test_notice_is_queued_for_offline_device(panel):
    owner = panel("192.168.10.10")
    guest = panel("192.168.10.20")
    _login(owner)
    _login(guest)
    target = _device_id(guest)

    reply = _post(owner, f"/api/devices/{target}/notice", {"text": "панель перезапускается"})
    assert reply.status_code == 200
    assert reply.json()["live"] is False

    registry = owner.app.state.deps.devices
    pending = registry.conn.execute(
        "SELECT text FROM panel_notices WHERE device_id = ?", (target,)
    ).fetchall()
    assert [row["text"] for row in pending] == ["панель перезапускается"]


def test_pending_notice_expires_after_ttl(db):
    device_id = repo.new_id()
    repo.touch(db.conn, device_id)
    notice_id = repo.queue_notice(db.conn, device_id, "старое")
    db.conn.execute(
        "UPDATE panel_notices SET expires_at = ? WHERE id = ?", (time.time() - 1, notice_id)
    )
    db.conn.commit()
    assert repo.pending_notices(db.conn, device_id) == []


def test_empty_notice_rejected(panel):
    owner = panel("192.168.10.10")
    guest = panel("192.168.10.20")
    _login(owner)
    _login(guest)
    reply = _post(owner, f"/api/devices/{_device_id(guest)}/notice", {"text": "   "})
    assert reply.status_code == 400


def test_notice_delivered_over_device_stream(panel):
    owner = panel("192.168.10.10")
    guest = panel("192.168.10.20")
    _login(owner)
    _login(guest)
    target = _device_id(guest)
    deps = owner.app.state.deps
    repo.queue_notice(deps.db.conn, target, "привет с панели")

    async def run() -> list[str]:
        chunks = []
        gen = events.stream(
            _Request(10), deps, poll=0.01, heartbeat=100, max_ticks=3, device_id=target
        )
        chunks.append(await gen.__anext__())
        async for chunk in gen:
            chunks.append(chunk)
        return chunks

    chunks = asyncio.run(run())
    notices = [c for c in chunks if c.startswith("event: device.notice")]
    assert len(notices) == 1
    payload = json.loads(notices[0].split("data: ", 1)[1])["data"]
    assert payload["text"] == "привет с панели"
    assert repo.pending_notices(deps.db.conn, target) == []


# ---------- передача главного ----------


def test_live_notice_is_not_delivered_twice(panel):
    owner = panel("192.168.10.10")
    guest = panel("192.168.10.20")
    _login(owner)
    _login(guest)
    target = _device_id(guest)
    registry = owner.app.state.deps.devices
    queue, _signal = registry.hub.attach(target)
    try:
        reply = _post(owner, f"/api/devices/{target}/notice", {"text": "живое"})
        assert reply.status_code == 200 and reply.json()["live"] is True
        name, body = queue.get_nowait()
        assert name == "device.notice" and body["text"] == "живое"
    finally:
        registry.hub.detach(target, queue)
    assert repo.pending_notices(registry.conn, target) == []


def test_owner_transfer_demotes_previous(panel):
    owner = panel("192.168.10.10")
    guest = panel("192.168.10.20")
    _login(owner)
    _login(guest)
    first = _device_id(owner)
    target = _device_id(guest)

    reply = _post(owner, f"/api/devices/{target}/owner", {"confirm": "1"})
    assert reply.status_code == 200
    assert repo.owner_id(owner.app.state.deps.devices.conn) == target

    assert guest.get("/devices", headers={"Accept": "text/html"}).status_code == 200
    assert owner.get("/devices", headers={"Accept": "text/html"}).status_code == 403
    demoted = owner.app.state.deps.devices.device(first)
    assert demoted.role == repo.ROLE_GUEST


def test_repeated_restarts_do_not_promote_everyone(panel, db):
    owner = panel("192.168.10.10")
    guest = panel("192.168.10.20")
    _login(owner)
    _login(guest)
    first = _device_id(owner)
    registry = owner.app.state.deps.devices

    for _ in range(3):
        registry.elected = False
        _login(guest)
        assert repo.owner_id(db.conn) == first
        registry.elected = False
        _login(owner)
        assert repo.owner_id(db.conn) == first

    assert repo.get(db.conn, _device_id(guest)).role == repo.ROLE_GUEST
    assert repo.get(db.conn, _device_id(owner)).role == repo.ROLE_GUEST


def test_transfer_keeps_manually_assigned_admin(panel):
    owner = panel("192.168.10.10")
    guest = panel("192.168.10.20")
    _login(owner)
    _login(guest)
    target = _device_id(guest)
    _post(owner, f"/api/devices/{target}/role", {"role": "admin", "confirm": "1"})

    _post(owner, f"/api/devices/{target}/owner", {"confirm": "1"})
    assert owner.app.state.deps.devices.device(target).role == repo.ROLE_ADMIN

    _post(guest, f"/api/devices/{_device_id(owner)}/owner", {"confirm": "1"})
    assert guest.app.state.deps.devices.device(target).role == repo.ROLE_ADMIN


def test_owner_transfer_requires_confirmation(panel):
    owner = panel("192.168.10.10")
    guest = panel("192.168.10.20")
    _login(owner)
    _login(guest)
    reply = _post(owner, f"/api/devices/{_device_id(guest)}/owner", {})
    assert reply.status_code == 400


def test_transfer_sends_demotion_to_previous_owner(panel):
    owner = panel("192.168.10.10")
    guest = panel("192.168.10.20")
    _login(owner)
    _login(guest)
    first = _device_id(owner)
    target = _device_id(guest)

    registry = owner.app.state.deps.devices
    queue, _signal = registry.hub.attach(first)
    try:
        reply = _post(owner, f"/api/devices/{target}/owner", {"confirm": "1"})
        assert reply.status_code == 200
        frames = []
        while not queue.empty():
            frames.append(queue.get_nowait())
    finally:
        registry.hub.detach(first, queue)

    names = [name for name, _ in frames]
    assert "device.role_changed" in names
    body = [payload for name, payload in frames if name == "device.role_changed"][-1]
    assert body["role"] == repo.ROLE_GUEST


def test_demoted_owner_page_shows_guest_chip(panel):
    owner = panel("192.168.10.10")
    guest = panel("192.168.10.20")
    _login(owner)
    _login(guest)
    _post(owner, f"/api/devices/{_device_id(guest)}/owner", {"confirm": "1"})

    board = owner.get("/", headers={"Accept": "text/html"})
    assert board.status_code == 200
    assert "role-chip guest" in board.text
    assert "role-chip owner" not in board.text
    assert 'href="/devices"' not in board.text


def test_loopback_remains_admin_for_compatibility(client):
    """Прямой запрос с машины панели не должен потерять права после нововведения."""
    login(client)
    assert client.get("/diagnostics", headers={"Accept": "text/html"}).status_code == 200
    assert client.get("/devices", headers={"Accept": "text/html"}).status_code == 200
