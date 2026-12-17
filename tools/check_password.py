#!/usr/bin/env python3
"""Проверка пароля хранилища без запуска панели.

Проверяет тот же пароль, который увидит панель. Порядок такой же, как в
`load_env`: переменная окружения `HOLDER_PASSWORD` важнее строки в `.env`,
а строка из `.env` проходит тот же разбор (пробелы и кавычки по краям снимаются).

Ничего не пишет: ни в `.env`, ни в базу (база открывается только для чтения).
Пароль в вывод не попадает, печатаются только длина и признаки строки.

Запуск из каталога проекта:  python tools/check_password.py
"""

from __future__ import annotations

import os
import sqlite3
import sys
from pathlib import Path

BASE_DIR = Path(os.environ.get("HOLDER_BASE_DIR") or Path(__file__).resolve().parent.parent)
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from core.config import ConfigError, load_env, settings_from_env  # noqa: E402
from core.crypto import Vault  # noqa: E402
from core.db import SALT_KEY, SCRYPT_N_KEY, SCRYPT_P_KEY, SCRYPT_R_KEY, VERIFIER_KEY  # noqa: E402

ENV_NAME = "HOLDER_PASSWORD"


def _utf8() -> None:
    """Русский вывод в UTF-8 независимо от кодовой страницы консоли Windows."""
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except Exception:  # noqa: BLE001
            pass


def _file_value(path: Path) -> str | None:
    """Значение HOLDER_PASSWORD из `.env` как оно записано в файле."""
    if not path.exists():
        return None
    for line in path.read_text(encoding="utf-8").splitlines():
        stripped = line.strip()
        if stripped.startswith(ENV_NAME + "="):
            return stripped.split("=", 1)[1]
    return None


def _flags(raw: str) -> list[str]:
    found = []
    if raw != raw.strip():
        found.append("пробелы по краям")
    if raw.strip()[:1] in ('"', "'"):
        found.append("кавычки по краям")
    if "#" in raw:
        found.append("символ # внутри: в .env это часть пароля, не комментарий")
    if not raw.isascii():
        found.append("не ASCII-символы: проверьте раскладку")
    return found


def _settings(db_path: Path) -> dict[str, str]:
    conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    try:
        return dict(conn.execute("SELECT key, value FROM settings WHERE key LIKE 'vault.%'").fetchall())
    finally:
        conn.close()


def main() -> int:
    _utf8()
    env_file = BASE_DIR / ".env"
    had_env_var = ENV_NAME in os.environ
    env_raw = os.environ.get(ENV_NAME) if had_env_var else _file_value(env_file)
    # Тот же порядок, что в main.py: сначала .env, затем настройки. Так путь к базе
    # (HOLDER_DB) и пароль совпадают с тем, что увидит панель.
    load_env(env_file)
    try:
        settings = settings_from_env(BASE_DIR, password_lookup=None)
    except ConfigError as exc:
        if str(exc) == "пустой пароль хранилища":
            print(f"{ENV_NAME} не задан ни в окружении, ни в .env: панель спросит пароль при запуске.")
            return 2
        print(f"Панель не запустится из-за настроек: {exc}")
        return 2

    db_path = settings.db_path
    print(f"База, которую откроет панель: {db_path}")
    if not db_path.exists():
        print("Файла базы нет: при первом запуске пароль задаёт сама панель.")
        return 0
    settings_db = _settings(db_path)
    if VERIFIER_KEY not in settings_db or SALT_KEY not in settings_db:
        print("В базе нет проверочной записи хранилища: панель создаст её при запуске.")
        return 0

    source = "переменная окружения" if had_env_var else ".env"
    effective = settings.password
    print(f"Источник пароля: {source}, длина: {len(effective)}")
    if env_raw is not None and (flags := _flags(env_raw)):
        print("Признаки строки: " + "; ".join(flags))

    salt = bytes.fromhex(settings_db[SALT_KEY])
    verifier = bytes.fromhex(settings_db[VERIFIER_KEY])
    params = {
        "n": int(settings_db.get(SCRYPT_N_KEY, 32768)),
        "r": int(settings_db.get(SCRYPT_R_KEY, 8)),
        "p": int(settings_db.get(SCRYPT_P_KEY, 1)),
    }

    def works(value: str) -> bool:
        return Vault.from_password(value, salt, **params).check_verifier(verifier)

    if works(effective):
        print("Итог: пароль панели верный, она запустится с этим значением.")
        return 0

    alternatives = []
    if env_raw is not None:
        for label, value in (
            ("без пробелов по краям", env_raw.strip()),
            ("без кавычек по краям", env_raw.strip().strip('"').strip("'")),
        ):
            if value and value != effective and works(value):
                alternatives.append(label)
    if alternatives:
        print(f"Итог: пароль подходит, если убрать из строки: {', '.join(alternatives)}. Поправьте {source}.")
        return 1
    print("Итог: этот пароль не тот, которым создана база.")
    print("Пароль не восстанавливается, и без него данные не расшифровать.")
    print("Не удаляйте holder.db, пока не сделали копию. Вспомните пароль, которым создавали панель.")
    return 1


if __name__ == "__main__":
    sys.exit(main())
