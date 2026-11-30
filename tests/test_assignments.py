"""Привязка аккаунтов к папкам: идемпотентность, каскады, фильтр по поддереву."""

from __future__ import annotations

import sqlite3

import pytest

from core import accounts as account_repo
from core import assignments as repo
from core import folders as folder_repo
from core.errors import ConflictError, FolderError

PHONE = "+79990000101"


def alive_account(db, phone: str = PHONE) -> int:
    """Живой аккаунт без авторизации: папки от состояния не зависят."""
    return account_repo.create_account(db, phone)


def test_assign_is_idempotent(db):
    account_id = alive_account(db)
    folder_id = folder_repo.create_folder(db, "Работа")

    assert repo.assign(db, account_id, folder_id) is True
    assert repo.assign(db, account_id, folder_id) is False
    assert repo.folder_ids(db.conn, account_id) == {folder_id}


def test_assign_requires_existing_folder(db):
    account_id = alive_account(db)

    with pytest.raises(FolderError, match="папка не найдена"):
        repo.assign(db, account_id, 999)


def test_assign_requires_alive_account(db):
    account_id = alive_account(db)
    folder_id = folder_repo.create_folder(db, "Работа")
    account_repo.soft_delete(db, account_id, PHONE)

    with pytest.raises(ConflictError, match="аккаунт не найден"):
        repo.assign(db, account_id, folder_id)


def test_unassign_reports_change(db):
    account_id = alive_account(db)
    folder_id = folder_repo.create_folder(db, "Работа")
    repo.assign(db, account_id, folder_id)

    assert repo.unassign(db, account_id, folder_id) is True
    assert repo.unassign(db, account_id, folder_id) is False


def test_folder_delete_removes_links(db):
    account_id = alive_account(db)
    parent_id = folder_repo.create_folder(db, "Клиенты")
    child_id = folder_repo.create_folder(db, "2026", parent_id)
    repo.assign(db, account_id, child_id)

    folder_repo.delete_folder(db, parent_id)

    assert repo.folder_ids(db.conn, account_id) == set()


def test_soft_delete_removes_links(db):
    account_id = alive_account(db)
    folder_id = folder_repo.create_folder(db, "Работа")
    repo.assign(db, account_id, folder_id)

    account_repo.soft_delete(db, account_id, PHONE)

    row = db.conn.execute(
        "SELECT COUNT(*) AS n FROM account_folders WHERE account_id = ?", (account_id,)
    ).fetchone()
    assert int(row["n"]) == 0


def test_accounts_in_folder_includes_subfolders(db):
    parent_id = folder_repo.create_folder(db, "Клиенты")
    child_id = folder_repo.create_folder(db, "2026", parent_id)
    other_id = folder_repo.create_folder(db, "Архив")
    first = alive_account(db)
    second = alive_account(db, "+79990000102")
    third = alive_account(db, "+79990000103")
    repo.assign(db, first, parent_id)
    repo.assign(db, second, child_id)
    repo.assign(db, third, other_id)

    deep = [row["id"] for row in repo.accounts_in_folder(db.conn, parent_id)]
    shallow = [
        row["id"]
        for row in repo.accounts_in_folder(db.conn, parent_id, include_subfolders=False)
    ]

    assert deep == [first, second]
    assert shallow == [first]


def test_new_folder_replaces_old(db):
    parent_id = folder_repo.create_folder(db, "Клиенты")
    first_id = folder_repo.create_folder(db, "2026", parent_id)
    second_id = folder_repo.create_folder(db, "2025", parent_id)
    account_id = alive_account(db)
    repo.assign(db, account_id, first_id)

    assert repo.assign(db, account_id, second_id) is True

    assert repo.folder_ids(db.conn, account_id) == {second_id}
    rows = repo.accounts_in_folder(db.conn, parent_id)
    assert [row["id"] for row in rows] == [account_id]


def test_single_folder_enforced_by_database(db):
    account_id = alive_account(db)
    first_id = folder_repo.create_folder(db, "Работа")
    second_id = folder_repo.create_folder(db, "Клиенты")
    repo.assign(db, account_id, first_id)

    with pytest.raises(sqlite3.IntegrityError):
        db.conn.execute(
            "INSERT INTO account_folders(account_id, folder_id) VALUES (?, ?)",
            (account_id, second_id),
        )


def test_counts_with_subfolders(db):
    parent_id = folder_repo.create_folder(db, "Клиенты")
    child_id = folder_repo.create_folder(db, "2026", parent_id)
    empty_id = folder_repo.create_folder(db, "Архив")
    first = alive_account(db)
    second = alive_account(db, "+79990000102")
    repo.assign(db, first, parent_id)
    repo.assign(db, second, child_id)

    counts = repo.counts_with_subfolders(db.conn)

    assert counts[parent_id] == 2
    assert counts[child_id] == 1
    assert counts.get(empty_id, 0) == 0


def test_folders_by_account_and_of(db):
    account_id = alive_account(db)
    first_id = folder_repo.create_folder(db, "Работа")
    second_id = folder_repo.create_folder(db, "Клиенты")
    folder_repo.create_folder(db, "Пустая")
    repo.assign(db, account_id, first_id)
    repo.assign(db, account_id, second_id)

    grouped = repo.folders_by_account(db.conn)
    own = repo.folders_of(db.conn, account_id)

    assert {row["id"] for row in grouped[account_id]} == {second_id}
    assert {row["id"] for row in own} == {second_id}
