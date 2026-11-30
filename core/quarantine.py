"""Карантин аккаунтов: реакция на PEER_FLOOD и ограничение @SpamBot.

Когда Telegram ограничивает аккаунт, панель сразу ставит его на паузу во всех
очередях (задачи не стартуют, пока пауза не кончится), снимает ждущие задачи,
переносит аккаунт в папку «Карантин» и пишет предупреждение в журнал.
Модуль только реагирует на ошибки: сам он ничего в Telegram не отправляет.
"""

from __future__ import annotations

import logging

from core import accounts as repo
from core import assignments as assignment_repo
from core import folders as folder_repo
from core.db import Database
from core.events import log_event

QUARANTINE_FOLDER = "Карантин"
PAUSE_SECONDS = 24 * 3600


def ensure_folder(db: Database) -> int:
    """Вернуть id корневой папки «Карантин», создав её при необходимости."""
    for node in folder_repo.tree(db.conn):
        if node["name"] == QUARANTINE_FOLDER:
            return int(node["id"])
    return folder_repo.create_folder(db, QUARANTINE_FOLDER)


def quarantine_account(db: Database, account_id: int, reason: str) -> bool:
    """Поставить аккаунт на паузу и перенести в «Карантин».

    Args:
        db: Открытая база.
        account_id: Аккаунт, на котором сработало ограничение.
        reason: Короткая причина для журнала и поля `last_error`.

    Returns:
        True, если карантин оформлен; сбой записи не ломает вызывающую задачу.
    """
    try:
        repo.note_flood_pause(db, account_id, PAUSE_SECONDS, reason=reason)
        with db.transaction() as tx:
            tx.execute(
                """UPDATE jobs SET status = 'cancelled',
                          finished_at = strftime('%Y-%m-%dT%H:%M:%fZ','now')
                    WHERE account_id = ? AND status = 'queued'""",
                (account_id,),
            )
        assignment_repo.assign(db, account_id, ensure_folder(db))
        log_event(db.conn, "warn", "account_quarantined",
                  account_id=account_id, reason=reason, hours=PAUSE_SECONDS // 3600)
    except Exception as exc:  # noqa: BLE001 — реакция на ошибку не должна её заменять
        logging.getLogger(__name__).warning("quarantine failed: %s", type(exc).__name__)
        return False
    return True
