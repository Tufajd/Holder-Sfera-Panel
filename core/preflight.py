"""Preflight-проверка сети по ТЗ, раздел 4.3.

Проверяем не только DNS, но и настоящий MTProto-транспорт: TCP до
выбранного endpoint и DH-хендшейк Telethon. Для tun0 дополнительно
требуется интерфейс `tun0`; для прокси — доступный порт на localhost.
Результат показывается при старте панели (в фоне) и по кнопке.
"""

from __future__ import annotations

import asyncio
import socket
from contextlib import suppress
from dataclasses import dataclass
from time import monotonic

from core import netdiag
from core.network import (
    MODE_DIRECT,
    MODE_MTPROXY,
    MODE_SOCKS5,
    MODE_TUN0,
    ProxyConfig,
    connection_kwargs,
)

DNS_HOST = "api.telegram.org"
DC_IP = "149.154.167.51"
DC_PORT = 443
DEFAULT_TIMEOUT = 8.0


@dataclass(frozen=True)
class Check:
    """Один шаг preflight."""

    title: str
    ok: bool
    detail: str


@dataclass(frozen=True)
class PreflightResult:
    """Итог проверки: шаги, вердикт и рекомендация."""

    ok: bool
    mode: str
    checks: tuple[Check, ...]
    recommendation: str | None = None
    seconds: float = 0.0


def tun0_present() -> bool:
    """Есть ли в системе сетевой интерфейс `tun0`."""
    try:
        names = {name for _, name in socket.if_nameindex()}
    except OSError:
        names = set()
    return "tun0" in names


def _endpoint(cfg: ProxyConfig) -> tuple[str, int, str]:
    """Что проверять по TCP: прокси или сервер Telegram."""
    if cfg.mode in {MODE_MTPROXY, MODE_SOCKS5}:
        return cfg.host, cfg.port, f"Прокси {cfg.host}:{cfg.port}"
    return DC_IP, DC_PORT, f"Сервер Telegram {DC_IP}:{DC_PORT}"


def _tcp(host: str, port: int, timeout: float) -> Check:
    """Открыть и сразу закрыть TCP-соединение."""
    started = monotonic()
    try:
        with socket.create_connection((host, port), timeout=timeout):
            pass
    except OSError as exc:
        return Check(
            f"TCP {host}:{port}", False,
            f"{type(exc).__name__}: {exc}",
        )
    return Check(f"TCP {host}:{port}", True, f"{monotonic() - started:.1f} с")


def _lookup() -> list[tuple]:
    """Разрешить домен Telegram в отдельном потоке."""
    return socket.getaddrinfo(DNS_HOST, 443, type=socket.SOCK_STREAM)


async def _resolve(timeout: float) -> Check:
    """Разрешить домен Telegram (информационно, не блокирует прокси)."""
    try:
        infos = await asyncio.wait_for(asyncio.to_thread(_lookup), timeout=timeout)
    except TimeoutError:
        return Check(f"DNS {DNS_HOST}", False, f"таймаут {timeout:.0f} с")
    except OSError as exc:
        return Check(f"DNS {DNS_HOST}", False, f"{type(exc).__name__}: {exc}")
    return Check(f"DNS {DNS_HOST}", True, f"адресов: {len(infos)}")


async def _handshake(cfg: ProxyConfig, timeout: float) -> Check:
    """Поднять настоящий MTProto-транспорт без авторизации."""
    from telethon import TelegramClient
    from telethon.sessions import StringSession

    client = TelegramClient(
        StringSession(),
        1,
        "0" * 32,
        timeout=timeout,  # type: ignore[arg-type]
        connection_retries=1,
        request_retries=1,
        **connection_kwargs(cfg),
    )
    try:
        await asyncio.wait_for(client.connect(), timeout=timeout)
        dc = getattr(client.session, "dc_id", None)
        return Check("MTProto", True, f"DC {dc}" if dc else "транспорт поднят")
    except TimeoutError:
        return Check("MTProto", False, f"таймаут {timeout:.0f} с")
    except Exception as exc:  # noqa: BLE001 — граница с Telethon
        return Check("MTProto", False, type(exc).__name__)
    finally:
        with suppress(Exception):
            await client.disconnect()  # type: ignore[misc]


async def preflight(
    cfg: ProxyConfig, *, timeout: float = DEFAULT_TIMEOUT
) -> PreflightResult:
    """Проверить DNS, интерфейс, TCP и MTProto для выбранного режима.

    Args:
        cfg: Текущий сетевой режим.
        timeout: Предел на один сетевой шаг, секунды.

    Returns:
        Итог с шагами и рекомендацией.
    """
    started = monotonic()
    checks: list[Check] = []

    if cfg.mode == MODE_TUN0:
        checks.extend(await asyncio.to_thread(_tun0_checks))

    checks.append(await _resolve(timeout))
    host, port, title = _endpoint(cfg)
    tcp = _tcp(host, port, timeout)
    checks.append(Check(title, tcp.ok, tcp.detail))

    if tcp.ok:
        checks.append(await _handshake(cfg, timeout))

    ok = all(check.ok for check in _required(checks))
    return PreflightResult(
        ok=ok,
        mode=cfg.mode,
        checks=tuple(checks),
        recommendation=None if ok else recommend(cfg, checks),
        seconds=round(monotonic() - started, 1),
    )


def _tun0_checks() -> list[Check]:
    """Проверить `tun0` так, чтобы Android без доступа к netlink не давал ложный отказ.

    Если интерфейсы перечислить нельзя, вывод делают шаги TCP и MTProto:
    они проходят только когда трафик реально идёт через VPN.
    """
    if tun0_present():
        return [Check("Интерфейс tun0", True, "найден")]
    snap = netdiag.snapshot()
    route = Check("Маршрут до Telegram", True, netdiag.describe_route(snap))
    if snap.tun0 == netdiag.TUN_ALIAS:
        name = snap.vpn_name or snap.route_iface or "vpn"
        return [Check("Интерфейс tun0", True, f"VPN найден как {name}"), route]
    if snap.tun0 == netdiag.TUN_UNKNOWN:
        detail = "список интерфейсов недоступен, решают TCP и MTProto"
        return [Check("Интерфейс tun0", True, detail), route]
    return [Check("Интерфейс tun0", False, "не найден: VPN выключен"), route]


def _required(checks: list[Check]) -> list[Check]:
    """DNS не обязателен для прокси, остальные шаги обязательны."""
    return [
        check for check in checks
        if not check.title.startswith(("DNS", "Маршрут"))
    ]


def recommend(cfg: ProxyConfig, checks: list[Check]) -> str:
    """Короткая подсказка по первому проваленному шагу."""
    failed = [check for check in checks if not check.ok]
    if not failed:
        return ""
    titles = {check.title for check in failed}
    if "Интерфейс tun0" in titles:
        return "Включите VPN с интерфейсом tun0 или выберите другой режим."
    if cfg.mode == MODE_SOCKS5 and any("Прокси" in title for title in titles):
        return "Запустите SOCKS5-прокси и проверьте адрес host:port."
    if cfg.mode == MODE_MTPROXY and any("Прокси" in title for title in titles):
        return "Запустите приложение MTProto-прокси и проверьте порт из ссылки."
    if any("Прокси" in title for title in titles):
        return "Проверьте адрес и порт прокси, затем повторите проверку."
    if "MTProto" in titles:
        return "Соединение есть, но MTProto не поднялся: проверьте secret и режим."
    if cfg.mode == MODE_DIRECT:
        return "Прямой доступ не работает: включите VPN (tun0) или локальный прокси."
    return "Проверьте интернет и настройки сети, затем повторите проверку."
