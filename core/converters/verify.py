"""Проверка результата конвертации: ключ и DC после TGConvertor должны совпасть с исходными.

Конвертер работает отдельным процессом и сообщает только «файл создан». Этого мало:
файл может быть непустым, но с чужим ключом или битой структурой. Здесь результат
читается обратно (только на чтение, без сети и без запуска клиентов) и сверяется
с исходной строкой Telethon: тот же auth_key (256 байт) и тот же номер DC.
Секреты в тексты ошибок не попадают.
"""

from __future__ import annotations

import base64
import binascii
import sqlite3
from pathlib import Path

AUTH_KEY_LEN = 256


class ConversionVerifyError(ValueError):
    """Результат конвертации не прошёл проверку (текст безопасен для журнала)."""


def _telethon_parts(session: str) -> tuple[int, bytes]:
    from telethon.sessions import StringSession

    parsed = StringSession("".join(session.split()))
    key = parsed.auth_key.key if parsed.auth_key is not None else b""
    if len(key) != AUTH_KEY_LEN or not any(key):
        raise ConversionVerifyError("исходная сессия не содержит корректного ключа")
    return int(parsed.dc_id), bytes(key)


def _gramjs_parts(text: str) -> tuple[int, bytes]:
    body = "".join(text.split())
    if not body or body[0] != "1":
        raise ConversionVerifyError("строка GramJS не начинается с версии 1")
    payload = body[1:]
    padded = payload + "=" * (-len(payload) % 4)
    try:
        raw = base64.b64decode(padded.replace("-", "+").replace("_", "/"), validate=True)
    except (binascii.Error, ValueError) as exc:
        raise ConversionVerifyError("строка GramJS не декодируется из base64") from exc
    if len(raw) < 1 + 2 + 2 + AUTH_KEY_LEN:
        raise ConversionVerifyError("строка GramJS слишком короткая")
    dc_id = raw[0]
    addr_len = int.from_bytes(raw[1:3], "big")
    if len(raw) != 1 + 2 + addr_len + 2 + AUTH_KEY_LEN:
        raise ConversionVerifyError("длина строки GramJS не сходится со структурой")
    return dc_id, bytes(raw[-AUTH_KEY_LEN:])


def _pyrogram_parts(path: Path, expected_user_id: int | None) -> tuple[int, bytes]:
    uri = f"file:{path.as_posix()}?mode=ro"
    try:
        conn = sqlite3.connect(uri, uri=True)
    except sqlite3.Error as exc:
        raise ConversionVerifyError("файл сессии не открывается как SQLite") from exc
    try:
        row = conn.execute("SELECT dc_id, auth_key, user_id FROM sessions").fetchone()
    except sqlite3.Error as exc:
        raise ConversionVerifyError("в файле нет таблицы sessions нужного вида") from exc
    finally:
        conn.close()
    if row is None:
        raise ConversionVerifyError("таблица sessions пуста")
    dc_id, key, user_id = row
    if not isinstance(key, (bytes, bytearray)):
        raise ConversionVerifyError("auth_key имеет неверный тип")
    if expected_user_id is not None and user_id is not None and int(user_id) != int(expected_user_id):
        raise ConversionVerifyError("user_id в результате не совпадает с аккаунтом")
    return int(dc_id), bytes(key)


def telethon_session_meta(path: Path) -> tuple[int, bytes]:
    """Прочитать DC и auth_key из файла Telethon `.session` (только чтение)."""
    target = Path(path)
    if not target.is_file() or target.stat().st_size <= 0:
        raise ConversionVerifyError("файл сессии не создан")
    uri = f"file:{target.as_posix()}?mode=ro"
    try:
        conn = sqlite3.connect(uri, uri=True)
    except sqlite3.Error as exc:
        raise ConversionVerifyError("файл сессии не открывается как SQLite") from exc
    try:
        row = conn.execute("SELECT dc_id, auth_key FROM sessions").fetchone()
    except sqlite3.Error as exc:
        raise ConversionVerifyError("в файле сессии нет нужной таблицы") from exc
    finally:
        conn.close()
    if row is None:
        raise ConversionVerifyError("таблица sessions пуста")
    dc_id, key = row
    if not isinstance(key, (bytes, bytearray)) or len(key) != AUTH_KEY_LEN or not any(key):
        raise ConversionVerifyError("в результате нет корректного auth_key")
    return int(dc_id), bytes(key)


def verify_telethon_session_file(path: Path, source_session: str) -> None:
    """Сверить созданный Telethon `.session` с исходной строкой сессии."""
    src_dc, src_key = _telethon_parts(source_session)
    dc_id, key = telethon_session_meta(path)
    if key != src_key:
        raise ConversionVerifyError("auth_key после конвертации не совпал с исходным")
    if dc_id != src_dc:
        raise ConversionVerifyError("номер DC после конвертации не совпал с исходным")


def verify_tdata_dir(
    path: Path, sources: list[dict[str, object]], *, passcode: str = ""
) -> None:
    """Сверить каталог tdata с исходными сессиями по ключу и DC.

    Читает результат встроенным разбором (без сети и без запуска клиентов).
    """
    from core.tdata_read import TDataConversionError, TdataLimits, read_tdata_dir

    if not sources:
        raise ConversionVerifyError("нет исходных аккаунтов для проверки")
    expected: list[tuple[int | None, int, bytes]] = []
    for item in sources:
        session = str(item.get("session") or "")
        dc_id, key = _telethon_parts(session)
        raw_user = item.get("user_id")
        expected.append((int(raw_user) if raw_user is not None else None, dc_id, key))
    limits = TdataLimits(max_accounts=max(10, len(expected)), hard_ceiling=64)
    root = Path(path)
    try:
        actual = read_tdata_dir(root, passcode, limits)
    except TDataConversionError as exc:
        listing = ""
        try:
            listing = f" [{', '.join(sorted(p.name for p in root.iterdir()))}]" if root.is_dir() else " [нет каталога]"
        except OSError:
            listing = ""
        raise ConversionVerifyError(
            f"tdata не читается встроенным разбором: {exc.message}{listing}"
        ) from exc
    if len(actual) != len(expected):
        raise ConversionVerifyError("число аккаунтов в tdata не совпало с исходным")
    by_user: dict[int, tuple[int, bytes]] = {}
    ordered: list[tuple[int, bytes]] = []
    for row in actual:
        dc_id, key = _telethon_parts(row.session)
        ordered.append((dc_id, key))
        if row.user_id is not None:
            by_user[int(row.user_id)] = (dc_id, key)
    for index, (user_id, dc_id, key) in enumerate(expected):
        found = by_user.get(user_id) if user_id is not None else None
        if found is None:
            if user_id is not None:
                raise ConversionVerifyError("аккаунт не найден в собранном tdata")
            found = ordered[index]
        if found[0] != dc_id:
            raise ConversionVerifyError("номер DC в tdata не совпал с исходным")
        if found[1] != key:
            raise ConversionVerifyError("auth_key в tdata не совпал с исходным")


def verify_converted(
    target_format: str, output: Path, source_session: str, *, user_id: int | None = None,
) -> None:
    """Сверить файл `output` с исходной строкой Telethon.

    Raises:
        ConversionVerifyError: формат нарушен, ключ или DC не совпали.
    """
    if target_format not in {"pyrogram", "kurigram", "gramjs"}:
        raise ConversionVerifyError("неизвестный целевой формат")
    src_dc, src_key = _telethon_parts(source_session)
    if target_format == "gramjs":
        text = Path(output).read_text(encoding="utf-8", errors="strict")
        dc_id, key = _gramjs_parts(text)
    else:
        dc_id, key = _pyrogram_parts(Path(output), user_id)
    if len(key) != AUTH_KEY_LEN or not any(key):
        raise ConversionVerifyError("в результате нет корректного auth_key")
    if key != src_key:
        raise ConversionVerifyError("auth_key после конвертации не совпал с исходным")
    if dc_id != src_dc:
        raise ConversionVerifyError("номер DC после конвертации не совпал с исходным")
