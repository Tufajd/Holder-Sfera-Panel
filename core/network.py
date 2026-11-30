"""Сетевые режимы: прямой, SOCKS5 (VPN-клиент), MTProxy.

Разбор `tg://proxy`-ссылки и сборка параметров для Telethon. Preflight
проверяет настоящий MTProto-транспорт (DH-хендшейк), а не доступность
`api.telegram.org` — этим занимается `proxytest.py`.
"""

from __future__ import annotations

from dataclasses import dataclass
from urllib.parse import parse_qs, urlparse

from core.errors import ConflictError

MODE_DIRECT = "direct"
MODE_TUN0 = "tun0"
MODE_SOCKS5 = "socks5"
MODE_MTPROXY = "mtproxy"
MODES = {MODE_DIRECT, MODE_TUN0, MODE_SOCKS5, MODE_MTPROXY}

SECRET_HEX_LEN = 32
MIN_PORT = 1
MAX_PORT = 65535


@dataclass(frozen=True)
class ProxyConfig:
    """Описание сетевого режима.

    Attributes:
        mode: Один из `MODES`.
        host: Адрес прокси.
        port: Порт прокси.
        secret: MTProxy-секрет из 32 hex-символов без префикса `dd`.
        dc_ip: Принудительный IPv4 одного из дата-центров.
    """

    mode: str = MODE_DIRECT
    host: str = ""
    port: int = 0
    secret: str = ""
    dc_ip: str | None = None

    def label(self) -> str:
        """Короткое описание для интерфейса."""
        if self.mode == MODE_DIRECT:
            return "прямой"
        if self.mode == MODE_TUN0:
            return "через tun0 (VPN)"
        return f"{self.mode} {self.host}:{self.port}"


def _query_of(url: str) -> dict[str, list[str]]:
    """Разобрать query-строку ссылки любого из двух форматов."""
    raw = (url or "").strip()
    if not raw:
        raise ConflictError("пустая ссылка прокси")
    if raw.startswith("tg://"):
        raw = "https://" + raw[len("tg://"):]
    query = parse_qs(urlparse(raw).query)
    if not query:
        raise ConflictError("в ссылке нет параметров")
    return query


def _single(query: dict[str, list[str]], key: str) -> str:
    """Достать обязательное одиночное значение."""
    values = query.get(key) or []
    value = values[0].strip() if values else ""
    if not value:
        raise ConflictError(f"в ссылке нет {key}")
    return value


def _port(raw: str) -> int:
    """Проверить и вернуть номер порта."""
    try:
        port = int(raw)
    except ValueError as exc:
        raise ConflictError("порт прокси не число") from exc
    if not MIN_PORT <= port <= MAX_PORT:
        raise ConflictError("порт вне диапазона")
    return port


def _secret(raw: str) -> str:
    """Привести секрет к 32 hex-символам без префикса."""
    value = raw.strip().lower()
    if value.startswith("ee"):
        raise ConflictError(
            "FakeTLS-секрет (ee) Telethon не поддерживает: нужен dd-секрет или socks5"
        )
    if value.startswith("dd"):
        value = value[len("dd"):]
    if len(value) != SECRET_HEX_LEN:
        raise ConflictError(f"secret должен быть {SECRET_HEX_LEN} hex-символа")
    try:
        bytes.fromhex(value)
    except ValueError as exc:
        raise ConflictError("secret не является hex") from exc
    return value


def parse_proxy_url(url: str) -> ProxyConfig:
    """Разобрать `tg://proxy?...` или `https://t.me/proxy?...`.

    Args:
        url: Ссылка на MTProto-прокси с `server`, `port` и `secret`.

    Returns:
        Готовый конфиг режима MTProxy.

    Raises:
        ConflictError: Ссылка неполная, порт или секрет некорректны.
    """
    query = _query_of(url)
    return ProxyConfig(
        mode=MODE_MTPROXY,
        host=_single(query, "server"),
        port=_port(_single(query, "port")),
        secret=_secret(_single(query, "secret")),
    )


def parse_socks5(value: str) -> ProxyConfig:
    """Разобрать `host:port` или `socks5://host:port`.

    Args:
        value: Адрес локального SOCKS5-прокси.

    Returns:
        Конфиг режима SOCKS5.

    Raises:
        ConflictError: Адрес или порт некорректны.
    """
    raw = (value or "").strip()
    if raw.startswith("socks5://"):
        raw = raw[len("socks5://"):]
    host, _, port_raw = raw.rpartition(":")
    if not host or not port_raw.isdigit():
        raise ConflictError("SOCKS5 задаётся как host:port")
    return ProxyConfig(MODE_SOCKS5, host, _port(port_raw))


def connection_kwargs(cfg: ProxyConfig) -> dict:
    """Собрать именованные аргументы для `TelegramClient`.

    Args:
        cfg: Сетевой режим.

    Returns:
        Словарь с `connection` и, при необходимости, `proxy`.

    Raises:
        ConflictError: Неизвестный режим.
    """
    from telethon.network import ConnectionTcpFull
    from telethon.network.connection import ConnectionTcpMTProxyRandomizedIntermediate

    if cfg.mode == MODE_DIRECT:
        return {"connection": ConnectionTcpFull}
    if cfg.mode == MODE_TUN0:
        return {"connection": ConnectionTcpFull}
    if cfg.mode == MODE_SOCKS5:
        return {"connection": ConnectionTcpFull, "proxy": ("socks5", cfg.host, cfg.port)}
    if cfg.mode == MODE_MTPROXY:
        return {
            "connection": ConnectionTcpMTProxyRandomizedIntermediate,
            "proxy": (cfg.host, cfg.port, cfg.secret),
        }
    raise ConflictError(f"неизвестный сетевой режим: {cfg.mode}")
