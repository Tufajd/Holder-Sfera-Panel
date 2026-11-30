"""Текущий профиль устройства для фабрики Telethon-портов.

Импорт и авторизация резервируют профиль до первого подключения, но
фабрика портов не знает про аккаунт. Контекстная переменная передаёт
профиль в момент создания клиента, не меняя сигнатуры фабрик и тестовых
заглушек.
"""

from __future__ import annotations

from contextlib import contextmanager
from contextvars import ContextVar
from typing import Iterator

from core.device_profiles import DeviceProfile

_CURRENT: ContextVar[DeviceProfile | None] = ContextVar("holder_device_profile", default=None)


def current_profile() -> DeviceProfile | None:
    """Профиль, зарезервированный текущей операцией."""
    return _CURRENT.get()


@contextmanager
def profile_context(profile: DeviceProfile | None) -> Iterator[None]:
    token = _CURRENT.set(profile)
    try:
        yield
    finally:
        _CURRENT.reset(token)
