"""Режимы доступа (local/external), доверенные прокси, 403, HTTPS-cookie, заголовки, адаптивность."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from core.auth_fsm import AuthService
from core.config import ConfigError, Settings, ensure_layout, load_env, settings_from_env
from tests.test_config import build
from tests.test_web import FakePort, TOKEN, make_settings
from web.app import create_app

PUBLIC = "demo.trycloudflare.com"
HTML = {"Accept": "text/html"}


def _client(db, vault, tmp_path, *, peer="127.0.0.1", host="localhost", **overrides):
    settings = make_settings(tmp_path, **overrides)
    app = create_app(settings, db, vault, AuthService(db, vault, FakePort))
    return TestClient(app, base_url=f"http://{host}", client=(peer, 50000), follow_redirects=False)


def _external(**extra):
    base = dict(access_mode="external")
    base.update(extra)
    return base


# ---------- конфигурация ----------

def test_defaults_are_local_and_closed(tmp_path):
    s = build({}, tmp_path)
    assert s.access_mode == "local" and s.auth_enabled and not s.public_mode
    assert s.trusted_proxies == () and s.root == tmp_path
    assert s.db_path == tmp_path / "database" / "holder.db"
    assert s.log_dir == tmp_path / "logs" and s.backups_dir == tmp_path / "backups"


def test_holder_root_sets_whole_layout_and_ensure_layout_creates_it(tmp_path):
    s = build({"HOLDER_ROOT": str(tmp_path / "data")}, tmp_path)
    ensure_layout(s)
    root = tmp_path / "data"
    for name in ("database", "sessions", "Files", "imports", "logs", "tmp", "backups"):
        assert (root / name).is_dir(), name
    for rel in ("Panel", "Accounts/tdata", "Accounts/telethon", "Logs", "Diagnostics"):
        assert (root / "Files" / rel).is_dir(), rel
    assert s.db_path == root / "database" / "holder.db"


def test_android_layout_overrides_keep_db_and_runtime_apart(tmp_path):
    root = tmp_path / "Sfera Panel"
    from core.db import Database
    s = build({
        "HOLDER_ROOT": str(root),
        "HOLDER_DB": str(root / "Database" / "holder.db"),
        "HOLDER_SESSIONS_DIR": str(root / "Database" / "sessions"),
        "HOLDER_BACKUPS_DIR": str(root / "Database" / "backups"),
        "HOLDER_TMP_DIR": str(root / ".runtime" / "tmp"),
        "HOLDER_IMPORTS_DIR": str(root / ".runtime" / "imports"),
        "HOLDER_LOG_DIR": str(root / ".runtime" / "logs"),
    }, tmp_path)
    ensure_layout(s)
    assert s.db_path == root / "Database" / "holder.db"
    assert s.sessions_dir == root / "Database" / "sessions"
    assert s.backups_dir == root / "Database" / "backups"
    assert s.tmp_dir == root / ".runtime" / "tmp"
    assert s.imports_dir == root / ".runtime" / "imports"
    assert s.log_dir == root / ".runtime" / "logs"
    assert s.exports_dir == root / "Files"
    db = Database(s.db_path)
    from core import portability
    assert portability.exports_dir(db) == root / "Files"
    assert portability.export_kind_dir(db, "panel") == root / "Files" / "Panel"
    assert portability.export_kind_dir(db, "tdata") == root / "Files" / "Accounts" / "tdata"
    assert portability.export_kind_dir(db, "telethon") == root / "Files" / "Accounts" / "telethon"


def test_spec_names_work_as_aliases(tmp_path):
    s = build({"HOST": "0.0.0.0", "PORT": "8000", "TELEGRAM_API_ID": "5", "TELEGRAM_API_HASH": "h",
               "ACCESS_MODE": "external", "AUTH_ENABLED": "true", "TRUSTED_PROXIES": "127.0.0.1, 10.0.0.0/8"}, tmp_path)
    assert (s.host, s.port, s.api_id, s.api_hash) == ("0.0.0.0", 8000, 5, "h")
    assert s.public_mode and s.trusted_proxies == ("127.0.0.1", "10.0.0.0/8")
    assert s.is_trusted_proxy("10.1.2.3") and not s.is_trusted_proxy("11.0.0.1")


def test_external_without_auth_refuses_to_start(tmp_path):
    with pytest.raises(ConfigError, match="AUTH_ENABLED=false"):
        build({"ACCESS_MODE": "external", "AUTH_ENABLED": "false"}, tmp_path)
    assert not build({"AUTH_ENABLED": "false"}, tmp_path).auth_enabled  # local без входа допустим


@pytest.mark.parametrize("env,match", [
    ({"ACCESS_MODE": "world"}, "local или external"),
    ({"AUTH_ENABLED": "maybe"}, "true или false"),
    ({"TRUSTED_PROXIES": "not-an-ip"}, "не адрес"),
    ({"HOLDER_TUNNELS": "ngrok"}, "неизвестный туннель"),
    ({"HOLDER_ALLOWED_HOSTS": "https://x.com/path"}, "без схемы"),
    ({"ACCESS_MODE": "external", "HOLDER_TOKEN_MODE": "fixed", "HOLDER_TOKEN": "short"}, "не короче 20"),
])
def test_config_rejects_invalid(env, match, tmp_path):
    with pytest.raises(ConfigError, match=match):
        build(env, tmp_path)


def test_env_file_inline_comments_and_quotes(tmp_path, monkeypatch):
    for key in ("ACCESS_MODE", "PORT", "HOLDER_ROOT"):
        monkeypatch.delenv(key, raising=False)
    (tmp_path / ".env").write_text(
        'ACCESS_MODE="local"          # local | external\nPORT=8000 # порт\nHOLDER_ROOT="/a b/c"  # корень\n',
        encoding="utf-8")
    load_env(tmp_path / ".env")
    import os
    assert (os.environ["ACCESS_MODE"], os.environ["PORT"], os.environ["HOLDER_ROOT"]) == ("local", "8000", "/a b/c")


def test_host_list_rules():
    s = Settings(host="127.0.0.1", port=1, token="t", password="p", db_path=Path("x"), log_dir=Path("y"),
                 net=None, access_mode="external", allowed_hosts=("*.localto.net", "my.example.com", "100.64.0.0/10"))
    assert all(s.host_allowed(h) for h in ("localhost", "a.localto.net", "a.b.localto.net", "my.example.com", "100.100.1.5"))
    assert not any(s.host_allowed(h) for h in ("localto.net", "evil-localto.net", "example.com", "100.200.1.5", ""))
    open_ext = Settings(host="h", port=1, token="t", password="p", db_path=Path("x"), log_dir=Path("y"),
                        net=None, access_mode="external")
    assert open_ext.host_allowed("anything.example")


# ---------- режим local: внешнее режется ----------

def test_local_mode_direct_loopback_works(db, vault, tmp_path):
    client = _client(db, vault, tmp_path)
    assert client.get("/login").status_code == 200


def test_local_mode_blocks_tunnel_headers_from_trusted_proxy(db, vault, tmp_path):
    client = _client(db, vault, tmp_path)
    api = client.get("/api/status", headers={"CF-Connecting-IP": "203.0.113.7"})
    assert api.status_code == 403
    assert api.json() == {"error": "forbidden", "reason": "external_access_disabled"}
    page = client.get("/login", headers={**HTML, "X-Forwarded-For": "203.0.113.7"})
    assert page.status_code == 403 and "text/html" in page.headers["content-type"] and "403" in page.text
    assert client.get("/login", headers={"X-Real-IP": "198.51.100.1"}).status_code == 403


def test_local_mode_blocks_non_loopback_peer(db, vault, tmp_path):
    client = _client(db, vault, tmp_path, peer="192.168.1.50")
    assert client.get("/api/status").status_code == 403
    assert client.post("/login", data={}).json()["reason"] == "external_access_disabled"
    assert client.get("/login", headers=HTML).status_code == 403


def test_proxy_headers_from_untrusted_peer_are_ignored_not_trusted(db, vault, tmp_path):
    # TRUSTED_PROXIES пуст: заголовки игнорируются, прямой запрос с loopback остаётся локальным
    client = _client(db, vault, tmp_path, trusted_proxies=())
    assert client.get("/login", headers={"X-Forwarded-For": "203.0.113.7"}).status_code == 200


def test_sse_gets_access_forbidden_event_and_closes(db, vault, tmp_path):
    client = _client(db, vault, tmp_path, peer="192.168.1.50")
    reply = client.get("/events")
    assert reply.status_code == 200 and "text/event-stream" in reply.headers["content-type"]
    assert "event: access.forbidden" in reply.text
    body = json.loads(reply.text.split("data: ", 1)[1].split("\n", 1)[0])
    assert body["event"] == "access.forbidden" and body["data"]["reason"] == "external_access_disabled"


# ---------- режим external ----------

def test_external_mode_allows_tunnel_with_login(db, vault, tmp_path):
    client = _client(db, vault, tmp_path, host=PUBLIC, **_external())
    assert client.get("/login", headers={"CF-Connecting-IP": "203.0.113.7"}).status_code == 200
    assert client.get("/", headers={"CF-Connecting-IP": "203.0.113.7"}).status_code == 303  # без входа на /login


def test_external_mode_host_list_still_applies_when_given(db, vault, tmp_path):
    client = _client(db, vault, tmp_path, host=PUBLIC, **_external(allowed_hosts=("*.trycloudflare.com",)))
    assert client.get("/login").status_code == 200
    assert client.get("/login", headers={"Host": "evil.com"}).status_code == 403


def test_origin_must_match_host_or_list(db, vault, tmp_path):
    client = _client(db, vault, tmp_path, host=PUBLIC, **_external())
    client.get("/login")
    data = {"csrf": client.cookies.get("holder_csrf"), "token": "wrong"}
    assert client.post("/login", data=data, headers={"Origin": f"https://{PUBLIC}"}).status_code == 401
    assert client.post("/login", data=data, headers={"Origin": "https://evil.com"}).status_code == 403
    assert client.post("/login", data=data, headers={"Referer": "https://evil.com/x"}).status_code == 403
    assert client.post("/login", data=data, headers={"Origin": "null"}).status_code == 403


def test_login_limiter_uses_real_ip_from_trusted_proxy(db, vault, tmp_path):
    client = _client(db, vault, tmp_path, host=PUBLIC, **_external())
    client.get("/login")
    data = {"csrf": client.cookies.get("holder_csrf"), "token": "wrong"}
    hdr = {"CF-Connecting-IP": "203.0.113.7"}
    for _ in range(10):
        assert client.post("/login", data=data, headers=hdr).status_code == 401
    assert client.post("/login", data=data, headers=hdr).status_code == 429
    assert client.post("/login", data=data, headers={"CF-Connecting-IP": "198.51.100.9"}).status_code == 401


def test_forwarded_headers_ignored_from_untrusted_peer(db, vault, tmp_path):
    client = _client(db, vault, tmp_path, peer="203.0.113.50", host=PUBLIC, **_external())
    client.get("/login")
    data = {"csrf": client.cookies.get("holder_csrf"), "token": "wrong"}
    for index in range(10):
        client.post("/login", data=data, headers={"X-Forwarded-For": f"10.0.0.{index}"})
    assert client.post("/login", data=data, headers={"X-Forwarded-For": "10.9.9.9"}).status_code == 429


def test_secure_cookie_and_hsts_only_over_https(db, vault, tmp_path):
    def fresh():
        c = _client(db, vault, tmp_path, host=PUBLIC, **_external())
        c.get("/login")
        return c, {"csrf": c.cookies.get("holder_csrf"), "token": TOKEN}
    c, form = fresh()
    plain = c.post("/login", data=form)
    assert plain.status_code == 303 and all("secure" not in x.lower() for x in plain.headers.get_list("set-cookie"))
    c, form = fresh()
    secure = c.post("/login", data=form, headers={"X-Forwarded-Proto": "https", "CF-Connecting-IP": "203.0.113.7"})
    cookies = secure.headers.get_list("set-cookie")
    assert cookies and all("Secure" in x and "HttpOnly" in x and "SameSite=strict" in x for x in cookies)
    assert "Strict-Transport-Security" in secure.headers and "Strict-Transport-Security" not in plain.headers


def test_security_headers_and_no_cache(db, vault, tmp_path):
    client = _client(db, vault, tmp_path)
    page = client.get("/login")
    assert page.headers["X-Frame-Options"] == "DENY" and page.headers["X-Content-Type-Options"] == "nosniff"
    assert "noindex" in page.headers["X-Robots-Tag"] and page.headers["Cache-Control"] == "no-store"
    assert "frame-ancestors 'none'" in page.headers["Content-Security-Policy"]
    assert "no-store" not in client.get("/static/app.js").headers.get("Cache-Control", "")


# ---------- AUTH_ENABLED=false (только local) ----------

def test_auth_disabled_local_opens_panel_without_login(db, vault, tmp_path):
    client = _client(db, vault, tmp_path, auth_enabled=False)
    assert client.get("/").status_code == 200
    assert client.get("/api/status").status_code == 200
    assert client.get("/login").status_code == 303  # входить некуда


def test_auth_disabled_still_blocks_external(db, vault, tmp_path):
    client = _client(db, vault, tmp_path, auth_enabled=False, peer="192.168.1.50")
    assert client.get("/api/status").status_code == 403


# ---------- адаптивность ----------

def test_pages_declare_mobile_viewport_and_theme_color(db, vault, tmp_path):
    client = _client(db, vault, tmp_path)
    assert "viewport-fit=cover" in client.get("/login").text
    client.get("/login")
    client.post("/login", data={"csrf": client.cookies.get("holder_csrf"), "token": TOKEN})
    page = client.get("/").text
    assert "viewport-fit=cover" in page and 'name="color-scheme"' in page and 'rel="icon"' in page


def test_stylesheet_has_breakpoints_for_phone_tablet_desktop():
    css = Path("web/static/style.css").read_text(encoding="utf-8")
    for needle in ("(min-width:720px)", "(min-width:1024px)", "(min-width:900px)", "(max-width:380px)",
                   "(pointer:coarse)", "env(safe-area-inset-bottom)", "--wrap", "100dvh"):
        assert needle in css, needle
    assert css.count("{") == css.count("}")
