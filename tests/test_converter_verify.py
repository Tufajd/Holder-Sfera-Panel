"""Проверка результата конвертации: ключ и DC должны совпасть с исходными."""

from __future__ import annotations

import base64
import os
import sqlite3

import pytest
from telethon.crypto import AuthKey
from telethon.sessions import StringSession

from core.converters.verify import ConversionVerifyError, verify_converted

KEY = bytes(range(256))


def _telethon(dc: int = 2, key: bytes = KEY) -> str:
    session = StringSession()
    session.set_dc(dc, "149.154.167.51", 443)
    session.auth_key = AuthKey(data=key)
    return session.save()


def _gramjs(dc: int = 2, key: bytes = KEY, address: str = "149.154.167.51") -> str:
    addr = address.encode()
    raw = bytes([dc]) + len(addr).to_bytes(2, "big") + addr + (443).to_bytes(2, "big") + key
    return "1" + base64.b64encode(raw).decode()


def _pyrogram(path, dc: int = 2, key: bytes = KEY, user_id: int = 777) -> None:
    conn = sqlite3.connect(path)
    conn.execute(
        "CREATE TABLE sessions (dc_id INTEGER PRIMARY KEY, api_id INTEGER, test_mode INTEGER, "
        "auth_key BLOB, date INTEGER NOT NULL, user_id INTEGER, is_bot INTEGER)"
    )
    conn.execute("INSERT INTO sessions VALUES (?,?,?,?,?,?,?)", (dc, 1, 0, key, 0, user_id, 0))
    conn.commit()
    conn.close()


def test_gramjs_roundtrip_ok(tmp_path):
    out = tmp_path / "a.txt"
    out.write_text(_gramjs(), encoding="utf-8")
    verify_converted("gramjs", out, _telethon())


@pytest.mark.parametrize("fmt", ["pyrogram", "kurigram"])
def test_pyrogram_roundtrip_ok(tmp_path, fmt):
    out = tmp_path / "a.session"
    _pyrogram(out)
    verify_converted(fmt, out, _telethon(), user_id=777)


def test_gramjs_wrong_key_rejected(tmp_path):
    out = tmp_path / "a.txt"
    out.write_text(_gramjs(key=os.urandom(256)), encoding="utf-8")
    with pytest.raises(ConversionVerifyError, match="auth_key"):
        verify_converted("gramjs", out, _telethon())


def test_wrong_dc_rejected(tmp_path):
    out = tmp_path / "a.txt"
    out.write_text(_gramjs(dc=4), encoding="utf-8")
    with pytest.raises(ConversionVerifyError, match="DC"):
        verify_converted("gramjs", out, _telethon(dc=2))


def test_pyrogram_wrong_user_rejected(tmp_path):
    out = tmp_path / "a.session"
    _pyrogram(out, user_id=1)
    with pytest.raises(ConversionVerifyError, match="user_id"):
        verify_converted("pyrogram", out, _telethon(), user_id=777)


def test_pyrogram_not_sqlite_rejected(tmp_path):
    out = tmp_path / "a.session"
    out.write_bytes(b"not a database at all")
    with pytest.raises(ConversionVerifyError):
        verify_converted("pyrogram", out, _telethon(), user_id=1)


def test_gramjs_garbage_rejected(tmp_path):
    out = tmp_path / "a.txt"
    for text in ["", "2abc", "1!!!notbase64", "1" + base64.b64encode(b"short").decode()]:
        out.write_text(text, encoding="utf-8")
        with pytest.raises(ConversionVerifyError):
            verify_converted("gramjs", out, _telethon())


def test_zero_key_source_rejected(tmp_path):
    out = tmp_path / "a.txt"
    out.write_text(_gramjs(key=bytes(256)), encoding="utf-8")
    with pytest.raises(ConversionVerifyError):
        verify_converted("gramjs", out, _telethon(key=bytes(256)))


def test_unknown_format_rejected(tmp_path):
    with pytest.raises(ConversionVerifyError):
        verify_converted("tdata", tmp_path / "x", _telethon())


def test_error_text_has_no_secret(tmp_path):
    out = tmp_path / "a.txt"
    out.write_text(_gramjs(key=os.urandom(256)), encoding="utf-8")
    source = _telethon()
    with pytest.raises(ConversionVerifyError) as info:
        verify_converted("gramjs", out, source)
    assert source not in str(info.value)


def test_tdata_dir_verification_accepts_matching_accounts(tmp_path):
    from core.converters.verify import verify_tdata_dir
    from core.tdata_read import extract_tdata_archive
    from core.tdata_write import TdataAccount, write_archive

    first = bytes((index * 3 + 1) % 256 for index in range(256))
    second = bytes((index * 7 + 5) % 256 for index in range(256))
    blob = write_archive([
        TdataAccount(telegram_id=100000001, dc_id=2, auth_key=first),
        TdataAccount(telegram_id=200000002, dc_id=4, auth_key=second),
    ])
    archive = tmp_path / "tdata.zip"
    archive.write_bytes(blob)
    folder = extract_tdata_archive(archive, tmp_path / "unpack")
    verify_tdata_dir(folder, [
        {"session": _telethon(2, first), "user_id": 100000001},
        {"session": _telethon(4, second), "user_id": 200000002},
    ])


def test_tdata_dir_verification_rejects_foreign_key(tmp_path):
    from core.converters.verify import verify_tdata_dir
    from core.tdata_read import extract_tdata_archive
    from core.tdata_write import TdataAccount, write_archive

    key = bytes(range(256))
    blob = write_archive([TdataAccount(telegram_id=100000001, dc_id=2, auth_key=key)])
    archive = tmp_path / "tdata.zip"
    archive.write_bytes(blob)
    folder = extract_tdata_archive(archive, tmp_path / "unpack")
    with pytest.raises(ConversionVerifyError, match="auth_key"):
        verify_tdata_dir(folder, [
            {"session": _telethon(2, os.urandom(256)), "user_id": 100000001},
        ])


def test_telethon_session_file_verification(tmp_path):
    from core.converters.verify import verify_telethon_session_file

    target = tmp_path / "a.session"
    conn = sqlite3.connect(target)
    conn.execute(
        "CREATE TABLE sessions (dc_id integer primary key, server_address text, "
        "port integer, auth_key blob, takeout_id integer)"
    )
    conn.execute("INSERT INTO sessions VALUES (?,?,?,?,?)", (2, "149.154.167.51", 443, KEY, None))
    conn.commit()
    conn.close()
    verify_telethon_session_file(target, _telethon())
    with pytest.raises(ConversionVerifyError, match="auth_key"):
        verify_telethon_session_file(target, _telethon(key=os.urandom(256)))


def test_new_upstream_release_does_not_disable_installed_engine(tmp_path, monkeypatch):
    """Выход нового релиза у автора не должен отключать установленную закреплённую сборку."""
    from pathlib import Path

    from core.converters.manager import ConverterManager

    monkeypatch.setattr(Path, "home", classmethod(lambda cls: tmp_path / "home"))
    fake_python = tmp_path / "python"
    fake_python.write_text("", encoding="utf-8")
    manager = ConverterManager(tmp_path / "data")
    manager._states["tgconvertor"] = {
        "active_python": str(fake_python), "installed_version": "0.3.0", "latest_version": "9.9.9",
    }
    assert manager.converter_python("tgconvertor") == fake_python
    row = next(r for r in manager.catalog()["converters"] if r["id"] == "tgconvertor")
    assert row["update_available"] is True
    assert row["can_select"] is True
