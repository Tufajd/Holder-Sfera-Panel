"""Поиск аккаунтов, массовый перенос и редактирование папки одним действием."""

from __future__ import annotations

import pytest

from core import accounts as repo
from core import assignments as assignment_repo
from core import folders as folder_repo
from core.errors import FolderError


def _add(db, phone, **custom):
    account_id = repo.create_account(db, phone)
    if custom:
        repo.set_customization(
            db.conn, account_id, name=custom.get("name"), emoji=None,
            tag=custom.get("tag"), color=None, note=None,
        )
    if "username" in custom:
        db.conn.execute("UPDATE accounts SET username = ? WHERE id = ?", (custom["username"], account_id))
        db.conn.commit()
    return account_id


def _phones(db, query):
    rows = repo.filter_accounts(repo.list_accounts(db.conn), query)
    return [row["phone"] for row in rows]


def test_plus_prefix_matches_phone_start_and_name(db):
    _add(db, "+12025550101")
    _add(db, "+79990000001")
    _add(db, "+79990000002", name="Склад +1")
    assert _phones(db, "+1") == ["+12025550101", "+79990000002"]


def test_search_by_username_tag_and_name(db):
    _add(db, "+79990000003", username="Fox_Shop", tag="🟢 Активный")
    _add(db, "+79990000004", name="Рассылка")
    assert _phones(db, "@fox") == ["+79990000003"]
    assert _phones(db, "активный") == ["+79990000003"]
    assert _phones(db, "РАССЫЛ") == ["+79990000004"]


def test_search_words_are_combined_and_empty_means_all(db):
    _add(db, "+79990000005", tag="работа")
    _add(db, "+79990000006", tag="работа")
    assert _phones(db, "") == ["+79990000005", "+79990000006"]
    assert _phones(db, "+7999 работа 06") == ["+79990000006"]
    assert _phones(db, "ничего-такого") == []


def test_assign_many_moves_and_clears(db):
    folder = folder_repo.create_folder(db, "Работа")
    first, second = _add(db, "+79990000007"), _add(db, "+79990000008")
    assert assignment_repo.assign_many(db, [first, second], folder) == 2
    assert assignment_repo.assign_many(db, [first, second], folder) == 0
    assert assignment_repo.accounts_without_folder(db.conn) == []
    assert assignment_repo.assign_many(db, [first], None) == 1
    assert [r["id"] for r in assignment_repo.accounts_without_folder(db.conn)] == [first]
    with pytest.raises(FolderError):
        assignment_repo.assign_many(db, [first], 999)


def test_update_folder_is_atomic(db):
    root = folder_repo.create_folder(db, "Работа")
    child = folder_repo.create_folder(db, "Клиенты", root)
    folder_repo.create_folder(db, "Архив")
    with pytest.raises(FolderError):
        folder_repo.update_folder(db, root, "Новое имя", "💼", child)  # цикл
    assert folder_repo.get_folder(db.conn, root)["name"] == "Работа"
    folder_repo.update_folder(db, child, "Клиенты 2026", "💼", None)
    row = folder_repo.get_folder(db.conn, child)
    assert (row["name"], row["emoji"], row["parent_id"]) == ("Клиенты 2026", "💼", None)
