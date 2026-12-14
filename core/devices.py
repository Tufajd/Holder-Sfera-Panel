"""Устройства панели: идентичность, роль, блокировка, мета и присутствие.

Сессия панели безлична — подписанная cookie с отметкой времени и nonce. Чтобы
отличить телефон от ноутбука и отозвать доступ одному из них, устройство
получает собственную cookie `holder_dev`, подписанную ключом из базы. Ключ
не зависит от токена входа: смена токена не сбрасывает роли и блокировки.

Присутствие считается по открытым потокам `/events` и живёт в памяти процесса:
один uvicorn-воркер, значит и словаря достаточно.
"""

from __future__ import annotations

import asyncio
import base64
import hashlib
import hmac
import json
import re
import secrets
import sqlite3
import time
from dataclasses import dataclass
from typing import Any

from core.db import Database, get_setting, set_setting

COOKIE = "holder_dev"
KEY_SETTING = "panel.device_key"
OWNER_SETTING = "panel.owner"
KEY_AAD = "panel:device"
TOUCH_SECONDS = 30
NOTICE_TTL = 600
NOTICE_MAX = 200
META_MAX_BYTES = 4096

ROLE_GUEST = "guest"
ROLE_ADMIN = "admin"
ROLE_OWNER = "owner"
ROLE_BLOCKED = "blocked"

ROLE_TITLES = {
    ROLE_OWNER: "главный",
    ROLE_ADMIN: "админ",
    ROLE_GUEST: "гость",
    ROLE_BLOCKED: "заблокирован",
}

META_KEYS = (
    "screen", "dpr", "tz", "lang", "langs", "cores", "mem", "net",
    "touch", "gpu", "platform", "model", "brands", "arch", "type",
)


@dataclass(frozen=True)
class Device:
    """Одна строка реестра устройств."""

    id: str
    first_seen: float
    last_seen: float
    last_ip: str
    user_agent: str
    meta: dict[str, Any]
    role: str
    blocked: bool
    blocked_at: float | None
    last_path: str
    login_count: int
    seen_login: bool


# --- cookie -----------------------------------------------------------------


def new_id() -> str:
    """Идентификатор устройства: случайные 16 байт в hex."""
    return secrets.token_hex(16)


def device_key(conn: sqlite3.Connection, vault: Any) -> str:
    """Ключ подписи cookie устройств; создаётся при первом обращении."""
    raw = get_setting(conn, KEY_SETTING)
    if raw:
        try:
            blob = base64.b64decode(raw.encode("ascii"), validate=True)
            return vault.decrypt(blob, KEY_AAD).decode("utf-8")
        except Exception:  # noqa: BLE001 — битый ключ просто перевыпускается
            pass
    key = secrets.token_hex(32)
    stored = base64.b64encode(vault.encrypt(key.encode("utf-8"), KEY_AAD)).decode("ascii")
    set_setting(conn, KEY_SETTING, stored)
    return key


def _mac(key: str, device_id: str, issued: int) -> str:
    payload = f"dev:v1:{device_id}:{issued}".encode("utf-8")
    return hmac.new(key.encode("utf-8"), payload, hashlib.sha256).hexdigest()


def issue(device_id: str, key: str, now: int | None = None) -> str:
    """Подписанное значение cookie устройства."""
    issued = int(now if now is not None else time.time())
    return f"d1.{device_id}.{issued}.{_mac(key, device_id, issued)}"


def read_cookie(value: str | None, key: str) -> tuple[str, int] | None:
    """Разобрать cookie устройства; чужой идентификатор без подписи не пройдёт."""
    if not value or not key:
        return None
    parts = value.split(".")
    if len(parts) != 4 or parts[0] != "d1":
        return None
    _, device_id, issued_raw, mac_raw = parts
    if len(device_id) != 32 or not all(ch in "0123456789abcdef" for ch in device_id):
        return None
    if not issued_raw.isdigit():
        return None
    issued = int(issued_raw)
    if not hmac.compare_digest(_mac(key, device_id, issued), mac_raw):
        return None
    return device_id, issued


# --- реестр -----------------------------------------------------------------


def _row_to_device(row: sqlite3.Row) -> Device:
    meta: dict[str, Any] = {}
    if row["meta"]:
        try:
            parsed = json.loads(row["meta"])
            if isinstance(parsed, dict):
                meta = parsed
        except ValueError:
            meta = {}
    return Device(
        id=row["id"],
        first_seen=row["first_seen"],
        last_seen=row["last_seen"],
        last_ip=row["last_ip"] or "",
        user_agent=row["user_agent"] or "",
        meta=meta,
        role=row["role"] or ROLE_GUEST,
        blocked=bool(row["blocked"]),
        blocked_at=row["blocked_at"],
        last_path=row["last_path"] or "",
        login_count=int(row["login_count"] or 0),
        seen_login=bool(row["seen_login"]),
    )


def touch(
    conn: sqlite3.Connection,
    device_id: str,
    *,
    ip: str = "",
    ua: str = "",
    path: str = "",
    login: bool = False,
    seen_login: bool = False,
    now: float | None = None,
) -> None:
    """Записать активность устройства: первый вход, адрес, браузер, страницу."""
    stamp = float(now if now is not None else time.time())
    conn.execute(
        """INSERT INTO panel_devices(
               id, first_seen, last_seen, last_ip, user_agent, last_path,
               login_count, seen_login
           ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
           ON CONFLICT(id) DO UPDATE SET
               last_seen = excluded.last_seen,
               last_ip = CASE WHEN excluded.last_ip <> '' THEN excluded.last_ip ELSE last_ip END,
               user_agent = CASE WHEN excluded.user_agent <> '' THEN excluded.user_agent ELSE user_agent END,
               last_path = CASE WHEN excluded.last_path <> '' THEN excluded.last_path ELSE last_path END,
               login_count = login_count + excluded.login_count,
               seen_login = MAX(seen_login, excluded.seen_login)""",
        (device_id, stamp, stamp, (ip or "")[:64], (ua or "")[:400], (path or "")[:120],
         int(bool(login)), int(bool(seen_login))),
    )
    conn.commit()


def set_meta(conn: sqlite3.Connection, device_id: str, meta: dict[str, Any]) -> None:
    """Сохранить мета браузера; всё незнакомое и слишком длинное отбрасывается."""
    clean: dict[str, Any] = {}
    for key in META_KEYS:
        value = meta.get(key)
        if value is None:
            continue
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            clean[key] = value
        elif isinstance(value, str):
            text = value.strip()[:120]
            if text:
                clean[key] = text
        elif isinstance(value, list):
            items = [str(item)[:40] for item in value[:8]]
            if items:
                clean[key] = items
    payload = json.dumps(clean, ensure_ascii=False)
    if len(payload.encode("utf-8")) > META_MAX_BYTES:
        return
    conn.execute("UPDATE panel_devices SET meta = ? WHERE id = ?", (payload, device_id))
    conn.commit()


def get(conn: sqlite3.Connection, device_id: str | None) -> Device | None:
    """Устройство по идентификатору."""
    if not device_id:
        return None
    row = conn.execute("SELECT * FROM panel_devices WHERE id = ?", (device_id,)).fetchone()
    return _row_to_device(row) if row else None


def list_devices(conn: sqlite3.Connection) -> list[Device]:
    """Все устройства: сначала активные, затем заблокированные."""
    rows = conn.execute(
        "SELECT * FROM panel_devices ORDER BY blocked ASC, last_seen DESC"
    ).fetchall()
    return [_row_to_device(row) for row in rows]


def set_role(conn: sqlite3.Connection, device_id: str, role: str) -> None:
    """Сменить роль устройства."""
    if role not in (ROLE_GUEST, ROLE_ADMIN):
        raise ValueError("unknown role")
    conn.execute("UPDATE panel_devices SET role = ? WHERE id = ?", (role, device_id))
    conn.commit()


def set_blocked(conn: sqlite3.Connection, device_id: str, blocked: bool) -> None:
    """Заблокировать или разблокировать устройство."""
    conn.execute(
        "UPDATE panel_devices SET blocked = ?, blocked_at = ? WHERE id = ?",
        (int(bool(blocked)), time.time() if blocked else None, device_id),
    )
    conn.commit()


def remove(conn: sqlite3.Connection, device_id: str) -> None:
    """Удалить запись устройства вместе с его уведомлениями."""
    conn.execute("DELETE FROM panel_notices WHERE device_id = ?", (device_id,))
    conn.execute("DELETE FROM panel_devices WHERE id = ?", (device_id,))
    conn.commit()


def owner_id(conn: sqlite3.Connection) -> str | None:
    """Идентификатор главного устройства, если он уже выбран."""
    return get_setting(conn, OWNER_SETTING) or None


def set_owner(conn: sqlite3.Connection, device_id: str | None) -> None:
    """Записать главного устройства."""
    set_setting(conn, OWNER_SETTING, device_id or "")


# --- уведомления ------------------------------------------------------------


def queue_notice(conn: sqlite3.Connection, device_id: str, text: str) -> int | None:
    """Положить уведомление в очередь устройства; пустое и слишком длинное — нет."""
    clean = " ".join((text or "").split())[:NOTICE_MAX]
    if not clean:
        return None
    now = time.time()
    conn.execute("DELETE FROM panel_notices WHERE expires_at < ?", (now,))
    cursor = conn.execute(
        "INSERT INTO panel_notices(device_id, text, created_at, expires_at) VALUES (?, ?, ?, ?)",
        (device_id, clean, now, now + NOTICE_TTL),
    )
    conn.commit()
    return int(cursor.lastrowid or 0)


def mark_delivered(conn: sqlite3.Connection, notice_id: int | None) -> None:
    """Отметить уведомление доставленным: живому устройству оно уже ушло."""
    if not notice_id:
        return
    conn.execute(
        "UPDATE panel_notices SET delivered_at = ? WHERE id = ?",
        (time.time(), int(notice_id)),
    )
    conn.commit()


def pending_notices(conn: sqlite3.Connection, device_id: str) -> list[dict[str, Any]]:
    """Недоставленные уведомления устройства; помечаются доставленными."""
    now = time.time()
    rows = conn.execute(
        """SELECT id, text FROM panel_notices
           WHERE device_id = ? AND delivered_at IS NULL AND expires_at >= ?
           ORDER BY id""",
        (device_id, now),
    ).fetchall()
    if not rows:
        return []
    conn.executemany(
        "UPDATE panel_notices SET delivered_at = ? WHERE id = ?",
        [(now, int(row["id"])) for row in rows],
    )
    conn.commit()
    return [{"id": int(row["id"]), "text": row["text"]} for row in rows]


# --- присутствие ------------------------------------------------------------


class Hub:
    """Открытые потоки `/events`: кто онлайн и куда слать адресные события."""

    def __init__(self) -> None:
        self._streams: dict[str, list[tuple[asyncio.Queue, asyncio.Event]]] = {}
        self._watchers: set[asyncio.Event] = set()

    def attach(self, device_id: str) -> tuple[asyncio.Queue, asyncio.Event]:
        """Зарегистрировать поток устройства: очередь событий и сигнал пробуждения."""
        queue: asyncio.Queue = asyncio.Queue(maxsize=128)
        signal = asyncio.Event()
        self._streams.setdefault(device_id, []).append((queue, signal))
        self._wake()
        return queue, signal

    def detach(self, device_id: str, queue: asyncio.Queue) -> None:
        """Снять поток устройства."""
        rest = [item for item in self._streams.get(device_id, []) if item[0] is not queue]
        if rest:
            self._streams[device_id] = rest
        else:
            self._streams.pop(device_id, None)
        self._wake()

    def online(self) -> set[str]:
        """Устройства с открытым потоком."""
        return {device for device, streams in self._streams.items() if streams}

    def send(self, device_id: str, event: str, data: dict[str, Any]) -> int:
        """Отправить событие во все потоки устройства."""
        sent = 0
        for queue, signal in list(self._streams.get(device_id, [])):
            try:
                queue.put_nowait((event, data))
            except asyncio.QueueFull:
                continue
            signal.set()
            sent += 1
        return sent

    def broadcast(self) -> None:
        """Разбудить страницы, которые слушают список устройств."""
        self._wake()

    def watch(self) -> asyncio.Event:
        event = asyncio.Event()
        self._watchers.add(event)
        return event

    def unwatch(self, event: asyncio.Event) -> None:
        self._watchers.discard(event)

    def _wake(self) -> None:
        for event in list(self._watchers):
            event.set()


class Registry:
    """Реестр устройств и хаб присутствия в одном объекте для `AppDeps`."""

    def __init__(self, db: Database, vault: Any) -> None:
        self.db = db
        self.vault = vault
        self.hub = Hub()
        self.elected = False
        self._key: str | None = None
        self._touched: dict[str, float] = {}

    @property
    def conn(self) -> sqlite3.Connection:
        return self.db.conn

    @property
    def key(self) -> str:
        if self._key is None:
            self._key = device_key(self.conn, self.vault)
        return self._key

    def identify(self, value: str | None) -> str | None:
        parsed = read_cookie(value, self.key)
        return parsed[0] if parsed else None

    def new_cookie(self) -> tuple[str, str]:
        """Новый идентификатор и подписанное значение cookie."""
        device_id = new_id()
        return device_id, issue(device_id, self.key)

    def device(self, device_id: str | None) -> Device | None:
        return get(self.conn, device_id)

    def record(
        self,
        device_id: str,
        *,
        ip: str = "",
        ua: str = "",
        path: str = "",
        login: bool = False,
        seen_login: bool = False,
        force: bool = False,
    ) -> None:
        """Отметить активность, не чаще раза в `TOUCH_SECONDS` на устройство."""
        now = time.time()
        last = self._touched.get(device_id, 0.0)
        if not force and not login and not seen_login and now - last < TOUCH_SECONDS:
            return
        self._touched[device_id] = now
        touch(self.conn, device_id, ip=ip, ua=ua, path=path, login=login, seen_login=seen_login, now=now)
        if login or seen_login:
            self.hub.broadcast()

    def elect(self, device_id: str | None) -> bool:
        """Первый вход в панель делает устройство главным, если главного нет.

        Назначенный и живой главный сохраняет роль после перезапуска: иначе её
        отбирал тот, кто первым открыл страницу, и настоящие устройства
        оставались админами. Роль в `panel_devices` не трогаем: она остаётся
        той, что назначили руками.
        """
        if self.elected or not device_id:
            return False
        self.elected = True
        if self._owner_alive():
            return False
        set_owner(self.conn, device_id)
        self.hub.broadcast()
        return True

    def _owner_alive(self) -> bool:
        """Главный назначен, его запись на месте и он не заблокирован."""
        owner = owner_id(self.conn)
        if not owner:
            return False
        device = self.device(owner)
        return device is not None and not device.blocked

    def transfer(self, device_id: str) -> None:
        """Передать роль главного другому устройству.

        Прошлый главный сохраняет свою запись роли как есть: если его
        назначали админом — остаётся админом, иначе становится гостем.
        """
        self.elected = True
        set_owner(self.conn, device_id)
        self.hub.broadcast()

    def get_role(
        self,
        device_id: str,
        *,
        loopback: bool = False,
    ) -> str:
        """Роль устройства с учётом блокировки."""
        device = self.device(device_id)
        if device is not None and device.blocked:
            return ROLE_BLOCKED
        owner = owner_id(self.conn)
        if owner and owner == device_id:
            return ROLE_OWNER
        if device is not None and device.role == ROLE_ADMIN:
            return ROLE_ADMIN
        if loopback:
            return ROLE_ADMIN
        return ROLE_GUEST


# --- описание браузера ------------------------------------------------------

_BROWSERS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("Telegram", re.compile(r"Telegram(?:/\S+)?")),
    ("Edge", re.compile(r"Edg(?:A|iOS)?/(\d+)")),
    ("Opera", re.compile(r"(?:OPR|Opera)[/ ](\d+)")),
    ("YaBrowser", re.compile(r"YaBrowser/(\d+)")),
    ("Samsung Internet", re.compile(r"SamsungBrowser/(\d+)")),
    ("Firefox", re.compile(r"(?:Firefox|FxiOS)/(\d+)")),
    ("Chrome", re.compile(r"(?:Chrome|CriOS)/(\d+)")),
    ("Safari", re.compile(r"Version/(\d+)[\d.]* .*Safari")),
)

_SYSTEMS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("Android", re.compile(r"Android (\d+)")),
    ("iOS", re.compile(r"(?:iPhone|iPad).*?OS (\d+)")),
    ("Windows", re.compile(r"Windows NT ([\d.]+)")),
    ("macOS", re.compile(r"Mac OS X (\d+)")),
    ("ChromeOS", re.compile(r"CrOS \w+ (\d+)")),
    ("Linux", re.compile(r"Linux")),
)

_MODELS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("iPhone", re.compile(r"iPhone")),
    ("iPad", re.compile(r"iPad")),
    ("Pixel", re.compile(r"Pixel [0-9A-Za-z ]{1,12}")),
    ("Samsung", re.compile(r"(SM-[A-Z0-9]{3,12})")),
    ("Huawei", re.compile(r"((?:ANE|ELE|VOG|JNY|ELS)-[A-Z0-9]{2,8})")),
)


def parse_ua(user_agent: str) -> dict[str, str]:
    """Короткое описание браузера и системы: `Chrome 131`, `Windows`, `iPhone`."""
    ua = (user_agent or "").strip()
    if not ua:
        return {}
    result: dict[str, str] = {}
    for title, pattern in _BROWSERS:
        found = pattern.search(ua)
        if not found:
            continue
        version = found.group(1) if found.groups() else ""
        result["browser"] = f"{title} {version}".strip()
        break
    for title, pattern in _SYSTEMS:
        found = pattern.search(ua)
        if not found:
            continue
        version = found.group(1) if found.groups() else ""
        result["os"] = f"{title} {version}".strip()
        break
    for title, pattern in _MODELS:
        found = pattern.search(ua)
        if found:
            result["model"] = found.group(0).strip()
            break
    if any(marker in ua for marker in ("iPad", "Tablet")) or re.search(r"Android(?!.*Mobile)", ua):
        result["type"] = "планшет"
    elif any(marker in ua for marker in ("iPhone", "Mobile", "Android")):
        result["type"] = "телефон"
    else:
        result["type"] = "компьютер"
    return result


def label(device: Device) -> str:
    """Подпись устройства для списка."""
    parsed = parse_ua(device.user_agent)
    meta = device.meta or {}
    browser = parsed.get("browser") or meta.get("browser") or "Неизвестный браузер"
    system = parsed.get("os") or meta.get("platform") or ""
    model = parsed.get("model") or meta.get("model") or ""
    parts = [part for part in (browser, system, model) if part]
    return " · ".join(parts)
