"""Конечный автомат добавления аккаунта.

    NEW → AWAIT_CODE → [AWAIT_PASSWORD] → READY
             |                  |
             └──── ERROR ←──────┘

Инварианты:
  * на аккаунт в каждый момент только одна операция (asyncio.Lock плюс
    проверка состояния в базе перед действием);
  * никаких автоповторов: ни после ошибки кода, ни после FLOOD_WAIT;
  * сессия пишется в базу только на шаге READY и только зашифрованной.

Ядро не импортирует Telethon: транспорт приходит через `TelegramPort`.
"""

from __future__ import annotations

import asyncio
import sqlite3
import time
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Callable, Protocol

from core import accounts as repo
from core import device_profiles, runtime_settings
from core.crypto import Vault
from core.db import Database
from core.device_context import profile_context
from core.errors import (
    AuthError,
    ConflictError,
    FloodWait,
    HolderError,
    TransportError,
)
from core.events import log_event

MAX_CODE_ATTEMPTS = 5


class Step(str, Enum):
    """Шаг, на котором остановилась авторизация."""

    CODE = "code"
    PASSWORD = "password"
    READY = "ready"


@dataclass
class Profile:
    """Минимум профиля, который нужен карточке аккаунта."""

    id: int | None = None
    username: str | None = None
    first_name: str | None = None
    last_name: str | None = None
    phone: str | None = None
    bot: bool = False


@dataclass(frozen=True)
class ServiceMessage:
    """Сообщение служебного чата Telegram (коды входа и уведомления)."""

    text: str
    sent_at: str


class TelegramPort(Protocol):
    """Транспорт, которого требует FSM. Реализуется Telethon-адаптером."""

    async def connect(self) -> None: ...

    async def send_code(self, phone: str) -> str: ...

    async def sign_in_code(self, phone: str, code: str, phone_code_hash: str) -> str: ...

    async def sign_in_password(self, password: str) -> None: ...

    async def get_me(self) -> Profile: ...

    async def spambot_message(self, timeout: float = 25.0) -> str: ...

    async def service_messages(self, limit: int = 5) -> list[ServiceMessage]:
        """Последние сообщения служебного чата, от новых к старым."""
        ...

    async def first_service_message(self) -> ServiceMessage | None:
        """Самое старое доступное сообщение чата 777000; None, если чат пуст."""
        ...

    async def download_profile_photo(self, path: str) -> bool:
        """Скачать аватар в файл; False, если фото нет."""
        ...

    async def send_message(
        self,
        target: str | int,
        text: str,
        *,
        file_path: str | None = None,
        parse_mode: str | None = None,
    ) -> int: ...

    def export_session(self) -> str: ...

    def dc_id(self) -> int | None: ...

    async def list_authorizations(self) -> list[dict]: ...

    async def reset_authorization(self, auth_hash: int) -> None: ...

    async def close(self) -> None: ...


PortFactory = Callable[[], TelegramPort]


@dataclass
class _Pending:
    """Незавершённая попытка авторизации: живёт только в памяти."""

    port: TelegramPort
    phone: str
    phone_code_hash: str
    attempts: int = 0
    profile: device_profiles.DeviceProfile | None = None


def _clean_code(code: str) -> str:
    """Убрать пробелы и проверить, что код похож на код."""
    cleaned = (code or "").strip().replace(" ", "")
    if not cleaned.isdigit() or not 3 <= len(cleaned) <= 8:
        raise AuthError("код должен состоять из цифр")
    return cleaned


def _as_domain_error(exc: BaseException) -> HolderError:
    """Перевести неожиданное исключение в доменное."""
    if isinstance(exc, HolderError):
        return exc
    return TransportError(f"{type(exc).__name__}: {exc}")


@dataclass
class AuthService:
    """Ведёт авторизацию аккаунтов и хранит незавершённые попытки."""

    db: Database
    vault: Vault
    port_factory: PortFactory
    _pending: dict[int, _Pending] = field(default_factory=dict, init=False)
    _locks: dict[int, asyncio.Lock] = field(default_factory=dict, init=False)

    # --- публичные шаги ---------------------------------------------

    async def start(self, phone: str) -> dict[str, Any]:
        """Запросить код для номера.

        Args:
            phone: Номер в международном формате.

        Returns:
            `{"account_id": int, "step": "code"}`.

        Raises:
            ConflictError: Номер уже авторизован или добавлен.
            FloodWait: Telegram просит подождать.
            TransportError: Соединение не установлено.
        """
        account_id = self._prepare_account(phone)
        async with self._lock(account_id):
            profile = self._reserve_profile(account_id)
            try:
                return await self._begin(account_id, phone, profile)
            except BaseException:
                self._release_profile(profile)
                raise

    async def submit_code(self, account_id: int, code: str) -> dict[str, Any]:
        """Принять код и либо перейти к 2FA, либо завершить вход."""
        cleaned = _clean_code(code)
        async with self._lock(account_id):
            pending = self._require_pending(account_id, repo.AWAIT_CODE)
            outcome = await self._sign_in(account_id, pending, cleaned)
            if outcome == "password":
                repo.set_auth_state(self.db, account_id, repo.AWAIT_PASSWORD)
                return {"account_id": account_id, "step": Step.PASSWORD.value}
            return await self._finalize(account_id, pending)

    async def submit_password(self, account_id: int, password: str) -> dict[str, Any]:
        """Принять пароль 2FA и завершить вход."""
        if not password:
            raise AuthError("пустой пароль 2FA")
        async with self._lock(account_id):
            pending = self._require_pending(account_id, repo.AWAIT_PASSWORD)
            await self._sign_in_password(account_id, pending, password)
            return await self._finalize(account_id, pending)

    async def cancel(self, account_id: int) -> dict[str, Any]:
        """Прервать авторизацию и закрыть транспорт."""
        async with self._lock(account_id):
            pending = self._pending.pop(account_id, None)
            if pending is not None:
                await self._safe_close(pending.port)
                self._release_profile(pending.profile)
            row = self._row(account_id)
            if row["auth_state"] != repo.READY:
                repo.set_auth_state(self.db, account_id, repo.CANCELLED)
            log_event(self.db.conn, "info", "auth_cancelled", account_id=account_id)
            return {"account_id": account_id, "step": "cancelled"}

    async def discard(self, account_id: int) -> bool:
        """Закрыть висящую авторизацию, не трогая запись в базе.

        Нужно перед удалением аккаунта: запись уже помечена удалённой, и
        обычный `cancel` справедливо откажется с ней работать.
        """
        async with self._lock(account_id):
            pending = self._pending.pop(account_id, None)
            if pending is None:
                return False
            await self._safe_close(pending.port)
            self._release_profile(pending.profile)
            return True

    async def close_all(self) -> None:
        """Закрыть все незавершённые транспорты при остановке."""
        for account_id in list(self._pending):
            pending = self._pending.pop(account_id)
            await self._safe_close(pending.port)
            self._release_profile(pending.profile)

    # --- подготовка попытки -----------------------------------------

    def _prepare_account(self, phone: str) -> int:
        """Найти или создать запись аккаунта и сбросить её в NEW."""
        normalized = repo.normalize_phone(phone)
        existing = self.db.conn.execute(
            "SELECT id, auth_state FROM accounts WHERE phone = ? AND deleted_at IS NULL",
            (normalized,),
        ).fetchone()
        if existing is None:
            return repo.create_account(self.db, normalized)

        account_id = int(existing["id"])
        if existing["auth_state"] == repo.READY:
            raise ConflictError("аккаунт уже авторизован")
        self._drop(account_id)
        repo.set_auth_state(self.db, account_id, repo.NEW)
        return account_id

    async def _begin(
        self, account_id: int, phone: str,
        profile: device_profiles.DeviceProfile | None = None,
    ) -> dict[str, Any]:
        """Подключиться и отправить код уже под нужным устройством."""
        with profile_context(profile):
            port = self.port_factory()
            try:
                await port.connect()
                phone_code_hash = await port.send_code(phone)
            except Exception as exc:
                await self._start_failed(account_id, port, exc)
                raise _as_domain_error(exc) from exc

        self._pending[account_id] = _Pending(port, phone, phone_code_hash, profile=profile)
        repo.set_auth_state(self.db, account_id, repo.AWAIT_CODE)
        log_event(self.db.conn, "info", "auth_code_sent", account_id=account_id)
        return {"account_id": account_id, "step": Step.CODE.value}

    def _reserve_profile(self, account_id: int) -> device_profiles.DeviceProfile | None:
        """Зарезервировать профиль до первого подключения."""
        if not runtime_settings.device_auto_assign(self.db.conn):
            return None
        row = device_profiles.reserve_free(
            self.db, f"auth:{account_id}:{time.time_ns()}"
        )
        if row is None:
            detail = "Нет свободных профилей устройств. Добавьте профили и повторите импорт."
            device_profiles.log_conflict(
                self.db, "NO_FREE_DEVICE_PROFILE", detail, account_id=account_id
            )
            if runtime_settings.device_strict(self.db.conn):
                raise ConflictError(detail)
            return None
        return device_profiles.row_to_profile(row)

    def _release_profile(self, profile: device_profiles.DeviceProfile | None) -> None:
        if profile is not None and profile.id is not None:
            device_profiles.release_reservation(self.db, profile.id)

    async def _start_failed(
        self, account_id: int, port: TelegramPort, exc: BaseException
    ) -> None:
        """Закрыть транспорт и записать причину неудачи старта."""
        await self._safe_close(port)
        self._drop(account_id)
        retry_after = exc.seconds if isinstance(exc, FloodWait) else None
        error = f"FLOOD_WAIT {retry_after}" if retry_after else str(_as_domain_error(exc))
        repo.set_auth_state(
            self.db, account_id, repo.ERROR, error=error, retry_after=retry_after
        )
        level = "warn" if retry_after else "error"
        log_event(self.db.conn, level, "auth_start_failed",
                  account_id=account_id, retry_after=retry_after)

    # --- вход --------------------------------------------------------

    async def _sign_in(self, account_id: int, pending: _Pending, code: str) -> str:
        """Отправить код и разложить отказы по состояниям."""
        try:
            return await pending.port.sign_in_code(
                pending.phone, code, pending.phone_code_hash
            )
        except FloodWait as exc:
            self._note_flood(account_id, repo.AWAIT_CODE, exc)
            raise
        except AuthError as exc:
            await self._note_bad_code(account_id, pending, exc)
            raise

    async def _sign_in_password(
        self, account_id: int, pending: _Pending, password: str
    ) -> None:
        """Отправить пароль 2FA."""
        try:
            await pending.port.sign_in_password(password)
        except FloodWait as exc:
            self._note_flood(account_id, repo.AWAIT_PASSWORD, exc)
            raise
        except AuthError as exc:
            repo.set_auth_state(
                self.db, account_id, repo.AWAIT_PASSWORD, error=str(exc)
            )
            raise

    def _note_flood(self, account_id: int, state: str, exc: FloodWait) -> None:
        """Записать FLOOD_WAIT и ничего не повторять."""
        repo.set_auth_state(
            self.db, account_id, state,
            error=f"FLOOD_WAIT {exc.seconds}", retry_after=exc.seconds,
        )
        log_event(self.db.conn, "warn", "auth_flood_wait",
                  account_id=account_id, seconds=exc.seconds)

    async def _note_bad_code(
        self, account_id: int, pending: _Pending, exc: AuthError
    ) -> None:
        """Учесть неверный код и, если попытки кончились, оборвать попытку."""
        pending.attempts += 1
        if pending.attempts >= MAX_CODE_ATTEMPTS:
            await self._fail(account_id, "слишком много неверных кодов")
            return
        repo.set_auth_state(self.db, account_id, repo.AWAIT_CODE, error=str(exc))
        log_event(self.db.conn, "warn", "auth_bad_code",
                  account_id=account_id, attempt=pending.attempts)

    # --- завершение --------------------------------------------------

    async def _finalize(self, account_id: int, pending: _Pending) -> dict[str, Any]:
        """Забрать профиль, сохранить сессию, назначить устройство и выставить READY."""
        telegram_profile, session = await self._collect_identity(account_id, pending)
        repo.mark_ready(
            self.db, account_id, self.vault,
            session=session,
            dc_id=pending.port.dc_id(),
            profile=self._profile_payload(telegram_profile),
        )
        if pending.profile is not None and pending.profile.id is not None:
            device_profiles.assign(self.db, pending.profile.id, account_id)
            device_profiles.set_applied(self.db, account_id)
        await self._safe_close(pending.port)
        self._drop(account_id)
        log_event(self.db.conn, "info", "auth_ready", account_id=account_id)
        return {"account_id": account_id, "step": Step.READY.value}

    async def _collect_identity(
        self, account_id: int, pending: _Pending
    ) -> tuple[Profile, str]:
        """Получить профиль и строку сессии, уводя отказы в ERROR."""
        try:
            profile = await pending.port.get_me()
            if profile is None or not profile.id:
                raise AuthError("get_me() не вернул пользователя")
            session = pending.port.export_session()
            if not session:
                raise AuthError("клиент не отдал строку сессии")
            return profile, session
        except HolderError:
            await self._fail(account_id, "не удалось получить профиль")
            raise
        except Exception as exc:
            await self._fail(account_id, type(exc).__name__)
            raise TransportError(f"{type(exc).__name__}: {exc}") from exc

    @staticmethod
    def _profile_payload(profile: Profile) -> dict[str, Any]:
        return {
            "id": profile.id,
            "username": profile.username,
            "first_name": profile.first_name,
            "last_name": profile.last_name,
            "synced_at": None,
        }

    async def _fail(self, account_id: int, reason: str) -> None:
        """Оборвать попытку и пометить аккаунт ошибкой."""
        pending = self._pending.pop(account_id, None)
        if pending is not None:
            await self._safe_close(pending.port)
            self._release_profile(pending.profile)
        repo.set_auth_state(self.db, account_id, repo.ERROR, error=reason)
        log_event(self.db.conn, "error", "auth_failed",
                  account_id=account_id, reason=reason)

    # --- служебное ---------------------------------------------------

    def _lock(self, account_id: int) -> asyncio.Lock:
        lock = self._locks.get(account_id)
        if lock is None:
            lock = asyncio.Lock()
            self._locks[account_id] = lock
        return lock

    def _row(self, account_id: int) -> sqlite3.Row:
        row = repo.get_account(self.db.conn, account_id)
        if row is None or row["deleted_at"] is not None:
            raise ConflictError("аккаунт не найден")
        return row

    def _require_state(self, account_id: int, expected: str) -> sqlite3.Row:
        row = self._row(account_id)
        if row["auth_state"] != expected:
            raise ConflictError(
                f"неверный шаг: ожидался {expected}, сейчас {row['auth_state']}"
            )
        return row

    def _require_pending(self, account_id: int, expected: str) -> _Pending:
        self._require_state(account_id, expected)
        pending = self._pending.get(account_id)
        if pending is None:
            raise ConflictError("сессия авторизации потеряна, начните заново")
        return pending

    def _drop(self, account_id: int) -> None:
        self._pending.pop(account_id, None)

    @staticmethod
    async def _safe_close(port: TelegramPort) -> None:
        try:
            await port.close()
        except Exception:  # noqa: BLE001 — закрытие не должно ронять сценарий
            pass
