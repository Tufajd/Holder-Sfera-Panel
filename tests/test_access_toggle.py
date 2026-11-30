"""Переключатель внешнего доступа в настройках: только админ устройства, мгновенно для SSE."""

from __future__ import annotations

import asyncio

from fastapi.testclient import TestClient

from core.auth_fsm import AuthService
from tests.test_api_events import _Request
from tests.test_web import FakePort, login, make_settings
from web.app import create_app
from web.routes import events

PUBLIC = "demo.trycloudflare.com"
HTML = {"Accept": "text/html"}


def _app(db, vault, tmp_path, **overrides):
    settings = make_settings(tmp_path, **overrides)
    return create_app(settings, db, vault, AuthService(db, vault, FakePort))


def _client(app, *, peer="127.0.0.1", host="localhost"):
    return TestClient(app, base_url=f"http://{host}", client=(peer, 50000), follow_redirects=False)


def _csrf(client) -> str:
    page = client.get("/settings", headers=HTML)
    marker = 'name="csrf" value="'
    return page.text.split(marker, 1)[1].split('"', 1)[0]


def test_admin_opens_and_closes_access_and_tunnel_follows(db, vault, tmp_path):
    app = _app(db, vault, tmp_path)  # ACCESS_MODE=local: туннель закрыт
    admin = _client(app)
    login(admin)
    tunnel = {"x-forwarded-for": "203.0.113.5", "host": PUBLIC}

    visitor = _client(app)  # без сессии, как чужой человек по ссылке
    assert visitor.get("/", headers={**HTML, **tunnel}).status_code == 403

    csrf = _csrf(admin)
    res = admin.post("/settings/access", data={"csrf": csrf, "open": "1"}, headers={"Origin": "http://localhost"})
    assert res.status_code == 200 and res.json()["open"] is True
    # внешний запрос теперь доходит до входа, а не получает 403
    assert visitor.get("/", headers={**HTML, **tunnel}).status_code == 303

    res = admin.post("/settings/access", data={"csrf": csrf, "open": "0"}, headers={"Origin": "http://localhost"})
    assert res.json()["open"] is False
    assert visitor.get("/", headers={**HTML, **tunnel}).status_code == 403


def test_tunnel_client_cannot_toggle_access(db, vault, tmp_path):
    app = _app(db, vault, tmp_path, access_mode="external")
    admin = _client(app)
    login(admin)
    csrf = _csrf(admin)
    tunnel = {"x-forwarded-for": "203.0.113.5", "host": PUBLIC, "Origin": f"http://{PUBLIC}"}
    res = admin.post("/settings/access", data={"csrf": csrf, "open": "0"}, headers=tunnel)
    assert res.status_code == 403
    assert app.state.deps.access.is_open is True  # доступ не тронут


def test_settings_panel_only_for_admin(db, vault, tmp_path):
    app = _app(db, vault, tmp_path, access_mode="external")
    admin = _client(app)
    login(admin)
    assert 'id="access-panel"' in admin.get("/settings", headers=HTML).text
    tunnel = {"x-forwarded-for": "203.0.113.5", "host": PUBLIC}
    assert 'id="access-panel"' not in admin.get("/settings", headers={**HTML, **tunnel}).text


def test_forbidden_page_is_themed_and_has_no_retry_loop(db, vault, tmp_path):
    app = _app(db, vault, tmp_path)
    page = _client(app).get("/", headers={**HTML, "x-forwarded-for": "203.0.113.5", "host": PUBLIC})
    assert page.status_code == 403
    assert "holder.theme" in page.text and "Доступ закрыт" in page.text and "EventSource" not in page.text


def test_open_stream_gets_forbidden_event_when_admin_closes(db, vault, tmp_path):
    app = _app(db, vault, tmp_path, access_mode="external")
    deps = app.state.deps

    async def run():
        gen = events.stream(_Request(50), deps, poll=5.0, heartbeat=100, external=True)
        chunks = [await gen.__anext__()]  # retry: 3000
        pending = asyncio.ensure_future(gen.__anext__())
        await asyncio.sleep(0.05)
        deps.access.set_open(False)  # мгновенно, не дожидаясь шага опроса
        chunks.append(await asyncio.wait_for(pending, timeout=1))
        return chunks

    chunks = asyncio.run(run())
    assert "access.forbidden" in chunks[-1] and "retry: 86400000" in chunks[-1]
    assert deps.access.external_clients == 0


def test_cannot_open_when_auth_disabled(db, vault, tmp_path):
    app = _app(db, vault, tmp_path, auth_enabled=False)
    assert app.state.deps.access.can_open is False
    assert app.state.deps.access.set_open(True) is False
