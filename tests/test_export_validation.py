"""Структурная проверка экспортных архивов на синтетических данных."""

from __future__ import annotations

import io
import json
import os
import zipfile

import pytest

from core.errors import ExportError
from core.export_validation import (
    validate_tdata_archive, validate_telethon_archive, validate_zip,
)
from core.tdata_read import TdataLimits, read_tdata_sessions
from core.tdata_write import TdataAccount, write_archive


def _zip(entries: dict[str, bytes], *, stored: bool = False) -> bytes:
    buffer = io.BytesIO()
    mode = zipfile.ZIP_STORED if stored else zipfile.ZIP_DEFLATED
    with zipfile.ZipFile(buffer, "w", mode) as archive:
        for name, data in entries.items():
            archive.writestr(name, data)
    return buffer.getvalue()


def _telethon_manifest(session_file: str = "sessions/101.session") -> dict:
    return {
        "schema_version": 1,
        "format": "telethon",
        "items": [{"account_id": 1, "telegram_id": 101, "session_file": session_file}],
    }


def test_valid_zip_and_telethon_manifest():
    manifest = _telethon_manifest()
    blob = _zip({
        "manifest.json": json.dumps(manifest).encode(),
        "sessions/101.session": b"sqlite",
    })
    names = validate_zip(blob, {"manifest.json"}, stage="test")
    assert "sessions/101.session" in names
    assert validate_telethon_archive(blob, manifest, stage="test")


def test_corrupted_crc_rejected():
    blob = _zip({"manifest.json": b"{}", "sessions/101.session": b"hello"}, stored=True)
    index = blob.find(b"hello")
    assert index > 0
    broken = bytearray(blob)
    broken[index] ^= 0xFF
    with pytest.raises(ExportError) as info:
        validate_zip(bytes(broken), {"manifest.json"}, stage="test")
    assert info.value.error_code == "EXPORT_ARCHIVE_CORRUPTED"


def test_invalid_paths_rejected():
    blob = _zip({"manifest.json": b"{}", "../evil": b"x"})
    with pytest.raises(ExportError) as info:
        validate_zip(blob, {"manifest.json"}, stage="test")
    assert info.value.error_code == "EXPORT_PATH_INVALID"


def test_missing_required_files():
    blob = _zip({"manifest.json": json.dumps(_telethon_manifest()).encode()})
    with pytest.raises(ExportError) as info:
        validate_telethon_archive(blob, _telethon_manifest(), stage="test")
    assert info.value.error_code == "EXPORT_MISSING_FILES"


def test_truncated_zip_is_corrupted():
    blob = _zip({"manifest.json": b"{}"})
    with pytest.raises(ExportError) as info:
        validate_zip(blob[: len(blob) // 2], {"manifest.json"}, stage="test")
    assert info.value.error_code == "EXPORT_ARCHIVE_CORRUPTED"


def test_tdata_structure_validation(tmp_path):
    accounts = [TdataAccount(8_000_000_000 + i, 2, os.urandom(256)) for i in range(3)]
    blob = write_archive(accounts)
    assert validate_tdata_archive(blob, 3, stage="test")
    archive = tmp_path / "ok.zip"
    archive.write_bytes(blob)
    sessions = read_tdata_sessions(
        archive, tmp_path / "work", "", TdataLimits(max_accounts=3)
    )
    assert len(sessions) == 3


def test_tdata_missing_service_files():
    accounts = [TdataAccount(1, 2, os.urandom(256))]
    blob = write_archive(accounts)
    with zipfile.ZipFile(io.BytesIO(blob)) as archive:
        key = archive.read("tdata/key_datas")
    broken = _zip({"tdata/key_datas": key})
    with pytest.raises(ExportError) as info:
        validate_tdata_archive(broken, 1, stage="test")
    assert info.value.error_code == "EXPORT_MISSING_FILES"


def test_repeated_tdata_export_is_stable(tmp_path):
    accounts = [TdataAccount(8_000_000_000 + i, 2, os.urandom(256)) for i in range(3)]
    keys = []
    for index in range(2):
        blob = write_archive(accounts)
        archive = tmp_path / f"repeat-{index}.zip"
        archive.write_bytes(blob)
        sessions = read_tdata_sessions(
            archive, tmp_path / f"work-{index}", "", TdataLimits(max_accounts=3)
        )
        keys.append([s.session for s in sessions])
        assert validate_tdata_archive(blob, 3, stage="test")
    assert keys[0] == keys[1]
