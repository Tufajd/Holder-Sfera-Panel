"""Чекер профилей устройств: уникальность, валидность и зависшие резервы.

Чекер ничего не «чинит молча»: он возвращает список проблем, освобождает
только истёкшие резервации и пишет события в журнал (их подхватывают
алерты). Ручной запуск — кнопка «Проверить профили».
"""

from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Any

from core import device_profiles as profiles

SEVERITY = {"critical": "critical", "warning": "warning"}


@dataclass(frozen=True)
class ProfileIssue:
    key: str
    severity: str
    detail: str
    account_id: int | None = None
    profile_id: int | None = None


def inspect(conn) -> list[ProfileIssue]:
    """Найти проблемы профилей без побочных эффектов."""
    issues: list[ProfileIssue] = []
    issues += _missing_profiles(conn)
    issues += _assigned_twice(conn)
    issues += _invalid_profiles(conn)
    issues += _not_applied(conn)
    issues += _orphan_profiles(conn)
    issues += _expired_reservations(conn)
    return issues


def _missing_profiles(conn) -> list[ProfileIssue]:
    rows = conn.execute(
        "SELECT id FROM accounts WHERE deleted_at IS NULL AND device_profile_id IS NULL"
    ).fetchall()
    return [
        ProfileIssue(
            "profile.account_without_profile", "warning",
            "У аккаунта нет профиля устройства.", int(row["id"]), None,
        )
        for row in rows
    ]


def _assigned_twice(conn) -> list[ProfileIssue]:
    rows = conn.execute(
        """SELECT device_profile_id, COUNT(*) AS n FROM accounts
            WHERE deleted_at IS NULL AND device_profile_id IS NOT NULL
            GROUP BY device_profile_id HAVING n > 1"""
    ).fetchall()
    return [
        ProfileIssue(
            "profile.assigned_twice", "critical",
            f"Профиль {row['device_profile_id']} назначен {row['n']} аккаунтам.",
            None, int(row["device_profile_id"]),
        )
        for row in rows
    ]


def _invalid_profiles(conn) -> list[ProfileIssue]:
    rows = conn.execute(
        """SELECT id, platform, device_model, system_version, app_version
             FROM device_profiles
            WHERE device_model = '' OR system_version = '' OR app_version = ''
               OR platform NOT IN ('android','ios','windows','macos','linux')"""
    ).fetchall()
    return [
        ProfileIssue(
            "profile.invalid", "warning",
            f"Профиль {row['id']} содержит пустые или некорректные поля.",
            None, int(row["id"]),
        )
        for row in rows
    ]


def _not_applied(conn) -> list[ProfileIssue]:
    rows = conn.execute(
        """SELECT id, device_profile_id FROM accounts
            WHERE deleted_at IS NULL AND device_profile_id IS NOT NULL
              AND device_profile_applied_at IS NULL"""
    ).fetchall()
    return [
        ProfileIssue(
            "profile.not_applied", "warning",
            "Профиль назначен, но ещё не применён.",
            int(row["id"]), int(row["device_profile_id"]),
        )
        for row in rows
    ]


def _orphan_profiles(conn) -> list[ProfileIssue]:
    rows = conn.execute(
        """SELECT p.id FROM device_profiles p
            WHERE p.state = 'assigned' AND NOT EXISTS (
                SELECT 1 FROM accounts a
                 WHERE a.device_profile_id = p.id AND a.deleted_at IS NULL)"""
    ).fetchall()
    return [
        ProfileIssue(
            "profile.orphan", "warning",
            f"Профиль {row['id']} помечен assigned, но аккаунта нет.",
            None, int(row["id"]),
        )
        for row in rows
    ]


def _expired_reservations(conn) -> list[ProfileIssue]:
    now = time.time()
    rows = conn.execute(
        "SELECT profile_id FROM device_profile_reservations WHERE expires_at <= ?",
        (now,),
    ).fetchall()
    return [
        ProfileIssue(
            "profile.reservation_expired", "warning",
            f"Резервация профиля {row['profile_id']} истекла и будет освобождена.",
            None, int(row["profile_id"]),
        )
        for row in rows
    ]


def run_check(db) -> dict[str, Any]:
    """Освободить зависшие резервы, записать конфликты и вернуть сводку."""
    released = profiles.release_expired(db)
    issues = inspect(db.conn)
    for issue in issues:
        if issue.key == "profile.reservation_expired" and released:
            continue
        profiles.log_conflict(
            db, issue.key.upper().replace(".", "_"), issue.detail,
            account_id=issue.account_id,
        )
    return {
        "ok": True,
        "issues": len(issues),
        "released": released,
        "items": [
            {
                "key": issue.key, "severity": issue.severity, "detail": issue.detail,
                "account_id": issue.account_id, "profile_id": issue.profile_id,
            }
            for issue in issues
        ],
    }
