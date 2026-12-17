"""Настройки из окружения и лимитер входа."""

from __future__ import annotations

import pytest

from core.config import ConfigError, Settings, settings_from_env
from core.network import MODE_DIRECT, MODE_MTPROXY, MODE_SOCKS5, MODE_TUN0
from web.security import LoginLimiter

BASE = {"HOLDER_PASSWORD": "pw"}


def build(overrides: dict[str, str] | None = None, tmp_path=None) -> Settings:
    env = {**BASE, **(overrides or {})}
    return settings_from_env(tmp_path, environ=env)


def test_defaults(tmp_path):
    settings = build(None, tmp_path)
    assert settings.host == "127.0.0.1"
    assert settings.port == 8081
    assert settings.token_generated is True
    assert settings.token
    assert settings.net.mode == MODE_DIRECT
    assert settings.api_configured is False
    assert settings.local_secret == ""


def test_local_secret_from_env(tmp_path):
    secret = "s" + "x" * 31
    settings = build({"HOLDER_LOCAL_SECRET": f" {secret} "}, tmp_path)
    assert settings.local_secret == secret


def test_trusted_proxies_default_only_with_tunnel_or_explicit(tmp_path):
    assert build(None, tmp_path).trusted_proxies == ()
    assert build({"HOLDER_TUNNELS": "cloudflare"}, tmp_path).trusted_proxies == ("127.0.0.1", "::1")
    assert build({"HOLDER_ALLOWED_HOSTS": "panel.example.com"}, tmp_path).trusted_proxies == ("127.0.0.1", "::1")
    assert build({"HOLDER_TUNNELS": "cloudflare", "TRUSTED_PROXIES": ""}, tmp_path).trusted_proxies == ()
    assert build({"TRUSTED_PROXIES": "10.0.0.1, 10.0.0.0/8"}, tmp_path).trusted_proxies == ("10.0.0.1", "10.0.0.0/8")


def test_announce_masks_token_outside_tty(tmp_path, monkeypatch, capsys):
    import main as holder_main

    settings = build(None, tmp_path)
    monkeypatch.setattr(holder_main, "_interactive_console", lambda: False)
    holder_main._announce(settings)
    out = capsys.readouterr().out
    assert "Токен входа" in out
    assert settings.token not in out
    monkeypatch.setattr(holder_main, "_interactive_console", lambda: True)
    holder_main._announce(settings)
    assert settings.token in capsys.readouterr().out


def test_token_is_new_on_every_launch_and_env_token_is_ignored(tmp_path):
    first = build({"HOLDER_TOKEN": "abc", "TG_API_ID": "123", "TG_API_HASH": "hash"}, tmp_path)
    second = build({"HOLDER_TOKEN": "abc"}, tmp_path)
    assert first.token != "abc" and first.token != second.token
    assert first.token_generated and first.token_ignored and first.token_mode == "launch"
    assert first.api_configured is True


def test_fixed_token_only_with_explicit_mode(tmp_path):
    settings = build({"HOLDER_TOKEN": "abc", "HOLDER_TOKEN_MODE": "fixed"}, tmp_path)
    assert settings.token == "abc" and not settings.token_generated
    with pytest.raises(ConfigError, match="launch или fixed"):
        build({"HOLDER_TOKEN_MODE": "forever"}, tmp_path)


def test_any_host_bind_allowed_because_middleware_guards_access(tmp_path):
    assert build({"HOLDER_HOST": "0.0.0.0"}, tmp_path).host == "0.0.0.0"


@pytest.mark.parametrize("value", ["abc", "0", "-1", "65536"])
def test_bad_port_rejected(tmp_path, value):
    with pytest.raises(ConfigError):
        build({"HOLDER_PORT": value}, tmp_path)


def test_password_lookup_used_when_missing(tmp_path):
    settings = settings_from_env(
        tmp_path, environ={}, password_lookup=lambda: "from-getpass"
    )
    assert settings.password == "from-getpass"


def test_empty_password_rejected(tmp_path):
    with pytest.raises(ConfigError, match="пароль"):
        settings_from_env(tmp_path, environ={})


def test_bad_api_id_rejected(tmp_path):
    with pytest.raises(ConfigError, match="TG_API_ID"):
        build({"TG_API_ID": "not-a-number", "TG_API_HASH": "h"}, tmp_path)


def test_mtproxy_link(tmp_path):
    link = (
        "tg://proxy?server=1.2.3.4&port=443"
        "&secret=dd0123456789abcdef0123456789abcdef"
    )
    settings = build({"HOLDER_NET_MODE": "mtproxy", "HOLDER_MT_PROXY_URL": link}, tmp_path)
    assert settings.net.mode == MODE_MTPROXY
    assert settings.net.host == "1.2.3.4"
    assert settings.net.port == 443
    assert settings.net.secret == "0123456789abcdef0123456789abcdef"


def test_mtproxy_faketls_rejected(tmp_path):
    link = "tg://proxy?server=1.2.3.4&port=443&secret=ee0123456789abcdef"
    with pytest.raises(ConfigError, match="FakeTLS"):
        build({"HOLDER_NET_MODE": "mtproxy", "HOLDER_MT_PROXY_URL": link}, tmp_path)


def test_socks5_mode(tmp_path):
    settings = build(
        {"HOLDER_NET_MODE": "socks5", "HOLDER_SOCKS5": "127.0.0.1:9050"}, tmp_path
    )
    assert settings.net.mode == MODE_SOCKS5
    assert settings.net.port == 9050


def test_tun0_mode(tmp_path):
    settings = build({"HOLDER_NET_MODE": "tun0"}, tmp_path)
    assert settings.net.mode == MODE_TUN0


def test_login_limiter_blocks_and_resets():
    limiter = LoginLimiter(window=300, max_fails=3)
    assert limiter.blocked("127.0.0.1") is False
    for _ in range(3):
        limiter.fail("127.0.0.1")
    assert limiter.blocked("127.0.0.1") is True
    limiter.reset("127.0.0.1")
    assert limiter.blocked("127.0.0.1") is False


def test_sync_defaults(tmp_path):
    settings = build(None, tmp_path)
    assert settings.sync_enabled is True
    assert settings.sync_minutes == 30
    assert settings.sync_jitter == 5
    assert settings.sync_interval_seconds == 1800
    assert settings.sync_jitter_seconds == 300


def test_sync_can_be_disabled(tmp_path):
    settings = build({"HOLDER_SYNC_MINUTES": "0", "HOLDER_SYNC_JITTER": "5"}, tmp_path)
    assert settings.sync_enabled is False
    assert settings.sync_jitter == 0


def test_sync_jitter_above_period_rejected(tmp_path):
    with pytest.raises(ConfigError, match="JITTER"):
        build({"HOLDER_SYNC_MINUTES": "10", "HOLDER_SYNC_JITTER": "15"}, tmp_path)


def test_negative_sync_period_rejected(tmp_path):
    with pytest.raises(ConfigError):
        build({"HOLDER_SYNC_MINUTES": "-1"}, tmp_path)


def test_upload_limit_default_and_override(tmp_path):
    assert build(None, tmp_path).upload_mb == 20
    settings = build({"HOLDER_UPLOAD_MB": "5"}, tmp_path)
    assert settings.upload_mb == 5
    assert settings.upload_bytes == 5 * 1024 * 1024


def test_upload_limit_rejects_zero_and_huge(tmp_path):
    with pytest.raises(ConfigError):
        build({"HOLDER_UPLOAD_MB": "0"}, tmp_path)
    with pytest.raises(ConfigError):
        build({"HOLDER_UPLOAD_MB": "101"}, tmp_path)
