"""Авто-обслуживание SQLite: WAL checkpoint, VACUUM и чистка старых данных.

Работает сам по интервалу, только в тихие часы и когда нет активных задач.
Перед `VACUUM` всегда делает резервную копию. Ошибка обслуживания не роняет
панель: пишется событие `maintenance.failed`, плитка диагностики становится
оранжевой.
"""

from __future__ import annotations

import asyncio
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable

from core import backup, export_jobs, metrics, runtime_settings
from core.db import Database
from core.events import log_event

SECTION = "База данных"


def _ts() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _wal_path(path: Path) -> Path:
    return Path(str(path) + "-wal")


class DatabaseMaintenance:
    """Периодическое обслуживание базы без участия пользователя."""

    def __init__(
        self,
        db: Database,
        settings,
        *,
        busy: Callable[[], bool] | None = None,
        quiet: Callable[[], bool] | None = None,
    ) -> None:
        self._db = db
        self._settings = settings
        self._busy = busy or (lambda: False)
        self._quiet = quiet or (lambda: False)
        self._stop = asyncio.Event()
        self._last_run = 0.0
        self._last_vacuum = 0.0

    # --- публичное ---------------------------------------------------

    def request_stop(self) -> None:
        self._stop.set()

    def size_report(self) -> dict[str, float]:
        """Размер файла БД, WAL и доля свободных страниц."""
        conn = self._db.conn
        try:
            page_count = int(conn.execute("PRAGMA page_count").fetchone()[0])
            free_pages = int(conn.execute("PRAGMA freelist_count").fetchone()[0])
            page_size = int(conn.execute("PRAGMA page_size").fetchone()[0])
        except Exception:  # noqa: BLE001 — диагностика не должна падать
            page_count = free_pages = 0
            page_size = 4096
        db_size = _size(self._db.path)
        wal_size = _size(_wal_path(self._db.path))
        ratio = (free_pages / page_count * 100.0) if page_count else 0.0
        return {
            "db_size_bytes": float(db_size),
            "wal_size_bytes": float(wal_size),
            "free_pages_pct": round(ratio, 1),
            "page_size": float(page_size),
        }

    def state(self) -> dict[str, object]:
        """Состояние для вкладки «Обслуживание»."""
        report = self.size_report()
        return {
            **report,
            **runtime_settings.maintenance_state(self._db.conn),
            "enabled": runtime_settings.maintenance_settings(self._db.conn).enabled,
        }

    async def run_once(self, *, force: bool = False) -> dict[str, object]:
        """Выполнить обслуживание, если оно разрешено и сейчас уместно."""
        conn = self._db.conn
        cfg = runtime_settings.maintenance_settings(conn)
        if not cfg.enabled and not force:
            return {"skipped": "disabled"}
        if not force and self._busy():
            return {"skipped": "busy"}
        if not force and self._quiet():
            return {"skipped": "quiet"}

        started = time.monotonic()
        actions: list[str] = []
        try:
            report = self.size_report()
            if force or report["wal_size_bytes"] > cfg.wal_threshold_bytes:
                conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
                runtime_settings.set_maintenance_state(conn, "last_wal", _ts())
                actions.append("wal_checkpoint")

            if force or self._should_vacuum(report, cfg.vacuum_threshold_pct):
                self._backup_before_vacuum()
                runtime_settings.set_maintenance_state(conn, "last_backup", _ts())
                conn.execute("VACUUM")
                self._last_vacuum = time.monotonic()
                runtime_settings.set_maintenance_state(conn, "last_vacuum", _ts())
                actions.append("vacuum")

            actions += self._prune(conn)
            self._last_run = time.monotonic()
            runtime_settings.set_maintenance_state(conn, "last_run", _ts())
            runtime_settings.set_maintenance_state(
                conn, "last_result", "ok: " + (", ".join(actions) or "нечего делать")
            )
            log_event(
                conn, "info", "maintenance_finished", section=SECTION,
                subject_type="db", subject_id="maintenance",
                subject_label="database/holder.db",
                actions=", ".join(actions) or "none",
                duration_ms=int((time.monotonic() - started) * 1000),
            )
            return {"ok": True, "actions": actions, "duration_ms": int((time.monotonic() - started) * 1000)}
        except Exception as exc:  # noqa: BLE001 — обслуживание не роняет панель
            runtime_settings.set_maintenance_state(
                conn, "last_result", f"failed: {type(exc).__name__}"
            )
            log_event(
                conn, "error", "maintenance_failed", section=SECTION,
                subject_type="db", subject_id="maintenance",
                subject_label="database/holder.db",
                error_code="MAINTENANCE_FAILED", detail=type(exc).__name__,
            )
            return {"ok": False, "error": type(exc).__name__}

    async def run(self) -> None:
        """Крутить обслуживание и часовой роллап метрик до `request_stop`."""
        while not self._stop.is_set():
            try:
                metrics.rollup(self._db.conn)
            except Exception:  # noqa: BLE001 — метрики не должны ронять фон
                pass
            cfg = runtime_settings.maintenance_settings(self._db.conn)
            due = not self._last_run or time.monotonic() - self._last_run >= max(1, cfg.hours) * 3600
            if due:
                await self.run_once()
            try:
                await asyncio.wait_for(self._stop.wait(), timeout=3600)
                return
            except TimeoutError:
                continue

    # --- внутреннее --------------------------------------------------

    def _should_vacuum(self, report: dict[str, float], threshold: int) -> bool:
        if report["free_pages_pct"] < threshold:
            return False
        return time.monotonic() - self._last_vacuum > 24 * 3600

    def _backup_before_vacuum(self) -> None:
        policy = runtime_settings.storage_policy(
            self._db.conn,
            default_hours=self._settings.backup_hours,
            default_keep=self._settings.backup_keep,
        )
        backup.maybe_backup(
            self._db, self._settings.backups_dir,
            keep=policy.backup_keep, every_hours=0,
        )

    def _prune(self, conn) -> list[str]:
        actions: list[str] = []
        policy = runtime_settings.storage_policy(
            conn,
            default_hours=self._settings.backup_hours,
            default_keep=self._settings.backup_keep,
        )
        if runtime_settings.prune_logs(conn, policy):
            actions.append("logs")

        limits = runtime_settings.effective_limits(conn, self._settings)
        keep_days = int(limits.get("metrics_keep_days", 90))
        if metrics.cleanup(conn, keep_days):
            actions.append("metrics")

        keep_jobs = int(limits.get("jobs_history_keep", 100))
        cursor = conn.execute(
            "DELETE FROM tdata_jobs WHERE id NOT IN ("
            "  SELECT id FROM tdata_jobs ORDER BY created DESC LIMIT ?)",
            (keep_jobs,),
        )
        if cursor.rowcount and cursor.rowcount > 0:
            actions.append("tdata_jobs")

        if export_jobs.cleanup(self._db):
            actions.append("exports")

        expired = conn.execute(
            "DELETE FROM tdata_previews WHERE expires_at <= ? OR consumed = 1", (time.time(),)
        )
        if expired.rowcount and expired.rowcount > 0:
            actions.append("previews")
            log_event(conn, "info", "tdata_preview_expired", section="Импорт аккаунтов",
                      subject_type="system", subject_id="preview",
                      subject_label="без привязки", count=expired.rowcount)
        return actions


def _size(path: Path) -> int:
    try:
        return path.stat().st_size
    except OSError:
        return 0
