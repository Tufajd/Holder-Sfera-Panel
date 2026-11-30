"""Общие фикстуры: временная база с миграциями и быстрый Vault.

scrypt в тестах намеренно дешёвый (n=1024): проверяем логику, а не KDF.
"""

from __future__ import annotations

import time

import pytest

from core.crypto import Vault, new_salt
from core.db import Database


def _seed_device_profiles(database: Database, count: int = 60) -> None:
    """Тестам нужен запас свободных профилей: строгий режим по умолчанию."""
    now = time.time()
    with database.transaction() as tx:
        for index in range(count):
            tx.execute(
                """INSERT INTO device_profiles(
                       name, platform, device_model, system_version, app_version,
                       lang_code, system_lang_code, source, state, fingerprint,
                       created_at, updated_at
                   ) VALUES (?, 'android', ?, 'Android 13', '10.15.0',
                             'ru', 'ru-RU', 'manual', 'free', ?, ?, ?)""",
                (
                    f"Seed {index}", f"SeedDevice{index}", f"seed-fingerprint-{index}",
                    now, now,
                ),
            )


@pytest.fixture()
def db(tmp_path):
    database = Database(tmp_path / "holder.db")
    database.migrate()
    _seed_device_profiles(database)
    yield database
    database.close()


@pytest.fixture()
def vault():
    return Vault.from_password("test-password", new_salt(), n=1024, r=8, p=1)


@pytest.fixture()
def ready_account(db, vault):
    """Авторизованный аккаунт с сохранённой сессией."""
    from core import accounts as repo

    account_id = repo.create_account(db, "+79991234567")
    repo.mark_ready(
        db, account_id, vault,
        session="session-value", dc_id=2,
        profile={"id": 42, "username": "old", "first_name": "Old", "last_name": "Name"},
    )
    return account_id
