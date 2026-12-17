"""Автобэкап TData: в архив попадает только валидный скелет, без кеша и мусора."""

from __future__ import annotations

import io
import os
import zipfile
from pathlib import Path

from core.tdata_autobackup import AutobackupConfig, run
from core.tdata_write import TdataAccount, build_tdata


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
