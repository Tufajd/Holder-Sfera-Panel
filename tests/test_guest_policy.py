"""Права гостей: read-only по умолчанию, серверный запрет, live-обновление по SSE."""

from __future__ import annotations

import asyncio
import json

from fastapi.testclient import TestClient

from core import accounts as repo
from core.auth_fsm import AuthService
from core.db import get_setting
from tests.test_web import FakePort, TOKEN, make_settings
from web import policy
from web.app import create_app
from web.routes import events

PUBLIC = "demo.trycloudflare.com"


def _app(db, vault, tmp_path, **overrides):
    settings = make_settings(tmp_path, access_mode="external", allowed_hosts=(PUBLIC,), **overrides)
    return create_app(settings, db, vault, AuthService(db, vault, FakePort))


def _clients(app):
    admin = TestClient(app, base_url="http://127.0.0.1:8081", client=("127.0.0.1", 50001),
                       follow_redirects=False)
    guest = TestClient(app, base_url=f"http://{PUBLIC}", client=("203.0.113.9", 50002),
                       follow_redirects=False)
    for client in (admin, guest):
        client.get("/login")
        response = client.post("/login", data={"csrf": client.cookies.get("holder_csrf"), "token": TOKEN})
        assert response.status_code == 303
    return admin, guest


def _csrf(client):
    return client.cookies.get("holder_csrf")


def test_default_policy_is_read_only(db):
    grants = policy.load(db.conn)
    assert grants == {"write": False, "sync": False, "send": False, "export": False, "logs": False}
    assert policy.readonly(grants) and get_setting(db.conn, policy.POLICY_KEY) is None


def test_guest_cannot_mutate_but_admin_can(db, vault, tmp_path):
    app = _app(db, vault, tmp_path)
    admin, guest = _clients(app)

    denied = guest.post("/folders", data={"csrf": _csrf(guest), "name": "Чужая"})
    assert denied.status_code == 403 and "нету прав" in denied.text

    allowed = admin.post("/folders", data={"csrf": _csrf(admin), "name": "Своя"})
    assert allowed.status_code == 303


def test_guest_settings_hide_admin_sections(db, vault, tmp_path):
    app = _app(db, vault, tmp_path)
    admin, guest = _clients(app)

    page = guest.get("/settings").text
    assert 'id="guest-panel"' in page and 'data-role="guest"' in page and "Только чтение" in page
    assert 'id="guests-panel"' not in page and 'id="access-panel"' not in page
    assert "<h2>Сеть</h2>" not in page and "Перенос и резервные копии" not in page

    full = admin.get("/settings").text
    assert 'id="guests-panel"' in full and 'id="access-panel"' in full
    assert "<h2>Сеть</h2>" in full and 'id="access-expiry"' in full


def test_guest_cannot_open_admin_settings_or_journal(db, vault, tmp_path):
    app = _app(db, vault, tmp_path)
    _, guest = _clients(app)

    assert guest.get("/logs").status_code == 403
    assert guest.get("/settings/network").status_code == 403
    assert guest.post("/settings/access", data={"csrf": _csrf(guest), "open": "0"}).status_code == 403
    assert guest.post("/settings/guests", data={"csrf": _csrf(guest), "cap": "write"}).status_code == 403
    assert guest.get("/accounts/new").status_code == 403


def test_admin_grants_write_and_guest_unlocks_immediately(db, vault, tmp_path):
    app = _app(db, vault, tmp_path)
    admin, guest = _clients(app)

    before = guest.post("/accounts/view", data={"csrf": _csrf(guest), "view": "cards"})
    assert before.status_code == 403

    saved = admin.post("/settings/guests", data={"csrf": _csrf(admin), "cap": ["write"]})
    assert saved.status_code == 200 and saved.json()["policy"]["write"] is True
    assert saved.json()["readonly"] is False

    after = guest.post("/accounts/view", data={"csrf": _csrf(guest), "view": "cards"})
    assert after.status_code == 303

    page = guest.get("/settings").text
    assert 'data-role="guest"' in page and "можно" in page

    denied_sync = guest.post("/sync/pause", data={"csrf": _csrf(guest)})
    assert denied_sync.status_code == 403


def test_guest_export_and_sessions_need_export_right(db, vault, tmp_path):
    account_id = repo.create_account(db, "+79990003001")
    app = _app(db, vault, tmp_path)
    admin, guest = _clients(app)

    assert guest.get(f"/accounts/{account_id}/sessions").status_code == 403
    assert guest.post(f"/accounts/{account_id}/session",
                      data={"csrf": _csrf(guest)}).status_code == 403

    admin.post("/settings/guests", data={"csrf": _csrf(admin), "cap": ["export"]})
    # сервис сессий в тесте не подключён: важно, что запрос прошёл проверку прав
    assert guest.get(f"/accounts/{account_id}/sessions").status_code != 403


def test_policy_change_is_streamed_to_open_tabs(db, vault, tmp_path):
    app = _app(db, vault, tmp_path)
    deps = app.state.deps

    class Request:
        def __init__(self, left):
            self.left = left

        async def is_disconnected(self):
            self.left -= 1
            return self.left < 0

    async def run():
        gen = events.stream(Request(20), deps, poll=0.01, heartbeat=100, max_ticks=4,
                            external=True, admin=False)
        chunks = [await gen.__anext__()]
        deps.access.touch_policy()
        async for chunk in gen:
            chunks.append(chunk)
        return chunks

    chunks = asyncio.run(run())
    changed = [c for c in chunks if c.startswith("event: policy.changed")]
    assert changed
    data = json.loads(changed[0].split("data: ", 1)[1])["data"]
    assert data["admin"] is False and data["policy"]["write"] is False


def test_access_auto_close_timer(db, vault, tmp_path):
    app = _app(db, vault, tmp_path)
    admin, _ = _clients(app)
    gate = app.state.deps.access

    reply = admin.post("/settings/access/expiry", data={"csrf": _csrf(admin), "minutes": "15"})
    assert reply.status_code == 200 and 800 <= reply.json()["expires_in"] <= 900

    gate.expires_at -= 16 * 60
    assert gate.check_expiry() is True
    assert gate.is_open is False and gate.remaining() is None

    state = admin.get("/settings/access.json").json()
    assert state["ok"] is True and state["expires_in"] is None
