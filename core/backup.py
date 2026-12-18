"""Автоматические бэкапы базы в `${HOLDER_ROOT}/backups`.

Копия делается штатным backup API SQLite, поэтому она согласована даже при
работающей панели. Схема и данные базы не меняются. Старые копии удаляются,
остаются последние `keep`. Если свежая копия уже есть, новая не создаётся.
"""

from __future__ import annotations

import logging
import re
import sqlite3
import time
from datetime import datetime, timezone
from pathlib import Path

from core.db import Database

PREFIX = "holder-"
SUFFIX = ".db"
_NAME_RE = re.compile(r"^holder-\d{8}-\d{6}(?:-\d+)?\.db$")
_log = logging.getLogger(__name__)


def list_backups(folder: Path) -> list[Path]:
    """Копии в каталоге, новые первыми."""
    if not folder.is_dir():
        return []
    return sorted(folder.glob(f"{PREFIX}*{SUFFIX}"), key=lambda p: (p.stat().st_mtime, p.name), reverse=True)


def _next_target(folder: Path) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
    target = folder / f"{PREFIX}{stamp}{SUFFIX}"
    counter = 1
    while target.exists():
        target = folder / f"{PREFIX}{stamp}-{counter}{SUFFIX}"
        counter += 1
    return target


def prune_backups(folder: Path, keep: int) -> list[Path]:
    """Удалить старые копии сверх `keep`, вернуть список удалённых."""
    removed: list[Path] = []
    if keep <= 0:
        return removed
    for old in list_backups(folder)[keep:]:
        old.unlink(missing_ok=True)
        removed.append(old)
    return removed


def _copy_connection(conn: sqlite3.Connection, folder: Path, keep: int) -> Path:
    """Скопировать открытое соединение SQLite в новую копию и почистить старые."""
    target = _next_target(folder)
    tmp = target.with_suffix(".tmp")
    dest = sqlite3.connect(tmp)
    try:
        try:
            conn.backup(dest)
        finally:
            dest.close()
        tmp.replace(target)
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise
    prune_backups(folder, keep)
    return target


def create_backup(db: Database, folder: Path, *, keep: int = 7) -> Path:
    """Сделать копию базы сейчас, даже если свежая уже есть.

    Raises:
        OSError: каталог недоступен или копирование не удалось.
    """
    return _copy_connection(db.conn, folder, keep)


def create_file_backup(source: Path, folder: Path, *, keep: int = 7) -> Path:
    """Копия базы по пути файла без открытия хранилища (для CLI).

    Использует штатный backup API SQLite: копия согласована, даже если панель
    работает в этот момент. Пароль хранилища не нужен.

    Raises:
        OSError: файл базы не найден или каталог недоступен.
        sqlite3.Error: база повреждена или занята.
    """
    path = Path(source)
    if not path.is_file():
        raise OSError(f"база не найдена: {path}")
    conn = sqlite3.connect(path, timeout=5.0)
    try:
        return _copy_connection(conn, folder, keep)
    finally:
        conn.close()


def backup_info(path: Path) -> dict[str, object]:
    """Имя, размер и время изменения копии для панели."""
    stat = path.stat()
    return {
        "name": path.name,
        "size": stat.st_size,
        "modified": int(stat.st_mtime),
        "modified_text": datetime.fromtimestamp(stat.st_mtime).strftime("%Y-%m-%d %H:%M"),
    }


def list_backup_info(folder: Path) -> list[dict[str, object]]:
    """Список копий для интерфейса, новые первыми."""
    return [backup_info(path) for path in list_backups(folder)]


def backup_path(folder: Path, name: str) -> Path | None:
    """Путь к копии по имени из белого списка; иначе None."""
    if not _NAME_RE.match(name or "") or Path(name).name != name:
        return None
    path = folder / name
    return path if path.is_file() else None


def delete_backup(folder: Path, name: str) -> bool:
    """Удалить копию по имени из белого списка; True, если файл был."""
    path = backup_path(folder, name)
    if path is None:
        return False
    path.unlink(missing_ok=True)
    return True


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
