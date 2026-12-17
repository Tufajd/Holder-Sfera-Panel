"""Панель: доступ, CSRF, Host, лимит тела, сценарии страниц."""

from __future__ import annotations

import re
import time
from dataclasses import replace

import pytest
from fastapi.testclient import TestClient

from core import accounts as repo
from core import assignments as assignment_repo
from core import folders as folder_repo
from core.auth_fsm import AuthService, Profile, ServiceMessage
from core.avatars import AvatarHandler, AvatarService, AvatarStore, repair_paths
from core.codes import CodeHandler, CodeService
from core.config import Settings
from core.network import MODE_DIRECT, ProxyConfig
from core.network_service import NetworkService
from core.preflight import Check, PreflightResult
from core.errors import SendError, UnknownOutcome
from core.send import SendHandler, SendService
from core.spambot import SpamBotHandler
from core.sync import SyncJobHandler, SyncService
from core.worker import Worker
from web.app import create_app

TOKEN = "test-token-0123456789"


class FakePort:
    def __init__(self) -> None:
        self.closed = False
        self.need_password = False
        self.sent: list[tuple[str, str, str | None]] = []
        self.modes: list[str | None] = []
        self.messages = [
            ServiceMessage(
                "Your login code: 52989. Do not share this code.",
                "2026-10-16T15:42:03Z",
            )
        ]
        self.photo = True
        self.avatar_calls = 0

    async def connect(self) -> None:
        return None

    async def send_code(self, phone: str) -> str:
        return "hash"

    async def sign_in_code(self, phone: str, code: str, phone_code_hash: str) -> str:
        if code != "12345":
            from core.errors import AuthError

            raise AuthError("неверный или просроченный код")
        return "password" if self.need_password else "ok"

    async def sign_in_password(self, password: str) -> None:
        from core.errors import AuthError

        if password != "secret":
            raise AuthError("неверный пароль 2FA")

    async def get_me(self) -> Profile:
        return Profile(id=1, username="tester", first_name="Test", last_name="User")

    async def spambot_message(self, timeout: float = 25.0) -> str:
        return "Good news, no limits are currently applied to your account."

    async def service_messages(self, limit: int = 5) -> list[ServiceMessage]:
        return self.messages[:limit]

    async def download_profile_photo(self, path: str) -> bool:
        from pathlib import Path

        self.avatar_calls += 1
        if not self.photo:
            return False
        target = Path(path)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(b"fake-jpeg")
        return True

    async def send_message(
        self, target: str, text: str, *, file_path: str | None = None,
        parse_mode: str | None = None,
    ) -> int:
        self.sent.append((target, text, file_path))
        self.modes.append(parse_mode)
        return 101

    def export_session(self) -> str:
        return "session-for-tests"

    def dc_id(self) -> int | None:
        return 2

    async def close(self) -> None:
        self.closed = True


@pytest.fixture()
def client(db, vault, tmp_path):
    service = AuthService(db, vault, FakePort)
    settings = make_settings(tmp_path)
    app = create_app(settings, db, vault, service)
    return TestClient(app, base_url="http://127.0.0.1:8081", follow_redirects=False)


def make_settings(tmp_path, **overrides) -> Settings:
    values = {
        "host": "127.0.0.1",
        "port": 8081,
        "token": TOKEN,
        "password": "test-password",
        "db_path": tmp_path / "holder.db",
        "log_dir": tmp_path / "logs",
        "net": ProxyConfig(MODE_DIRECT),
    }
    values.update(overrides)
    return Settings(**values)


def login(client: TestClient) -> None:
    client.get("/login")
    csrf = client.cookies.get("holder_csrf")
    response = client.post(
        "/login", data={"token": TOKEN, "csrf": csrf}, follow_redirects=False
    )
    assert response.status_code == 303


def csrf(client: TestClient) -> str:
    return client.cookies.get("holder_csrf")


# --- токен входа ----------------------------------------------------


def test_panel_token_can_be_rotated_without_restart(client, db):
    login(client)
    page = client.get("/settings")
    assert "Токен входа" in page.text
    assert "test-token-0123456789" not in page.text

    response = client.post(
        "/settings/panel-token",
        data={"csrf": csrf(client), "action": "generate"},
    )
    assert response.status_code == 200
    match = re.search(r"Новый токен входа: ([A-Za-z0-9_-]+)", response.text)
    assert match
    token = match.group(1)
    assert token != TOKEN
    assert client.get("/").status_code == 200

    from core.db import get_setting
    from core.runtime_settings import TOKEN_KEY
    raw = get_setting(db.conn, TOKEN_KEY)
    assert raw and token not in raw

    other = TestClient(client.app, base_url="http://127.0.0.1:8081", follow_redirects=False)
    other.get("/login")
    other_csrf = other.cookies.get("holder_csrf")
    old = other.post("/login", data={"token": TOKEN, "csrf": other_csrf})
    assert old.status_code == 401
    fresh = other.post("/login", data={"token": token, "csrf": other_csrf})
    assert fresh.status_code == 303


def test_panel_token_rejects_short_value(client, db):
    login(client)
    response = client.post(
        "/settings/panel-token",
        data={"csrf": csrf(client), "action": "set", "token": "short"},
    )
    assert response.status_code == 400
    assert "от 20 до 256" in response.text


# --- доступ ---------------------------------------------------------


def test_requires_login(client):
    response = client.get("/")
    assert response.status_code == 303
    assert response.headers["location"] == "/login"


def test_foreign_host_rejected(client):
    foreign = TestClient(client.app, base_url="http://evil.example", follow_redirects=False)
    assert foreign.get("/login").status_code == 403


def test_wrong_token_rejected(client):
    client.get("/login")
    response = client.post(
        "/login", data={"token": "nope", "csrf": csrf(client)}, follow_redirects=False
    )
    assert response.status_code == 401
    assert "holder_session" not in client.cookies


def test_login_and_dashboard(client):
    login(client)
    response = client.get("/")
    assert response.status_code == 200
    assert "Обзор" in response.text
    assert "Синхронизация" in response.text


def test_status_reports_sync(client):
    login(client)
    payload = client.get("/api/status").json()
    assert payload["sync"]["enabled"] is False
    assert payload["sync"]["last_status"] is None
    assert payload["jobs"]["active"] == 0


def test_csrf_required(client):
    login(client)
    response = client.post("/folders", data={"name": "Без токена"})
    assert response.status_code == 400


def test_tampered_cookie_redirects(client):
    login(client)
    client.cookies.set("holder_session", "9999999999.bad")
    assert client.get("/").status_code == 303


def test_api_requires_auth(client):
    assert client.get("/api/status").status_code == 401


def test_body_limit(client):
    login(client)
    big = "x" * (70 * 1024)
    response = client.post("/folders", content=big, headers={"content-type": "text/plain"})
    assert response.status_code == 413


def test_logout(client):
    login(client)
    assert client.post("/logout", data={"csrf": csrf(client)}).status_code == 303
    assert client.get("/").status_code == 303


# --- добавление аккаунта --------------------------------------------


def test_add_account_flow(client, db):
    login(client)
    response = client.post(
        "/accounts/new", data={"phone": "+79990000001", "csrf": csrf(client)}
    )
    assert response.status_code == 303
    assert response.headers["location"].startswith("/accounts/")

    page = client.get(response.headers["location"])
    assert page.status_code == 200
    assert "Код из Telegram" in page.text

    account_id = int(response.headers["location"].rsplit("/", 1)[1])
    response = client.post(
        f"/accounts/{account_id}/code",
        data={"code": "12345", "csrf": csrf(client)},
    )
    assert response.status_code == 303
    assert repo.get_account(db.conn, account_id)["auth_state"] == repo.READY


def test_account_menu_links(client, db):
    account_id = repo.create_account(db, "+79990000040")
    login(client)

    page = client.get(f"/accounts/{account_id}")

    assert "account-menu" in page.text
    assert f'href="/send?account={account_id}"' in page.text
    assert f'href="/accounts/{account_id}/data"' in page.text
    assert f'href="/accounts/{account_id}/edit#customize"' in page.text
    assert f'href="/accounts/{account_id}/edit#delete"' in page.text
    assert 'href="#customize"' not in page.text  # старые якоря внутри карточки больше не нужны


def _sample_session() -> str:
    from telethon.crypto import AuthKey
    from telethon.sessions import StringSession

    session = StringSession()
    session.set_dc(2, "149.154.167.51", 443)
    session.auth_key = AuthKey(b"\x01" * 256)
    return session.save()


def test_export_telethon_session(client, db, vault, tmp_path):
    login(client)
    account_id = repo.create_account(db, "+79990000077")
    repo.mark_ready(
        db, account_id, vault,
        session=_sample_session(), dc_id=2,
        profile={"id": 77, "username": "exporter", "first_name": None, "last_name": None},
    )

    page = client.get(f"/accounts/{account_id}")
    assert f'href="/accounts/{account_id}/edit#export"' in page.text
    edit = client.get(f"/accounts/{account_id}/edit")
    assert 'id="export"' in edit.text
    assert "Скачать .session" in edit.text

    response = client.post(
        f"/accounts/{account_id}/session", data={"csrf": csrf(client)}
    )
    assert response.status_code == 200
    assert response.headers["content-type"] == "application/octet-stream"
    disposition = response.headers["content-disposition"]
    assert "attachment" in disposition and "exporter.session" in disposition
    assert response.content[:16] == b"SQLite format 3\x00"

    from core.telethon_port import string_session_from_sqlite

    target = tmp_path / "exported.session"
    target.write_bytes(response.content)
    assert string_session_from_sqlite(target) == _sample_session()


def test_export_session_requires_csrf(client, db, vault):
    login(client)
    account_id = repo.create_account(db, "+79990000078")
    repo.mark_ready(
        db, account_id, vault, session=_sample_session(), dc_id=2,
        profile={"id": 78, "username": "nocsrf", "first_name": None, "last_name": None},
    )
    response = client.post(f"/accounts/{account_id}/session", data={})
    assert response.status_code == 400


def test_wrong_code_shows_error(client):
    login(client)
    response = client.post(
        "/accounts/new", data={"phone": "+79990000002", "csrf": csrf(client)}
    )
    account_id = int(response.headers["location"].rsplit("/", 1)[1])
    response = client.post(
        f"/accounts/{account_id}/code", data={"code": "00000", "csrf": csrf(client)}
    )
    assert response.status_code == 400
    assert "неверный" in response.text.lower()


def test_delete_requires_confirmation(client, db):
    login(client)
    response = client.post(
        "/accounts/new", data={"phone": "+79990000003", "csrf": csrf(client)}
    )
    account_id = int(response.headers["location"].rsplit("/", 1)[1])

    bad = client.post(
        f"/accounts/{account_id}/delete",
        data={"confirm": "нет", "csrf": csrf(client)},
    )
    assert bad.status_code == 400
    assert repo.get_account(db.conn, account_id)["deleted_at"] is None

    ok = client.post(
        f"/accounts/{account_id}/delete",
        data={"confirm": "+79990000003", "csrf": csrf(client)},
    )
    assert ok.status_code == 303
    assert repo.get_account(db.conn, account_id) is None
    assert repo.list_accounts(db.conn) == []
    tomb = db.conn.execute(
        "SELECT account_id FROM account_tombstones WHERE account_id = ?", (account_id,)
    ).fetchone()
    assert tomb is not None
    # после полного стирания тот же номер можно добавить заново
    assert repo.create_account(db, "+79990000003") != account_id


# --- папки ----------------------------------------------------------


def test_folder_create_and_cycle_protection(client):
    login(client)
    client.post("/folders", data={"name": "Работа", "csrf": csrf(client)})
    client.post("/folders", data={"name": "Клиенты", "parent_id": 1, "csrf": csrf(client)})

    page = client.get("/folders")
    assert "Работа" in page.text and "Клиенты" in page.text

    cycle = client.post(
        "/folders/1/move", data={"parent_id": 2, "csrf": csrf(client)}
    )
    assert cycle.status_code == 400
    assert "поддерев" in cycle.text.lower()


def test_status_endpoint(client):
    login(client)
    data = client.get("/api/status").json()
    assert data["core"] == "ok"
    assert data["net"] == "direct"


def test_healthz_without_auth(client):
    assert client.get("/healthz").status_code == 200


# --- синхронизация --------------------------------------------------


def test_sync_button_updates_profile(db, vault, tmp_path):
    account_id = repo.create_account(db, "+79990000010")
    repo.mark_ready(
        db, account_id, vault,
        session="session", dc_id=2,
        profile={"id": 7, "username": "old", "first_name": "Old", "last_name": None},
    )
    handler = SyncJobHandler(db, vault, lambda session, account_id=None: FakePort())
    service = SyncService(
        db, Worker(db, {"sync": handler}), interval=1800, jitter=0
    )
    settings = make_settings(tmp_path, api_id=1, api_hash="hash")
    app = create_app(
        settings, db, vault, AuthService(db, vault, FakePort), sync=service
    )
    client = TestClient(app, base_url="http://127.0.0.1:8081", follow_redirects=False)
    login(client)

    page = client.get(f"/accounts/{account_id}")
    assert "Синхронизировать профиль" in page.text

    response = client.post(
        f"/accounts/{account_id}/sync", data={"csrf": csrf(client)}
    )
    assert response.status_code == 200
    assert "Профиль обновлён" in response.text
    row = repo.get_account(db.conn, account_id)
    assert row["username"] == "tester"
    assert row["synced_at"] is not None


def test_sync_hidden_without_api(client, db, vault):
    account_id = repo.create_account(db, "+79990000011")
    repo.mark_ready(
        db, account_id, vault, session="s", dc_id=2, profile={"id": 8}
    )
    login(client)

    page = client.get(f"/accounts/{account_id}")
    assert "Синхронизировать профиль" not in page.text


def test_spam_button_checks_limits(db, vault, tmp_path):
    account_id = repo.create_account(db, "+79990000012")
    repo.mark_ready(
        db, account_id, vault, session="s", dc_id=2, profile={"id": 9}
    )
    handler = SpamBotHandler(db, vault, lambda session, account_id=None: FakePort())
    service = SyncService(
        db, Worker(db, {"spambot_check": handler}), interval=1800, jitter=0
    )
    settings = make_settings(tmp_path, api_id=1, api_hash="hash")
    app = create_app(
        settings, db, vault, AuthService(db, vault, FakePort), sync=service
    )
    client = TestClient(app, base_url="http://127.0.0.1:8081", follow_redirects=False)
    login(client)

    page = client.get(f"/accounts/{account_id}")
    assert "Проверить у @SpamBot" in page.text

    response = client.post(
        f"/accounts/{account_id}/spam", data={"csrf": csrf(client)}
    )
    assert response.status_code == 200
    assert "Ответ @SpamBot сохранён" in response.text
    row = repo.get_account(db.conn, account_id)
    assert row["spam_state"] == "free"


# --- коды из служебного чата -----------------------------------------


class NoCodePort(FakePort):
    def __init__(self) -> None:
        super().__init__()
        self.messages = []


def codes_client(db, vault, tmp_path, port=None):
    port = port or FakePort()
    handler = CodeHandler(db, vault, lambda session, account_id=None: port)
    service = CodeService(db, Worker(db, {"codes_fetch": handler}))
    settings = make_settings(tmp_path, api_id=1, api_hash="hash")
    app = create_app(
        settings, db, vault, AuthService(db, vault, FakePort), codes=service
    )
    client = TestClient(app, base_url="http://127.0.0.1:8081", follow_redirects=False)
    login(client)
    return client, port


def test_code_button_returns_code(db, vault, tmp_path, ready_account):
    client, _ = codes_client(db, vault, tmp_path)

    page = client.get(f"/accounts/{ready_account}")
    assert "Получить код" in page.text

    response = client.post(
        f"/accounts/{ready_account}/codes", data={"csrf": csrf(client)}
    )

    assert response.status_code == 200
    assert "Код: 52989" in response.text
    assert "2026-10-16T15:42:03Z" in response.text


def test_code_button_reports_missing_code(db, vault, tmp_path, ready_account):
    client, _ = codes_client(db, vault, tmp_path, NoCodePort())

    response = client.post(
        f"/accounts/{ready_account}/codes", data={"csrf": csrf(client)}
    )

    assert response.status_code == 200
    assert "Код не найден в последних 5 сообщениях" in response.text


def test_code_button_hidden_without_api(client, db, vault):
    account_id = repo.create_account(db, "+79990000013")
    repo.mark_ready(
        db, account_id, vault, session="s", dc_id=2, profile={"id": 10}
    )
    login(client)

    page = client.get(f"/accounts/{account_id}")

    assert "Получить код" not in page.text


# --- аватар и кастомизация -------------------------------------------


class NoPhotoPort(FakePort):
    def __init__(self) -> None:
        super().__init__()
        self.photo = False


class RevokedAvatarPort(FakePort):
    """Сессия отозвана: профиль и фото недоступны."""

    async def download_profile_photo(self, path: str) -> bool:
        from core.errors import SessionInvalidError

        raise SessionInvalidError("сессия отозвана")


def avatar_client(db, vault, tmp_path, port=None):
    port = port or FakePort()
    store = AvatarStore(tmp_path / "avatars")
    handler = AvatarHandler(db, vault, lambda session, account_id=None: port, store)
    service = AvatarService(db, Worker(db, {"avatar_update": handler}))
    settings = make_settings(tmp_path, api_id=1, api_hash="hash")
    app = create_app(
        settings, db, vault, AuthService(db, vault, FakePort),
        avatars=service, avatar_store=store,
    )
    client = TestClient(app, base_url="http://127.0.0.1:8081", follow_redirects=False)
    login(client)
    return client, port, store


def test_avatar_refresh_and_serve(db, vault, tmp_path, ready_account):
    client, port, store = avatar_client(db, vault, tmp_path)

    page = client.get(f"/accounts/{ready_account}")
    assert "Обновить фото" in page.text
    assert 'class="avatar placeholder"' in page.text

    response = client.post(
        f"/accounts/{ready_account}/avatar", data={"csrf": csrf(client)}
    )

    assert response.status_code == 200
    assert "Фото профиля обновлено" in response.text
    assert port.avatar_calls == 1
    path = store.path_for(ready_account)
    assert path.is_file()
    assert repo.get_account(db.conn, ready_account)["avatar_path"] == str(path)

    image = client.get(f"/accounts/{ready_account}/avatar")
    assert image.status_code == 200
    assert image.content == b"fake-jpeg"


def test_avatar_is_normalized_but_unknown_image_is_kept(tmp_path):
    pytest.importorskip("PIL")
    from PIL import Image

    from core.avatars import _normalize_avatar

    path = tmp_path / "big.jpg"
    Image.new("RGB", (1600, 1200), "red").save(path, "JPEG")
    _normalize_avatar(path)
    with Image.open(path) as image:
        assert image.size[0] <= 512 and image.size[1] <= 512
        assert image.mode == "RGB"

    path.write_bytes(b"not-an-image")
    _normalize_avatar(path)
    assert path.read_bytes() == b"not-an-image"


def test_avatar_missing_photo_clears_path(db, vault, tmp_path, ready_account):
    client, _, store = avatar_client(db, vault, tmp_path, NoPhotoPort())

    response = client.post(
        f"/accounts/{ready_account}/avatar", data={"csrf": csrf(client)}
    )

    assert response.status_code == 200
    assert "У аккаунта нет фото профиля" in response.text
    assert repo.get_account(db.conn, ready_account)["avatar_path"] is None
    assert not store.path_for(ready_account).exists()
    assert client.get(f"/accounts/{ready_account}/avatar").status_code == 404


def test_revoked_session_gets_ghost_avatar(db, vault, tmp_path, ready_account):
    client, _, store = avatar_client(db, vault, tmp_path, RevokedAvatarPort())

    client.post(f"/accounts/{ready_account}/avatar", data={"csrf": csrf(client)})

    row = repo.get_account(db.conn, ready_account)
    assert row["auth_state"] == repo.ERROR
    assert repo.is_fallback_avatar(row["avatar_path"])
    assert not store.path_for(ready_account).exists()

    image = client.get(f"/accounts/{ready_account}/avatar")
    assert image.status_code == 200
    assert image.headers["content-type"] == "image/png"
    assert image.content.startswith(b"\x89PNG")

    page = client.get(f"/accounts/{ready_account}")
    assert f'src="/accounts/{ready_account}/avatar' in page.text
    assert 'class="avatar placeholder"' not in page.text


def test_ghost_avatar_survives_profile_without_photo(db, vault, tmp_path, ready_account):
    client, _, store = avatar_client(db, vault, tmp_path, NoPhotoPort())
    repo.set_avatar_fallback(db.conn, ready_account)

    response = client.post(
        f"/accounts/{ready_account}/avatar", data={"csrf": csrf(client)}
    )

    assert "У аккаунта нет фото профиля" in response.text
    row = repo.get_account(db.conn, ready_account)
    assert repo.is_fallback_avatar(row["avatar_path"])
    assert not store.path_for(ready_account).exists()
    assert client.get(f"/accounts/{ready_account}/avatar").status_code == 200


def test_real_avatar_replaces_ghost(db, vault, tmp_path, ready_account):
    client, _, store = avatar_client(db, vault, tmp_path)
    repo.set_avatar_fallback(db.conn, ready_account)

    client.post(f"/accounts/{ready_account}/avatar", data={"csrf": csrf(client)})

    row = repo.get_account(db.conn, ready_account)
    assert row["avatar_path"] == str(store.path_for(ready_account))
    assert client.get(f"/accounts/{ready_account}/avatar").content == b"fake-jpeg"


def test_stale_avatar_path_is_served_from_current_store(db, vault, tmp_path, ready_account):
    client, _, store = avatar_client(db, vault, tmp_path)
    store.root.mkdir(parents=True, exist_ok=True)
    store.path_for(ready_account).write_bytes(b"moved-jpeg")
    repo.set_avatar(db.conn, ready_account, "/sdcard/holder/database/avatars/1.jpg")

    image = client.get(f"/accounts/{ready_account}/avatar")

    assert image.status_code == 200
    assert image.content == b"moved-jpeg"


def test_avatar_paths_are_repaired_after_move(db, tmp_path):
    account_id = repo.create_account(db, "+79990000031")
    store = AvatarStore(tmp_path / "avatars")
    store.root.mkdir(parents=True)
    store.path_for(account_id).write_bytes(b"moved-jpeg")
    repo.set_avatar(db.conn, account_id, "/sdcard/holder/database/avatars/31.jpg")

    assert repair_paths(db, store) == 1
    assert repo.get_account(db.conn, account_id)["avatar_path"] == str(
        store.path_for(account_id)
    )

    repo.set_avatar(db.conn, account_id, "/nowhere/avatars/31.jpg")
    store.path_for(account_id).unlink()

    assert repair_paths(db, store) == 1
    assert repo.get_account(db.conn, account_id)["avatar_path"] is None


def test_repair_keeps_ghost_marker(db, tmp_path):
    account_id = repo.create_account(db, "+79990000032")
    store = AvatarStore(tmp_path / "avatars")
    repo.set_avatar_fallback(db.conn, account_id)

    assert repair_paths(db, store) == 0
    assert repo.is_fallback_avatar(repo.get_account(db.conn, account_id)["avatar_path"])


def test_customization_updates_card_and_list(client, db):
    account_id = repo.create_account(db, "+79990000030")
    login(client)

    response = client.post(
        f"/accounts/{account_id}/customize",
        data={
            "csrf": csrf(client),
            "custom_name": "Аккаунт для рассылок",
            "custom_emoji": "🤖",
            "custom_tag": "Рисковый",
            "custom_color": "#ef6b6b",
            "custom_note": "Не трогать до пятницы",
        },
    )

    assert response.status_code == 200
    assert "Отображение сохранено" in response.text
    assert "Аккаунт для рассылок" in response.text
    assert "Не трогать до пятницы" in response.text
    row = repo.get_account(db.conn, account_id)
    assert row["custom_name"] == "Аккаунт для рассылок"
    assert row["custom_color"] == "#ef6b6b"

    listing = client.get("/accounts")
    assert "Аккаунт для рассылок" in listing.text
    assert "Рисковый" in listing.text
    assert "#ef6b6b" in listing.text


def test_customization_rejects_bad_color(client, db):
    account_id = repo.create_account(db, "+79990000031")
    login(client)

    response = client.post(
        f"/accounts/{account_id}/customize",
        data={
            "csrf": csrf(client),
            "custom_name": "",
            "custom_color": "red; background: url(javascript:1)",
        },
    )

    assert response.status_code == 400
    assert "#rrggbb" in response.text
    assert repo.get_account(db.conn, account_id)["custom_color"] is None


# --- проверка сети при старте -----------------------------------------


class StartupNetwork:
    def __init__(self) -> None:
        self.calls = 0

    async def check(self) -> PreflightResult:
        self.calls += 1
        return PreflightResult(True, "direct", ())


def test_startup_runs_network_preflight(db, vault, tmp_path):
    network = StartupNetwork()
    app = create_app(
        make_settings(tmp_path), db, vault,
        AuthService(db, vault, FakePort), network=network,
    )

    with TestClient(app, base_url="http://127.0.0.1:8081") as client:
        assert client.get("/healthz").status_code == 200
        for _ in range(50):
            if network.calls:
                break
            time.sleep(0.01)

    assert network.calls == 1


# --- настройки сети ---------------------------------------------------


def settings_client(db, vault, tmp_path):
    network = NetworkService(db, ProxyConfig(MODE_DIRECT))
    settings = make_settings(tmp_path)
    app = create_app(
        settings, db, vault, AuthService(db, vault, FakePort), network=network
    )
    client = TestClient(app, base_url="http://127.0.0.1:8081", follow_redirects=False)
    login(client)
    return client, network


def test_settings_page_shows_modes(db, vault, tmp_path):
    client, _ = settings_client(db, vault, tmp_path)

    page = client.get("/settings")

    assert page.status_code == 200
    assert "Настройки" in page.text
    assert "Через tun0" in page.text
    assert "MTProto" in page.text


def test_settings_saves_tun0(db, vault, tmp_path):
    client, network = settings_client(db, vault, tmp_path)

    response = client.post(
        "/settings/network", data={"csrf": csrf(client), "mode": "tun0"}
    )

    assert response.status_code == 200
    assert "Режим сохранён" in response.text
    assert network.config.mode == "tun0"


def test_settings_saves_mtproxy_link(db, vault, tmp_path):
    client, network = settings_client(db, vault, tmp_path)
    secret = "0123456789abcdef0123456789abcdef"

    response = client.post(
        "/settings/network",
        data={
            "csrf": csrf(client),
            "mode": "mtproxy",
            "link": f"tg://proxy?server=127.0.0.1&port=1080&secret=dd{secret}",
        },
    )

    assert response.status_code == 200
    assert network.config.mode == "mtproxy"
    assert network.config.secret == secret
    assert secret not in response.text


def test_settings_rejects_bad_mode(db, vault, tmp_path):
    client, network = settings_client(db, vault, tmp_path)

    response = client.post(
        "/settings/network", data={"csrf": csrf(client), "mode": "smoke-signal"}
    )

    assert response.status_code == 400
    assert network.config.mode == MODE_DIRECT


def test_settings_check_runs_preflight(db, vault, tmp_path, monkeypatch):
    client, network = settings_client(db, vault, tmp_path)

    async def fake_check():
        return PreflightResult(
            True, "direct",
            (Check("DNS api.telegram.org", True, "адресов: 2"),
             Check("MTProto", True, "DC 2")),
            seconds=0.2,
        )

    monkeypatch.setattr(network, "check", fake_check)
    response = client.post(
        "/settings/network/check", data={"csrf": csrf(client)}
    )

    assert response.status_code == 200
    assert "Соединение работает" in response.text
    assert "MTProto" in response.text


# --- папки аккаунтов -------------------------------------------------


def test_accounts_filtered_by_folder(client, db):
    folder_id = folder_repo.create_folder(db, "Работа")
    inside = repo.create_account(db, "+79990000021")
    repo.create_account(db, "+79990000022")
    assignment_repo.assign(db, inside, folder_id)
    login(client)

    page = client.get(f"/accounts?folder={folder_id}")

    assert page.status_code == 200
    assert "Работа" in page.text
    assert "+79990000021" in page.text
    assert "+79990000022" not in page.text


def test_unknown_folder_filter_404(client):
    login(client)

    assert client.get("/accounts?folder=999").status_code == 404


def test_assign_and_remove_from_account_card(client, db):
    folder_id = folder_repo.create_folder(db, "Работа")
    other_id = folder_repo.create_folder(db, "Клиенты")
    account_id = repo.create_account(db, "+79990000023")
    login(client)

    page = client.get(f"/accounts/{account_id}/edit")
    assert "Аккаунт пока не в папке" in page.text

    added = client.post(
        f"/accounts/{account_id}/folders",
        data={"csrf": csrf(client), "folder_id": str(folder_id)},
    )
    assert added.status_code == 200
    assert "Папка изменена" in added.text
    assert assignment_repo.folder_ids(db.conn, account_id) == {folder_id}

    again = client.post(
        f"/accounts/{account_id}/folders",
        data={"csrf": csrf(client), "folder_id": str(folder_id)},
    )
    assert "уже в этой папке" in again.text

    moved = client.post(
        f"/accounts/{account_id}/folders",
        data={"csrf": csrf(client), "folder_id": str(other_id)},
    )
    assert "Папка изменена" in moved.text
    assert "Переместить" in moved.text
    assert assignment_repo.folder_ids(db.conn, account_id) == {other_id}

    removed = client.post(
        f"/accounts/{account_id}/folders/{other_id}/delete",
        data={"csrf": csrf(client)},
    )
    assert removed.status_code == 200
    assert "Аккаунт убран из папки" in removed.text
    assert assignment_repo.folder_ids(db.conn, account_id) == set()


def test_assign_without_folder_choice_is_rejected(client, db):
    account_id = repo.create_account(db, "+79990000024")
    login(client)

    response = client.post(
        f"/accounts/{account_id}/folders",
        data={"csrf": csrf(client), "folder_id": ""},
    )

    assert response.status_code == 400
    assert "выберите папку" in response.text


def test_folders_page_shows_account_count(client, db):
    folder_id = folder_repo.create_folder(db, "Работа")
    account_id = repo.create_account(db, "+79990000025")
    assignment_repo.assign(db, account_id, folder_id)
    login(client)

    page = client.get("/folders")

    assert page.status_code == 200
    assert f'data-fold-toggle="{folder_id}"' in page.text
    assert '<span class="count">1</span>' in page.text
    # аккаунт лежит внутри выдвижного списка, а не за редиректом на «Аккаунты»
    drawer = page.text.split(f'id="drawer-{folder_id}"', 1)[1]
    assert f'href="/accounts/{account_id}"' in drawer


def test_folder_emoji_created_through_form(client, db):
    login(client)
    response = client.post(
        "/folders",
        data={"csrf": csrf(client), "name": "Работа", "emoji": "💼"},
    )

    assert response.status_code == 303
    folder = folder_repo.tree(db.conn)[0]
    assert folder["emoji"] == "💼"
    page = client.get("/folders")
    assert "💼" in page.text
    filtered = client.get(f"/accounts?folder={folder['id']}")
    assert "💼 Работа" in filtered.text


# --- отправка сообщения ----------------------------------------------


class UnknownPort(FakePort):
    async def send_message(self, target, text, *, file_path=None, parse_mode=None):
        raise UnknownOutcome("связь оборвалась")


class RefusingPort(FakePort):
    async def send_message(self, target, text, *, file_path=None, parse_mode=None):
        raise SendError("в этот чат нельзя писать")


def send_client(db, vault, tmp_path, port=None, **overrides):
    port = port or FakePort()
    handler = SendHandler(db, vault, lambda session, account_id=None: port)
    service = SendService(
        db, Worker(db, {"send_text": handler, "send_media": handler})
    )
    settings = make_settings(
        tmp_path, api_id=1, api_hash="hash", **overrides
    )
    app = create_app(
        settings, db, vault, AuthService(db, vault, lambda: port), send=service
    )
    client = TestClient(app, base_url="http://127.0.0.1:8081", follow_redirects=False)
    login(client)
    return client, port


def test_send_page_available_with_api(db, vault, tmp_path, ready_account):
    client, _ = send_client(db, vault, tmp_path)

    page = client.get("/send")

    assert page.status_code == 200
    assert "Отправка сообщения" in page.text
    assert "+79991234567" in page.text
    assert "Отправить" in page.text


def test_send_page_prefills_account_from_query(db, vault, tmp_path, ready_account):
    client, _ = send_client(db, vault, tmp_path)

    page = client.get(f"/send?account={ready_account}")

    assert page.status_code == 200
    assert f'value="{ready_account}" selected' in page.text


def test_send_text_success(db, vault, tmp_path, ready_account):
    client, port = send_client(db, vault, tmp_path)

    response = client.post(
        "/send",
        data={
            "csrf": csrf(client),
            "account_id": str(ready_account),
            "target": "@durov",
            "text": "привет",
        },
    )

    assert response.status_code == 200
    assert "Отправлено: @durov, сообщение 101" in response.text
    assert "@durov" in response.text
    assert port.sent == [("@durov", "привет", None)]


def test_send_by_numeric_id_with_html(db, vault, tmp_path, ready_account):
    client, port = send_client(db, vault, tmp_path)

    response = client.post(
        "/send",
        data={
            "csrf": csrf(client),
            "account_id": str(ready_account),
            "target": "123456789",
            "text": "<b>привет</b>",
            "format": "html",
        },
    )

    assert response.status_code == 200
    assert "Отправлено: 123456789" in response.text
    assert port.sent == [(123456789, "<b>привет</b>", None)]
    assert port.modes == ["html"]


def test_send_file_success(db, vault, tmp_path, ready_account):
    client, port = send_client(db, vault, tmp_path)

    response = client.post(
        "/send",
        data={
            "csrf": csrf(client),
            "account_id": str(ready_account),
            "target": "durov",
            "text": "подпись",
        },
        files={"file": ("note.txt", b"hello", "text/plain")},
    )

    assert response.status_code == 200
    assert "Отправлено: @durov" in response.text
    assert "Документ: .txt" in response.text
    assert port.sent[0][0] == "@durov"
    assert port.sent[0][1] == "подпись"
    assert port.sent[0][2].endswith("note.txt")
    row = db.conn.execute("SELECT kind FROM jobs ORDER BY id DESC LIMIT 1").fetchone()
    assert row["kind"] == "send_media"
    assert list((tmp_path / "uploads").iterdir()) == []


def test_send_unknown_outcome_warns(db, vault, tmp_path, ready_account):
    client, _ = send_client(db, vault, tmp_path, UnknownPort())

    response = client.post(
        "/send",
        data={
            "csrf": csrf(client),
            "account_id": str(ready_account),
            "target": "@durov",
            "text": "привет",
        },
    )

    assert response.status_code == 200
    assert "Исход неизвестен" in response.text
    assert "автоматического повтора нет" in response.text


def test_send_failure_shows_reason(db, vault, tmp_path, ready_account):
    client, _ = send_client(db, vault, tmp_path, RefusingPort())

    response = client.post(
        "/send",
        data={
            "csrf": csrf(client),
            "account_id": str(ready_account),
            "target": "@durov",
            "text": "привет",
        },
    )

    assert response.status_code == 200
    assert "Не отправлено: в этот чат нельзя писать" in response.text


def test_send_rejects_invite_link(db, vault, tmp_path, ready_account):
    client, port = send_client(db, vault, tmp_path)

    response = client.post(
        "/send",
        data={
            "csrf": csrf(client),
            "account_id": str(ready_account),
            "target": "t.me/joinchat/AAAA",
            "text": "привет",
        },
    )

    assert response.status_code == 400
    assert "ссылка-приглашение" in response.text
    assert port.sent == []


def test_send_without_api_is_closed(client, db, vault, ready_account):
    login(client)

    page = client.get("/send")
    assert page.status_code == 200
    assert "Отправка недоступна" in page.text

    response = client.post(
        "/send",
        data={"csrf": csrf(client), "account_id": str(ready_account),
              "target": "@durov", "text": "привет"},
    )
    assert response.status_code == 409


def test_send_body_limit_blocks_oversize_file(db, vault, tmp_path, ready_account):
    client, port = send_client(db, vault, tmp_path, upload_mb=1)

    response = client.post(
        "/send",
        data={
            "csrf": csrf(client),
            "account_id": str(ready_account),
            "target": "@durov",
            "text": "привет",
        },
        files={
            "file": (
                "big.bin",
                b"x" * (1024 * 1024 + 100 * 1024),
                "application/octet-stream",
            )
        },
    )

    assert response.status_code == 413
    assert port.sent == []


# --- поиск, массовый перенос, редактирование папки -------------------


def test_accounts_search_filters_list(client, db):
    repo.create_account(db, "+12025550111")
    repo.create_account(db, "+79990000031")
    login(client)

    page = client.get("/accounts?q=%2B1")

    assert page.status_code == 200
    assert "+12025550111" in page.text
    assert "+79990000031" not in page.text
    assert "Найдено: 1 из 2" in page.text
    assert "Ничего не найдено" in client.get("/accounts?q=zzz").text


def test_accounts_without_folder_filter(client, db):
    folder_id = folder_repo.create_folder(db, "Работа")
    filed = repo.create_account(db, "+79990000032")
    repo.create_account(db, "+79990000033")
    assignment_repo.assign(db, filed, folder_id)
    login(client)

    page = client.get("/accounts?folder=none")

    assert "+79990000033" in page.text
    assert "+79990000032" not in page.text


def test_bulk_move_and_clear(client, db):
    folder_id = folder_repo.create_folder(db, "Работа")
    first = repo.create_account(db, "+79990000034")
    second = repo.create_account(db, "+79990000035")
    login(client)

    moved = client.post(
        "/accounts/bulk",
        data={"csrf": csrf(client), "account_ids": [str(first), str(second)],
              "folder_id": str(folder_id)},
        follow_redirects=False,
    )
    assert moved.status_code == 303 and "moved=2" in moved.headers["location"]
    assert assignment_repo.folder_ids(db.conn, first) == {folder_id}

    cleared = client.post(
        "/accounts/bulk",
        data={"csrf": csrf(client), "account_ids": [str(first)], "folder_id": "none"},
        follow_redirects=False,
    )
    assert cleared.status_code == 303
    assert assignment_repo.folder_ids(db.conn, first) == set()
    assert assignment_repo.folder_ids(db.conn, second) == {folder_id}


def test_bulk_requires_selection_folder_and_csrf(client, db):
    folder_id = folder_repo.create_folder(db, "Работа")
    account_id = repo.create_account(db, "+79990000036")
    login(client)

    no_ids = client.post("/accounts/bulk", data={"csrf": csrf(client), "folder_id": str(folder_id)})
    no_folder = client.post(
        "/accounts/bulk", data={"csrf": csrf(client), "account_ids": [str(account_id)]}
    )
    no_csrf = client.post(
        "/accounts/bulk", data={"account_ids": [str(account_id)], "folder_id": str(folder_id)}
    )

    assert no_ids.status_code == 400 and "выберите аккаунты" in no_ids.text
    assert no_folder.status_code == 400 and "выберите папку" in no_folder.text
    assert no_csrf.status_code == 400
    assert assignment_repo.folder_ids(db.conn, account_id) == set()


def test_folder_edit_route_changes_everything_at_once(client, db):
    root = folder_repo.create_folder(db, "Работа")
    other = folder_repo.create_folder(db, "Клиенты")
    login(client)

    done = client.post(
        f"/folders/{other}/edit",
        data={"csrf": csrf(client), "name": "Клиенты 2026", "emoji": "📁", "parent_id": str(root)},
        follow_redirects=False,
    )
    assert done.status_code == 303
    row = folder_repo.get_folder(db.conn, other)
    assert (row["name"], row["emoji"], row["parent_id"]) == ("Клиенты 2026", "📁", root)

    cycle = client.post(
        f"/folders/{root}/edit",
        data={"csrf": csrf(client), "name": "Работа", "emoji": "", "parent_id": str(other)},
    )
    assert cycle.status_code == 400


# --- дашборд, синхронизация, SPA-страницы, бренд ----------------------


def test_dashboard_preview_is_exactly_five_with_remainder(client, db):
    for index in range(8):
        repo.create_account(db, f"+7999000010{index}")
    login(client)

    page = client.get("/").text

    assert "Требуют внимания" in page
    assert page.count("data-acc-badge=") == 5
    assert "Все аккаунты (8)" in page


def test_dashboard_has_no_remainder_for_five_or_fewer(client, db):
    for index in range(5):
        repo.create_account(db, f"+7999000020{index}")
    login(client)

    page = client.get("/").text

    assert page.count("data-acc-badge=") == 5
    assert "Все аккаунты" not in page


def test_dashboard_cards_are_glass_and_brand_is_replaced(client):
    login(client)
    page = client.get("/").text
    assert page.count('class="card glass"') == 5
    assert "Holder Sfera" in page
    assert "Держатель" not in page


def test_sync_run_returns_json_for_fetch_and_redirect_for_forms(client):
    login(client)
    token = csrf(client)

    plain = client.post("/sync/run", data={"csrf": token}, follow_redirects=False)
    ajax = client.post(
        "/sync/run", data={"csrf": token},
        headers={"X-Requested-With": "fetch", "Accept": "application/json"},
        follow_redirects=False,
    )

    # без Telegram API синхронизации нет: форма получает ошибку, fetch читаемый JSON
    assert plain.status_code in {303, 409}
    assert ajax.status_code in {202, 409}
    assert ajax.headers["content-type"].startswith("application/json")
    assert "ok" in ajax.json()


def test_api_status_reports_sync_and_account_states(client, db):
    account_id = repo.create_account(db, "+79990000300")
    login(client)

    data = client.get("/api/status").json()

    assert data["account_states"][str(account_id)] == "unauthorized"
    assert data["account_badges"][str(account_id)] == {"status": "unauthorized", "quarantine": False, "label": "не авторизован"}
    assert {"busy", "next_run_at", "last_ok", "last_failed", "available"} <= set(data["sync"])


def test_pages_are_spa_ready(client):
    login(client)
    page = client.get("/settings").text
    assert 'data-layout="app"' in page and 'data-page="settings"' in page
    assert 'id="nav"' in page and 'class="nav-ink"' in page
    assert 'class="panel"' in page
    assert "Интерфейсы и маршрут" in page


def test_login_page_has_brand_and_own_layout(client):
    page = client.get("/login").text
    assert 'data-layout="login"' in page
    assert "Holder Sfera" in page


def test_folders_page_has_default_folder_and_drawers(client, db):
    own = repo.create_account(db, "+79990000301")
    loose = repo.create_account(db, "+79990000302")
    folder_id = folder_repo.create_folder(db, "Мои аккаунты")
    assignment_repo.assign(db, own, folder_id)
    login(client)

    page = client.get("/folders").text

    assert 'data-fold-toggle="none"' in page and "Без папки" in page
    assert f'href="/accounts/{loose}"' in page.split('id="drawer-none"', 1)[1].split('id="drawer-', 2)[0]
    assert "Мои аккаунты" in page


# --- карточки, шторка, целостность, перенос, сессии, карта ------------


def test_view_switch_is_post_with_csrf_and_persists(client, db):
    repo.create_account(db, "+79990000501")
    login(client)
    assert 'class="cards"' not in client.get("/accounts").text  # по умолчанию таблица

    bad = client.post("/accounts/view", data={"view": "cards"})
    assert bad.status_code == 400

    ok = client.post("/accounts/view", data={"csrf": csrf(client), "view": "cards", "q": "+7"})
    assert ok.status_code == 303 and "q=" in ok.headers["location"]
    page = client.get("/accounts").text
    assert 'class="cards"' in page and 'aria-pressed="true">Карточки' in page

    client.post("/accounts/view", data={"csrf": csrf(client), "view": "nonsense"})
    assert 'class="cards"' in client.get("/accounts").text  # неверное значение игнорируется
    client.post("/accounts/view", data={"csrf": csrf(client), "view": "table"})
    assert 'class="cards"' not in client.get("/accounts").text


def test_cards_show_custom_fields_mask_phone_and_link(client, db):
    account_id = repo.create_account(db, "+79990000502")
    repo.set_customization(db.conn, account_id, name="Склад", emoji="📦", tag="опт", color="#112233", note="н")
    other = repo.create_account(db, "+79990000503")
    db.conn.execute("UPDATE accounts SET custom_color = 'red' WHERE id = ?", (other,))  # битое значение в базе
    login(client)
    client.post("/accounts/view", data={"csrf": csrf(client), "view": "cards"})

    page = client.get("/accounts").text

    assert f'href="/accounts/{account_id}"' in page            # без JS карточка это ссылка
    assert "Склад" in page and "📦" in page and "опт" in page
    assert "--c: #112233" in page
    assert "--c: red" not in page                              # неверный цвет игнорируется
    assert "+7 ••• 0503" in page                               # без имени показывается маска
    assert page.count("+79990000502") == 0 and page.count("+79990000503") == 0                     # полный номер в карточках не светится
    assert 'id="sheet"' in page and 'class="card-data"' in page


def test_cards_work_with_empty_list_and_search(client, db):
    login(client)
    client.post("/accounts/view", data={"csrf": csrf(client), "view": "cards"})
    assert "Пока ни одного аккаунта" in client.get("/accounts").text
    repo.create_account(db, "+12025550999")
    repo.create_account(db, "+79990000504")
    page = client.get("/accounts?q=%2B1").text
    assert "+1 ••• 0999" in page and "0504" not in page


def test_integrity_banner_and_ack(client):
    login(client)
    deps = client.app.state.deps
    assert "изменялся вне панели" not in client.get("/").text
    deps.integrity.ok, deps.integrity.hash = False, "abc123"
    page = client.get("/settings").text
    assert "Файл базы изменялся вне панели" in page and "/integrity/ack" in page
    assert client.post("/integrity/ack").status_code == 400  # CSRF
    done = client.post("/integrity/ack", data={"csrf": csrf(client)})
    assert done.status_code == 303
    assert "изменялся вне панели" not in client.get("/accounts").text
    deps.integrity.hash = "other-change"
    assert "изменялся вне панели" in client.get("/").text   # новое изменение, новая плашка


def test_login_page_has_no_integrity_banner(client):
    client.app.state.deps.integrity.ok = False
    assert "изменялся вне панели" not in client.get("/login").text


def test_export_and_import_through_settings(client, db):
    repo.create_account(db, "+79990000505")
    login(client)

    exported = client.post("/settings/export", data={"csrf": csrf(client)})
    assert exported.status_code == 200
    assert "Экспорт готов" in exported.text and "Аккаунтов: 1" in exported.text
    exports = list((db.path.parent / "Files" / "Panel").glob("holder-*.holder"))
    assert len(exports) == 1 and exports[0].name in client.get("/settings").text

    with exports[0].open("rb") as handle:
        merged = client.post("/settings/import", data={"csrf": csrf(client)},
                             files={"file": ("mine.holder", handle, "application/octet-stream")})
    assert "Найдены совпадения" in merged.text and 'name="policy" value="overwrite"' in merged.text
    import re as _re
    token = _re.search(r'name="pending" value="([0-9a-f]{32})"', merged.text).group(1)
    done = client.post("/settings/import/confirm", data={"csrf": csrf(client), "pending": token, "policy": "skip"})
    assert "Импорт завершён" in done.text and "Пропущено: 1" in done.text
    assert db.conn.execute("SELECT COUNT(*) FROM accounts").fetchone()[0] == 1
    assert not list((db.path.parent / "imports").glob("pending-*"))  # временный файл удалён

    junk = client.post("/settings/import", data={"csrf": csrf(client)},
                       files={"file": ("x.holder", b"not an archive at all", "application/octet-stream")})
    assert junk.status_code == 400 and 'class="modal err"' in junk.text
    assert "не архив Держателя" in junk.text
    assert db.conn.execute("SELECT COUNT(*) FROM accounts").fetchone()[0] == 1
    assert client.post("/settings/import", files={"file": ("x.holder", b"x")}).status_code == 400  # CSRF
    assert client.get("/settings/export").status_code == 303


def test_sessions_block_and_routes_without_api(client, db, vault):
    account_id = repo.create_account(db, "+79990000506")
    repo.mark_ready(db, account_id, vault, session="s", dc_id=2,
                    profile={"id": 77, "username": "u", "first_name": "A", "last_name": None})
    login(client)
    assert 'data-sessions=' not in client.get(f"/accounts/{account_id}").text  # API не настроен
    listing = client.get(f"/accounts/{account_id}/sessions")
    assert listing.status_code == 409 and listing.json()["ok"] is False
    revoke = client.post(f"/accounts/{account_id}/sessions/revoke", data={"csrf": csrf(client), "hash": "1"})
    assert revoke.status_code == 409
    assert client.post(f"/accounts/{account_id}/sessions/revoke", data={"hash": "1"}).status_code == 400
    assert client.get("/accounts/9999/sessions").status_code == 404


def test_dashboard_heat_map_has_one_cell_per_account(client, db, vault):
    ok_id = repo.create_account(db, "+79990000507")
    repo.mark_ready(db, ok_id, vault, session="s", dc_id=2,
                    profile={"id": 78, "username": "u", "first_name": "A", "last_name": None})
    bad = repo.create_account(db, "+79990000508")
    db.conn.execute("UPDATE accounts SET auth_state = 'ERROR' WHERE id = ?", (bad,))
    repo.create_account(db, "+79990000509")
    login(client)

    page = client.get("/").text

    assert page.count('class="cell lvl-') == 3 + 6          # 3 аккаунта и 6 значков легенды (с оранжевым)
    assert f'href="/accounts/{ok_id}"' in page and "lvl-ok" in page and "lvl-idle" in page
    assert "последняя проверка" in page
    assert "page-board{background" not in client.get("/static/style.css").text.replace(" ", "")


# --- конвертеры ------------------------------------------------------


def test_expert_page_renders_main_interface_layout(client):
    login(client)
    page = client.get("/expert")
    assert page.status_code == 200
    assert "<h1>Конвертеры</h1>" in page.text
    assert 'id="converter-grid"' in page.text
    assert 'id="converter-install-progress"' in page.text
    assert "expert-hero" not in page.text
    assert ">Конвертеры</a>" in page.text


def test_converter_catalog_lists_engines(client):
    login(client)
    response = client.get("/api/converters/catalog")
    assert response.status_code == 200
    data = response.json()
    ids = {row["id"] for row in data["converters"]}
    assert ids == {"holder-native", "tgconvertor", "opentele2", "android-teleporter"}
    assert data["selected_converter"] in ids


def test_converter_select_requires_csrf(client):
    login(client)
    denied = client.post("/api/converters/select", json={"converter_id": "holder-native"})
    assert denied.status_code == 403
    allowed = client.post(
        "/api/converters/select",
        json={"converter_id": "holder-native"},
        headers={"x-csrf-token": csrf(client)},
    )
    assert allowed.status_code == 200
    assert allowed.json()["selected_converter"] == "holder-native"


# --- экспорт через конвертеры ----------------------------------------


def test_export_dialog_offers_each_installed_converter(client):
    login(client)
    page = client.get("/accounts")

    assert page.status_code == 200
    assert 'data-export-format="opentele2"' in page.text
    assert 'data-export-format="converted"' in page.text
    assert 'id="export-engine"' in page.text
    assert "export-tdata-engine-opentele2" not in page.text


def test_converted_export_does_not_require_converter_selection(client):
    """Достаточно установленного движка: отдельное «выбрать» больше не нужно."""
    login(client)
    calls: dict[str, object] = {}

    class FakeManager:
        def converter_python(self, converter_id: str):
            calls["python"] = converter_id
            return None

        def converter_available(self, converter_id: str) -> bool:
            calls["available"] = converter_id
            return True

        def catalog(self):
            calls["catalog"] = True
            return {"selected_converter": "holder-native"}

    class FakeExports:
        async def start_converted(self, ids, **kwargs):
            calls["ids"] = ids
            calls["kwargs"] = kwargs
            return "job-42"

    client.app.state.converter_manager = FakeManager()
    client.app.state.deps = replace(client.app.state.deps, exports=FakeExports())

    response = client.post(
        "/api/accounts/export/converted",
        json={"account_ids": [7], "target_format": "gramjs"},
        headers={"x-csrf-token": csrf(client)},
    )

    assert response.status_code == 200
    assert response.json()["job_id"] == "job-42"
    assert calls["ids"] == [7]
    assert calls["kwargs"]["target_format"] == "gramjs"
    assert "catalog" not in calls


def test_converted_export_reports_missing_engine(client):
    login(client)

    class MissingManager:
        def converter_python(self, converter_id: str):
            return None

        def converter_available(self, converter_id: str) -> bool:
            return False

    client.app.state.converter_manager = MissingManager()
    client.app.state.deps = replace(client.app.state.deps, exports=object())

    response = client.post(
        "/api/accounts/export/converted",
        json={"account_ids": [7], "target_format": "pyrogram"},
        headers={"x-csrf-token": csrf(client)},
    )

    assert response.status_code == 409
    assert "TGConvertor" in response.json()["message"]


# --- тексты и время на страницах ---------------------------------------


def test_html_time_marks_time_and_open_http_warning():
    from types import SimpleNamespace

    from web.deps import html_time, open_http_warning

    assert str(html_time("2026-12-14T09:08:41.516Z")) == (
        '<time datetime="2026-12-14T09:08:41.516Z" data-t="rel">2026-12-14 09:08 UTC</time>'
    )
    assert str(html_time("2026-12-14T09:08:41.516Z", "abs")).startswith('<time datetime=')
    assert str(html_time("", "both")) == "—"
    assert open_http_warning(SimpleNamespace(host="0.0.0.0")) is True
    assert open_http_warning(SimpleNamespace(host="127.0.0.1")) is False
    assert open_http_warning(None) is False


def test_dashboard_events_are_human_readable(client, db):
    from core.events import log_event

    login(client)
    log_event(db.conn, "info", "panel_login", ip="127.0.0.1")
    log_event(db.conn, "info", "sync_paused", left=11640)
    log_event(db.conn, "warn", "job_failed", error="Telegram не вернул профиль")

    page = client.get("/").text

    assert "Вход в панель с 127.0.0.1" in page
    assert "осталось 3 ч 14 мин" in page
    assert "Задача не выполнена: Telegram не вернул профиль" in page
    assert ">panel_login<" not in page
    assert '<time datetime="' in page
    assert '<span class="lvl-dot info"' in page


def test_dashboard_uses_localized_statuses_and_network_card(client, db):
    repo.create_account(db, "+79990000701")
    login(client)

    page = client.get("/").text

    assert ">прямой<" in page
    assert "mtproxy" not in page
    assert "в порядке" in page and "не авторизован" in page
    assert "карантин — штриховка поверх статуса" in page
    assert "lvl-unknown" in page


def test_dashboard_problems_tile_keeps_call_to_action(client):
    from core.problems import ProblemsSummary

    class FakeProblems:
        def summary(self):
            return ProblemsSummary(
                total=3, critical=3, warning=0, severity="critical", label="Есть проблемы",
            )

    login(client)
    client.app.state.deps = replace(client.app.state.deps, problems=FakeProblems())

    page = client.get("/").text

    assert "критических: 3 · разобрать →" in page


def test_wallpaper_proxy_rejects_local_and_non_http(client):
    login(client)

    assert client.get("/api/theme/wallpaper?url=file:///etc/passwd").status_code == 400
    assert client.get("/api/theme/wallpaper?url=http://127.0.0.1:8081/").status_code == 400
    assert client.get("/api/theme/wallpaper?url=http://localhost/").status_code == 400
    assert client.get("/api/theme/wallpaper").status_code == 400


def test_wallpaper_html_resolver_finds_og_and_wallhaven():
    from web.routes.pages import _wallpaper_from_html

    page = '<meta property="og:image" content="/img/a.jpg">'
    assert _wallpaper_from_html("https://example.com/wall", page) == "https://example.com/img/a.jpg"
    wh = '<img id="wallpaper" src="https://w.wallhaven.cc/full/xx/wallhaven-abc.jpg">'
    assert _wallpaper_from_html("https://wallhaven.cc/w/6l78q6", wh) == (
        "https://w.wallhaven.cc/full/xx/wallhaven-abc.jpg"
    )
    assert _wallpaper_from_html("https://example.com/", "<html>no image</html>") is None


def test_logs_page_marks_time_and_localizes_events(client, db):
    from core.events import log_event

    login(client)
    log_event(db.conn, "info", "panel_login", ip="127.0.0.1")

    page = client.get("/logs").text

    assert 'data-t="abs"' in page
    assert "Вход в панель" in page
    assert "log-toolbar" in page and "logs-table" in page
    assert 'href="/logs/export?format=csv' in page and 'href="/logs/export?format=json' in page


def test_mark_ready_duplicate_tg_id_is_conflict(db, vault):
    from core.errors import ConflictError

    first = repo.create_account(db, "+79990000601")
    repo.mark_ready(db, first, vault, session="s1", dc_id=2, profile={"id": 555, "username": "u"})
    second = repo.create_account(db, "+79990000602")

    with pytest.raises(ConflictError, match="уже есть"):
        repo.mark_ready(db, second, vault, session="s2", dc_id=2, profile={"id": 555, "username": "u"})
    assert repo.get_account(db.conn, second)["auth_state"] == "NEW"


def test_nav_puts_secondary_sections_into_more_menu(client):
    login(client)

    page = client.get("/").text
    nav = page.split('id="nav"', 1)[1].split("</nav>", 1)[0]

    assert 'class="nav-more"' in nav and 'id="nav-more"' in nav
    menu = nav.split('class="nav-more-menu"', 1)[1]
    for href in ('/logs', '/diagnostics', '/expert'):
        assert f'href="{href}"' in menu
    assert 'data-page="board"' in nav and 'data-page="settings"' in nav


def test_insecure_http_notice_can_be_dismissed(db, vault, tmp_path):
    from core.auth_fsm import AuthService

    service = AuthService(db, vault, FakePort)
    app = create_app(make_settings(tmp_path, host="0.0.0.0"), db, vault, service)
    client = TestClient(app, base_url="http://127.0.0.1:8081", follow_redirects=False)
    login(client)

    page = client.get("/").text

    assert 'data-notice-id="insecure-http"' in page
    assert "data-notice-dismiss" in page and ">×<" in page


def test_account_page_localizes_and_folds_raw_values(client, db, vault):
    account_id = repo.create_account(db, "+79990000603")
    repo.mark_ready(
        db, account_id, vault, session="s", dc_id=2,
        profile={"id": 778, "username": "someuser", "first_name": "N", "last_name": "M"},
    )
    db.conn.execute(
        "UPDATE accounts SET spam_state = 'free', spam_details = ?, "
        "spam_checked_at = '2026-10-24T23:53:08.018Z' WHERE id = ?",
        ("Good news, no limits are currently applied to your account.", account_id),
    )
    login(client)

    page = client.get(f"/accounts/{account_id}").text

    assert "авторизован" in page
    assert ">READY<" not in page
    assert '<time datetime="' in page and "data-t=\"both\"" in page
    assert "проверено" in page
    assert 'class="small spam-raw"' in page and "Good news" in page
    assert "<th>Прошло</th>" not in page


# --- редактирование, полные данные, вкладки настроек, стирание --------


def test_edit_page_holds_moved_sections(client, db):
    account_id = repo.create_account(db, "+79990000801")
    login(client)

    page = client.get(f"/accounts/{account_id}/edit")

    assert page.status_code == 200
    for marker in ('id="customize"', 'id="proxies"', 'id="regdate"', 'id="folders"',
                   'id="sessions"', 'id="export"', 'id="delete"'):
        assert marker in page.text
    card = client.get(f"/accounts/{account_id}").text
    for marker in ('id="customize"', 'id="delete"', "Добавить прокси", "Ввести вручную"):
        assert marker not in card


def test_account_data_page_shows_valid_credentials(client, db, vault):
    account_id = repo.create_account(db, "+79990000802")
    repo.mark_ready(
        db, account_id, vault, session=_sample_session(), dc_id=2,
        profile={"id": 802, "username": "datauser", "first_name": "D", "last_name": "U"},
    )
    login(client)

    page = client.get(f"/accounts/{account_id}/data").text
    key_hex = ("01" * 256).upper()

    assert "Auth Key (HEX)" in page and key_hex in page
    assert f"{key_hex}:2" in page
    assert "данные валидны" in page
    assert "@datauser" in page and "+79990000802" in page
    assert "data-secret-box" in page and "data-reveal" in page


def test_account_data_page_handles_missing_session(client, db):
    account_id = repo.create_account(db, "+79990000805")
    login(client)

    page = client.get(f"/accounts/{account_id}/data")

    assert page.status_code == 200
    assert "Сессия ещё не сохранена" in page.text
    assert "Auth Key (HEX)" not in page.text


def test_settings_tabs_group_panels(client):
    login(client)

    page = client.get("/settings").text

    assert "data-settings-tabs" in page
    assert 'data-settings-tab="look"' in page and 'data-settings-tab="access"' in page
    assert 'data-settings-group="look"' in page and 'data-settings-group="access"' in page
    assert "Интерфейсы и маршрут" in page


def test_settings_has_animated_themes_and_custom_editor(client):
    login(client)

    page = client.get("/settings").text

    for name in ("aurora", "ember", "ocean", "nebula", "matrix", "sakura", "cyber"):
        assert f'data-theme-set="{name}"' in page
    for marker in ('id="custom-theme"', 'id="ct-bg"', 'id="ct-panel"', 'id="ct-accent"',
                   'id="ct-effect"', 'id="ct-strength"', 'id="ct-speed"', 'id="ct-radius"',
                   'id="ct-scale"', 'id="ct-image"', 'id="ct-image-fit"', 'id="ct-image-file"', 'id="ct-apply"'):
        assert marker in page
    for fit in ("zoom", "scaled", "stretched", "centered", "wallpaper"):
        assert f'value="{fit}"' in page
    for effect in ("aurora", "waves", "stars", "grid", "embers", "rain",
                   "snow", "matrix", "sakura", "fireflies", "meteor", "bubbles"):
        assert f'value="{effect}"' in page
    for marker in ('id="matte-panel"', 'id="matte-glass"', 'id="matte-blur"'):
        assert marker in page
    assert 'id="bg-fx"' in page  # CSS-фолбэк фоновых эффектов
    assert 'id="bg-canvas"' in page and '/static/bgfx.js' in page  # canvas-движок фона
    assert '/static/select.js' in page  # свои выпадающие списки


def test_ios_emoji_font_is_bundled():
    from pathlib import Path

    root = Path(__file__).resolve().parent.parent
    font = root / "web" / "static" / "fonts" / "AppleColorEmoji.ttf"
    assert font.is_file() and font.stat().st_size > 1_000_000
    css = (root / "web" / "static" / "style.css").read_text("utf-8")
    assert '@font-face{font-family:"Apple Color Emoji"' in css
    assert '"Apple Color Emoji"' in css.split("--font:", 1)[1].split(";", 1)[0]


def test_delete_wipes_profile_and_keeps_only_tombstone(db, vault):
    account_id = repo.create_account(db, "+79990000803")
    repo.mark_ready(
        db, account_id, vault, session=_sample_session(), dc_id=2,
        profile={"id": 803, "username": "wipe_me", "first_name": "Secret", "last_name": "Name"},
    )
    repo.set_customization(
        db.conn, account_id, name="Секрет", emoji="", tag="", color="", note="wipe note",
    )

    repo.soft_delete(db, account_id, "+79990000803")

    assert repo.get_account(db.conn, account_id) is None
    assert db.conn.execute("SELECT COUNT(*) FROM accounts").fetchone()[0] == 0
    rows = db.conn.execute(
        "SELECT * FROM account_tombstones WHERE account_id = ?", (account_id,)
    ).fetchall()
    assert len(rows) == 1 and set(rows[0].keys()) == {"account_id", "deleted_at"}
    # тот же Telegram ID снова можно авторизовать
    again = repo.create_account(db, "+79990000804")
    repo.mark_ready(
        db, again, vault, session=_sample_session(), dc_id=2,
        profile={"id": 803, "username": "fresh"},
    )
    assert repo.get_account(db.conn, again)["tg_user_id"] == 803
