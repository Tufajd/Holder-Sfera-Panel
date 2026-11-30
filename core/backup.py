"""Автоматические бэкапы базы в `${HOLDER_ROOT}/backups`.

Копия делается штатным backup API SQLite, поэтому она согласована даже при
работающей панели. Схема и данные базы не меняются. Старые копии удаляются,
остаются последние `keep`. Если свежая копия уже есть, новая не создаётся.
"""

from __future__ import annotations

import logging
import sqlite3
import time
from datetime import datetime, timezone
from pathlib import Path

from core.db import Database

PREFIX = "holder-"
SUFFIX = ".db"
_log = logging.getLogger(__name__)


def list_backups(folder: Path) -> list[Path]:
    """Копии в каталоге, новые первыми."""
    if not folder.is_dir():
        return []
    return sorted(folder.glob(f"{PREFIX}*{SUFFIX}"), key=lambda p: p.name, reverse=True)


def maybe_backup(db: Database, folder: Path, *, keep: int = 7, every_hours: int = 12) -> Path | None:
    """Сделать копию базы, если последней нет или она старше `every_hours`.

    Returns:
        Путь к новой копии или None, если копия не нужна или не удалась.
        Ошибка копирования не мешает запуску панели.
    """
    try:
        folder.mkdir(parents=True, exist_ok=True)
        existing = list_backups(folder)
        if existing and time.time() - existing[0].stat().st_mtime < every_hours * 3600:
            return None
        stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
        target = folder / f"{PREFIX}{stamp}{SUFFIX}"
        tmp = target.with_suffix(".tmp")
        dest = sqlite3.connect(tmp)
        try:
            db.conn.backup(dest)
        finally:
            dest.close()
        tmp.replace(target)
        for old in list_backups(folder)[max(1, keep):]:
            old.unlink(missing_ok=True)
        return target
    except Exception as exc:  # noqa: BLE001 — бэкап не должен ронять запуск
        _log.warning("backup failed: %s", type(exc).__name__)
        return None
