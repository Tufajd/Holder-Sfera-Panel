"""Профили устройств: приём списка, резервирование и назначение аккаунтам.

Инвариант: один активный аккаунт = один уникальный профиль. Уникальность
держит частичный индекс БД, а резервирование не даёт двум параллельным
импортам взять один профиль.
"""

from __future__ import annotations

import csv
import hashlib
import json
import sqlite3
import time
from dataclasses import dataclass
from typing import Any, Iterable

from core.db import Database
from core.errors import ConflictError
from core.events import log_event

PLATFORMS = ("android", "ios", "windows", "macos", "linux")
DEFAULT_LANG = "ru"
DEFAULT_SYS_LANG = "ru-RU"
RESERVATION_SECONDS = 15 * 60
SECTION = "Профили устройств"


@dataclass(frozen=True)
class DeviceProfile:
    """Параметры клиента, которые получает Telethon."""

    id: int | None
    name: str
    platform: str
    device_model: str
    system_version: str
    app_version: str
    lang_code: str = DEFAULT_LANG
    system_lang_code: str = DEFAULT_SYS_LANG

    def telegram_kwargs(self) -> dict[str, str]:
        """Именованные аргументы `TelegramClient` для профиля."""
        return {
            "device_model": self.device_model,
            "system_version": self.system_version,
            "app_version": self.app_version,
            "lang_code": self.lang_code,
            "system_lang_code": self.system_lang_code,
        }


def _text(value: Any) -> str:
    return str(value or "").strip()


def fingerprint(item: dict[str, Any]) -> str:
    """Стабильный хеш набора параметров: дубликаты не создаются."""
    parts = [
        _text(item.get("platform")).lower(),
        _text(item.get("device_model")),
        _text(item.get("system_version")),
        _text(item.get("app_version")),
        _text(item.get("lang_code") or DEFAULT_LANG).lower(),
        _text(item.get("system_lang_code") or DEFAULT_SYS_LANG).lower(),
    ]
    return hashlib.sha256("\x1f".join(parts).encode("utf-8")).hexdigest()


def _normalize(item: dict[str, Any]) -> dict[str, str]:
    """Проверить и привести строку списка к полям профиля."""
    name = _text(item.get("name"))
    platform = _text(item.get("platform")).lower()
    model = _text(item.get("device_model"))
    system = _text(item.get("system_version"))
    app = _text(item.get("app_version"))
    if not (name and platform and model and system and app):
        raise ValueError("нужны name, platform, device_model, system_version, app_version")
    if platform not in PLATFORMS:
        raise ValueError(f"неизвестная платформа: {platform}")
    return {
        "name": name,
        "platform": platform,
        "device_model": model,
        "system_version": system,
        "app_version": app,
        "lang_code": _text(item.get("lang_code")) or DEFAULT_LANG,
        "system_lang_code": _text(item.get("system_lang_code")) or DEFAULT_SYS_LANG,
    }


def parse_profiles(raw: str, filename: str = "") -> tuple[list[dict[str, str]], list[str]]:
    """Разобрать JSON, CSV или pipe-список устройств.

    Returns:
        (валидные профили, список ошибок по строкам).
    """
    text = raw.lstrip("\ufeff")
    lowered = filename.lower()
    if lowered.endswith(".json") or text.lstrip().startswith(("[", "{")):
        return _parse_json(text)
    return _parse_table(text)


def _parse_json(text: str) -> tuple[list[dict[str, str]], list[str]]:
    try:
        data = json.loads(text)
    except json.JSONDecodeError as exc:
        return [], [f"JSON: {exc.msg}"]
    if isinstance(data, dict):
        data = data.get("profiles") or data.get("devices") or []
    if not isinstance(data, list):
        return [], ["JSON: ожидался список профилей"]
    items: list[dict[str, str]] = []
    errors: list[str] = []
    for index, entry in enumerate(data, start=1):
        if not isinstance(entry, dict):
            errors.append(f"строка {index}: ожидался объект")
            continue
        try:
            items.append(_normalize(entry))
        except ValueError as exc:
            errors.append(f"строка {index}: {exc}")
    return items, errors


def _parse_table(text: str) -> tuple[list[dict[str, str]], list[str]]:
    lines = [
        line for line in text.splitlines()
        if line.strip() and not line.lstrip().startswith("#")
    ]
    if not lines:
        return [], ["пустой список"]
    delimiter = "|" if "|" in lines[0] else "," if "," in lines[0] else None
    if delimiter is None:
        return [], ["не найден разделитель | или ,"]
    rows = list(csv.reader(lines, delimiter=delimiter))
    header = [cell.strip().lower() for cell in rows[0]]
    has_header = "device_model" in header
    columns = header if has_header else _default_columns(len(rows[0]))
    items: list[dict[str, str]] = []
    errors: list[str] = []
    for index, row in enumerate(rows[1:] if has_header else rows, start=1):
        if not any(cell.strip() for cell in row):
            continue
        entry = {
            columns[pos]: cell.strip()
            for pos, cell in enumerate(row) if pos < len(columns)
        }
        try:
            items.append(_normalize(entry))
        except ValueError as exc:
            errors.append(f"строка {index}: {exc}")
    return items, errors


def _default_columns(count: int) -> list[str]:
    if count >= 8:
        return [
            "name", "device_model", "system_version", "app_version",
            "lang_code", "system_lang_code", "platform", "client",
        ]
    return [
        "name", "platform", "device_model", "system_version",
        "app_version", "lang_code", "system_lang_code",
    ][:count]


def import_profiles(
    db: Database, items: Iterable[dict[str, str]], *, source: str = "import"
) -> tuple[int, int, list[str]]:
    """Добавить профили; дубликаты по fingerprint пропускаются."""
    added = skipped = 0
    errors: list[str] = []
    now = time.time()
    with db.transaction() as tx:
        for item in items:
            try:
                clean = _normalize(item)
            except ValueError as exc:
                errors.append(str(exc))
                continue
            value = fingerprint(clean)
            cursor = tx.execute(
                """INSERT INTO device_profiles(
                       name, platform, device_model, system_version, app_version,
                       lang_code, system_lang_code, source, state, fingerprint,
                       created_at, updated_at
                   ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'free', ?, ?, ?)
                   ON CONFLICT(fingerprint) DO NOTHING""",
                (
                    clean["name"], clean["platform"], clean["device_model"],
                    clean["system_version"], clean["app_version"],
                    clean["lang_code"], clean["system_lang_code"], source,
                    value, now, now,
                ),
            )
            if cursor.rowcount:
                added += 1
            else:
                skipped += 1
    return added, skipped, errors


# --- чтение -------------------------------------------------------

def row_to_profile(row: sqlite3.Row) -> DeviceProfile:
    return DeviceProfile(
        id=int(row["id"]),
        name=str(row["name"]),
        platform=str(row["platform"]),
        device_model=str(row["device_model"]),
        system_version=str(row["system_version"]),
        app_version=str(row["app_version"]),
        lang_code=str(row["lang_code"]),
        system_lang_code=str(row["system_lang_code"]),
    )


def get_profile(conn: sqlite3.Connection, profile_id: int) -> sqlite3.Row | None:
    return conn.execute(
        "SELECT * FROM device_profiles WHERE id = ?", (profile_id,)
    ).fetchone()


def profile_for_account(conn: sqlite3.Connection, account_id: int) -> DeviceProfile | None:
    """Профиль, привязанный к аккаунту, или None."""
    row = conn.execute(
        """SELECT p.* FROM accounts a
             JOIN device_profiles p ON p.id = a.device_profile_id
            WHERE a.id = ?""",
        (account_id,),
    ).fetchone()
    return row_to_profile(row) if row is not None else None


def list_profiles(
    conn: sqlite3.Connection, *, state: str | None = None, limit: int = 200
) -> list[sqlite3.Row]:
    if state:
        return conn.execute(
            "SELECT * FROM device_profiles WHERE state = ? ORDER BY id LIMIT ?",
            (state, limit),
        ).fetchall()
    return conn.execute(
        "SELECT * FROM device_profiles ORDER BY id LIMIT ?", (limit,)
    ).fetchall()


def counts(conn: sqlite3.Connection) -> dict[str, int]:
    rows = conn.execute(
        "SELECT state, COUNT(*) AS n FROM device_profiles GROUP BY state"
    ).fetchall()
    result = {state: int(row["n"]) for state, row in ((r["state"], r) for r in rows)}
    result["total"] = sum(result.values())
    return result


def free_count(conn: sqlite3.Connection) -> int:
    return int(conn.execute(
        "SELECT COUNT(*) FROM device_profiles WHERE state = 'free'"
    ).fetchone()[0])


# --- резервирование -----------------------------------------------

def release_expired(db: Database, now: float | None = None) -> int:
    """Освободить профили с истёкшей резервацией."""
    moment = time.time() if now is None else now
    with db.transaction() as tx:
        rows = tx.execute(
            "SELECT profile_id FROM device_profile_reservations WHERE expires_at <= ?",
            (moment,),
        ).fetchall()
        ids = [int(row["profile_id"]) for row in rows]
        if not ids:
            return 0
        placeholders = ",".join("?" for _ in ids)
        tx.execute(
            f"DELETE FROM device_profile_reservations WHERE profile_id IN ({placeholders})",
            tuple(ids),
        )
        tx.execute(
            f"UPDATE device_profiles SET state = 'free', updated_at = ? "
            f"WHERE id IN ({placeholders}) AND state = 'reserved'",
            (moment, *ids),
        )
        for profile_id in ids:
            _log(tx, profile_id, None, "reservation_expired", "")
    return len(ids)


def reserve_free(
    db: Database, job_id: str, *, ttl: float = RESERVATION_SECONDS
) -> sqlite3.Row | None:
    """Зарезервировать один свободный профиль; None, если свободных нет."""
    release_expired(db)
    now = time.time()
    with db.transaction() as tx:
        row = tx.execute(
            "SELECT * FROM device_profiles WHERE state = 'free' ORDER BY RANDOM() LIMIT 1"
        ).fetchone()
        if row is None:
            return None
        tx.execute(
            "UPDATE device_profiles SET state = 'reserved', updated_at = ? WHERE id = ?",
            (now, row["id"]),
        )
        tx.execute(
            """INSERT INTO device_profile_reservations(profile_id, job_id, created_at, expires_at)
               VALUES (?, ?, ?, ?)
               ON CONFLICT(profile_id) DO UPDATE SET
                   job_id = excluded.job_id,
                   created_at = excluded.created_at,
                   expires_at = excluded.expires_at""",
            (row["id"], job_id, now, now + ttl),
        )
        _log(tx, int(row["id"]), None, "reserved", job_id)
    return row


def reserve_many(
    db: Database, job_id: str, count: int, *, ttl: float = RESERVATION_SECONDS
) -> list[sqlite3.Row]:
    """Зарезервировать `count` профилей целиком или не резервировать ничего."""
    if count <= 0:
        return []
    release_expired(db)
    now = time.time()
    with db.transaction() as tx:
        rows = tx.execute(
            "SELECT * FROM device_profiles WHERE state = 'free' ORDER BY RANDOM() LIMIT ?",
            (count,),
        ).fetchall()
        if len(rows) < count:
            return []
        ids = [int(row["id"]) for row in rows]
        placeholders = ",".join("?" for _ in ids)
        tx.execute(
            f"UPDATE device_profiles SET state = 'reserved', updated_at = ? "
            f"WHERE id IN ({placeholders})",
            (now, *ids),
        )
        tx.executemany(
            """INSERT INTO device_profile_reservations(profile_id, job_id, created_at, expires_at)
               VALUES (?, ?, ?, ?)
               ON CONFLICT(profile_id) DO UPDATE SET
                   job_id = excluded.job_id,
                   created_at = excluded.created_at,
                   expires_at = excluded.expires_at""",
            [(profile_id, job_id, now, now + ttl) for profile_id in ids],
        )
        for profile_id in ids:
            _log(tx, profile_id, None, "reserved", job_id)
    return list(rows)


def release_reservation(db: Database, profile_id: int, *, action: str = "released") -> None:
    """Снять резервацию и вернуть профиль в свободные."""
    now = time.time()
    with db.transaction() as tx:
        tx.execute(
            "DELETE FROM device_profile_reservations WHERE profile_id = ?", (profile_id,)
        )
        tx.execute(
            "UPDATE device_profiles SET state = 'free', updated_at = ? "
            "WHERE id = ? AND state = 'reserved'",
            (now, profile_id),
        )
        _log(tx, profile_id, None, action, "")


def assign(db: Database, profile_id: int, account_id: int) -> None:
    """Закрепить профиль за аккаунтом (уникальность держит индекс БД)."""
    now = time.time()
    try:
        with db.transaction() as tx:
            tx.execute(
                "UPDATE accounts SET device_profile_id = ?, device_profile_applied_at = NULL "
                "WHERE id = ?",
                (profile_id, account_id),
            )
            tx.execute(
                "UPDATE device_profiles SET state = 'assigned', updated_at = ? WHERE id = ?",
                (now, profile_id),
            )
            tx.execute(
                "DELETE FROM device_profile_reservations WHERE profile_id = ?", (profile_id,)
            )
            _log(tx, profile_id, account_id, "assigned", "")
    except sqlite3.IntegrityError as exc:
        raise ConflictError("профиль устройства уже занят другим аккаунтом") from exc


def set_applied(db: Database, account_id: int) -> None:
    with db.transaction() as tx:
        tx.execute(
            "UPDATE accounts SET device_profile_applied_at = ? WHERE id = ?",
            (time.time(), account_id),
        )


def release_account(db: Database, account_id: int, *, action: str = "released") -> int | None:
    """Освободить профиль удалённого/отвязанного аккаунта."""
    now = time.time()
    with db.transaction() as tx:
        row = tx.execute(
            "SELECT device_profile_id FROM accounts WHERE id = ?", (account_id,)
        ).fetchone()
        if row is None or row["device_profile_id"] is None:
            return None
        profile_id = int(row["device_profile_id"])
        tx.execute(
            "UPDATE accounts SET device_profile_id = NULL, device_profile_applied_at = NULL "
            "WHERE id = ?", (account_id,),
        )
        tx.execute(
            "UPDATE device_profiles SET state = 'free', updated_at = ? "
            "WHERE id = ? AND state = 'assigned'",
            (now, profile_id),
        )
        tx.execute("DELETE FROM device_profile_reservations WHERE profile_id = ?", (profile_id,))
        _log(tx, profile_id, account_id, action, "")
    return profile_id


def disable(db: Database, profile_id: int) -> bool:
    """Выключить профиль: он больше не участвует в назначении."""
    now = time.time()
    with db.transaction() as tx:
        row = tx.execute(
            "SELECT id FROM device_profiles WHERE id = ?", (profile_id,)
        ).fetchone()
        if row is None:
            return False
        tx.execute(
            "UPDATE accounts SET device_profile_id = NULL, device_profile_applied_at = NULL "
            "WHERE device_profile_id = ?", (profile_id,),
        )
        tx.execute(
            "UPDATE device_profiles SET state = 'disabled', updated_at = ? WHERE id = ?",
            (now, profile_id),
        )
        tx.execute("DELETE FROM device_profile_reservations WHERE profile_id = ?", (profile_id,))
        _log(tx, profile_id, None, "disabled", "")
    return True


def _log(conn: sqlite3.Connection, profile_id: int | None, account_id: int | None,
         action: str, detail: str) -> None:
    conn.execute(
        "INSERT INTO device_profile_log(profile_id, account_id, action, detail, ts) "
        "VALUES (?, ?, ?, ?, ?)",
        (profile_id, account_id, action, detail, time.time()),
    )


def log_conflict(db: Database, code: str, detail: str, *, account_id: int | None = None) -> None:
    """Записать конфликт профиля в журнал (алерты подхватят событие)."""
    log_event(
        db.conn, "warn", "device_profile_conflict",
        section=SECTION, subject_type="account" if account_id else "system",
        subject_id=str(account_id) if account_id else "profiles",
        subject_label=f"account_id={account_id}" if account_id else "профили устройств",
        error_code=code, detail=detail, account_id=account_id,
    )


def release_profile(db: Database, profile_id: int) -> int | None:
    """Освободить профиль: снять с аккаунта и вернуть в free."""
    now = time.time()
    with db.transaction() as tx:
        row = tx.execute(
            "SELECT id FROM device_profiles WHERE id = ?", (profile_id,)
        ).fetchone()
        if row is None:
            return None
        account = tx.execute(
            "SELECT id FROM accounts WHERE device_profile_id = ?", (profile_id,)
        ).fetchone()
        account_id = int(account["id"]) if account is not None else None
        tx.execute(
            "UPDATE accounts SET device_profile_id = NULL, device_profile_applied_at = NULL "
            "WHERE device_profile_id = ?", (profile_id,),
        )
        tx.execute(
            "UPDATE device_profiles SET state = 'free', updated_at = ? "
            "WHERE id = ? AND state <> 'disabled'",
            (now, profile_id),
        )
        tx.execute("DELETE FROM device_profile_reservations WHERE profile_id = ?", (profile_id,))
        _log(tx, profile_id, account_id, "released", "manual")
    return profile_id
