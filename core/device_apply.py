"""Применение профиля устройства к уже добавленному аккаунту без перелогина.

Создаётся обычный порт аккаунта (фабрика уже подставляет параметры
устройства), выполняется безопасный `get_me`, после чего фиксируется время
применения. Сессия не меняется.
"""

from __future__ import annotations

from core import device_profiles
from core.account_job import AccountJob
from core.errors import ConflictError
from core.events import log_event


class DeviceApplyService(AccountJob):
    """Применяет профиль аккаунта через обычный транспорт."""

    async def apply(self, account_id: int) -> dict[str, object]:
        profile = device_profiles.profile_for_account(self._db.conn, account_id)
        if profile is None:
            raise ConflictError("у аккаунта нет профиля устройства")
        return await self._with_port(account_id, self._touch)

    async def _touch(self, port, account_id: int) -> dict[str, object]:
        me = await port.get_me()
        device_profiles.set_applied(self._db, account_id)
        log_event(
            self._db.conn, "info", "device_profile_applied",
            section="Профили устройств", subject_type="account",
            subject_id=str(account_id), subject_label=f"account_id={account_id}",
            account_id=account_id, telegram_id=getattr(me, "id", None),
        )
        return {"account_id": account_id, "applied": True}
