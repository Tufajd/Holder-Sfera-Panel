"""Папки с вложенностью.

Циклы запрещены на уровне логики: перед перемещением проверяем, что новый
родитель не лежит в поддереве самой папки. Проверка и запись идут в одной
транзакции BEGIN IMMEDIATE, поэтому параллельный запрос не проскочит.
"""

from __future__ import annotations

import sqlite3
from typing import Any

from core.db import Database
from core.errors import FolderError

MAX_DEPTH = 8
MAX_NAME = 64
MAX_EMOJI = 8


# --- проверки -------------------------------------------------------


def _clean_name(name: str) -> str:
    """Обрезать и проверить имя папки."""
    cleaned = (name or "").strip()
    if not cleaned:
        raise FolderError("пустое имя папки")
    if len(cleaned) > MAX_NAME:
        raise FolderError(f"имя папки длиннее {MAX_NAME} символов")
    return cleaned


def _clean_emoji(value: str | None) -> str | None:
    """Проверить эмодзи папки: пусто или до 8 символов.

    Raises:
        FolderError: Эмодзи длиннее лимита.
    """
    cleaned = (value or "").strip()
    if len(cleaned) > MAX_EMOJI:
        raise FolderError(f"эмодзи папки длиннее {MAX_EMOJI} символов")
    return cleaned or None


def _require_folder(conn: sqlite3.Connection, folder_id: int) -> sqlite3.Row:
    """Вернуть папку или поднять FolderError."""
    row = conn.execute("SELECT * FROM folders WHERE id = ?", (folder_id,)).fetchone()
    if row is None:
        raise FolderError("папка не найдена")
    return row


def _depth(conn: sqlite3.Connection, folder_id: int) -> int:
    """Глубина папки: у корня 0."""
    row = conn.execute(
        """WITH RECURSIVE up(id, lvl) AS (
               SELECT id, 0 FROM folders WHERE id = ?
               UNION ALL
               SELECT f.parent_id, up.lvl + 1
                 FROM folders f JOIN up ON f.id = up.id
                WHERE f.parent_id IS NOT NULL
           )
           SELECT MAX(lvl) AS d FROM up""",
        (folder_id,),
    ).fetchone()
    return int(row["d"] or 0)


def _height(conn: sqlite3.Connection, folder_id: int) -> int:
    """Высота поддерева: у листа 0."""
    row = conn.execute(
        """WITH RECURSIVE down(id, lvl) AS (
               SELECT id, 0 FROM folders WHERE id = ?
               UNION ALL
               SELECT f.id, down.lvl + 1
                 FROM folders f JOIN down ON f.parent_id = down.id
           )
           SELECT MAX(lvl) AS h FROM down""",
        (folder_id,),
    ).fetchone()
    return int(row["h"] or 0)


def _is_descendant(conn: sqlite3.Connection, ancestor_id: int, candidate_id: int) -> bool:
    """Лежит ли candidate в поддереве ancestor."""
    row = conn.execute(
        """WITH RECURSIVE sub(id) AS (
               SELECT id FROM folders WHERE id = ?
               UNION ALL
               SELECT f.id FROM folders f JOIN sub ON f.parent_id = sub.id
           )
           SELECT 1 AS hit FROM sub WHERE id = ? LIMIT 1""",
        (ancestor_id, candidate_id),
    ).fetchone()
    return row is not None


def _check_new_parent(conn: sqlite3.Connection, parent_id: int) -> None:
    """Проверить, что родитель существует и не упрётся в лимит глубины."""
    _require_folder(conn, parent_id)
    if _depth(conn, parent_id) + 1 >= MAX_DEPTH:
        raise FolderError(f"вложенность больше {MAX_DEPTH} уровней")


def _check_move(conn: sqlite3.Connection, folder_id: int, new_parent_id: int) -> None:
    """Запретить перенос папки внутрь собственного поддерева."""
    _require_folder(conn, folder_id)
    if new_parent_id == folder_id:
        raise FolderError("папка не может быть родителем самой себе")
    _check_new_parent(conn, new_parent_id)
    if _is_descendant(conn, folder_id, new_parent_id):
        raise FolderError("нельзя переместить папку внутрь её же поддерева")
    if _depth(conn, new_parent_id) + 1 + _height(conn, folder_id) >= MAX_DEPTH:
        raise FolderError(f"вложенность больше {MAX_DEPTH} уровней")


# --- чтение ---------------------------------------------------------


def get_folder(conn: sqlite3.Connection, folder_id: int) -> sqlite3.Row | None:
    """Вернуть папку или None."""
    return conn.execute("SELECT * FROM folders WHERE id = ?", (folder_id,)).fetchone()


def tree(conn: sqlite3.Connection) -> list[dict[str, Any]]:
    """Собрать вложенное дерево папок для шаблонов и API."""
    rows = conn.execute(
        "SELECT id, parent_id, name, emoji, position FROM folders "
        "ORDER BY position, name COLLATE NOCASE"
    ).fetchall()
    nodes: dict[int, dict[str, Any]] = {
        row["id"]: {
            "id": row["id"],
            "name": row["name"],
            "emoji": row["emoji"],
            "parent_id": row["parent_id"],
            "position": row["position"],
            "children": [],
        }
        for row in rows
    }
    roots: list[dict[str, Any]] = []
    for node in nodes.values():
        parent = nodes.get(node["parent_id"])
        if parent is None:
            roots.append(node)
        else:
            parent["children"].append(node)
    return roots


def path_of(conn: sqlite3.Connection, folder_id: int) -> str:
    """Полный путь папки: «Работа / Клиенты / 2026»."""
    rows = conn.execute(
        """WITH RECURSIVE up(id, parent_id, name, lvl) AS (
               SELECT id, parent_id, name, 0 FROM folders WHERE id = ?
               UNION ALL
               SELECT f.id, f.parent_id, f.name, up.lvl + 1
                 FROM folders f JOIN up ON f.id = up.parent_id
           )
           SELECT name FROM up ORDER BY lvl DESC""",
        (folder_id,),
    ).fetchall()
    return " / ".join(row["name"] for row in rows)


# --- изменения ------------------------------------------------------


def create_folder(
    db: Database,
    name: str,
    parent_id: int | None = None,
    position: int | None = None,
    emoji: str | None = None,
) -> int:
    """Создать папку в корне или внутри указанной.

    Args:
        db: Открытая база.
        name: Имя папки, уникальное среди соседей.
        parent_id: Родитель или None для корня.
        position: Позиция сортировки, по умолчанию в конец.
        emoji: Необязательный эмодзи до 8 символов.

    Returns:
        id новой папки.

    Raises:
        FolderError: Пустое имя, дубликат, нет родителя или превышена глубина.
    """
    cleaned = _clean_name(name)
    icon = _clean_emoji(emoji)
    with db.transaction() as tx:
        if parent_id is not None:
            _check_new_parent(tx, parent_id)
        order = position if position is not None else _next_position(tx, parent_id)
        try:
            cursor = tx.execute(
                "INSERT INTO folders(parent_id, name, position, emoji) "
                "VALUES (?, ?, ?, ?)",
                (parent_id, cleaned, order, icon),
            )
        except sqlite3.IntegrityError as exc:
            raise FolderError(f"папка «{cleaned}» здесь уже есть") from exc
        return int(cursor.lastrowid or 0)


def _next_position(conn: sqlite3.Connection, parent_id: int | None) -> int:
    """Позиция в конец списка соседей."""
    row = conn.execute(
        "SELECT COALESCE(MAX(position), -1) + 1 AS p FROM folders WHERE parent_id IS ?",
        (parent_id,),
    ).fetchone()
    return int(row["p"])


def rename_folder(db: Database, folder_id: int, name: str) -> None:
    """Переименовать папку.

    Raises:
        FolderError: Папки нет или имя занято у соседей.
    """
    cleaned = _clean_name(name)
    with db.transaction() as tx:
        _require_folder(tx, folder_id)
        try:
            tx.execute(
                "UPDATE folders SET name = ?, "
                "updated_at = strftime('%Y-%m-%dT%H:%M:%fZ','now') WHERE id = ?",
                (cleaned, folder_id),
            )
        except sqlite3.IntegrityError as exc:
            raise FolderError(f"папка «{cleaned}» здесь уже есть") from exc


def set_emoji(db: Database, folder_id: int, emoji: str | None) -> None:
    """Поставить или убрать эмодзи папки.

    Raises:
        FolderError: Папки нет или эмодзи слишком длинный.
    """
    icon = _clean_emoji(emoji)
    with db.transaction() as tx:
        _require_folder(tx, folder_id)
        tx.execute(
            "UPDATE folders SET emoji = ?, "
            "updated_at = strftime('%Y-%m-%dT%H:%M:%fZ','now') WHERE id = ?",
            (icon, folder_id),
        )


def move_folder(db: Database, folder_id: int, new_parent_id: int | None) -> None:
    """Переместить папку, не создавая циклов.

    Raises:
        FolderError: Цикл, нет папки или превышена глубина.
    """
    with db.transaction() as tx:
        if new_parent_id is None:
            _require_folder(tx, folder_id)
        else:
            _check_move(tx, folder_id, new_parent_id)
        tx.execute(
            "UPDATE folders SET parent_id = ?, "
            "updated_at = strftime('%Y-%m-%dT%H:%M:%fZ','now') WHERE id = ?",
            (new_parent_id, folder_id),
        )


def update_folder(
    db: Database, folder_id: int, name: str, emoji: str | None, parent_id: int | None
) -> None:
    """Изменить имя, эмодзи и родителя папки одной транзакцией.

    Если что-то не прошло (дубликат, цикл, глубина), не меняется ничего.

    Raises:
        FolderError: Папки нет, имя занято, цикл или превышена глубина.
    """
    cleaned = _clean_name(name)
    icon = _clean_emoji(emoji)
    with db.transaction() as tx:
        row = _require_folder(tx, folder_id)
        if parent_id != row["parent_id"] and parent_id is not None:
            _check_move(tx, folder_id, parent_id)
        try:
            tx.execute(
                "UPDATE folders SET name = ?, emoji = ?, parent_id = ?, "
                "updated_at = strftime('%Y-%m-%dT%H:%M:%fZ','now') WHERE id = ?",
                (cleaned, icon, parent_id, folder_id),
            )
        except sqlite3.IntegrityError as exc:
            raise FolderError(f"папка «{cleaned}» здесь уже есть") from exc


def delete_folder(db: Database, folder_id: int) -> int:
    """Удалить папку вместе с поддеревом.

    Args:
        db: Открытая база.
        folder_id: Корень удаляемого поддерева.

    Returns:
        Сколько папок удалено.

    Raises:
        FolderError: Папки нет.
    """
    with db.transaction() as tx:
        count = _count_subtree(tx, folder_id)
        if count == 0:
            raise FolderError("папка не найдена")
        tx.execute("DELETE FROM folders WHERE id = ?", (folder_id,))
        return count


def _count_subtree(conn: sqlite3.Connection, folder_id: int) -> int:
    """Сколько папок в поддереве, включая саму."""
    row = conn.execute(
        """WITH RECURSIVE sub(id) AS (
               SELECT id FROM folders WHERE id = ?
               UNION ALL
               SELECT f.id FROM folders f JOIN sub ON f.parent_id = sub.id
           )
           SELECT COUNT(*) AS n FROM sub""",
        (folder_id,),
    ).fetchone()
    return int(row["n"])
