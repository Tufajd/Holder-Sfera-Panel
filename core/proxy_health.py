"""Фоновая проверка здоровья прокси аккаунтов.

Сервис ничего не переключает сам: он только обновляет `last_ok_at`,
`last_error` и `last_checked_at`. Порядок failover в `account_proxies`
учитывает эти отметки, поэтому рабочий резерв поднимается выше сбойного.
"""

from __future__ import annotations

import asyncio
import logging

from core import account_proxies as proxies
from core.config import Settings
from core.crypto import Vault
from core.db import Database
from core.events import log_event


class ProxyHealthService:
    """Периодически проверять прокси аккаунтов с режимом `account`."""

    def __init__(self, db: Database, vault: Vault, settings: Settings) -> None:
        self._db = db
        self._vault = vault
        self._settings = settings
        self._stop = asyncio.Event()
        self._logger = logging.getLogger(__name__)

    @property
    def enabled(self) -> bool:
        """Есть ли смысл запускать фон."""
        return self._settings.proxy_check_minutes > 0 and self._settings.api_configured

    def request_stop(self) -> None:
        self._stop.set()

    async def run(self) -> None:
        """Первый проход через минуту, затем с настроенным интервалом."""
        minutes = self._settings.proxy_check_minutes
        if not self.enabled:
            return
        delay = min(60.0, minutes * 60.0)
        while not self._stop.is_set():
            try:
                await asyncio.wait_for(self._stop.wait(), timeout=delay)
                break
            except TimeoutError:
                pass
            try:
                summary = await self.check_all()
                self._logger.info(
                    "proxy health: checked=%s ok=%s failed=%s",
                    summary["checked"], summary["ok"], summary["failed"],
                )
            except asyncio.CancelledError:
                raise
            except Exception as exc:  # noqa: BLE001 — фон не должен ронять панель
                self._logger.warning("proxy health failed: %s", type(exc).__name__)
            delay = max(60.0, minutes * 60.0)

    async def check_all(self) -> dict[str, int]:
        """Проверить все прокси живых аккаунтов; одна ошибка не останавливает цикл."""
        rows = self._db.conn.execute(
            """SELECT id FROM accounts
                WHERE deleted_at IS NULL AND proxy_mode = 'account'
                ORDER BY id"""
        ).fetchall()
        checked = ok = failed = 0
        for row in rows:
            if self._stop.is_set():
                break
            account_id = int(row["id"])
            try:
                results = await proxies.check_account_proxies(
                    self._db, self._vault, self._settings, account_id
                )
            except Exception:  # noqa: BLE001 — аккаунт без сессии/API
                continue
            checked += len(results)
            ok += sum(1 for item in results if item["ok"])
            failed += sum(1 for item in results if not item["ok"])
        if checked:
            try:
                log_event(
                    self._db.conn, "info", "proxy_health_checked",
                    checked=checked, ok=ok, failed=failed,
                )
            except Exception:  # noqa: BLE001, S110
                pass
        return {"checked": checked, "ok": ok, "failed": failed}
