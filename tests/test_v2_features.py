"""Пульс панели, справочник IP, менеджер резервных копий и CLI."""

from __future__ import annotations

import json
import sqlite3
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from core import backup, net_lookup, runtime_settings, system_stats
from core.auth_fsm import AuthService
from tests.test_web import TOKEN, make_settings
from web import security
from web.app import create_app


def _client(db, vault, tmp_path):
    settings = make_settings(
        tmp_path, backup_keep=3, backups_root=tmp_path / "backups"
    )
    service = AuthService(db, vault, lambda: None)
    app = create_app(settings, db, vault, service)
    client = TestClient(app, base_url="http://127.0.0.1:8081", follow_redirects=False)
    client.cookies.set(security.COOKIE_SESSION, security.issue_session(settings.token))
    client.cookies.set(security.COOKIE_CSRF, "csrf")
    return client, settings


# --- пульс панели ----------------------------------------------------


def test_system_stats_snapshot_and_history(db, tmp_path):
    system_stats.reset_history()
    deps = SimpleNamespace(db=db)
    first = system_stats.snapshot(deps, started_at=None)
    second = system_stats.snapshot(deps, started_at=None)
    for key in ("ts", "cpu_pct", "rss_mb", "threads", "db_mb", "wal_mb",
                "disk_free_mb", "uptime_s", "accounts_total", "jobs_queued"):
        assert key in first and key in second
    points = system_stats.history()
    assert len(points) == 2
    assert points[-1]["ts"] == second["ts"]
    system_stats.reset_history()
    assert system_stats.history() == []


def test_pulse_api_dashboard_and_diagnostics(db, vault, tmp_path):
    system_stats.reset_history()
    client, _ = _client(db, vault, tmp_path)
    response = client.get("/api/live/pulse")
    assert response.status_code == 200
    payload = response.json()
    assert payload["success"] is True
    assert payload["pulse"]["cpu_pct"] >= 0
    assert len(payload["history"]) == 1

    page = client.get("/")
    assert page.status_code == 200
    assert 'data-pulse-card' in page.text
    assert 'data-pulse="cpu_pct"' in page.text

    diag = client.get("/diagnostics")
    assert diag.status_code == 200
    assert 'data-diag-tab="pulse"' in diag.text
    assert 'data-pulse-chart' in diag.text
    assert "/static/pulse.js" in diag.text
    assert "/static/vendor/uplot.min.js" in diag.text

    for asset in ("/static/pulse.js", "/static/panels.js", "/static/panels.css",
                  "/static/vendor/uplot.min.js", "/static/vendor/qrcode.min.js"):
        assert client.get(asset).status_code == 200


# --- справочник IP ---------------------------------------------------


def test_net_lookup_normalize_and_flag():
    assert net_lookup.normalize_host("https://example.com/path") == "example.com"
    assert net_lookup.normalize_host("1.2.3.4:443") == "1.2.3.4"
    assert net_lookup.normalize_host(" 8.8.8.8 ") == "8.8.8.8"
    assert net_lookup.normalize_host("[2001:4860:4860::8888]") == "2001:4860:4860::8888"
    with pytest.raises(ValueError):
        net_lookup.normalize_host("")
    with pytest.raises(ValueError):
        net_lookup.normalize_host("bad host name")
    assert net_lookup._flag("RU") == "🇷🇺"
    assert net_lookup._flag("x") == ""


def test_net_lookup_fallback_and_cache(monkeypatch):
    net_lookup._CACHE.clear()
    calls = {"n": 0}

    def broken(host):
        raise LookupError("down")

    def working(host):
        calls["n"] += 1
        return net_lookup._normalize(
            ip="8.8.8.8", country="США", country_code="US", region="Калифорния",
            city="Маунтин-Вью", isp="Google", org="Google LLC", asn="AS15169",
            timezone="America/Los_Angeles", source="test",
        )

    monkeypatch.setattr(net_lookup, "_PROVIDERS", (broken, working))
    first = net_lookup.lookup("8.8.8.8")
    assert first["ok"] is True and first["cached"] is False
    assert first["flag"] == "🇺🇸" and first["city"] == "Маунтин-Вью"
    second = net_lookup.lookup("8.8.8.8")
    assert second["ok"] is True and second["cached"] is True
    assert calls["n"] == 1


def test_net_lookup_offline_error(monkeypatch):
    net_lookup._CACHE.clear()

    def broken(host):
        raise LookupError("offline")

    monkeypatch.setattr(net_lookup, "_PROVIDERS", (broken,))
    result = net_lookup.lookup("example.com")
    assert result["ok"] is False
    assert "offline" in result["error"]


def test_net_lookup_routes_opt_in_toggle_and_cache(db, vault, tmp_path, monkeypatch):
    net_lookup._CACHE.clear()
    client, _ = _client(db, vault, tmp_path)
    host = "203.0.113.7"

    disabled = client.get("/settings/net-lookup.json", params={"host": host})
    assert disabled.status_code == 409
    assert runtime_settings.net_lookup_enabled(db.conn) is False

    calls = {"n": 0}

    def fake_get(url):
        calls["n"] += 1
        return {
            "success": True, "ip": host, "country": "Германия", "country_code": "DE",
            "region": "Берлин", "city": "Берлин",
            "connection": {"isp": "Example ISP", "org": "Example Org", "asn": 64500},
            "timezone": {"id": "Europe/Berlin"},
        }

    monkeypatch.setattr(net_lookup, "_get_json", fake_get)

    from urllib.parse import urlencode

    def post_toggle(pairs):
        body = urlencode(pairs)
        return client.post(
            "/settings/net-lookup",
            content=body,
            headers={"content-type": "application/x-www-form-urlencoded"},
        )

    saved = post_toggle([("csrf", "csrf"), ("net_lookup_enabled", "0"), ("net_lookup_enabled", "1")])
    assert saved.status_code == 200
    assert runtime_settings.net_lookup_enabled(db.conn) is True
    assert "Справочник IP включён" in saved.text

    first = client.get("/settings/net-lookup.json", params={"host": host})
    assert first.status_code == 200
    data = first.json()
    assert data["ok"] is True and data["country"] == "Германия" and data["cached"] is False
    second = client.get("/settings/net-lookup.json", params={"host": host})
    assert second.json()["cached"] is True
    assert calls["n"] == 1

    bad = client.get("/settings/net-lookup.json", params={"host": "bad host"})
    assert bad.status_code == 400

    off = post_toggle([("csrf", "csrf"), ("net_lookup_enabled", "0")])
    assert off.status_code == 200
    assert runtime_settings.net_lookup_enabled(db.conn) is False
    assert "выключен" in off.text

    # После выключения запросы снова отклоняются.
    again = client.get("/settings/net-lookup.json", params={"host": host})
    assert again.status_code == 409


# --- резервные копии -------------------------------------------------


def test_backup_helpers_validate_name(tmp_path):
    folder = tmp_path / "backups"
    folder.mkdir()
    path = folder / "holder-20260101-000000.db"
    path.write_bytes(b"x")
    assert backup.backup_path(folder, path.name) == path
    assert backup.backup_path(folder, "../holder.db") is None
    assert backup.backup_path(folder, "holder.db") is None
    assert backup.backup_path(folder, "note.txt") is None
    info = backup.backup_info(path)
    assert info["name"] == path.name and info["size"] == 1
    assert "modified_text" in info
    assert backup.delete_backup(folder, path.name) is True
    assert backup.delete_backup(folder, path.name) is False


def test_backup_manager_routes_and_limits(db, vault, tmp_path):
    client, settings = _client(db, vault, tmp_path)
    runtime_settings.set_int(db.conn, runtime_settings.BACKUP_KEEP_KEY, 2, 1, 60)

    created = client.post("/settings/backups/create", data={"csrf": "csrf"})
    assert created.status_code == 200
    assert "Резервная копия создана" in created.text
    files = backup.list_backups(settings.backups_dir)
    assert len(files) == 1

    # Копия читается как обычная SQLite-база и содержит таблицы.
    conn = sqlite3.connect(files[0])
    try:
        assert conn.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        assert conn.execute("SELECT COUNT(*) FROM accounts").fetchone()[0] == 0
    finally:
        conn.close()

    # Вторая и третья копии: старые сверх лимита удаляются.
    for _ in range(2):
        assert client.post("/settings/backups/create", data={"csrf": "csrf"}).status_code == 200
    assert len(backup.list_backups(settings.backups_dir)) == 2

    page = client.get("/settings")
    assert page.status_code == 200
    assert "Резервные копии базы" in page.text
    assert "Справочник IP и доменов" in page.text
    assert "QR-код адреса панели" in page.text
    assert "data-confirm" in page.text
    latest = backup.list_backups(settings.backups_dir)[0]
    assert latest.name in page.text

    downloaded = client.get(f"/settings/backups/{latest.name}")
    assert downloaded.status_code == 200
    assert downloaded.content.startswith(b"SQLite format 3")

    removed = client.post(
        "/settings/backups/delete", data={"csrf": "csrf", "name": latest.name}
    )
    assert removed.status_code == 200
    assert not latest.exists()

    missing = client.post(
        "/settings/backups/delete", data={"csrf": "csrf", "name": latest.name}
    )
    assert missing.status_code == 404
    assert client.get("/settings/backups/../holder.db").status_code == 404


def test_file_backup_without_vault(db, tmp_path):
    folder = tmp_path / "cli-backups"
    path = backup.create_file_backup(db.path, folder, keep=2)
    assert path.is_file()
    conn = sqlite3.connect(path)
    try:
        assert conn.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        assert conn.execute("SELECT COUNT(*) FROM accounts").fetchone()[0] == 0
    finally:
        conn.close()
    listing = backup.list_backup_info(folder)
    assert listing[0]["name"] == path.name


# --- CLI -------------------------------------------------------------


def test_cli_version_and_lookup(monkeypatch, capsys):
    import main
    from core.version import APP_VERSION

    assert main.main(["--version"]) == 0
    assert APP_VERSION in capsys.readouterr().out

    monkeypatch.setattr(net_lookup, "lookup", lambda host: {
        "ok": True, "host": host, "flag": "🇷🇺", "country": "Россия",
        "city": "Москва", "region": "Москва", "isp": "Test", "org": "Test Org",
        "asn": "AS1", "timezone": "Europe/Moscow", "source": "ipwho.is", "cached": False,
    })
    assert main.main(["lookup", "example.com", "--json"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["host"] == "example.com" and payload["city"] == "Москва"

    assert main.main(["lookup", "example.com"]) == 0
    text = capsys.readouterr().out
    assert "Россия" in text and "Москва" in text and "ipwho.is" in text

    assert main.main(["lookup", ""]) == 2


def test_cli_backups_list_and_create(db, tmp_path, monkeypatch, capsys):
    import main

    settings = make_settings(
        tmp_path, backup_keep=2, backups_root=tmp_path / "backups"
    )
    monkeypatch.setattr(main, "_load_env_files", lambda base: None)
    import core.config as config_module

    monkeypatch.setattr(config_module, "settings_from_env", lambda *a, **k: settings)

    assert main.main(["backups"]) == 0
    assert "Резервных копий нет" in capsys.readouterr().out

    assert main.main(["backups", "create", "--keep", "2"]) == 0
    out = capsys.readouterr().out
    assert "Резервная копия создана" in out
    files = backup.list_backups(settings.backups_dir)
    assert len(files) == 1

    assert main.main(["backups", "list"]) == 0
    listing = capsys.readouterr().out
    assert files[0].name in listing

    assert main.main(["backups", "nope"]) == 2
    capsys.readouterr()
