"""Настройки сети: режим, ссылка на прокси и проверка соединения."""

from __future__ import annotations

from typing import Any

import asyncio
import re
import secrets
import sqlite3
import time

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse
from starlette.responses import Response

from fastapi.responses import RedirectResponse
from starlette.datastructures import UploadFile

from core import backup as backup_repo
from core import integrity as integrity_repo, netdiag, portability, runtime_settings
from core import net_lookup as net_lookup_repo
from core.events import log_event
from core.db import get_setting, set_setting
from core.errors import ArchiveError, HolderError, SendError
from core.send import remove_upload
from core.network import MODE_SOCKS5, ProxyConfig
from core.preflight import PreflightResult
from core.version import APP_VERSION, TDATA_PARSER_VERSION
from web import policy, security
from web.deps import (
    AppDeps, active_panel_token, describe_error, get_deps, import_limit, is_admin, is_external,
    cookie_flags, read_form, read_form_lists,
)
from web.uploads import store_upload

router = APIRouter(prefix="/settings")


def _local_admin(request: Request) -> bool:
    """Администратор именно с этого устройства (loopback), а не через туннель/сеть.

    Внешний доступ управляет видимостью панели снаружи, поэтому менять его
    может только локальный администратор: owner-cookie, пришедшая через
    туннель (X-Forwarded-For), права на переключатель не даёт.
    """
    return is_admin(request) and not is_external(request)


def _view(
    request: Request,
    deps: AppDeps,
    *,
    status: int = 200,
    error: str | None = None,
    notice: str | None = None,
    check: PreflightResult | None = None,
    transfer: dict[str, Any] | None = None,
) -> HTMLResponse:
    """Показать форму сети и, если есть, результат проверки."""
    network = deps.network
    snap = netdiag.snapshot()
    config = network.config if network is not None else deps.settings.net
    storage = runtime_settings.storage_policy(
        deps.db.conn,
        default_hours=deps.settings.backup_hours,
        default_keep=deps.settings.backup_keep,
    )
    schedule = runtime_settings.sync_schedule(
        deps.db.conn,
        default_minutes=max(1, deps.settings.sync_minutes),
        default_jitter_pct=max(0, deps.settings.sync_jitter),
    )
    return deps.renderer.render(
        request, "settings.html", page="settings", status=status,
        config=config,
        link_value=_link_value(config),
        modes=network_modes(),
        error=error, notice=notice,
        checked=check or (network.last_check if network is not None else None),
        network_available=network is not None,
        netinfo=snap,
        route_text=_route_text(snap),
        backups=backup_repo.list_backup_info(deps.settings.backups_dir),
        net_lookup_enabled=runtime_settings.net_lookup_enabled(deps.db.conn),
        exports=portability.list_exports(deps.db),
        transfer=transfer,
        alerts=deps.alerts.status() if deps.alerts is not None else None,
        storage=storage,
        schedule=schedule,
        quiet_zones=runtime_settings.QUIET_ZONES,
        auth_enabled=deps.settings.auth_enabled,
        panel_token_mask=security.mask_token(active_panel_token(deps)),
        panel_token_custom=bool(get_setting(deps.db.conn, runtime_settings.TOKEN_KEY)),
        session_ttl_hours=runtime_settings.session_ttl_seconds(deps.db.conn) // 3600,
        sessions_cut_at=runtime_settings.sessions_cut(deps.db.conn),
        limits=runtime_settings.effective_limits(deps.db.conn, deps.settings),
        limit_specs=runtime_settings.LIMIT_SPECS,
        limit_sources=runtime_settings.limit_sources(deps.db.conn, deps.settings),
        maintenance=runtime_settings.maintenance_settings(deps.db.conn),
        maintenance_state=runtime_settings.maintenance_state(deps.db.conn),
        metrics_enabled=runtime_settings.metrics_endpoint_enabled(deps.db.conn),
        alert_on_error=runtime_settings.alert_on_error(deps.db.conn),
        alert_on_partial=runtime_settings.alert_on_partial(deps.db.conn),
        alert_on_delivery=runtime_settings.alert_on_delivery_error(deps.db.conn),
        app_version=APP_VERSION,
        parser_version=TDATA_PARSER_VERSION,
        **_access_context(request, deps),
    )


def _access_context(request: Request, deps: AppDeps) -> dict[str, Any]:
    """Данные панели «Внешний доступ»: она видна только админу устройства."""
    gate = deps.access
    admin = _local_admin(request) and gate is not None
    grants = policy.load(deps.db.conn)
    return {
        "is_admin": admin,
        "access_open": bool(gate and gate.is_open),
        "access_can_open": bool(gate and gate.can_open),
        "access_clients": gate.external_clients if gate else 0,
        "access_expires": gate.remaining() if gate else None,
        "access_expiry_minutes": gate.expiry_minutes if gate else 0,
        "guest_policy": grants,
        "guest_readonly": policy.readonly(grants),
        "guest_summary": policy.describe(grants),
        "guest_caps": [
            {"key": cap, "title": policy.CAP_TITLES[cap], "on": grants[cap]}
            for cap in policy.CAPS
        ],
        "sync_on_start": get_setting(deps.db.conn, "sync_on_start") == "1",
        "sync_available": deps.sync is not None and deps.settings.sync_enabled,
    }


def _route_text(snap: netdiag.NetSnapshot) -> str:
    """Подпись про путь до Telegram."""
    return netdiag.describe_route(snap)


def _link_value(config: ProxyConfig) -> str:
    """Поле ссылки: для SOCKS5 показываем адрес, секрет MTProxy не раскрываем."""
    if config.mode == MODE_SOCKS5:
        return f"{config.host}:{config.port}"
    return ""


@router.get("", response_class=HTMLResponse)
async def settings_page(
    request: Request, deps: AppDeps = Depends(get_deps)
) -> HTMLResponse:
    """Экран настроек сети."""
    return _view(request, deps)


@router.post("/network", response_class=HTMLResponse)
async def save_network(
    request: Request, deps: AppDeps = Depends(get_deps)
) -> Response:
    """Сохранить режим и применить его к новым подключениям."""
    form = await read_form(request)
    if deps.network is None:
        return _view(request, deps, status=409,
                     error="Настройки сети недоступны")
    try:
        config = deps.network.update(form.get("mode", ""), form.get("link", ""))
    except HolderError as exc:
        return _view(request, deps, status=400, error=describe_error(exc))
    return _view(
        request, deps,
        notice=f"Режим сохранён: {config.label()}",
    )


@router.post("/access")
async def set_access(request: Request, deps: AppDeps = Depends(get_deps)) -> Response:
    """Открыть или закрыть внешний доступ на лету. Только с самого устройства (127.0.0.1)."""
    if deps.settings.local_only:
        return JSONResponse({"ok": False, "error": "Недоступно в локальном приложении"}, status_code=404)
    form = await read_form(request)
    gate = deps.access
    if gate is None or not _local_admin(request):
        return JSONResponse({"ok": False, "error": "Доступно только администратору устройства"}, status_code=403)
    want = form.get("open") == "1"
    if want and not gate.can_open:
        return JSONResponse(
            {"ok": False, "error": "Внешний доступ без входа не открывается: включите AUTH_ENABLED"},
            status_code=409,
        )
    state = gate.set_open(want)
    return JSONResponse({"ok": True, "open": state, "clients": gate.external_clients})


@router.post("/sync-start")
async def set_sync_start(request: Request, deps: AppDeps = Depends(get_deps)) -> Response:
    """Включить или выключить первый проход сразу после запуска панели. Только админ устройства."""
    form = await read_form(request)
    if not is_admin(request):
        return JSONResponse({"ok": False, "error": "Доступно только администратору устройства"}, status_code=403)
    value = form.get("enabled") == "1"
    set_setting(deps.db.conn, "sync_on_start", "1" if value else "0")
    return JSONResponse({"ok": True, "enabled": value})


TOKEN_MIN = 20
TOKEN_MAX = 256


@router.post("/panel-token", response_class=HTMLResponse)
async def rotate_panel_token(
    request: Request, deps: AppDeps = Depends(get_deps)
) -> Response:
    """Сменить токен входа без перезапуска и выдать сессию под новый ключ."""
    if deps.settings.local_only:
        return JSONResponse({"ok": False, "error": "Недоступно в локальном приложении"}, status_code=404)
    form = await read_form(request)
    if not is_admin(request):
        return _view(request, deps, status=403,
                     error="Токен доступен только администратору устройства")
    if not deps.settings.auth_enabled:
        return _view(request, deps, status=409,
                     error="Вход по токену выключен (AUTH_ENABLED=false)")
    action = form.get("action", "set")
    if action == "reset":
        set_setting(deps.db.conn, runtime_settings.TOKEN_KEY, "")
        token = active_panel_token(deps)
        notice = "Токен снова берётся из .env или генерируется при запуске"
    elif action == "generate":
        token = secrets.token_urlsafe(24)
        runtime_settings.store_panel_token(deps.db.conn, deps.vault, token)
        notice = f"Новый токен входа: {token}. Сохраните его: больше он не показывается."
    else:
        token = (form.get("token") or "").strip()
        if not TOKEN_MIN <= len(token) <= TOKEN_MAX:
            return _view(
                request, deps, status=400,
                error=f"Токен должен быть от {TOKEN_MIN} до {TOKEN_MAX} символов",
            )
        if any(ch.isspace() or not 33 <= ord(ch) <= 126 for ch in token):
            return _view(request, deps, status=400,
                         error="Токен: только печатные символы без пробелов")
        runtime_settings.store_panel_token(deps.db.conn, deps.vault, token)
        notice = "Токен входа обновлён"
    log_event(deps.db.conn, "info", "panel_token_changed", mode=action)
    response = _view(request, deps, notice=notice)
    ttl = runtime_settings.session_ttl_seconds(deps.db.conn)
    response.set_cookie(
        security.COOKIE_SESSION, security.issue_session(token, ttl=ttl),
        max_age=ttl, **cookie_flags(request),
    )
    return response


@router.post("/sync-schedule", response_class=HTMLResponse)
async def save_sync_schedule(
    request: Request, deps: AppDeps = Depends(get_deps)
) -> Response:
    """Сохранить интервал, разброс и тихие часы синхронизации."""
    form = await read_form(request)
    if not is_admin(request):
        return _view(request, deps, status=403,
                     error="Расписание доступно только администратору устройства")
    try:
        minutes = int(form.get("minutes", ""))
        jitter = int(form.get("jitter", ""))
        quiet_from = int(form.get("quiet_from", "23"))
        quiet_to = int(form.get("quiet_to", "7"))
        tz_minutes = int(form.get("tz_minutes", "0"))
        if not 1 <= minutes <= 1440:
            raise ValueError("интервал: от 1 до 1440 минут")
        if not 0 <= jitter <= 50:
            raise ValueError("разброс: от 0 до 50 %")
        if not 0 <= quiet_from <= 23 or not 0 <= quiet_to <= 23:
            raise ValueError("тихие часы: от 0 до 23")
        if tz_minutes not in runtime_settings.QUIET_ZONES:
            raise ValueError("неизвестный часовой пояс")
    except ValueError as exc:
        return _view(request, deps, status=400, error=str(exc))

    runtime_settings.set_int(deps.db.conn, runtime_settings.SYNC_MINUTES_KEY,
                             minutes, 1, 1440)
    runtime_settings.set_int(deps.db.conn, runtime_settings.SYNC_JITTER_KEY,
                             jitter, 0, 50)
    runtime_settings.set_flag(deps.db.conn, runtime_settings.QUIET_ON_KEY,
                              form.get("quiet") == "1")
    runtime_settings.set_int(deps.db.conn, runtime_settings.QUIET_FROM_KEY,
                             quiet_from, 0, 23)
    runtime_settings.set_int(deps.db.conn, runtime_settings.QUIET_TO_KEY,
                             quiet_to, 0, 23)
    runtime_settings.set_int(deps.db.conn, runtime_settings.QUIET_TZ_KEY,
                             tz_minutes, -720, 840)
    if deps.sync is not None:
        deps.sync.schedule_changed()
    log_event(
        deps.db.conn, "info", "sync_schedule_saved",
        minutes=minutes, jitter=jitter, quiet_from=quiet_from,
        quiet_to=quiet_to, tz_minutes=tz_minutes,
    )
    return _view(request, deps, notice="Расписание синхронизации сохранено")


@router.post("/guests")
async def set_guests(request: Request, deps: AppDeps = Depends(get_deps)) -> Response:
    """Сохранить права гостей и разослать их всем открытым вкладкам через SSE."""
    if deps.settings.local_only:
        return JSONResponse({"ok": False, "error": "Недоступно в локальном приложении"}, status_code=404)
    _, caps = await read_form_lists(request, "cap")
    if not is_admin(request):
        return JSONResponse({"ok": False, "error": "Доступно только администратору устройства"}, status_code=403)
    grants = policy.save(deps.db.conn, {cap: cap in caps for cap in policy.CAPS})
    if deps.access is not None:
        deps.access.touch_policy()
    log_event(deps.db.conn, "info", "guest_policy_changed",
              caps=[cap for cap in policy.CAPS if grants[cap]])
    return JSONResponse({
        "ok": True, "policy": grants, "readonly": policy.readonly(grants),
        "summary": policy.describe(grants),
    })


@router.post("/access/expiry")
async def set_access_expiry(request: Request, deps: AppDeps = Depends(get_deps)) -> Response:
    """Автозакрытие внешнего доступа через N минут (0 — выключить таймер)."""
    if deps.settings.local_only:
        return JSONResponse({"ok": False, "error": "Недоступно в локальном приложении"}, status_code=404)
    form = await read_form(request)
    gate = deps.access
    if gate is None or not _local_admin(request):
        return JSONResponse({"ok": False, "error": "Доступно только администратору устройства"}, status_code=403)
    try:
        minutes = int(form.get("minutes", "0"))
    except ValueError:
        return JSONResponse({"ok": False, "error": "Неверное число минут"}, status_code=400)
    if minutes not in (0, 15, 30, 60, 120, 240):
        return JSONResponse({"ok": False, "error": "Выберите 15, 30, 60, 120 или 240 минут"}, status_code=400)
    gate.set_expiry(minutes or None)
    log_event(deps.db.conn, "info", "access_expiry_set", minutes=minutes)
    return JSONResponse({"ok": True, "expires_in": gate.remaining()})


@router.get("/access.json")
async def access_state(request: Request, deps: AppDeps = Depends(get_deps)) -> Response:
    """Текущее состояние для панели настроек (только админ)."""
    if deps.settings.local_only:
        return JSONResponse({"ok": False, "error": "Недоступно в локальном приложении"}, status_code=404)
    gate = deps.access
    if gate is None or not _local_admin(request):
        return JSONResponse({"ok": False}, status_code=403)
    return JSONResponse({"ok": True, "open": gate.is_open, "clients": gate.external_clients,
                         "expires_in": gate.remaining(), "can_open": gate.can_open})


# --- справочник IP и доменов ------------------------------------------


@router.post("/net-lookup", response_class=HTMLResponse)
async def save_net_lookup(request: Request, deps: AppDeps = Depends(get_deps)) -> Response:
    """Включить или выключить запросы к внешнему справочнику IP (по умолчанию выкл.)."""
    form = await read_form(request)
    if not is_admin(request):
        return _view(request, deps, status=403,
                     error="Справочник IP доступен только администратору устройства")
    enabled = form.get("net_lookup_enabled") == "1"
    runtime_settings.set_net_lookup(deps.db.conn, enabled)
    log_event(
        deps.db.conn, "info",
        "net_lookup_enabled" if enabled else "net_lookup_disabled",
    )
    return _view(
        request, deps,
        notice="Справочник IP включён: запросы идут на ipwho.is и ip-api.com"
        if enabled else "Справочник IP выключен",
    )


@router.get("/net-lookup.json")
async def net_lookup_query(
    request: Request, host: str = "", deps: AppDeps = Depends(get_deps)
) -> JSONResponse:
    """Определить страну, город и провайдера по IP или домену."""
    if not is_admin(request):
        return JSONResponse(
            {"ok": False, "error": "Доступно только администратору устройства"}, status_code=403
        )
    if not runtime_settings.net_lookup_enabled(deps.db.conn):
        return JSONResponse(
            {"ok": False, "error": "Справочник IP выключен — включите переключатель выше"}, status_code=409
        )
    try:
        result = await asyncio.to_thread(net_lookup_repo.lookup, host)
    except ValueError as exc:
        return JSONResponse({"ok": False, "error": str(exc)}, status_code=400)
    return JSONResponse(result, status_code=200 if result.get("ok") else 502)


# --- резервные копии базы ---------------------------------------------


@router.post("/backups/create", response_class=HTMLResponse)
async def create_backup_now(request: Request, deps: AppDeps = Depends(get_deps)) -> Response:
    """Сделать резервную копию базы прямо сейчас."""
    await read_form(request)
    if not is_admin(request):
        return _view(request, deps, status=403,
                     error="Резервные копии доступны только администратору устройства")
    policy = runtime_settings.storage_policy(
        deps.db.conn,
        default_hours=deps.settings.backup_hours,
        default_keep=deps.settings.backup_keep,
    )
    try:
        path = backup_repo.create_backup(
            deps.db, deps.settings.backups_dir, keep=policy.backup_keep
        )
    except (OSError, sqlite3.Error) as exc:
        return _view(request, deps, status=500,
                     error=f"Не удалось создать резервную копию: {exc}")
    log_event(deps.db.conn, "info", "backup_created", name=path.name, size=path.stat().st_size)
    return _view(request, deps, notice=f"Резервная копия создана: {path.name}")


@router.post("/backups/delete", response_class=HTMLResponse)
async def delete_backup_now(request: Request, deps: AppDeps = Depends(get_deps)) -> Response:
    """Удалить резервную копию по имени из белого списка."""
    form = await read_form(request)
    if not is_admin(request):
        return _view(request, deps, status=403,
                     error="Резервные копии доступны только администратору устройства")
    name = form.get("name", "")
    if not backup_repo.delete_backup(deps.settings.backups_dir, name):
        return _view(request, deps, status=404, error="Резервная копия не найдена")
    log_event(deps.db.conn, "info", "backup_deleted", name=name)
    return _view(request, deps, notice=f"Резервная копия удалена: {name}")


@router.get("/backups/{name}")
async def download_backup(
    name: str, request: Request, deps: AppDeps = Depends(get_deps)
) -> Response:
    """Скачать резервную копию базы."""
    if not is_admin(request):
        return JSONResponse({"ok": False, "error": "Доступно только администратору"}, status_code=403)
    path = backup_repo.backup_path(deps.settings.backups_dir, name)
    if path is None:
        raise HTTPException(status_code=404, detail="Резервная копия не найдена")
    return FileResponse(path, media_type="application/octet-stream", filename=path.name)


@router.post("/storage", response_class=HTMLResponse)
async def save_storage(
    request: Request, deps: AppDeps = Depends(get_deps)
) -> Response:
    """Сохранить сроки хранения, лимит сессий и сразу почистить журнал."""
    form = await read_form(request)
    if not is_admin(request):
        return _view(request, deps, status=403,
                     error="Хранение и сессии доступны только администратору устройства")
    try:
        backup_hours = int(form.get("backup_hours", "12"))
        backup_keep = int(form.get("backup_keep", "7"))
        log_days = int(form.get("log_days", "7"))
        log_rows = int(form.get("log_rows", "20000"))
        session_hours = int(form.get("session_ttl_hours", "12"))
        if not 1 <= backup_hours <= 168:
            raise runtime_settings.SettingError("резервные копии: от 1 до 168 часов")
        if not 1 <= backup_keep <= 60:
            raise runtime_settings.SettingError("хранить копий: от 1 до 60")
        if not 0 <= log_days <= 365:
            raise runtime_settings.SettingError("журнал: от 0 до 365 дней")
        if not 1000 <= log_rows <= 200000:
            raise runtime_settings.SettingError("строк журнала: от 1000 до 200000")
        if not 1 <= session_hours <= 720:
            raise runtime_settings.SettingError("сессия панели: от 1 до 720 часов")
    except (ValueError, runtime_settings.SettingError) as exc:
        return _view(request, deps, status=400, error=str(exc))

    runtime_settings.set_int(deps.db.conn, runtime_settings.BACKUP_HOURS_KEY,
                             backup_hours, 1, 168)
    runtime_settings.set_int(deps.db.conn, runtime_settings.BACKUP_KEEP_KEY,
                             backup_keep, 1, 60)
    runtime_settings.set_int(deps.db.conn, runtime_settings.LOG_DAYS_KEY,
                             log_days, 0, 365)
    runtime_settings.set_int(deps.db.conn, runtime_settings.LOG_ROWS_KEY,
                             log_rows, 1000, 200000)
    runtime_settings.set_session_ttl(deps.db.conn, session_hours)
    if form.get("cut_sessions") == "1":
        runtime_settings.cut_sessions(deps.db.conn)
    policy = runtime_settings.storage_policy(
        deps.db.conn,
        default_hours=deps.settings.backup_hours,
        default_keep=deps.settings.backup_keep,
    )
    removed = runtime_settings.prune_logs(deps.db.conn, policy)
    log_event(
        deps.db.conn, "info", "storage_settings_saved",
        backup_hours=policy.backup_hours, backup_keep=policy.backup_keep,
        log_days=policy.log_days, log_rows=policy.log_rows,
        session_ttl_hours=session_hours, logs_removed=removed,
        sessions_cut=form.get("cut_sessions") == "1",
    )
    notice = "Настройки хранения сохранены"
    if removed:
        notice += f". Удалено старых записей: {removed}"
    return _view(request, deps, notice=notice)


@router.post("/network/check", response_class=HTMLResponse)
async def check_network(
    request: Request, deps: AppDeps = Depends(get_deps)
) -> Response:
    """Проверить текущий режим: DNS, TCP и MTProto-хендшейк."""
    await read_form(request)
    if deps.network is None:
        return _view(request, deps, status=409,
                     error="Проверка недоступна")
    result = await deps.network.check()
    return _view(request, deps, check=result,
                 notice="Проверка завершена")


@router.get("/network", response_class=HTMLResponse)
async def network_page(
    request: Request, deps: AppDeps = Depends(get_deps)
) -> HTMLResponse:
    """Ссылка на раздел сети для меню и внешних переходов."""
    return _view(request, deps)


def network_modes() -> list[dict[str, Any]]:
    """Подписи режимов для шаблона (используются в settings.html)."""
    return [
        {"value": "direct", "title": "Прямой (без обхода)"},
        {"value": "tun0", "title": "Через tun0 (VPN)"},
        {"value": "mtproxy", "title": "Локальный MTProto прокси"},
        {"value": "socks5", "title": "SOCKS5 (дополнительно)"},
    ]


# уведомления в Telegram


@router.post("/alerts", response_class=HTMLResponse)
async def save_alerts(request: Request, deps: AppDeps = Depends(get_deps)) -> Response:
    """Сохранить токен бота и переключатель уведомлений."""
    if deps.settings.local_only:
        return JSONResponse({"ok": False, "error": "Недоступно в локальном приложении"}, status_code=404)
    form = await read_form(request)
    if not is_admin(request) or deps.alerts is None:
        return _view(request, deps, status=403,
                     error="Уведомления доступны только администратору устройства")
    try:
        deps.alerts.apply(form.get("token", ""), form.get("enabled") == "1")
    except HolderError as exc:
        return _view(request, deps, status=400, error=describe_error(exc))
    log_event(
        deps.db.conn, "info", "alerts_saved",
        enabled=form.get("enabled") == "1",
        token_changed=bool(form.get("token", "").strip()),
    )
    return _view(request, deps, notice="Настройки уведомлений сохранены")


@router.post("/alerts/channels", response_class=HTMLResponse)
async def save_alert_channels(
    request: Request, deps: AppDeps = Depends(get_deps)
) -> Response:
    """Сохранить webhook/ntfy/Gotify и ежедневный дайджест."""
    if deps.settings.local_only:
        return JSONResponse({"ok": False, "error": "Недоступно в локальном приложении"}, status_code=404)
    form = await read_form(request)
    if not is_admin(request) or deps.alerts is None:
        return _view(request, deps, status=403,
                     error="Уведомления доступны только администратору устройства")
    try:
        hour = int(form.get("digest_hour", "9"))
        deps.alerts.apply_channels(
            webhook=form.get("webhook", ""),
            ntfy=form.get("ntfy", ""),
            gotify=form.get("gotify", ""),
            digest=form.get("digest") == "1",
            digest_hour=hour,
            clear={
                name for name in ("webhook", "ntfy", "gotify")
                if form.get(f"clear_{name}") == "1"
            },
        )
    except (HolderError, ValueError) as exc:
        return _view(request, deps, status=400, error=str(exc))
    status = deps.alerts.status()
    log_event(
        deps.db.conn, "info", "alerts_channels_saved",
        webhook=status["channels"]["webhook"], ntfy=status["channels"]["ntfy"],
        gotify=status["channels"]["gotify"], digest=status["digest"],
        digest_hour=status["digest_hour"],
    )
    return _view(request, deps, notice="Внешние каналы сохранены")


@router.post("/alerts/bind", response_class=HTMLResponse)
async def bind_alerts(request: Request, deps: AppDeps = Depends(get_deps)) -> Response:
    """Выдать код для привязки профиля администратора к боту."""
    if deps.settings.local_only:
        return JSONResponse({"ok": False, "error": "Недоступно в локальном приложении"}, status_code=404)
    await read_form(request)
    if not is_admin(request) or deps.alerts is None:
        return _view(request, deps, status=403,
                     error="Уведомления доступны только администратору устройства")
    try:
        code = deps.alerts.start_binding()
    except HolderError as exc:
        return _view(request, deps, status=409, error=describe_error(exc))
    return _view(
        request, deps,
        notice=f"Код привязки: {code}. Отправьте боту /start {code} в течение 10 минут.",
    )


@router.post("/alerts/unbind", response_class=HTMLResponse)
async def unbind_alerts(request: Request, deps: AppDeps = Depends(get_deps)) -> Response:
    """Отвязать профиль администратора от бота."""
    if deps.settings.local_only:
        return JSONResponse({"ok": False, "error": "Недоступно в локальном приложении"}, status_code=404)
    await read_form(request)
    if not is_admin(request) or deps.alerts is None:
        return _view(request, deps, status=403,
                     error="Уведомления доступны только администратору устройства")
    deps.alerts.unbind()
    log_event(deps.db.conn, "info", "alerts_unbound")
    return _view(request, deps, notice="Профиль администратора отвязан")


@router.post("/alerts/test", response_class=HTMLResponse)
async def test_alerts(request: Request, deps: AppDeps = Depends(get_deps)) -> Response:
    """Отправить проверочное сообщение через подключённого бота."""
    if deps.settings.local_only:
        return JSONResponse({"ok": False, "error": "Недоступно в локальном приложении"}, status_code=404)
    await read_form(request)
    if not is_admin(request) or deps.alerts is None:
        return _view(request, deps, status=403,
                     error="Уведомления доступны только администратору устройства")
    try:
        await deps.alerts.send_test()
    except HolderError as exc:
        return _view(request, deps, status=409, error=describe_error(exc))
    log_event(deps.db.conn, "info", "alerts_test_sent")
    return _view(request, deps, notice="Проверочное сообщение отправлено")


@router.get("/alerts.json")
async def alerts_state(request: Request, deps: AppDeps = Depends(get_deps)) -> Response:
    """Состояние бота для автоматического обновления блока настроек."""
    if deps.settings.local_only:
        return JSONResponse({"ok": False, "error": "Недоступно в локальном приложении"}, status_code=404)
    if not is_admin(request) or deps.alerts is None:
        return JSONResponse({"ok": False}, status_code=403)
    return JSONResponse({"ok": True, **deps.alerts.status()})


# перенос и резервные копии


def _avatar_dir(deps: AppDeps):
    """Каталог аватаров: из сервиса или рядом с базой."""
    return deps.avatar_store.root if deps.avatar_store else deps.db.path.parent / "avatars"


def _busy(deps: AppDeps) -> bool:
    """Идёт ли синхронизация, TData-импорт или есть активные задачи."""
    if deps.sync is not None and deps.sync.busy:
        return True
    if deps.tdata is not None and deps.tdata.busy:
        return True
    row = deps.db.conn.execute(
        "SELECT COUNT(*) FROM jobs WHERE status IN ('queued','running')"
    ).fetchone()
    return bool(row[0])


@router.get("/export", response_class=HTMLResponse)
@router.get("/import", response_class=HTMLResponse)
async def transfer_redirect() -> RedirectResponse:
    """Перезагрузка страницы после POST: вернуться к настройкам."""
    return RedirectResponse("/settings", status_code=303)


@router.post("/export", response_class=HTMLResponse)
async def export_panel(request: Request, deps: AppDeps = Depends(get_deps)) -> Response:
    """Собрать архив `.holder` и показать итог в окне."""
    await read_form(request)
    try:
        done = await asyncio.to_thread(
            portability.export_panel, deps.db, deps.vault, _avatar_dir(deps)
        )
    except ArchiveError as exc:
        return _view(request, deps, status=500, transfer={"ok": False, "title": "Экспорт не выполнен", "error": str(exc)})
    lines = [f"Файл: {done.path.name}", f"Размер: {done.size // 1024} КБ",
             f"Аккаунтов: {done.accounts}", f"Папок: {done.folders}", f"Аватаров: {done.avatars}"]
    return _view(request, deps, transfer={"ok": True, "title": "Экспорт готов",
                                          "lines": lines, "download": done.path.name})


@router.get("/exports/{name}")
async def download_export(name: str, deps: AppDeps = Depends(get_deps)) -> Response:
    """Скачать готовый `.holder` из папки экспорта по белому списку имён."""
    allowed = {item["name"] for item in portability.list_exports(deps.db)}
    if name not in allowed:
        raise HTTPException(status_code=404, detail="Архив не найден")
    path = portability.panel_export_path(deps.db, name)
    if path is None:
        raise HTTPException(status_code=404, detail="Архив не найден")
    return FileResponse(path, media_type="application/octet-stream", filename=name,
                        headers={"Cache-Control": "no-store", **portability.saved_path_header(path)})


PENDING_TTL = 3600
PENDING_RE = re.compile(r"^pending-[0-9a-f]{32}\.holder$")


def _pending_path(deps: AppDeps, token: str):
    """Путь к ждущему подтверждения архиву; только имя нашего вида, без выхода из каталога."""
    name = f"pending-{token}.holder"
    if not PENDING_RE.match(name):
        return None
    return portability.imports_dir(deps.db) / name


def _cleanup_pending(deps: AppDeps) -> None:
    """Удалить забытые архивы, не подтверждённые больше часа."""
    folder = portability.imports_dir(deps.db)
    if not folder.is_dir():
        return
    for path in folder.glob("pending-*.holder"):
        if time.time() - path.stat().st_mtime > PENDING_TTL:
            path.unlink(missing_ok=True)


def _result_lines(done) -> list[str]:
    lines = [f"Добавлено аккаунтов: {done.added_accounts}", f"Пропущено: {done.skipped_accounts}"]
    if done.overwritten:
        lines.append(f"Перезаписано: {done.overwritten}")
    if done.copied:
        lines.append(f"Добавлено копиями: {done.copied}")
    lines += [f"Новых папок: {done.added_folders}", f"Аватаров перенесено: {done.avatars_copied}"]
    return lines + [f"Внимание: {w}" for w in done.warnings]


async def _apply(request: Request, deps: AppDeps, blob: bytes, policy: str, filename: str) -> Response:
    """Выполнить слияние, остановив запросы и фон на время подмены базы."""
    sync = deps.sync
    was_paused = bool(sync is not None and sync.paused)
    if sync is not None and not was_paused:
        sync.pause()
    try:
        await deps.maintenance.begin()
        if sync is not None and sync.busy:
            deadline = time.monotonic() + 5
            while sync.busy and time.monotonic() < deadline:
                await asyncio.sleep(0.05)
            if sync.busy:
                return _view(request, deps, status=409, transfer={
                    "ok": False, "title": "Импорт не выполнен",
                    "error": "Синхронизация не успела остановиться, повторите"})
        try:
            done = portability.import_panel(deps.db, deps.vault, _avatar_dir(deps), blob, policy)
        except ArchiveError as exc:
            return _view(request, deps, status=400,
                         transfer={"ok": False, "title": "Импорт не выполнен", "error": str(exc)})
        deps.integrity.ok = True
        deps.integrity.hash = integrity_repo.hash_file(deps.db.path)
        return _view(request, deps, transfer={"ok": True, "title": "Импорт завершён",
                                              "lines": _result_lines(done) + [f"Файл: {filename}"]})
    finally:
        deps.maintenance.end()
        if sync is not None and not was_paused:
            sync.resume(reset=True)


@router.post("/import", response_class=HTMLResponse)
async def import_panel(request: Request, deps: AppDeps = Depends(get_deps)) -> Response:
    """Принять архив `.holder`: без конфликтов влить сразу, при конфликтах спросить политику."""
    form = await request.form()
    expected = request.cookies.get(security.COOKIE_CSRF)
    csrf_value = form.get("csrf")
    if not security.csrf_ok(expected, csrf_value if isinstance(csrf_value, str) else None):
        raise HTTPException(status_code=400, detail="CSRF token mismatch")
    upload = form.get("file")
    fail = lambda text, code=400: _view(  # noqa: E731
        request, deps, status=code,
        transfer={"ok": False, "title": "Импорт не выполнен", "error": text})
    if not isinstance(upload, UploadFile) or not upload.filename:
        return fail("Выберите файл .holder")
    if _busy(deps):
        return fail("Дождитесь окончания синхронизации и задач, затем повторите", 409)
    try:
        stored = await store_upload(upload, portability.imports_dir(deps.db), import_limit(deps.settings))
    except SendError as exc:
        return fail(str(exc))
    try:
        blob = stored.path.read_bytes()
    finally:
        remove_upload(stored.path)
    try:
        info = portability.inspect_archive(deps.db, deps.vault, blob)
    except ArchiveError as exc:
        return fail(str(exc))
    if not info.conflicts:
        return await _apply(request, deps, blob, "skip", upload.filename)
    _cleanup_pending(deps)
    token = secrets.token_hex(16)
    path = _pending_path(deps, token)
    if path is None:
        return fail("Не удалось подготовить импорт, повторите")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(blob)
    return _view(request, deps, transfer={
        "ok": True, "kind": "conflicts", "title": "Найдены совпадения", "token": token,
        "filename": upload.filename, "accounts": info.accounts, "conflicts": list(info.conflicts[:5]),
        "more": max(0, len(info.conflicts) - 5), "total": len(info.conflicts),
        "warnings": list(info.warnings),
    })


@router.post("/import/confirm", response_class=HTMLResponse)
async def import_confirm(request: Request, deps: AppDeps = Depends(get_deps)) -> Response:
    """Выполнить слияние ждущего архива с выбранной политикой или отменить его."""
    form = await read_form(request)
    path = _pending_path(deps, form.get("pending", ""))
    if path is None or not path.is_file():
        return _view(request, deps, status=400, transfer={
            "ok": False, "title": "Импорт не выполнен", "error": "Архив не найден или устарел: загрузите его снова"})
    policy = form.get("policy", "")
    try:
        blob = path.read_bytes()
    finally:
        if policy == "cancel" or policy not in portability.POLICIES:
            path.unlink(missing_ok=True)
    if policy == "cancel":
        return _view(request, deps, transfer={"ok": True, "title": "Импорт отменён",
                                              "lines": ["Данные не изменены."]})
    if policy not in portability.POLICIES:
        return _view(request, deps, status=400, transfer={
            "ok": False, "title": "Импорт не выполнен", "error": "Выберите вариант: пропустить, перезаписать или копии"})
    if _busy(deps):
        return _view(request, deps, status=409, transfer={
            "ok": False, "title": "Импорт не выполнен",
            "error": "Дождитесь окончания синхронизации и задач, затем повторите"})
    try:
        return await _apply(request, deps, blob, policy, form.get("filename", "архив"))
    finally:
        path.unlink(missing_ok=True)


@router.post("/limits", response_class=HTMLResponse)
async def save_limits(request: Request, deps: AppDeps = Depends(get_deps)) -> Response:
    """Сохранить лимиты панели. Значения проверяются на сервере."""
    form = await read_form(request)
    if not is_admin(request):
        return _view(request, deps, status=403, error="Лимиты доступны только администратору устройства")
    if form.get("reset_limits") == "1":
        runtime_settings.reset_limits(deps.db.conn)
        log_event(deps.db.conn, "info", "limits_reset")
        return _view(request, deps, notice="Лимиты сброшены к значениям по умолчанию")
    saved: list[str] = []
    try:
        for spec in runtime_settings.LIMIT_SPECS:
            if spec.key in form:
                runtime_settings.set_limit(deps.db.conn, spec.key, form[spec.key])
                saved.append(spec.key)
    except runtime_settings.SettingError as exc:
        return _view(request, deps, status=422, error=str(exc))
    log_event(deps.db.conn, "info", "limits_saved", keys=", ".join(saved))
    return _view(request, deps, notice=f"Сохранено лимитов: {len(saved)}")


@router.post("/maintenance", response_class=HTMLResponse)
async def save_maintenance(request: Request, deps: AppDeps = Depends(get_deps)) -> Response:
    """Сохранить параметры авто-обслуживания."""
    form = await read_form(request)
    if not is_admin(request):
        return _view(request, deps, status=403, error="Обслуживание доступно только администратору устройства")
    try:
        enabled = form.get("maintenance_enabled") == "1"
        hours = int(form.get("maintenance_interval_hours", "24"))
        wal_mb = int(form.get("maintenance_wal_threshold_mb", "64"))
        vacuum_pct = int(form.get("maintenance_vacuum_threshold_pct", "25"))
        runtime_settings.set_flag(deps.db.conn, runtime_settings.MAINTENANCE_ENABLED_KEY, enabled)
        runtime_settings.set_int(deps.db.conn, runtime_settings.MAINTENANCE_HOURS_KEY, hours, 1, 168)
        runtime_settings.set_int(deps.db.conn, runtime_settings.MAINTENANCE_WAL_MB_KEY, wal_mb, 4, 1024)
        runtime_settings.set_int(deps.db.conn, runtime_settings.MAINTENANCE_VACUUM_PCT_KEY, vacuum_pct, 1, 90)
    except (ValueError, runtime_settings.SettingError) as exc:
        return _view(request, deps, status=422, error=str(exc))
    log_event(deps.db.conn, "info", "maintenance_settings_saved",
              enabled=enabled, hours=hours, wal_mb=wal_mb, vacuum_pct=vacuum_pct)
    return _view(request, deps, notice="Обслуживание сохранено")


@router.post("/notifications", response_class=HTMLResponse)
async def save_notifications(request: Request, deps: AppDeps = Depends(get_deps)) -> Response:
    """Переключатели уведомлений об ошибках и endpoint метрик."""
    if deps.settings.local_only:
        return JSONResponse({"ok": False, "error": "Недоступно в локальном приложении"}, status_code=404)
    form = await read_form(request)
    if not is_admin(request):
        return _view(request, deps, status=403, error="Доступно только администратору устройства")
    runtime_settings.set_alert_switches(
        deps.db.conn,
        on_error=form.get("alert_on_error") == "1",
        on_partial=form.get("alert_on_partial") == "1",
        on_delivery=form.get("alert_on_delivery") == "1",
    )
    runtime_settings.set_metrics_endpoint(deps.db.conn, form.get("metrics_enabled") == "1")
    log_event(deps.db.conn, "info", "notification_settings_saved")
    return _view(request, deps, notice="Уведомления сохранены")
