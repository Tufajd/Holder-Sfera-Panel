"""Статус аккаунта для интерфейса: enum, флаг карантина и порядок вывода.

Всё вычисляется из колонок (`auth_state`, `spam_state`, `last_error`,
`synced_at`, `spam_checked_at`, `reg_date`, `reg_error`) и принадлежности к
папке «Карантин». Ошибка даты регистрации статус не меняет: она лишь
поднимает флаг `reg_error` для оранжевой клетки тепловой карты.

Статусы: `ok`, `risk`, `banned`, `unauthorized`. Флаг `quarantine`
независим от статуса: он включается при ограничении @SpamBot или когда
аккаунт лежит в папке «Карантин» (туда его переносит PEER_FLOOD).
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Iterable

from core import accounts as repo
from core import regdate
from core.errors import BAN_TEXT
from core.quarantine import QUARANTINE_FOLDER

OK, RISK, BANNED, UNAUTHORIZED = "ok", "risk", "banned", "unauthorized"
STATUSES = (OK, RISK, BANNED, UNAUTHORIZED)
STATUS_LABELS = {
    OK: "в порядке",
    RISK: "риск",
    BANNED: "забанен",
    UNAUTHORIZED: "не авторизован",
}


@dataclass(frozen=True)
class AccountState:
    """Итоговое состояние одного аккаунта.

    Attributes:
        status: Один из `STATUSES`.
        quarantine: Аккаунт в карантине.
        reason: Короткое пояснение для подсказки.
        last_check_at: Время последней проверки (синхронизация или @SpamBot), ISO или пусто.
        reg_error: Дату регистрации не удалось определить (оранжевая клетка карты).
    """

    status: str
    quarantine: bool
    reason: str
    last_check_at: str
    reg_error: bool = False

    @property
    def group(self) -> int:
        """Приоритет вывода: 0 бан или карантин, 1 риск, 2 остальные."""
        if self.status == BANNED or self.quarantine:
            return 0
        return 1 if self.status == RISK else 2

    @property
    def label(self) -> str:
        """Подпись статуса для бейджа; карантин выводится отдельной меткой."""
        return STATUS_LABELS.get(self.status, self.status)


def last_check(account: Any) -> str:
    """Самое позднее из `synced_at` и `spam_checked_at`."""
    return max(account["synced_at"] or "", account["spam_checked_at"] or "")


def compute_state(account: Any, *, in_quarantine_folder: bool = False, stale_minutes: int = 0) -> AccountState:
    """Вычислить статус и флаг карантина аккаунта.

    Args:
        account: Строка из `accounts`.
        in_quarantine_folder: Аккаунт лежит в папке «Карантин».
        stale_minutes: Через сколько минут без синхронизации статус `risk`; 0 — не проверять.
    """
    checked = last_check(account)
    state = account["auth_state"]
    if state == repo.ERROR and BAN_TEXT in (account["last_error"] or ""):
        return AccountState(BANNED, False, BAN_TEXT, checked)
    if state != repo.READY:
        reason = "сессия слетела" if state == repo.ERROR else "не авторизован"
        return AccountState(UNAUTHORIZED, False, account["last_error"] or reason, checked)
    quarantine = in_quarantine_folder or account["spam_state"] == "limited"
    level, why = repo.health(account, stale_minutes=stale_minutes)
    if quarantine:
        return AccountState(RISK, True, "карантин: " + (why if level != "ok" else "ограничение"), checked)
    flag = regdate.has_error(account)
    if level == "ok":
        return AccountState(OK, False, why, checked, flag)
    return AccountState(RISK, False, why, checked, flag)


def states_for(conn, accounts: Iterable[Any], *, stale_minutes: int = 0) -> dict[int, AccountState]:
    """Состояния всех переданных аккаунтов одним проходом."""
    from core import assignments as assignment_repo

    folders = assignment_repo.folders_by_account(conn)
    result: dict[int, AccountState] = {}
    for account in accounts:
        in_q = any(f["name"] == QUARANTINE_FOLDER for f in folders.get(int(account["id"]), []))
        result[int(account["id"])] = compute_state(account, in_quarantine_folder=in_q, stale_minutes=stale_minutes)
    return result


def sort_accounts(accounts: list[Any], states: dict[int, AccountState]) -> list[Any]:
    """Порядок из ТЗ: бан и карантин, затем риск, затем остальные; внутри группы
    по последней проверке (новые первыми), при равенстве по id."""
    ordered = sorted(accounts, key=lambda a: int(a["id"]))
    ordered.sort(key=lambda a: states[int(a["id"])].last_check_at, reverse=True)
    ordered.sort(key=lambda a: states[int(a["id"])].group)
    return ordered
