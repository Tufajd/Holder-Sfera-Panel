import asyncio
import json
import os
import zipfile
from pathlib import Path

from core.converters.tgconvertor_adapter import convert_telethon_string
from core.export_service import ExportService


def test_worker_bridge_passes_secret_over_stdin_not_argv(tmp_path: Path) -> None:
    fake_python = tmp_path / "fake-python"
    fake_python.write_text(
        "#!/usr/bin/env python3\n"
        "import json,sys,pathlib\n"
        "payload=json.loads(sys.stdin.read())\n"
        "pathlib.Path(payload['output']).write_bytes(b'converted')\n"
        "print(json.dumps({'ok': True}))\n",
        encoding="utf-8",
    )
    fake_python.chmod(0o755)
    output = tmp_path / "account.session"
    result = asyncio.run(convert_telethon_string(
        fake_python, "1:synthetic-secret", "pyrogram", output, user_id=123456
    ))
    assert result == output
    assert output.read_bytes() == b"converted"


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
        Path(output).write_bytes(b"converted")
        return output

    module.convert = fake_convert  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "TGConvertor", module)
    output = tmp_path / "account.session"
    result = asyncio.run(convert_telethon_string(
        None, "1:synthetic-secret", "kurigram", output, user_id=123456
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
