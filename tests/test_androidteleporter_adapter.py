"""Мост AndroidTelePorter: контракт воркера и сверка Telethon-сессии."""

from __future__ import annotations

import asyncio
import json
import os
import sqlite3
import sys
from pathlib import Path

import pytest
from telethon.crypto import AuthKey
from telethon.sessions import StringSession

from core.converters import androidteleporter_adapter
from core.converters.androidteleporter_adapter import (
    AndroidTelePorterError,
    from_tgnet,
    to_tgnet,
)

KEY = bytes(range(256))
INTERPRETER = Path(sys.executable)


def _session(dc: int = 2, key: bytes = KEY) -> str:
    session = StringSession()
    session.set_dc(dc, "149.154.167.51", 443)
    session.auth_key = AuthKey(data=key)
    return session.save()


FAKE_TO_TGNET = r'''import json, os, sys
payload = json.loads(sys.stdin.read())
assert payload["session"] not in " ".join(sys.argv)
for part in ("files", "shared_prefs"):
    os.makedirs(os.path.join(payload["output"], part), exist_ok=True)
with open(os.path.join(payload["output"], "files", "tgnet.dat"), "wb") as handle:
    handle.write(b"synthetic")
with open(os.path.join(payload["output"], "shared_prefs", "userconfing.xml"), "wb") as handle:
    handle.write(b"<map/>")
sys.stdout.write(json.dumps({"ok": True, "dc_id": 2, "user_id": payload["user_id"]}))
'''

FAKE_TO_TGNET_WRONG_DC = r'''import json, sys
payload = json.loads(sys.stdin.read())
sys.stdout.write(json.dumps({"ok": True, "dc_id": 5, "user_id": payload["user_id"]}))
'''

FAKE_FROM_TGNET = r'''import json, os, sqlite3, sys
payload = json.loads(sys.stdin.read())
key = bytes(__KEY__)
conn = sqlite3.connect(payload["output"])
conn.execute(
    "CREATE TABLE sessions (dc_id integer primary key, server_address text, "
    "port integer, auth_key blob, takeout_id integer)"
)
conn.execute("INSERT INTO sessions VALUES (?, ?, ?, ?, ?)",
             (2, "149.154.167.51", 443, key, None))
conn.commit()
conn.close()
sys.stdout.write(json.dumps({
    "ok": True, "user_id": 555000111, "dc_id": 2, "bot": False,
}))
'''


def test_to_tgnet_requires_installed_python(tmp_path: Path) -> None:
    with pytest.raises(AndroidTelePorterError, match="не установлен"):
        asyncio.run(to_tgnet(None, _session(), 1, tmp_path / "out"))


def test_to_tgnet_creates_bundle(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(androidteleporter_adapter, "WORKER", FAKE_TO_TGNET)
    result = asyncio.run(to_tgnet(INTERPRETER, _session(), 555000111, tmp_path / "out"))
    assert result == {"user_id": 555000111, "dc_id": 2}
    assert (tmp_path / "out" / "files" / "tgnet.dat").is_file()


def test_to_tgnet_rejects_dc_mismatch(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(androidteleporter_adapter, "WORKER", FAKE_TO_TGNET_WRONG_DC)
    with pytest.raises(AndroidTelePorterError, match="DC"):
        asyncio.run(to_tgnet(INTERPRETER, _session(), 555000111, tmp_path / "out"))


def test_from_tgnet_verifies_written_session(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(
        androidteleporter_adapter, "WORKER",
        FAKE_FROM_TGNET.replace("__KEY__", repr(list(KEY))),
    )
    tgnet = tmp_path / "files" / "tgnet.dat"
    tgnet.parent.mkdir()
    tgnet.write_bytes(b"synthetic")
    userconfig = tmp_path / "shared_prefs" / "userconfing.xml"
    userconfig.parent.mkdir()
    userconfig.write_text("<map/>", encoding="utf-8")
    target = tmp_path / "out.session"
    result = asyncio.run(from_tgnet(INTERPRETER, tgnet, userconfig, target))
    assert result == {"user_id": 555000111, "dc_id": 2, "bot": False}
    assert sqlite3.connect(target).execute("SELECT dc_id FROM sessions").fetchone() == (2,)


def test_from_tgnet_requires_both_files(tmp_path: Path) -> None:
    with pytest.raises(AndroidTelePorterError, match="tgnet.dat"):
        asyncio.run(from_tgnet(INTERPRETER, tmp_path / "a", tmp_path / "b", tmp_path / "c.session"))


real_python = os.environ.get("HOLDER_TEST_ANDPY_PYTHON")


@pytest.mark.skipif(not real_python, reason="нужен AndroidTelePorter (HOLDER_TEST_ANDPY_PYTHON)")
def test_real_engine_roundtrip(tmp_path: Path) -> None:
    interpreter = Path(real_python or "")
    key = bytes((index * 11 + 3) % 256 for index in range(256))
    source = _session(4, key)
    bundle = asyncio.run(to_tgnet(interpreter, source, 555000111, tmp_path / "android"))
    assert bundle["dc_id"] == 4
    restored = asyncio.run(from_tgnet(
        interpreter,
        tmp_path / "android" / "files" / "tgnet.dat",
        tmp_path / "android" / "shared_prefs" / "userconfing.xml",
        tmp_path / "restored.session",
    ))
    assert restored["user_id"] == 555000111
    assert restored["dc_id"] == 4
    parsed = StringSession()
    parsed.set_dc(restored["dc_id"], "149.154.167.51", 443)
    conn = sqlite3.connect(tmp_path / "restored.session")
    row = conn.execute("SELECT dc_id, auth_key FROM sessions").fetchone()
    conn.close()
    assert row[0] == 4 and bytes(row[1]) == key
