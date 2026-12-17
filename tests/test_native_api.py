"""JSON API нативного Android-приложения (local-only режим)."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from core.auth_fsm import AuthService
from core.config import Settings
from core.network import MODE_DIRECT, ProxyConfig
from web.app import create_app

HEADERS = {"X-Holder-Native": "1"}


def _settings(tmp_path) -> Settings:
    return Settings(
        host="127.0.0.1", port=8081, token="t" * 24, password="test-password",
        db_path=tmp_path / "holder.db", log_dir=tmp_path / "logs",
        net=ProxyConfig(MODE_DIRECT), local_only=True, auth_enabled=False,
    )


@pytest.fixture()
def client(db, vault, tmp_path):
    app = create_app(_settings(tmp_path), db, vault, AuthService(db, vault, lambda: None))
    return TestClient(app, base_url="http://127.0.0.1:8081")


def test_native_requires_header(client):
    assert client.get("/api/native/bootstrap").status_code == 403
    ok = client.get("/api/native/bootstrap", headers=HEADERS)
    assert ok.status_code == 200
    assert ok.json()["local_only"] is True


def test_native_screens_load(client, ready_account):
    for path in (
        "/api/native/dashboard", "/api/native/accounts", "/api/native/folders",
        "/api/native/send", "/api/native/logs", "/api/native/settings",
        "/api/native/diagnostics", "/api/native/device-profiles",
    ):
        response = client.get(path, headers=HEADERS)
        assert response.status_code == 200, (path, response.text)
        assert response.json()["ok"] is True, path

    dashboard = client.get("/api/native/dashboard", headers=HEADERS).json()
    assert dashboard["accounts_total"] == 1
    assert dashboard["stats"]["total"] == 1
    assert len(dashboard["heat"]) == 1

    accounts = client.get("/api/native/accounts", headers=HEADERS).json()
    assert [item["id"] for item in accounts["accounts"]] == [ready_account]

    detail = client.get(f"/api/native/accounts/{ready_account}", headers=HEADERS).json()
    assert detail["account"]["phone"] == "+79991234567"
    assert detail["auth_label"] == "авторизован"

    data = client.get(f"/api/native/accounts/{ready_account}/data", headers=HEADERS).json()
    assert data["credentials"]["available"] is False
    assert data["credentials"]["error"]


def test_native_folder_crud(client, db):
    created = client.post("/api/native/folders", headers=HEADERS, json={"name": "Клиенты", "emoji": "🙂"})
    assert created.status_code == 200
    tree = created.json()["tree"]
    assert len(tree) == 1 and tree[0]["name"] == "Клиенты"
    folder_id = tree[0]["id"]

    edited = client.post(f"/api/native/folders/{folder_id}/edit", headers=HEADERS, json={"name": "VIP", "emoji": "", "parent_id": ""})
    assert edited.status_code == 200
    assert edited.json()["tree"][0]["name"] == "VIP"

    removed = client.post(f"/api/native/folders/{folder_id}/delete", headers=HEADERS)
    assert removed.status_code == 200
    assert removed.json()["tree"] == []


def test_native_account_actions(client, ready_account):
    custom = client.post(
        f"/api/native/accounts/{ready_account}/customize", headers=HEADERS,
        json={"custom_name": "Основной", "custom_emoji": "🤖", "custom_tag": "VIP", "custom_color": "#ef6b6b", "custom_note": "заметка"},
    )
    assert custom.status_code == 200
    account = custom.json()["account"]
    assert account["custom_name"] == "Основной"
    assert account["display_name"] == "Основной"

    reg = client.post(f"/api/native/accounts/{ready_account}/regdate", headers=HEADERS, json={"reg_date": "14.03.2024"})
    assert reg.status_code == 200
    assert reg.json()["reg"]["text"].startswith("~")
    assert reg.json()["reg"]["manual"] is True

    deleted = client.post(f"/api/native/accounts/{ready_account}/delete", headers=HEADERS, json={"confirm": "+79991234567"})
    assert deleted.status_code == 200
    assert client.get(f"/api/native/accounts/{ready_account}", headers=HEADERS).status_code == 404


def test_native_cuts_network_sections(client):
    # В локальном приложении сетевые разделы веб-панели не зарегистрированы или закрыты.
    assert client.get("/devices").status_code == 404
    assert client.get("/expert").status_code == 404
    assert client.get("/login").status_code == 404
    assert client.get("/api/theme/wallpaper?url=https://example.com/").status_code == 404
    assert client.post("/settings/access", data={"open": "1"}).status_code == 404
    assert client.post("/settings/guests", data={"cap": "write"}).status_code == 404
    assert client.post("/settings/panel-token", data={"action": "generate"}).status_code == 404


def test_native_import_string_unavailable(client):
    response = client.post("/api/native/import/telethon/string", headers=HEADERS, json={"session": "x"})
    assert response.status_code == 503


def test_native_holder_upload_not_blocked_by_default_body_limit(client, db):
    # Архив .holder больше 64 КБ не должен падать на middleware 413: лимит как у веб-импорта.
    big = b"HLDR\x01" + b"\x00" * (100 * 1024)
    response = client.post(
        "/api/native/settings/import", headers=HEADERS,
        files={"file": ("panel.holder", big, "application/octet-stream")},
    )
    assert response.status_code == 400
    body = response.json()
    assert body["ok"] is False and body["error"]


def test_local_secret_closes_loopback_without_auth(db, vault, tmp_path):
    from dataclasses import replace

    secret = "s" * 32
    app = create_app(
        replace(_settings(tmp_path), local_secret=secret), db, vault,
        AuthService(db, vault, lambda: None),
    )
    client = TestClient(app, base_url="http://127.0.0.1:8081")
    assert client.get("/api/native/bootstrap", headers=HEADERS).status_code == 403
    assert client.get(
        "/api/native/bootstrap", headers={**HEADERS, "X-Holder-Secret": "x" * 32},
    ).status_code == 403
    assert client.get("/").status_code == 403
    assert client.get("/healthz").status_code == 403
    closed = client.get("/api/native/bootstrap", headers={**HEADERS, "X-Holder-Secret": secret})
    assert closed.status_code == 200
    assert client.get("/healthz", headers={"X-Holder-Secret": secret}).status_code == 200
