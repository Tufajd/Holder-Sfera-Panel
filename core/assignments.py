"""Привязка аккаунта к папке: у аккаунта может быть только одна папка.

Выбор новой папки заменяет старую в одной транзакции. Повторный выбор
той же папки ничего не меняет, поэтому кнопку можно нажимать дважды.
Все проверки существования идут в той же транзакции, что и запись.
"""

from __future__ import annotations

import sqlite3

from core.db import Database
from core.errors import ConflictError, FolderError


def _require_account(conn: sqlite3.Connection, account_id: int) -> None:
    """Проверить, что аккаунт существует и не удалён."""
    row = conn.execute(
        "SELECT id FROM accounts WHERE id = ? AND deleted_at IS NULL", (account_id,)
    ).fetchone()
    if row is None:
        raise ConflictError("аккаунт не найден")


def _require_folder(conn: sqlite3.Connection, folder_id: int) -> None:
    """Проверить, что папка существует."""
    row = conn.execute("SELECT id FROM folders WHERE id = ?", (folder_id,)).fetchone()
    if row is None:
        raise FolderError("папка не найдена")


def assign(db: Database, account_id: int, folder_id: int) -> bool:
    """Переместить аккаунт в папку, заменив прежнюю.

    Args:
        db: Открытая база.
        account_id: Живой аккаунт.
        folder_id: Существующая папка.

    Returns:
        True, если папка изменилась; False, если аккаунт уже в ней.

    Raises:
        ConflictError: Аккаунт не найден или удалён.
        FolderError: Папки нет.
    """
    with db.transaction() as tx:
        _require_account(tx, account_id)
        _require_folder(tx, folder_id)
        current = tx.execute(
            "SELECT folder_id FROM account_folders WHERE account_id = ?",
            (account_id,),
        ).fetchone()
        if current is not None and int(current["folder_id"]) == folder_id:
            return False
        tx.execute(
            "DELETE FROM account_folders WHERE account_id = ?", (account_id,)
        )
        tx.execute(
            "INSERT INTO account_folders(account_id, folder_id) VALUES (?, ?)",
            (account_id, folder_id),
        )
        return True


def unassign(db: Database, account_id: int, folder_id: int) -> bool:
    """Убрать аккаунт из папки.

    Returns:
        True, если связь была и её удалили.
    """
    with db.transaction() as tx:
        cursor = tx.execute(
            "DELETE FROM account_folders WHERE account_id = ? AND folder_id = ?",
            (account_id, folder_id),
        )
        return cursor.rowcount > 0


def folder_ids(conn: sqlite3.Connection, account_id: int) -> set[int]:
    """Множество id папок аккаунта (на практике не больше одной)."""
    rows = conn.execute(
        "SELECT folder_id FROM account_folders WHERE account_id = ?", (account_id,)
    ).fetchall()
    return {int(row["folder_id"]) for row in rows}


def folders_of(conn: sqlite3.Connection, account_id: int) -> list[sqlite3.Row]:
    """Папки аккаунта по алфавиту."""
    return conn.execute(
        """SELECT f.* FROM account_folders af
             JOIN folders f ON f.id = af.folder_id
            WHERE af.account_id = ?
            ORDER BY f.name COLLATE NOCASE""",
        (account_id,),
    ).fetchall()


def folders_by_account(conn: sqlite3.Connection) -> dict[int, list[sqlite3.Row]]:
    """Папки всех живых аккаунтов одним запросом: id → список папок."""
    rows = conn.execute(
        """SELECT af.account_id, f.id, f.name, f.emoji
             FROM account_folders af
             JOIN folders f ON f.id = af.folder_id
             JOIN accounts a ON a.id = af.account_id AND a.deleted_at IS NULL
            ORDER BY f.name COLLATE NOCASE"""
    ).fetchall()
    grouped: dict[int, list[sqlite3.Row]] = {}
    for row in rows:
        grouped.setdefault(int(row["account_id"]), []).append(row)
    return grouped


def accounts_in_folder(
    conn: sqlite3.Connection, folder_id: int, *, include_subfolders: bool = True
) -> list[sqlite3.Row]:
    """Живые аккаунты папки, по возрастанию id.

    Args:
        conn: Соединение с базой.
        folder_id: Папка-фильтр.
        include_subfolders: Считать ли вложенные папки (по умолчанию да).

    Returns:
        Строки аккаунтов без дублей: в поддереве аккаунт встречается один
        раз, даже если фильтр включает несколько папок.
    """
    if not include_subfolders:
        return conn.execute(
            """SELECT a.* FROM accounts a
                 JOIN account_folders af ON af.account_id = a.id
                WHERE af.folder_id = ? AND a.deleted_at IS NULL
                ORDER BY a.id""",
            (folder_id,),
        ).fetchall()
    return conn.execute(
        """WITH RECURSIVE sub(id) AS (
               SELECT id FROM folders WHERE id = ?
               UNION ALL
               SELECT f.id FROM folders f JOIN sub ON f.parent_id = sub.id
           )
           SELECT DISTINCT a.* FROM accounts a
             JOIN account_folders af ON af.account_id = a.id
            WHERE af.folder_id IN (SELECT id FROM sub)
              AND a.deleted_at IS NULL
            ORDER BY a.id""",
        (folder_id,),
    ).fetchall()


def counts_with_subfolders(conn: sqlite3.Connection) -> dict[int, int]:
    """Сколько живых аккаунтов в каждой папке с учётом вложенных."""
    rows = conn.execute(
        """WITH RECURSIVE subtree(root_id, id) AS (
               SELECT id, id FROM folders
               UNION ALL
               SELECT s.root_id, f.id
                 FROM folders f JOIN subtree s ON f.parent_id = s.id
           )
           SELECT s.root_id AS folder_id, COUNT(DISTINCT af.account_id) AS n
             FROM subtree s
             JOIN account_folders af ON af.folder_id = s.id
             JOIN accounts a ON a.id = af.account_id AND a.deleted_at IS NULL
            GROUP BY s.root_id"""
    ).fetchall()
    return {int(row["folder_id"]): int(row["n"]) for row in rows}


def assign_many(db: Database, account_ids: list[int], folder_id: int | None) -> int:
    """Переместить сразу несколько аккаунтов в папку или убрать из папок.

    Args:
        db: Открытая база.
        account_ids: Выбранные аккаунты; удалённые и несуществующие пропускаются.
        folder_id: Целевая папка или None, чтобы снять привязку.

    Returns:
        Сколько аккаунтов изменилось.

    Raises:
        ConflictError: Ничего не выбрано.
        FolderError: Папки нет.
    """
    ids = sorted({int(value) for value in account_ids})
    if not ids:
        raise ConflictError("выберите аккаунты")
    marks = ",".join("?" for _ in ids)
    with db.transaction() as tx:
        if folder_id is not None:
            _require_folder(tx, folder_id)
        live = [
            int(row["id"])
            for row in tx.execute(
                f"SELECT id FROM accounts WHERE deleted_at IS NULL AND id IN ({marks})", ids
            )
        ]
        changed = 0
        for account_id in live:
            if folder_id is None:
                changed += tx.execute(
                    "DELETE FROM account_folders WHERE account_id = ?", (account_id,)
                ).rowcount
                continue
            current = tx.execute(
                "SELECT folder_id FROM account_folders WHERE account_id = ?", (account_id,)
            ).fetchone()
            if current is not None and int(current["folder_id"]) == folder_id:
                continue
            tx.execute("DELETE FROM account_folders WHERE account_id = ?", (account_id,))
            tx.execute(
                "INSERT INTO account_folders(account_id, folder_id) VALUES (?, ?)",
                (account_id, folder_id),
            )
            changed += 1
        return changed


def accounts_without_folder(conn: sqlite3.Connection) -> list[sqlite3.Row]:
    """Живые аккаунты, которые не лежат ни в одной папке."""
    return conn.execute(
        """SELECT a.* FROM accounts a
            WHERE a.deleted_at IS NULL
              AND NOT EXISTS (SELECT 1 FROM account_folders af WHERE af.account_id = a.id)
            ORDER BY a.id"""
    ).fetchall()
