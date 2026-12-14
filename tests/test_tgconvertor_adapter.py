import asyncio
import json
import os
import sqlite3
import sys
import zipfile
from pathlib import Path

import pytest

from core.converters.tgconvertor_adapter import TGConvertorError, convert_telethon_string
from core.export_service import ExportService

KEY = bytes(range(256))
posix_only = pytest.mark.skipif(
    os.name == "nt", reason="поддельный воркер — исполняемый скрипт, только POSIX"
)


def _source_session(key: bytes) -> str:
    from telethon.crypto import AuthKey
    from telethon.sessions import StringSession

    session = StringSession()
    session.set_dc(2, "149.154.167.51", 443)
    session.auth_key = AuthKey(data=key)
    return session.save()


def _write_pyrogram(path: Path, key: bytes, user_id: int) -> None:
    conn = sqlite3.connect(path)
    conn.execute(
        "CREATE TABLE sessions (dc_id INTEGER PRIMARY KEY, api_id INTEGER, test_mode INTEGER, "
        "auth_key BLOB, date INTEGER NOT NULL, user_id INTEGER, is_bot INTEGER)"
    )
    conn.execute("INSERT INTO sessions VALUES (?,?,?,?,?,?,?)", (2, 1, 0, key, 0, user_id, 0))
    conn.commit()
    conn.close()


def _fake_worker(tmp_path: Path, key: bytes) -> Path:
    """Поддельный процесс-конвертер: пишет Pyrogram-сессию с заданным ключом."""
    script = tmp_path / "fake-worker.py"
    script.write_text(
        "import json,sys,sqlite3\n"
        "payload=json.loads(sys.stdin.read())\n"
        "assert payload['session'] not in ' '.join(sys.argv)\n"
        "db=sqlite3.connect(payload['output'])\n"
        "db.execute('CREATE TABLE sessions (dc_id INTEGER PRIMARY KEY, api_id INTEGER, test_mode INTEGER,"
        " auth_key BLOB, date INTEGER NOT NULL, user_id INTEGER, is_bot INTEGER)')\n"
        f"db.execute('INSERT INTO sessions VALUES (2,1,0,?,0,?,0)', (bytes.fromhex('{key.hex()}'), payload['user_id']))\n"
        "db.commit(); db.close()\n"
        "print(json.dumps({'ok': True}))\n",
        encoding="utf-8",
    )
    if os.name == "nt":
        wrapper = tmp_path / "fake-python.cmd"
        wrapper.write_text(
            f'@echo off\r\n"{sys.executable}" "{script}" %*\r\n', encoding="utf-8"
        )
        return wrapper
    script.chmod(0o755)
    return script


@posix_only
def test_worker_bridge_passes_secret_over_stdin_not_argv(tmp_path: Path) -> None:
    output = tmp_path / "account.session"
    result = asyncio.run(convert_telethon_string(
        _fake_worker(tmp_path, KEY), _source_session(KEY), "pyrogram", output, user_id=123456
    ))
    assert result == output
    assert output.stat().st_size > 0


@posix_only
def test_worker_result_with_foreign_key_is_rejected_and_removed(tmp_path: Path) -> None:
    output = tmp_path / "account.session"
    with pytest.raises(TGConvertorError, match="проверку"):
        asyncio.run(convert_telethon_string(
            _fake_worker(tmp_path, bytes(reversed(range(256)))),
            _source_session(KEY), "pyrogram", output, user_id=123456,
        ))
    assert not output.exists()


def test_converted_archive_contains_manifest_and_sessions(tmp_path: Path) -> None:
    session = tmp_path / "account.session"
    session.write_bytes(b"synthetic-session")
    manifest = {
        "schema_version": 1, "format": "tgconvertor", "target_format": "pyrogram",
        "items": [{"account_id": 1, "file": session.name}],
    }
    blob = ExportService._build_converted_archive(manifest, [session], None)
    ExportService._validate_converted_archive(blob, 1, "pyrogram", encrypted=False)
    import io
    with zipfile.ZipFile(io.BytesIO(blob)) as archive:
        assert "sessions/account.session" in archive.namelist()


def test_converted_archive_password_wraps_payload(tmp_path: Path) -> None:
    session = tmp_path / "account.txt"
    session.write_text("synthetic-gramjs", encoding="utf-8")
    manifest = {
        "schema_version": 1, "format": "tgconvertor", "target_format": "gramjs",
        "items": [{"account_id": 1, "file": session.name}],
    }
    blob = ExportService._build_converted_archive(manifest, [session], "test-password")
    ExportService._validate_converted_archive(blob, 1, "gramjs", encrypted=True)


def test_in_process_conversion_maps_kurigram_to_pyrogram_backend(
    monkeypatch, tmp_path: Path
) -> None:
    import sys
    import types

    captured: dict[str, object] = {}
    module = types.ModuleType("TGConvertor")
    module.__version__ = "0.3.0"

    async def fake_convert(
        source, from_format, to_format, output=None, *,
        user_id=None, input_type="auto", backend="auto", **kwargs,
    ):
        captured.update({
            "from_format": from_format, "to_format": to_format,
            "backend": backend, "user_id": user_id, "input_type": input_type,
        })
        _write_pyrogram(Path(output), KEY, int(user_id))
        return output

    module.convert = fake_convert  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "TGConvertor", module)
    output = tmp_path / "account.session"
    result = asyncio.run(convert_telethon_string(
        None, _source_session(KEY), "kurigram", output, user_id=123456
    ))
    assert result == output
    assert captured["from_format"] == "telethon"
    assert captured["to_format"] == "pyrogram"
    assert captured["backend"] == "kurigram"
    assert captured["input_type"] == "string"


def test_in_process_conversion_requires_bundled_tgconvertor(
    monkeypatch, tmp_path: Path
) -> None:
    import sys

    monkeypatch.setitem(sys.modules, "TGConvertor", None)
    output = tmp_path / "account.session"
    try:
        asyncio.run(convert_telethon_string(
            None, "1:synthetic-secret", "pyrogram", output, user_id=123456
        ))
    except Exception as exc:
        assert type(exc).__name__ == "TGConvertorError"
        assert "не установлен" in str(exc)
    else:
        raise AssertionError("missing TGConvertor must fail")
    assert not output.exists()
