"""Разбор получателя сообщения.

Принимаем четыре вида: `@username`, числовой Telegram ID, номер телефона
с плюсом и ссылку `t.me/username`. Номер без плюса теперь считается ID,
поэтому телефон всегда пишется как `+79991234567`. Приглашения в группы,
приватные ссылки и текст с пробелами отклоняются до подключения к
Telegram, чтобы не тратить попытки и не ловить непонятные ошибки.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from core.errors import SendError

USERNAME = "username"
PHONE = "phone"
USER_ID = "user_id"

_LINK_RE = re.compile(
    r"^(?:https?://)?(?:www\.)?(?:t\.me|telegram\.me)/(.+)$", re.IGNORECASE
)
_USERNAME_RE = re.compile(r"^[A-Za-z][A-Za-z0-9_]{4,31}$")
_PHONE_RE = re.compile(r"^\+[1-9]\d{6,14}$")
_USER_ID_RE = re.compile(r"^[1-9]\d{0,12}$")


@dataclass(frozen=True)
class Target:
    """Куда отправлять: нормализованный адрес и его вид."""

    value: str
    kind: str

    @property
    def entity(self) -> str | int:
        """Значение для Telethon: ID передаётся числом."""
        return int(self.value) if self.kind == USER_ID else self.value


def parse_target(raw: str) -> Target:
    """Проверить и нормализовать получателя.

    Args:
        raw: Строка из формы: `@durov`, `durov`, `t.me/durov`,
            `123456789`, `+79991234567`.

    Returns:
        `Target` с адресом вида `@durov`, `123456789` или `+79991234567`.

    Raises:
        SendError: Пустая строка, ссылка-приглашение или неизвестный формат.
    """
    text = (raw or "").strip()
    if not text:
        raise SendError("укажите получателя")

    link = _LINK_RE.match(text)
    if link is not None:
        text = _prepare_link(link.group(1))
    elif text.startswith("@"):
        text = text[1:]

    text = text.split("/")[0].strip("/")
    if not text:
        raise SendError("укажите получателя")

    if text.startswith("+"):
        cleaned = re.sub(r"[\s()\-]", "", text)
        return Target(_normalize_phone(cleaned), PHONE)
    if text.isdigit():
        return Target(_normalize_user_id(text), USER_ID)
    if _USERNAME_RE.match(text):
        return Target(f"@{text}", USERNAME)
    raise SendError("получатель: @username, числовой ID, номер с + или t.me/…")


def _prepare_link(path: str) -> str:
    """Отделить путь ссылки от параметров и отклонить приглашения.

    Raises:
        SendError: Приглашение в группу или приватная ссылка.
    """
    clean = path.split("?")[0].strip("/")
    lowered = clean.lower()
    if lowered.startswith(("joinchat/", "c/")) or clean.startswith("+"):
        raise SendError("ссылка-приглашение не подходит: нужен @username или ID")
    return clean


def _normalize_user_id(value: str) -> str:
    """Проверить числовой Telegram ID.

    Raises:
        SendError: ID короче 5 или длиннее 13 цифр.
    """
    if not _USER_ID_RE.match(value):
        raise SendError("ID должен быть числом из 1–13 цифр без ведущего нуля")
    return value


def _normalize_phone(value: str) -> str:
    """Проверить номер с плюсом.

    Raises:
        SendError: Номер не похож на международный.
    """
    if not _PHONE_RE.match(value):
        raise SendError("номер должен быть в формате +79991234567")
    return value
