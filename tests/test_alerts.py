"""Telegram-бот уведомлений: токен, привязка, события и настройки."""

from __future__ import annotations

import asyncio
import json
import time
import types
from typing import ClassVar

import pytest
from fastapi.testclient import TestClient

from core.alerts import ADMIN_KEY, CHANNELS_KEY, DIGEST_DAY_KEY, TOKEN_KEY, AlertsService
from core.auth_fsm import AuthService
from core.db import get_setting
from core.errors import ConflictError
from core.events import log_event
from core.network import MODE_DIRECT, ProxyConfig
from core.network_service import NetworkService
from tests.test_web import FakePort, csrf, login, make_settings
from web.app import create_app

API_HASH = "0123456789abcdef0123456789abcdef"
TOKEN = "123456789:" + "A" * 35


def build(db, vault, tmp_path):
    settings = make_settings(tmp_path, api_id=11, api_hash=API_HASH)
    return AlertsService(db, vault, settings, NetworkService(db, ProxyConfig(MODE_DIRECT)))


class Event:
    def __init__(self, text, sender=42, private=True):
        self.raw_text = text
        self.sender_id = sender
        self.is_private = private
        self.replies: list[str] = []

    async def reply(self, text):
        self.replies.append(text)


def test_apply_encrypts_token_and_status(db, vault, tmp_path):
    service = build(db, vault, tmp_path)
    assert service.status()["configured"] is False

    service.apply(TOKEN, True)

    status = service.status()
    assert status["configured"] and status["enabled"] and not status["bound"]
    assert TOKEN not in json.dumps(status)
    raw = get_setting(db.conn, TOKEN_KEY)
    assert raw and TOKEN not in raw and bytes.fromhex(raw)

    with pytest.raises(ConflictError):
        service.apply("bad-token", True)

    service.apply("", False)
    assert service.status()["configured"] and not service.status()["enabled"]


def test_new_token_unbinds_previous_admin(db, vault, tmp_path):
    service = build(db, vault, tmp_path)
    service.apply(TOKEN, True)
    code = service.start_binding()
    asyncio.run(service._on_message(Event(f"/start {code}")))
    assert service.status()["bound"] is True

    service.apply("987654321:" + "B" * 35, True)
    assert service.status()["bound"] is False
    assert get_setting(db.conn, ADMIN_KEY) == ""


def test_binding_code_is_one_time(db, vault, tmp_path):
    service = build(db, vault, tmp_path)
    service.apply(TOKEN, True)
    code = service.start_binding()
    assert len(code) == 6 and service.status()["bind_code"] == code

    event = Event(f"/start@{service.status()['bot_username'] or 'bot'} {code}")
    asyncio.run(service._on_message(event))
    assert service.status()["bound"] is True
    assert get_setting(db.conn, ADMIN_KEY) == "42"
    assert "Готово" in event.replies[-1]
    with pytest.raises(ConflictError):
        service.start_binding()


def test_bad_code_expired_code_and_foreign_admin(db, vault, tmp_path):
    service = build(db, vault, tmp_path)
    service.apply(TOKEN, True)
    code = service.start_binding()

    wrong = Event("/start 000000" if code != "000000" else "/start 111111")
    asyncio.run(service._on_message(wrong))
    assert service.status()["bound"] is False

    service._bind_until = time.time() - 1
    expired = Event(f"/start {code}")
    asyncio.run(service._on_message(expired))
    assert service.status()["bound"] is False

    service._bind_until = time.time() + 60
    ok = Event(f"/start {code}")
    asyncio.run(service._on_message(ok))
    assert service.status()["bound"] is True

    foreign = Event("/start", sender=99)
    asyncio.run(service._on_message(foreign))
    assert "личный бот" in foreign.replies[-1]

    group = Event("/start", private=False)
    asyncio.run(service._on_message(group))
    assert group.replies == []


def test_unbind_and_test_message_requires_connection(db, vault, tmp_path):
    service = build(db, vault, tmp_path)
    service.apply(TOKEN, True)
    code = service.start_binding()
    asyncio.run(service._on_message(Event(f"/start {code}")))
    service.unbind()
    assert service.status()["bound"] is False
    with pytest.raises(ConflictError):
        asyncio.run(service.send_test())


def test_collect_formats_only_actionable_events(db, vault, tmp_path, ready_account):
    service = build(db, vault, tmp_path)
    service.apply(TOKEN, True)
    service._admin_id = "42"
    service._enabled = True
    service._last_log_id = service._max_log_id()

    log_event(db.conn, "warn", "account_quarantined",
              account_id=ready_account, reason="PEER_FLOOD", hours=24)
    log_event(db.conn, "warn", "job_failed",
              account_id=ready_account, kind="sync", status="failed", error="сессия недействительна")
    log_event(db.conn, "warn", "avatar_failed", account_id=ready_account, error="NetworkError")
    log_event(db.conn, "warn", "tdata_import", ok=False, error_code="CONVERSION_FAILED")

    text = service._collect()

    assert text and "Карантин" in text and "Задача" in text and "Очередь задач" in text
    assert "Импорт TData" in text and "avatar" not in text
    assert "+7" not in text  # номер не раскрывается
    assert service._collect() is None

    log_event(db.conn, "warn", "account_quarantined", account_id=ready_account,
              reason="PEER_FLOOD", hours=24)
    service._enabled = False
    assert service._collect() is None
    assert service._last_log_id == service._max_log_id()


def test_bot_client_is_built_with_network_kwargs(db, vault, tmp_path, monkeypatch):
    import telethon

    class FakeClient:
        instances: ClassVar[list] = []

        def __init__(self, *args, **kwargs):
            self.args = args
            self.kwargs = kwargs
            self.started_with = None
            self.handlers = []
            FakeClient.instances.append(self)

        def add_event_handler(self, handler, event):
            self.handlers.append((handler, event))

        async def start(self, *, bot_token):
            self.started_with = bot_token

        async def get_me(self):
            return types.SimpleNamespace(username="holder_bot")

        async def run_until_disconnected(self):
            return None

        async def disconnect(self):
            return None

        def is_connected(self):
            return True

        async def send_message(self, *args, **kwargs):
            return None

    monkeypatch.setattr(telethon, "TelegramClient", FakeClient)
    service = build(db, vault, tmp_path)
    service.apply(TOKEN, True)

    asyncio.run(service._connected())

    client = FakeClient.instances[-1]
    assert client.args[:3][1:] == (11, API_HASH)
    assert client.started_with == TOKEN
    assert "connection_kwargs" not in client.kwargs
    assert "connection" in client.kwargs
    assert service.status()["bot_username"] == "holder_bot"


class FakeResponse:
    def raise_for_status(self):
        return None


class FakeHttpClient:
    calls: ClassVar[list] = []

    def __init__(self, *args, **kwargs):
        self.args = args
        self.kwargs = kwargs

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        return None

    async def post(self, url, **kwargs):
        FakeHttpClient.calls.append((url, kwargs))
        return FakeResponse()


def test_external_channels_work_without_telegram_admin(db, vault, tmp_path, monkeypatch):
    monkeypatch.setattr("core.alerts.httpx.AsyncClient", FakeHttpClient)
    FakeHttpClient.calls.clear()
    service = build(db, vault, tmp_path)

    service.apply_channels(
        webhook="https://hooks.example/holder",
        ntfy="https://ntfy.sh/holder-secret",
        gotify="https://gotify.example/message?token=secret",
        digest=True, digest_hour=0,
    )

    status = service.status()
    assert status["channels"] == {"webhook": True, "ntfy": True, "gotify": True}
    assert status["digest"] is True
    assert "hooks.example" not in json.dumps(status)
    raw = get_setting(db.conn, CHANNELS_KEY)
    assert raw and "hooks.example" not in raw and bytes.fromhex(raw)

    # Пустое поле сохраняет адрес, явный clear — удаляет.
    service.apply_channels(webhook="", digest=True, digest_hour=0)
    assert service.status()["channels"]["webhook"] is True
    service.apply_channels(clear={"webhook"}, digest=True, digest_hour=0)
    assert service.status()["channels"]["webhook"] is False

    with pytest.raises(ConflictError):
        service.apply_channels(ntfy="ftp://bad")

    asyncio.run(service.send_test())
    assert len(FakeHttpClient.calls) == 2
    assert {call[0] for call in FakeHttpClient.calls} == {
        "https://ntfy.sh/holder-secret", "https://gotify.example/message?token=secret",
    }


def test_digest_is_sent_once_per_day(db, vault, tmp_path, monkeypatch):
    service = build(db, vault, tmp_path)
    service.apply_channels(webhook="https://hooks.example/digest", digest=True, digest_hour=0)
    service._enabled = True
    sent: list[str] = []

    async def fake_send(text):
        sent.append(text)
        return []

    monkeypatch.setattr(service, "_send_external", fake_send)
    asyncio.run(service._maybe_digest())
    asyncio.run(service._maybe_digest())

    assert len(sent) == 1 and "Сводка Holder Sfera" in sent[0]
    assert get_setting(db.conn, DIGEST_DAY_KEY)

    service._enabled = False
    before = get_setting(db.conn, DIGEST_DAY_KEY)
    asyncio.run(service._maybe_digest())
    assert len(sent) == 1
    assert get_setting(db.conn, DIGEST_DAY_KEY) == before


def test_settings_page_and_api(db, vault, tmp_path):
    service = build(db, vault, tmp_path)
    app = create_app(
        service._settings, db, vault, AuthService(db, vault, FakePort),
        alerts=service,
    )
    client = TestClient(app, base_url="http://127.0.0.1:8081", follow_redirects=False)
    login(client)

    page = client.get("/settings").text
    assert "Уведомления в Telegram" in page

    saved = client.post(
        "/settings/alerts",
        data={"csrf": csrf(client), "token": TOKEN, "enabled": "1"},
    )
    assert saved.status_code == 200 and "Настройки уведомлений сохранены" in saved.text

    state = client.get("/settings/alerts.json").json()
    assert state["ok"] and state["configured"] and TOKEN not in json.dumps(state)

    channels = client.post(
        "/settings/alerts/channels",
        data={
            "csrf": csrf(client),
            "webhook": "https://hooks.example/settings",
            "ntfy": "https://ntfy.sh/settings",
            "gotify": "",
            "digest": "1",
            "digest_hour": "8",
        },
    )
    assert channels.status_code == 200 and "Внешние каналы сохранены" in channels.text
    state = client.get("/settings/alerts.json").json()
    assert state["channels"] == {"webhook": True, "ntfy": True, "gotify": False}
    assert state["digest"] is True and state["digest_hour"] == 8
    assert "hooks.example" not in json.dumps(state)

    bind = client.post("/settings/alerts/bind", data={"csrf": csrf(client)})
    assert bind.status_code == 200 and "Код привязки" in bind.text

    denied = client.get("/settings/alerts.json")
    assert denied.status_code == 200
