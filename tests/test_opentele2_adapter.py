"""Мост OpenTele2: контракт воркера, секреты в stdin, проверка результата."""

from __future__ import annotations

import asyncio
import json
import os
import sys
from pathlib import Path

import pytest
from telethon.crypto import AuthKey
from telethon.sessions import StringSession

from core.converters import opentele2_adapter
from core.converters.opentele2_adapter import (
    OpenTele2Error,
    read_tdata,
    write_tdata,
)
from core.tdata_write import DESKTOP_COMPAT_VERSION

KEY = bytes(range(256))
INTERPRETER = Path(sys.executable)


def _session(dc: int = 2, key: bytes = KEY) -> str:
    session = StringSession()
    session.set_dc(dc, "149.154.167.51", 443)
    session.auth_key = AuthKey(data=key)
    return session.save()


FAKE_WRITE = r'''import hashlib, json, os, sys
payload = json.loads(sys.stdin.read())
assert payload["accounts"][0]["session"] not in " ".join(sys.argv)
assert payload["passcode"] == ""
out = payload["output"]
os.makedirs(out, exist_ok=True)
content = b"fake"
stamp = (7003001).to_bytes(4, "little")
digest = hashlib.md5(content + len(content).to_bytes(4, "little") + stamp + b"TDF$").digest()
with open(os.path.join(out, "key_datas"), "wb") as handle:
    handle.write(b"TDF$" + stamp + content + digest)
sys.stdout.write(json.dumps({"ok": True, "accounts": len(payload["accounts"])}))
'''

FAKE_READ = r'''import json, os, sys
payload = json.loads(sys.stdin.read())
items = [{"session": "__SESSION__", "user_id": 777, "dc_id": 2}]
fd = os.open(payload["output"], os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
with os.fdopen(fd, "w", encoding="utf-8") as handle:
    json.dump(items, handle)
sys.stdout.write(json.dumps({"ok": True, "count": 1}))
'''

FAKE_FAIL = r'''import json, sys
payload = json.loads(sys.stdin.read())
assert payload["accounts"][0]["session"] not in " ".join(sys.argv)
sys.stderr.write("SyntheticError: не удалось собрать tdata")
raise SystemExit(2)
'''


def test_write_requires_installed_python(tmp_path: Path) -> None:
    with pytest.raises(OpenTele2Error, match="не установлен"):
        asyncio.run(write_tdata(None, [{"session": _session(), "user_id": 1}], tmp_path / "td"))


def test_write_rejects_sources_without_user_id(tmp_path: Path) -> None:
    with pytest.raises(OpenTele2Error, match="user ID"):
        asyncio.run(write_tdata(INTERPRETER, [{"session": _session()}], tmp_path / "td"))


def test_write_passes_session_over_stdin_and_verifies(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(opentele2_adapter, "WORKER", FAKE_WRITE)
    seen: list[list[dict[str, object]]] = []
    monkeypatch.setattr(opentele2_adapter, "verify_tdata_dir",
                        lambda path, accounts, passcode="": seen.append(accounts))
    result = asyncio.run(
        write_tdata(INTERPRETER, [{"session": _session(), "user_id": 777}], tmp_path / "td")
    )
    assert result == tmp_path / "td"
    assert seen and seen[0][0]["user_id"] == 777
    stamped = (tmp_path / "td" / "key_datas").read_bytes()
    assert int.from_bytes(stamped[4:8], "little") == DESKTOP_COMPAT_VERSION


def test_write_worker_failure_is_reported(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(opentele2_adapter, "WORKER", FAKE_FAIL)
    with pytest.raises(OpenTele2Error, match="SyntheticError"):
        asyncio.run(
            write_tdata(INTERPRETER, [{"session": _session(), "user_id": 777}], tmp_path / "td")
        )


def test_write_refuses_existing_target(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(opentele2_adapter, "WORKER", FAKE_WRITE)
    target = tmp_path / "td"
    target.mkdir()
    with pytest.raises(FileExistsError):
        asyncio.run(write_tdata(INTERPRETER, [{"session": _session(), "user_id": 777}], target))


def test_read_returns_parsed_sessions(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(opentele2_adapter, "WORKER", FAKE_READ.replace("__SESSION__", _session()))
    tdata = tmp_path / "tdata"
    tdata.mkdir()
    items = asyncio.run(read_tdata(INTERPRETER, tdata, tmp_path / "out.json"))
    assert items == [{"session": _session(), "user_id": 777, "dc_id": 2}]


def test_read_rejects_broken_session(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(opentele2_adapter, "WORKER", FAKE_READ.replace("__SESSION__", "1:garbage"))
    tdata = tmp_path / "tdata"
    tdata.mkdir()
    with pytest.raises(OpenTele2Error, match="некорректную сессию"):
        asyncio.run(read_tdata(INTERPRETER, tdata, tmp_path / "out.json"))


def test_import_converter_carries_limits_flag(tmp_path: Path) -> None:
    converter = opentele2_adapter.import_converter(None)
    assert getattr(converter, "accepts_limits", False) is True
    with pytest.raises(OpenTele2Error, match="не установлен"):
        converter(tmp_path / "a.zip", tmp_path / "work", "", None)


real_python = os.environ.get("HOLDER_TEST_OPENTELE2_PYTHON")


@pytest.mark.skipif(not real_python, reason="нужен установленный OpenTele2 (HOLDER_TEST_OPENTELE2_PYTHON)")
def test_real_engine_roundtrip(tmp_path: Path) -> None:
    interpreter = Path(real_python or "")
    first = _session(2, bytes((index * 3 + 1) % 256 for index in range(256)))
    second = _session(4, bytes((index * 5 + 7) % 256 for index in range(256)))
    accounts = [
        {"session": first, "user_id": 100000001},
        {"session": second, "user_id": 200000002},
    ]
    folder = asyncio.run(write_tdata(interpreter, accounts, tmp_path / "tdata"))
    items = asyncio.run(read_tdata(interpreter, folder, tmp_path / "sessions.json"))
    assert {item["user_id"] for item in items} == {100000001, 200000002}
    by_user = {item["user_id"]: item for item in items}
    for expected in accounts:
        actual = StringSession(by_user[expected["user_id"]]["session"])
        source = StringSession(expected["session"])
        assert actual.dc_id == source.dc_id
        assert bytes(actual.auth_key.key) == bytes(source.auth_key.key)
