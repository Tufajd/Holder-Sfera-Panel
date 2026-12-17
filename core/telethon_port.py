"""Адаптер Telethon → TelegramPort.

Единственное место, где ядро касается Telethon. Исключения библиотеки
переводятся в доменные ошибки, чтобы FSM не зависел от версии telethon.
"""

from __future__ import annotations

import asyncio
import os
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import TYPE_CHECKING, Any, Awaitable, TypeVar, cast

from core.auth_fsm import Profile, ServiceMessage
from core.errors import (
    BAN_TEXT,
    AccountBanned,
    ApiCredentialsError,
    AuthError,
    ConflictError,
    FloodWait,
    PeerFlood,
    SendError,
    SessionFormatError,
    SessionInvalidError,
    TransportError,
    UnknownOutcome,
)

T = TypeVar("T")

if TYPE_CHECKING:
    from core.device_profiles import DeviceProfile

SPAMBOT_USERNAME = "SpamBot"
SPAMBOT_TIMEOUT = 25.0
SPAMBOT_POLL = 2.0

SERVICE_ID = 777000
SERVICE_LIMIT_MAX = 20


def _translate(exc: BaseException) -> BaseException:
    """Сопоставить исключение Telethon доменной ошибке."""
    from telethon import errors as tg

    if isinstance(exc, tg.FloodWaitError):
        return FloodWait(int(getattr(exc, "seconds", 0) or 0))
    if isinstance(exc, tg.PeerFloodError):
        return PeerFlood("Telegram ограничил рассылку с этого аккаунта (PEER_FLOOD)")
    if isinstance(exc, tg.FreshResetAuthorisationForbiddenError):
        return ConflictError("сессию младше 24 часов Telegram завершить не даёт")
    if isinstance(exc, (tg.PhoneCodeInvalidError, tg.PhoneCodeExpiredError)):
        return AuthError("неверный или просроченный код")
    if isinstance(exc, tg.PasswordHashInvalidError):
        return AuthError("неверный пароль 2FA")
    if isinstance(exc, (tg.UserDeactivatedError, tg.UserDeactivatedBanError)):
        return AccountBanned(BAN_TEXT)
    if isinstance(exc, tg.ApiIdInvalidError):
        return ApiCredentialsError("Telegram не принял API ID / API Hash")
    if isinstance(
        exc,
        (
            tg.AuthKeyUnregisteredError,
            tg.SessionRevokedError,
            tg.AuthKeyError,
            tg.AuthKeyDuplicatedError,
            tg.SecurityError,
        ),
    ):
        return SessionInvalidError("сессия недействительна: нужна повторная авторизация")
    if isinstance(
        exc,
        (tg.PhoneNumberInvalidError, tg.PhoneNumberBannedError, tg.PhoneNumberFloodError),
    ):
        return AuthError(f"номер отклонён: {type(exc).__name__}")
    if isinstance(
        exc,
        (
            tg.UsernameNotOccupiedError,
            tg.UsernameInvalidError,
            tg.PeerIdInvalidError,
        ),
    ):
        return SendError("получатель не найден")
    if isinstance(exc, tg.ChatWriteForbiddenError):
        return SendError("в этот чат нельзя писать")
    if isinstance(exc, tg.UserIsBlockedError):
        return SendError("получатель заблокировал этот аккаунт")
    if isinstance(exc, ConnectionError):
        return TransportError(f"сеть: {exc}")
    return exc


async def _translated(awaitable: Awaitable[T]) -> T:
    """Дождаться результата, переведя известные исключения."""
    try:
        return await awaitable
    except Exception as exc:  # noqa: BLE001 — граница с библиотекой
        translated = _translate(exc)
        if translated is not exc:
            raise translated from exc
        raise


def _authorization(item) -> dict[str, Any]:
    """Сессия Telegram в виде словаря для интерфейса (хэш строкой: int64)."""

    def moment(value) -> str | None:
        return value.isoformat() if value is not None else None

    return {
        "hash": str(item.hash),
        "current": bool(item.current),
        "official": bool(getattr(item, "official_app", False)),
        "device": item.device_model,
        "platform": item.platform,
        "system": item.system_version,
        "app": item.app_name,
        "app_version": item.app_version,
        "ip": item.ip,
        "country": item.country,
        "region": item.region,
        "created": moment(item.date_created),
        "active": moment(item.date_active),
    }


def _send_failure(exc: BaseException) -> BaseException:
    """Перевести сбой отправки, отличая обрыв связи от отказа сервера.

    Обрыв после начала отправки означает неизвестный исход: сообщение
    могло дойти. Такой случай нельзя помечать обычной ошибкой.
    """
    if isinstance(exc, (ConnectionError, TimeoutError, OSError)):
        return UnknownOutcome("связь оборвалась во время отправки; повторять нельзя")
    if isinstance(exc, ValueError):
        return SendError("получатель не найден или недоступен")
    return _translate(exc)


def _first_reply(messages) -> str | None:
    """Первое входящее текстовое сообщение из пачки (сначала старые)."""
    for message in reversed(messages):
        text = (message.text or "").strip()
        if text and not message.out:
            return text
    return None


def _iso_utc(value: datetime | None) -> str:
    """Время сообщения в ISO UTC; пустая строка, если времени нет."""
    if value is None:
        return ""
    moment = value if value.tzinfo else value.replace(tzinfo=timezone.utc)
    return moment.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


class TelethonPort:
    """Транспорт на одном клиенте Telethon.

    Пустая строка сессии создаёт клиента для входа, готовая строка —
    клиента для работы с уже авторизованным аккаунтом.
    """

    def __init__(
        self,
        api_id: int,
        api_hash: str,
        *,
        session: str = "",
        connection_kwargs: dict[str, Any] | None = None,
        timeout: float = 15.0,
        device: "DeviceProfile | None" = None,
    ) -> None:
        from telethon import TelegramClient
        from telethon.sessions import StringSession

        options = dict(connection_kwargs or {})
        if device is not None:
            options.update(device.telegram_kwargs())
        self._client = TelegramClient(
            StringSession(session),
            api_id,
            api_hash,
            timeout=timeout,  # type: ignore[arg-type]
            connection_retries=1,
            request_retries=1,
            **options,
        )

    async def check_api(self) -> None:
        """Проверить, что соединение доходит до API Telegram (`help.getNearestDc`).

        TCP-подключение через прокси может состояться, даже если прокси
        обрывает или подменяет MTProto-трафик. Лёгкий запрос `help.getNearestDc`
        подтверждает, что сессия реально отвечает от имени Telegram.

        Raises:
            TransportError: API не ответил через это соединение.
        """
        from telethon.tl.functions.help import GetNearestDcRequest

        await _translated(self._client(GetNearestDcRequest()))

    async def connect(self) -> None:
        """Установить соединение и проверить, что оно живое.

        Raises:
            TransportError: Транспорт не поднялся.
        """
        await _translated(self._client.connect())
        if not self._client.is_connected():
            raise TransportError("клиент не подключился")

    async def send_code(self, phone: str) -> str:
        """Запросить код и вернуть `phone_code_hash`."""
        sent = await _translated(self._client.send_code_request(phone))
        return sent.phone_code_hash

    async def sign_in_code(self, phone: str, code: str, phone_code_hash: str) -> str:
        """Войти по коду.

        Returns:
            `"password"`, если нужен пароль 2FA, иначе `"ok"`.
        """
        from telethon.errors import SessionPasswordNeededError

        try:
            await _translated(
                self._client.sign_in(
                    phone=phone, code=code, phone_code_hash=phone_code_hash
                )
            )
        except SessionPasswordNeededError:
            return "password"
        return "ok"

    async def sign_in_password(self, password: str) -> None:
        """Завершить вход паролем 2FA."""
        await _translated(self._client.sign_in(password=password))

    async def get_me(self) -> Profile:
        """Прочитать профиль авторизованного пользователя."""
        me = await _translated(self._client.get_me())
        if me is None:
            return Profile()
        user = cast(Any, me)
        return Profile(
            id=user.id,
            username=user.username,
            first_name=user.first_name,
            last_name=user.last_name,
            phone=getattr(me, "phone", None),
            bot=bool(getattr(me, "bot", False)),
        )

    async def list_authorizations(self) -> list[dict[str, Any]]:
        """Активные сессии аккаунта (GetAuthorizations)."""
        from telethon.tl.functions.account import GetAuthorizationsRequest

        result = await _translated(self._client(GetAuthorizationsRequest()))
        return [_authorization(item) for item in result.authorizations]

    async def reset_authorization(self, auth_hash: int) -> None:
        """Завершить одну сессию по её хэшу (ResetAuthorization)."""
        from telethon.tl.functions.account import ResetAuthorizationRequest

        await _translated(self._client(ResetAuthorizationRequest(hash=int(auth_hash))))

    async def send_message(
        self,
        target: str | int,
        text: str,
        *,
        file_path: str | None = None,
        parse_mode: str | None = None,
    ) -> int:
        """Отправить сообщение и вернуть его id.

        Args:
            target: `@username`, номер телефона или числовой ID.
            text: Текст или подпись; может быть пустым при файле.
            file_path: Путь к файлу для отправки.
            parse_mode: `html`, `md` или None.

        Returns:
            id отправленного сообщения.

        Raises:
            SendError: Получатель не найден или писать нельзя.
            FloodWait: Telegram просит подождать.
            UnknownOutcome: Связь оборвалась после начала отправки.
        """
        try:
            message = await self._client.send_message(
                target, text, file=file_path, parse_mode=parse_mode  # type: ignore[arg-type]
            )
        except Exception as exc:  # noqa: BLE001 — граница с библиотекой
            failure = _send_failure(exc)
            raise failure from exc
        return int(message.id)

    async def service_messages(self, limit: int = 5) -> list[ServiceMessage]:
        """Последние сообщения служебного чата Telegram (777000).

        Args:
            limit: Сколько сообщений запросить, от 1 до 20.

        Returns:
            Сообщения от новых к старым.

        Raises:
            TransportError: Чат недоступен в этой сессии.
        """
        count = max(1, min(int(limit), SERVICE_LIMIT_MAX))
        try:
            messages = cast(Any, await _translated(
                self._client.get_messages(SERVICE_ID, limit=count)
            ))
        except ValueError as exc:
            raise TransportError("служебный чат Telegram недоступен") from exc
        return [
            ServiceMessage(
                text=(message.text or "").strip(),
                sent_at=_iso_utc(message.date),
            )
            for message in messages
            if message is not None
        ]

    async def first_service_message(self) -> ServiceMessage | None:
        """Самое старое доступное сообщение служебного чата Telegram (777000).

        `reverse=True` читает историю от старых к новым, поэтому `limit=1`
        отдаёт именно первое сообщение, а не последнее. Если историю
        чистили, это будет первое из уцелевших.

        Returns:
            Текст и время сообщения или None, если в чате пусто.

        Raises:
            TransportError: Чат недоступен в этой сессии.
        """
        try:
            messages = cast(Any, await _translated(
                self._client.get_messages(SERVICE_ID, limit=1, reverse=True)
            ))
        except ValueError as exc:
            raise TransportError("служебный чат Telegram недоступен") from exc
        for message in messages:
            if message is not None and message.date is not None:
                return ServiceMessage(
                    text=(message.text or "").strip(),
                    sent_at=_iso_utc(message.date),
                )
        return None

    async def spambot_message(self, timeout: float = SPAMBOT_TIMEOUT) -> str:
        """Отправить `/start` @SpamBot и дождаться ответа.

        Бот ищется по username, а не по числовому id: у нового аккаунта в
        сессии нет access_hash для PeerUser(178220800), и Telethon не может
        собрать input-entity по одному id.

        Args:
            timeout: Сколько секунд ждать ответ.

        Returns:
            Текст первого нового сообщения бота.

        Raises:
            TransportError: Бот не найден или не ответил за отведённое время.
        """
        try:
            entity = await self._client.get_entity(SPAMBOT_USERNAME)
        except ValueError as exc:
            raise TransportError("не удалось найти @SpamBot") from exc

        last = cast(Any, await _translated(self._client.get_messages(entity, limit=1)))
        min_id = int(last[0].id) if last else 0

        await _translated(self._client.send_message(entity, "/start"))  # type: ignore[arg-type]

        loop = asyncio.get_running_loop()
        deadline = loop.time() + timeout
        while loop.time() < deadline:
            await asyncio.sleep(SPAMBOT_POLL)
            messages = await _translated(
                self._client.get_messages(entity, min_id=min_id, limit=10)
            )
            reply = _first_reply(messages)
            if reply is not None:
                return reply
        raise TransportError("SpamBot не ответил за отведённое время")

    async def download_profile_photo(self, path: str) -> bool:
        """Скачать аватар текущего аккаунта в указанный файл.

        Args:
            path: Куда сохранить фотографию.

        Returns:
            True, если фото скачано; False, если у аккаунта его нет.

        Raises:
            TransportError: Сеть недоступна.
            OSError: Файл не удалось записать.
        """
        result = await _translated(
            self._client.download_profile_photo("me", file=path)
        )
        return bool(result)

    def export_session(self) -> str:
        """Сериализовать сессию в строку для шифрования."""
        return cast(Any, self._client.session).save()

    def dc_id(self) -> int | None:
        """Номер дата-центра текущей сессии."""
        return getattr(self._client.session, "dc_id", None)

    async def close(self) -> None:
        """Отключиться, не мешая основному сценарию."""
        try:
            await self._client.disconnect()  # type: ignore[misc]
        except Exception:  # noqa: BLE001
            pass


# разбор готовых сессий (без сети и без запуска клиента)

SQLITE_MAGIC = b"SQLite format 3\x00"
_AUTH_KEY_LEN = 256


def normalize_string_session(raw: str) -> str:
    """Проверить строку StringSession и вернуть её в каноничном виде.

    Пробелы и переводы строк внутри вырезаются: при копировании строка
    часто разбивается на несколько строк. Сеть не используется.

    Raises:
        SessionFormatError: Строка пустая или не разбирается как сессия Telethon.
    """
    from telethon.sessions import StringSession

    cleaned = "".join((raw or "").split()).strip("\"'`")
    if not cleaned:
        raise SessionFormatError("пустая строка сессии")
    try:
        session = StringSession(cleaned)
        key = session.auth_key.key if session.auth_key is not None else b""
        if len(key) != _AUTH_KEY_LEN or not any(key) or not session.server_address:
            raise ValueError("пустой ключ")
        return session.save()
    except Exception as exc:  # noqa: BLE001 — любой сбой разбора = неверный формат
        raise SessionFormatError("строка не похожа на сессию Telethon") from exc


def string_session_from_sqlite(path: str | Path) -> str:
    """Собрать строку сессии из файла `.session` (SQLite Telethon).

    Файл открывается только на чтение и не исполняется: достаётся одна
    строка таблицы `sessions` (dc, адрес, порт, ключ). Клиент Telethon
    на файле не запускается, поэтому библиотека ничего в нём не меняет.

    Raises:
        SessionFormatError: Не SQLite, нет таблицы Telethon или данные битые.
    """
    from telethon.crypto import AuthKey
    from telethon.sessions import StringSession

    target = Path(path).resolve()
    try:
        with target.open("rb") as handle:
            head = handle.read(len(SQLITE_MAGIC))
    except OSError as exc:
        raise SessionFormatError("файл не читается") from exc
    if head != SQLITE_MAGIC:
        raise SessionFormatError("файл не является базой SQLite")

    try:
        conn = sqlite3.connect(f"{target.as_uri()}?mode=ro", uri=True)
        try:
            row = conn.execute(
                "SELECT dc_id, server_address, port, auth_key FROM sessions LIMIT 1"
            ).fetchone()
        finally:
            conn.close()
    except sqlite3.Error as exc:
        raise SessionFormatError("в файле нет таблицы сессии Telethon") from exc
    if row is None:
        raise SessionFormatError("в файле нет сохранённой сессии")

    dc_id, address, port, key = row
    valid = (
        isinstance(dc_id, int) and isinstance(address, str) and isinstance(port, int)
        and isinstance(key, (bytes, bytearray)) and len(key) == _AUTH_KEY_LEN and any(key)
    )
    if not valid:
        raise SessionFormatError("данные сессии повреждены")
    try:
        session = StringSession()
        session.set_dc(dc_id, address, port)
        session.auth_key = AuthKey(bytes(key))
        return session.save()
    except Exception as exc:  # noqa: BLE001
        raise SessionFormatError("данные сессии повреждены") from exc


def sqlite_session_from_string(raw: str, path: str | Path) -> None:
    """Записать строку StringSession в файл `.session` (SQLite Telethon).

    Файл создаётся заново и сразу получает права 0600: это полный доступ
    к аккаунту. Сеть не используется, клиент Telethon на файле не запускается.

    Raises:
        SessionFormatError: Строка не разбирается как сессия Telethon.
        OSError: Файл не удалось создать или записать.
    """
    from telethon.crypto import AuthKey
    from telethon.sessions import SQLiteSession, StringSession

    cleaned = normalize_string_session(raw)
    source = StringSession(cleaned)
    target = Path(path)
    try:
        session = SQLiteSession(str(target))
        try:
            session.set_dc(source.dc_id, source.server_address, source.port)
            if source.auth_key is None:
                raise SessionFormatError("в сессии нет ключа авторизации")
            session.auth_key = AuthKey(source.auth_key.key)
        finally:
            session.close()
        os.chmod(target, 0o600)
    except OSError:
        raise
    except Exception as exc:  # noqa: BLE001 — граница с библиотекой
        raise SessionFormatError("не удалось собрать файл сессии") from exc
