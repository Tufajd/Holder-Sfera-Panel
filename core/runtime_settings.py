"""Настройки панели, которые меняются без перезапуска.

Значения лежат в таблице `settings` рядом с данными приложения. У каждой
настройки есть разумный предел: испорченное или подложенное значение не
должно выключать панель или вешать фон.
"""

from __future__ import annotations

import base64
import binascii
import sqlite3
import time
from dataclasses import dataclass
from datetime import datetime, timezone

from core.db import get_setting, set_setting

TOKEN_KEY = "panel_token_enc"
SESSION_TTL_KEY = "session_ttl_hours"
SESSION_CUT_KEY = "panel_sessions_cut"

SYNC_MINUTES_KEY = "sync_minutes"
SYNC_JITTER_KEY = "sync_jitter_pct"
QUIET_ON_KEY = "sync_quiet_on"
QUIET_FROM_KEY = "sync_quiet_from"
QUIET_TO_KEY = "sync_quiet_to"
QUIET_TZ_KEY = "sync_tz_minutes"

BACKUP_HOURS_KEY = "backup_hours"
BACKUP_KEEP_KEY = "backup_keep"
LOG_DAYS_KEY = "log_keep_days"
LOG_ROWS_KEY = "log_keep_rows"

BOT_ADMIN_KEY = "bot_admin_chat"
BOT_ADMIN_NAME_KEY = "bot_admin_name"
BOT_LINK_KEY = "bot_link_code"
BOT_LINK_EXP_KEY = "bot_link_expires"
BOT_OFFSET_KEY = "bot_offset"
BOT_NOTIFY_KEY = "bot_notify"
BOT_USERNAME_KEY = "bot_username"
BOT_ERROR_KEY = "bot_last_error"
BOT_POLL_KEY = "bot_last_poll"

QUIET_ZONES = (-720, -300, 0, 60, 120, 180, 240, 300, 360, 420, 480, 540, 600, 660, 720, 780, 840)


class SettingError(ValueError):
    """Значение не прошло проверку."""


def _int(conn: sqlite3.Connection, key: str, default: int, low: int, high: int) -> int:
    raw = get_setting(conn, key)
    try:
        value = int(raw) if raw not in (None, "") else default
    except (TypeError, ValueError):
        return default
    return value if low <= value <= high else default


def set_int(conn: sqlite3.Connection, key: str, value: int, low: int, high: int) -> int:
    if not low <= value <= high:
        raise SettingError(f"значение должно быть от {low} до {high}")
    set_setting(conn, key, str(value))
    return value


def _flag(conn: sqlite3.Connection, key: str, default: bool = False) -> bool:
    raw = get_setting(conn, key)
    if raw is None:
        return default
    return raw == "1"


def set_flag(conn: sqlite3.Connection, key: str, value: bool) -> bool:
    set_setting(conn, key, "1" if value else "0")
    return value


@dataclass(frozen=True)
class SyncSchedule:
    """Расписание фоновой синхронизации."""

    minutes: int
    jitter_pct: int
    quiet: bool
    quiet_from: int
    quiet_to: int
    tz_minutes: int

    @property
    def interval_seconds(self) -> float:
        return max(1.0, self.minutes * 60.0)

    @property
    def jitter_seconds(self) -> float:
        return self.interval_seconds * self.jitter_pct / 100.0


def sync_schedule(
    conn: sqlite3.Connection, *, default_minutes: int, default_jitter_pct: int
) -> SyncSchedule:
    """Текущее расписание синхронизации с проверкой границ."""
    return SyncSchedule(
        minutes=_int(conn, SYNC_MINUTES_KEY, max(1, default_minutes), 1, 1440),
        jitter_pct=_int(conn, SYNC_JITTER_KEY, max(0, min(50, default_jitter_pct)), 0, 50),
        quiet=_flag(conn, QUIET_ON_KEY),
        quiet_from=_int(conn, QUIET_FROM_KEY, 23, 0, 23),
        quiet_to=_int(conn, QUIET_TO_KEY, 7, 0, 23),
        tz_minutes=_int(conn, QUIET_TZ_KEY, 0, -720, 840),
    )


def quiet_active(schedule: SyncSchedule, now: datetime | None = None) -> bool:
    """Попадает ли текущий момент в тихие часы (с учётом смещения)."""
    if not schedule.quiet or schedule.quiet_from == schedule.quiet_to:
        return False
    moment = now or datetime.now(timezone.utc)
    local = moment.astimezone(timezone.utc).replace(tzinfo=None)
    hour = (local.hour + schedule.tz_minutes // 60) % 24
    if schedule.quiet_from < schedule.quiet_to:
        return schedule.quiet_from <= hour < schedule.quiet_to
    return hour >= schedule.quiet_from or hour < schedule.quiet_to


@dataclass(frozen=True)
class StoragePolicy:
    backup_hours: int
    backup_keep: int
    log_days: int
    log_rows: int


def storage_policy(
    conn: sqlite3.Connection, *, default_hours: int, default_keep: int
) -> StoragePolicy:
    return StoragePolicy(
        backup_hours=_int(conn, BACKUP_HOURS_KEY, default_hours, 1, 168),
        backup_keep=_int(conn, BACKUP_KEEP_KEY, default_keep, 1, 60),
        log_days=_int(conn, LOG_DAYS_KEY, 7, 0, 365),
        log_rows=_int(conn, LOG_ROWS_KEY, 20000, 1000, 200000),
    )


def prune_logs(conn: sqlite3.Connection, policy: StoragePolicy) -> int:
    """Удалить старый журнал: сначала по возрасту, затем по количеству."""
    removed = 0
    if policy.log_days > 0:
        cursor = conn.execute(
            "DELETE FROM logs WHERE ts < datetime('now', ?)",
            (f"-{policy.log_days} days",),
        )
        removed += max(0, cursor.rowcount)
    cursor = conn.execute(
        """DELETE FROM logs WHERE id NOT IN (
               SELECT id FROM logs ORDER BY id DESC LIMIT ?
           )""",
        (policy.log_rows,),
    )
    removed += max(0, cursor.rowcount)
    return removed


def session_ttl_seconds(conn: sqlite3.Connection, default_hours: int = 12) -> int:
    hours = _int(conn, SESSION_TTL_KEY, default_hours, 1, 720)
    return hours * 3600


def set_session_ttl(conn: sqlite3.Connection, hours: int) -> int:
    return set_int(conn, SESSION_TTL_KEY, hours, 1, 720)


def sessions_cut(conn: sqlite3.Connection) -> int:
    return _int(conn, SESSION_CUT_KEY, 0, 0, 2**31 - 1)


def cut_sessions(conn: sqlite3.Connection, now: int | None = None) -> int:
    """Завершить все сессии панели, выданные до текущей секунды."""
    cutoff = int(now if now is not None else time.time()) + 1
    set_setting(conn, SESSION_CUT_KEY, str(cutoff))
    return cutoff


def panel_token(conn: sqlite3.Connection, vault, fallback: str) -> str:
    """Токен панели: сохранённый в базе (зашифрован) или из окружения."""
    raw = get_setting(conn, TOKEN_KEY)
    if not raw:
        return fallback
    try:
        blob = base64.b64decode(raw.encode("ascii"), validate=True)
        return vault.decrypt(blob, "panel:token").decode("utf-8")
    except (ValueError, binascii.Error, UnicodeDecodeError, Exception):  # noqa: BLE001
        return fallback


def store_panel_token(conn: sqlite3.Connection, vault, token: str) -> str:
    """Сохранить новый токен панели зашифрованным."""
    blob = vault.encrypt(token.encode("utf-8"), "panel:token")
    set_setting(conn, TOKEN_KEY, base64.b64encode(blob).decode("ascii"))
    return token


# лимиты, задаваемые человеком

@dataclass(frozen=True)
class LimitSpec:
    """Описание одного лимита: подпись, диапазон и источник по умолчанию."""

    key: str
    title: str
    default: float
    low: float
    high: float
    unit: str = ""
    recommended: float | None = None
    setting_attr: str | None = None  # атрибут Settings для фолбэка на .env


LIMIT_SPECS: tuple[LimitSpec, ...] = (
    LimitSpec("tdata_max_accounts", "Сколько аккаунтов забирать из одной TData", 10, 1, 64, "шт.", 10),
    LimitSpec("tdata_max_mb", "Предел размера архива TData", 200, 1, 2048, "МБ", 512, "tdata_max_mb"),
    LimitSpec("tdata_timeout", "Таймаут разбора TData", 180, 30, 1800, "с", 600, "tdata_timeout"),
    LimitSpec("tdata_extract_max_mb", "Предел распаковки архива", 512, 16, 4096, "МБ", 1024),
    LimitSpec("tdata_extract_max_files", "Предел числа файлов в архиве", 20000, 100, 200000, "шт."),
    LimitSpec("tdata_extract_max_depth", "Предел глубины путей в архиве", 6, 2, 12, "ур."),
    LimitSpec("tdata_preview_ttl", "Сколько живёт окно выбора", 900, 60, 3600, "с", 1800),
    LimitSpec("tdata_pause_between", "Пауза между аккаунтами при импорте", 1.5, 0, 30, "с"),
    LimitSpec("import_max_mb", "Предел размера .session", 10, 1, 100, "МБ", 50, "import_max_mb"),
    LimitSpec("import_timeout", "Таймаут импорта сессии", 30, 5, 300, "с", 120, "import_timeout"),
    LimitSpec("upload_mb", "Предел размера отправляемого файла", 20, 1, 200, "МБ", 50, "upload_mb"),
    LimitSpec("jobs_history_keep", "Сколько TData-задач хранить", 100, 10, 1000, "шт."),
    LimitSpec("metrics_keep_days", "Сколько дней хранить метрики", 90, 7, 365, "дн."),
    LimitSpec("log_keep_days", "Сколько дней хранить журнал", 7, 1, 90, "дн."),
    LimitSpec("db_size_warn_mb", "Порог предупреждения о размере БД", 512, 16, 16384, "МБ"),
)

LIMIT_BY_KEY: dict[str, LimitSpec] = {spec.key: spec for spec in LIMIT_SPECS}


def _num(conn: sqlite3.Connection, key: str, default: float) -> float | None:
    raw = get_setting(conn, key)
    if raw in (None, ""):
        return None
    try:
        return float(raw)
    except (TypeError, ValueError):
        return None


def _coerce(value: float) -> float | int:
    return int(value) if float(value).is_integer() else value


def effective_limits(conn: sqlite3.Connection, settings) -> dict[str, float]:
    """Итоговые лимиты: настройка панели → .env → дефолт."""
    result: dict[str, float] = {}
    for spec in LIMIT_SPECS:
        stored = _num(conn, spec.key, spec.default)
        if stored is not None:
            result[spec.key] = stored
            continue
        env_value = 0.0
        if spec.setting_attr is not None:
            try:
                env_value = float(getattr(settings, spec.setting_attr))
            except (AttributeError, TypeError, ValueError):
                env_value = 0.0
        result[spec.key] = env_value if env_value > 0 else spec.default
    return result


def limit_sources(conn: sqlite3.Connection, settings) -> dict[str, str]:
    """Откуда взялось значение: панель, .env или дефолт."""
    result: dict[str, str] = {}
    for spec in LIMIT_SPECS:
        if _num(conn, spec.key, spec.default) is not None:
            result[spec.key] = "panel"
            continue
        env_value = 0.0
        if spec.setting_attr is not None:
            try:
                env_value = float(getattr(settings, spec.setting_attr))
            except (AttributeError, TypeError, ValueError):
                env_value = 0.0
        result[spec.key] = "env" if env_value > 0 else "default"
    return result


def set_limit(conn: sqlite3.Connection, key: str, raw: object) -> float | int:
    """Сохранить лимит после проверки диапазона."""
    spec = LIMIT_BY_KEY.get(key)
    if spec is None:
        raise SettingError(f"неизвестный лимит: {key}")
    try:
        value = float(str(raw).replace(",", "."))
    except (TypeError, ValueError):
        raise SettingError(f"{spec.title}: нужно число") from None
    if not spec.low <= value <= spec.high:
        raise SettingError(
            f"{spec.title}: значение от {_coerce(spec.low)} до {_coerce(spec.high)} {spec.unit}".strip()
        )
    stored = _coerce(value)
    set_setting(conn, key, str(stored))
    return stored


def reset_limits(conn: sqlite3.Connection, keys: list[str] | None = None) -> None:
    """Сбросить лимиты к значениям по умолчанию."""
    targets = keys or [spec.key for spec in LIMIT_SPECS]
    for key in targets:
        if key in LIMIT_BY_KEY:
            conn.execute("DELETE FROM settings WHERE key = ?", (key,))


def db_size_warn_bytes(conn: sqlite3.Connection) -> int:
    """Порог предупреждения о размере БД в байтах."""
    value = _num(conn, "db_size_warn_mb", 512) or 512
    return int(value * 1024 * 1024)


# авто-обслуживание

MAINTENANCE_ENABLED_KEY = "maintenance_enabled"
MAINTENANCE_HOURS_KEY = "maintenance_interval_hours"
MAINTENANCE_WAL_MB_KEY = "maintenance_wal_threshold_mb"
MAINTENANCE_VACUUM_PCT_KEY = "maintenance_vacuum_threshold_pct"

MAINTENANCE_LAST_KEY = "maintenance_last_run"
MAINTENANCE_LAST_WAL_KEY = "maintenance_last_wal"
MAINTENANCE_LAST_VACUUM_KEY = "maintenance_last_vacuum"
MAINTENANCE_LAST_BACKUP_KEY = "maintenance_last_backup"
MAINTENANCE_LAST_RESULT_KEY = "maintenance_last_result"


@dataclass(frozen=True)
class MaintenanceSettings:
    enabled: bool
    hours: int
    wal_threshold_bytes: int
    vacuum_threshold_pct: int


def maintenance_settings(conn: sqlite3.Connection) -> MaintenanceSettings:
    return MaintenanceSettings(
        enabled=_flag(conn, MAINTENANCE_ENABLED_KEY, True),
        hours=_int(conn, MAINTENANCE_HOURS_KEY, 24, 1, 168),
        wal_threshold_bytes=_int(conn, MAINTENANCE_WAL_MB_KEY, 64, 4, 1024) * 1024 * 1024,
        vacuum_threshold_pct=_int(conn, MAINTENANCE_VACUUM_PCT_KEY, 25, 1, 90),
    )


def maintenance_state(conn: sqlite3.Connection) -> dict[str, str | None]:
    keys = {
        "last_run": MAINTENANCE_LAST_KEY,
        "last_wal": MAINTENANCE_LAST_WAL_KEY,
        "last_vacuum": MAINTENANCE_LAST_VACUUM_KEY,
        "last_backup": MAINTENANCE_LAST_BACKUP_KEY,
        "last_result": MAINTENANCE_LAST_RESULT_KEY,
    }
    return {name: get_setting(conn, key) for name, key in keys.items()}


def set_maintenance_state(conn: sqlite3.Connection, name: str, value: str) -> None:
    keys = {
        "last_run": MAINTENANCE_LAST_KEY,
        "last_wal": MAINTENANCE_LAST_WAL_KEY,
        "last_vacuum": MAINTENANCE_LAST_VACUUM_KEY,
        "last_backup": MAINTENANCE_LAST_BACKUP_KEY,
        "last_result": MAINTENANCE_LAST_RESULT_KEY,
    }
    key = keys.get(name)
    if key is not None:
        set_setting(conn, key, value)


# уведомления об ошибках

ALERT_ERRORS_KEY = "alerts_on_error"
ALERT_PARTIAL_KEY = "alerts_on_partial"
ALERT_DELIVERY_KEY = "alerts_on_delivery_error"


def alert_on_error(conn: sqlite3.Connection) -> bool:
    return _flag(conn, ALERT_ERRORS_KEY, True)


def alert_on_partial(conn: sqlite3.Connection) -> bool:
    return _flag(conn, ALERT_PARTIAL_KEY, True)


def alert_on_delivery_error(conn: sqlite3.Connection) -> bool:
    return _flag(conn, ALERT_DELIVERY_KEY, True)


def set_alert_switches(
    conn: sqlite3.Connection, *, on_error: bool, on_partial: bool, on_delivery: bool
) -> None:
    set_flag(conn, ALERT_ERRORS_KEY, on_error)
    set_flag(conn, ALERT_PARTIAL_KEY, on_partial)
    set_flag(conn, ALERT_DELIVERY_KEY, on_delivery)


METRICS_ENDPOINT_KEY = "metrics_endpoint_enabled"


def metrics_endpoint_enabled(conn: sqlite3.Connection) -> bool:
    """Включён ли текстовый endpoint /metrics (по умолчанию выключен)."""
    return _flag(conn, METRICS_ENDPOINT_KEY, False)


def set_metrics_endpoint(conn: sqlite3.Connection, value: bool) -> bool:
    return set_flag(conn, METRICS_ENDPOINT_KEY, value)


# справочник IP и доменов (внешние бесплатные API, по умолчанию выключен)

NET_LOOKUP_KEY = "net_lookup_enabled"


def net_lookup_enabled(conn: sqlite3.Connection) -> bool:
    """Разрешены ли запросы к публичному справочнику IP (по умолчанию нет)."""
    return _flag(conn, NET_LOOKUP_KEY, False)


def set_net_lookup(conn: sqlite3.Connection, value: bool) -> bool:
    return set_flag(conn, NET_LOOKUP_KEY, value)


# профили устройств и экспорт

DEVICE_AUTO_ASSIGN_KEY = "device_profile_auto_assign"
DEVICE_STRICT_KEY = "device_profile_strict_mode"
APPLY_PROFILE_ON_IMPORT_KEY = "apply_profile_on_import"
EXPORT_TTL_KEY = "export_ttl_minutes"
TDATA_EXPORT_MODE_KEY = "tdata_export_default_mode"


def device_auto_assign(conn: sqlite3.Connection) -> bool:
    """Назначать профиль при импорте (по умолчанию да)."""
    return _flag(conn, DEVICE_AUTO_ASSIGN_KEY, True)


def device_strict(conn: sqlite3.Connection) -> bool:
    """Не импортировать аккаунт без свободного профиля (по умолчанию да)."""
    return _flag(conn, DEVICE_STRICT_KEY, True)


def apply_profile_on_import(conn: sqlite3.Connection) -> bool:
    return _flag(conn, APPLY_PROFILE_ON_IMPORT_KEY, True)


def export_ttl_minutes(conn: sqlite3.Connection) -> int:
    return _int(conn, EXPORT_TTL_KEY, 30, 1, 1440)


def tdata_export_mode(conn: sqlite3.Connection) -> str:
    raw = get_setting(conn, TDATA_EXPORT_MODE_KEY) or "single_common"
    return raw if raw in {"single_common", "separate"} else "single_common"


def set_device_settings(
    conn: sqlite3.Connection, *, auto_assign: bool, strict: bool, apply_on_import: bool
) -> None:
    set_flag(conn, DEVICE_AUTO_ASSIGN_KEY, auto_assign)
    set_flag(conn, DEVICE_STRICT_KEY, strict)
    set_flag(conn, APPLY_PROFILE_ON_IMPORT_KEY, apply_on_import)


def set_export_settings(conn: sqlite3.Connection, *, ttl_minutes: int, mode: str) -> None:
    set_int(conn, EXPORT_TTL_KEY, ttl_minutes, 1, 1440)
    if mode in {"single_common", "separate"}:
        set_setting(conn, TDATA_EXPORT_MODE_KEY, mode)
