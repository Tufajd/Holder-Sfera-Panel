"""Сетевые настройки: разбор формы, сохранение и preflight."""

from __future__ import annotations

import asyncio
import socket

import pytest

from core.errors import ConflictError
from core.network import MODE_DIRECT, MODE_MTPROXY, MODE_SOCKS5, MODE_TUN0, ProxyConfig
from core.network_service import NetworkService, config_for
from core.preflight import Check, PreflightResult, tun0_present

SECRET = "0123456789abcdef0123456789abcdef"
LINK = f"tg://proxy?server=127.0.0.1&port=1080&secret=dd{SECRET}"


def test_direct_and_tun0_need_no_link():
    assert config_for("direct").mode == MODE_DIRECT
    assert config_for("tun0").mode == MODE_TUN0


def test_mtproxy_link_parsed_without_prefix():
    cfg = config_for("mtproxy", LINK)
    assert cfg.mode == MODE_MTPROXY
    assert (cfg.host, cfg.port, cfg.secret) == ("127.0.0.1", 1080, SECRET)


def test_socks5_link_parsed():
    cfg = config_for("socks5", "127.0.0.1:9050")
    assert cfg.mode == MODE_SOCKS5
    assert (cfg.host, cfg.port) == ("127.0.0.1", 9050)


def test_blank_link_keeps_current_proxy():
    current = ProxyConfig(MODE_MTPROXY, "127.0.0.1", 1080, SECRET)
    assert config_for("mtproxy", "", current) is current


def test_blank_link_without_current_is_rejected():
    with pytest.raises(ConflictError):
        config_for("mtproxy", "")


def test_unknown_mode_is_rejected():
    with pytest.raises(ConflictError, match="режим"):
        config_for("carrier-pigeon")


def test_service_persists_and_reloads(db):
    service = NetworkService(db, ProxyConfig(MODE_DIRECT))
    service.update("tun0")

    again = NetworkService(db, ProxyConfig(MODE_DIRECT))

    assert again.config.mode == MODE_TUN0


def test_service_persists_mtproxy_secret(db):
    service = NetworkService(db, ProxyConfig(MODE_DIRECT))
    service.update("mtproxy", LINK)

    again = NetworkService(db, ProxyConfig(MODE_DIRECT))

    assert again.config.mode == MODE_MTPROXY
    assert again.config.secret == SECRET


def test_update_resets_last_check(db):
    service = NetworkService(db, ProxyConfig(MODE_DIRECT))
    service._last_check = PreflightResult(True, "direct", ())  # noqa: SLF001
    service.update("tun0")
    assert service.last_check is None


def test_check_stores_result_and_logs_mode(db, monkeypatch):
    from core import network_service

    service = NetworkService(db, ProxyConfig(MODE_MTPROXY, "127.0.0.1", 1080, SECRET))

    async def fake_preflight(cfg, **kwargs):
        assert cfg.secret == SECRET
        return PreflightResult(
            False, cfg.mode, (Check("MTProto", False, "boom"),),
            recommendation="проверьте secret", seconds=0.1,
        )

    monkeypatch.setattr(network_service, "preflight", fake_preflight)
    result = asyncio.run(service.check())

    assert result.ok is False
    assert service.last_check is result
    row = db.conn.execute(
        "SELECT event, meta FROM logs ORDER BY id DESC LIMIT 1"
    ).fetchone()
    assert row["event"] == "network_checked"
    assert SECRET not in row["meta"]


def test_check_does_not_store_stale_result_after_mode_change(db, monkeypatch):
    from core import network_service

    service = NetworkService(db, ProxyConfig(MODE_DIRECT))

    async def fake_preflight(cfg, **kwargs):
        service.update("tun0")
        return PreflightResult(True, cfg.mode, ())

    monkeypatch.setattr(network_service, "preflight", fake_preflight)
    asyncio.run(service.check())

    assert service.last_check is None


def test_tun0_present_uses_interfaces(monkeypatch):
    monkeypatch.setattr(
        socket, "if_nameindex",
        lambda: [(1, "lo"), (2, "tun0")],
    )
    assert tun0_present() is True

    monkeypatch.setattr(socket, "if_nameindex", lambda: [(1, "lo")])
    assert tun0_present() is False


def test_tun0_check_recommends_vpn(monkeypatch):
    from types import SimpleNamespace

    from core import preflight

    async def fake_resolve(timeout):
        return Check("DNS api.telegram.org", True, "ok")

    monkeypatch.setattr(preflight, "tun0_present", lambda: False)
    monkeypatch.setattr(
        preflight.netdiag, "snapshot",
        lambda: SimpleNamespace(
            tun0=preflight.netdiag.TUN_ABSENT, interfaces=(), sources=(),
            default_iface=None, route_ip=None, route_iface=None,
        ),
    )
    monkeypatch.setattr(
        preflight, "_tcp",
        lambda host, port, timeout: Check(f"TCP {host}:{port}", True, "ok"),
    )
    monkeypatch.setattr(preflight, "_resolve", fake_resolve)

    async def fake_handshake(cfg, timeout):
        return Check("MTProto", True, "ok")

    monkeypatch.setattr(preflight, "_handshake", fake_handshake)
    result = __import__("asyncio").run(
        preflight.preflight(ProxyConfig(MODE_TUN0))
    )

    assert result.ok is False
    assert "tun0" in (result.recommendation or "")


def test_dns_check_reports_addresses(monkeypatch):
    from core import preflight

    monkeypatch.setattr(
        socket, "getaddrinfo",
        lambda *args, **kwargs: [(2, 1, 6, "", ("1.2.3.4", 443))],
    )
    check = __import__("asyncio").run(preflight._resolve(1.0))  # noqa: SLF001
    assert check.ok is True
    assert "1" in check.detail


def test_link_value_hides_mtproxy_secret():
    from web.routes.settings import _link_value

    cfg = ProxyConfig(MODE_MTPROXY, "127.0.0.1", 1080, SECRET)
    assert _link_value(cfg) == ""
    assert _link_value(ProxyConfig(MODE_SOCKS5, "127.0.0.1", 9050)) == "127.0.0.1:9050"
