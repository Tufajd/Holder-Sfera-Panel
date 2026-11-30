"""Переключатель внешнего доступа и таймер автозакрытия.

Начальное состояние берётся из ACCESS_MODE. Дальше его меняет только админ
устройства (прямое подключение с 127.0.0.1) на странице «Настройки». Состояние
живёт в памяти: после перезапуска панель снова следует ACCESS_MODE из `.env`.

Каждый открытый поток `/events` подписывается на шлюз. При закрытии доступа
внешние потоки получают `access.forbidden` сразу, без ожидания опроса.
Там же раздаются сигналы о смене прав гостей (`policy.changed`) и о новых
подключениях (`presence.changed`).
"""

from __future__ import annotations

import asyncio
import time


class AccessGate:
    """Состояние внешнего доступа, автозакрытие и подписчики на изменения."""

    def __init__(self, open_: bool, *, can_open: bool = True) -> None:
        self._open = bool(open_)
        self.can_open = can_open
        self.changed_at = int(time.time())
        self.expires_at: float | None = None
        self.expiry_minutes = 0
        self._waiters: set[asyncio.Event] = set()
        self.external_clients = 0
        self.policy_version = 0

    @property
    def is_open(self) -> bool:
        return self._open

    def remaining(self) -> int | None:
        """Сколько секунд осталось до автозакрытия; None, если таймер выключен."""
        if not self._open or self.expires_at is None:
            return None
        return max(0, int(round(self.expires_at - time.time())))

    def set_expiry(self, minutes: int | None) -> None:
        """Закрыть доступ автоматически через N минут; 0 или None — без таймера."""
        self.expiry_minutes = max(1, int(minutes)) if minutes else 0
        self.expires_at = (
            time.time() + self.expiry_minutes * 60
            if self._open and self.expiry_minutes else None
        )
        self._wake()

    def check_expiry(self) -> bool:
        """Закрыть доступ, если таймер истёк. Возвращает True при закрытии."""
        if self._open and self.expires_at is not None and time.time() >= self.expires_at:
            self.set_open(False)
            return True
        return False

    def set_open(self, value: bool) -> bool:
        """Открыть или закрыть доступ. Возвращает итоговое состояние."""
        value = bool(value) and self.can_open
        if value != self._open:
            self._open = value
            self.changed_at = int(time.time())
            if value and self.expiry_minutes:
                self.expires_at = time.time() + self.expiry_minutes * 60
            elif not value:
                self.expires_at = None
                self.expiry_minutes = 0
            self._wake()
        return self._open

    def touch_policy(self) -> None:
        """Права гостей изменились: разбудить потоки и поднять версию."""
        self.policy_version += 1
        self._wake()

    def subscribe(self) -> asyncio.Event:
        event = asyncio.Event()
        self._waiters.add(event)
        return event

    def unsubscribe(self, event: asyncio.Event) -> None:
        self._waiters.discard(event)

    def _wake(self) -> None:
        for event in list(self._waiters):
            event.set()
