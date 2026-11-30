"""Суточный роллап метрик из уже существующих таблиц.

Никакой внешней телеметрии: всё считается локально из `logs`, `jobs`,
`tdata_jobs`, `sync_runs` и `accounts` и складывается в `metrics_daily`.
Метрики живут отдельно от журнала, поэтому не пустеют после `prune_logs`.
"""

from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

DAY_FORMAT = "%Y-%m-%d"


def today() -> str:
    return datetime.now(timezone.utc).strftime(DAY_FORMAT)


def _labels(labels: dict[str, Any] | None) -> str:
    return json.dumps(labels or {}, sort_keys=True, ensure_ascii=False)


def _set(conn: sqlite3.Connection, day: str, key: str, labels: dict[str, Any], value: float) -> None:
    conn.execute(
        """INSERT INTO metrics_daily(day, key, labels_json, value)
           VALUES (?, ?, ?, ?)
           ON CONFLICT(day, key, labels_json) DO UPDATE SET value = excluded.value""",
        (day, key, _labels(labels), float(value)),
    )


def add(conn: sqlite3.Connection, key: str, value: float = 1.0, *, labels: dict[str, Any] | None = None,
        day: str | None = None) -> None:
    """Прибавить значение к суточной метрике (для событий в реальном времени)."""
    target = day or today()
    conn.execute(
        """INSERT INTO metrics_daily(day, key, labels_json, value)
           VALUES (?, ?, ?, ?)
           ON CONFLICT(day, key, labels_json) DO UPDATE SET value = value + excluded.value""",
        (target, key, _labels(labels), float(value)),
    )


def _day_start_epoch(day: str) -> float:
    moment = datetime.strptime(day, DAY_FORMAT).replace(tzinfo=timezone.utc)
    return moment.timestamp()


def _json_list(raw: Any) -> list[Any]:
    try:
        value = json.loads(raw or "[]")
    except (TypeError, ValueError):
        return []
    return value if isinstance(value, list) else []


def _json_dict(raw: Any) -> dict[str, Any]:
    try:
        value = json.loads(raw or "{}")
    except (TypeError, ValueError):
        return {}
    return value if isinstance(value, dict) else {}


def rollup(conn: sqlite3.Connection, *, day: str | None = None) -> None:
    """Пересчитать метрики за сутки из сырых таблиц (идемпотентно)."""
    target = day or today()
    start = _day_start_epoch(target)
    _rollup_imports(conn, target, start)
    _rollup_sync(conn, target, start)
    _rollup_logs(conn, target, start)
    _rollup_queue(conn, target)
    _rollup_db(conn, target)


def _rollup_imports(conn: sqlite3.Connection, day: str, start: float) -> None:
    try:
        rows = conn.execute(
            "SELECT status, total, errors, account_ids, parser_version "
            "FROM tdata_jobs WHERE created >= ?",
            (start,),
        ).fetchall()
    except sqlite3.Error:
        return
    totals: dict[str, float] = {}
    errors: dict[str, float] = {}
    found = imported = skipped = 0.0
    versions: dict[str, float] = {}
    for row in rows:
        errors_list = _json_list(row["errors"])
        accounts = _json_list(row["account_ids"])
        count = int(row["total"] or 0)
        status = str(row["status"])
        result = (
            "failed" if status == "failed"
            else ("partial" if errors_list else "ok")
        )
        totals[result] = totals.get(result, 0.0) + 1
        found += count
        imported += len(accounts)
        skipped += len(errors_list)
        for entry in errors_list:
            if isinstance(entry, dict):
                code = str(entry.get("error_code") or "UNKNOWN")
                errors[code] = errors.get(code, 0.0) + 1
        version = str(row["parser_version"] or "unknown")
        versions[version] = versions.get(version, 0.0) + 1
    for result, value in totals.items():
        _set(conn, day, "imports_total", {"source": "tdata", "result": result}, value)
    for code, value in errors.items():
        _set(conn, day, "import_errors_total", {"source": "tdata", "error_code": code}, value)
    _set(conn, day, "tdata_sessions_found", {}, found)
    _set(conn, day, "tdata_sessions_imported", {}, imported)
    _set(conn, day, "tdata_sessions_skipped", {}, skipped)
    for version, value in versions.items():
        _set(conn, day, "tdata_parser_versions", {"version": version}, value)


def _rollup_sync(conn: sqlite3.Connection, day: str, start: float) -> None:
    iso_start = datetime.fromtimestamp(start, timezone.utc).strftime("%Y-%m-%dT%H:%M:%S")
    try:
        rows = conn.execute(
            "SELECT status, accounts_ok, accounts_failed FROM sync_runs WHERE started_at >= ?",
            (iso_start,),
        ).fetchall()
    except sqlite3.Error:
        return
    counters: dict[str, float] = {}
    total_ok = total_failed = 0.0
    for row in rows:
        status = str(row["status"])
        counters[status] = counters.get(status, 0.0) + 1
        total_ok += int(row["accounts_ok"] or 0)
        total_failed += int(row["accounts_failed"] or 0)
    for status, value in counters.items():
        _set(conn, day, "sync_cycle", {"status": status}, value)
    _set(conn, day, "sync_accounts_ok", {}, total_ok)
    _set(conn, day, "sync_accounts_failed", {}, total_failed)


def _rollup_logs(conn: sqlite3.Connection, day: str, start: float) -> None:
    iso = datetime.fromtimestamp(start, timezone.utc).strftime("%Y-%m-%dT%H:%M:%S")
    try:
        rows = conn.execute(
            "SELECT event, meta FROM logs WHERE ts >= ? "
            "AND event IN ('auth_flood_wait','tdata_preview_created','tdata_preview_expired','tdata_preview_committed')",
            (iso,),
        ).fetchall()
    except sqlite3.Error:
        return
    flood: dict[str, float] = {}
    preview = {"created": 0.0, "expired": 0.0, "committed": 0.0}
    for row in rows:
        event = str(row["event"])
        meta = _json_dict(row["meta"])
        if event == "auth_flood_wait":
            key = str(meta.get("account_id") or "unknown")
            flood[key] = flood.get(key, 0.0) + 1
        elif event == "tdata_preview_created":
            preview["created"] += 1
        elif event == "tdata_preview_expired":
            preview["expired"] += 1
        elif event == "tdata_preview_committed":
            preview["committed"] += 1
    for account, value in flood.items():
        _set(conn, day, "flood_wait_total", {"account": account}, value)
    for name, value in preview.items():
        _set(conn, day, "preview_" + name, {}, value)


def _rollup_queue(conn: sqlite3.Connection, day: str) -> None:
    try:
        rows = conn.execute(
            "SELECT kind, status, COUNT(*) AS n FROM jobs GROUP BY kind, status"
        ).fetchall()
    except sqlite3.Error:
        return
    for row in rows:
        _set(conn, day, "jobs_queue", {"kind": str(row["kind"]), "status": str(row["status"])},
             float(row["n"] or 0))


def _rollup_db(conn: sqlite3.Connection, day: str) -> None:
    path = _db_path(conn)
    if path is None:
        return
    try:
        _set(conn, day, "db_size_bytes", {}, float(path.stat().st_size))
    except OSError:
        pass
    try:
        _set(conn, day, "wal_size_bytes", {}, float(Path(str(path) + "-wal").stat().st_size))
    except OSError:
        _set(conn, day, "wal_size_bytes", {}, 0.0)


def _db_path(conn: sqlite3.Connection) -> Path | None:
    try:
        row = conn.execute("PRAGMA database_list").fetchone()
    except sqlite3.Error:
        return None
    if row is None or not row["file"]:
        return None
    return Path(row["file"])


def series(conn: sqlite3.Connection, key: str, days: int = 7) -> list[dict[str, Any]]:
    """Ряды метрики по дням с разбивкой по ярлыкам."""
    since = datetime.now(timezone.utc).date().toordinal() - max(1, days)
    rows = conn.execute(
        "SELECT day, labels_json, value FROM metrics_daily WHERE key = ? ORDER BY day",
        (key,),
    ).fetchall()
    result: list[dict[str, Any]] = []
    for row in rows:
        try:
            ordinal = datetime.strptime(str(row["day"]), DAY_FORMAT).date().toordinal()
        except ValueError:
            continue
        if ordinal < since:
            continue
        result.append({
            "day": row["day"],
            "labels": _json_dict(row["labels_json"]),
            "value": row["value"],
        })
    return result


def cleanup(conn: sqlite3.Connection, keep_days: int) -> int:
    """Удалить метрики старше `keep_days` суток."""
    if keep_days <= 0:
        return 0
    cutoff = datetime.now(timezone.utc).date().toordinal() - keep_days
    rows = conn.execute("SELECT DISTINCT day FROM metrics_daily").fetchall()
    removed = 0
    for row in rows:
        try:
            ordinal = datetime.strptime(str(row["day"]), DAY_FORMAT).date().toordinal()
        except ValueError:
            continue
        if ordinal < cutoff:
            cursor = conn.execute("DELETE FROM metrics_daily WHERE day = ?", (row["day"],))
            removed += max(0, cursor.rowcount)
    return removed


def summary(conn: sqlite3.Connection, days: int = 1) -> dict[str, Any]:
    """Короткая сводка метрик для плиток диагностики."""
    rows = conn.execute(
        "SELECT key, labels_json, value FROM metrics_daily WHERE day = ?",
        (today(),),
    ).fetchall()
    data: dict[str, Any] = {}
    for row in rows:
        key = str(row["key"])
        labels = _json_dict(row["labels_json"])
        entry = data.setdefault(key, {"total": 0.0, "labels": []})
        entry["total"] += float(row["value"])
        entry["labels"].append({"labels": labels, "value": row["value"]})
    return data


def openmetrics(conn: sqlite3.Connection) -> str:
    """Текст в формате OpenMetrics без телефонов и ID аккаунтов."""
    rows = conn.execute(
        "SELECT key, labels_json, value FROM metrics_daily WHERE day = ?",
        (today(),),
    ).fetchall()
    lines: list[str] = []
    grouped: dict[str, list[sqlite3.Row]] = {}
    for row in rows:
        grouped.setdefault(str(row["key"]), []).append(row)
    for key in sorted(grouped):
        lines.append(f"# TYPE holder_{_name(key)} gauge")
        for row in grouped[key]:
            labels = _json_dict(row["labels_json"])
            pairs = ",".join(f'{_name(str(k))}="{_escape(str(v))}"' for k, v in sorted(labels.items()))
            suffix = f"{{{pairs}}}" if pairs else ""
            lines.append(f"holder_{_name(key)}{suffix} {float(row['value'])}")
    return "\n".join(lines) + "\n# EOF\n"


def _name(value: str) -> str:
    return "".join(ch if ch.isalnum() or ch == "_" else "_" for ch in value)


def _escape(value: str) -> str:
    return value.replace("\\", "\\\\").replace('"', '\\"').replace("\n", " ")
