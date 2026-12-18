"""Обзор, журнал, ручной запуск синхронизации и служебные эндпоинты."""

from __future__ import annotations

import asyncio
import csv
import io
import ipaddress
import json
import os
import re
import socket
from datetime import datetime, timezone
from html import unescape
from typing import Any
from urllib.parse import urlencode, urljoin, urlsplit

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import (
    HTMLResponse, JSONResponse, RedirectResponse, Response,
)

from core import accounts as account_repo
from core import audit
from core import runtime_settings
from core import system_stats
from core.errors import HolderError
from core.events import log_event, redact, tail
from core import integrity as integrity_repo
from core import status as status_repo
from core.sync import last_run
from core.version import APP_VERSION, TDATA_PARSER_VERSION
from web.deps import AppDeps, get_deps, is_admin, read_form

router = APIRouter()

PREVIEW_LIMIT = 5

EVENT_LABELS = {
    "core_started": "Ядро запущено",
    "account_added": "Аккаунт добавлен",
    "account_ready": "Аккаунт авторизован",
    "account_deleted": "Аккаунт удалён",
    "account_import": "Аккаунт импортирован",
    "code_requested": "Запрошен код",
    "code_checked": "Проверены сообщения с кодом",
    "avatar_updated": "Фото профиля обновлено",
    "avatar_failed": "Фото профиля не обновилось",
    "avatar_fallback": "Фото профиля заменено заглушкой",
    "avatars_repaired": "Фото профилей восстановлены",
    "reg_date_detected": "Дата регистрации определена",
    "reg_date_failed": "Дату регистрации определить не удалось",
    "reg_date_manual": "Дата регистрации изменена вручную",
    "send_enqueued": "Отправка поставлена в очередь",
    "message_sent": "Сообщение отправлено",
    "sync_loop_started": "Цикл синхронизации запущен",
    "sync_loop_stopped": "Цикл синхронизации остановлен",
    "sync_finished": "Синхронизация завершена",
    "sync_paused": "Синхронизация приостановлена",
    "sync_resumed": "Синхронизация возобновлена",
    "sync_quiet_wait": "Синхронизация ждёт тишины",
    "sync_skipped": "Синхронизация пропущена",
    "sync_failed": "Синхронизация не удалась",
    "sync_crashed": "Синхронизация упала",
    "sync_schedule_saved": "Расписание синхронизации сохранено",
    "job_failed": "Задача завершилась ошибкой",
    "network_checked": "Проверка сети",
    "integrity_mismatch": "Файл базы изменён вне панели",
    "integrity_unclean_shutdown": "Панель завершилась некорректно",
    "panel_exported": "Панель экспортирована",
    "panel_export_failed": "Экспорт панели не удался",
    "panel_imported": "Архив влит в панель",
    "panel_import_failed": "Импорт архива не удался",
    "account_quarantined": "Аккаунт отправлен в карантин",
    "session_revoked": "Сессия аккаунта завершена",
    "session_exported": "Сессия экспортирована",
    "guest_policy_changed": "Изменены права гостей",
    "panel_token_changed": "Изменён токен входа",
    "access_expiry_set": "Настроено автозакрытие доступа",
    "panel_login": "Вход в панель",
    "panel_login_failed": "Неудачная попытка входа",
    "auth_code_sent": "Запрошен код подтверждения",
    "auth_bad_code": "Неверный код",
    "auth_cancelled": "Авторизация отменена",
    "auth_failed": "Авторизация не удалась",
    "auth_flood_wait": "Telegram просит подождать",
    "auth_ready": "Аккаунт авторизован",
    "auth_start_failed": "Не удалось начать вход",
    "spambot_checked": "Проверка @SpamBot",
    "export_finished": "Экспорт завершён",
    "export_failed": "Экспорт не удался",
    "tdata_import": "Импорт из TData",
    "tdata_preview_created": "Архив TData разобран",
    "tdata_preview_committed": "Импорт TData подтверждён",
    "tdata_preview_expired": "Разбор TData устарел",
    "account_proxy_added": "Прокси добавлен",
    "account_proxy_deleted": "Прокси удалён",
    "account_proxy_checked": "Прокси проверен",
    "account_proxies_checked": "Проверены прокси аккаунта",
    "account_proxy_mode": "Режим сети аккаунта изменён",
    "proxy_health_checked": "Проверка прокси",
    "alerts_saved": "Настройки уведомлений сохранены",
    "alerts_channels_saved": "Каналы уведомлений сохранены",
    "alerts_test_sent": "Тестовое уведомление отправлено",
    "alerts_channel_failed": "Уведомление не отправлено",
    "alerts_unbound": "Привязка чата уведомлений снята",
    "alerts_error": "Ошибка уведомлений",
    "notification_settings_saved": "Настройки уведомлений сохранены",
    "limits_saved": "Лимиты сохранены",
    "limits_reset": "Лимиты сброшены",
    "storage_settings_saved": "Настройки хранения сохранены",
    "maintenance_settings_saved": "Расписание обслуживания сохранено",
    "maintenance_finished": "Обслуживание базы завершено",
    "maintenance_failed": "Обслуживание базы не удалось",
    "package_imported": "Архив влит в панель",
    "package_import_failed": "Импорт архива не удался",
    "device_profile_applied": "Профиль устройства применён",
    "device_profile_conflict": "Конфликт профиля устройства",
    "panel_device_role": "Роль устройства изменена",
    "panel_device_owner": "Главное устройство изменено",
    "panel_device_notice": "Настройки устройства изменены",
    "panel_device_blocked": "Устройство заблокировано",
    "panel_device_removed": "Устройство удалено",
    "backup_created": "Создана резервная копия базы",
    "backup_deleted": "Удалена резервная копия базы",
    "net_lookup_enabled": "Справочник IP включён",
    "net_lookup_disabled": "Справочник IP выключен",
}

SYNC_STATUS_RU = {
    "succeeded": "успешно",
    "partial": "частично",
    "failed": "ошибка",
    "running": "идёт",
    "cancelled": "отменена",
}

NET_TITLES = {
    "direct": "прямой",
    "tun0": "VPN tun0",
    "socks5": "SOCKS5",
    "mtproxy": "MTProxy",
}


@router.get("/", response_class=HTMLResponse)
async def dashboard(request: Request, deps: AppDeps = Depends(get_deps)) -> HTMLResponse:
    """Сводка: ядро, сеть, аккаунты, синхронизация, последние события."""
    settings = deps.settings
    network = deps.network
    net = network.config if network is not None else settings.net
    net_check = network.last_check if network is not None else None
    everyone = account_repo.list_accounts(deps.db.conn)
    states = status_repo.states_for(deps.db.conn, everyone, stale_minutes=stale_minutes(deps))
    everyone = status_repo.sort_accounts(everyone, states)
    attention = _attention(everyone, states)
    return deps.renderer.render(
        request, "dashboard.html",
        page="board",
        attention=attention[:PREVIEW_LIMIT],
        attention_total=len(attention),
        accounts_total=len(everyone),
        heat=_heat(everyone, states),
        states=states,
        preview_limit=PREVIEW_LIMIT,
        stats=account_repo.stats(deps.db.conn),
        events=_preview_events(tail(deps.db.conn, 8)),
        net_mode=net.mode,
        net_title=NET_TITLES.get(net.mode, net.mode),
        net_detail=f"{net.host}:{net.port}" if net.mode in {"mtproxy", "socks5"} and net.host else "",
        net_check=net_check,
        api_configured=settings.api_configured,
        pid=os.getpid(),
        problems=_problems(deps),
        duration_text=_duration_text,
        sync_status_ru=SYNC_STATUS_RU,
        app_version=APP_VERSION,
        parser_version=TDATA_PARSER_VERSION,
        pulse=system_stats.snapshot(deps, started_at=getattr(request.app.state, "started_at", None)),
        **sync_context(deps),
    )


def _sync_state(deps: AppDeps) -> dict[str, Any]:
    """Состояние для кнопок паузы: идёт проход, тикает таймер или всё стоит."""
    service = deps.sync
    left = service.paused_left if service is not None else None
    return {
        "busy": bool(service is not None and service.busy),
        "paused": bool(service is not None and service.paused),
        "left": None if left is None else int(left),
        "interrupted": bool(service is not None and service.interrupted),
    }


@router.post("/sync/pause")
async def sync_pause(request: Request, deps: AppDeps = Depends(get_deps)) -> Response:
    """Остановить идущую синхронизацию или заморозить таймер с остатком."""
    await read_form(request)
    service = deps.sync
    if service is None or not deps.settings.api_configured:
        return JSONResponse({"ok": False, "error": "синхронизация недоступна"}, status_code=409)
    service.pause()
    return JSONResponse({"ok": True, **_sync_state(deps)})


@router.post("/sync/resume")
async def sync_resume(request: Request, deps: AppDeps = Depends(get_deps)) -> Response:
    """Продолжить с того же места (`mode=continue`) или начать отсчёт заново (`mode=reset`)."""
    form = await read_form(request)
    service = deps.sync
    if service is None or not deps.settings.api_configured:
        return JSONResponse({"ok": False, "error": "синхронизация недоступна"}, status_code=409)
    service.resume(reset=form.get("mode") == "reset")
    return JSONResponse({"ok": True, **_sync_state(deps)})


@router.post("/sync/run")
async def sync_now(request: Request, deps: AppDeps = Depends(get_deps)) -> Response:
    """Запустить полный проход синхронизации в фоне."""
    await read_form(request)
    wants_json = _wants_json(request)
    try:
        spawn_cycle(request.app, deps)
    except HTTPException as exc:
        if not wants_json:
            raise
        return JSONResponse(
            {"ok": False, "started": False, "error": str(exc.detail),
             "busy": bool(deps.sync is not None and deps.sync.busy)},
            status_code=exc.status_code,
        )
    if wants_json:
        return JSONResponse({"ok": True, "started": True, "busy": True}, status_code=202)
    return RedirectResponse("/", status_code=303)


@router.post("/integrity/ack")
async def integrity_ack(request: Request, deps: AppDeps = Depends(get_deps)) -> RedirectResponse:
    """Подтвердить, что изменение файла базы сделано владельцем."""
    await read_form(request)
    integrity_repo.acknowledge(deps.db, deps.integrity)
    return RedirectResponse(request.headers.get("referer") or "/", status_code=303)


HEAT_SLOTS = 120
LEVEL = {"ok": "ok", "risk": "warn", "banned": "err", "unauthorized": "idle"}


def _sync_schedule(deps: AppDeps):
    """Текущее расписание синхронизации из настроек без перезапуска."""
    return runtime_settings.sync_schedule(
        deps.db.conn,
        default_minutes=max(1, deps.settings.sync_minutes),
        default_jitter_pct=max(0, deps.settings.sync_jitter),
    )


def stale_minutes(deps: AppDeps) -> int:
    """Через сколько минут без синхронизации аккаунт считается рискованным."""
    return _sync_schedule(deps).minutes * 3 if deps.settings.sync_enabled else 0


def _heat(accounts: list, states: dict) -> list[dict]:
    """Тепловая карта на HEAT_SLOTS клеток.

    Аккаунтов не больше лимита: по клетке на каждый. Больше лимита: HEAT_SLOTS − 1
    клеток аккаунтов и последняя «+N» (N = всего − (HEAT_SLOTS − 1)) со ссылкой
    на полный список. Неизвестная дата регистрации — не заливка, а контур:
    цвет клетки остаётся за статусом.
    """
    shown = accounts if len(accounts) <= HEAT_SLOTS else accounts[: HEAT_SLOTS - 1]
    cells: list[dict] = []
    for acc in shown:
        state = states[int(acc["id"])]
        raw_last = state.last_check_at
        last = raw_last[:16].replace("T", " ") + " UTC" if raw_last[:2] == "20" else "ещё не было"
        # Ошибка даты регистрации помечает клетку контуром, но только
        # исправного аккаунта: бан, карантин и риск важнее.
        unknown = state.reg_error and state.status == "ok"
        tip = f"{account_repo.display_name(acc)}\n{state.label} · {state.reason}\nпоследняя проверка: {last}"
        if state.reg_error:
            tip += "\nдата регистрации: не определена"
        cells.append({
            "kind": "account", "id": acc["id"], "level": "unknown" if unknown else LEVEL[state.status],
            "quarantine": state.quarantine, "tip": tip,
        })
    if len(accounts) > HEAT_SLOTS:
        rest = len(accounts) - (HEAT_SLOTS - 1)
        cells.append({"kind": "next", "rest": rest, "tip": f"Ещё {rest}. Открыть все аккаунты"})
    return cells


def _attention_rank(account: Any, state: Any) -> int:
    """Тяжесть аккаунта для списка «Требуют внимания»: 0 — худшее."""
    if state.quarantine or state.status == status_repo.BANNED:
        return 0
    if state.status == status_repo.RISK:
        return 1
    if state.status == status_repo.UNAUTHORIZED:
        return 2
    if state.reg_error:
        return 3
    return 4


def _attention(accounts: list, states: dict) -> list:
    """Аккаунты, которые требуют внимания: карантин, риск, ограничения, ошибка даты."""
    picked = [a for a in accounts if _attention_rank(a, states[int(a["id"])]) < 4]
    picked.sort(key=lambda a: states[int(a["id"])].last_check_at, reverse=True)
    picked.sort(key=lambda a: _attention_rank(a, states[int(a["id"])]))
    return picked


def _duration_text(seconds: Any) -> str:
    """Длительность по-русски: «3 ч 14 мин», «14 мин», «20 с»."""
    try:
        total = max(0, int(seconds))
    except (TypeError, ValueError):
        return "0 с"
    hours, rest = divmod(total, 3600)
    minutes, secs = divmod(rest, 60)
    if hours:
        return f"{hours} ч {minutes} мин" if minutes else f"{hours} ч"
    if minutes:
        return f"{minutes} мин"
    return f"{secs} с"


def _event_sentence(event: str, meta: dict, label: str) -> str | None:
    """Человеческая фраза для частых событий обзора; None — показать label и meta."""
    if event in ("panel_login", "panel_login_failed") and meta.get("ip"):
        return f"{label} с {meta['ip']}"
    if event == "sync_paused" and meta.get("left") is not None:
        return f"Синхронизация приостановлена, осталось {_duration_text(meta['left'])}"
    if event == "sync_finished":
        status = SYNC_STATUS_RU.get(str(meta.get("status", "")), str(meta.get("status", "")))
        return f"Синхронизация: {status} · ок {meta.get('ok', 0)}, ошибок {meta.get('failed', 0)}"
    if event == "sync_skipped" and meta.get("reason"):
        return f"Синхронизация пропущена: {meta['reason']}"
    if event in ("sync_failed", "sync_crashed", "job_failed") and meta.get("error"):
        return f"Задача не выполнена: {meta['error']}"
    if event == "network_checked":
        return "Сеть: " + ("онлайн" if meta.get("ok") else "офлайн")
    if event == "auth_flood_wait" and meta.get("seconds") is not None:
        return f"Telegram просит подождать {_duration_text(meta['seconds'])}"
    return None


def _preview_events(rows: list[Any]) -> list[dict[str, Any]]:
    """События для обзора: человеческая фраза вместо сырого имени и JSON."""
    result: list[dict[str, Any]] = []
    for row in rows:
        label = EVENT_LABELS.get(row["event"], row["event"])
        try:
            parsed = json.loads(row["meta"]) if row["meta"] else {}
        except (TypeError, json.JSONDecodeError):
            parsed = {}
        meta = parsed if isinstance(parsed, dict) else {}
        sentence = _event_sentence(row["event"], meta, label)
        result.append({
            "ts": row["ts"],
            "level": row["level"],
            "text": sentence or label,
            "meta": "" if sentence else _meta_text(row["meta"]),
        })
    return result


def _all_states(deps: AppDeps) -> dict:
    """Состояния всех живых аккаунтов (для опроса и SSE)."""
    rows = account_repo.list_accounts(deps.db.conn)
    return status_repo.states_for(deps.db.conn, rows, stale_minutes=stale_minutes(deps))


def _problems(deps: AppDeps) -> dict[str, Any]:
    """Сводка активных проблем для плитки дашборда."""
    service = deps.problems
    if service is None:
        return {"total": 0, "critical": 0, "warning": 0, "severity": "ok", "label": "Всё в порядке"}
    return service.summary().as_dict()


def _wants_json(request: Request) -> bool:
    """Клиент просит JSON: fetch из панели или `Accept: application/json`."""
    return (
        request.headers.get("x-requested-with") == "fetch"
        or "application/json" in request.headers.get("accept", "")
    )


@router.get("/logs", response_class=HTMLResponse)
async def logs_page(
    request: Request,
    level: str = "",
    event: str = "",
    account: str = "",
    days: int = 7,
    q: str = "",
    deps: AppDeps = Depends(get_deps),
) -> HTMLResponse:
    """Журнал с фильтрами по уровню, событию, аккаунту, периоду и тексту."""
    filters = audit.clean_filters(
        level=level, event=event, account=account, days=days, query=q
    )
    rows, total = audit.search(deps.db.conn, filters)
    filter_qs = urlencode({
        key: value for key, value in {
            "level": filters["level"], "event": filters["event"],
            "account": "" if filters["account_id"] is None else filters["account_id"],
            "days": filters["days"], "q": filters["query"],
        }.items() if value not in ("", None, 7)
    })
    return deps.renderer.render(
        request, "logs.html", page="logs", rows=_log_rows(rows),
        total=total, filters=filters, filter_qs=filter_qs,
        events=sorted(EVENT_LABELS.items(), key=lambda item: item[1]),
    )


@router.get("/logs/export")
async def logs_export(
    format: str = "csv",
    level: str = "",
    event: str = "",
    account: str = "",
    days: int = 7,
    q: str = "",
    deps: AppDeps = Depends(get_deps),
) -> Response:
    """Выгрузить отфильтрованный журнал в CSV или JSON."""
    filters = audit.clean_filters(
        level=level, event=event, account=account, days=days, query=q
    )
    rows = audit.export_rows(deps.db.conn, filters)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
    if format == "json":
        payload = [
            {
                "id": row["id"], "ts": row["ts"], "level": row["level"],
                "event": row["event"], "account_id": row["account_id"],
                "meta": row["meta"],
            }
            for row in rows
        ]
        return Response(
            json.dumps(payload, ensure_ascii=False, indent=2),
            media_type="application/json; charset=utf-8",
            headers={
                "Content-Disposition": f'attachment; filename="holder-logs-{stamp}.json"',
                "Cache-Control": "no-store",
            },
        )
    out = io.StringIO()
    writer = csv.writer(out, delimiter=";", lineterminator="\r\n")
    writer.writerow(["id", "ts", "level", "event", "account_id", "meta"])
    for row in rows:
        writer.writerow([
            row["id"], row["ts"], row["level"], row["event"],
            row["account_id"] or "", row["meta"] or "",
        ])
    return Response(
        "\ufeff" + out.getvalue(),
        media_type="text/csv; charset=utf-8",
        headers={
            "Content-Disposition": f'attachment; filename="holder-logs-{stamp}.csv"',
            "Cache-Control": "no-store",
        },
    )


def _log_rows(rows: list[Any]) -> list[dict[str, Any]]:
    """Привести события к читаемому виду для таблицы журнала."""
    return [
        {
            "id": row["id"],
            "ts": row["ts"],
            "level": row["level"],
            "event": row["event"],
            "label": EVENT_LABELS.get(row["event"], row["event"]),
            "account_id": row["account_id"],
            "meta": _meta_text(row["meta"]),
        }
        for row in rows
    ]


def _meta_text(raw: str | None) -> str:
    """JSON-мета в строку `ключ=значение` без лишних кавычек."""
    if not raw:
        return ""
    try:
        value = json.loads(raw)
    except (TypeError, json.JSONDecodeError):
        return raw[:300]
    if not isinstance(value, dict):
        return str(value)[:300]
    parts = [f"{key}={item}" for key, item in value.items() if item is not None]
    return " · ".join(parts)[:300]


@router.get("/api/status")
async def api_status(deps: AppDeps = Depends(get_deps)) -> dict[str, Any]:
    """Машинный статус ядра для проверок и скриптов."""
    active_jobs = deps.db.conn.execute(
        "SELECT COUNT(*) FROM jobs WHERE status IN ('queued','running')"
    ).fetchone()[0]
    sync = sync_context(deps)
    last = sync["last_sync"]
    states = _all_states(deps)
    return {
        "core": "ok",
        "net": deps.network.config.mode if deps.network is not None else deps.settings.net.mode,
        "accounts": account_repo.stats(deps.db.conn),
        "account_states": {str(i): st.status for i, st in states.items()},
        "account_badges": {
            str(i): {"status": st.status, "quarantine": st.quarantine, "label": st.label}
            for i, st in states.items()
        },
        "jobs": {"active": int(active_jobs)},
        "sync": {
            "enabled": sync["sync_enabled"],
            "busy": sync["sync_busy"],
            "last_status": last["status"] if last else None,
            "last_finished_at": last["finished_at"] if last else None,
            "last_ok": last["accounts_ok"] if last else None,
            "last_failed": last["accounts_failed"] if last else None,
            "available": sync["sync_available"],
            "interval": sync["sync_interval"],
            "next_run_at": sync["next_sync_at"],
            "paused": sync["sync_paused"],
            "left": sync["sync_left"],
        },
        "version": deps.settings.version,
    }


@router.get("/healthz")
async def healthz() -> JSONResponse:
    """Живость процесса без авторизации: статус и версии."""
    return JSONResponse({
        "status": "ok",
        "version": APP_VERSION,
        "parser_version": TDATA_PARSER_VERSION,
    })


def sync_context(deps: AppDeps) -> dict[str, Any]:
    """Данные о синхронизации для обзора и статуса."""
    row = last_run(deps.db.conn) if deps.sync is not None else None
    available = deps.sync is not None and deps.settings.api_configured
    next_at = None
    if available and deps.settings.sync_enabled and deps.sync is not None:
        moment = deps.sync.next_run_at
        next_at = moment.strftime("%Y-%m-%dT%H:%M:%SZ") if moment else None
    return {
        "last_sync": dict(row) if row is not None else None,
        "sync_available": available,
        "sync_enabled": available and deps.settings.sync_enabled,
        "sync_interval": _sync_schedule(deps).minutes,
        "sync_busy": bool(deps.sync is not None and deps.sync.busy),
        "next_sync_at": next_at,
        "sync_paused": bool(deps.sync is not None and deps.sync.paused),
        "sync_left": _sync_state(deps)["left"],
        "sync_interrupted": bool(deps.sync is not None and deps.sync.interrupted),
        # кнопка остановки нужна, пока есть что останавливать
        "sync_can_pause": available and deps.sync is not None
        and (deps.settings.sync_enabled or deps.sync.busy or deps.sync.paused),
    }


WALLPAPER_MAX_BYTES = 15 * 1024 * 1024


def _check_wallpaper_url(value: str) -> str:
    """Пропустить http(s)-ссылку; локальные адреса и имена хостов — нет.

    DNS-ответ не проверяем: панель может ходить через VPN/туннель, где
    публичные домены резолвятся в приватные адреса. Блокируем только явные
    локальные имена и IP-литералы из частных диапазонов.
    """
    value = (value or "").strip()
    if not value or len(value) > 2048:
        raise HTTPException(status_code=400, detail="некорректная ссылка на обои")
    parts = urlsplit(value)
    if parts.scheme not in {"http", "https"} or not parts.hostname:
        raise HTTPException(status_code=400, detail="нужна ссылка http:// или https://")
    host = parts.hostname.lower().rstrip(".")
    if host in {"localhost", "localhost.localdomain"} or host.endswith((".local", ".internal", ".home.arpa")):
        raise HTTPException(status_code=400, detail="ссылки на локальную сеть запрещены")
    try:
        literal = ipaddress.ip_address(host.strip("[]"))
    except ValueError:
        literal = None
    if literal is not None:
        if not literal.is_global or literal.is_multicast:
            raise HTTPException(status_code=400, detail="ссылки на локальную сеть запрещены")
        return value
    try:
        socket.getaddrinfo(host, parts.port or (443 if parts.scheme == "https" else 80), proto=socket.IPPROTO_TCP)
    except OSError as exc:
        raise HTTPException(status_code=400, detail="не удалось найти хост из ссылки") from exc
    return value


def _wallpaper_from_html(page_url: str, body: str) -> str | None:
    """Вытащить прямую ссылку на обои из HTML-страницы (og:image, wallhaven full)."""
    host = (urlsplit(page_url).hostname or "").lower()
    if host.endswith("wallhaven.cc"):
        match = re.search(
            r"(?:https?:)?//w\.wallhaven\.cc/full/[A-Za-z0-9/._-]+|/full/[A-Za-z0-9/._-]+",
            body,
        )
        if match:
            raw = match.group(0)
            if raw.startswith("/full/"):
                raw = "https://w.wallhaven.cc" + raw
            elif raw.startswith("//"):
                raw = "https:" + raw
            return raw
    patterns = (
        r'<meta[^>]+(?:property|name)=["\'](?:og:image|twitter:image)["\'][^>]+content=["\']([^"\']+)',
        r'<meta[^>]+content=["\']([^"\']+)["\'][^>]+(?:property|name)=["\'](?:og:image|twitter:image)["\']',
        r'<link[^>]+rel=["\'](?:image_src|apple-touch-icon)["\'][^>]+href=["\']([^"\']+)',
    )
    for pattern in patterns:
        match = re.search(pattern, body, re.I)
        if match:
            href = unescape(match.group(1).strip())
            if href:
                return urljoin(page_url, href)
    return None


async def _fetch_wallpaper(url: str) -> tuple[bytes, str]:
    """Скачать картинку по ссылке; если это страница — найти на ней og:image."""
    import httpx

    headers = {"User-Agent": "Mozilla/5.0 (compatible; Holder Sfera wallpaper)"}
    try:
        async with httpx.AsyncClient(follow_redirects=True, timeout=20.0, headers=headers) as client:
            response = await client.get(url)
            if response.status_code >= 400:
                raise HTTPException(status_code=502, detail=f"сайт ответил кодом {response.status_code}")
            _check_wallpaper_url(str(response.url))
            ctype = (response.headers.get("content-type") or "").split(";")[0].strip().lower()
            if ctype == "text/html" or (not ctype and b"<html" in response.content[:2048].lower()):
                target = _wallpaper_from_html(str(response.url), response.text[:500_000])
                if not target:
                    raise HTTPException(status_code=502, detail="на странице не найдена картинка")
                _check_wallpaper_url(target)
                response = await client.get(target)
                if response.status_code >= 400:
                    raise HTTPException(status_code=502, detail=f"картинка ответила кодом {response.status_code}")
                _check_wallpaper_url(str(response.url))
                ctype = (response.headers.get("content-type") or "").split(";")[0].strip().lower()
            if not ctype.startswith("image/"):
                raise HTTPException(status_code=502, detail="ссылка ведёт не на картинку")
            content = response.content
            if len(content) > WALLPAPER_MAX_BYTES:
                raise HTTPException(status_code=413, detail="картинка больше 15 МБ")
            return content, ctype
    except HTTPException:
        raise
    except Exception as exc:  # noqa: BLE001 — сеть может не ответить
        raise HTTPException(status_code=502, detail="не удалось загрузить обои по ссылке") from exc


@router.get("/api/theme/wallpaper")
async def theme_wallpaper(
    request: Request, url: str = "", deps: AppDeps = Depends(get_deps),
) -> Response:
    """Проксировать обои для своей темы: ссылка может вести на страницу с картинкой."""
    if deps.settings.local_only:
        raise HTTPException(status_code=404, detail="загрузка обоев по ссылке отключена")
    if not is_admin(request):
        raise HTTPException(status_code=403, detail="обои доступны только администратору")
    target = _check_wallpaper_url(url)
    content, ctype = await _fetch_wallpaper(target)
    return Response(
        content, media_type=ctype,
        headers={"Cache-Control": "private, max-age=3600"},
    )


def spawn_cycle(app, deps: AppDeps) -> None:
    """Запустить ручной проход в фоне, не теряя ссылку на задачу.

    Raises:
        HTTPException: Синхронизация недоступна или уже идёт.
    """
    service = deps.sync
    if service is None or not deps.settings.api_configured:
        raise HTTPException(
            status_code=409,
            detail="синхронизация недоступна: нет Telegram API",
        )
    if service.busy:
        raise HTTPException(status_code=409, detail="синхронизация уже идёт")

    async def runner() -> None:
        try:
            await service.run_cycle("manual")
        except HolderError as exc:
            log_event(deps.db.conn, "warn", "sync_skipped", reason=str(exc))
        except Exception as exc:  # noqa: BLE001 — фон не должен падать молча
            log_event(deps.db.conn, "error", "sync_crashed", error=redact(str(exc)))

    app.state.sync_task = asyncio.create_task(runner())
