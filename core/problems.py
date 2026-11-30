"""Активные проблемы панели: вычисляемый реестр для плитки и диагностики.

Проблемы не пишутся в журнал по каждой ошибке, а вычисляются из текущего
состояния базы одним проходом. Одна проблема = правило + сущность, поэтому
сто повторяющихся событий дают одну запись. Результат кэшируется на
`CACHE_SECONDS`, кэш сбрасывается вручную (`invalidate`).

Все данные обезличены: телефоны маскируются, секретов и путей нет.
"""

from __future__ import annotations

import json
import sqlite3
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from core import accounts as account_repo
from core import device_profile_guard as profile_guard
from core import integrity as integrity_repo
from core import runtime_settings
from core import status as status_repo
from core.integrity import IntegrityState
from core.sync import last_run

CRITICAL = "critical"
WARNING = "warning"
SEVERITIES = (CRITICAL, WARNING)

CACHE_SECONDS = 20.0
SYNC_STALE_FACTOR = 3
FLOOD_WINDOW_MINUTES = 60 * 24

# Раздел панели для уведомлений.
SECTION_ACCOUNTS = "Проверка аккаунта"
SECTION_IMPORT = "Импорт аккаунтов"
SECTION_DB = "База данных"
SECTION_SYNC = "Синхронизация"
SECTION_NET = "Прокси и сеть"
SECTION_JOBS = "Очередь задач"


@dataclass(frozen=True)
class Problem:
    """Одна активная проблема."""

    key: str
    severity: str
    title: str
    detail: str
    section: str
    subject_type: str
    subject_id: str
    subject_label: str
    account_id: int | None = None
    action: str = ""
    muted: bool = False

    @property
    def uid(self) -> str:
        """Уникальный ключ проблемы с привязкой (для заглушения)."""
        return f"{self.key}:{self.subject_id}"

    def as_dict(self) -> dict[str, Any]:
        return {
            "uid": self.uid,
            "key": self.key,
            "severity": self.severity,
            "title": self.title,
            "detail": self.detail,
            "section": self.section,
            "subject_type": self.subject_type,
            "subject_id": self.subject_id,
            "subject_label": self.subject_label,
            "account_id": self.account_id,
            "action": self.action,
            "muted": self.muted,
        }


@dataclass(frozen=True)
class ProblemsSummary:
    """Счётчики и максимальная тяжесть активных (не заглушённых) проблем."""

    total: int
    critical: int
    warning: int
    severity: str  # ok / warning / critical
    label: str

    def as_dict(self) -> dict[str, Any]:
        return {
            "total": self.total,
            "critical": self.critical,
            "warning": self.warning,
            "severity": self.severity,
            "label": self.label,
        }


def _mask_phone(phone: str | None) -> str:
    """Маска телефона: первые 2 и последние 2 цифры."""
    digits = "".join(ch for ch in (phone or "") if ch.isdigit())
    if len(digits) < 6:
        return "+***"
    return f"+{digits[:2]}***{digits[-2:]}"


def _account_label(row: sqlite3.Row) -> str:
    """Безопасная подпись аккаунта для сообщений и карточек."""
    username = row["username"]
    if username:
        return f"account_id={row['id']}, username=@{username}"
    return f"account_id={row['id']}, phone={_mask_phone(row['phone'])}"


def _day_start() -> str:
    return time.strftime("%Y-%m-%dT00:00:00.000Z", time.gmtime())


def _now_iso() -> str:
    moment = time.gmtime()
    return time.strftime("%Y-%m-%dT%H:%M:%S", moment) + f".{int(time.time() % 1 * 1000):03d}Z"


class ProblemsService:
    """Вычисляет проблемы, хранит короткий кэш и умеет заглушать."""

    def __init__(
        self,
        db,
        settings,
        integrity: IntegrityState | None = None,
    ) -> None:
        self._db = db
        self._settings = settings
        self._integrity = integrity or IntegrityState()
        self._cache: list[Problem] | None = None
        self._cached_at = 0.0

    # --- публичное ---------------------------------------------------

    def invalidate(self) -> None:
        """Сбросить кэш: следующий вызов пересчитает проблемы."""
        self._cache = None
        self._cached_at = 0.0

    def all(self, *, include_muted: bool = True) -> list[Problem]:
        """Все проблемы (по умолчанию вместе с заглушёнными)."""
        if self._cache is None or time.monotonic() - self._cached_at > CACHE_SECONDS:
            self._cache = self._collect()
            self._cached_at = time.monotonic()
        if include_muted:
            return list(self._cache)
        return [item for item in self._cache if not item.muted]

    def summary(self) -> ProblemsSummary:
        """Счётчики активных проблем без заглушённых."""
        active = [item for item in self.all() if not item.muted]
        critical = sum(1 for item in active if item.severity == CRITICAL)
        warning = len(active) - critical
        if critical:
            severity, label = CRITICAL, f"Проблемы: {len(active)}"
        elif warning:
            severity, label = WARNING, f"Требует внимания: {warning}"
        else:
            severity, label = "ok", "Всё в порядке"
        return ProblemsSummary(len(active), critical, warning, severity, label)

    def count(self) -> tuple[int, str, str]:
        """Короткая подпись для SSE: (итог, тяжесть, подпись)."""
        summary = self.summary()
        return summary.total, summary.severity, summary.label

    def mute(self, uid: str, actor: str = "admin") -> bool:
        """Заглушить проблему до устранения. Возвращает False, если её нет."""
        known = {item.uid for item in self.all()}
        if uid not in known:
            return False
        self._db.conn.execute(
            "INSERT INTO problem_mutes(key, muted_at, actor) VALUES (?, ?, ?) "
            "ON CONFLICT(key) DO UPDATE SET muted_at=excluded.muted_at, actor=excluded.actor",
            (uid, time.time(), actor),
        )
        self.invalidate()
        return True

    def unmute(self, uid: str) -> bool:
        """Вернуть проблему в счётчик."""
        cursor = self._db.conn.execute("DELETE FROM problem_mutes WHERE key = ?", (uid,))
        self.invalidate()
        return bool(cursor.rowcount)

    # --- вычисление -------------------------------------------------

    def _collect(self) -> list[Problem]:
        mutes = self._mutes()
        problems: list[Problem] = []
        problems += self._account_problems()
        problems += self._job_problems()
        problems += self._import_problems()
        problems += self._integrity_problems()
        problems += self._size_problems()
        problems += self._sync_problems()
        problems += self._proxy_problems()
        problems += self._flood_problems()
        problems += self._profile_problems()
        return [self._with_mute(item, mutes) for item in problems]

    @staticmethod
    def _with_mute(problem: Problem, mutes: set[str]) -> Problem:
        if problem.uid not in mutes:
            return problem
        return Problem(
            key=problem.key, severity=problem.severity, title=problem.title,
            detail=problem.detail, section=problem.section,
            subject_type=problem.subject_type, subject_id=problem.subject_id,
            subject_label=problem.subject_label, account_id=problem.account_id,
            action=problem.action, muted=True,
        )

    def _mutes(self) -> set[str]:
        try:
            rows = self._db.conn.execute("SELECT key FROM problem_mutes").fetchall()
        except sqlite3.Error:
            return set()
        return {str(row["key"]) for row in rows}

    def _account_problems(self) -> list[Problem]:
        rows = account_repo.list_accounts(self._db.conn)
        if not rows:
            return []
        states = status_repo.states_for(
            self._db.conn, rows, stale_minutes=self._stale_minutes()
        )
        result: list[Problem] = []
        for row in rows:
            state = states[int(row["id"])]
            label = _account_label(row)
            if state.status == status_repo.BANNED or state.quarantine:
                result.append(Problem(
                    key="account.banned", severity=CRITICAL,
                    title="Аккаунт забанен или в карантине",
                    detail=state.reason, section=SECTION_ACCOUNTS,
                    subject_type="account", subject_id=str(row["id"]),
                    subject_label=label, account_id=int(row["id"]), action="account",
                ))
            elif state.status == status_repo.UNAUTHORIZED:
                result.append(Problem(
                    key="account.unauthorized", severity=CRITICAL,
                    title="Аккаунт не авторизован",
                    detail=state.reason, section=SECTION_ACCOUNTS,
                    subject_type="account", subject_id=str(row["id"]),
                    subject_label=label, account_id=int(row["id"]), action="account",
                ))
        return result

    def _job_problems(self) -> list[Problem]:
        try:
            row = self._db.conn.execute(
                "SELECT COUNT(*) AS n FROM jobs WHERE status = 'unknown'"
            ).fetchone()
        except sqlite3.Error:
            return []
        count = int(row["n"] if row is not None else 0)
        if count <= 0:
            return []
        return [Problem(
            key="jobs.unknown", severity=WARNING,
            title="Задачи с неизвестным исходом",
            detail=f"Задач unknown: {count}. Проверьте, дошло ли сообщение.",
            section=SECTION_JOBS, subject_type="job", subject_id="unknown",
            subject_label=f"задач: {count}", action="logs",
        )]

    def _import_problems(self) -> list[Problem]:
        latest = self._latest_import()
        if latest is None:
            return []
        status, errors, job_id, parser_version = latest
        if status == "failed":
            return [Problem(
                key="import.all_failed", severity=CRITICAL,
                title="Импорт завершился ошибкой",
                detail=f"job={job_id}, ошибок: {len(errors)}",
                section=SECTION_IMPORT, subject_type="job", subject_id=str(job_id),
                subject_label=f"job={job_id}", action="imports",
            )]
        if status == "completed" and errors:
            return [Problem(
                key="import.partial", severity=WARNING,
                title="Импорт прошёл частично",
                detail=f"job={job_id}, ошибок: {len(errors)}",
                section=SECTION_IMPORT, subject_type="job", subject_id=str(job_id),
                subject_label=f"job={job_id}", action="imports",
            )]
        return []

    def _latest_import(self) -> tuple[str, list[Any], str, str | None] | None:
        try:
            row = self._db.conn.execute(
                "SELECT id, status, errors, parser_version FROM tdata_jobs "
                "ORDER BY updated DESC LIMIT 1"
            ).fetchone()
        except sqlite3.Error:
            return None
        if row is None:
            return None
        errors = _json_list(row["errors"])
        return str(row["status"]), errors, str(row["id"]), row["parser_version"]

    def _integrity_problems(self) -> list[Problem]:
        try:
            visible = integrity_repo.banner_visible(self._db, self._integrity)
        except Exception:  # noqa: BLE001 — диагностика не должна падать
            return []
        if not visible:
            return []
        return [Problem(
            key="db.integrity", severity=CRITICAL,
            title="Файл базы изменялся вне панели",
            detail="Данные не изменены, но факт требует подтверждения.",
            section=SECTION_DB, subject_type="db", subject_id="integrity",
            subject_label="database/holder.db", action="settings",
        )]

    def _size_problems(self) -> list[Problem]:
        threshold = runtime_settings.db_size_warn_bytes(self._db.conn)
        total = 0
        for path in (self._db.path, _wal_path(self._db.path)):
            try:
                total += path.stat().st_size
            except OSError:
                continue
        if total <= threshold:
            return []
        return [Problem(
            key="db.size", severity=WARNING,
            title="База данных выросла",
            detail=f"Занято {total // (1024 * 1024)} МБ, порог {threshold // (1024 * 1024)} МБ.",
            section=SECTION_DB, subject_type="db", subject_id="size",
            subject_label="database/holder.db", action="maintenance",
        )]

    def _sync_problems(self) -> list[Problem]:
        if not self._settings.sync_enabled:
            return []
        row = last_run(self._db.conn)
        interval = max(1, self._settings.sync_minutes) * 60
        limit = interval * SYNC_STALE_FACTOR
        if row is None:
            return [Problem(
                key="sync.stale", severity=WARNING,
                title="Синхронизация ещё не проходила",
                detail="Запустите синхронизацию или дождитесь планового прохода.",
                section=SECTION_SYNC, subject_type="system", subject_id="sync",
                subject_label="без привязки", action="board",
            )]
        finished = row["finished_at"] or row["started_at"]
        age = _seconds_since(str(finished))
        if age is None or age <= limit:
            return []
        return [Problem(
            key="sync.stale", severity=WARNING,
            title="Синхронизация давно не проходила",
            detail=f"Последний проход {int(age // 60)} мин назад.",
            section=SECTION_SYNC, subject_type="system", subject_id="sync",
            subject_label="без привязки", action="board",
        )]

    def _proxy_problems(self) -> list[Problem]:
        try:
            rows = self._db.conn.execute(
                """SELECT p.account_id, COUNT(*) AS total,
                          SUM(CASE WHEN p.last_error IS NOT NULL THEN 1 ELSE 0 END) AS errored,
                          MAX(p.last_ok_at) AS last_ok
                     FROM account_proxies p
                     JOIN accounts a ON a.id = p.account_id AND a.deleted_at IS NULL
                    GROUP BY p.account_id"""
            ).fetchall()
        except sqlite3.Error:
            return []
        result: list[Problem] = []
        for row in rows:
            if int(row["errored"] or 0) < int(row["total"] or 0):
                continue
            if row["last_ok"] is not None:
                continue
            result.append(Problem(
                key="proxy.dead", severity=WARNING,
                title="Все прокси аккаунта недоступны",
                detail=f"Аккаунт {row['account_id']}: прокси не отвечают.",
                section=SECTION_NET, subject_type="account",
                subject_id=str(row["account_id"]),
                subject_label=f"account_id={row['account_id']}",
                account_id=int(row["account_id"]), action="account",
            ))
        return result

    def _flood_problems(self) -> list[Problem]:
        now = _now_iso()
        try:
            rows = self._db.conn.execute(
                "SELECT id, phone, username, sync_retry_at FROM accounts "
                "WHERE deleted_at IS NULL AND sync_retry_at IS NOT NULL AND sync_retry_at > ?",
                (now,),
            ).fetchall()
        except sqlite3.Error:
            return []
        result: list[Problem] = []
        for row in rows:
            result.append(Problem(
                key="flood.recent", severity=WARNING,
                title="Telegram просит подождать",
                detail=f"Аккаунт на паузе до {row['sync_retry_at']}.",
                section=SECTION_ACCOUNTS, subject_type="account",
                subject_id=str(row["id"]), subject_label=_account_label(row),
                account_id=int(row["id"]), action="account",
            ))
        return result

    def _profile_problems(self) -> list[Problem]:
        result: list[Problem] = []
        for issue in profile_guard.inspect(self._db.conn):
            result.append(Problem(
                key=issue.key, severity=issue.severity, title="Проблема профиля устройства",
                detail=issue.detail, section="Профили устройств",
                subject_type="account" if issue.account_id else "profile",
                subject_id=str(issue.account_id or issue.profile_id or "profiles"),
                subject_label=(
                    f"account_id={issue.account_id}" if issue.account_id
                    else f"profile_id={issue.profile_id}" if issue.profile_id
                    else "профили устройств"
                ),
                account_id=issue.account_id,
                action="profiles",
            ))
        return result

    def _stale_minutes(self) -> int:
        if not self._settings.sync_enabled:
            return 0
        return max(1, self._settings.sync_minutes) * 3


def _wal_path(path: Path) -> Path:
    return Path(str(path) + "-wal")


def _json_list(raw: Any) -> list[Any]:
    try:
        value = json.loads(raw or "[]")
    except (TypeError, ValueError):
        return []
    return value if isinstance(value, list) else []


def _seconds_since(value: str) -> float | None:
    """Сколько секунд прошло с ISO-времени базы; None, если время не разобрать."""
    from datetime import datetime, timezone

    try:
        moment = datetime.strptime(value[:19], "%Y-%m-%dT%H:%M:%S")
    except (TypeError, ValueError):
        return None
    return max(0.0, (datetime.now(timezone.utc).replace(tzinfo=None) - moment).total_seconds())


def masked_phone(phone: str | None) -> str:
    """Публичная маска телефона (для уведомлений и отчётов)."""
    return _mask_phone(phone)
