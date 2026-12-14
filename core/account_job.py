"""База для задач, которым нужна сохранённая сессия аккаунта.

Общее место для `sync` и `spambot_check`: проверка готовности, расшифровка
сессии, закрытие транспорта и одинаковая реакция на FLOOD_WAIT и
отозванную сессию. Сама операция передаётся колбэком.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from typing import TypeVar

from core import accounts as repo
from core import quarantine
from core.auth_fsm import TelegramPort
from core.crypto import Vault
from core.db import Database
from core.errors import (
    BAN_TEXT,
    AccountBanned,
    FloodWait,
    PeerFlood,
    SessionInvalidError,
)
from core.events import log_event

T = TypeVar("T")

SessionFactory = Callable[[str, int], TelegramPort]
SessionAction = Callable[[TelegramPort, int], Awaitable[T]]


class AccountJob:
    """Выполняет действие над одним готовым аккаунтом через его сессию."""

    def __init__(self, db: Database, vault: Vault, session_factory: SessionFactory) -> None:
        self._db = db
        self._vault = vault
        self._session_factory = session_factory

    async def _with_port(self, account_id: int | None, action: SessionAction[T]) -> T:
        """Поднять транспорт, выполнить действие, закрыть транспорт.

        Args:
            account_id: Аккаунт из задачи.
            action: Что сделать с подключённым транспортом.

        Returns:
            Результат действия.

        Raises:
            ConflictError: Аккаунт не готов или на паузе.
            FloodWait: Telegram просит подождать; пауза пишется в базу.
            SessionInvalidError: Сессия отозвана, аккаунт переводится в ERROR.
        """
        row = repo.require_ready(self._db, account_id)
        ready_id = int(row["id"])
        session = repo.load_session(self._db.conn, ready_id, self._vault)
        port = self._session_factory(session, ready_id)
        try:
            await port.connect()
            return await action(port, ready_id)
        except FloodWait as exc:
            repo.note_flood_pause(self._db, ready_id, exc.seconds)
            raise
        except PeerFlood:
            quarantine.quarantine_account(self._db, ready_id, "PEER_FLOOD")
            raise
        except SessionInvalidError as exc:
            repo.set_auth_state(
                self._db, ready_id, repo.ERROR,
                error=BAN_TEXT if isinstance(exc, AccountBanned)
                else "сессия недействительна: нужна повторная авторизация",
            )
            # Профиль больше не отдаётся: вместо пустого места остаётся
            # заглушка, пока синхронизация не принесёт настоящее фото.
            repo.set_avatar_fallback(self._db.conn, ready_id)
            log_event(
                self._db.conn, "info", "avatar_fallback",
                account_id=ready_id, error=type(exc).__name__,
            )
            raise
        finally:
            await port.close()
