"""Генерация TData: обратная операция к `core/tdata_read.py`.

Собирает `key_datas` и файлы авторизации в формате Telegram Desktop,
шифрует блоки IGE и упаковывает TDF-контейнеры. Перед отдачей архива
обязательна самопроверка собственным читателем.
"""

from __future__ import annotations

import hashlib
import io
import os
import tempfile
import zipfile
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable

from core.errors import TDataConversionError
from core.tdata_read import (
    AUTH_BLOCK, AUTH_KEY_LEN, LOCAL_SALT_LEN, MD5_LEN, TDF_MAGIC, TdataLimits,
    _create_local_key, _file_part, read_tdata_sessions,
)

# Версия TDF-контейнера. Telegram Desktop отбрасывает файл, если версия
# больше версии самого клиента, поэтому пишем нейтральную старую версию:
# так архив читается и старыми, и новыми сборками (клиент сам мигрирует).
VERSION = 1
PREFIX = b"https://td.telegram.org/"
SETTINGS_ITERATIONS = 4  # LocalEncryptNoPwdIterCount из tdesktop
CHUNK = 64 * 1024
SECTION = "Экспорт аккаунтов"

# Версия заголовка TDF, которой помечаем чужие файлы перед выдачей.
# Telegram Desktop отвергает любой файл, версия которого больше версии
# самого клиента ("version too big"), и показывает экран входа. OpenTele2
# всегда штампует свои файлы как 7.3.1 (7003001), поэтому на клиенте 7.2.9
# папка выглядела пустой. 7.2.9 — последний релиз до 7.3: содержимое
# (три блоба key_datas, maps с указателем настроек, блок 75 в файле
# авторизации) ровно того же legacy-формата, что пишет этот клиент, и
# новые сборки читают его штатной миграцией.
DESKTOP_COMPAT_VERSION = 7002009


@dataclass(frozen=True)
class TdataAccount:
    """Минимум для файла авторизации."""

    telegram_id: int
    dc_id: int
    auth_key: bytes


def account_from_session(telegram_id: int, session: str, dc_id: int | None = None) -> TdataAccount:
    """Достать DC и ключ из строки сессии Telethon."""
    from telethon.sessions import StringSession

    parsed = StringSession(session)
    if parsed.auth_key is None or len(parsed.auth_key.key) != AUTH_KEY_LEN:
        raise TDataConversionError("CONVERSION_FAILED")
    return TdataAccount(
        telegram_id=int(telegram_id),
        dc_id=int(dc_id or parsed.dc_id or 2),
        auth_key=parsed.auth_key.key,
    )


def _int32(value: int) -> bytes:
    return int(value).to_bytes(4, "big", signed=True)


def _uint64(value: int) -> bytes:
    return int(value).to_bytes(8, "big", signed=False)


def _qba(data: bytes) -> bytes:
    return len(data).to_bytes(4, "big") + data


def _settings_key(salt: bytes) -> bytes:
    """Ключ settingss: legacy PBKDF2-HMAC-SHA1 без пароля (4 итерации)."""
    return hashlib.pbkdf2_hmac("sha1", b"", salt, SETTINGS_ITERATIONS, AUTH_KEY_LEN)


def _settings_bytes() -> bytes:
    """Пустые настройки TDesktop: валидный зашифрованный контейнер без блоков."""
    salt = os.urandom(LOCAL_SALT_LEN)
    return _tdf(_qba(salt) + _qba(_encrypt_local(b"", _settings_key(salt))))


def _maps_bytes(local_key: bytes) -> bytes:
    """Карта аккаунта `tdata/<HASH>/maps`: три блоба, внутри — пустой поток.

    Файл обязателен: `Account::readMapWith` при его отсутствии возвращает
    Failed и до `readMtpData()` (файл авторизации) дело не доходит — клиент
    показывает экран входа. Пустая карта безопасна: версия ниже клиентской,
    поэтому TDesktop сразу перезапишет её своими настройками.
    """
    return _tdf(_qba(b"") + _qba(b"") + _qba(_encrypt_local(b"", local_key)))


def _tdf(content: bytes) -> bytes:
    """Контейнер TDF$ с MD5-контролем как в читателе."""
    version = VERSION.to_bytes(4, "little")
    digest = hashlib.md5(
        content + len(content).to_bytes(4, "little") + version + TDF_MAGIC,
        usedforsecurity=False,
    ).digest()
    return TDF_MAGIC + version + content + digest


def downgrade_tdata_version(
    directory: Path, version: int = DESKTOP_COMPAT_VERSION
) -> int:
    """Опустить версию заголовка TDF-файлов до читаемой клиентом.

    Пересчитывает MD5 хвоста, содержимое не трогает. Файлы, которые уже
    не новее `version` (и обычные незашифрованные данные вроде `prefix`),
    остаются как есть. Возвращает число переписанных файлов.
    """
    changed = 0
    for path in sorted(Path(directory).rglob("*")):
        if not path.is_file():
            continue
        data = path.read_bytes()
        if len(data) <= len(TDF_MAGIC) + 4 + MD5_LEN or data[:4] != TDF_MAGIC:
            continue
        current = int.from_bytes(data[4:8], "little")
        if current <= version:
            continue
        content = data[8:-MD5_LEN]
        stamp = version.to_bytes(4, "little")
        digest = hashlib.md5(
            content + len(content).to_bytes(4, "little") + stamp + TDF_MAGIC,
            usedforsecurity=False,
        ).digest()
        path.write_bytes(TDF_MAGIC + stamp + content + digest)
        changed += 1
    return changed


def _oldmtp_keys(key: bytes, msg_key: bytes) -> tuple[bytes, bytes]:
    x = 8
    head = msg_key[:16]
    sha1_a = hashlib.sha1(head + key[x:x + 32], usedforsecurity=False).digest()
    sha1_b = hashlib.sha1(key[x + 32:x + 48] + head + key[x + 48:x + 64], usedforsecurity=False).digest()
    sha1_c = hashlib.sha1(key[x + 64:x + 96] + head, usedforsecurity=False).digest()
    sha1_d = hashlib.sha1(head + key[x + 96:x + 128], usedforsecurity=False).digest()
    aes_key = sha1_a[:8] + sha1_b[8:20] + sha1_c[4:16]
    aes_iv = sha1_a[8:20] + sha1_b[:8] + sha1_c[16:20] + sha1_d[:8]
    return aes_key, aes_iv


def _encrypt_local(inner: bytes, key: bytes) -> bytes:
    """Обратное к `_decrypt_local`: длина + IGE + msg_key."""
    from telethon.crypto.aes import AES

    size = 4 + len(inner)
    data = size.to_bytes(4, "little") + inner
    pad = (-len(data)) % 16
    data += os.urandom(pad) if pad else b""
    msg_key = hashlib.sha1(data, usedforsecurity=False).digest()[:MD5_LEN]
    aes_key, aes_iv = _oldmtp_keys(key, msg_key)
    encrypted = AES.encrypt_ige(data, aes_key, aes_iv)
    return msg_key + encrypted


def _serialize(account: TdataAccount) -> bytes:
    # Современный Telegram Desktop всегда пишет wide-тег: два int32 -1,
    # затем uint64 user_id и int32 dc_id.
    out = bytearray()
    out += _int32(-1)
    out += _int32(-1)
    out += _uint64(account.telegram_id)
    out += _int32(account.dc_id)
    out += _int32(1)  # keys_count
    out += _int32(account.dc_id)
    out += account.auth_key
    out += _int32(0)  # temp_keys_count
    return bytes(out)


def build_tdata(accounts: list[TdataAccount], passcode: str = "") -> dict[str, bytes]:
    """Собрать файлы одного TData-каталога (без zip)."""
    if not accounts:
        raise TDataConversionError("NOTHING_TO_IMPORT")
    salt = os.urandom(LOCAL_SALT_LEN)
    local_key = os.urandom(AUTH_KEY_LEN)
    passkey = _create_local_key(salt, passcode.encode("utf-8"))

    info = bytearray()
    info += _int32(len(accounts))
    for index in range(len(accounts)):
        info += _int32(index)
    info += _int32(0)  # активный аккаунт — первый
    # Legacy key_datas: ровно три блоба. Современный Telegram Desktop
    # распознаёт его и сам мигрирует в новый формат, а старые версии
    # читают напрямую — это максимально совместимый вариант.
    key_datas = _tdf(
        _qba(salt)
        + _qba(_encrypt_local(local_key, passkey))
        + _qba(_encrypt_local(bytes(info), local_key))
    )
    files: dict[str, bytes] = {
        "key_datas": key_datas,
        "prefix": PREFIX,
        "usertag": os.urandom(8),
        "settingss": _settings_bytes(),
    }
    for index, account in enumerate(accounts):
        stem = "data" if index == 0 else f"data#{index + 1}"
        part = _file_part(stem)
        inner = _int32(AUTH_BLOCK) + _qba(_serialize(account))
        files[f"{part}s"] = _tdf(_qba(_encrypt_local(inner, local_key)))
        files[f"{part}/maps"] = _maps_bytes(local_key)
    return files


def _zip_tdata(files: dict[str, bytes], prefix: str = "tdata/") -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, data in files.items():
            archive.writestr(prefix + name, data)
    return buffer.getvalue()


def _self_check(blob: bytes, passcode: str, expected: int) -> None:
    """Прочитать собственный архив и сравнить число сессий."""
    with tempfile.TemporaryDirectory() as work:
        archive = Path(work) / "check.zip"
        archive.write_bytes(blob)
        try:
            sessions = read_tdata_sessions(
                archive, Path(work) / "unpack", passcode,
                TdataLimits(max_accounts=max(1, expected), hard_ceiling=max(64, expected)),
            )
        except Exception as exc:  # noqa: BLE001 — самопроверка обязательна
            raise TDataConversionError("TDATA_WRITE_FAILED") from exc
    if len(sessions) != expected:
        raise TDataConversionError("TDATA_WRITE_FAILED")


def write_archive(
    accounts: list[TdataAccount], *, passcode: str = "", mode: str = "single_common"
) -> bytes:
    """Собрать zip с TData и проверить его собственным читателем."""
    if not accounts:
        raise TDataConversionError("NOTHING_TO_IMPORT")
    if mode == "separate":
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
            for index, account in enumerate(accounts, start=1):
                files = build_tdata([account], passcode)
                blob = _zip_tdata(files)
                _self_check(blob, passcode, 1)
                prefix = f"account_{index}/tdata/"
                for name, data in files.items():
                    archive.writestr(prefix + name, data)
        return buffer.getvalue()
    files = build_tdata(accounts, passcode)
    blob = _zip_tdata(files)
    _self_check(blob, passcode, len(accounts))
    return blob


def write_to(accounts: Iterable[TdataAccount], target: Path, *, passcode: str = "",
             mode: str = "single_common") -> int:
    """Записать zip в файл атомарно и вернуть размер."""
    data = write_archive(list(accounts), passcode=passcode, mode=mode)
    tmp = target.with_suffix(target.suffix + ".tmp")
    tmp.write_bytes(data)
    tmp.replace(target)
    return len(data)
