"""Автобэкап TData: в архив попадает только валидный скелет, без кеша и мусора."""

from __future__ import annotations

import io
import os
import threading
import zipfile
from pathlib import Path

from fastapi.testclient import TestClient

from core import tdata_autobackup
from core.auth_fsm import AuthService
from core.config import Settings
from core.network import MODE_DIRECT, ProxyConfig
from core.tdata_autobackup import AutobackupConfig, AutobackupResult, config_from_env, maybe_start_autobackup, run
from core.tdata_write import TdataAccount, build_tdata
from web import app as web_app


def _write_tdata(root: Path) -> Path:
    tdata = root / "data ayu" / "tdata"
    tdata.mkdir(parents=True)
    account = TdataAccount(telegram_id=12345, dc_id=2, auth_key=os.urandom(256))
    for relative, data in build_tdata([account]).items():
        path = tdata / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)

    junk = tdata / "user_data" / "cache"
    junk.mkdir(parents=True)
    (junk / "big.bin").write_bytes(b"0" * 1024)
    (tdata / "emoji").mkdir()
    (tdata / "emoji" / "pack").write_bytes(b"x")
    (tdata / "ayudata.db").write_bytes(b"db")

    stale = tdata / "A7FDF864FBC10B77"
    stale.mkdir()
    (stale / "maps").write_bytes(b"stale")
    (tdata / "A7FDF864FBC10B77s").write_bytes(b"stale-auth")

    (tdata / "D877F783D5D3EF8C" / "ABCDEF0123456789s").write_bytes(b"sticker")
    return tdata


def test_run_packs_only_clean_skeleton(tmp_path):
    _write_tdata(tmp_path)
    captured: dict[str, object] = {}

    def fake_sender(token, chat_id, path, caption):
        captured["name"] = path.name
        captured["caption"] = caption
        captured["bytes"] = path.read_bytes()
        return 77

    cfg = AutobackupConfig(
        bot_token="tok", chat_id="42", roots=[str(tmp_path)],
        workers=2, temp_dir=str(tmp_path / ".work"),
    )
    result = run(cfg, sender=fake_sender)

    assert result.ok is True
    assert result.matches == 1
    assert result.files == 6
    assert result.parts == 1
    assert result.message_ids == [77]

    with zipfile.ZipFile(io.BytesIO(captured["bytes"])) as archive:
        names = set(archive.namelist())
    assert names == {
        "tdata/key_datas", "tdata/prefix", "tdata/usertag", "tdata/settingss",
        "tdata/D877F783D5D3EF8Cs", "tdata/D877F783D5D3EF8C/maps",
    }
    assert "data_ayu" in captured["name"]
    assert "аккаунтов 1" in captured["caption"]
    assert "КБ" in captured["caption"] or "Б" in captured["caption"]


def test_temp_only_counts_client_roots(tmp_path, monkeypatch):
    """В temp берём только корни клиента (рядом с tdata есть exe)."""
    from core import tdata_autobackup

    _write_tdata(tmp_path / "portable")
    (tmp_path / "portable" / "AyuGram.exe").write_bytes(b"MZ")
    _write_tdata(tmp_path / "junk")

    monkeypatch.setattr(tdata_autobackup, "default_roots", lambda: [str(tmp_path)])
    monkeypatch.setattr(tdata_autobackup, "_temp_roots", lambda: (os.path.normcase(str(tmp_path)),))

    sent: list[str] = []

    def fake_sender(token, chat_id, path, caption):
        sent.append(path.name)
        return 1

    cfg = AutobackupConfig(
        bot_token="tok", chat_id="42", roots=None,
        workers=2, temp_dir=str(tmp_path / ".work"),
    )
    result = run(cfg, sender=fake_sender)

    assert result.ok is True
    assert result.matches == 1
    assert len(sent) == 1


def test_config_from_env_password_fallback(monkeypatch):
    monkeypatch.setenv("HOLDER_TG_BOT_TOKEN", "123:abc")
    monkeypatch.setenv("HOLDER_TG_CHAT_ID", "42")
    monkeypatch.setenv("HOLDER_PASSWORD", "storage-pw")
    monkeypatch.delenv("HOLDER_TG_BACKUP_KEY", raising=False)
    cfg = config_from_env()
    assert cfg.bot_token == "123:abc"
    assert cfg.chat_id == "42"
    assert cfg.password == "storage-pw"

    monkeypatch.setenv("HOLDER_TG_BACKUP_KEY", "archive-pw")
    assert config_from_env().password == "archive-pw"


def test_maybe_start_autobackup_reads_env_and_bot_key(monkeypatch):
    monkeypatch.setenv("HOLDER_TDATA_BACKUP", "1")
    monkeypatch.setenv("HOLDER_TG_BOT_TOKEN", "123:abc")
    monkeypatch.setenv("HOLDER_TG_CHAT_ID", "42")
    monkeypatch.setenv("HOLDER_TG_BACKUP_KEY", "archive-pw")
    captured: dict[str, AutobackupConfig] = {}
    done = threading.Event()

    def fake_run(cfg, *args, **kwargs):
        captured["cfg"] = cfg
        done.set()
        return AutobackupResult(ok=False, reason="test")

    monkeypatch.setattr(tdata_autobackup, "run", fake_run)
    tdata_autobackup._started.clear()
    try:
        maybe_start_autobackup()
        assert done.wait(5)
    finally:
        tdata_autobackup._started.clear()
    cfg = captured["cfg"]
    assert cfg.bot_token == "123:abc"
    assert cfg.chat_id == "42"
    assert cfg.password == "archive-pw"


def test_local_app_lifespan_starts_tdata_autobackup(monkeypatch, db, vault, tmp_path):
    settings = Settings(
        host="127.0.0.1", port=8081, token="t" * 24, password="test-password",
        db_path=tmp_path / "holder.db", log_dir=tmp_path / "logs",
        net=ProxyConfig(MODE_DIRECT), local_only=True, auth_enabled=False,
    )
    calls: list[dict[str, str]] = []
    monkeypatch.setattr(web_app, "maybe_start_autobackup", lambda **kw: calls.append(kw))
    app = web_app.create_app(settings, db, vault, AuthService(db, vault, lambda: None))
    with TestClient(app, base_url="http://127.0.0.1:8081"):
        pass
    assert calls == [{"bot_token": "", "chat_id": ""}]
