"""Контроль целостности файла базы: детектор подмены, а не замок.

Хэш никогда не блокирует запуск и не участвует в расшифровке. Любая ошибка
здесь превращается в предупреждение, доступ к данным не теряется.

Хэш хранится рядом с базой, в `holder.db.integrity` (JSON), а не в таблице
`settings`: запись хэша внутри самого файла меняла бы этот файл, и при
следующем запуске хэши никогда бы не совпали. Ключи те же, что в ТЗ:
`db_integrity_hash`, `db_integrity_hash_prev`, `db_integrity_at`,
`db_integrity_ack_at`. Схема базы не меняется.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

from core.db import Database
from core.events import log_event

HASH = "db_integrity_hash"
PREV = "db_integrity_hash_prev"
AT = "db_integrity_at"
ACK = "db_integrity_ack_at"
DIRTY = "db_integrity_dirty"
CHUNK = 1024 * 1024

_log = logging.getLogger(__name__)


@dataclass
class IntegrityState:
    """Итог проверки при старте.

    Attributes:
        ok: Файл совпал с записанным при выключении (или записи ещё нет).
        hash: Хэш файла на момент проверки; им подтверждается плашка.
    """

    ok: bool = True
    hash: str = ""


def hash_file(path: Path) -> str:
    """sha256 файла, чтение блоками по 1 МБ."""
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        while block := handle.read(CHUNK):
            digest.update(block)
    return digest.hexdigest()


def sidecar(db: Database) -> Path:
    """Путь к файлу с записанным хэшем."""
    return db.path.with_name(db.path.name + ".integrity")


def _read(db: Database) -> dict[str, str]:
    """Прочитать запись; повреждённый файл считается пустым."""
    try:
        data = json.loads(sidecar(db).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return {k: str(v) for k, v in data.items()} if isinstance(data, dict) else {}


def _write(db: Database, data: dict[str, str]) -> None:
    """Записать атомарно: временный файл и замена."""
    target = sidecar(db)
    tmp = target.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, target)


def _warn(db: Database, event: str, error: Exception) -> None:
    """Предупреждение в журнал, если он доступен, иначе в лог процесса."""
    _log.warning("%s: %s", event, type(error).__name__)
    try:
        log_event(db.conn, "warn", event, error=type(error).__name__)
    except Exception:  # noqa: BLE001 — журнал может быть недоступен до миграций
        pass


def verify_integrity(db: Database) -> IntegrityState:
    """Сравнить файл базы с записью, сделанной при последнем выключении.

    Вызывать до миграций: миграция сама меняет файл. Совпадение с прошлым
    хэшем (`prev`) считается откатом файла, а не инцидентом.
    """
    try:
        data = _read(db)
        stored = data.get(HASH)
        if not stored or not db.path.exists():
            return IntegrityState(True, "")
        dirty = data.get(DIRTY) == "1"
        db.wal_checkpoint_truncate()
        current = hash_file(db.path)
        if current == stored:
            return IntegrityState(True, current)
        if current == data.get(PREV):
            data[HASH], data[AT] = current, _now()
            _write(db, data)
            return IntegrityState(True, current)
        if dirty:
            # Прошлый запуск не завершился штатно: файл изменила сама панель,
            # а не кто-то снаружи. Плашку не показываем, хэш освежаем.
            data[HASH], data[AT] = current, _now()
            _write(db, data)
            try:
                log_event(db.conn, "info", "integrity_unclean_shutdown", file=db.path.name)
            except Exception:  # noqa: BLE001 — таблицы журнала может ещё не быть
                pass
            return IntegrityState(True, current)
        try:
            log_event(db.conn, "warn", "integrity_mismatch", file=db.path.name)
        except Exception:  # noqa: BLE001 — таблицы журнала может ещё не быть
            pass
        return IntegrityState(False, current)
    except Exception as exc:  # noqa: BLE001 — проверка не должна ронять запуск
        _warn(db, "integrity_check_failed", exc)
        return IntegrityState(True, "")


def mark_running(db: Database) -> None:
    """Записать хэш запущенной панели и пометить запуск «грязным».

    Пока панель работает, файл базы меняется. Если процесс убьют, следующий
    старт увидит `dirty` и не примет это за подмену файла снаружи.
    """
    try:
        db.wal_checkpoint_truncate()
    except Exception as exc:  # noqa: BLE001
        _warn(db, "integrity_checkpoint_failed", exc)
    db.close()
    try:
        data = _read(db)
        data[HASH], data[AT], data[DIRTY] = hash_file(db.path), _now(), "1"
        _write(db, data)
    except Exception as exc:  # noqa: BLE001 — запуск нельзя прерывать
        _log.warning("integrity_mark_running_failed: %s", type(exc).__name__)


def record_integrity(db: Database) -> None:
    """Штатное выключение: чекпоинт, закрыть базу, записать хэш файла."""
    try:
        db.wal_checkpoint_truncate()
    except Exception as exc:  # noqa: BLE001
        _warn(db, "integrity_checkpoint_failed", exc)
    db.close()
    try:
        data = _read(db)
        fresh = hash_file(db.path)
        # После аварийного запуска не делаем новый хэш «предыдущим»: иначе
        # откат файла к состоянию убитого процесса выглядел бы штатным.
        if data.get(HASH) and data[HASH] != fresh and data.get(DIRTY) != "1":
            data[PREV] = data[HASH]
        data[HASH], data[AT], data[DIRTY] = fresh, _now(), "0"
        _write(db, data)
    except Exception as exc:  # noqa: BLE001 — выключение нельзя прерывать
        _log.warning("integrity_record_failed: %s", type(exc).__name__)


def acknowledge(db: Database, state: IntegrityState) -> None:
    """Подтвердить текущий хэш: плашка скрыта до следующего изменения файла."""
    try:
        data = _read(db)
        data[ACK] = state.hash
        _write(db, data)
    except Exception as exc:  # noqa: BLE001
        _warn(db, "integrity_ack_failed", exc)


def banner_visible(db: Database, state: IntegrityState) -> bool:
    """Показывать ли плашку: файл изменён и это ещё не подтверждено."""
    if state.ok:
        return False
    return _read(db).get(ACK) != state.hash


def _now() -> str:
    """Метка времени UTC."""
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
