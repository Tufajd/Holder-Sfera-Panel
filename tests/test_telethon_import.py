"""Импорт сессий Telethon: строка и файл, дубли, ошибки, API."""

from __future__ import annotations

import asyncio
import os
import sqlite3

import pytest
from fastapi.testclient import TestClient
from telethon.crypto import AuthKey
from telethon.sessions import SQLiteSession, StringSession

from core import accounts as repo
from core.auth_fsm import AuthService, Profile
from core.avatars import AvatarStore
from core.errors import FloodWait, ImportSessionError
from core.telethon_import import TelethonImportService
from tests.test_web import FakePort, TOKEN, csrf, login, make_settings
from web.app import create_app

API_HASH = "0123456789abcdef0123456789abcdef"


def make_string() -> str:
    session = StringSession()
    session.set_dc(2, "149.154.167.51", 443)
    session.auth_key = AuthKey(os.urandom(256))
    return session.save()


def make_session_file(path, *, key: bytes | None = None) -> str:
    """Настоящий файл Telethon; возвращает строку, которая должна получиться из него."""
    session = SQLiteSession(str(path))
    session.set_dc(2, "149.154.167.51", 443)
    session.auth_key = AuthKey(key or os.urandom(256))
    session.save()
    session.close()
    expected = StringSession()
    expected.set_dc(2, "149.154.167.51", 443)
    expected.auth_key = session.auth_key
    return expected.save()


class ImportPort:
    """Транспорт-пустышка: поведение задаётся полями."""

    def __init__(self, session: str, api_id: int, api_hash: str, **opts) -> None:
        self.session, self.api_id, self.api_hash = session, api_id, api_hash
        self.profile = opts.get("profile", Profile(
            id=777, username="ivan", first_name="Иван", last_name="Петров", phone="79991230001"))
        self.connect_error = opts.get("connect_error")
        self.connect_delay = opts.get("connect_delay", 0)
        self.photo = opts.get("photo", True)
        self.photo_error = opts.get("photo_error")
        self.closed = False

    async def connect(self) -> None:
        if self.connect_delay:
            await asyncio.sleep(self.connect_delay)
        if self.connect_error:
            raise self.connect_error

    async def get_me(self) -> Profile:
        return self.profile

    def export_session(self) -> str:
        return self.session

    def dc_id(self) -> int | None:
        return 2

    async def download_profile_photo(self, path: str) -> bool:
        if self.photo_error:
            raise self.photo_error
        if not self.photo:
            return False
        with open(path, "wb") as handle:
            handle.write(b"jpeg")
        return True

    async def first_service_message(self):
        return None

    async def close(self) -> None:
        self.closed = True


@pytest.fixture()
def made(db, vault, tmp_path):
    """Сервис с журналом созданных транспортов."""
    ports: list[ImportPort] = []
    opts: dict = {}

    def factory(session, api_id, api_hash):
        port = ImportPort(session, api_id, api_hash, **opts)
        ports.append(port)
        return port

    settings = make_settings(tmp_path, api_id=11, api_hash=API_HASH)
    service = TelethonImportService(db, vault, factory, AvatarStore(tmp_path / "avatars"), settings)
    return service, ports, opts, settings


def run(coro):
    return asyncio.run(coro)


def code_of(coro) -> str:
    with pytest.raises(ImportSessionError) as info:
        run(coro)
    return info.value.error_code


# --- строка --------------------------------------------------------------


def test_string_import_creates_ready_account(made, db, vault):
    service, ports, _, _ = made
    raw = make_string()

    result = run(service.import_string(raw))

    row = repo.get_account(db.conn, result.account_id)
    assert row["auth_state"] == repo.READY
    assert row["phone"] == "+79991230001"
    assert row["tg_user_id"] == 777 and row["username"] == "ivan"
    assert row["source_type"] == "string" and row["imported_at"]
    assert repo.load_session(db.conn, result.account_id, vault) == raw
    assert row["avatar_path"] and result.avatar
    assert ports[0].closed
    assert (ports[0].api_id, ports[0].api_hash) == (11, API_HASH)


def test_string_with_line_breaks_is_accepted(made, db, vault):
    service, _, _, _ = made
    raw = make_string()
    wrapped = raw[:40] + "\n" + raw[40:100] + "  \n" + raw[100:]
    result = run(service.import_string(wrapped))
    assert repo.load_session(db.conn, result.account_id, vault) == raw


@pytest.mark.parametrize("raw", ["", "   ", None])
def test_empty_string_is_invalid_input(made, raw):
    assert code_of(made[0].import_string(raw)) == "INVALID_INPUT"


@pytest.mark.parametrize("raw", ["abc", "1" + "A" * 50, "2" + make_string()[1:]])
def test_garbage_string_is_format_error(made, raw):
    service, ports, _, _ = made
    assert code_of(service.import_string(raw)) == "INVALID_STRING_FORMAT"
    assert ports == []  # в сеть не ходили


def test_duplicate_ready_account_is_rejected(made, db):
    service, _, _, _ = made
    run(service.import_string(make_string()))
    assert code_of(service.import_string(make_string())) == "DUPLICATE_ACCOUNT"
    assert len(repo.list_accounts(db.conn)) == 1


def test_unfinished_phone_row_is_adopted(made, db):
    service, _, _, _ = made
    old = repo.create_account(db, "+79991230001")
    repo.set_auth_state(db, old, repo.ERROR, error="сессия слетела")

    result = run(service.import_string(make_string()))

    assert result.account_id == old and result.adopted
    row = repo.get_account(db.conn, old)
    assert row["auth_state"] == repo.READY and row["last_error"] is None
    assert len(repo.list_accounts(db.conn)) == 1


def test_deleted_account_can_be_imported_again(made, db):
    service, _, _, _ = made
    first = run(service.import_string(make_string()))
    repo.soft_delete(db, first.account_id, "+79991230001")

    second = run(service.import_string(make_string()))

    assert second.account_id != first.account_id
    assert repo.get_account(db.conn, second.account_id)["tg_user_id"] == 777


def test_unauthorized_session_is_invalid_and_nothing_saved(made, db):
    service, ports, opts, _ = made
    opts["profile"] = Profile()
    assert code_of(service.import_string(make_string())) == "SESSION_INVALID"
    assert repo.list_accounts(db.conn) == []
    assert ports[0].closed


def test_bot_and_missing_phone_are_rejected(made, db):
    service, _, opts, _ = made
    opts["profile"] = Profile(id=5, first_name="Bot", phone=None, bot=True)
    assert code_of(service.import_string(make_string())) == "ACCOUNT_UNAVAILABLE"
    opts["profile"] = Profile(id=6, first_name="NoPhone", phone=None)
    assert code_of(service.import_string(make_string())) == "ACCOUNT_UNAVAILABLE"
    assert repo.list_accounts(db.conn) == []


# --- ключи API -----------------------------------------------------------


def test_request_credentials_override_settings(made):
    service, ports, _, _ = made
    run(service.import_string(make_string(), api_id="12345", api_hash=API_HASH.upper()))
    assert (ports[0].api_id, ports[0].api_hash) == (12345, API_HASH.upper())


def test_missing_and_bad_credentials(made, db, vault, tmp_path):
    service, _, _, _ = made
    assert code_of(service.import_string(make_string(), api_id=5)) == "MISSING_API_CREDENTIALS"
    assert code_of(service.import_string(make_string(), api_id="x1", api_hash=API_HASH)) == "API_CREDENTIALS_INVALID"
    assert code_of(service.import_string(make_string(), api_id=5, api_hash="short")) == "API_CREDENTIALS_INVALID"
    bare = TelethonImportService(db, vault, lambda *a: None, AvatarStore(tmp_path / "a"), make_settings(tmp_path))
    assert code_of(bare.import_string(make_string())) == "MISSING_API_CREDENTIALS"


def test_warning_when_global_api_not_configured(db, vault, tmp_path):
    service = TelethonImportService(
        db, vault, lambda s, i, h: ImportPort(s, i, h), AvatarStore(tmp_path / "a"), make_settings(tmp_path)
    )
    result = run(service.import_string(make_string(), api_id=5, api_hash=API_HASH))
    assert [w["code"] for w in result.warnings] == ["API_NOT_CONFIGURED"]


# --- ошибки Telegram и сбои необязательных частей ----------------------------


def test_flood_wait_maps_to_code(made):
    service, ports, opts, _ = made
    opts["connect_error"] = FloodWait(30)
    assert code_of(service.import_string(make_string())) == "FLOOD_WAIT"
    assert ports[0].closed


@pytest.mark.parametrize("error,code", [
    (ConnectionError("down"), "NETWORK_ERROR"),
    (RuntimeError("boom"), "INTERNAL_ERROR"),
])
def test_network_and_unexpected_errors(made, error, code):
    service, _, opts, _ = made
    opts["connect_error"] = error
    assert code_of(service.import_string(make_string())) == code


def test_connect_timeout(made, tmp_path):
    service, ports, opts, settings = made
    opts["connect_delay"] = 1
    object.__setattr__(settings, "import_connect_timeout", 0.05)
    assert code_of(service.import_string(make_string())) == "TIMEOUT"
    assert ports[0].closed


def test_avatar_failure_does_not_break_import(made, db):
    service, _, opts, _ = made
    opts["photo_error"] = ConnectionError("net")
    result = run(service.import_string(make_string()))
    assert repo.get_account(db.conn, result.account_id)["auth_state"] == repo.READY
    assert not result.avatar
    assert [w["code"] for w in result.warnings] == ["AVATAR_FAILED"]


def test_account_without_photo_is_fine(made):
    service, _, opts, _ = made
    opts["photo"] = False
    result = run(service.import_string(make_string()))
    assert not result.avatar and result.warnings == ()


def test_journal_has_no_secrets(made, db):
    service, _, _, _ = made
    raw = make_string()
    run(service.import_string(raw, api_id=5, api_hash=API_HASH))
    code_of(service.import_string(raw))
    text = " ".join(str(tuple(r)) for r in db.conn.execute("SELECT event, meta FROM logs"))
    assert "account_import" in text
    assert raw[:30] not in text and API_HASH not in text


# --- файл ----------------------------------------------------------------


def test_file_import_uses_key_from_file(made, db, vault, tmp_path):
    service, _, _, _ = made
    path = tmp_path / "x.session"
    expected = make_session_file(path)
    before = path.read_bytes()

    result = run(service.import_file(path))

    assert repo.load_session(db.conn, result.account_id, vault) == expected
    assert repo.get_account(db.conn, result.account_id)["source_type"] == "session_file"
    assert path.read_bytes() == before  # файл не тронут


def test_not_sqlite_file_is_invalid(made, tmp_path):
    path = tmp_path / "x.session"
    path.write_bytes(b"MZ\x90\x00 this is not a database")
    assert code_of(made[0].import_file(path)) == "INVALID_FILE"


def test_foreign_sqlite_is_invalid(made, tmp_path):
    path = tmp_path / "other.session"
    conn = sqlite3.connect(path)
    conn.execute("CREATE TABLE sessions (dc_id INTEGER, api_id INTEGER, test_mode INTEGER, auth_key BLOB)")  # Pyrogram
    conn.commit(); conn.close()
    assert code_of(made[0].import_file(path)) == "INVALID_FILE"


def test_sqlite_with_short_key_is_invalid(made, tmp_path):
    path = tmp_path / "bad.session"
    conn = sqlite3.connect(path)
    conn.execute("CREATE TABLE sessions (dc_id INTEGER PRIMARY KEY, server_address TEXT, port INTEGER, auth_key BLOB, takeout_id INTEGER)")
    conn.execute("INSERT INTO sessions VALUES (2, '149.154.167.51', 443, ?, NULL)", (b"short",))
    conn.commit(); conn.close()
    assert code_of(made[0].import_file(path)) == "INVALID_FILE"


# --- HTTP ----------------------------------------------------------------


@pytest.fixture()
def api(db, vault, tmp_path, made):
    service, ports, opts, settings = made
    app = create_app(settings, db, vault, AuthService(db, vault, FakePort),
                     importer=service, avatar_store=service._store)
    client = TestClient(app, base_url="http://127.0.0.1:8081", follow_redirects=False)
    login(client)
    client.ports, client.opts, client.settings = ports, opts, settings
    return client


def post_string(client, payload, token="auto"):
    headers = {"X-CSRF-Token": csrf(client)} if token == "auto" else {}
    return client.post("/api/accounts/import/telethon/string", json=payload, headers=headers)


def post_file(client, name, content, **fields):
    return client.post(
        "/api/accounts/import/telethon/file",
        files={"file": (name, content, "application/octet-stream")}, data=fields,
        headers={"X-CSRF-Token": csrf(client)},
    )


def test_api_requires_login(db, vault, tmp_path, made):
    service, _, _, settings = made
    app = create_app(settings, db, vault, AuthService(db, vault, FakePort), importer=service)
    anon = TestClient(app, base_url="http://127.0.0.1:8081", follow_redirects=False)
    assert anon.post("/api/accounts/import/telethon/string", json={}).status_code == 401


def test_api_requires_csrf(api):
    response = post_string(api, {"session": make_string()}, token=None)
    assert response.status_code == 403
    assert response.json() == {"success": False, "error_code": "CSRF",
                               "message": "Страница устарела: обновите её и повторите."}


def test_api_string_success_shape(api):
    response = post_string(api, {"session": make_string()})
    body = response.json()
    assert response.status_code == 200 and body["success"] is True
    account = body["account"]
    assert account["tg_user_id"] == 777 and account["username"] == "ivan"
    assert account["phone"] == "+7 ••• 0001"  # номер, как и везде в API, в маске
    assert account["source_type"] == "string" and account["imported_at"]
    assert account["avatar"].startswith(f"/accounts/{account['id']}/avatar")
    assert "session" not in str(body).lower().replace("source_type", "")


def test_api_errors_use_spec_shape(api):
    assert post_string(api, {"session": ""}).json() == {
        "success": False, "error_code": "INVALID_INPUT", "message": "Заполните строку сессии."}
    assert post_string(api, {"session": "junk"}).status_code == 400
    post_string(api, {"session": make_string()})
    duplicate = post_string(api, {"session": make_string()})
    assert duplicate.status_code == 409 and duplicate.json()["error_code"] == "DUPLICATE_ACCOUNT"


def test_api_rejects_non_object_body(api):
    response = api.post("/api/accounts/import/telethon/string", content="[1]",
                        headers={"X-CSRF-Token": csrf(api), "content-type": "application/json"})
    assert response.status_code == 400 and response.json()["error_code"] == "INVALID_INPUT"


def test_api_file_success_and_temp_cleanup(api, tmp_path):
    source = tmp_path / "up.session"
    make_session_file(source)

    response = post_file(api, "acc.session", source.read_bytes())

    assert response.status_code == 200
    assert response.json()["account"]["source_type"] == "session_file"
    uploads = tmp_path / "uploads"
    assert not uploads.exists() or list(uploads.iterdir()) == []


def test_api_file_validation(api, tmp_path):
    assert post_file(api, "a.txt", b"x").json()["error_code"] == "INVALID_FILE"
    assert post_file(api, "a.session", b"").json()["error_code"] == "INVALID_FILE"
    assert post_file(api, "a.session", b"not sqlite").json()["error_code"] == "INVALID_FILE"
    no_file = api.post("/api/accounts/import/telethon/file", data={"api_id": "1"},
                       headers={"X-CSRF-Token": csrf(api)})
    assert no_file.json()["error_code"] == "INVALID_INPUT"


def test_api_file_far_over_limit_stopped_by_body_guard(api):
    limit = api.settings.import_max_bytes
    assert post_file(api, "a.session", b"\0" * (limit + 200 * 1024)).status_code == 413


def test_api_file_over_limit_inside_body_allowance(api):
    # файл чуть больше лимита проходит мимо лимита тела и ловится маршрутом
    object.__setattr__(api.settings, "import_max_mb", 1)
    response = post_file(api, "a.session", b"\0" * (1024 * 1024 + 100))
    assert response.status_code == 413
    assert response.json()["error_code"] == "FILE_TOO_LARGE"


def test_accounts_page_has_add_modal_markup(api):
    page = api.get("/accounts").text
    assert "data-add-account" in page
    assert "Как добавить аккаунт?" in page and "Импорт Telethon-сессии" in page
    assert "Строка сессии" in page and "Файл сессии" in page
