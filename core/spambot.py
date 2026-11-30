"""Проверка ограничений через @SpamBot.

Сценарий: отправить боту `/start` и разобрать ответ. Ответы бывают двух
видов — «ограничений нет» и «ограничен до …». Разбор не зависит от
Telethon, поэтому его легко тестировать на реальных текстах.

Состояние хранится в аккаунте (`spam_state`), но `auth_state` не меняется:
ограничения не мешают держать сессию.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

from core import quarantine
from core import accounts as repo
from core.account_job import AccountJob
from core.events import log_event
from core.worker import Job
FREE = "free"
LIMITED = "limited"
UNKNOWN = "unknown"
ALL_STATES = {FREE, LIMITED, UNKNOWN}

DETAILS_LIMIT = 500

_FREE_MARKERS = (
    "no limits",
    "no restrictions",
    "free as a bird",
    "not limited",
    "не наложено",
    "нет ограничений",
    "не ограничен",
    "свободен от",
    "свободен",
    "всё в порядке",
    "все в порядке",
)
_LIMITED_MARKERS = (
    "limited",
    "restricted",
    "ограничени",
)
_UNTIL_RE = re.compile(
    r"(?:until|till|lifted on|will be lifted on|сняты|до)\s+([^.;\n]{3,60})",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class SpamStatus:
    """Разобранный ответ @SpamBot."""

    state: str
    details: str | None = None
    until: str | None = None


def _normalize(text: str) -> str:
    """Привести ответ к нижнему регистру с одиночными пробелами."""
    return " ".join((text or "").lower().split())


def _first_sentence(text: str) -> str:
    """Первое предложение или первая строка ответа."""
    cleaned = " ".join((text or "").split())
    cut = min(
        (pos for pos in (cleaned.find("."), cleaned.find("\n")) if pos != -1),
        default=len(cleaned),
    )
    return cleaned[:cut][:DETAILS_LIMIT]


def parse_spambot_reply(text: str) -> SpamStatus:
    """Разобрать текст ответа @SpamBot.

    Args:
        text: Сообщение бота.

    Returns:
        Состояние аккаунта, короткое описание и дата снятия, если нашлась.
    """
    normalized = _normalize(text)
    if not normalized:
        return SpamStatus(UNKNOWN)

    if any(marker in normalized for marker in _FREE_MARKERS):
        return SpamStatus(FREE, _first_sentence(text))

    if any(marker in normalized for marker in _LIMITED_MARKERS):
        match = _UNTIL_RE.search(normalized)
        until = match.group(1).strip() if match else None
        return SpamStatus(LIMITED, _first_sentence(text), until)

    return SpamStatus(UNKNOWN, _first_sentence(text))


class SpamBotHandler(AccountJob):
    """Обработчик задачи `spambot_check`."""

    async def __call__(self, job: Job) -> dict[str, Any]:
        """Спросить @SpamBot и записать результат в аккаунт.

        Args:
            job: Задача с заполненным `account_id`.

        Returns:
            `{"state": ..., "until": ...}` для журнала задач.

        Raises:
            ConflictError: Аккаунт не готов.
            FloodWait: Telegram просит подождать.
            SessionInvalidError: Сессия отозвана.
        """
        async def action(port, account_id: int) -> SpamStatus:
            reply = await port.spambot_message()
            status = parse_spambot_reply(reply)
            repo.save_spam_status(
                self._db, account_id,
                state=status.state, details=status.details,
            )
            log_event(
                self._db.conn, "info", "spambot_checked",
                account_id=account_id, state=status.state, until=status.until,
            )
            return status

        status = await self._with_port(job.account_id, action)
        if status.state == LIMITED and job.account_id is not None:
            quarantine.quarantine_account(self._db, int(job.account_id), "ограничение @SpamBot")
        return {"state": status.state, "until": status.until}
