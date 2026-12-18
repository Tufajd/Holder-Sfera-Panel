"""Страница диагностики, API проблем, метрик и обезличенного отчёта.

Доступ только с устройства панели (`ADMIN`). Секреты не покидают сервер:
отчёт проходит через `redact` и отдельный фильтр длинных строк.
"""

from __future__ import annotations

import csv
import io
import json
import re
import time
from datetime import datetime, timezone
from typing import Any

from fastapi import APIRouter, Depends, Request
from fastapi.responses import HTMLResponse, JSONResponse, Response

from core import crypto_backend, metrics as metrics_repo, problems as problems_repo, runtime_settings, system_stats
from core.version import (
    APP_VERSION, PREVIEW_FORMAT_VERSION, REPORT_FORMAT_VERSION, TDATA_PARSER_VERSION,
)
from web import security
from web.deps import AppDeps, get_deps
from web.routes.pages import sync_context

router = APIRouter()

_LONG_BLOB = re.compile(r"[A-Za-z0-9+/=]{40,}")
_SECRET_PAIR = re.compile(
    r"(?i)\b(password|pass|passcode|session|session_string|api_hash|token|secret|key)\s*=\s*\S+"
)
SECTION_IMPORT = "Импорт аккаунтов"


def _csrf_ok(request: Request, token: str | None = None) -> bool:
    cookie = request.cookies.get(security.COOKIE_CSRF)
    value = token if token is not None else request.headers.get("x-csrf-token")
    return security.csrf_ok(cookie, value)


def _service(deps: AppDeps) -> problems_repo.ProblemsService:
    if deps.problems is not None:
        return deps.problems
    return problems_repo.ProblemsService(deps.db, deps.settings, deps.integrity)


def _uptime(app) -> int:
    started = getattr(app.state, "started_at", None)
    return int(time.time() - started) if started else 0


def _queue(conn) -> dict[str, int]:
    rows = conn.execute(
        "SELECT status, COUNT(*) AS n FROM jobs GROUP BY status"
    ).fetchall()
    return {str(row["status"]): int(row["n"] or 0) for row in rows}


def _imports_feed(conn, limit: int = 40) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    try:
        rows = conn.execute(
            "SELECT * FROM tdata_jobs ORDER BY updated DESC LIMIT ?", (limit,)
        ).fetchall()
    except Exception:  # noqa: BLE001 — старая база
        rows = []
    for row in rows:
        errors = _json_list(row["errors"])
        items.append({
            "kind": "tdata",
            "job": str(row["id"]),
            "status": str(row["status"]),
            "message": str(row["message"] or ""),
            "total": int(row["total"] or 0),
            "added": len(_json_list(row["account_ids"])),
            "errors": errors,
            "error_code": row["error_code"],
            "parser_version": row["parser_version"],
            "preview_id": row["preview_id"],
            "correlation_id": row["correlation_id"],
            "created": row["created"],
            "updated": row["updated"],
        })
    return items


def _import_errors(conn, limit: int = 400) -> list[dict[str, Any]]:
    """Сгруппировать ошибки из журнала по error_code."""
    try:
        rows = conn.execute(
            "SELECT ts, level, event, account_id, meta FROM logs "
            "WHERE level IN ('warn','error') ORDER BY id DESC LIMIT ?",
            (limit,),
        ).fetchall()
    except Exception:  # noqa: BLE001
        return []
    groups: dict[str, dict[str, Any]] = {}
    for row in rows:
        meta = _json_dict(row["meta"])
        code = str(meta.get("error_code") or row["event"])
        entry = groups.setdefault(code, {
            "error_code": code, "count": 0, "last": row["ts"],
            "event": row["event"], "section": meta.get("section"),
            "detail": "", "subject": meta.get("subject_label") or "",
        })
        entry["count"] += 1
        if not entry["detail"]:
            entry["detail"] = str(meta.get("detail") or meta.get("message") or "")
    return sorted(groups.values(), key=lambda item: item["last"], reverse=True)


def _recent_import_logs(conn, limit: int = 20) -> list[dict[str, Any]]:
    try:
        rows = conn.execute(
            "SELECT ts, level, event, account_id, meta FROM logs "
            "WHERE event IN ('telethon_import','tdata_import','tdata_preview_created',"
            "'tdata_preview_committed','tdata_preview_expired') "
            "ORDER BY id DESC LIMIT ?",
            (limit,),
        ).fetchall()
    except Exception:  # noqa: BLE001
        return []
    result = []
    for row in rows:
        meta = _json_dict(row["meta"])
        result.append({
            "ts": row["ts"], "level": row["level"], "event": row["event"],
            "source": meta.get("source"), "error_code": meta.get("error_code"),
            "parser_version": meta.get("parser_version"),
            "account_id": row["account_id"],
        })
    return result


def _overview(deps: AppDeps, request: Request) -> dict[str, Any]:
    conn = deps.db.conn
    service = _service(deps)
    summary = service.summary()
    imports_today = 0
    try:
        start = datetime.now(timezone.utc).strftime("%Y-%m-%dT00:00:00")
        imports_today = int(conn.execute(
            "SELECT COUNT(*) FROM logs WHERE event IN ('tdata_import','telethon_import') "
            "AND ts >= ?", (start,),
        ).fetchone()[0])
    except Exception:  # noqa: BLE001
        imports_today = 0
    house = deps.housekeeping.state() if deps.housekeeping is not None else {}
    return {
        "problems": summary.as_dict(),
        "queue": _queue(conn),
        "imports_today": imports_today,
        "sync": sync_context(deps),
        "housekeeping": house,
        "size": house,
        "app_version": APP_VERSION,
        "parser_version": TDATA_PARSER_VERSION,
        "crypto": crypto_backend.crypto_overview(),
        "preview_format_version": PREVIEW_FORMAT_VERSION,
        "report_format_version": REPORT_FORMAT_VERSION,
        "uptime_seconds": _uptime(request.app),
        "limits": {key: runtime_settings.limit_sources(conn, deps.settings)[key]
                   for key in ("tdata_max_accounts", "tdata_preview_ttl")},
    }


def _period_days(period: str) -> int:
    return {"24h": 1, "7d": 7, "30d": 30}.get(period, 1)


@router.get("/diagnostics", response_class=HTMLResponse)
async def diagnostics_page(request: Request, deps: AppDeps = Depends(get_deps)) -> HTMLResponse:
    """Страница диагностики: обзор, проблемы, импорты, ошибки, метрики, обслуживание."""
    overview = _overview(deps, request)
    service = _service(deps)
    return deps.renderer.render(
        request, "diagnostics.html", page="diagnostics",
        overview=overview,
        problems=[item.as_dict() for item in service.all()],
        imports=_imports_feed(deps.db.conn),
        import_logs=_recent_import_logs(deps.db.conn),
        errors=_import_errors(deps.db.conn),
        maintenance=overview["housekeeping"],
        pulse=system_stats.snapshot(deps, started_at=getattr(request.app.state, "started_at", None)),
        app_version=APP_VERSION,
        parser_version=TDATA_PARSER_VERSION,
    )


@router.get("/api/live/pulse")
async def live_pulse(request: Request, deps: AppDeps = Depends(get_deps)) -> JSONResponse:
    """Живой пульс процесса: ЦП, память, очередь и история для графика."""
    started = getattr(request.app.state, "started_at", None)
    snapshot = system_stats.snapshot(deps, started_at=started)
    return JSONResponse({"success": True, "pulse": snapshot, "history": system_stats.history()})


@router.get("/api/diagnostics/summary")
async def diagnostics_summary(
    request: Request, deps: AppDeps = Depends(get_deps)
) -> JSONResponse:
    """Короткая сводка для плитки и автообновления."""
    overview = _overview(deps, request)
    overview["problems"] = _service(deps).summary().as_dict()
    return JSONResponse({"success": True, **overview})


@router.get("/api/diagnostics/problems")
async def diagnostics_problems(
    request: Request,
    severity: str = "",
    key: str = "",
    account: str = "",
    include_muted: int = 1,
    deps: AppDeps = Depends(get_deps),
) -> JSONResponse:
    """Список проблем с фильтрами."""
    items = _service(deps).all(include_muted=bool(include_muted))
    result = []
    for item in items:
        data = item.as_dict()
        if severity and data["severity"] != severity:
            continue
        if key and data["key"] != key:
            continue
        if account and str(data["account_id"]) != account:
            continue
        result.append(data)
    return JSONResponse({"success": True, "problems": result})


@router.post("/api/diagnostics/problems/{uid}/mute")
async def diagnostics_mute(uid: str, request: Request, deps: AppDeps = Depends(get_deps)) -> JSONResponse:
    """Скрыть проблему до устранения."""
    if not _csrf_ok(request):
        return JSONResponse({"success": False, "error_code": "CSRF",
                             "message": "Обновите страницу"}, status_code=403)
    ok = _service(deps).mute(uid, actor="admin")
    if not ok:
        return JSONResponse({"success": False, "error_code": "NOT_FOUND",
                             "message": "Проблема не найдена"}, status_code=404)
    return JSONResponse({"success": True, "muted": True, "problems": _service(deps).summary().as_dict()})


@router.delete("/api/diagnostics/problems/{uid}/mute")
async def diagnostics_unmute(uid: str, request: Request, deps: AppDeps = Depends(get_deps)) -> JSONResponse:
    """Вернуть заглушённую проблему в счётчик."""
    if not _csrf_ok(request):
        return JSONResponse({"success": False, "error_code": "CSRF",
                             "message": "Обновите страницу"}, status_code=403)
    _service(deps).unmute(uid)
    return JSONResponse({"success": True, "muted": False, "problems": _service(deps).summary().as_dict()})


@router.get("/api/diagnostics/metrics")
async def diagnostics_metrics(
    period: str = "24h", deps: AppDeps = Depends(get_deps)
) -> JSONResponse:
    """Метрики за период 24h / 7d / 30d."""
    days = _period_days(period)
    keys = (
        "imports_total", "import_errors_total", "tdata_sessions_found",
        "tdata_sessions_imported", "tdata_sessions_skipped", "tdata_parser_versions",
        "preview_created", "preview_committed", "preview_expired",
        "flood_wait_total", "sync_cycle", "jobs_queue", "db_size_bytes",
        "wal_size_bytes",
    )
    data = {key: metrics_repo.series(deps.db.conn, key, days) for key in keys}
    return JSONResponse({"success": True, "period": period, "metrics": data})


def _scrub(value: Any) -> Any:
    """Двойная редакция: маскировать длинные base64/hex строки и пары секретов."""
    if isinstance(value, str):
        masked = _SECRET_PAIR.sub(lambda m: f"{m.group(1)}=***", value)
        return _LONG_BLOB.sub("***", masked)
    if isinstance(value, dict):
        return {key: _scrub(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_scrub(item) for item in value]
    return value


def _report(request: Request, deps: AppDeps) -> dict[str, Any]:
    from core.events import redact

    service = _service(deps)
    header = {
        "app_version": APP_VERSION,
        "tdata_parser_version": TDATA_PARSER_VERSION,
        "report_format_version": REPORT_FORMAT_VERSION,
        "preview_format_version": PREVIEW_FORMAT_VERSION,
        "generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
    }
    payload = {
        "header": header,
        "problems": [item.as_dict() for item in service.all()],
        "imports": _imports_feed(deps.db.conn),
        "errors": _import_errors(deps.db.conn),
        "overview": _overview(deps, request),
    }
    return _scrub(redact(payload))


@router.get("/api/diagnostics/report")
async def diagnostics_report(
    request: Request, format: str = "json", deps: AppDeps = Depends(get_deps)
) -> Response:
    """Скачать обезличенный отчёт JSON или CSV."""
    payload = _report(request, deps)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
    if format == "csv":
        out = io.StringIO()
        writer = csv.writer(out, delimiter=";", lineterminator="\r\n")
        header = payload["header"]
        writer.writerow(["report_format_version", header["report_format_version"]])
        writer.writerow(["app_version", header["app_version"]])
        writer.writerow(["tdata_parser_version", header["tdata_parser_version"]])
        writer.writerow(["generated_at", header["generated_at"]])
        writer.writerow([])
        writer.writerow(["category", "key", "severity", "title", "subject", "detail"])
        for item in payload["problems"]:
            writer.writerow(["problem", item["key"], item["severity"], item["title"],
                             item["subject_label"], item["detail"]])
        for item in payload["imports"]:
            writer.writerow(["import", item["job"], item["status"], item["message"],
                             item["parser_version"], len(item["errors"])])
        for item in payload["errors"]:
            writer.writerow(["error", item["error_code"], "", item["event"],
                             item["subject"], item["detail"]])
        return Response(
            "\ufeff" + out.getvalue(),
            media_type="text/csv; charset=utf-8",
            headers={
                "Content-Disposition": f'attachment; filename="holder-diagnostics-{stamp}.csv"',
                "Cache-Control": "no-store",
            },
        )
    return Response(
        json.dumps(payload, ensure_ascii=False, indent=2),
        media_type="application/json; charset=utf-8",
        headers={
            "Content-Disposition": f'attachment; filename="holder-diagnostics-{stamp}.json"',
            "Cache-Control": "no-store",
        },
    )


@router.post("/api/maintenance/run")
async def maintenance_run(request: Request, deps: AppDeps = Depends(get_deps)) -> JSONResponse:
    """Запустить обслуживание базы вручную."""
    if not _csrf_ok(request):
        return JSONResponse({"success": False, "error_code": "CSRF",
                             "message": "Обновите страницу"}, status_code=403)
    if deps.housekeeping is None:
        return JSONResponse({"success": False, "error_code": "MAINTENANCE_UNAVAILABLE",
                             "message": "Обслуживание недоступно"}, status_code=503)
    result = await deps.housekeeping.run_once(force=True)
    return JSONResponse({"success": bool(result.get("ok")), **result})


@router.get("/metrics")
async def metrics_endpoint(request: Request, deps: AppDeps = Depends(get_deps)) -> Response:
    """OpenMetrics-выгрузка, если включена настройкой."""
    if not runtime_settings.metrics_endpoint_enabled(deps.db.conn):
        return JSONResponse({"success": False, "error_code": "METRICS_DISABLED",
                             "message": "Endpoint выключен"}, status_code=404)
    metrics_repo.rollup(deps.db.conn)
    return Response(metrics_repo.openmetrics(deps.db.conn),
                    media_type="application/openmetrics-text; version=1.0.0")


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
