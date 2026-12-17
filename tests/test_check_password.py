"""Диагностика пароля: тот же пароль, что у панели; база и пароль не меняются."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

from core.db import Database, bootstrap_vault

TOOL = Path(__file__).resolve().parent.parent / "tools" / "check_password.py"


def _make_db(folder: Path, password: str) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    db = Database(folder / "holder.db")
    db.migrate()
    bootstrap_vault(db, password, n=1024, r=8, p=1)
    db.close()


def _run(folder: Path, *, env_var: str | None = None, env_file: str | None = None) -> subprocess.CompletedProcess:
    env = {k: v for k, v in os.environ.items() if k != "HOLDER_PASSWORD"}
    env.update({"HOLDER_BASE_DIR": str(folder), "HOLDER_DB": str(folder / "holder.db")})
    if env_var is not None:
        env["HOLDER_PASSWORD"] = env_var
    if env_file is not None:
        (folder / ".env").write_text(f"HOLDER_PASSWORD={env_file}\n", encoding="utf-8")
    return subprocess.run([sys.executable, str(TOOL)], capture_output=True, text=True, encoding="utf-8", errors="replace", env=env, timeout=60)


def test_correct_env_var_passes_and_nothing_changes(tmp_path):
    _make_db(tmp_path, "correct-horse-battery")
    before = (tmp_path / "holder.db").read_bytes()
    result = _run(tmp_path, env_var="correct-horse-battery")
    assert result.returncode == 0, result.stdout + result.stderr
    assert "correct-horse-battery" not in result.stdout
    assert (tmp_path / "holder.db").read_bytes() == before


def test_wrong_password_fails_without_leaking_it(tmp_path):
    _make_db(tmp_path, "real-password-123")
    result = _run(tmp_path, env_var="guess-password")
    assert result.returncode == 1
    assert "не тот, которым создана база" in result.stdout
    assert "guess-password" not in result.stdout


def test_env_file_value_is_checked_when_no_env_var(tmp_path):
    _make_db(tmp_path, "from-file-pass")
    assert _run(tmp_path, env_file="from-file-pass").returncode == 0
    assert _run(tmp_path, env_file="other-pass").returncode == 1


def test_env_file_quotes_are_stripped_like_the_panel_does(tmp_path):
    _make_db(tmp_path, "quoted-pass")
    result = _run(tmp_path, env_file='"quoted-pass"')
    assert result.returncode == 0  # панель снимает кавычки из .env, и пароль верный
    assert "кавычки по краям" in result.stdout  # но признак показан


def test_wrong_value_with_quotes_gets_hint(tmp_path):
    _make_db(tmp_path, "quoted-pass")
    result = _run(tmp_path, env_file='"quoted-pas"')
    assert result.returncode == 1
    assert "кавычки по краям" in result.stdout


def test_env_var_overrides_env_file(tmp_path):
    _make_db(tmp_path, "right-one")
    assert _run(tmp_path, env_var="right-one", env_file="wrong-one").returncode == 0


def test_missing_db_and_missing_password_are_not_errors(tmp_path):
    assert "Файла базы нет" in _run(tmp_path, env_var="x").stdout
    _make_db(tmp_path / "sub", "pw")
    assert _run(tmp_path / "sub").returncode == 2


def test_db_path_from_env_file_is_used_like_the_panel(tmp_path):
    """HOLDER_DB из .env: диагностика должна смотреть ту же базу, что и панель."""
    _make_db(tmp_path, "default-pw")  # база по умолчанию с другим паролем
    elsewhere = tmp_path / "elsewhere"
    _make_db(elsewhere, "right-pw")
    (tmp_path / ".env").write_text(
        f"HOLDER_PASSWORD=right-pw\nHOLDER_DB={elsewhere / 'holder.db'}\n", encoding="utf-8"
    )
    env = {k: v for k, v in os.environ.items() if k not in ("HOLDER_PASSWORD", "HOLDER_DB")}
    env["HOLDER_BASE_DIR"] = str(tmp_path)
    result = subprocess.run([sys.executable, str(TOOL)], capture_output=True, text=True, encoding="utf-8", errors="replace", env=env, timeout=60)
    assert str(elsewhere / "holder.db") in result.stdout
    assert result.returncode == 0, result.stdout
