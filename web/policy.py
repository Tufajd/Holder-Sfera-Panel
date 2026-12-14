"""Права гостей панели и их проверка.

Админ устройства — это прямой запрос с loopback, не через туннель. Все
остальные подключения считаются гостями: им доступен просмотр, а изменения
включаются по отдельности. Политика хранится в таблице `settings` и
применяется на лету: SSE-поток присылает `policy.changed`, клиенты сразу
перестраивают интерфейс, а сервер независимо проверяет каждую запись.
"""

from __future__ import annotations

import json
import re
import sqlite3

from core.db import get_setting, set_setting

POLICY_KEY = "guest_policy"

CAPS: tuple[str, ...] = ("write", "sync", "send", "export", "logs")

CAP_TITLES = {
    "write": "Аккаунты и папки",
    "sync": "Синхронизация",
    "send": "Отправка сообщений",
    "export": "Экспорт сессий и архивов",
    "logs": "Журнал событий",
}

DEFAULT: dict[str, bool] = {cap: False for cap in CAPS}

ADMIN = "admin"
SAFE_METHODS = frozenset({"GET", "HEAD", "OPTIONS"})

_EXPORT_RE = re.compile(r"^/accounts/\d+/session/?$")
_SESSIONS_RE = re.compile(r"^/accounts/\d+/sessions(/|$)")
_ADMIN_GET = (
    "/api/status",
    "/settings/network",
    "/settings/access",
    "/settings/export",
    "/settings/import",
    "/settings/guests",
)


def load(conn: sqlite3.Connection) -> dict[str, bool]:
    """Текущая политика; неизвестные ключи отбрасываются, отсутствующие — запрещены."""
    raw = get_setting(conn, POLICY_KEY)
    data: dict[str, object] = {}
    if raw:
        try:
            parsed = json.loads(raw)
        except ValueError:
            parsed = {}
        if isinstance(parsed, dict):
            data = parsed
    return {cap: bool(data.get(cap, DEFAULT[cap])) for cap in CAPS}


def save(conn: sqlite3.Connection, policy: dict[str, bool]) -> dict[str, bool]:
    """Сохранить политику целиком (только известные права)."""
    clean = {cap: bool(policy.get(cap, False)) for cap in CAPS}
    set_setting(conn, POLICY_KEY, json.dumps(clean, sort_keys=True))
    return clean


def readonly(policy: dict[str, bool]) -> bool:
    """Ни одного изменяющего права: гостям остаётся только просмотр."""
    return not any(policy[cap] for cap in ("write", "sync", "send", "export"))


def describe(policy: dict[str, bool]) -> str:
    """Короткая подпись режима для страницы настроек."""
    if readonly(policy):
        return "Только чтение"
    enabled = [CAP_TITLES[cap] for cap in CAPS if policy[cap]]
    return "Разрешено: " + ", ".join(enabled).lower()


def cap_for(path: str, method: str) -> str | None:
    """Какое право нужно для маршрута.

    `None` — действие безопасно для любого вошедшего (просмотр, выход).
    `ADMIN` — только админ устройства.
    """
    method = method.upper()
    path = path.rstrip("/") or "/"

    # Мета браузера нужна от любого устройства, даже гостя.
    if path == "/api/devices/hello":
        return None
    if path == "/devices" or path.startswith("/api/devices"):
        return ADMIN

    if method in SAFE_METHODS:
        if path in {"/diagnostics", "/expert"} or path.startswith(("/api/diagnostics", "/api/converters")) or path == "/metrics":
            return ADMIN
        if path.startswith("/settings/device-profiles"):
            return ADMIN
        if path.startswith("/api/export"):
            return ADMIN
        if path == "/logs" or path.startswith("/logs/export"):
            return "logs"
        if _SESSIONS_RE.match(path) or _EXPORT_RE.match(path):
            return "export"
        if path.startswith(_ADMIN_GET):
            return ADMIN
        if path == "/accounts/new":
            return "write"
        if path.startswith("/api/import"):
            return "write"
        return None

    if path == "/logout":
        return None
    if path.startswith(("/api/maintenance", "/api/converters")):
        return ADMIN
    if path == "/expert":
        return ADMIN
    if path.startswith("/api/maintenance"):
        return ADMIN
    if path.startswith("/api/diagnostics"):
        return ADMIN
    if path.startswith("/api/device-profiles"):
        return ADMIN
    if path.startswith("/api/export"):
        return ADMIN
    if path.startswith("/api/accounts/export"):
        return ADMIN
    if path.rstrip("/").endswith("/apply-profile"):
        return ADMIN
    if path.startswith("/sync/"):
        return "sync"
    if path.startswith("/settings/"):
        return ADMIN
    if path == "/integrity/ack":
        return ADMIN
    if _EXPORT_RE.match(path):
        return "export"
    if path.startswith("/send") or path.startswith("/messages/"):
        return "send"
    if path.startswith("/api/import"):
        return "write"
    if path.startswith(("/accounts", "/folders", "/imports", "/api/accounts")):
        return "write"
    return ADMIN
