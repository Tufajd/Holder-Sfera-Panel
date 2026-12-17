"""Монолит, сборка Nuitka, автобэкапы, раскладка HOLDER_ROOT, токен при каждом запуске, чипы папок."""

from __future__ import annotations

import os
import subprocess
import sys
import time
import zipfile
from pathlib import Path

from core import backup
from core.config import ensure_layout
from core.db import Database
from tests.test_config import build
from tools import build_monolith, build_nuitka

ROOT = Path(__file__).resolve().parent.parent


def test_each_launch_gets_a_new_strong_token(tmp_path):
    tokens = {build({"HOLDER_TOKEN": "old-saved-token"}, tmp_path).token for _ in range(5)}
    assert len(tokens) == 5 and "old-saved-token" not in tokens
    assert all(len(t) >= 32 for t in tokens)


def test_monolith_contains_code_but_no_data_and_runs(tmp_path):
    (tmp_path / "database").mkdir()
    for name in (".env", "database/holder.db"):
        (ROOT / name).parent.mkdir(exist_ok=True)
    out, count, _ = build_monolith.build(tmp_path / "holder.py")
    assert count > 50
    names = {n for n, _ in build_monolith.collect()}
    assert {"main.py", "requirements.txt", "web/static/style.css", "web/templates/base.html",
            "core/config.py", "database/migrations/001_init.sql"} <= names
    forbidden = [n for n in names if n.endswith((".db", ".env", ".bak", ".pyc")) or n.startswith(("tests/", "logs/"))
                 or "/__pycache__/" in n]
    assert forbidden == []
    shown = subprocess.run([sys.executable, str(out), "--version"], capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60)
    assert shown.returncode == 0 and "монолит" in shown.stdout
    env = {**os.environ, "HOLDER_BASE_DIR": str(tmp_path)}
    checked = subprocess.run([sys.executable, str(out), "--check"], capture_output=True, text=True, encoding="utf-8", errors="replace", env=env, timeout=60)
    assert checked.returncode in (0, 1) and "Зависимости" in checked.stdout
    assert (tmp_path / ".app").is_dir() and not (tmp_path / "database" / "holder.db").exists()


def test_monolith_build_is_reproducible(tmp_path):
    first, _, _ = build_monolith.build(tmp_path / "a.py")
    second, _, _ = build_monolith.build(tmp_path / "b.py")
    assert first.read_text(encoding="utf-8") == second.read_text(encoding="utf-8")


def test_nuitka_command_includes_packages_and_data():
    cmd = build_nuitka.command("holder")
    assert "--onefile" in cmd and "--include-package=core" in cmd and "--include-package=web" in cmd
    assert "--include-data-dir=web/templates=web/templates" in cmd
    assert "--include-data-dir=database/migrations=database/migrations" in cmd
    assert cmd[-1] == "main.py"


def test_backup_created_pruned_and_throttled(tmp_path):
    db = Database(tmp_path / "database" / "holder.db")
    db.migrate()
    folder = tmp_path / "backups"
    first = backup.maybe_backup(db, folder, keep=3, every_hours=12)
    assert first is not None and first.exists()
    assert backup.maybe_backup(db, folder, keep=3, every_hours=12) is None  # свежая копия уже есть
    for index in range(5):  # состарить копию, чтобы следующая создалась
        for old in backup.list_backups(folder):
            os.utime(old, (time.time() - 13 * 3600 - index, time.time() - 13 * 3600 - index))
        time.sleep(1.05)
        backup.maybe_backup(db, folder, keep=3, every_hours=12)
    assert len(backup.list_backups(folder)) == 3
    copy = Database(backup.list_backups(folder)[0])
    assert copy.conn.execute("SELECT COUNT(*) FROM settings").fetchone()[0] >= 0  # копия открывается
    copy.close()


def test_backup_failure_never_breaks_startup(tmp_path):
    db = Database(tmp_path / "holder.db")
    db.migrate()
    blocker = tmp_path / "file"
    blocker.write_text("x")
    assert backup.maybe_backup(db, blocker / "backups") is None  # каталог создать нельзя


def test_layout_follows_holder_root_and_exports_land_there(tmp_path, vault):
    settings = build({"HOLDER_ROOT": str(tmp_path / "app")}, tmp_path)
    ensure_layout(settings)
    db = Database(settings.db_path)
    db.migrate()
    from core import portability
    assert portability.exports_dir(db) == tmp_path / "app" / "Files"
    assert portability.imports_dir(db) == tmp_path / "app" / "imports"
    result = portability.export_panel(db, vault, tmp_path / "app" / "avatars")
    assert result.path.parent == settings.exports_dir / "Panel"
    with zipfile.ZipFile(__import__("io").BytesIO(portability.decrypt_archive(vault, result.path.read_bytes()))) as z:
        assert "manifest.json" in z.namelist()


def test_legacy_flat_holder_moves_to_panel_dir(tmp_path):
    from core import portability
    settings = build({"HOLDER_ROOT": str(tmp_path / "app")}, tmp_path)
    ensure_layout(settings)
    db = Database(settings.db_path)
    db.migrate()
    legacy = tmp_path / "app" / "exports"
    legacy.mkdir(parents=True, exist_ok=True)
    (legacy / "holder-old.holder").write_bytes(b"x")
    assert [i["name"] for i in portability.list_exports(db)] == ["holder-old.holder"]
    moved = settings.exports_dir / "Panel" / "holder-old.holder"
    assert moved.is_file() and not (legacy / "holder-old.holder").exists()
    assert portability.panel_export_path(db, "holder-old.holder") == moved
    assert portability.panel_export_path(db, "../holder-old.holder") is None


def test_folder_chips_do_not_use_nav_so_menu_styles_cannot_hide_them():
    template = (ROOT / "web/templates/accounts.html").read_text(encoding="utf-8")
    assert '<nav class="chips"' not in template and 'class="chips"' in template
    css = (ROOT / "web/static/style.css").read_text(encoding="utf-8")
    assert ".js nav a.on{" not in css and ".js #nav > a.on{" in css
