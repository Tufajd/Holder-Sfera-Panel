"""Разбор TData (Telegram Desktop) без сторонних библиотек.

Из архива извлекается только содержимое: ссылки, устройства и необычные
типы файлов отклоняются. Из `tdata` читаются `key_datas` и файл
авторизации аккаунта, после чего собирается обычная строка Telethon.
Пароль локального шифрования и ключи API в текст ошибок не попадают.
"""

from __future__ import annotations

import hashlib
import os
import shutil
import stat
import tarfile
import zipfile
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

from core.errors import TDataConversionError

TDF_MAGIC = b"TDF$"
AUTH_BLOCK = 75
AUTH_KEY_LEN = 256
MD5_LEN = 16
LOCAL_SALT_LEN = 32
KEY_ITERATIONS_PASSCODE = 100000
LEGACY_KDF_VERSION = 2001014
LEGACY_ITERATIONS_PASSCODE = 4000
LEGACY_ITERATIONS_NONE = 4
LEGACY_KEY_LEN = 136
DC_ADDRESS = {
    1: "149.154.175.53",
    2: "149.154.167.51",
    3: "149.154.175.100",
    4: "149.154.167.91",
    5: "91.108.56.130",
}
DC_PORT = 443
EXTRACT_MAX_BYTES = 512 * 1024 * 1024
EXTRACT_MAX_FILES = 20000
EXTRACT_MAX_DEPTH = 6
SERVICE_FILE_MAX_BYTES = 8 * 1024 * 1024
CHUNK = 64 * 1024

ARCHIVE_SUFFIXES = (".zip", ".tar.gz", ".tgz")


@dataclass(frozen=True)
class TdataLimits:
    """Пределы разбора TData, которые можно менять в настройках панели."""

    max_accounts: int = 10
    extract_max_bytes: int = EXTRACT_MAX_BYTES
    extract_max_files: int = EXTRACT_MAX_FILES
    extract_max_depth: int = EXTRACT_MAX_DEPTH
    service_file_max_bytes: int = SERVICE_FILE_MAX_BYTES
    hard_ceiling: int = 64


DEFAULT_LIMITS = TdataLimits()


@dataclass(frozen=True)
class TdataSession:
    """Одна сессия из архива TData с метаданными без сети."""

    index: int
    session: str
    user_id: int | None = None
    dc_id: int = 0
    active: bool = False
    slot: str = "data"


class _FormatError(Exception):
    """Внутренний сбой разбора; наружу выходит только TDataConversionError."""


class _DecryptError(Exception):
    """Ключ не подошёл к зашифрованному блоку."""


class _Reader:
    """Чтение данных в порядке QDataStream (big-endian)."""

    def __init__(self, data: bytes) -> None:
        self._data = data
        self._pos = 0

    def take(self, size: int) -> bytes:
        end = self._pos + size
        if size < 0 or end > len(self._data):
            raise _FormatError("данные закончились")
        value = self._data[self._pos:end]
        self._pos = end
        return value

    def uint32(self) -> int:
        return int.from_bytes(self.take(4), "big")

    def int32(self) -> int:
        return int.from_bytes(self.take(4), "big", signed=True)

    def uint64(self) -> int:
        return int.from_bytes(self.take(8), "big")

    def qbytearray(self) -> bytes:
        size = self.uint32()
        if size == 0xFFFFFFFF:
            return b""
        return self.take(size)

    def at_end(self) -> bool:
        return self._pos >= len(self._data)


def read_tdata_dir(
    tdata: Path, passcode: str = "", limits: TdataLimits | None = None
) -> list[TdataSession]:
    """Прочитать уже распакованный каталог `tdata`."""
    return _sessions_from_tdata(Path(tdata), passcode, limits or DEFAULT_LIMITS)


def extract_tdata_archive(
    archive: Path, target: Path, limits: TdataLimits | None = None
) -> Path:
    """Безопасно распаковать архив и вернуть каталог с `key_datas`."""
    policy = limits or DEFAULT_LIMITS
    target = Path(target)
    target.mkdir(parents=True, exist_ok=True)
    _extract(Path(archive), target, policy)
    tdata = _find_tdata(target)
    if tdata is None:
        raise TDataConversionError("MISSING_TDATA_FILES")
    return tdata


def read_tdata_sessions(
    archive: Path,
    workdir: Path,
    passcode: str = "",
    limits: TdataLimits | None = None,
) -> list[TdataSession]:
    """Распаковать архив и собрать все сессии Telethon из TData.

    Порядок: активный аккаунт Telegram Desktop первым, затем остальные.

    Raises:
        TDataConversionError: Архив, пароль или структура TData не подошли.
    """
    policy = limits or DEFAULT_LIMITS
    target = Path(workdir)
    try:
        target.mkdir(parents=True, exist_ok=True)
        _extract(Path(archive), target, policy)
        tdata = _find_tdata(target)
        if tdata is None:
            raise TDataConversionError("MISSING_TDATA_FILES")
        return _sessions_from_tdata(tdata, passcode, policy)
    finally:
        shutil.rmtree(target, ignore_errors=True)


def read_tdata_session(
    archive: Path, workdir: Path, passcode: str = "", limits: TdataLimits | None = None
) -> str:
    """Собрать строку сессии активного аккаунта из TData."""
    sessions = read_tdata_sessions(archive, workdir, passcode, limits)
    if not sessions:
        raise TDataConversionError("CONVERSION_FAILED")
    return sessions[0].session


def _extract(archive: Path, target: Path, limits: TdataLimits) -> None:
    name = archive.name.lower()
    if name.endswith(".zip"):
        _extract_zip(archive, target, limits)
    elif name.endswith((".tar.gz", ".tgz")):
        _extract_tar(archive, target, limits)
    else:
        raise TDataConversionError("INVALID_ARCHIVE")


def _extract_zip(archive: Path, target: Path, limits: TdataLimits) -> None:
    try:
        with zipfile.ZipFile(archive) as bundle:
            total = 0
            budget = limits.extract_max_bytes
            count = 0
            for info in bundle.infolist():
                if info.is_dir():
                    continue
                count += 1
                if count > limits.extract_max_files:
                    raise TDataConversionError("INVALID_ARCHIVE")
                if info.flag_bits & 0x1:
                    raise TDataConversionError("INVALID_ARCHIVE")
                mode = (info.external_attr >> 16) & 0o170000
                if mode == stat.S_IFLNK:
                    raise TDataConversionError("INVALID_ARCHIVE")
                if info.file_size > limits.extract_max_bytes:
                    raise TDataConversionError("INVALID_ARCHIVE")
                total += info.file_size
                if total > limits.extract_max_bytes:
                    raise TDataConversionError("INVALID_ARCHIVE")
                path = _safe_path(target, info.filename, limits)
                if path is None:
                    continue
                path.parent.mkdir(parents=True, exist_ok=True)
                with bundle.open(info) as source, path.open("wb") as out:
                    budget -= _copy_limited(source, out, budget)
    except TDataConversionError:
        raise
    except (zipfile.BadZipFile, OSError, RuntimeError) as exc:
        raise TDataConversionError("INVALID_ARCHIVE") from exc


def _extract_tar(archive: Path, target: Path, limits: TdataLimits) -> None:
    try:
        with tarfile.open(archive, mode="r:gz") as bundle:
            total = 0
            budget = limits.extract_max_bytes
            count = 0
            for member in bundle:
                if member.isdir():
                    continue
                if not member.isreg():
                    raise TDataConversionError("INVALID_ARCHIVE")
                count += 1
                if count > limits.extract_max_files:
                    raise TDataConversionError("INVALID_ARCHIVE")
                if member.size > limits.extract_max_bytes:
                    raise TDataConversionError("INVALID_ARCHIVE")
                total += member.size
                if total > limits.extract_max_bytes:
                    raise TDataConversionError("INVALID_ARCHIVE")
                path = _safe_path(target, member.name, limits)
                if path is None:
                    continue
                path.parent.mkdir(parents=True, exist_ok=True)
                source = bundle.extractfile(member)
                if source is None:
                    raise TDataConversionError("INVALID_ARCHIVE")
                with source, path.open("wb") as out:
                    budget -= _copy_limited(source, out, budget)
    except TDataConversionError:
        raise
    except (tarfile.TarError, OSError, EOFError) as exc:
        raise TDataConversionError("INVALID_ARCHIVE") from exc


def _copy_limited(source, out, limit: int) -> int:
    written = 0
    while chunk := source.read(CHUNK):
        written += len(chunk)
        if written > limit:
            raise TDataConversionError("INVALID_ARCHIVE")
        out.write(chunk)
    return written


def _safe_path(root: Path, raw: str, limits: TdataLimits) -> Path | None:
    if not raw or "\x00" in raw:
        raise TDataConversionError("INVALID_ARCHIVE")
    name = raw.replace("\\", "/")
    if name.startswith("/") or (len(name) > 1 and name[1] == ":"):
        raise TDataConversionError("INVALID_ARCHIVE")
    parts = PurePosixPath(name).parts
    if any(part in ("..", "") for part in parts):
        raise TDataConversionError("INVALID_ARCHIVE")
    if len(parts) > limits.extract_max_depth:
        raise TDataConversionError("INVALID_ARCHIVE")
    if parts and parts[-1] == ".":
        return None
    return root.joinpath(*parts)


def _find_tdata(root: Path) -> Path | None:
    for base, dirs, files in os.walk(root):
        dirs.sort()
        if any(name in files for name in ("key_datas", "key_data1", "key_data0")):
            return Path(base)
    return None


def _pick_file(root: Path, stem: str) -> Path | None:
    for suffix in ("s", "1", "0"):
        candidate = root / f"{stem}{suffix}"
        if candidate.is_file():
            return candidate
    return None


def _sessions_from_tdata(
    tdata: Path, passcode: str, limits: TdataLimits
) -> list[TdataSession]:
    try:
        return _build_sessions(tdata, passcode, limits)
    except TDataConversionError:
        raise
    except _DecryptError as exc:
        code = "WRONG_LOCAL_PASSCODE" if passcode else "ENCRYPTED_TDATA"
        raise TDataConversionError(code) from exc
    except _FormatError as exc:
        raise TDataConversionError("CONVERSION_FAILED") from exc
    except (OSError, ValueError, TypeError) as exc:
        raise TDataConversionError("CONVERSION_FAILED") from exc


def _build_sessions(
    tdata: Path, passcode: str, limits: TdataLimits
) -> list[TdataSession]:
    key_path = _pick_file(tdata, "key_data")
    if key_path is None:
        raise TDataConversionError("MISSING_TDATA_FILES")
    version, salt, key_encrypted, info_encrypted = _read_keys_file(key_path, limits)
    passcode_bytes = passcode.encode("utf-8")
    key_data = _decrypt_passcode_key(key_encrypted, salt, passcode_bytes, version)
    local_key = _Reader(key_data[4:]).take(AUTH_KEY_LEN)
    info_data = _decrypt_local(info_encrypted, local_key)
    info = _Reader(info_data[4:])

    count = info.int32()
    ceiling = max(1, min(limits.hard_ceiling, limits.max_accounts))
    if count <= 0 or count > limits.hard_ceiling:
        raise _FormatError("нет аккаунтов")
    indexes = [info.int32() for _ in range(count)]
    active = indexes[0]
    if not info.at_end():
        active = info.int32()

    chosen = [index for index in indexes if 0 <= index < ceiling]
    if not chosen:
        raise _FormatError("нет подходящего аккаунта")
    if active not in chosen:
        active = chosen[0]

    result: list[TdataSession] = []
    for index in [active] + [item for item in chosen if item != active]:
        stem = "data" if index == 0 else f"data#{index + 1}"
        file_part = _file_part(stem)
        auth_file = _pick_file(tdata, file_part)
        if auth_file is None:
            continue
        try:
            user_id, dc_id, auth_key = _read_auth_file(auth_file, local_key, limits)
            session = _string_session(dc_id, auth_key)
        except (_FormatError, OSError, TDataConversionError):
            continue
        result.append(TdataSession(
            index=index, session=session, user_id=user_id, dc_id=dc_id,
            active=index == active, slot=stem,
        ))
    if not result:
        raise _FormatError("файл авторизации не найден")
    return result


def _read_keys_file(path: Path, limits: TdataLimits) -> tuple[int, bytes, bytes, bytes]:
    version, content = _read_tdf_file(path, limits)
    try:
        stream = _Reader(content)
        salt = stream.qbytearray()
        key_encrypted = stream.qbytearray()
        info_encrypted = stream.qbytearray()
    except _FormatError as exc:
        raise TDataConversionError("UNSUPPORTED_TDATA_VERSION") from exc
    if len(salt) != LOCAL_SALT_LEN or not key_encrypted or not info_encrypted:
        raise TDataConversionError("UNSUPPORTED_TDATA_VERSION")
    return version, salt, key_encrypted, info_encrypted


def _read_tdf_file(path: Path, limits: TdataLimits) -> tuple[int, bytes]:
    try:
        if path.stat().st_size > limits.service_file_max_bytes:
            raise TDataConversionError("UNSUPPORTED_TDATA_VERSION")
        data = path.read_bytes()
    except TDataConversionError:
        raise
    except OSError as exc:
        raise TDataConversionError("CONVERSION_FAILED") from exc
    if len(data) < len(TDF_MAGIC) + 4 + MD5_LEN:
        raise TDataConversionError("UNSUPPORTED_TDATA_VERSION")
    if data[:4] != TDF_MAGIC:
        raise TDataConversionError("UNSUPPORTED_TDATA_VERSION")
    version = int.from_bytes(data[4:8], "little")
    content = data[8:-MD5_LEN]
    digest = hashlib.md5(
        content
        + len(content).to_bytes(4, "little")
        + version.to_bytes(4, "little")
        + TDF_MAGIC,
        usedforsecurity=False,
    ).digest()
    if digest != data[-MD5_LEN:]:
        raise TDataConversionError("CONVERSION_FAILED")
    return version, content


def _create_local_key(salt: bytes, passcode: bytes, version: int | None = None) -> bytes:
    """Ключ локального шифрования TData.

    До Telegram Desktop 2.1.14 (версия заголовка < 2001014) применялся
    PBKDF2-HMAC-SHA1 без предхэша; современный формат — SHA512 + PBKDF2-SHA512.
    Без явной `version` всегда выбирается современный вариант.
    """
    if version is not None and version < LEGACY_KDF_VERSION:
        iterations = (
            LEGACY_ITERATIONS_PASSCODE if passcode else LEGACY_ITERATIONS_NONE
        )
        return hashlib.pbkdf2_hmac("sha1", passcode, salt, iterations, LEGACY_KEY_LEN)
    material = hashlib.sha512(salt)
    material.update(passcode)
    material.update(salt)
    iterations = KEY_ITERATIONS_PASSCODE if passcode else 1
    return hashlib.pbkdf2_hmac(
        "sha512", material.digest(), salt, iterations, AUTH_KEY_LEN
    )


def _decrypt_passcode_key(
    key_encrypted: bytes, salt: bytes, passcode: bytes, version: int
) -> bytes:
    """Расшифровать локальный ключ; для старых TData допустить legacy KDF."""
    try:
        return _decrypt_local(
            key_encrypted, _create_local_key(salt, passcode)
        )
    except _DecryptError:
        if version >= LEGACY_KDF_VERSION:
            raise
        return _decrypt_local(
            key_encrypted, _create_local_key(salt, passcode, version)
        )


def _decrypt_local(encrypted: bytes, key: bytes) -> bytes:
    if len(encrypted) <= MD5_LEN or len(encrypted) % 16:
        raise _FormatError("неверный размер шифроблока")
    encrypted_key = encrypted[:MD5_LEN]
    encrypted_data = encrypted[MD5_LEN:]
    aes_key, aes_iv = _oldmtp_keys(key, encrypted_key)
    plain = _ige_decrypt(encrypted_data, aes_key, aes_iv)
    if hashlib.sha1(plain, usedforsecurity=False).digest()[:MD5_LEN] != encrypted_key:
        raise _DecryptError("хеш не совпал")
    size = int.from_bytes(plain[:4], "little")
    if size < 4 or size > len(plain) or size <= len(plain) - 16:
        raise _FormatError("неверный размер данных")
    return plain[:size]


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


def _ige_decrypt(data: bytes, key: bytes, iv: bytes) -> bytes:
    from telethon.crypto.aes import AES

    return AES.decrypt_ige(data, key, iv)


def _read_auth_file(path: Path, local_key: bytes, limits: TdataLimits) -> tuple[int | None, int, bytes]:
    _, content = _read_tdf_file(path, limits)
    try:
        encrypted = _Reader(content).qbytearray()
    except _FormatError as exc:
        raise TDataConversionError("CONVERSION_FAILED") from exc
    plain = _decrypt_local(encrypted, local_key)
    result = _find_mtp_authorization(plain[4:])
    if result is None:
        raise TDataConversionError("CONVERSION_FAILED")
    return result


def _find_mtp_authorization(body: bytes) -> tuple[int | None, int, bytes] | None:
    """Найти блок `dbiMtpAuthorization` (75) в расшифрованном потоке.

    В старых и одиночных файлах блок идёт первым. Встречаются сборки, где
    перед ним лежат другие блоки или обёртки, поэтому дополнительно ищем
    сигнатуру 75 по всему телу и пробуем разобрать кандидатов.
    """
    marker = AUTH_BLOCK.to_bytes(4, "big")
    start = 0
    while True:
        position = body.find(marker, start)
        if position == -1:
            return None
        start = position + 1
        try:
            serialized = _Reader(body[position + 4:]).qbytearray()
            return _parse_authorization(serialized)
        except (TDataConversionError, _FormatError, ValueError, IndexError):
            continue


def _parse_authorization(serialized: bytes) -> tuple[int | None, int, bytes]:
    stream = _Reader(serialized)
    user_id = stream.int32()
    dc_id = stream.int32()
    if user_id == -1 and dc_id == -1:
        user_id = stream.uint64()
        dc_id = stream.int32()
    keys = _read_auth_keys(stream)
    try:
        _read_auth_keys(stream)
    except (_FormatError, TDataConversionError):
        pass
    for key_dc, key in keys:
        if key_dc == dc_id:
            return user_id, dc_id, key
    raise TDataConversionError("CONVERSION_FAILED")


def _read_auth_keys(stream: _Reader) -> list[tuple[int, bytes]]:
    count = stream.int32()
    if count < 0 or count > 20:
        raise TDataConversionError("CONVERSION_FAILED")
    result = []
    for _ in range(count):
        dc_id = stream.int32()
        result.append((dc_id, stream.take(AUTH_KEY_LEN)))
    return result


def _file_part(data_name: str) -> str:
    value = int.from_bytes(hashlib.md5(data_name.encode("utf-8"), usedforsecurity=False).digest(), "little")
    letters = []
    for _ in range(16):
        digit = value & 0xF
        letters.append(chr(ord("0") + digit) if digit < 10 else chr(ord("A") + digit - 10))
        value >>= 4
    return "".join(letters)


def _string_session(dc_id: int, auth_key: bytes) -> str:
    from telethon.crypto import AuthKey
    from telethon.sessions import StringSession

    address = DC_ADDRESS.get(dc_id)
    if address is None or len(auth_key) != AUTH_KEY_LEN:
        raise TDataConversionError("CONVERSION_FAILED")
    session = StringSession()
    session.set_dc(dc_id, address, DC_PORT)
    session.auth_key = AuthKey(auth_key)
    return session.save()
