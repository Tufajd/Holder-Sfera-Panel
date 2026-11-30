"""Схема и инварианты: внешние ключи, папки, задачи, миграции."""

from __future__ import annotations

import sqlite3

import pytest

from core import folders as F
from core import jobs
from core.accounts import create_account, get_account, load_session, mark_ready
from core.db import Database, bootstrap_vault, get_setting
from core.errors import ConflictError, FolderError, VaultError


# --- миграции и служебное -------------------------------------------


def test_migrations_are_idempotent(db):
    assert db.migrate() == []  # всё уже накатано фикстурой
    names = {
        r["name"]
        for r in db.conn.execute("SELECT name FROM schema_migrations")
    }
    assert "001_init.sql" in names
    tables = {
        r["name"]
        for r in db.conn.execute("SELECT name FROM sqlite_master WHERE type='table'")
    }
    assert {"accounts", "folders", "settings", "jobs", "logs", "sync_runs"} <= tables


def test_foreign_keys_enabled(db):
    assert db.fk_enabled() is True
    with pytest.raises(sqlite3.IntegrityError):
        db.conn.execute(
            "INSERT INTO jobs(account_id, kind) VALUES (999, 'sync')"
        )


# --- хранилище -------------------------------------------------------


def test_vault_bootstrap_and_wrong_password(tmp_path):
    database = Database(tmp_path / "v.db")
    database.migrate()
    try:
        first = bootstrap_vault(database, "pass-1", n=1024)
        assert get_setting(database.conn, "vault.salt")
        same = bootstrap_vault(database, "pass-1", n=1024)
        blob = first.encrypt(b"x", "aad")
        assert same.decrypt(blob, "aad") == b"x"
        with pytest.raises(VaultError):
            bootstrap_vault(database, "pass-2", n=1024)
    finally:
        database.close()


def test_ready_requires_encrypted_session(db, vault):
    account_id = create_account(db, "+79990000001")
    # READY без сессии запрещён на уровне схемы
    with pytest.raises(sqlite3.IntegrityError):
        db.conn.execute(
            "UPDATE accounts SET auth_state='READY' WHERE id=?", (account_id,)
        )
    mark_ready(
        db, account_id, vault,
        session="session-string",
        dc_id=2,
        profile={"id": 42, "username": "u", "first_name": "A", "last_name": "B"},
    )
    assert get_account(db.conn, account_id)["auth_state"] == "READY"
    assert load_session(db.conn, account_id, vault) == "session-string"


# --- папки -----------------------------------------------------------


def test_folder_tree_and_paths(db):
    a = F.create_folder(db, "Работа")
    b = F.create_folder(db, "Клиенты", a)
    c = F.create_folder(db, "2026", b)
    assert F.path_of(db.conn, c) == "Работа / Клиенты / 2026"
    tree = F.tree(db.conn)
    assert tree[0]["name"] == "Работа"
    assert tree[0]["children"][0]["children"][0]["name"] == "2026"


def test_folder_emoji_created_and_cleared(db):
    folder = F.create_folder(db, "Работа", emoji="💼")
    assert F.tree(db.conn)[0]["emoji"] == "💼"

    F.set_emoji(db, folder, "")
    assert F.tree(db.conn)[0]["emoji"] is None


def test_folder_emoji_too_long_rejected(db):
    with pytest.raises(FolderError, match="эмодзи"):
        F.create_folder(db, "Работа", emoji="123456789")


def test_folder_cycle_rejected(db):
    a = F.create_folder(db, "a")
    b = F.create_folder(db, "b", a)
    c = F.create_folder(db, "c", b)
    with pytest.raises(FolderError):
        F.move_folder(db, a, c)
    with pytest.raises(FolderError):
        F.move_folder(db, a, a)
    # состояние не изменилось
    assert F.get_folder(db.conn, a)["parent_id"] is None


def test_folder_depth_limit(db):
    parent = F.create_folder(db, "lvl0")
    for level in range(1, F.MAX_DEPTH):
        parent = F.create_folder(db, f"lvl{level}", parent)
    with pytest.raises(FolderError):
        F.create_folder(db, "too-deep", parent)


def test_folder_duplicate_name_same_parent(db):
    F.create_folder(db, "Дом")
    with pytest.raises(FolderError):
        F.create_folder(db, "Дом")
    other = F.create_folder(db, "Другое")
    F.create_folder(db, "Дом", other)  # в другой папке можно


def test_folder_delete_cascade(db):
    a = F.create_folder(db, "a")
    F.create_folder(db, "b", a)
    F.create_folder(db, "c", a)
    assert F.delete_folder(db, a) == 3
    assert db.conn.execute("SELECT COUNT(*) FROM folders").fetchone()[0] == 0


def test_folder_move_is_atomic(db):
    a = F.create_folder(db, "a")
    b = F.create_folder(db, "b", a)
    with pytest.raises(FolderError):
        F.move_folder(db, a, b)  # цикл
    assert F.get_folder(db.conn, a)["parent_id"] is None
    assert F.get_folder(db.conn, b)["parent_id"] == a


# --- задачи ----------------------------------------------------------


def test_one_active_job_per_account(db):
    account_id = create_account(db, "+79990000002")
    jobs.enqueue(db, "sync", account_id=account_id)
    with pytest.raises(ConflictError):
        jobs.enqueue(db, "spambot_check", account_id=account_id)


def test_idempotency_key(db):
    account_id = create_account(db, "+79990000003")
    jobs.enqueue(db, "sync", account_id=account_id, idempotency_key="k1")
    with pytest.raises(ConflictError):
        jobs.enqueue(db, "sync", account_id=account_id, idempotency_key="k1")


def test_send_jobs_are_not_auto_retried(db):
    account_id = create_account(db, "+79990000004")
    job_id = jobs.enqueue(db, "send_text", account_id=account_id, payload={"text": "hi"})
    row = db.conn.execute("SELECT auto_retry FROM jobs WHERE id=?", (job_id,)).fetchone()
    assert row["auto_retry"] == 0


def test_recovery_marks_unknown_and_requeues_only_safe(db):
    acc1 = create_account(db, "+79990000005")
    acc2 = create_account(db, "+79990000006")
    send_id = jobs.enqueue(db, "send_text", account_id=acc1)
    sync_id = jobs.enqueue(db, "sync", account_id=acc2)
    assert jobs.claim(db, send_id) and jobs.claim(db, sync_id)

    assert jobs.recover_interrupted(db) == 2
    statuses = dict(
        db.conn.execute("SELECT id, status FROM jobs").fetchall()
    )
    assert statuses[send_id] == "unknown"
    assert statuses[sync_id] == "unknown"

    requeued, skipped = jobs.requeue_recoverable(db)
    assert (requeued, skipped) == (1, 0)
    statuses = dict(db.conn.execute("SELECT id, status FROM jobs").fetchall())
    assert statuses[send_id] == "unknown"  # отправка не повторяется
    assert statuses[sync_id] == "queued"


def test_sync_runs_cannot_overlap(db):
    db.conn.execute("INSERT INTO sync_runs(trigger) VALUES ('background')")
    with pytest.raises(sqlite3.IntegrityError):
        db.conn.execute("INSERT INTO sync_runs(trigger) VALUES ('manual')")


def test_cancelled_job_frees_account(db):
    account_id = create_account(db, "+79990000007")
    job_id = jobs.enqueue(db, "sync", account_id=account_id)
    assert jobs.cancel(db, job_id) is True
    jobs.enqueue(db, "sync", account_id=account_id)  # снова можно
