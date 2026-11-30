"""Диагностика сети, tun0 без ложных отказов и локальный тестовый SOCKS5."""

from __future__ import annotations

import asyncio
import socket

import pytest

from core import netdiag, preflight
from core.network import MODE_TUN0, ProxyConfig, parse_socks5
from tools import fake_socks5


def _snap(**kw):
    base = dict(interfaces=(), sources=(), default_iface=None, route_ip=None,
                route_iface=None, tun0=netdiag.TUN_UNKNOWN)
    base.update(kw)
    return netdiag.NetSnapshot(**base)


def test_tun0_state_variants():
    tun = netdiag.Iface("tun0", "10.8.0.2", True)
    wlan = netdiag.Iface("wlan0", "192.168.1.5", True)
    wg = netdiag.Iface("wg0", "10.6.0.2", True)
    assert netdiag._tun0_state(_snap(interfaces=(wlan, tun), sources=("x",))) == "present"
    assert netdiag._tun0_state(_snap(interfaces=(wlan, wg), sources=("x",))) == "alias"
    assert netdiag._tun0_state(_snap(interfaces=(wlan,), sources=("x",))) == "absent"
    # Android: список интерфейсов недоступен — не объявляем VPN выключенным
    assert netdiag._tun0_state(_snap()) == "unknown"


def test_snapshot_never_raises_and_has_loopback():
    snap = netdiag.snapshot()
    assert snap.tun0 in {"present", "alias", "absent", "unknown"}
    assert netdiag.describe_route(snap)


def test_tun0_check_passes_when_interfaces_unreadable(monkeypatch):
    monkeypatch.setattr(preflight, "tun0_present", lambda: False)
    monkeypatch.setattr(netdiag, "snapshot", lambda: _snap(route_ip="10.8.0.2"))
    first = preflight._tun0_checks()[0]
    assert first.title == "Интерфейс tun0" and first.ok


def test_tun0_check_accepts_vpn_under_other_name(monkeypatch):
    wg = netdiag.Iface("wg0", "10.6.0.2", True)
    monkeypatch.setattr(preflight, "tun0_present", lambda: False)
    monkeypatch.setattr(
        netdiag, "snapshot",
        lambda: _snap(interfaces=(wg,), sources=("x",), tun0=netdiag.TUN_ALIAS, route_iface="wg0"),
    )
    checks = preflight._tun0_checks()
    assert checks[0].ok and "wg0" in checks[0].detail


def test_tun0_check_fails_only_when_really_absent(monkeypatch):
    monkeypatch.setattr(preflight, "tun0_present", lambda: False)
    monkeypatch.setattr(
        netdiag, "snapshot",
        lambda: _snap(interfaces=(netdiag.Iface("wlan0", "1.1.1.1", True),),
                      sources=("x",), tun0=netdiag.TUN_ABSENT),
    )
    assert not preflight._tun0_checks()[0].ok


def test_route_check_is_informational():
    from core.preflight import Check
    checks = [Check("DNS x", False, ""), Check("Маршрут до Telegram", False, ""),
              Check("TCP", True, "")]
    assert [c.title for c in preflight._required(checks)] == ["TCP"]


@pytest.mark.asyncio
async def test_fake_socks5_accepts_connect_in_dry_mode():
    seen: list[str] = []
    server = await fake_socks5.serve("127.0.0.1", 0, True, seen.append)
    port = server.sockets[0].getsockname()[1]
    assert parse_socks5(f"127.0.0.1:{port}").port == port
    reader, writer = await asyncio.open_connection("127.0.0.1", port)
    writer.write(b"\x05\x01\x00")
    assert await reader.readexactly(2) == b"\x05\x00"
    writer.write(b"\x05\x01\x00\x03" + bytes([11]) + b"example.com" + (443).to_bytes(2, "big"))
    assert (await reader.readexactly(10))[:2] == b"\x05\x00"
    writer.close()
    server.close()
    await server.wait_closed()
    assert seen == ["CONNECT example.com:443"]


@pytest.mark.asyncio
async def test_preflight_tcp_step_sees_local_proxy():
    server = await fake_socks5.serve("127.0.0.1", 0, True, lambda _: None)
    port = server.sockets[0].getsockname()[1]
    check = await asyncio.to_thread(preflight._tcp, "127.0.0.1", port, 2.0)
    assert check.ok
    server.close()
    await server.wait_closed()
    closed = await asyncio.to_thread(preflight._tcp, "127.0.0.1", port, 1.0)
    assert not closed.ok


def test_netdiag_works_without_fcntl_like_on_windows(monkeypatch):
    import importlib
    import sys
    monkeypatch.setitem(sys.modules, "fcntl", None)
    module = importlib.reload(netdiag)
    try:
        assert module.fcntl is None
        assert module.ipv4_of("tun0") is None and module.is_up("tun0") is None
        assert module.snapshot().tun0 in {"present", "alias", "absent", "unknown"}
    finally:
        monkeypatch.undo()
        importlib.reload(netdiag)
