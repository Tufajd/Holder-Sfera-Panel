"""Разбор получателя: username, числовой ID, телефон, ссылка t.me."""

from __future__ import annotations

import pytest

from core.errors import SendError
from core.targets import PHONE, USERNAME, USER_ID, parse_target


@pytest.mark.parametrize(
    ("raw", "value", "kind"),
    [
        ("@durov", "@durov", USERNAME),
        ("durov", "@durov", USERNAME),
        ("  @Durov  ", "@Durov", USERNAME),
        ("t.me/durov", "@durov", USERNAME),
        ("https://t.me/durov", "@durov", USERNAME),
        ("https://t.me/durov/123", "@durov", USERNAME),
        ("http://telegram.me/durov?start=1", "@durov", USERNAME),
        ("+79991234567", "+79991234567", PHONE),
        ("+7 (999) 123-45-67", "+79991234567", PHONE),
        ("123456789", "123456789", USER_ID),
        ("t.me/123456789", "123456789", USER_ID),
    ],
)
def test_parse_target(raw, value, kind):
    parsed = parse_target(raw)
    assert parsed.value == value
    assert parsed.kind == kind


def test_user_id_entity_is_int():
    parsed = parse_target("123456789")
    assert parsed.entity == 123456789


def test_username_entity_stays_string():
    assert parse_target("@durov").entity == "@durov"


@pytest.mark.parametrize(
    "raw",
    ["", "   ", "@", "t.me/", "@ab", "t.me/joinchat/AAAA", "t.me/+AbCdEf", "t.me/c/1/2"],
)
def test_parse_target_rejects(raw):
    with pytest.raises(SendError):
        parse_target(raw)


def test_long_username_rejected():
    with pytest.raises(SendError):
        parse_target("a" * 33)


def test_bad_phone_rejected():
    with pytest.raises(SendError, match="номер"):
        parse_target("+123")
