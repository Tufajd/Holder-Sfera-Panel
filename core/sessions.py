"""Сессии аккаунта: список активных входов и завершение чужих.

Работает по запросу оператора, без фоновых запусков. Текущую сессию панели
завершить нельзя: иначе панель сама выкинула бы себя из аккаунта.
"""

from __future__ import annotations

from typing import Any

from core.account_job import AccountJob
from core.errors import ConflictError
from core.events import log_event


class SessionsService(AccountJob):
    """Ручное управление сессиями Telegram одного готового аккаунта."""

    async def list(self, account_id: int) -> list[dict[str, Any]]:
        """Запросить у Telegram список активных сессий.

        Raises:
            ConflictError: Аккаунт не готов или на паузе.
            FloodWait: Telegram просит подождать.
            SessionInvalidError: Сессия отозвана.
        """
        async def action(port, _: int) -> list[dict[str, Any]]:
            items = await port.list_authorizations()
            return sorted(items, key=lambda i: (not i["current"], i["active"] or ""), reverse=False)

        return await self._with_port(account_id, action)

    async def revoke(self, account_id: int, auth_hash: str) -> None:
        """Завершить сессию по хэшу, кроме текущей сессии панели.

        Raises:
            ConflictError: Хэш неверный, сессия текущая или слишком свежая.
        """
        if not str(auth_hash).lstrip("-").isdigit():
            raise ConflictError("неверный идентификатор сессии")

        async def action(port, ident: int) -> None:
            items = await port.list_authorizations()
            target = next((i for i in items if i["hash"] == str(auth_hash)), None)
            if target is None:
                raise ConflictError("сессия не найдена: возможно, она уже завершена")
            if target["current"]:
                raise ConflictError("это текущая сессия панели: её нельзя завершить отсюда")
            await port.reset_authorization(int(auth_hash))
            log_event(self._db.conn, "info", "session_revoked", account_id=ident,
                      app=target["app"], platform=target["platform"])

        await self._with_port(account_id, action)
