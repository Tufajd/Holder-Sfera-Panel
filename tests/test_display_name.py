"""Имя, маска телефона, цвет и уровень здоровья аккаунта."""

from __future__ import annotations

import pytest

from core import accounts as repo


def _row(db, phone="+79990000001", **fields):
    account_id = repo.create_account(db, phone)
    for key, value in fields.items():
        db.conn.execute(f"UPDATE accounts SET {key} = ? WHERE id = ?", (value, account_id))
    return repo.get_account(db.conn, account_id)


def test_phone_mask_keeps_first_digit_and_last_four():
    assert repo.display_phone("+79990000001") == "+7 ••• 0001"
    assert repo.display_phone("+12025550101") == "+1 ••• 0101"
    assert repo.display_phone("+123") == "•••"
    assert repo.display_phone(None) == "•••"


def test_display_name_fallback_chain(db):
    assert repo.display_name(_row(db, "+79990000002", custom_name="Склад", first_name="Ivan")) == "Склад"
    assert repo.display_name(_row(db, "+79990000003", first_name="Ivan", last_name="Petrov")) == "Ivan Petrov"
    assert repo.display_name(_row(db, "+79990000004", username="fox")) == "@fox"
    assert repo.display_name(_row(db, "+79990000005")) == "+7 ••• 0005"


@pytest.mark.parametrize("value,expected", [("#3390ec", "#3390ec"), ("#ABCDEF", "#ABCDEF"),
                                            ("red", None), ("#12345", None), (None, None), ("", None)])
def test_safe_color(value, expected):
    assert repo.safe_color(value) == expected


def test_state_level_mapping():
    assert repo.STATE_LEVEL["READY"] == "ok"
    assert repo.STATE_LEVEL["AWAIT_CODE"] == repo.STATE_LEVEL["AWAIT_PASSWORD"] == "warn"
    assert repo.STATE_LEVEL["ERROR"] == "err"


def test_health_levels(db, ready_account):
    ok = repo.get_account(db.conn, ready_account)
    assert repo.health(ok)[0] == "ok"
    db.conn.execute("UPDATE accounts SET spam_state = 'limited' WHERE id = ?", (ready_account,))
    assert repo.health(repo.get_account(db.conn, ready_account))[0] == "err"
    db.conn.execute("UPDATE accounts SET spam_state = NULL, last_error = 'сеть' WHERE id = ?", (ready_account,))
    assert repo.health(repo.get_account(db.conn, ready_account))[0] == "warn"
    assert repo.health(_row(db, "+79990000009"))[0] == "idle"
    assert repo.health(_row(db, "+79990000010", auth_state="ERROR"))[0] == "err"
