"""Устройства панели: живой список, роли, уведомления и блокировка.

Страница и весь её API доступны только главному администратору. Присутствие
берётся из открытых потоков `/events`, поэтому список обновляется по SSE, а не
опросом страницы.
"""

from __future__ import annotations

import asyncio
import json
import time
from typing import Any, AsyncIterator

from fastapi import APIRouter, Depends, Request
from fastapi.responses import HTMLResponse, JSONResponse, Response, StreamingResponse

from core import devices as device_repo
from core.events import log_event
from web import security
from web.deps import AppDeps, get_deps, is_external, is_owner, read_form
from web.routes.events import frame

router = APIRouter()

POLL_SECONDS = 5.0

PAGE_TITLES = {
    "/": "Обзор",
    "/accounts": "Аккаунты",
    "/folders": "Папки",
    "/send": "Отправка",
    "/settings": "Настройки",
    "/logs": "Журнал",
    "/diagnostics": "Диагностика",
    "/expert": "Эксперт",
    "/devices": "Устройства",
    "/login": "Экран входа",
}

DENIED_PAGE = """<!doctype html><html lang="ru"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">
<meta name="color-scheme" content="dark light"><meta name="robots" content="noindex">
<title>Нет прав · Holder Sfera</title>
<script>(function(){try{var l=localStorage.getItem('holder.lang');if(l!=='en'&&l!=='ru'){var m=document.cookie.match(/(?:^|;\\s*)holder_lang=(en|ru)(?:;|$)/);l=m?m[1]:'ru';}document.documentElement.lang=l;if(l==='en'){document.documentElement.classList.add('i18n-loading');setTimeout(function(){document.documentElement.classList.remove('i18n-loading');},2500);}}catch(e){}})();</script>
<link rel="stylesheet" href="/static/style.css">
<link rel="stylesheet" href="/static/i18n.css">
</head><body class="login-body" data-layout="login">
<main class="login">
  <h1>Holder Sfera</h1>
  <p class="error">Раздел доступен только главному администратору</p>
  <p class="muted">Главный выбирается первым входом после запуска панели. Передать роль можно
  на его странице «Устройства».</p>
  <a class="button" href="/" data-no-spa>Вернуться на главную</a>
</main>
<script src="/static/i18n-en.js" defer></script>
<script src="/static/i18n.js" defer></script>
</body></html>"""


def _denied(request: Request) -> Response | None:
    """Отказ всем, кроме главного администратора."""
    if is_owner(request):
        return None
    if request.url.path.startswith("/api/"):
        return JSONResponse(
            {"ok": False, "error": "Раздел доступен только главному администратору"},
            status_code=403,
        )
    return HTMLResponse(DENIED_PAGE, status_code=403)


def _registry(deps: AppDeps) -> "device_repo.Registry":
    if deps.devices is None:  # pragma: no cover — реестр создаётся всегда
        raise RuntimeError("device registry is not configured")
    return deps.devices


def _meta_line(device: "device_repo.Device") -> str:
    """Короткая строка про железо из того, что отдал браузер."""
    meta = device.meta or {}
    parts: list[str] = []
    if meta.get("screen"):
        parts.append(str(meta["screen"]))
    if meta.get("tz"):
        parts.append(str(meta["tz"]))
    if meta.get("lang"):
        parts.append(str(meta["lang"]))
    cores = meta.get("cores")
    if isinstance(cores, (int, float)) and cores:
        parts.append(f"{int(cores)} ядер")
    mem = meta.get("mem")
    if isinstance(mem, (int, float)) and mem:
        parts.append(f"{int(mem)} ГБ")
    if meta.get("net"):
        parts.append(str(meta["net"]))
    return " · ".join(parts)


def _seen_text(device: "device_repo.Device", online: bool, now: float) -> str:
    """«сейчас», «3 мин назад», «вчера» — без JS на первом рендере."""
    if online:
        return "сейчас"
    delta = max(0, int(now - device.last_seen))
    if device.seen_login and not device.login_count:
        return "на экране входа"
    if delta < 60:
        return "только что"
    if delta < 3600:
        return f"{delta // 60} мин назад"
    if delta < 86400:
        return f"{delta // 3600} ч назад"
    return f"{delta // 86400} дн назад"


def payload(deps: AppDeps, request: Request) -> dict[str, Any]:
    """Снимок всех устройств для страницы и SSE."""
    registry = _registry(deps)
    owner = device_repo.owner_id(registry.conn)
    online = registry.hub.online()
    current = getattr(request.state, "device_id", None)
    now = time.time()
    rows: list[dict[str, Any]] = []
    loopback = not is_external(request)
    for device in device_repo.list_devices(registry.conn):
        if device.blocked:
            role = device_repo.ROLE_BLOCKED
        elif owner and device.id == owner:
            role = device_repo.ROLE_OWNER
        elif device.id == current and loopback and device.role == device_repo.ROLE_GUEST:
            # Машина панели видит себя админом: сервер именно так её и считает.
            role = device_repo.ROLE_ADMIN
        else:
            role = device.role
        is_online = device.id in online
        rows.append({
            "id": device.id,
            "role": role,
            "role_title": device_repo.ROLE_TITLES.get(role, role),
            "title": device_repo.label(device),
            "ip": device.last_ip,
            "first_seen": int(device.first_seen),
            "last_seen": int(device.last_seen),
            "seen_text": _seen_text(device, is_online, now),
            "meta_line": _meta_line(device),
            "page": PAGE_TITLES.get(device.last_path, device.last_path or "—"),
            "blocked": device.blocked,
            "blocked_at": int(device.blocked_at) if device.blocked_at else None,
            "online": is_online,
            "current": device.id == current,
            "path": device.last_path,
            "meta": device.meta,
            "seen_login": device.seen_login,
            "login_count": device.login_count,
            "owner": bool(owner and device.id == owner),
        })
    return {
        "devices": rows,
        "online": sum(1 for row in rows if row["online"]),
        "owner": owner,
    }


@router.get("/devices", response_class=HTMLResponse)
async def devices_page(request: Request, deps: AppDeps = Depends(get_deps)) -> Response:
    """Страница устройств (только главный)."""
    denied = _denied(request)
    if denied is not None:
        return denied
    snapshot = payload(deps, request)
    return deps.renderer.render(
        request, "devices.html", page="devices", snapshot=snapshot,
        devices_online=snapshot["online"],
    )


@router.get("/api/devices")
async def devices_json(request: Request, deps: AppDeps = Depends(get_deps)) -> Response:
    """Текущий снимок устройств."""
    denied = _denied(request)
    if denied is not None:
        return denied
    return JSONResponse({"ok": True, **payload(deps, request)})


@router.get("/api/devices/events")
async def devices_events(
    request: Request, deps: AppDeps = Depends(get_deps),
) -> Response:
    """SSE-поток списка устройств."""
    denied = _denied(request)
    if denied is not None:
        return denied
    return StreamingResponse(
        _stream(request, deps),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"},
    )


async def _stream(
    request: Request, deps: AppDeps, *,
    poll: float = POLL_SECONDS, max_ticks: int | None = None,
) -> AsyncIterator[str]:
    """Снимок при изменении присутствия и раз в `poll` секунд."""
    hub = _registry(deps).hub
    wake = hub.watch()
    try:
        yield "retry: 3000\n\n"
        previous = ""
        ticks = 0
        while max_ticks is None or ticks < max_ticks:
            if await request.is_disconnected():
                return
            ticks += 1
            snapshot = payload(deps, request)
            body = json.dumps(snapshot, sort_keys=True, ensure_ascii=False)
            if body != previous:
                previous = body
                yield frame("devices.changed", snapshot)
            try:
                await asyncio.wait_for(wake.wait(), timeout=poll)
            except asyncio.TimeoutError:
                pass
            wake.clear()
    finally:
        hub.unwatch(wake)


@router.post("/api/devices/{device_id}/role")
async def set_role(
    request: Request, device_id: str, deps: AppDeps = Depends(get_deps),
) -> Response:
    """Назначить гостя или админа; админ требует подтверждения."""
    denied = _denied(request)
    if denied is not None:
        return denied
    form = await read_form(request)
    registry = _registry(deps)
    target = device_repo.get(registry.conn, device_id)
    if target is None:
        return JSONResponse({"ok": False, "error": "Устройство не найдено"}, status_code=404)
    if device_repo.owner_id(registry.conn) == device_id:
        return JSONResponse(
            {"ok": False, "error": "Главного нельзя понизить — сначала передайте роль"},
            status_code=400,
        )
    role = form.get("role", "")
    if role not in (device_repo.ROLE_GUEST, device_repo.ROLE_ADMIN):
        return JSONResponse({"ok": False, "error": "Неизвестная роль"}, status_code=400)
    if role == device_repo.ROLE_ADMIN and form.get("confirm") != "1":
        return JSONResponse(
            {"ok": False, "error": "Назначение админа требует подтверждения"},
            status_code=400,
        )
    device_repo.set_role(registry.conn, device_id, role)
    registry.hub.send(device_id, "device.role_changed", {"role": role, "title": device_repo.label(target)})
    registry.hub.broadcast()
    log_event(registry.conn, "info", "panel_device_role", device=device_id, role=role)
    return JSONResponse({"ok": True, **payload(deps, request)})


@router.post("/api/devices/{device_id}/block")
async def set_block(
    request: Request, device_id: str, deps: AppDeps = Depends(get_deps),
) -> Response:
    """Заблокировать или разблокировать устройство."""
    denied = _denied(request)
    if denied is not None:
        return denied
    form = await read_form(request)
    registry = _registry(deps)
    if device_repo.get(registry.conn, device_id) is None:
        return JSONResponse({"ok": False, "error": "Устройство не найдено"}, status_code=404)
    blocked = form.get("blocked") == "1"
    if blocked and device_id == getattr(request.state, "device_id", None):
        return JSONResponse(
            {"ok": False, "error": "Нельзя заблокировать устройство, с которого идёт управление"},
            status_code=400,
        )
    if blocked and device_repo.owner_id(registry.conn) == device_id:
        return JSONResponse(
            {"ok": False, "error": "Главного нельзя заблокировать — сначала передайте роль"},
            status_code=400,
        )
    device_repo.set_blocked(registry.conn, device_id, blocked)
    if blocked:
        registry.hub.send(device_id, "device.blocked", {"reason": "device_blocked"})
    registry.hub.broadcast()
    log_event(
        registry.conn, "warn" if blocked else "info",
        "panel_device_blocked" if blocked else "panel_device_unblocked",
        device=device_id,
    )
    return JSONResponse({"ok": True, **payload(deps, request)})


@router.post("/api/devices/{device_id}/notice")
async def send_notice(
    request: Request, device_id: str, deps: AppDeps = Depends(get_deps),
) -> Response:
    """Отправить уведомление на устройство: живому — сразу, закрытому — в очередь."""
    denied = _denied(request)
    if denied is not None:
        return denied
    form = await read_form(request)
    registry = _registry(deps)
    if device_repo.get(registry.conn, device_id) is None:
        return JSONResponse({"ok": False, "error": "Устройство не найдено"}, status_code=404)
    text = " ".join((form.get("text") or "").split())
    if not text:
        return JSONResponse({"ok": False, "error": "Пустое уведомление"}, status_code=400)
    if len(text) > device_repo.NOTICE_MAX:
        return JSONResponse(
            {"ok": False, "error": f"Не длиннее {device_repo.NOTICE_MAX} символов"},
            status_code=400,
        )
    notice_id = device_repo.queue_notice(registry.conn, device_id, text)
    live = registry.hub.send(
        device_id, "device.notice",
        {"id": notice_id, "text": text[: device_repo.NOTICE_MAX], "timeout": 3000},
    )
    if live:
        device_repo.mark_delivered(registry.conn, notice_id)
    log_event(registry.conn, "info", "panel_device_notice", device=device_id, live=bool(live))
    return JSONResponse({"ok": True, "live": bool(live), "id": notice_id})


@router.post("/api/devices/{device_id}/remove")
async def remove_device(
    request: Request, device_id: str, deps: AppDeps = Depends(get_deps),
) -> Response:
    """Удалить запись устройства из списка (уборка старых строк)."""
    denied = _denied(request)
    if denied is not None:
        return denied
    registry = _registry(deps)
    if device_repo.get(registry.conn, device_id) is None:
        return JSONResponse({"ok": False, "error": "Устройство не найдено"}, status_code=404)
    if device_repo.owner_id(registry.conn) == device_id:
        return JSONResponse(
            {"ok": False, "error": "Главного нельзя удалить — сначала передайте роль"},
            status_code=400,
        )
    if device_id == getattr(request.state, "device_id", None):
        return JSONResponse(
            {"ok": False, "error": "Нельзя удалить устройство, с которого идёт управление"},
            status_code=400,
        )
    device_repo.remove(registry.conn, device_id)
    registry.hub.broadcast()
    log_event(registry.conn, "info", "panel_device_removed", device=device_id)
    return JSONResponse({"ok": True, **payload(deps, request)})


@router.post("/api/devices/{device_id}/owner")
async def transfer_owner(
    request: Request, device_id: str, deps: AppDeps = Depends(get_deps),
) -> Response:
    """Передать роль главного другому устройству."""
    denied = _denied(request)
    if denied is not None:
        return denied
    form = await read_form(request)
    registry = _registry(deps)
    if device_repo.get(registry.conn, device_id) is None:
        return JSONResponse({"ok": False, "error": "Устройство не найдено"}, status_code=404)
    if form.get("confirm") != "1":
        return JSONResponse(
            {"ok": False, "error": "Передача главного требует подтверждения"},
            status_code=400,
        )
    previous = device_repo.owner_id(registry.conn)
    registry.transfer(device_id)
    if previous and previous != device_id:
        role = registry.get_role(previous)
        if previous == getattr(request.state, "device_id", None) and not is_external(request):
            role = device_repo.ROLE_ADMIN
        registry.hub.send(previous, "device.role_changed", {"role": role})
    registry.hub.send(device_id, "device.role_changed", {"role": device_repo.ROLE_OWNER})
    log_event(registry.conn, "info", "panel_device_owner", device=device_id)
    return JSONResponse({"ok": True, **payload(deps, request)})


@router.post("/api/devices/hello")
async def hello(request: Request, deps: AppDeps = Depends(get_deps)) -> Response:
    """Мета браузера от самого устройства: экран, часовой пояс, язык, железо."""
    cookie = request.cookies.get(security.COOKIE_CSRF)
    if not security.csrf_ok(cookie, request.headers.get("x-csrf-token")):
        return JSONResponse({"ok": False, "error": "csrf"}, status_code=403)
    registry = _registry(deps)
    device_id = getattr(request.state, "device_id", None)
    if not device_id:
        return JSONResponse({"ok": False, "error": "unknown device"}, status_code=400)
    try:
        body = await request.json()
    except ValueError:
        body = {}
    if not isinstance(body, dict):
        body = {}
    meta = body.get("meta")
    if isinstance(meta, dict):
        device_repo.set_meta(registry.conn, device_id, meta)
    path = body.get("path")
    if isinstance(path, str) and path.startswith("/"):
        registry.record(device_id, path=path, force=True)
    registry.hub.broadcast()
    return JSONResponse({"ok": True})
