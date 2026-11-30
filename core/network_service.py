"""Текущие настройки сети: хранение в базе, разбор формы и preflight.

Значения из `.env` остаются стартовым значением, а панель может заменить
режим без перезапуска: каждая новая сессия Telethon берёт актуальный
`connection_kwargs`. Секрет прокси в журнал не попадает.
"""

from __future__ import annotations

import asyncio
import sqlite3

from core.db import Database, get_setting, set_setting
from core.errors import ConflictError
from core.events import log_event
from core.network import (
    MODE_DIRECT,
    MODE_MTPROXY,
    MODE_SOCKS5,
    MODE_TUN0,
    MODES,
    ProxyConfig,
    connection_kwargs,
    parse_proxy_url,
    parse_socks5,
)
from core.preflight import PreflightResult, preflight

MODE_KEY = "network.mode"
HOST_KEY = "network.host"
PORT_KEY = "network.port"
SECRET_KEY = "network.secret"


def config_for(
    mode: str, link: str = "", current: ProxyConfig | None = None
) -> ProxyConfig:
    """Собрать конфиг из полей формы.

    Args:
        mode: `direct`, `tun0`, `mtproxy` или `socks5`.
        link: Ссылка `tg://proxy?...` для MTProxy или `host:port` для SOCKS5.
        current: Текущий конфиг; пустая ссылка сохраняет его, если режим тот же.

    Returns:
        Новый проверенный конфиг.

    Raises:
        ConflictError: Неизвестный режим или некорректная ссылка.
    """
    value = (mode or "").strip().lower()
    if value == "vpn":
        value = MODE_SOCKS5
    if value == MODE_DIRECT:
        return ProxyConfig(MODE_DIRECT)
    if value == MODE_TUN0:
        return ProxyConfig(MODE_TUN0)
    if value == MODE_MTPROXY:
        if not link.strip() and current is not None and current.mode == MODE_MTPROXY:
            return current
        return parse_proxy_url(link)
    if value == MODE_SOCKS5:
        if not link.strip() and current is not None and current.mode == MODE_SOCKS5:
            return current
        return parse_socks5(link)
    raise ConflictError("режим сети: direct, tun0, mtproxy или socks5")


class NetworkService:
    """Актуальный сетевой режим и проверка соединения по кнопке."""

    def __init__(self, db: Database, default: ProxyConfig) -> None:
        self._db = db
        self._config = _load(db.conn) or default
        self._last_check: PreflightResult | None = None
        self._check_lock = asyncio.Lock()

    @property
    def config(self) -> ProxyConfig:
        """Текущий режим для новых подключений."""
        return self._config

    @property
    def last_check(self) -> PreflightResult | None:
        """Последний результат preflight в этом процессе."""
        return self._last_check

    def update(self, mode: str, link: str = "") -> ProxyConfig:
        """Проверить, сохранить и применить новый режим.

        Raises:
            ConflictError: Режим или ссылка некорректны.
        """
        cfg = config_for(mode, link, self._config)
        _save(self._db.conn, cfg)
        self._config = cfg
        self._last_check = None
        return cfg

    def connection_kwargs(self) -> dict:
        """Параметры Telethon для текущего режима."""
        return connection_kwargs(self._config)

    async def check(self) -> PreflightResult:
        """Проверить соединение, не запуская две проверки одновременно.

        Если режим сменили во время проверки, её результат не сохраняется:
        иначе на обзоре оказался бы устаревший статус.
        """
        async with self._check_lock:
            cfg = self._config
            result = await preflight(cfg)
            if cfg == self._config:
                self._last_check = result
            log_event(
                self._db.conn, "info" if result.ok else "warn", "network_checked",
                mode=result.mode, ok=result.ok, seconds=result.seconds,
            )
            return result


def _load(conn: sqlite3.Connection) -> ProxyConfig | None:
    """Прочитать сохранённый режим, переживая повреждённые значения."""
    mode = (get_setting(conn, MODE_KEY) or "").strip().lower()
    if mode not in MODES:
        return None
    if mode == MODE_DIRECT:
        return ProxyConfig(MODE_DIRECT)
    if mode == MODE_TUN0:
        return ProxyConfig(MODE_TUN0)

    host = get_setting(conn, HOST_KEY) or ""
    secret = get_setting(conn, SECRET_KEY) or ""
    try:
        port = int(get_setting(conn, PORT_KEY) or 0)
    except ValueError:
        return None
    if not host or not port:
        return None
    if mode == MODE_MTPROXY and not secret:
        return None
    return ProxyConfig(mode=mode, host=host, port=port, secret=secret)


def _save(conn: sqlite3.Connection, cfg: ProxyConfig) -> None:
    """Записать режим в settings, очистив поля чужих режимов."""
    set_setting(conn, MODE_KEY, cfg.mode)
    if cfg.mode in {MODE_MTPROXY, MODE_SOCKS5}:
        set_setting(conn, HOST_KEY, cfg.host)
        set_setting(conn, PORT_KEY, str(cfg.port))
        set_setting(conn, SECRET_KEY, cfg.secret)
        return
    set_setting(conn, HOST_KEY, "")
    set_setting(conn, PORT_KEY, "0")
    set_setting(conn, SECRET_KEY, "")
