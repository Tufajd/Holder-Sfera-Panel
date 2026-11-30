"""Структурная проверка экспортных архивов до выдачи пользователю.

Проверяются ZIP (CRC, пути, обязательные файлы) и TDF-контейнеры.
Это не доказательство совместимости с Telegram Desktop: для Desktop
используется официальная авторизация, а здесь контролируется целостность
резервной копии Holder.
"""

from __future__ import annotations

import hashlib
import io
import json
import re
import zipfile
from pathlib import PurePosixPath
from typing import Iterable

from core.errors import ExportError

TDF_MAGIC = b"TDF$"
AUTH_NAME = re.compile(r"^[0-9A-F]{16}s$")
KEY_DATA_MAGIC = 0x4B443200


def _open(blob: bytes, stage: str) -> zipfile.ZipFile:
    if not blob:
        raise ExportError("EXPORT_ARCHIVE_CORRUPTED", stage=stage)
    try:
        return zipfile.ZipFile(io.BytesIO(blob))
    except zipfile.BadZipFile as exc:
        raise ExportError("EXPORT_ARCHIVE_CORRUPTED", stage=stage) from exc
    except Exception as exc:  # noqa: BLE001 — граница ZIP
        raise ExportError("EXPORT_ARCHIVE_CORRUPTED", stage=stage) from exc


def _check_paths(names: Iterable[str], stage: str) -> None:
    for name in names:
        raw = name.replace("\\", "/")
        pure = PurePosixPath(raw)
        if not raw or raw.startswith("/") or ".." in pure.parts or (len(raw) > 1 and raw[1] == ":"):
            raise ExportError("EXPORT_PATH_INVALID", stage=stage)


def _check_crc(archive: zipfile.ZipFile, stage: str) -> None:
    try:
        bad = archive.testzip()
    except Exception as exc:  # noqa: BLE001
        raise ExportError("EXPORT_ARCHIVE_CORRUPTED", stage=stage) from exc
    if bad is not None:
        raise ExportError(
            "EXPORT_ARCHIVE_CORRUPTED", f"CRC не совпал: {bad}", stage=stage
        )


def validate_zip(
    blob: bytes, required: Iterable[str], *, stage: str
) -> list[str]:
    """Проверить ZIP: открытие, пути, CRC и наличие обязательных файлов."""
    archive = _open(blob, stage)
    try:
        names = archive.namelist()
        _check_paths(names, stage)
        present = set(names)
        missing = [name for name in required if name not in present]
        if missing:
            raise ExportError(
                "EXPORT_MISSING_FILES",
                "Нет файлов: " + ", ".join(sorted(missing)[:5]), stage=stage,
            )
        _check_crc(archive, stage)
        return names
    finally:
        archive.close()


def validate_telethon_archive(
    blob: bytes, manifest: dict, *, stage: str = "telethon"
) -> list[str]:
    """Проверить пакет Holder: manifest + сессии (файлы или encrypted JSONL)."""
    names = validate_zip(blob, {"manifest.json"}, stage=stage)
    if not isinstance(manifest, dict) or manifest.get("format") != "telethon":
        raise ExportError("EXPORT_VALIDATION_FAILED", "Неверный manifest пакета.", stage=stage)
    items = manifest.get("items")
    if not isinstance(items, list) or not items:
        raise ExportError("EXPORT_SOURCE_INVALID", "В пакете нет аккаунтов.", stage=stage)
    if manifest.get("crypto"):
        if "sessions.jsonl.enc" not in names:
            raise ExportError("EXPORT_MISSING_FILES", "Нет sessions.jsonl.enc.", stage=stage)
    else:
        missing = [
            str(item.get("session_file"))
            for item in items
            if isinstance(item, dict) and item.get("session_file") not in names
        ]
        if missing:
            raise ExportError(
                "EXPORT_MISSING_FILES",
                "Нет файлов сессий: " + ", ".join(missing[:3]), stage=stage,
            )
    return names


def _tdf_payload(data: bytes, stage: str) -> bytes:
    """Проверить TDF-контейнер и вернуть его содержимое."""
    if len(data) < len(TDF_MAGIC) + 4 + 16 or data[:4] != TDF_MAGIC:
        raise ExportError("EXPORT_VALIDATION_FAILED", "Файл не является TDF.", stage=stage)
    version = data[4:8]
    content = data[8:-16]
    digest = hashlib.md5(
        content + len(content).to_bytes(4, "little") + version + TDF_MAGIC,
        usedforsecurity=False,
    ).digest()
    if digest != data[-16:]:
        raise ExportError("EXPORT_ARCHIVE_CORRUPTED", "TDF: неверная контрольная сумма.", stage=stage)
    return content


def _read_qba(content: bytes, offset: int) -> tuple[bytes, int]:
    if offset + 4 > len(content):
        raise ExportError("EXPORT_VALIDATION_FAILED", "TDF: обрезанный блок.")
    size = int.from_bytes(content[offset:offset + 4], "big")
    end = offset + 4 + size
    if end > len(content):
        raise ExportError("EXPORT_VALIDATION_FAILED", "TDF: блок выходит за границы.")
    return content[offset + 4:end], end


def _validate_key_datas(data: bytes, stage: str) -> None:
    content = _tdf_payload(data, stage)
    salt, pos = _read_qba(content, 0)
    key_enc, pos = _read_qba(content, pos)
    info_enc, pos = _read_qba(content, pos)
    if len(salt) != 32:
        raise ExportError("EXPORT_VALIDATION_FAILED", "key_datas: неверная соль.", stage=stage)
    if len(key_enc) != 288:
        raise ExportError("EXPORT_VALIDATION_FAILED", "key_datas: неверный размер ключа.", stage=stage)
    if len(info_enc) < 32:
        raise ExportError("EXPORT_VALIDATION_FAILED", "key_datas: пустая информация.", stage=stage)
    # Современный trailer допустим, но не обязателен.
    if pos < len(content):
        trailer, _ = _read_qba(content, pos)
        if len(trailer) >= 16 and int.from_bytes(trailer[:4], "big") == KEY_DATA_MAGIC:
            if int.from_bytes(trailer[4:8], "big") > 2:
                raise ExportError("EXPORT_VALIDATION_FAILED", "key_datas: новый формат.", stage=stage)


def validate_tdata_archive(
    blob: bytes, accounts: int, *, mode: str = "single_common", stage: str = "tdata"
) -> list[str]:
    """Проверить структуру TData: key_datas, prefix/usertag, auth-файлы."""
    names = validate_zip(blob, set(), stage=stage)
    archive = _open(blob, stage)
    try:
        folders = {}
        for name in names:
            if name.endswith("/key_datas") or name == "key_datas":
                folder = name.rsplit("/", 1)[0] + "/" if "/" in name else ""
                expected = 1 if mode == "separate" else accounts
                if expected <= 0:
                    raise ExportError("EXPORT_MISSING_FILES", "Нет аккаунтов для TData.", stage=stage)
                folders[folder] = 0
        if not folders:
            raise ExportError("EXPORT_MISSING_FILES", "Нет key_datas.", stage=stage)
        if mode == "separate" and len(folders) != accounts:
            raise ExportError(
                "EXPORT_MISSING_FILES",
                f"Ожидалось {accounts} отдельных TData, найдено {len(folders)}.",
                stage=stage,
            )
        for folder in folders:
            prefix = folder + "prefix"
            usertag = folder + "usertag"
            settings = folder + "settingss"
            if prefix not in names or usertag not in names or settings not in names:
                raise ExportError(
                    "EXPORT_MISSING_FILES",
                    f"Нет prefix/usertag/settingss в {folder or 'tdata'}.", stage=stage,
                )
            key_name = folder + "key_datas"
            _validate_key_datas(archive.read(key_name), stage)
            _tdf_payload(archive.read(settings), stage)
            auths = [
                name for name in names
                if name.startswith(folder)
                and "/" not in name[len(folder):]
                and AUTH_NAME.match(name[len(folder):])
            ]
            expected = accounts if mode != "separate" else 1
            if len(auths) != expected:
                raise ExportError(
                    "EXPORT_MISSING_FILES",
                    f"Ожидалось auth-файлов {expected}, найдено {len(auths)}.",
                    stage=stage,
                )
            for auth in auths:
                _tdf_payload(archive.read(auth), stage)
        return names
    finally:
        archive.close()


def validate_written_file(path, *, kind: str, accounts: int, mode: str = "single_common") -> None:
    """Проверить уже записанный файл: размер, ZIP/TDF и структура."""
    data = path.read_bytes()
    if not data:
        raise ExportError("EXPORT_ARCHIVE_CORRUPTED", "Пустой файл.", stage="write")
    if kind == "tdata":
        validate_tdata_archive(data, accounts, mode=mode, stage="write")
    else:
        archive = _open(data, "write")
        try:
            names = archive.namelist()
            _check_paths(names, "write")
            _check_crc(archive, "write")
            if "manifest.json" not in names:
                raise ExportError("EXPORT_MISSING_FILES", "Нет manifest.json.", stage="write")
            manifest = json.loads(archive.read("manifest.json"))
        except ExportError:
            raise
        except Exception as exc:  # noqa: BLE001
            raise ExportError("EXPORT_ARCHIVE_CORRUPTED", stage="write") from exc
        finally:
            archive.close()
        validate_telethon_archive(data, manifest, stage="write")
