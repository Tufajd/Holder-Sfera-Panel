"""Общие зависимости веб-слоя: шаблоны, CSRF, разбор формы, ошибки.

Маршруты получают один объект `AppDeps` вместо набора глобальных
переменных, поэтому обработчики остаются тонкими и тестируемыми.
"""

from __future__ import annotations

import asyncio
import sqlite3
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal, TypedDict
from urllib.parse import urlsplit

from fastapi import HTTPException, Request
from fastapi.responses import HTMLResponse
from fastapi.templating import Jinja2Templates
from markupsafe import Markup

from core.config import LOOPBACK
from core import devices as device_repo
from core import integrity as integrity_repo
from core.integrity import IntegrityState
from core.sessions import SessionsService
from core import accounts as account_repo
from core import folders as folder_repo
from core.auth_fsm import AuthService
from core.avatars import AvatarService, AvatarStore
from core.codes import CodeService
from core.alerts import AlertsService
from core.config import Settings
from core.crypto import Vault
from core.db import Database
from core.device_apply import DeviceApplyService
from core.errors import FloodWait, VaultError
from core.export_service import ExportService
from core.network_service import NetworkService
from core.problems import ProblemsService
from core.maintenance import DatabaseMaintenance
from core.proxy_health import ProxyHealthService
from core.send import SendService
from core.sync import SyncService
from core.tdata_import import TdataImportService
from core.tdata_preview import PreviewService
from core.telethon_import import TelethonImportService
from core.runtime_settings import panel_token, session_ttl_seconds
from web import policy, security
from web.access import AccessGate

MAX_BODY = 64 * 1024


def html_time(value: Any, mode: str = "rel") -> Markup:
    """`<time>` с ISO-временем в datetime и читаемым запасным текстом.

    Без JS показывает «2026-12-14 09:08 UTC», а app.js перерисовывает
    в локальное относительное (`rel`), абсолютное (`abs`) или оба (`both`).
    """
    if not value:
        return Markup("—")
    raw = str(value)
    label = raw[:16].replace("T", " ") + " UTC" if "T" in raw else raw
    return Markup('<time datetime="{}" data-t="{}">{}</time>').format(raw, mode, label)


def open_http_warning(settings: Settings | None) -> bool:
    """Панель слушает все интерфейсы по HTTP: токен идёт открытым текстом."""
    if settings is None:
        return False
    host = (settings.host or "").strip().lower()
    return host in {"0.0.0.0", "::", ""}


class Renderer:
    """Рендер шаблонов с автоматической CSRF-cookie."""

    def __init__(
        self,
        templates_dir: Path,
        db: Database | None = None,
        integrity: IntegrityState | None = None,
        settings: Settings | None = None,
    ) -> None:
        self._templates = Jinja2Templates(directory=str(templates_dir))
        static_dir = Path(templates_dir).parent / "static"

        def asset_v(name: str) -> str:
            """Версия статики по mtime: после правки браузер не держит старый css/js в кэше."""
            try:
                return str(int((static_dir / name).stat().st_mtime))
            except OSError:
                return "0"

        self._templates.env.globals["asset_v"] = asset_v
        self._templates.env.globals["t"] = html_time
        self._db = db
        self._integrity = integrity
        self._settings = settings

    def render(
        self,
        request: Request,
        template: str,
        *,
        status: int = 200,
        page: str = "",
        **context: Any,
    ) -> HTMLResponse:
        """Отрисовать шаблон, положив в контекст CSRF-токен.

        Args:
            request: Текущий запрос.
            template: Имя файла в каталоге шаблонов.
            status: HTTP-код ответа.
            page: Идентификатор активного пункта меню.
            **context: Данные для шаблона.

        Returns:
            Готовый HTML-ответ.
        """
        csrf = request.cookies.get(security.COOKIE_CSRF) or security.new_csrf()
        context.setdefault("csrf", csrf)
        context.setdefault("page", page)
        admin = is_admin(request)
        grants = policy.load(self._db.conn) if self._db is not None else dict(policy.DEFAULT)
        context.setdefault("viewer_admin", admin)
        context.setdefault("viewer_owner", is_owner(request))
        context.setdefault("guest_policy", grants)
        context.setdefault("guest_readonly", policy.readonly(grants))
        context.setdefault("insecure_http", open_http_warning(self._settings))
        if self._db is not None:
            context.setdefault("sidebar_tree", folder_repo.tree(self._db.conn))
            if self._integrity is not None:
                context.setdefault(
                    "integrity_notice",
                    integrity_repo.banner_visible(self._db, self._integrity),
                )
        response = self._templates.TemplateResponse(
            request, template, context, status_code=status
        )
        if request.cookies.get(security.COOKIE_CSRF) != csrf:
            ttl = session_ttl_seconds(self._db.conn) if self._db is not None else security.SESSION_TTL
            response.set_cookie(
                security.COOKIE_CSRF, csrf,
                max_age=ttl, **cookie_flags(request),
            )
        return response


def import_limit(settings: Settings) -> int:
    """Предел размера архива для импорта: от 20 до 100 МБ, 5 лимитов отправки."""
    return min(100, max(20, settings.upload_mb * 5)) * 1024 * 1024


class Maintenance:
    """Короткая остановка панели на время подмены файла базы.

    Сначала перестаём принимать новые запросы, затем ждём, пока завершатся
    уже начатые. Только после этого импорт может закрыть и заменить БД.
    """

    def __init__(self) -> None:
        self._active = False
        self._draining = False
        self._inflight = 0
        self._cond = asyncio.Condition()

    @property
    def blocking(self) -> bool:
        """Новые запросы нужно отклонять."""
        return self._active or self._draining

    def enter(self) -> None:
        """Запрос вошёл в обработку."""
        self._inflight += 1

    async def leave(self) -> None:
        """Запрос завершился; разбудить ожидающих drain."""
        self._inflight = max(0, self._inflight - 1)
        async with self._cond:
            self._cond.notify_all()

    async def begin(self) -> None:
        """Закрыть вход и дождаться всех запросов, кроме текущего."""
        self._draining = True
        try:
            async with self._cond:
                while self._inflight > 1:
                    await self._cond.wait()
            self._active = True
        except BaseException:
            self._draining = False
            raise

    def end(self) -> None:
        """Снова открыть панель."""
        self._active = False
        self._draining = False


@dataclass(frozen=True)
class AppDeps:
    """Всё, что нужно маршрутам: настройки, база, ключи, авторизация, шаблоны.

    `devices` — реестр устройств панели: идентичность, роли, блокировки и
    присутствие. Без него панель работает как раньше, по loopback-правилу.
    """

    settings: Settings
    db: Database
    vault: Vault
    auth: AuthService
    renderer: Renderer
    sync: SyncService | None = None
    send: SendService | None = None
    codes: CodeService | None = None
    avatars: AvatarService | None = None
    avatar_store: AvatarStore | None = None
    network: NetworkService | None = None
    sessions: SessionsService | None = None
    importer: TelethonImportService | None = None
    tdata: TdataImportService | None = None
    previews: PreviewService | None = None
    device_apply: DeviceApplyService | None = None
    exports: ExportService | None = None
    alerts: AlertsService | None = None
    proxy_health: ProxyHealthService | None = None
    integrity: IntegrityState = field(default_factory=IntegrityState)
    access: AccessGate | None = None
    maintenance: Maintenance = field(default_factory=Maintenance)
    problems: ProblemsService | None = None
    housekeeping: DatabaseMaintenance | None = None
    devices: "device_repo.Registry | None" = None

    @property
    def integrity_ok(self) -> bool:
        """Файл базы совпал с записью при выключении (или записи ещё нет)."""
        return self.integrity.ok


def get_deps(request: Request) -> AppDeps:
    """Достать зависимости из состояния приложения."""
    return request.app.state.deps


def host_of(request: Request) -> str:
    """Имя хоста из заголовка Host без порта и скобок IPv6."""
    raw = (request.headers.get("host") or "").strip()
    if not raw:
        return ""
    try:
        return (urlsplit(f"//{raw}").hostname or "").lower()
    except ValueError:
        return ""


LOCAL_PEERS = LOOPBACK | {"testclient"}
PROXY_HEADERS = ("cf-connecting-ip", "x-forwarded-for", "x-real-ip")


def peer_of(request: Request) -> str:
    """Адрес непосредственного собеседника; IPv4 в виде ::ffff:a.b.c.d приводится к обычному."""
    host = request.client.host if request.client else ""
    if host.startswith("::ffff:"):
        host = host[7:]
    return "127.0.0.1" if host == "testclient" else host


def forwarded_ip(request: Request) -> str | None:
    """Адрес клиента из заголовков прокси (CF-Connecting-IP, X-Forwarded-For, X-Real-IP)."""
    for name in PROXY_HEADERS:
        value = request.headers.get(name, "").split(",")[0].strip()
        if value:
            return value[:64]
    return None


def trusted_peer(request: Request) -> bool:
    """Источник запроса входит в TRUSTED_PROXIES: его заголовкам можно верить."""
    return request.app.state.deps.settings.is_trusted_proxy(peer_of(request))


def is_external(request: Request) -> bool:
    """Внешний ли запрос: туннель, сеть или чужой адрес.

    Строго локальный только прямой запрос с 127.0.0.1, ::1 или localhost.
    Заголовки прокси делают запрос внешним, только если источник входит
    в TRUSTED_PROXIES; от прочих источников они игнорируются.
    """
    if trusted_peer(request) and forwarded_ip(request):
        return True
    return peer_of(request) not in LOCAL_PEERS


_MISSING = object()


def is_admin(request: Request) -> bool:
    """Админ устройства: главный, назначенный админ или прямой loopback-запрос."""
    registry = request.app.state.deps.devices
    if registry is None:
        return not is_external(request)
    if not is_external(request):
        return True
    device_id = getattr(request.state, "device_id", None)
    if not device_id:
        return False
    device = device_of(request)
    if device is None or device.blocked:
        return False
    if device_repo.owner_id(registry.conn) == device_id:
        return True
    return device.role == device_repo.ROLE_ADMIN


def device_of(request: Request) -> "device_repo.Device | None":
    """Устройство текущего запроса; строка читается один раз на запрос."""
    registry = request.app.state.deps.devices
    if registry is None:
        return None
    cached = getattr(request.state, "device_row", _MISSING)
    if cached is not _MISSING:
        return cached
    row = registry.device(getattr(request.state, "device_id", None))
    request.state.device_row = row
    return row


def role_of(request: Request) -> str:
    """Роль текущего устройства: `owner`, `admin`, `guest` или `blocked`."""
    registry = request.app.state.deps.devices
    if registry is None:
        return device_repo.ROLE_GUEST if is_external(request) else device_repo.ROLE_ADMIN
    device_id = getattr(request.state, "device_id", None)
    if not device_id:
        return device_repo.ROLE_GUEST if is_external(request) else device_repo.ROLE_ADMIN
    return registry.get_role(device_id, loopback=not is_external(request))


def is_owner(request: Request) -> bool:
    """Главный администратор — ровно одно устройство.

    Loopback-запрос главным не считается: машина панели остаётся админом, но
    после передачи роли теряет страницу «Устройства» так же, как любое другое
    устройство. Главный выбирается первым входом после старта или передачей.
    """
    return role_of(request) == device_repo.ROLE_OWNER


def client_ip(request: Request) -> str:
    """Адрес клиента для лимитера входа и журнала.

    За туннелем все запросы приходят с 127.0.0.1, поэтому адрес берётся из
    заголовков, но только от доверенного прокси: подделать их снаружи нельзя.
    """
    peer = peer_of(request) or "?"
    if trusted_peer(request):
        return forwarded_ip(request) or peer
    return peer


def active_panel_token(deps: AppDeps) -> str:
    """Токен входа: сохранённый в панели или из окружения/запуска."""
    return panel_token(deps.db.conn, deps.vault, deps.settings.token)


def is_https(request: Request) -> bool:
    """Открыта ли страница по HTTPS: напрямую или по заголовкам доверенного туннеля."""
    if request.url.scheme == "https":
        return True
    if not trusted_peer(request):
        return False
    proto = request.headers.get("x-forwarded-proto", "").split(",")[0].strip().lower()
    return proto == "https" or '"scheme":"https"' in request.headers.get("cf-visitor", "").replace(" ", "")


class CookieFlags(TypedDict):
    """Флаги cookie для `Response.set_cookie`."""

    httponly: bool
    samesite: Literal["strict", "lax", "none"]
    secure: bool


def cookie_flags(request: Request) -> CookieFlags:
    """Параметры cookie: httponly, SameSite=strict и Secure по HTTPS."""
    mode = request.app.state.deps.settings.cookie_secure
    secure = is_https(request) if mode == "auto" else mode == "1"
    return {"httponly": True, "samesite": "strict", "secure": secure}


async def read_form(request: Request) -> dict[str, str]:
    """Прочитать urlencoded-форму и проверить CSRF.

    Args:
        request: Запрос с формой.

    Returns:
        Поля формы строками.

    Raises:
        HTTPException: 400, если CSRF-токен не совпал с cookie.
    """
    form = await request.form()
    data = {key: value for key, value in form.items() if isinstance(value, str)}
    expected = request.cookies.get(security.COOKIE_CSRF)
    if not security.csrf_ok(expected, data.get("csrf")):
        raise HTTPException(status_code=400, detail="CSRF token mismatch")
    return data


async def read_form_lists(request: Request, key: str) -> tuple[dict[str, str], list[str]]:
    """Как `read_form`, но дополнительно отдаёт все значения поля `key`.

    Нужна для чекбоксов с одним именем (выбор нескольких аккаунтов).
    """
    form = await request.form()
    data = {name: value for name, value in form.items() if isinstance(value, str)}
    expected = request.cookies.get(security.COOKIE_CSRF)
    if not security.csrf_ok(expected, data.get("csrf")):
        raise HTTPException(status_code=400, detail="CSRF token mismatch")
    return data, [value for value in form.getlist(key) if isinstance(value, str)]


def describe_error(exc: BaseException) -> str:
    """Человекочитаемое сообщение для страницы ошибки."""
    if isinstance(exc, FloodWait):
        return f"Telegram просит подождать {exc.seconds} с. Повтор только вручную."
    if isinstance(exc, VaultError):
        return "Хранилище закрыто: неверный пароль или повреждённые данные."
    return str(exc) or type(exc).__name__


def account_or_404(db: Database, account_id: int) -> sqlite3.Row:
    """Вернуть живой аккаунт или отдать 404.

    Raises:
        HTTPException: Если аккаунт не найден или удалён.
    """
    row = account_repo.get_account(db.conn, account_id)
    if row is None or row["deleted_at"] is not None:
        raise HTTPException(status_code=404, detail="аккаунт не найден")
    return row


def folders_context(db: Database) -> dict[str, Any]:
    """Данные для страницы папок: дерево, плоский список, лимит вложенности."""
    return {
        "tree": folder_repo.tree(db.conn),
        "flat": _flatten_folders(db.conn),
        "max_depth": folder_repo.MAX_DEPTH,
    }


def _flatten_folders(conn: sqlite3.Connection) -> list[dict[str, Any]]:
    """Плоский список папок с путями вида «Работа / Клиенты»."""
    flat: list[dict[str, Any]] = []

    def walk(nodes: list[dict[str, Any]], prefix: str) -> None:
        for node in nodes:
            name = f"{node['emoji']} {node['name']}" if node.get("emoji") else node["name"]
            label = f"{prefix}{name}"
            flat.append({"id": node["id"], "label": label})
            walk(node["children"], f"{label} / ")

    walk(folder_repo.tree(conn), "")
    return flat
