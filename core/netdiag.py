"""Диагностика сетевых интерфейсов и маршрута без прав root и без netlink.

На Android (Termux) `socket.if_nameindex()` часто падает: системе запрещён
netlink. Из-за этого панель считала, что `tun0` нет, хотя VPN включён.
Здесь интерфейсы собираются из нескольких источников, а наличие `tun0`
дополнительно проверяется прямым ioctl. Заодно определяется, через какой
интерфейс система пустит трафик до Telegram. Базы данных модуль не касается.
"""

from __future__ import annotations

import os
import socket
import struct
from dataclasses import dataclass

try:  # Windows и часть сборок Python без fcntl: интерфейсы тогда определяются без ioctl
    import fcntl
except ImportError:  # pragma: no cover — зависит от платформы
    fcntl = None  # type: ignore[assignment]

PROBE_IP = "149.154.167.51"
PROBE_PORT = 443
SIOCGIFFLAGS = 0x8913
SIOCGIFADDR = 0x8915
IFF_UP = 0x1
VPN_PREFIXES = ("tun", "tap", "wg", "ppp", "ipsec", "utun")
CANDIDATES = ("tun0", "tun1", "tun2", "wg0", "ppp0", "tap0")

TUN_PRESENT = "present"
TUN_ALIAS = "alias"
TUN_ABSENT = "absent"
TUN_UNKNOWN = "unknown"


@dataclass(frozen=True)
class Iface:
    """Один сетевой интерфейс."""

    name: str
    ipv4: str | None
    up: bool | None

    @property
    def is_vpn(self) -> bool:
        """Похоже ли имя на VPN-туннель."""
        return self.name.startswith(VPN_PREFIXES)


@dataclass(frozen=True)
class NetSnapshot:
    """Состояние сети на момент вызова.

    Attributes:
        interfaces: Найденные интерфейсы.
        sources: Какие способы перечисления сработали.
        default_iface: Интерфейс маршрута по умолчанию (из /proc/net/route).
        route_ip: Локальный адрес, который система выберет для пути до Telegram.
        route_iface: Интерфейс с этим адресом.
        tun0: `present`, `alias` (VPN под другим именем), `absent` или `unknown`.
    """

    interfaces: tuple[Iface, ...]
    sources: tuple[str, ...]
    default_iface: str | None
    route_ip: str | None
    route_iface: str | None
    tun0: str

    @property
    def vpn_name(self) -> str | None:
        """Имя VPN-интерфейса, если он есть."""
        for item in self.interfaces:
            if item.name == "tun0":
                return item.name
        for item in self.interfaces:
            if item.is_vpn and item.up is not False:
                return item.name
        return None


def _ioctl(name: str, request: int) -> bytes:
    """Запросить у ядра данные об интерфейсе по имени."""
    if fcntl is None:
        raise OSError("ioctl недоступен на этой платформе")
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        return fcntl.ioctl(sock.fileno(), request, struct.pack("256s", name.encode()[:15]))


def ipv4_of(name: str) -> str | None:
    """IPv4-адрес интерфейса или None."""
    try:
        return socket.inet_ntoa(_ioctl(name, SIOCGIFADDR)[20:24])
    except OSError:
        return None


def is_up(name: str) -> bool | None:
    """Поднят ли интерфейс; None, если такого интерфейса нет или он недоступен."""
    try:
        flags = struct.unpack("H", _ioctl(name, SIOCGIFFLAGS)[16:18])[0]
    except OSError:
        return None
    return bool(flags & IFF_UP)


def _listed() -> tuple[set[str], list[str]]:
    """Имена интерфейсов из всех доступных источников."""
    names: set[str] = set()
    sources: list[str] = []
    try:
        found = {name for _, name in socket.if_nameindex()}
    except OSError:
        found = set()
    if found:
        names |= found
        sources.append("if_nameindex")
    try:
        found = set(os.listdir("/sys/class/net"))
    except OSError:
        found = set()
    if found:
        names |= found
        sources.append("/sys/class/net")
    try:
        with open("/proc/net/dev", encoding="utf-8") as handle:
            lines = handle.read().splitlines()[2:]
        found = {line.split(":", 1)[0].strip() for line in lines if ":" in line}
    except OSError:
        found = set()
    if found:
        names |= found
        sources.append("/proc/net/dev")
    return names, sources


def default_iface() -> str | None:
    """Интерфейс маршрута по умолчанию по таблице /proc/net/route."""
    try:
        with open("/proc/net/route", encoding="utf-8") as handle:
            rows = handle.read().splitlines()[1:]
    except OSError:
        return None
    for row in rows:
        parts = row.split()
        if len(parts) > 2 and parts[1] == "00000000" and int(parts[3], 16) & 0x1:
            return parts[0]
    return None


def route_ip(dst: str = PROBE_IP) -> str | None:
    """Локальный адрес, выбранный системой для пути до `dst`; пакеты не уходят."""
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
            sock.connect((dst, PROBE_PORT))
            return sock.getsockname()[0]
    except OSError:
        return None


def snapshot(dst: str = PROBE_IP) -> NetSnapshot:
    """Собрать интерфейсы, маршрут и вывод про `tun0`."""
    names, sources = _listed()
    probed = {name for name in CANDIDATES if is_up(name) is not None}
    if probed - names:
        sources.append("ioctl")
    names |= probed
    interfaces = tuple(Iface(name, ipv4_of(name), is_up(name)) for name in sorted(names))
    address = route_ip(dst)
    via = next((item.name for item in interfaces if address and item.ipv4 == address), None)
    gateway = default_iface()
    result = NetSnapshot(interfaces, tuple(sources), gateway, address, via, TUN_UNKNOWN)
    return NetSnapshot(
        interfaces, tuple(sources), gateway, address, via, _tun0_state(result)
    )


def _tun0_state(snap: NetSnapshot) -> str:
    """Вывод про `tun0`: есть, есть под другим именем, нет или не определить."""
    if any(item.name == "tun0" for item in snap.interfaces):
        return TUN_PRESENT
    if snap.vpn_name or (snap.route_iface or "").startswith(VPN_PREFIXES):
        return TUN_ALIAS
    if not snap.sources:
        return TUN_UNKNOWN
    return TUN_ABSENT


def describe_route(snap: NetSnapshot) -> str:
    """Короткая строка про путь до Telegram для интерфейса настроек."""
    if snap.route_ip is None:
        return "маршрут до Telegram определить не удалось (нет сети)"
    where = snap.route_iface or snap.default_iface or "интерфейс неизвестен"
    return f"через {where} ({snap.route_ip})"
