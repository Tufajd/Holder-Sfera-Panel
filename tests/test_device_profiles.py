"""Профили устройств: импорт списка, уникальность, чекер и применение."""

from __future__ import annotations

import asyncio

import pytest

from core import accounts as repo
from core import device_profile_guard as guard
from core import device_profiles
from core.device_apply import DeviceApplyService
from core.errors import ConflictError, ImportSessionError
from tests.test_telethon_import import ImportPort, make_settings, make_string
from tests.test_tdata_import import importer_for, run

SAMPLE_TXT = """# Формат: name | device_model | system_version | app_version | lang_code | system_lang_code | platform | client
## Nekogram (platform: android)
Android / Test | SM-TEST | Android 13 | 10.15.0 | ru | ru-RU | android | Nekogram
Android / Test 2 | SM-TEST2 | Android 14 | 10.15.0 | en | en-US | android | Nekogram
"""


def test_parse_and_import_txt_skips_duplicates(db):
    items, errors = device_profiles.parse_profiles(SAMPLE_TXT, "devices.txt")
    assert not errors and len(items) == 2
    before = device_profiles.counts(db.conn)["total"]
    added, skipped, more = device_profiles.import_profiles(db, items, source="import")
    assert added == 2 and skipped == 0 and not more
    added2, skipped2, _ = device_profiles.import_profiles(db, items, source="import")
    assert added2 == 0 and skipped2 == 2
    assert device_profiles.counts(db.conn)["total"] == before + 2


def test_parse_json_and_bad_rows():
    good = '[{"name":"A","platform":"android","device_model":"M","system_version":"Android 13","app_version":"10.0"}]'
    items, errors = device_profiles.parse_profiles(good, "p.json")
    assert len(items) == 1 and not errors
    bad = '[{"name":"A","platform":"alien","device_model":"M","system_version":"X","app_version":"1"}]'
    items, errors = device_profiles.parse_profiles(bad, "p.json")
    assert not items and errors


def test_reservation_is_unique(db):
    first = device_profiles.reserve_free(db, "job-a")
    second = device_profiles.reserve_free(db, "job-b")
    assert first is not None and second is not None
    assert first["id"] != second["id"]


def test_import_assigns_profile_and_duplicate_releases_it(db, vault, tmp_path):
    importer, _, settings = importer_for(db, vault, tmp_path)
    session = make_string()
    free_before = device_profiles.free_count(db.conn)

    result = run(importer.import_string(session))
    row = repo.get_account(db.conn, result.account_id)
    assert row["device_profile_id"] is not None
    assert row["device_profile_applied_at"] is not None
    assert device_profiles.free_count(db.conn) == free_before - 1

    with pytest.raises(ImportSessionError):
        run(importer.import_string(session))
    # занятый профиль остаётся один; резервация дубля освобождена
    assert device_profiles.free_count(db.conn) == free_before - 1


def test_profile_cannot_be_assigned_twice(db):
    first = repo.create_account(db, "+79990000011")
    second = repo.create_account(db, "+79990000012")
    reserved = device_profiles.reserve_free(db, "job")
    assert reserved is not None
    device_profiles.assign(db, int(reserved["id"]), first)
    with pytest.raises(ConflictError):
        device_profiles.assign(db, int(reserved["id"]), second)


def test_delete_releases_profile(db, vault, tmp_path):
    importer, _, settings = importer_for(db, vault, tmp_path)
    result = run(importer.import_string(make_string()))
    row = repo.get_account(db.conn, result.account_id)
    profile_id = int(row["device_profile_id"])
    repo.soft_delete(db, result.account_id, row["phone"])
    profile = device_profiles.get_profile(db.conn, profile_id)
    assert profile["state"] == "free"
    assert repo.get_account(db.conn, result.account_id) is None
    assert db.conn.execute(
        "SELECT 1 FROM account_tombstones WHERE account_id = ?", (result.account_id,)
    ).fetchone() is not None


def test_guard_finds_account_without_profile(db, vault):
    from tests.conftest import _seed_device_profiles  # noqa: F401

    account_id = repo.create_account(db, "+79990000013")
    repo.mark_ready(db, account_id, vault, session="s", dc_id=2, profile={"id": 9})
    keys = {issue.key for issue in guard.inspect(db.conn)}
    assert "profile.account_without_profile" in keys


def test_apply_profile_sets_applied_at(db, vault, tmp_path):
    importer, _, settings = importer_for(db, vault, tmp_path)
    result = run(importer.import_string(make_string()))
    db.conn.execute(
        "UPDATE accounts SET device_profile_applied_at = NULL WHERE id = ?",
        (result.account_id,),
    )
    service = DeviceApplyService(
        db, vault, lambda session, account_id: ImportPort(session, 1, "hash")
    )
    run(service.apply(result.account_id))
    row = repo.get_account(db.conn, result.account_id)
    assert row["device_profile_applied_at"] is not None


def test_run_check_releases_expired_reservation(db):
    reserved = device_profiles.reserve_free(db, "stale")
    assert reserved is not None
    db.conn.execute(
        "UPDATE device_profile_reservations SET expires_at = 0 WHERE profile_id = ?",
        (reserved["id"],),
    )
    summary = guard.run_check(db)
    assert summary["released"] == 1
    assert device_profiles.get_profile(db.conn, int(reserved["id"]))["state"] == "free"
