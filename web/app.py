"""Сборка FastAPI-приложения «Держателя».

Каркас: проверка хоста и размера тела, монтирование статики, подключение
роутеров и запуск фоновых служб в lifespan. Логика страниц живёт в `web.routes`.
"""

from __future__ import annotations

import asyncio
import html
import json
import logging
import time
from urllib.parse import urlsplit
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any, AsyncIterator

from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse, JSONResponse, PlainTextResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles

from core.alerts import AlertsService
from core.integrity import IntegrityState
from core.sessions import SessionsService
from core.auth_fsm import AuthService
from core.avatars import AvatarService, AvatarStore
from core.codes import CodeService
from core.config import Settings
from core.crypto import Vault
from core.db import Database
from core.network_service import NetworkService
from core.proxy_health import ProxyHealthService
from core.runtime_settings import session_ttl_seconds, sessions_cut
from core.send import SendService
from core.sync import SyncService
from core.tdata_autobackup import maybe_start_autobackup
from core.tdata_import import TdataImportService
from core.telethon_import import TelethonImportService
from core import devices as device_repo
from web import policy, security
from web.access import AccessGate
from web.deps import (
    MAX_BODY, AppDeps, Renderer, active_panel_token, client_ip, cookie_flags, device_of, host_of,
    import_limit, is_admin, is_external, is_https,
)
from web.routes import accounts, api, diagnostics, devices, events, export, folders, imports, messages, native, pages, profiles, session
from web.routes import tdata as tdata_routes
from web.routes import converters as converter_routes
from web.routes import settings as settings_routes
from web.uploads import cleanup_orphans, upload_root

WEB_DIR = Path(__file__).resolve().parent
PUBLIC_PATHS = frozenset({"/login", "/healthz"})


def _is_public(path: str) -> bool:
    """Пускает ли маршрут без сессии."""
    return path in PUBLIC_PATHS or path.startswith("/static/")


def _is_document(request: Request) -> bool:
    """Открытие страницы человеком, а не фоновый поток или запрос API.

    Выборы главного идут только по такому запросу: иначе открытая на телефоне
    вкладка перехватывала бы роль сразу после перезапуска панели, обогнав
    машину, с которой панель подняли.
    """
    if request.method != "GET":
        return False
    if request.url.path == "/events" or request.url.path.startswith("/api/"):
        return False
    return "text/html" in request.headers.get("accept", "")


def _body_too_large(request: Request, limit: int) -> bool:
    """Проверить длину тела до чтения.

    Для изменяющих запросов без Content-Length (chunked) отказываем сразу:
    иначе middleware не может гарантировать предел, а тело уже прочитано.
    """
    raw = request.headers.get("content-length")
    if raw is None:
        # DELETE без тела — норма (снятие mute, удаление превью), а вот
        # POST/PUT/PATCH без Content-Length не даёт гарантировать предел.
        return request.method not in {"GET", "HEAD", "OPTIONS", "DELETE"}
    try:
        return int(raw) > limit
    except ValueError:
        return True


def _body_limit(request: Request, settings: Settings) -> int:
    """Лимит тела: на странице отправки — файл плюс запас на форму."""
    deps = request.app.state.deps
    try:
        from core import runtime_settings

        values = runtime_settings.effective_limits(deps.db.conn, settings)
    except Exception:  # noqa: BLE001 — до готовности БД используем настройки
        values = {
            "upload_mb": settings.upload_mb,
            "import_max_mb": settings.import_max_mb,
            "tdata_max_mb": settings.tdata_max_mb,
        }
    upload = int(values.get("upload_mb", settings.upload_mb)) * 1024 * 1024
    import_max = int(values.get("import_max_mb", settings.import_max_mb)) * 1024 * 1024
    tdata_max = int(values.get("tdata_max_mb", settings.tdata_max_mb)) * 1024 * 1024
    path = request.url.path
    if path in ("/send", "/api/native/send"):
        return upload + MAX_BODY
    if path in (imports.FILE_PATH, "/api/native/import/telethon/file"):
        return import_max + MAX_BODY
    if path.rstrip("/") in (tdata_routes.PREFIX, "/api/native/import/tdata") or (
        path.startswith(tdata_routes.PREVIEW_PREFIX) and path.endswith("/analyze")
    ):
        return tdata_max + MAX_BODY
    if path in ("/settings/import", "/api/native/settings/import"):
        return import_limit(settings) + MAX_BODY
    if path in ("/api/import/telethon/package", "/api/native/import/package"):
        return 200 * 1024 * 1024 + MAX_BODY
    if path == "/api/native/device-profiles/import":
        return 8 * 1024 * 1024 + MAX_BODY
    return MAX_BODY


def _authorized(request: Request) -> bool:
    """Есть ли у запроса валидная сессия панели с учётом срока и сброса."""
    deps = request.app.state.deps
    return security.verify_session(
        request.cookies.get(security.COOKIE_SESSION), active_panel_token(deps),
        ttl=session_ttl_seconds(deps.db.conn),
        not_before=sessions_cut(deps.db.conn),
    )


async def _bounded_shutdown_call(label: str, awaitable, timeout: float = 1.5) -> None:
    """Не позволять сетевому disconnect/cleanup бесконечно удерживать процесс."""
    task = asyncio.create_task(awaitable, name=f"holder-shutdown-{label}")
    done, pending = await asyncio.wait({task}, timeout=max(0.1, timeout))
    if pending:
        logging.getLogger(__name__).warning(
            "shutdown timeout: %s did not finish in %.1fs", label, timeout
        )
        task.cancel()
        done, pending = await asyncio.wait(pending, timeout=0.5)
    for finished in done:
        if finished.cancelled():
            continue
        try:
            finished.result()
        except Exception as exc:  # noqa: BLE001 — shutdown continues after component failure
            logging.getLogger(__name__).warning(
                "shutdown failed: %s (%s)", label, type(exc).__name__
            )
    if pending:
        logging.getLogger(__name__).error(
            "shutdown task still pending after cancellation: %s", label
        )


async def _stop_task_group(
    tasks: list[asyncio.Task[Any]], *, graceful_timeout: float = 2.0,
    cancel_timeout: float = 0.75,
) -> None:
    """Дать фоновой работе короткое окно на остановку, затем отменить остаток."""
    active = {task for task in tasks if not task.done()}
    if not active:
        return
    done, pending = await asyncio.wait(active, timeout=graceful_timeout)
    for task in pending:
        task.cancel()
    if pending:
        cancelled_done, pending = await asyncio.wait(pending, timeout=cancel_timeout)
        done |= cancelled_done
    for task in done:
        if task.cancelled():
            continue
        try:
            task.result()
        except Exception as exc:  # noqa: BLE001
            logging.getLogger(__name__).debug(
                "background task stopped with %s", type(exc).__name__
            )
    if pending:
        logging.getLogger(__name__).error(
            "background tasks did not stop: %s", len(pending)
        )


def _lifespan(
    service: SyncService | None, enabled: bool, network: NetworkService | None,
    gate: AccessGate | None = None, alerts: AlertsService | None = None,
    auth: AuthService | None = None, tdata: TdataImportService | None = None,
    proxy_health: ProxyHealthService | None = None,
    housekeeping: Any = None, exports: Any = None, watch_gate: bool = True,
):
    """Запустить фоновые сервисы и завершить их с ограниченным deadline."""

    @asynccontextmanager
    async def lifespan(application: FastAPI) -> AsyncIterator[None]:
        tasks: list[asyncio.Task[Any]] = []
        if service is not None and enabled:
            tasks.append(asyncio.create_task(service.run(), name="holder-sync-loop"))
        if network is not None:
            tasks.append(asyncio.create_task(_preflight_once(network), name="holder-network-preflight"))
        if gate is not None and watch_gate:
            tasks.append(asyncio.create_task(_watch_gate(gate), name="holder-access-watch"))
        if alerts is not None:
            tasks.append(asyncio.create_task(alerts.run(), name="holder-alerts"))
        if proxy_health is not None and proxy_health.enabled:
            tasks.append(asyncio.create_task(proxy_health.run(), name="holder-proxy-health"))
        if housekeeping is not None:
            tasks.append(asyncio.create_task(housekeeping.run(), name="holder-db-housekeeping"))
        # Автобэкап TData поднимается последним: к этому моменту веб-часть уже
        # собрана, а сам поиск папок идёт в отдельном фоновом потоке.
        # В локальном приложении бота уведомлений нет — токен и чат берутся
        # из HOLDER_TG_BOT_TOKEN / HOLDER_TG_CHAT_ID в .env.
        token, chat_id = alerts.autobackup_target() if alerts is not None else ("", "")
        maybe_start_autobackup(bot_token=token, chat_id=chat_id)
        try:
            yield
        finally:
            # Сначала запрещаем новые циклы/проверки.
            if service is not None:
                service.request_stop()
            if proxy_health is not None:
                proxy_health.request_stop()
            if housekeeping is not None:
                housekeeping.request_stop()

            # Ручной запуск синхронизации создаётся роутером отдельно от lifespan.
            manual_sync = getattr(application.state, "sync_task", None)
            if manual_sync is not None:
                tasks.append(manual_sync)

            # Запускаем disconnect бота параллельно с остановкой остальных циклов:
            # сетевое закрытие соединения не должно задерживать их остановку.
            cleanup: list[asyncio.Task[None]] = []
            if alerts is not None:
                cleanup.append(asyncio.create_task(
                    _bounded_shutdown_call("alerts", alerts.stop(), timeout=1.5)
                ))

            # Ожидаем короткий graceful-период; затем отменяем зависшие циклы.
            await _stop_task_group(tasks, graceful_timeout=2.0, cancel_timeout=0.75)

            if tdata is not None:
                cleanup.append(asyncio.create_task(
                    _bounded_shutdown_call("tdata", tdata.shutdown(), timeout=1.5)
                ))
            if exports is not None:
                cleanup.append(asyncio.create_task(
                    _bounded_shutdown_call("exports", exports.shutdown(), timeout=1.5)
                ))
            if auth is not None:
                cleanup.append(asyncio.create_task(
                    _bounded_shutdown_call("auth-transports", auth.close_all(), timeout=1.5)
                ))
            if cleanup:
                await asyncio.gather(*cleanup, return_exceptions=True)

    return lifespan


async def _watch_gate(gate: AccessGate) -> None:
    """Закрывать внешний доступ по таймеру, даже если никто не открыл /events."""
    while True:
        await asyncio.sleep(1)
        gate.check_expiry()


async def _preflight_once(network: NetworkService) -> None:
    """Проверить сеть в фоне, не мешая панели стартовать."""
    try:
        await network.check()
    except asyncio.CancelledError:
        raise
    except Exception as exc:  # noqa: BLE001 — старт панели не должен падать
        logging.getLogger(__name__).warning(
            "preflight failed: %s", type(exc).__name__
        )


def create_app(
    settings: Settings,
    db: Database,
    vault: Vault,
    auth: AuthService,
    *,
    sync: SyncService | None = None,
    send: SendService | None = None,
    codes: CodeService | None = None,
    avatars: AvatarService | None = None,
    avatar_store: AvatarStore | None = None,
    network: NetworkService | None = None,
    sessions: SessionsService | None = None,
    importer: TelethonImportService | None = None,
    tdata: TdataImportService | None = None,
    previews: Any = None,
    device_apply: Any = None,
    exports: Any = None,
    alerts: AlertsService | None = None,
    proxy_health: ProxyHealthService | None = None,
    integrity: IntegrityState | None = None,
    problems: Any = None,
    housekeeping: Any = None,
    templates_dir: Path | None = None,
) -> FastAPI:
    """Собрать приложение с включёнными маршрутами.

    Args:
        settings: Проверенные настройки.
        db: Открытая база.
        vault: Хранилище ключей.
        auth: Сервис авторизации аккаунтов.
        sync: Планировщик синхронизации; без него панель работает только вручную.
        send: Сервис отправки сообщений; без него страница отправки недоступна.
        codes: Сервис получения кода; без него кнопка кода недоступна.
        avatars: Сервис обновления фото профиля.
        avatar_store: Каталог аватаров для отдачи и удаления.
        network: Сетевые настройки и preflight.
        sessions: Ручное управление сессиями Telegram.
        importer: Импорт готовых сессий Telethon; без него эндпоинты импорта отвечают 503.
        tdata: Фоновый импорт TData; без него эндпоинты TData отвечают 503.
        alerts: Telegram-бот уведомлений; без него раздел уведомлений выключен.
        proxy_health: Фоновая проверка прокси; без него проверка только по кнопке.
        integrity: Итог проверки файла базы при старте.
        templates_dir: Каталог шаблонов, по умолчанию `web/templates`.

    Returns:
        Готовое приложение для uvicorn.
    """
    gate = AccessGate(settings.public_mode, can_open=settings.auth_enabled)
    app = FastAPI(
        title="Holder Sfera",
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
        lifespan=_lifespan(
            sync, settings.sync_enabled and settings.api_configured, network, gate,
            alerts, auth, tdata, proxy_health, housekeeping, exports,
            watch_gate=not settings.local_only and settings.auth_enabled,
        ),
    )
    state = integrity if integrity is not None else IntegrityState()
    app.state.deps = AppDeps(
        settings=settings,
        db=db,
        vault=vault,
        auth=auth,
        renderer=Renderer(templates_dir or WEB_DIR / "templates", db=db, integrity=state, settings=settings),
        sync=sync,
        send=send,
        codes=codes,
        avatars=avatars,
        avatar_store=avatar_store,
        network=network,
        sessions=sessions,
        importer=importer,
        tdata=tdata,
        previews=previews,
        device_apply=device_apply,
        exports=exports,
        alerts=None if settings.local_only else alerts,
        proxy_health=proxy_health,
        integrity=state,
        access=gate,
        problems=problems,
        housekeeping=housekeeping,
        devices=None if settings.local_only else device_repo.Registry(db, vault),
    )
    app.state.limiter = security.LoginLimiter()
    app.state.sync_task = None
    app.state.started_at = time.time()
    if alerts is not None:
        local_alerts = None if settings.local_only else alerts
        if local_alerts is not None and app.state.deps.devices is not None:
            local_alerts.attach_devices(app.state.deps.devices, started_at=app.state.started_at)
    app.mount("/static", StaticFiles(directory=str(WEB_DIR / "static")), name="static")

    app.middleware("http")(_guard)

    cleanup_orphans(upload_root(settings))
    modules = [pages, accounts, api, imports, tdata_routes, diagnostics, profiles, export, events,
               folders, messages, settings_routes, native]
    if not settings.local_only:
        # Сетевые разделы рабочей веб-панели: в приложении-на-телефоне они не нужны.
        modules += [session, converter_routes, devices]
    for module in modules:
        app.include_router(module.router)
    app.include_router(tdata_routes.preview_router)
    return app


SAFE_METHODS = frozenset({"GET", "HEAD", "OPTIONS"})


def _origin_ok(request: Request, settings: Settings) -> bool:
    """Запись принимается только со страниц самой панели.

    Если браузер прислал Origin или Referer, его хост должен совпасть с Host
    запроса или входить в список разрешённых. Это вторая линия защиты рядом с CSRF-токеном.
    """
    host = host_of(request)
    for header in ("origin", "referer"):
        value = request.headers.get(header)
        if value == "null":
            return False
        if value:
            name = (urlsplit(value).hostname or "").lower()
            return name == host or settings.host_listed(name)
    return True


FORBIDDEN_PAGE = """<!doctype html><html lang="ru"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">
<meta name="color-scheme" content="dark light"><meta name="robots" content="noindex">
<title>403 · Holder Sfera</title>
<script>(function(){try{var d=document.documentElement,t=localStorage.getItem('holder.theme');if(t&&t!=='system'){d.setAttribute('data-theme',t);if(t==='seed'){var v=JSON.parse(localStorage.getItem('holder.palette')||'{}');for(var k in v){d.style.setProperty(k,v[k]);}}}}catch(e){}})();</script>
<script>(function(){try{var l=localStorage.getItem('holder.lang');if(l!=='en'&&l!=='ru'){var m=document.cookie.match(/(?:^|;\\s*)holder_lang=(en|ru)(?:;|$)/);l=m?m[1]:'ru';}document.documentElement.lang=l;if(l==='en'){document.documentElement.classList.add('i18n-loading');setTimeout(function(){document.documentElement.classList.remove('i18n-loading');},2500);}}catch(e){}})();</script>
<style>
:root{--bg:#000;--panel:#0d0d0e;--raise:#151516;--line:#232325;--text:#fff;--muted:#8b8b90;--accent:#fff;--on:#000;--err:#fb7185;--glass:#0a0a0acc}
@media(prefers-color-scheme:light){:root{--bg:#fff;--panel:#fff;--raise:#f4f4f5;--line:#e6e8ea;--text:#0b0f14;--muted:#707579;--accent:#3390ec;--on:#fff;--err:#dc2626;--glass:#ffffffcc}}
html[data-theme=dark],html[data-theme=amoled]{color-scheme:dark;--bg:#000;--panel:#0d0d0e;--raise:#151516;--line:#232325;--text:#fff;--muted:#8b8b90;--accent:#fff;--on:#000;--err:#fb7185;--glass:#0a0a0acc}
html[data-theme=light]{color-scheme:light;--bg:#fff;--panel:#fff;--raise:#f4f4f5;--line:#e6e8ea;--text:#0b0f14;--muted:#707579;--accent:#3390ec;--on:#fff;--err:#dc2626;--glass:#ffffffcc}
html[data-theme=lavender]{color-scheme:light;--bg:#f4f0fb;--panel:#fff;--raise:#ece6f7;--line:#ddd3ee;--text:#2a2140;--muted:#6e6585;--accent:#7c5cd6;--on:#fff;--err:#d1456a}
html[data-theme=mint]{color-scheme:light;--bg:#eef8f3;--panel:#fff;--raise:#e0f1e8;--line:#cfe6da;--text:#17372b;--muted:#5a7a6b;--accent:#2f9e6f;--on:#fff;--err:#d1456a}
html[data-theme=peach]{color-scheme:light;--bg:#fdf3ee;--panel:#fff;--raise:#f9e5db;--line:#f0d6c8;--text:#43261a;--muted:#8a6655;--accent:#e0703c;--on:#fff;--err:#d1456a}
html[data-theme=sky]{color-scheme:light;--bg:#eef5fc;--panel:#fff;--raise:#deebf8;--line:#cddff2;--text:#15283d;--muted:#58708a;--accent:#2f7fd6;--on:#fff;--err:#d1456a}
*{box-sizing:border-box}
body{margin:0;min-height:100vh;min-height:100dvh;display:flex;flex-direction:column;align-items:center;justify-content:center;gap:18px;padding:max(16px,env(safe-area-inset-top)) 16px max(16px,env(safe-area-inset-bottom));font:16px/1.55 "Onest",system-ui,-apple-system,"Segoe UI",Roboto,sans-serif;background:var(--bg);color:var(--text)}
.pill{display:flex;align-items:center;gap:10px;padding:10px 18px;border:1px solid var(--line);border-radius:26px;background:var(--glass,var(--panel));font-weight:600;letter-spacing:-.02em}
.pill::before{content:"";width:22px;height:22px;border-radius:50%;background:repeating-linear-gradient(172deg,var(--text) 0 2px,transparent 2px 4px)}
.box{width:min(440px,100%);padding:34px 26px 28px;text-align:center;background:var(--panel);border:1px solid var(--line);border-radius:22px}
h1{margin:0 0 6px;font-size:clamp(56px,18vw,88px);line-height:1;font-weight:600;letter-spacing:-.05em}
h2{margin:0 0 12px;font-size:19px;font-weight:600;color:var(--err)}
p{margin:0 0 10px;color:var(--muted)}
button{margin-top:10px;min-height:48px;padding:0 24px;border:0;border-radius:14px;background:var(--accent);color:var(--on);font:inherit;font-weight:600;cursor:pointer}
button:active{transform:scale(.97)}
small{color:var(--muted)}
</style><link rel="stylesheet" href="/static/i18n.css"></head><body>
<div class="pill">Holder Sfera</div>
<main class="box"><h1>403</h1><h2>Доступ закрыт</h2>
<p>Администратор отключил внешний доступ к панели.<br>Откройте её с устройства, на котором она запущена, либо дождитесь, пока доступ откроют.</p>
<button type="button" onclick="location.reload()">Проверить снова</button></main>
<small>Подключение закрыто, повторные попытки остановлены.</small>
<script src="/static/i18n-en.js" defer></script>
<script src="/static/i18n.js" defer></script>
</body></html>"""



NO_RIGHTS_PAGE = """<!doctype html><html lang="ru"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">
<meta name="color-scheme" content="dark light"><meta name="robots" content="noindex">
<title>Нет прав · Holder Sfera</title>
<script>(function(){try{var d=document.documentElement,t=localStorage.getItem('holder.theme');if(t&&t!=='system'){d.setAttribute('data-theme',t);if(t==='seed'){var v=JSON.parse(localStorage.getItem('holder.palette')||'{}');for(var k in v){d.style.setProperty(k,v[k]);}}}}catch(e){}})();</script>
<script>(function(){try{var l=localStorage.getItem('holder.lang');if(l!=='en'&&l!=='ru'){var m=document.cookie.match(/(?:^|;\\s*)holder_lang=(en|ru)(?:;|$)/);l=m?m[1]:'ru';}document.documentElement.lang=l;if(l==='en'){document.documentElement.classList.add('i18n-loading');setTimeout(function(){document.documentElement.classList.remove('i18n-loading');},2500);}}catch(e){}})();</script>
<link rel="stylesheet" href="/static/style.css">
<link rel="stylesheet" href="/static/i18n.css">
</head><body class="login-body" data-layout="login">
<main class="login">
  <h1>Holder Sfera</h1>
  <p class="error">__MESSAGE__</p>
  <p class="muted">__DETAIL__</p>
  <a class="button" href="/" data-no-spa>Вернуться на главную</a>
</main>
<script src="/static/i18n-en.js" defer></script>
<script src="/static/i18n.js" defer></script>
</body></html>"""


def _no_rights(request: Request, cap: str | None) -> Response:
    """403 для действия, на которое у гостя нет права."""
    message = "У вас нету прав на это действие"
    if cap == policy.ADMIN:
        detail = "Этот раздел доступен только администратору устройства панели."
    elif cap:
        detail = f"Администратор не выдал доступ: {policy.CAP_TITLES.get(cap, cap).lower()}."
    else:
        detail = "Попросите администратора изменить права гостей."
    if request.url.path.startswith("/api/"):
        return JSONResponse({"ok": False, "error": message, "detail": detail},
                            status_code=403, headers={"X-Rights": "denied"})
    body = NO_RIGHTS_PAGE.replace("__MESSAGE__", html.escape(message)).replace("__DETAIL__", html.escape(detail))
    return HTMLResponse(body, status_code=403, headers={"X-Rights": "denied"})

def _forbidden(request: Request) -> Response:
    """Ответ 403 для внешних запросов при ACCESS_MODE=local: JSON, SSE-событие или страница."""
    path = request.url.path
    if path == "/events":
        body = json.dumps({"event": "access.forbidden", "timestamp": int(time.time()),
                           "data": {"reason": "external_access_disabled"}})
        stream = f"retry: 86400000\nevent: access.forbidden\ndata: {body}\n\n"
        return Response(stream, media_type="text/event-stream", headers={"Cache-Control": "no-store"})
    wants_html = "text/html" in request.headers.get("accept", "")
    if request.method == "GET" and wants_html and not path.startswith("/api/"):
        return HTMLResponse(FORBIDDEN_PAGE, status_code=403)
    return JSONResponse({"error": "forbidden", "reason": "external_access_disabled"}, status_code=403)


BLOCKED_PAGE = """<!doctype html><html lang="ru"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">
<meta name="color-scheme" content="dark light"><meta name="robots" content="noindex">
<title>Доступ закрыт · Holder Sfera</title>
<script>(function(){try{var d=document.documentElement,t=localStorage.getItem('holder.theme');if(t&&t!=='system'){d.setAttribute('data-theme',t);if(t==='seed'){var v=JSON.parse(localStorage.getItem('holder.palette')||'{}');for(var k in v){d.style.setProperty(k,v[k]);}}}}catch(e){}})();</script>
<script>(function(){try{var l=localStorage.getItem('holder.lang');if(l!=='en'&&l!=='ru'){var m=document.cookie.match(/(?:^|;\\s*)holder_lang=(en|ru)(?:;|$)/);l=m?m[1]:'ru';}document.documentElement.lang=l;if(l==='en'){document.documentElement.classList.add('i18n-loading');setTimeout(function(){document.documentElement.classList.remove('i18n-loading');},2500);}}catch(e){}})();</script>
<style>
:root{--bg:#000;--panel:#0d0d0e;--raise:#151516;--line:#232325;--text:#fff;--muted:#8b8b90;--accent:#fff;--on:#000;--err:#fb7185;--glass:#0a0a0acc}
@media(prefers-color-scheme:light){:root{--bg:#fff;--panel:#fff;--raise:#f4f4f5;--line:#e6e8ea;--text:#0b0f14;--muted:#707579;--accent:#3390ec;--on:#fff;--err:#dc2626;--glass:#ffffffcc}}
html[data-theme=dark],html[data-theme=amoled]{color-scheme:dark;--bg:#000;--panel:#0d0d0e;--raise:#151516;--line:#232325;--text:#fff;--muted:#8b8b90;--accent:#fff;--on:#000;--err:#fb7185;--glass:#0a0a0acc}
html[data-theme=light]{color-scheme:light;--bg:#fff;--panel:#fff;--raise:#f4f4f5;--line:#e6e8ea;--text:#0b0f14;--muted:#707579;--accent:#3390ec;--on:#fff;--err:#dc2626;--glass:#ffffffcc}
*{box-sizing:border-box}
body{margin:0;min-height:100vh;min-height:100dvh;display:flex;flex-direction:column;align-items:center;justify-content:center;gap:18px;padding:max(16px,env(safe-area-inset-top)) 16px max(16px,env(safe-area-inset-bottom));font:16px/1.55 "Onest",system-ui,-apple-system,"Segoe UI",Roboto,sans-serif;background:var(--bg);color:var(--text)}
.pill{display:flex;align-items:center;gap:10px;padding:10px 18px;border:1px solid var(--line);border-radius:26px;background:var(--glass,var(--panel));font-weight:600;letter-spacing:-.02em}
.pill::before{content:"";width:22px;height:22px;border-radius:50%;background:var(--err);opacity:.85}
.box{width:min(440px,100%);padding:34px 26px 28px;text-align:center;background:var(--panel);border:1px solid var(--line);border-radius:22px}
h1{margin:0 0 6px;font-size:clamp(30px,9vw,40px);line-height:1.1;font-weight:600;letter-spacing:-.03em}
h2{margin:0 0 12px;font-size:19px;font-weight:600;color:var(--err)}
p{margin:0 0 10px;color:var(--muted)}
button{margin-top:10px;min-height:48px;padding:0 24px;border:0;border-radius:14px;background:var(--accent);color:var(--on);font:inherit;font-weight:600;cursor:pointer}
button:active{transform:scale(.97)}
small{color:var(--muted)}
</style><link rel="stylesheet" href="/static/i18n.css"></head><body>
<div class="pill">Holder Sfera</div>
<main class="box"><h1>Доступ закрыт</h1><h2>Устройство заблокировано</h2>
<p>Главный администратор закрыл этому устройству доступ к панели.</p>
<p>Разблокировать его можно в разделе «Устройства».</p>
<button type="button" onclick="location.reload()">Проверить снова</button></main>
<small>Автоматических попыток нет. Страница обновится только по кнопке.</small>
<script src="/static/i18n-en.js" defer></script>
<script src="/static/i18n.js" defer></script>
</body></html>"""


def _blocked(request: Request) -> Response:
    """Отказ заблокированному устройству: страница, JSON или закрытие потока.

    Прямой запрос с машины панели не блокируется: это запасной вход для
    разблокировки, даже если главный выбран на другом устройстве.
    """
    path = request.url.path
    if path == "/events":
        body = json.dumps({"event": "device.blocked", "timestamp": int(time.time()),
                           "data": {"reason": "device_blocked"}})
        return Response(
            f"retry: 86400000\nevent: device.blocked\ndata: {body}\n\n",
            media_type="text/event-stream", headers={"Cache-Control": "no-store"},
        )
    if path.startswith("/api/"):
        return JSONResponse(
            {"ok": False, "error": "Устройство заблокировано", "reason": "device_blocked"},
            status_code=403,
        )
    wants_html = "text/html" in request.headers.get("accept", "")
    response: Response
    if request.method == "GET" and wants_html and not path.startswith("/api/"):
        response = HTMLResponse(BLOCKED_PAGE, status_code=403)
    else:
        response = JSONResponse({"error": "blocked", "reason": "device_blocked"}, status_code=403)
    for name in (security.COOKIE_SESSION, security.COOKIE_CSRF):
        response.delete_cookie(name, httponly=True, samesite="strict")
    return response


def _identify(request: Request) -> None:
    """Определить устройство по подписанной cookie до всех проверок."""
    registry = request.app.state.deps.devices
    request.state.device_id = None
    if registry is None:
        return
    request.state.device_id = registry.identify(request.cookies.get(device_repo.COOKIE))


def _noise(path: str) -> bool:
    """Служебные запросы браузера: иконка, статика, проверка живости."""
    return path == "/healthz" or path == "/favicon.ico" or path.startswith("/static/")


def _wants_device(request: Request) -> bool:
    """Новое устройство заводим только там, где оно что-то значит.

    Экран входа и иконка браузера не порождают записи: браузер, который ещё
    не принял cookie, иначе оставлял бы по строке на каждый показ формы.
    Вход по токену (POST) устройство создаёт — иначе пропал бы счётчик входов.
    """
    path = request.url.path
    if path == "/login":
        return request.method == "POST"
    return not _noise(path)


def _ensure_device(request: Request) -> None:
    """Завести устройство до обработчика: главный выбирается внутри него."""
    registry = request.app.state.deps.devices
    if registry is None or getattr(request.state, "device_id", None):
        return
    if not _wants_device(request):
        return
    device_id, value = registry.new_cookie()
    request.state.device_id = device_id
    request.state.new_device_cookie = value
    registry.record(
        device_id,
        ip=client_ip(request),
        ua=request.headers.get("user-agent", ""),
        path=request.url.path,
        force=True,
    )


def _device_cookie(request: Request, response: Response) -> Response:
    """Выдать cookie новому устройству и отметить активность известного."""
    registry = request.app.state.deps.devices
    if registry is None:
        return response
    issued = getattr(request.state, "new_device_cookie", None)
    if issued:
        response.set_cookie(
            device_repo.COOKIE, issued, max_age=365 * 24 * 3600, **cookie_flags(request)
        )
        return response
    device_id = getattr(request.state, "device_id", None)
    if device_id and not _noise(request.url.path):
        registry.record(
            device_id,
            ip=client_ip(request),
            ua=request.headers.get("user-agent", ""),
            path=request.url.path,
        )
    return response


def _harden(request: Request, response: Response) -> Response:
    """Заголовки безопасности для каждого ответа панели."""
    headers = response.headers
    headers.setdefault("X-Content-Type-Options", "nosniff")
    headers.setdefault("X-Frame-Options", "DENY")
    headers.setdefault("Referrer-Policy", "same-origin")
    headers.setdefault("X-Robots-Tag", "noindex, nofollow, noarchive")
    headers.setdefault("Permissions-Policy", "camera=(), microphone=(), geolocation=()")
    headers.setdefault(
        "Content-Security-Policy", "frame-ancestors 'none'; base-uri 'self'; form-action 'self'"
    )
    if not request.url.path.startswith("/static/"):
        headers.setdefault("Cache-Control", "no-store")
    if is_https(request):
        headers.setdefault("Strict-Transport-Security", "max-age=15552000")
    return response


async def _guard(request: Request, call_next) -> Response:
    """Проверить хост, источник запроса, размер тела и сессию перед маршрутом."""
    maintenance = request.app.state.deps.maintenance
    if maintenance.blocking:
        return PlainTextResponse(
            "maintenance", status_code=503, headers={"Retry-After": "5"}
        )
    maintenance.enter()
    try:
        _identify(request)
        _ensure_device(request)
        return _harden(request, _device_cookie(request, await _checked(request, call_next)))
    finally:
        await maintenance.leave()


async def _checked(request: Request, call_next) -> Response:
    deps = request.app.state.deps
    settings = deps.settings
    gate = deps.access
    if gate is not None:
        gate.check_expiry()
    if (
        settings.local_secret
        and not security.token_ok(settings.local_secret, request.headers.get("x-holder-secret", ""))
    ):
        return JSONResponse({"error": "forbidden", "reason": "local_secret"}, status_code=403)
    opened = gate.is_open if gate is not None else settings.public_mode

    if is_external(request) and not opened:
        return _forbidden(request)
    device = device_of(request)
    if device is not None and device.blocked and is_external(request):
        return _blocked(request)
    host = host_of(request)
    if not (settings.host_allowed(host) or (opened and not settings.allowed_hosts)):
        return PlainTextResponse("forbidden host", status_code=403)
    if request.method not in SAFE_METHODS and not _origin_ok(request, settings):
        return PlainTextResponse("forbidden origin", status_code=403)
    if _body_too_large(request, _body_limit(request, settings)):
        return PlainTextResponse("payload too large", status_code=413)
    if _is_public(request.url.path) or not settings.auth_enabled:
        return await call_next(request)

    if not _authorized(request):
        if request.url.path.startswith("/api/") or request.url.path == "/events":
            return JSONResponse({"error": "unauthorized"}, status_code=401)
        return RedirectResponse("/login", status_code=303)

    registry = deps.devices
    if registry is not None and not registry.elected and request.state.device_id and _is_document(request):
        registry.elect(request.state.device_id)

    if is_admin(request):
        return await call_next(request)
    granted = policy.load(deps.db.conn)
    need = policy.cap_for(request.url.path, request.method)
    if need == policy.ADMIN or (need is not None and not granted.get(need, False)):
        return _no_rights(request, need)
    return await call_next(request)
