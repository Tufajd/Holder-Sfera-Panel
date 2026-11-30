"""Импорт готовой сессии Telethon: строка StringSession или файл `.session`.

Сессия не используется как есть: из файла достаётся ключ и собирается та же
строка, что хранит панель. Дальше путь один для обоих способов:
подключиться, получить профиль через `get_me()`, сохранить аккаунт и
зашифрованную сессию (AES-GCM хранилища панели), скачать аватар.

Сбой аватара или даты регистрации не отменяет импорт: аккаунт уже валиден.
"""

from __future__ import annotations

import asyncio
import re
import sqlite3
import time
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Awaitable, Callable

from core import accounts as repo
from core import regdate
from core.auth_fsm import Profile, TelegramPort
from core.avatars import AvatarStore, update_avatar
from core import device_profiles, runtime_settings
from core.config import Settings
from core.crypto import Vault
from core.db import Database
from core.device_context import profile_context
from core.errors import (
    AccountBanned,
    ApiCredentialsError,
    FloodWait,
    ImportSessionError,
    SessionFormatError,
    SessionInvalidError,
    TransportError,
)
from core.events import log_event
from core.telethon_port import normalize_string_session, string_session_from_sqlite

SOURCE_STRING = "string"
SOURCE_FILE = "session_file"
SOURCE_TDATA = "tdata"
SOURCE_PACKAGE = "telethon_package"

PortFactory = Callable[[str, int, str], TelegramPort]

_API_HASH_RE = re.compile(r"^[0-9a-fA-F]{32}$")

WARN_AVATAR = {"code": "AVATAR_FAILED", "message": "Фото профиля не скачалось: обновите его позже в карточке аккаунта."}
WARN_NO_API = {
    "code": "API_NOT_CONFIGURED",
    "message": "В .env не заданы TG_API_ID и TG_API_HASH: синхронизация и действия с аккаунтом будут недоступны.",
}


@dataclass(frozen=True)
class ImportResult:
    """Итог импорта: id аккаунта, способ и предупреждения для интерфейса."""

    account_id: int
    source_type: str
    avatar: bool
    adopted: bool = False
    warnings: tuple[dict[str, str], ...] = ()


class TelethonImportService:
    """Проверяет чужую сессию Telethon и заводит по ней аккаунт панели."""

    def __init__(
        self,
        db: Database,
        vault: Vault,
        port_factory: PortFactory,
        avatar_store: AvatarStore,
        settings: Settings,
    ) -> None:
        self._db = db
        self._vault = vault
        self._ports = port_factory
        self._store = avatar_store
        self._settings = settings

    # --- публичный интерфейс -----------------------------------------

    async def import_string(
        self, raw: Any, *, api_id: Any = None, api_hash: Any = None
    ) -> ImportResult:
        """Импортировать аккаунт по строке сессии.

        Raises:
            ImportSessionError: Любая причина отказа с кодом и понятным текстом.
        """
        if not isinstance(raw, str) or not raw.strip():
            raise ImportSessionError("INVALID_INPUT")

        async def parse() -> str:
            return normalize_string_session(raw)

        return await self._run(SOURCE_STRING, parse, api_id, api_hash)

    async def import_file(
        self, path: Path, *, api_id: Any = None, api_hash: Any = None
    ) -> ImportResult:
        """Импортировать аккаунт из файла `.session`; сам файл не меняется.

        Raises:
            ImportSessionError: Любая причина отказа с кодом и понятным текстом.
        """
        async def parse() -> str:
            return await asyncio.to_thread(string_session_from_sqlite, path)

        return await self._run(SOURCE_FILE, parse, api_id, api_hash)

    async def import_tdata(
        self, session: str, *, api_id: Any = None, api_hash: Any = None
    ) -> ImportResult:
        """Импортировать аккаунт из уже собранной строки сессии TData."""

        async def parse() -> str:
            return normalize_string_session(session)

        return await self._run(SOURCE_TDATA, parse, api_id, api_hash)

    async def restore(
        self, account_id: int, session: str, *, source: str = SOURCE_PACKAGE
    ) -> ImportResult:
        """Проверить сессию пакета и обновить её у существующего аккаунта."""
        row = repo.get_account(self._db.conn, account_id)
        if row is None or row["deleted_at"] is not None:
            raise ImportSessionError("ACCOUNT_UNAVAILABLE")
        cred_id, cred_hash = self._credentials(None, None)
        started = time.monotonic()
        port = self._ports(normalize_string_session(session), cred_id, cred_hash)
        try:
            profile, exported, dc_id = await asyncio.wait_for(
                self._verify(port), self._settings.import_timeout
            )
        finally:
            await self._close(port)
        if row["tg_user_id"] is not None and int(row["tg_user_id"]) != int(profile.id or 0):
            raise ImportSessionError(
                "SESSION_INVALID", "Сессия из пакета принадлежит другому аккаунту."
            )
        repo.update_session(
            self._db, account_id, self._vault, session=exported, dc_id=dc_id
        )
        self._log("info", source, started, account_id=account_id, ok=True, restored=True)
        return ImportResult(account_id, source, False, True, ())

    # --- ход импорта ---------------------------------------------------

    async def _run(
        self, source: str, parse: Callable[[], Awaitable[str]], api_id: Any, api_hash: Any
    ) -> ImportResult:
        started = time.monotonic()
        try:
            result = await self._import(source, parse, api_id, api_hash)
        except Exception as exc:  # noqa: BLE001 — граница: наружу только ImportSessionError
            error = self._to_import_error(exc, source)
            self._log("warn" if error.error_code != "INTERNAL_ERROR" else "error",
                      source, started, code=error.error_code,
                      exc=type(exc).__name__ if error.error_code == "INTERNAL_ERROR" else None)
            if error is exc:
                raise
            raise error from exc
        self._log("info", source, started, account_id=result.account_id, ok=True)
        return result

    async def _import(
        self, source: str, parse: Callable[[], Awaitable[str]], api_id: Any, api_hash: Any
    ) -> ImportResult:
        cred_id, cred_hash = self._credentials(api_id, api_hash)
        session = await parse()
        device = self._reserve_profile()
        try:
            with profile_context(device):
                port = self._ports(session, cred_id, cred_hash)
                try:
                    profile, exported, dc_id = await asyncio.wait_for(
                        self._verify(port), self._settings.import_timeout
                    )
                    account_id, adopted = self._save(profile, exported, dc_id, source)
                    avatar, warnings = await self._extras(port, account_id)
                finally:
                    await self._close(port)
            if device is not None and device.id is not None:
                device_profiles.assign(self._db, device.id, account_id)
                device_profiles.set_applied(self._db, account_id)
        except BaseException:
            if device is not None and device.id is not None:
                device_profiles.release_reservation(self._db, device.id)
            raise
        if not self._settings.api_configured:
            warnings.append(WARN_NO_API)
        return ImportResult(account_id, source, avatar, adopted, tuple(warnings))

    def _reserve_profile(self) -> device_profiles.DeviceProfile | None:
        """Профиль выбирается до первого рабочего подключения."""
        if not runtime_settings.device_auto_assign(self._db.conn):
            return None
        row = device_profiles.reserve_free(
            self._db, f"import:{uuid.uuid4().hex}"
        )
        if row is None:
            detail = "Нет свободных профилей устройств. Добавьте профили и повторите импорт."
            device_profiles.log_conflict(
                self._db, "NO_FREE_DEVICE_PROFILE", detail
            )
            if runtime_settings.device_strict(self._db.conn):
                raise ImportSessionError("NO_FREE_DEVICE_PROFILE", detail)
            return None
        return device_profiles.row_to_profile(row)

    def _credentials(self, api_id: Any, api_hash: Any) -> tuple[int, str]:
        """Ключи из запроса или из `.env`; пара берётся целиком из одного места."""
        given_id = None if api_id in (None, "") else api_id
        given_hash = None if api_hash in (None, "") else api_hash
        if given_id is None and given_hash is None:
            api_id = self._settings.api_id
            api_hash = self._settings.api_hash
            if api_id is None or not api_hash:
                raise ImportSessionError("MISSING_API_CREDENTIALS")
            return api_id, api_hash
        if given_id is None or given_hash is None:
            raise ImportSessionError("MISSING_API_CREDENTIALS")
        if isinstance(given_id, bool) or not isinstance(given_id, (int, str)):
            raise ImportSessionError("API_CREDENTIALS_INVALID")
        text_id = str(given_id).strip()
        text_hash = given_hash.strip() if isinstance(given_hash, str) else ""
        if not text_id.isdigit() or int(text_id) <= 0 or not _API_HASH_RE.match(text_hash):
            raise ImportSessionError("API_CREDENTIALS_INVALID")
        return int(text_id), text_hash

    async def _verify(self, port: TelegramPort) -> tuple[Profile, str, int | None]:
        """connect → get_me → строка сессии (после подключения DC мог уточниться)."""
        await asyncio.wait_for(port.connect(), self._settings.import_connect_timeout)
        profile = await port.get_me()
        if profile is None or not profile.id:
            raise SessionInvalidError("сессия не авторизована")
        if profile.bot:
            raise ImportSessionError("ACCOUNT_UNAVAILABLE", "Это сессия бота: в панель добавляются только аккаунты пользователей.")
        exported = port.export_session()
        if not exported:
            raise ImportSessionError("ACCOUNT_UNAVAILABLE")
        return profile, exported, port.dc_id()

    def _save(
        self, profile: Profile, session: str, dc_id: int | None, source: str
    ) -> tuple[int, bool]:
        """Дедупликация и запись одной транзакцией, без `await` внутри.

        Живой READY-аккаунт с тем же Telegram-id или номером — дубликат.
        Недовведённая запись (NEW, ждёт код, ERROR, CANCELLED) занимается:
        так повторный импорт чинит аккаунт, у которого слетела сессия.
        """
        if not profile.phone:
            raise ImportSessionError(
                "ACCOUNT_UNAVAILABLE",
                "Telegram не вернул номер аккаунта: панель заводит аккаунты по номеру.",
            )
        phone = repo.normalize_phone(profile.phone)
        payload = {
            "id": profile.id, "username": profile.username,
            "first_name": profile.first_name, "last_name": profile.last_name,
            "synced_at": None,
        }
        with self._db.transaction() as tx:
            live = tx.execute(
                """SELECT id, auth_state, phone FROM accounts
                    WHERE deleted_at IS NULL AND (tg_user_id = ? OR phone = ?)""",
                (profile.id, phone),
            ).fetchall()
            if len(live) > 1 or any(row["auth_state"] == repo.READY for row in live):
                raise ImportSessionError("DUPLICATE_ACCOUNT")
            # удалённая запись держит UNIQUE на tg_user_id; освобождаем id для новой
            tx.execute(
                "UPDATE accounts SET tg_user_id = NULL WHERE tg_user_id = ? AND deleted_at IS NOT NULL",
                (profile.id,),
            )
            adopted = bool(live)
            if adopted:
                account_id = int(live[0]["id"])
                if live[0]["phone"] != phone:
                    tx.execute("UPDATE accounts SET phone = ? WHERE id = ?", (phone, account_id))
            else:
                account_id = repo.create_account(self._db, phone)
            repo.mark_ready(
                self._db, account_id, self._vault,
                session=session, dc_id=dc_id, profile=payload,
            )
            tx.execute(
                """UPDATE accounts
                      SET source_type = ?,
                          imported_at = strftime('%Y-%m-%dT%H:%M:%fZ','now')
                    WHERE id = ?""",
                (source, account_id),
            )
        return account_id, adopted

    async def _extras(self, port: TelegramPort, account_id: int) -> tuple[bool, list[dict[str, str]]]:
        """Аватар и дата регистрации тем же подключением; сбои не ломают импорт."""
        warnings: list[dict[str, str]] = []
        avatar = False
        limit = self._settings.avatar_timeout
        try:
            path = await asyncio.wait_for(
                update_avatar(self._db, self._store, port, account_id), limit
            )
            avatar = path is not None
        except Exception as exc:  # noqa: BLE001
            self._store.remove(account_id)
            self._note_flood(account_id, exc)
            warnings.append(WARN_AVATAR)
        try:
            if regdate.needs_detection(self._db.conn, account_id):
                await asyncio.wait_for(regdate.detect(self._db, port, account_id), limit)
        except Exception as exc:  # noqa: BLE001 — дата необязательна
            self._note_flood(account_id, exc)
        return avatar, warnings

    def _note_flood(self, account_id: int, exc: BaseException) -> None:
        """FLOOD_WAIT в необязательной части ставит паузу, как и везде в панели."""
        if isinstance(exc, FloodWait):
            repo.note_flood_pause(self._db, account_id, exc.seconds)

    # --- ошибки и журнал -----------------------------------------------

    @staticmethod
    def _to_import_error(exc: BaseException, source: str) -> ImportSessionError:
        """Свести любой сбой к коду ТЗ; порядок важен: частные типы раньше общих."""
        if isinstance(exc, ImportSessionError):
            return exc
        if isinstance(exc, SessionFormatError):
            return ImportSessionError(
                "INVALID_STRING_FORMAT" if source == SOURCE_STRING else "INVALID_FILE"
            )
        if isinstance(exc, ApiCredentialsError):
            return ImportSessionError("API_CREDENTIALS_INVALID")
        if isinstance(exc, FloodWait):
            return ImportSessionError("FLOOD_WAIT")
        if isinstance(exc, AccountBanned):
            return ImportSessionError("ACCOUNT_UNAVAILABLE")
        if isinstance(exc, SessionInvalidError):
            return ImportSessionError("SESSION_INVALID")
        if isinstance(exc, (asyncio.TimeoutError, TimeoutError)):
            return ImportSessionError("TIMEOUT")
        if isinstance(exc, (TransportError, ConnectionError, OSError)):
            return ImportSessionError("NETWORK_ERROR")
        if isinstance(exc, sqlite3.IntegrityError):
            return ImportSessionError("DUPLICATE_ACCOUNT")
        return ImportSessionError("INTERNAL_ERROR")

    def _log(self, level: str, source: str, started: float, **meta: Any) -> None:
        """Запись в журнал без сессии, файла и api_hash."""
        try:
            log_event(
                self._db.conn, level, "account_import", source=source,
                duration_ms=int((time.monotonic() - started) * 1000),
                **{k: v for k, v in meta.items() if v is not None},
            )
        except Exception:  # noqa: BLE001 — журнал не должен ронять импорт
            pass

    @staticmethod
    async def _close(port: TelegramPort) -> None:
        try:
            await port.close()
        except Exception:  # noqa: BLE001
            pass
