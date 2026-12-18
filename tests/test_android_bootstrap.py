"""Проверка пароля базы из Android-мастера (Chaquopy bootstrap)."""

from __future__ import annotations

import importlib.util
import sqlite3
from pathlib import Path

from core.db import Database, bootstrap_vault

ROOT = Path(__file__).resolve().parent.parent
BOOTSTRAP = ROOT / "android-chaquopy" / "app" / "src" / "main" / "python" / "bootstrap.py"


def _load_bootstrap():
    spec = importlib.util.spec_from_file_location("holder_android_bootstrap", BOOTSTRAP)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_verify_vault_password_detects_match_and_mismatch(tmp_path):
    bootstrap = _load_bootstrap()
    db_path = tmp_path / "holder.db"
    database = Database(db_path)
    database.migrate()
    bootstrap_vault(database, "old-password", n=1024, r=8, p=1)
    database.close()
    app_dir = str(ROOT)

    assert bootstrap.verify_vault_password(app_dir, str(db_path), "old-password") == "ok"
    assert bootstrap.verify_vault_password(app_dir, str(db_path), "new-password") == "mismatch"
    assert bootstrap.verify_vault_password(app_dir, str(tmp_path / "other.db"), "x") == "missing"


def test_verify_vault_password_accepts_database_without_vault(tmp_path):
    bootstrap = _load_bootstrap()
    app_dir = str(ROOT)

    empty_db = tmp_path / "empty.db"
    database = Database(empty_db)
    database.migrate()
    database.close()
    assert bootstrap.verify_vault_password(app_dir, str(empty_db), "any") == "empty"

    no_table = tmp_path / "no-settings.db"
    with sqlite3.connect(no_table) as conn:
        conn.execute("CREATE TABLE other (id INTEGER)")
    assert bootstrap.verify_vault_password(app_dir, str(no_table), "any") == "empty"


def test_verify_vault_password_reports_damaged_file(tmp_path):
    bootstrap = _load_bootstrap()
    damaged = tmp_path / "damaged.db"
    damaged.write_text("not a sqlite database", encoding="utf-8")

    result = bootstrap.verify_vault_password(str(ROOT), str(damaged), "any")
    assert result.startswith("error:")
