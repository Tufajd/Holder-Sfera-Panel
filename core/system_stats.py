"""Лёгкие системные метрики панели без внешних зависимостей.

Снимок нужен для плитки «Пульс» на обзоре: процессорное время процесса,
потребление памяти, размеры базы и WAL, свободное место и очередь задач.
Никакой телеметрии наружу: значения читаются из ОС и локальной SQLite.
"""

from __future__ import annotations

import shutil
import sqlite3
import sys
import threading
import time
from collections import deque
from pathlib import Path
from typing import Any

from core import accounts as account_repo

_cpu_lock = threading.Lock()
_cpu_last: tuple[float, float] | None = None
_history_lock = threading.Lock()
_history: deque[dict[str, Any]] = deque(maxlen=120)


def _rss_bytes() -> int:
    """Память процесса (RSS) в байтах; 0, если ОС не дала ответ."""
    if sys.platform == "win32":
        try:
            import ctypes
            from ctypes import wintypes

            class _Counters(ctypes.Structure):
                _fields_ = [
                    ("cb", wintypes.DWORD),
                    ("PageFaultCount", wintypes.DWORD),
                    ("PeakWorkingSetSize", ctypes.c_size_t),
                    ("WorkingSetSize", ctypes.c_size_t),
                    ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
                    ("QuotaPagedPoolUsage", ctypes.c_size_t),
                    ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
                    ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
                    ("PagefileUsage", ctypes.c_size_t),
                    ("PeakPagefileUsage", ctypes.c_size_t),
                ]

            counters = _Counters()
            counters.cb = ctypes.sizeof(counters)
            handle = ctypes.windll.kernel32.GetCurrentProcess()
            if ctypes.windll.psapi.GetProcessMemoryInfo(handle, ctypes.byref(counters), counters.cb):
                return int(counters.WorkingSetSize)
        except Exception:  # noqa: BLE001 — метрика не должна ронять страницу
            return 0
        return 0
    if sys.platform.startswith("linux"):
        try:
            with open("/proc/self/status", encoding="utf-8") as handle:
                for line in handle:
                    if line.startswith("VmRSS:"):
                        return int(line.split()[1]) * 1024
        except (OSError, ValueError, IndexError):
            return 0
        return 0
    try:
        import resource

        value = int(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss)
        return value if sys.platform == "darwin" else value * 1024
    except Exception:  # noqa: BLE001
        return 0


def cpu_percent() -> float:
    """Загрузка процессора этим процессом с прошлого вызова, 0–100 %."""
    global _cpu_last
    now = time.monotonic()
    cpu = time.process_time()
    with _cpu_lock:
        previous = _cpu_last
        _cpu_last = (now, cpu)
    if previous is None:
        return 0.0
    elapsed = now - previous[0]
    if elapsed <= 0:
        return 0.0
    used = max(0.0, cpu - previous[1])
    cores = max(1, _cpu_count())
    return round(min(100.0, used / elapsed * 100.0 / cores), 1)


def _cpu_count() -> int:
    try:
        import os

        return int(os.cpu_count() or 1)
    except Exception:  # noqa: BLE001
        return 1


def _file_mb(path: Path) -> float:
    try:
        return round(path.stat().st_size / (1024 * 1024), 2)
    except OSError:
        return 0.0


def _uptime(started_at: float | None) -> int:
    if not started_at:
        return 0
    return max(0, int(time.time() - started_at))


def snapshot(deps: Any, *, started_at: float | None = None) -> dict[str, Any]:
    """Собрать снимок метрик для `/api/live/pulse` и шаблона обзора."""
    conn = deps.db.conn
    try:
        stats = account_repo.stats(conn)
    except sqlite3.Error:
        stats = {"total": 0, "ready": 0, "limited": 0}
    queue = {"queued": 0, "running": 0}
    try:
        rows = conn.execute(
            "SELECT status, COUNT(*) AS n FROM jobs WHERE status IN ('queued', 'running') GROUP BY status"
        ).fetchall()
        for row in rows:
            key = str(row["status"])
            if key in queue:
                queue[key] = int(row["n"] or 0)
    except sqlite3.Error:
        pass
    db_path = Path(deps.db.path)
    try:
        free_mb = round(shutil.disk_usage(db_path.parent).free / (1024 * 1024), 1)
    except OSError:
        free_mb = 0.0
    data = {
        "ts": int(time.time()),
        "cpu_pct": cpu_percent(),
        "rss_mb": round(_rss_bytes() / (1024 * 1024), 1),
        "threads": threading.active_count(),
        "db_mb": _file_mb(db_path),
        "wal_mb": _file_mb(Path(str(db_path) + "-wal")),
        "disk_free_mb": free_mb,
        "uptime_s": _uptime(started_at),
        "accounts_total": int(stats.get("total", 0)),
        "accounts_ready": int(stats.get("ready", 0)),
        "jobs_queued": queue["queued"],
        "jobs_running": queue["running"],
    }
    point = {
        "ts": data["ts"],
        "cpu_pct": data["cpu_pct"],
        "rss_mb": data["rss_mb"],
        "jobs_queued": data["jobs_queued"],
        "jobs_running": data["jobs_running"],
    }
    with _history_lock:
        _history.append(point)
    return data


def history() -> list[dict[str, Any]]:
    """Кольцевая история снимков (последние 120 замеров) для графика пульса."""
    with _history_lock:
        return [dict(item) for item in _history]


def reset_history() -> None:
    """Очистить историю замеров (для тестов и перезапуска)."""
    with _history_lock:
        _history.clear()
