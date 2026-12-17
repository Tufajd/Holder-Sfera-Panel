"""Экспорт Telethon/TData, самопроверка и импорт пакета без дублей."""

from __future__ import annotations

import asyncio
import hashlib
import os
import zipfile
from pathlib import Path

import pytest

from core import accounts as repo
from core import device_profiles
from core.avatars import AvatarStore
from core.auth_fsm import Profile
from core.crypto import Vault, new_salt
from core.db import Database
from core.errors import ImportSessionError
from core.export_service import ExportService
from core.tdata_read import TdataLimits, read_tdata_dir, read_tdata_sessions
from core.tdata_write import (
    DESKTOP_COMPAT_VERSION,
    TdataAccount,
    build_tdata,
    downgrade_tdata_version,
    write_archive,
)
from core.telethon_import import TelethonImportService
from tests.conftest import _seed_device_profiles
from tests.test_telethon_import import ImportPort, make_settings, make_string


def run(coro):
    return asyncio.run(coro)


def _tdf_stamp(content: bytes, version: int) -> bytes:
    stamp = version.to_bytes(4, "little")
    digest = hashlib.md5(
        content + len(content).to_bytes(4, "little") + stamp + b"TDF$",
        usedforsecurity=False,
    ).digest()
    return b"TDF$" + stamp + content + digest


def _ready_account(db, vault, phone: str, telegram_id: int) -> int:
    account_id = repo.create_account(db, phone)
    repo.mark_ready(
        db, account_id, vault, session=make_string(), dc_id=2,
        profile={"id": telegram_id, "username": f"u{telegram_id}", "phone": phone},
    )
    reserved = device_profiles.reserve_free(db, f"test:{telegram_id}")
    device_profiles.assign(db, int(reserved["id"]), account_id)
    device_profiles.set_applied(db, account_id)
    return account_id


def _factory(telegram_id: int):
    def factory(session, api_id, api_hash):
        return ImportPort(
            session, api_id, api_hash,
            profile=Profile(id=telegram_id, username=f"u{telegram_id}", phone="79991230001"),
        )
    return factory


def _importer(db, vault, telegram_id):
    settings = make_settings(db.path.parent, api_id=11, api_hash="0123456789abcdef0123456789abcdef")
    return TelethonImportService(
        db, vault, _factory(telegram_id), AvatarStore(db.path.parent / "avatars"), settings,
    )


def _tdata_roundtrip(tmp_path, count, passcode):
    accounts = [
        TdataAccount(telegram_id=1000 + index, dc_id=2, auth_key=os.urandom(256))
        for index in range(count)
    ]
    blob = write_archive(accounts, passcode=passcode, mode="single_common")
    archive = tmp_path / "export.zip"
    archive.write_bytes(blob)
    sessions = read_tdata_sessions(archive, tmp_path / "work", passcode)
    assert len(sessions) == count
    assert {item.user_id for item in sessions} == {a.telegram_id for a in accounts}


@pytest.mark.parametrize("count,passcode", [(1, ""), (3, ""), (5, ""), (2, "1234")])
def test_tdata_archive_cases(tmp_path, count, passcode):
    _tdata_roundtrip(tmp_path, count, passcode)


def test_tdata_separate_mode_has_one_folder_per_account(tmp_path):
    accounts = [TdataAccount(index, 2, os.urandom(256)) for index in (1, 2, 3)]
    blob = write_archive(accounts, mode="separate")
    with zipfile.ZipFile(__import__("io").BytesIO(blob)) as archive:
        names = archive.namelist()
    assert "account_1/tdata/key_datas" in names
    assert "account_3/tdata/key_datas" in names


def test_telethon_export_and_restore_without_duplicates(db, vault, tmp_path):
    account_id = _ready_account(db, vault, "+79990000101", 101)
    settings = make_settings(tmp_path, root=tmp_path)
    exporter = ExportService(db, vault, settings, _importer(db, vault, 101))

    async def scenario():
        job_id = await exporter.start_telethon([account_id])
        return await exporter.wait(job_id)

    data = run(scenario())
    assert data["status"] == "completed" and data["downloadable"]
    path, name = exporter.download(data["job_id"])
    assert path.is_file() and name.endswith(".zip")
    with zipfile.ZipFile(path) as archive:
        manifest = __import__("json").loads(archive.read("manifest.json"))
        assert manifest["format"] == "telethon"
        assert any(name.endswith(".session") for name in archive.namelist())

    blob = path.read_bytes()
    before = repo.stats(db.conn)["total"]
    result = run(exporter.import_package(blob))
    assert result["restored"] == 1 and result["created"] == 0
    assert repo.stats(db.conn)["total"] == before


def test_telethon_package_imports_into_another_panel(tmp_path, vault):
    db_a = Database(tmp_path / "a.db"); db_a.migrate(); _seed_device_profiles(db_a)
    settings_a = make_settings(tmp_path, root=tmp_path)
    account_id = _ready_account(db_a, vault, "+79990000102", 102)
    exporter_a = ExportService(db_a, vault, settings_a, _importer(db_a, vault, 102))

    async def export():
        job_id = await exporter_a.start_telethon([account_id])
        return await exporter_a.wait(job_id)

    data = run(export())
    blob = exporter_a.download(data["job_id"])[0].read_bytes()

    db_b = Database(tmp_path / "b.db"); db_b.migrate(); _seed_device_profiles(db_b)
    settings_b = make_settings(tmp_path, root=tmp_path)
    exporter_b = ExportService(db_b, vault, settings_b, _importer(db_b, vault, 102))
    result = run(exporter_b.import_package(blob))
    assert result["created"] == 1 and result["restored"] == 0
    assert repo.stats(db_b.conn)["total"] == 1
    db_a.close(); db_b.close()


def test_encrypted_package_requires_password(db, vault, tmp_path):
    account_id = _ready_account(db, vault, "+79990000103", 103)
    settings = make_settings(tmp_path, root=tmp_path)
    exporter = ExportService(db, vault, settings, _importer(db, vault, 103))

    async def export():
        job_id = await exporter.start_telethon([account_id], password="secret-pass")
        return await exporter.wait(job_id)

    data = run(export())
    blob = exporter.download(data["job_id"])[0].read_bytes()
    with pytest.raises(ImportSessionError):
        run(exporter.import_package(blob))
    result = run(exporter.import_package(blob, password="secret-pass"))
    assert result["restored"] == 1


def test_tdata_export_service_writes_readable_archive(db, vault, tmp_path):
    account_id = _ready_account(db, vault, "+79990000104", 104)
    settings = make_settings(tmp_path, root=tmp_path)
    exporter = ExportService(db, vault, settings)

    async def scenario():
        job_id = await exporter.start_tdata([account_id])
        return await exporter.wait(job_id)

    data = run(scenario())
    assert data["status"] == "completed"
    path, _ = exporter.download(data["job_id"])
    sessions = read_tdata_sessions(path, tmp_path / "check", "")
    assert len(sessions) == 1
    assert sessions[0].user_id == 104


def test_tdata_export_on_android_uses_builtin_writer(db, vault, tmp_path, monkeypatch):
    """На Android без Core Hub (HubBridge отсутствует) TData собирает встроенный Python-писатель."""
    from core import hub

    account_id = _ready_account(db, vault, "+79990000109", 109)
    settings = make_settings(tmp_path, root=tmp_path)
    exporter = ExportService(db, vault, settings)

    async def no_hub(*args, **kwargs):
        raise AssertionError("hub.write_tdata_async не должен вызываться на Android")

    monkeypatch.setattr(hub, "is_android", lambda: True)
    monkeypatch.setattr(hub, "available", lambda: False)
    monkeypatch.setattr(hub, "write_tdata_async", no_hub)

    async def scenario():
        job_id = await exporter.start_tdata([account_id], engine="native")
        return await exporter.wait(job_id)

    data = run(scenario())
    assert data["status"] == "completed", data.get("error")
    path, _ = exporter.download(data["job_id"])
    sessions = read_tdata_sessions(path, tmp_path / "check", "")
    assert len(sessions) == 1 and sessions[0].user_id == 109


def test_tdata_uses_real_tdf_version_and_service_files(tmp_path):
    accounts = [TdataAccount(8623254961, 2, os.urandom(256))]
    blob = write_archive(accounts)
    with zipfile.ZipFile(__import__("io").BytesIO(blob)) as archive:
        key = archive.read("tdata/key_datas")
        assert key[:4] == b"TDF$"
        assert int.from_bytes(key[4:8], "little") <= 0x006ADB7B
        assert archive.read("tdata/prefix") == b"https://td.telegram.org/"
        assert len(archive.read("tdata/usertag")) == 8


def test_tdata_ships_account_maps_readable_by_local_key():
    """Без `tdata/<HASH>/maps` клиент не доходит до чтения авторизации."""
    from core.tdata_read import _Reader, _create_local_key, _decrypt_local, _file_part

    blob = write_archive([TdataAccount(8623254961, 2, os.urandom(256))])
    part = _file_part("data")
    with zipfile.ZipFile(__import__("io").BytesIO(blob)) as archive:
        names = set(archive.namelist())
        assert f"tdata/{part}/maps" in names
        key_file = archive.read("tdata/key_datas")
        maps_file = archive.read(f"tdata/{part}/maps")
    assert maps_file[:4] == b"TDF$"

    reader = _Reader(key_file[8:-16])
    salt = reader.qbytearray()
    key_enc = reader.qbytearray()
    local_key = _Reader(
        _decrypt_local(key_enc, _create_local_key(salt, b""))[4:]
    ).take(256)

    map_reader = _Reader(maps_file[8:-16])
    assert map_reader.qbytearray() == b""
    assert map_reader.qbytearray() == b""
    inner = _decrypt_local(map_reader.qbytearray(), local_key)
    assert inner[4:] == b""
    assert map_reader.at_end()


def test_tdata_roundtrip_with_large_ids_and_many_accounts(tmp_path):
    accounts = [
        TdataAccount(8_000_000_000 + index, (index % 5) + 1, os.urandom(256))
        for index in range(12)
    ]
    blob = write_archive(accounts)
    archive = tmp_path / "many.zip"
    archive.write_bytes(blob)
    sessions = read_tdata_sessions(
        archive, tmp_path / "work", "", TdataLimits(max_accounts=12)
    )
    assert len(sessions) == 12
    assert {item.user_id for item in sessions} == {a.telegram_id for a in accounts}


def test_generated_key_datas_is_legacy_and_readable(tmp_path):
    """Legacy key_datas из трёх блобов: его понимают все версии TDesktop."""
    from core.tdata_read import _Reader, _create_local_key, _decrypt_local

    accounts = [TdataAccount(8623254961 + index, 2, os.urandom(256)) for index in range(3)]
    blob = write_archive(accounts)
    with zipfile.ZipFile(__import__("io").BytesIO(blob)) as archive:
        key_file = archive.read("tdata/key_datas")
    assert key_file[:4] == b"TDF$"
    content = key_file[8:-16]
    reader = _Reader(content)
    salt = reader.qbytearray()
    key_enc = reader.qbytearray()
    info_enc = reader.qbytearray()
    assert len(salt) == 32 and len(key_enc) == 288
    assert reader.at_end()
    wrap_key = _create_local_key(salt, b"")
    local_key = _Reader(_decrypt_local(key_enc, wrap_key)[4:]).take(256)
    info = _Reader(_decrypt_local(info_enc, local_key)[4:])
    assert info.int32() == 3
    assert [info.int32() for _ in range(3)] == [0, 1, 2]
    assert info.int32() == 0


def test_downgrade_tdata_version_restamps_tdf_headers(tmp_path):
    """OpenTele2 штампует 7.3.1: клиент 7.2.9 отвергает такие файлы целиком."""
    folder = tmp_path / "tdata"
    for name, data in build_tdata([TdataAccount(8623254961, 2, os.urandom(256))]).items():
        target = folder / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
    # Нативный писатель ставит версию 1; поднимаем до версии OpenTele2.
    for path in folder.rglob("*"):
        if path.is_file() and path.read_bytes()[:4] == b"TDF$":
            path.write_bytes(_tdf_stamp(path.read_bytes()[8:-16], 7003001))

    changed = downgrade_tdata_version(folder)

    assert changed == 4  # key_datas, settingss, файл авторизации и maps
    for path in folder.rglob("*"):
        if path.is_file() and path.read_bytes()[:4] == b"TDF$":
            assert int.from_bytes(path.read_bytes()[4:8], "little") == DESKTOP_COMPAT_VERSION
    sessions = read_tdata_dir(folder)
    assert [item.user_id for item in sessions] == [8623254961]


def test_downgrade_tdata_version_keeps_older_stamps(tmp_path):
    folder = tmp_path / "tdata"
    folder.mkdir()
    (folder / "maps").write_bytes(_tdf_stamp(b"old", 7002009))
    before = (folder / "maps").read_bytes()
    assert downgrade_tdata_version(folder) == 0
    assert (folder / "maps").read_bytes() == before


def test_export_reports_invalid_source(tmp_path, vault):
    db = Database(tmp_path / "src.db"); db.migrate(); _seed_device_profiles(db)
    account_id = repo.create_account(db, "+79990000901")
    repo.mark_ready(
        db, account_id, vault, session="not-a-telethon-session", dc_id=2,
        profile={"id": 901, "username": "bad"},
    )
    settings = make_settings(tmp_path, root=tmp_path)
    exporter = ExportService(db, vault, settings)

    async def scenario():
        job_id = await exporter.start_tdata([account_id])
        return await exporter.wait(job_id)

    data = run(scenario())
    assert data["status"] == "failed"
    assert data["error_code"] == "EXPORT_SOURCE_INVALID"
    assert "source" in data["message"]
    db.close()


def test_export_write_error_is_reported_and_cleans_up(db, vault, tmp_path, monkeypatch):
    account_id = _ready_account(db, vault, "+79990000902", 902)
    settings = make_settings(tmp_path, root=tmp_path)
    exporter = ExportService(db, vault, settings)

    def boom(self, target):
        raise OSError("disk full")

    monkeypatch.setattr(Path, "replace", boom)

    async def scenario():
        job_id = await exporter.start_tdata([account_id])
        return await exporter.wait(job_id)

    data = run(scenario())
    assert data["status"] == "failed"
    assert data["error_code"] == "EXPORT_WRITE_FAILED"
    assert "write" in data["message"]
    assert not list(settings.exports_dir.glob("*.zip"))


def test_export_does_not_change_account_data(db, vault, tmp_path):
    account_id = _ready_account(db, vault, "+79990000903", 903)
    before_row = dict(repo.get_account(db.conn, account_id))
    before_session = repo.load_session(db.conn, account_id, vault)
    settings = make_settings(tmp_path, root=tmp_path)
    exporter = ExportService(db, vault, settings)

    async def scenario():
        job_id = await exporter.start_telethon([account_id])
        return await exporter.wait(job_id)

    assert run(scenario())["status"] == "completed"
    after_row = dict(repo.get_account(db.conn, account_id))
    after_session = repo.load_session(db.conn, account_id, vault)
    assert before_row == after_row
    assert before_session == after_session


def test_export_logs_have_no_secrets(db, vault, tmp_path):
    account_id = _ready_account(db, vault, "+79990000904", 904)
    session = repo.load_session(db.conn, account_id, vault)
    settings = make_settings(tmp_path, root=tmp_path)
    exporter = ExportService(db, vault, settings)

    async def scenario():
        job_id = await exporter.start_tdata([account_id], passcode="SECRET-PASS")
        return await exporter.wait(job_id)

    assert run(scenario())["status"] == "completed"
    rows = db.conn.execute(
        "SELECT meta FROM logs WHERE event LIKE 'export%'"
    ).fetchall()
    text = " ".join(str(row["meta"] or "") for row in rows)
    assert "SECRET-PASS" not in text
    assert session not in text


def test_tdata_separate_export_validates(db, vault, tmp_path):
    accounts = [_ready_account(db, vault, f"+7999000091{i}", 910 + i) for i in range(3)]
    settings = make_settings(tmp_path, root=tmp_path)
    exporter = ExportService(db, vault, settings)

    async def scenario():
        job_id = await exporter.start_tdata(accounts, mode="separate")
        return await exporter.wait(job_id)

    data = run(scenario())
    assert data["status"] == "completed"
    path, _ = exporter.download(data["job_id"])
    with zipfile.ZipFile(path) as archive:
        names = archive.namelist()
    assert sum(name.endswith("/key_datas") for name in names) == 3


def test_tdata_contains_valid_settingss(tmp_path):
    import hashlib
    from telethon.crypto.aes import AES
    from core.tdata_read import _Reader, _oldmtp_keys

    accounts = [TdataAccount(8623254961, 2, os.urandom(256))]
    blob = write_archive(accounts)
    with zipfile.ZipFile(__import__("io").BytesIO(blob)) as archive:
        data = archive.read("tdata/settingss")
    assert data[:4] == b"TDF$"
    content = data[8:-16]
    reader = _Reader(content)
    salt = reader.qbytearray()
    encrypted = reader.qbytearray()
    key = hashlib.pbkdf2_hmac("sha1", b"", salt, 4, 256)
    aes_key, aes_iv = _oldmtp_keys(key, encrypted[:16])
    plain = AES.decrypt_ige(encrypted[16:], aes_key, aes_iv)
    assert hashlib.sha1(plain, usedforsecurity=False).digest()[:16] == encrypted[:16]
    assert int.from_bytes(plain[:4], "little") == 4


def test_tdata_export_with_opentele2_engine_packages_directory(db, vault, tmp_path, monkeypatch):
    from core.converters import opentele2_adapter

    account_id = _ready_account(db, vault, "+79990000105", 105)
    settings = make_settings(tmp_path, root=tmp_path)
    exporter = ExportService(db, vault, settings)
    fake_python = tmp_path / "venv" / "python"
    fake_python.parent.mkdir(parents=True)
    fake_python.write_text("#!/bin/sh\n", encoding="utf-8")
    calls = []

    async def fake_write(python, accounts, output_dir, *, passcode="", timeout=180.0):
        calls.append((Path(python), accounts, passcode))
        target = Path(output_dir)
        target.mkdir(parents=True)
        (target / "key_datas").write_bytes(b"fake")
        (target / "prefix").write_bytes(b"https://td.telegram.org/")
        (target / "usertag").write_bytes(b"12345678")
        (target / "settingss").write_bytes(b"fake")
        return target

    monkeypatch.setattr(opentele2_adapter, "write_tdata", fake_write)

    async def scenario():
        job_id = await exporter.start_tdata(
            [account_id], passcode="secret-pass", engine="opentele2",
            adapter_python=fake_python,
        )
        return await exporter.wait(job_id)

    data = run(scenario())
    assert data["status"] == "completed", data
    assert calls and calls[0][2] == "secret-pass"
    assert calls[0][1][0]["user_id"] == 105
    path, name = exporter.download(data["job_id"])
    assert name.startswith("holder-tdata-")
    with zipfile.ZipFile(path) as archive:
        names = set(archive.namelist())
    assert {"tdata/key_datas", "tdata/prefix", "tdata/usertag", "tdata/settingss"} <= names
    assert not list(settings.exports_dir.glob("opentele2-*"))


def test_tdata_export_requires_installed_opentele2(db, vault, tmp_path):
    account_id = _ready_account(db, vault, "+79990000106", 106)
    exporter = ExportService(db, vault, make_settings(tmp_path, root=tmp_path))
    with pytest.raises(Exception) as info:
        run(exporter.start_tdata([account_id], engine="opentele2"))
    assert getattr(info.value, "error_code", "") == "EXPORT_ENGINE_UNAVAILABLE"
