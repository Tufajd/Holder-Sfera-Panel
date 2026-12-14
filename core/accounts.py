"""Аккаунты: репозиторий поверх таблицы accounts.

Сессия кладётся в базу только в зашифрованном виде, с AAD, привязанным к id
аккаунта. Состояние READY выставляется ровно в том же UPDATE, что и сессия,
поэтому промежуточного «READY без сессии» не существует.
"""

from __future__ import annotations

import re
import sqlite3
from datetime import datetime, timezone
from typing import Any

from core.crypto import Vault, session_aad
from core.db import Database
from core.errors import ConflictError, VaultError

NEW = "NEW"
AWAIT_CODE = "AWAIT_CODE"
AWAIT_PASSWORD = "AWAIT_PASSWORD"
READY = "READY"
ERROR = "ERROR"
CANCELLED = "CANCELLED"

ALL_STATES = {NEW, AWAIT_CODE, AWAIT_PASSWORD, READY, ERROR, CANCELLED}

_PHONE_RE = re.compile(r"^\+[1-9]\d{6,14}$")


def normalize_phone(raw: str) -> str:
    """Привести номер к виду `+79991234567`.

    Raises:
        ConflictError: Номер не похож на международный.
    """
    cleaned = re.sub(r"[\s()\-]", "", (raw or "").strip())
    if cleaned and not cleaned.startswith("+"):
        cleaned = "+" + cleaned
    if not _PHONE_RE.match(cleaned):
        raise ConflictError("номер должен быть в формате +79991234567")
    return cleaned


def create_account(db: Database, phone: str) -> int:
    """Завести запись в состоянии NEW.

    Raises:
        ConflictError: Такой живой номер уже есть.
    """
    phone = normalize_phone(phone)
    with db.transaction() as tx:
        existing = tx.execute(
            "SELECT id FROM accounts WHERE phone = ? AND deleted_at IS NULL", (phone,)
        ).fetchone()
        if existing is not None:
            raise ConflictError("этот номер уже добавлен")
        cur = tx.execute("INSERT INTO accounts(phone) VALUES (?)", (phone,))
        return int(cur.lastrowid or 0)


def get_account(conn: sqlite3.Connection, account_id: int) -> sqlite3.Row | None:
    """Вернуть строку аккаунта или None."""
    return conn.execute("SELECT * FROM accounts WHERE id = ?", (account_id,)).fetchone()


def list_accounts(
    conn: sqlite3.Connection, *, include_deleted: bool = False
) -> list[sqlite3.Row]:
    """Список аккаунтов по возрастанию id."""
    sql = "SELECT * FROM accounts"
    if not include_deleted:
        sql += " WHERE deleted_at IS NULL"
    sql += " ORDER BY id"
    return conn.execute(sql).fetchall()


def stats(conn: sqlite3.Connection) -> dict[str, int]:
    """Счётчики: всего аккаунтов, готовых и ограниченных Telegram."""
    row = conn.execute(
        """SELECT COUNT(*) AS total,
                  SUM(CASE WHEN auth_state = 'READY' THEN 1 ELSE 0 END) AS ready,
                  SUM(CASE WHEN spam_state = 'limited' THEN 1 ELSE 0 END) AS limited
             FROM accounts WHERE deleted_at IS NULL"""
    ).fetchone()
    return {
        "total": int(row["total"] or 0),
        "ready": int(row["ready"] or 0),
        "limited": int(row["limited"] or 0),
    }


def set_auth_state(
    db: Database,
    account_id: int,
    state: str,
    *,
    error: str | None = None,
    retry_after: int | None = None,
) -> None:
    """Перевести аккаунт в допустимое состояние, кроме READY.

    Raises:
        ConflictError: Неизвестное состояние, попытка поставить READY
            или отсутствующий аккаунт.
    """
    if state not in ALL_STATES:
        raise ConflictError(f"неизвестное состояние авторизации: {state}")
    if state == READY:
        raise ConflictError("READY ставится только вместе с сессией")
    with db.transaction() as tx:
        cur = tx.execute(
            """UPDATE accounts
                  SET auth_state = ?, last_error = ?, retry_after = ?,
                      updated_at = strftime('%Y-%m-%dT%H:%M:%fZ','now')
                WHERE id = ? AND deleted_at IS NULL""",
            (state, error, retry_after, account_id),
        )
        if cur.rowcount == 0:
            raise ConflictError("аккаунт не найден")


def mark_ready(
    db: Database,
    account_id: int,
    vault: Vault,
    *,
    session: str,
    dc_id: int | None,
    profile: dict[str, Any],
) -> None:
    """Единственный способ выставить READY: сессия и статус одним UPDATE."""
    if not session:
        raise VaultError("пустая сессия")
    blob = vault.encrypt(session.encode("utf-8"), session_aad(account_id))
    try:
        with db.transaction() as tx:
            cur = tx.execute(
                """UPDATE accounts
                      SET auth_state = 'READY',
                          session_enc = ?,
                          session_dc = ?,
                          tg_user_id = ?,
                          username = ?,
                          first_name = ?,
                          last_name = ?,
                          last_error = NULL,
                          retry_after = NULL,
                          synced_at = ?,
                          updated_at = strftime('%Y-%m-%dT%H:%M:%fZ','now')
                    WHERE id = ? AND deleted_at IS NULL""",
                (
                    blob,
                    dc_id,
                    profile.get("id"),
                    profile.get("username"),
                    profile.get("first_name"),
                    profile.get("last_name"),
                    profile.get("synced_at"),
                    account_id,
                ),
            )
            if cur.rowcount == 0:
                raise ConflictError("аккаунт не найден")
    except sqlite3.IntegrityError as exc:
        # tg_user_id уникален: повторный вход в уже добавленный аккаунт
        # не должен падать 500 — отдаём понятную ошибку в форму.
        raise ConflictError("Этот аккаунт уже есть в панели (совпал Telegram ID)") from exc


def update_session(
    db: Database, account_id: int, vault: Vault, *, session: str, dc_id: int | None
) -> None:
    """Заменить сохранённую сессию аккаунта (импорт пакета без дублей)."""
    if not session:
        raise VaultError("пустая сессия")
    blob = vault.encrypt(session.encode("utf-8"), session_aad(account_id))
    with db.transaction() as tx:
        cur = tx.execute(
            """UPDATE accounts
                  SET session_enc = ?, session_dc = ?,
                      updated_at = strftime('%Y-%m-%dT%H:%M:%fZ','now')
                WHERE id = ? AND deleted_at IS NULL""",
            (blob, dc_id, account_id),
        )
        if cur.rowcount == 0:
            raise ConflictError("аккаунт не найден")


def load_session(conn: sqlite3.Connection, account_id: int, vault: Vault) -> str:
    """Расшифровать сессию аккаунта.

    Raises:
        ConflictError: Аккаунт не найден.
        VaultError: Сессии нет или ключ не подошёл.
    """
    row = conn.execute(
        "SELECT session_enc FROM accounts WHERE id = ? AND deleted_at IS NULL", (account_id,)
    ).fetchone()
    if row is None:
        raise ConflictError("аккаунт не найден")
    if not row["session_enc"]:
        raise VaultError("у аккаунта нет сохранённой сессии")
    return vault.decrypt(row["session_enc"], session_aad(account_id)).decode("utf-8")


def update_profile(conn: sqlite3.Connection, account_id: int, profile: dict[str, Any]) -> None:
    """Обновить профиль аккаунта после синхронизации."""
    conn.execute(
        """UPDATE accounts
              SET tg_user_id = COALESCE(?, tg_user_id),
                  username = ?, first_name = ?, last_name = ?,
                  synced_at = ?,
                  updated_at = strftime('%Y-%m-%dT%H:%M:%fZ','now')
            WHERE id = ? AND deleted_at IS NULL""",
        (
            profile.get("id"),
            profile.get("username"),
            profile.get("first_name"),
            profile.get("last_name"),
            profile.get("synced_at"),
            account_id,
        ),
    )


def mark_synced(db: Database, account_id: int, profile: dict[str, Any]) -> None:
    """Сохранить профиль и снять паузу после успешной синхронизации.

    Args:
        db: Открытая база.
        account_id: Аккаунт.
        profile: Поля профиля и `synced_at`.
    """
    phone = _synced_phone(profile.get("phone"))
    with db.transaction() as tx:
        if phone is not None:
            taken = tx.execute(
                "SELECT 1 FROM accounts WHERE phone = ? AND id <> ? AND deleted_at IS NULL",
                (phone, account_id),
            ).fetchone()
            if taken is None:
                tx.execute(
                    "UPDATE accounts SET phone = ? WHERE id = ? AND deleted_at IS NULL",
                    (phone, account_id),
                )
        tx.execute(
            """UPDATE accounts
                  SET tg_user_id = COALESCE(?, tg_user_id),
                      username = ?, first_name = ?, last_name = ?,
                      synced_at = ?,
                      last_error = NULL,
                      retry_after = NULL,
                      sync_retry_at = NULL,
                      updated_at = strftime('%Y-%m-%dT%H:%M:%fZ','now')
                WHERE id = ? AND deleted_at IS NULL""",
            (
                profile.get("id"),
                profile.get("username"),
                profile.get("first_name"),
                profile.get("last_name"),
                profile.get("synced_at"),
                account_id,
            ),
        )


def _synced_phone(raw: Any) -> str | None:
    """Номер из профиля Telegram в виде `+7999...` или None, если он не пришёл."""
    if not raw:
        return None
    try:
        return normalize_phone(str(raw))
    except ConflictError:
        return None


def note_flood_pause(
    db: Database, account_id: int, seconds: int, *, reason: str | None = None
) -> None:
    """Поставить паузу фоновых проверок до конца FLOOD_WAIT.

    Args:
        db: Открытая база.
        account_id: Аккаунт.
        seconds: Сколько секунд просил подождать Telegram.
        reason: Текст в `last_error`; по умолчанию `FLOOD_WAIT n`.
    """
    pause = max(1, int(seconds))
    with db.transaction() as tx:
        tx.execute(
            """UPDATE accounts
                  SET last_error = ?,
                      retry_after = ?,
                      sync_retry_at = strftime('%Y-%m-%dT%H:%M:%fZ','now',?),
                      updated_at = strftime('%Y-%m-%dT%H:%M:%fZ','now')
                WHERE id = ? AND deleted_at IS NULL""",
            (reason or f"FLOOD_WAIT {pause}", pause, f"+{pause} seconds", account_id),
        )


def require_ready(db: Database, account_id: int | None) -> sqlite3.Row:
    """Вернуть аккаунт, готовый к сетевой операции.

    Args:
        db: Открытая база.
        account_id: Аккаунт из задачи.

    Returns:
        Строка аккаунта с полем `paused`.

    Raises:
        ConflictError: Нет аккаунта, он не авторизован или на паузе.
    """
    if account_id is None:
        raise ConflictError("задача без аккаунта")
    row = db.conn.execute(
        """SELECT *, (sync_retry_at IS NOT NULL
                      AND sync_retry_at > strftime('%Y-%m-%dT%H:%M:%fZ','now')) AS paused
             FROM accounts WHERE id = ?""",
        (account_id,),
    ).fetchone()
    if row is None or row["deleted_at"] is not None:
        raise ConflictError("аккаунт не найден")
    if row["auth_state"] != READY:
        raise ConflictError(f"аккаунт не готов: {row['auth_state']}")
    if row["paused"]:
        raise ConflictError("пауза после FLOOD_WAIT")
    return row


def save_spam_status(
    db: Database, account_id: int, *, state: str, details: str | None
) -> None:
    """Записать результат проверки у @SpamBot.

    Args:
        db: Открытая база.
        account_id: Аккаунт.
        state: `free`, `limited` или `unknown`.
        details: Ответ бота без лишних деталей, до 500 символов.
    """
    with db.transaction() as tx:
        tx.execute(
            """UPDATE accounts
                  SET spam_state = ?,
                      spam_details = ?,
                      spam_checked_at = strftime('%Y-%m-%dT%H:%M:%fZ','now'),
                      updated_at = strftime('%Y-%m-%dT%H:%M:%fZ','now')
                WHERE id = ? AND deleted_at IS NULL""",
            (state, (details or "")[:500] or None, account_id),
        )


# Допустимая длина полей оформления (символы), ТЗ: имя 64, эмодзи 16, метка 32, заметка 512.
CUSTOM_LIMITS = {"name": 64, "emoji": 16, "tag": 32, "note": 512}


def set_customization(
    conn: sqlite3.Connection,
    account_id: int,
    *,
    name: str | None = None,
    emoji: str | None = None,
    tag: str | None = None,
    color: str | None = None,
    note: str | None = None,
) -> None:
    """Сохранить отображаемые поля аккаунта, не трогая Telegram.

    Args:
        conn: Соединение с базой.
        account_id: Аккаунт.
        name: Своё имя в панели, до 64 символов.
        emoji: Эмодзи рядом с именем, до 16 символов.
        tag: Короткая метка, до 32 символов.
        color: Цвет блока в виде `#rrggbb` или пусто.
        note: Заметка, до 512 символов.

    Raises:
        ConflictError: Поле слишком длинное или цвет не `#rrggbb`.
    """
    cleaned = {
        "custom_name": _custom_field(name, CUSTOM_LIMITS["name"], "имя"),
        "custom_emoji": _custom_field(emoji, CUSTOM_LIMITS["emoji"], "эмодзи"),
        "custom_tag": _custom_field(tag, CUSTOM_LIMITS["tag"], "метка"),
        "custom_color": _custom_color(color),
        "custom_note": _custom_field(note, CUSTOM_LIMITS["note"], "заметка"),
    }
    assignments = ", ".join(f"{column} = ?" for column in cleaned)
    conn.execute(
        f"""UPDATE accounts
               SET {assignments},
                   updated_at = strftime('%Y-%m-%dT%H:%M:%fZ','now')
             WHERE id = ? AND deleted_at IS NULL""",
        (*cleaned.values(), account_id),
    )


def _custom_field(value: str | None, limit: int, title: str) -> str | None:
    """Обрезать пробелы и проверить длину пользовательского поля."""
    text = (value or "").strip()
    if len(text) > limit:
        raise ConflictError(f"{title}: не больше {limit} символов")
    return text or None


def _custom_color(value: str | None) -> str | None:
    """Разрешить только hex-цвет вида `#rrggbb`."""
    text = (value or "").strip()
    if not text:
        return None
    if not re.fullmatch(r"#[0-9a-fA-F]{6}", text):
        raise ConflictError("цвет должен быть в формате #rrggbb")
    return text.lower()


AVATAR_FALLBACK = "@fallback"


def set_avatar(conn: sqlite3.Connection, account_id: int, path: str | None) -> None:
    """Записать путь к скачанному аватару или очистить его."""
    conn.execute(
        """UPDATE accounts
               SET avatar_path = ?,
                   updated_at = strftime('%Y-%m-%dT%H:%M:%fZ','now')
             WHERE id = ? AND deleted_at IS NULL""",
        (path, account_id),
    )


def is_fallback_avatar(path: str | None) -> bool:
    """Это метка «профиль недоступен», а не файл на диске."""
    return bool(path) and path == AVATAR_FALLBACK


def set_avatar_fallback(conn: sqlite3.Connection, account_id: int) -> None:
    """Держать за профилем заглушку, пока не придёт настоящее фото.

    Сессия отозвана или аккаунт забанен: профиль больше не отвечает, и
    пустое место в карточке заменяется одинаковой картинкой.
    """
    set_avatar(conn, account_id, AVATAR_FALLBACK)


def expected_confirmations(row: sqlite3.Row) -> set[str]:
    """Варианты подтверждения удаления: номер и username в нижнем регистре."""
    username = row["username"]
    return {row["phone"], username.lower()} if username else {row["phone"]}


def verify_deletion(row: sqlite3.Row, confirm: str) -> None:
    """Проверить, что пользователь ввёл номер или username аккаунта.

    Args:
        row: Строка аккаунта из базы.
        confirm: Введённое подтверждение.

    Raises:
        ConflictError: Подтверждение не совпало.
    """
    if (confirm or "").strip().lower() not in expected_confirmations(row):
        raise ConflictError("подтверждение не совпадает с номером или username")


def soft_delete(db: Database, account_id: int, confirm: str) -> None:
    """Пометить аккаунт удалённым и стереть сессию.

    Args:
        db: Открытая база.
        account_id: Удаляемый аккаунт.
        confirm: Номер или username для подтверждения.

    Raises:
        ConflictError: Аккаунт не найден или подтверждение не совпало.
    """
    with db.transaction() as tx:
        row = tx.execute(
            "SELECT phone, username FROM accounts WHERE id = ? AND deleted_at IS NULL",
            (account_id,),
        ).fetchone()
        if row is None:
            raise ConflictError("аккаунт не найден")
        verify_deletion(row, confirm)
        tx.execute(
            "DELETE FROM account_folders WHERE account_id = ?", (account_id,)
        )
        tx.execute(
            "DELETE FROM account_proxies WHERE account_id = ?", (account_id,)
        )
        tx.execute(
            """UPDATE jobs
                  SET status = 'cancelled',
                      error = COALESCE(error, 'аккаунт удалён'),
                      finished_at = strftime('%Y-%m-%dT%H:%M:%fZ','now')
                WHERE account_id = ? AND status IN ('queued','running')""",
            (account_id,),
        )
        profile_row = tx.execute(
            "SELECT device_profile_id FROM accounts WHERE id = ?", (account_id,)
        ).fetchone()
        profile_id = (
            int(profile_row["device_profile_id"])
            if profile_row is not None and profile_row["device_profile_id"] is not None
            else None
        )
        tx.execute(
            """UPDATE accounts
                  SET deleted_at = strftime('%Y-%m-%dT%H:%M:%fZ','now'),
                      auth_state = 'CANCELLED',
                      session_enc = NULL,
                      avatar_path = NULL,
                      proxy_mode = 'panel',
                      proxy_id = NULL,
                      device_profile_id = NULL,
                      device_profile_applied_at = NULL,
                      updated_at = strftime('%Y-%m-%dT%H:%M:%fZ','now')
                WHERE id = ?""",
            (account_id,),
        )
        if profile_id is not None:
            tx.execute(
                "UPDATE device_profiles SET state = 'free', updated_at = strftime('%s','now') "
                "WHERE id = ? AND state = 'assigned'",
                (profile_id,),
            )
            tx.execute(
                "DELETE FROM device_profile_reservations WHERE profile_id = ?", (profile_id,)
            )
            tx.execute(
                "INSERT INTO device_profile_log(profile_id, account_id, action, detail, ts) "
                "VALUES (?, ?, 'released', 'account deleted', strftime('%s','now'))",
                (profile_id, account_id),
            )


# поиск


def _text_fields(row: sqlite3.Row) -> list[str]:
    """Текстовые поля аккаунта, по которым ищет панель (без регистра)."""
    keys = ("custom_name", "custom_tag", "first_name", "last_name", "username")
    return [(row[key] or "").casefold() for key in keys]


def _token_matches(row: sqlite3.Row, token: str) -> bool:
    """Подходит ли аккаунт под одно слово запроса.

    `+1` — номер начинается с +1 или `+1` есть в названии и метке;
    `@name` — username; цифры — часть номера или id; остальное — текст.
    """
    needle = re.sub(r"[\s()\-]", "", token.casefold()) if token[:1] in "+0123456789" else token.casefold()
    texts = _text_fields(row)
    phone = row["phone"] or ""
    if needle.startswith("@"):
        name = needle[1:]
        username = (row["username"] or "").casefold()
        return bool(username) if not name else name in username
    if needle.startswith("+"):
        digits = re.sub(r"\D", "", needle)
        return phone.startswith("+" + digits) or any(needle in text for text in texts)
    if needle.isdigit():
        number = re.sub(r"\D", "", phone)
        by_phone = number.startswith(needle) if len(needle) < 2 else needle in number
        by_id = str(row["tg_user_id"] or "").startswith(needle)
        return by_phone or by_id or any(needle in text for text in texts)
    return any(needle in text for text in texts)


def filter_accounts(rows: list[sqlite3.Row], query: str | None) -> list[sqlite3.Row]:
    """Оставить аккаунты, подходящие под все слова запроса.

    Args:
        rows: Аккаунты из списка или папки.
        query: Строка поиска; пустая означает «без фильтра».

    Returns:
        Подходящие строки в исходном порядке.
    """
    tokens = (query or "").split()
    if not tokens:
        return list(rows)
    return [row for row in rows if all(_token_matches(row, token) for token in tokens)]


# отображение

HEX_COLOR = re.compile(r"^#[0-9a-fA-F]{6}$")

# Уровень состояния для цветной точки и тепловой карты.
STATE_LEVEL = {
    "READY": "ok",
    "AWAIT_CODE": "warn",
    "AWAIT_PASSWORD": "warn",
    "ERROR": "err",
    "CANCELLED": "err",
    "NEW": "idle",
}


def display_phone(phone: str | None) -> str:
    """Номер с маской: `+7 ••• 0001` (первая цифра и последние четыре)."""
    digits = re.sub(r"\D", "", phone or "")
    if len(digits) <= 4:
        return "•••"
    return f"+{digits[0]} ••• {digits[-4:]}"


def display_name(account: Any) -> str:
    """Имя для списков: своё имя, имя Telegram, @username или номер с маской."""
    custom = (account["custom_name"] or "").strip()
    if custom:
        return custom
    real = ((account["first_name"] or "") + " " + (account["last_name"] or "")).strip()
    if real:
        return real
    if account["username"]:
        return f"@{account['username']}"
    return display_phone(account["phone"])


def safe_color(value: str | None) -> str | None:
    """Цвет `#rrggbb` или None, если значение не подходит."""
    return value if value and HEX_COLOR.match(value) else None


def health(account: Any, *, stale_minutes: int = 0) -> tuple[str, str]:
    """Уровень здоровья аккаунта для тепловой карты и пояснение.

    Args:
        account: Строка аккаунта.
        stale_minutes: После скольки минут без синхронизации уровень жёлтый; 0 — не проверять.

    Returns:
        Пара `(ok | warn | err | idle, причина)`.
    """
    state = account["auth_state"]
    if state in ("ERROR", "CANCELLED"):
        return "err", account["last_error"] or "сессия слетела"
    if account["spam_state"] == "limited":
        return "err", "ограничен @SpamBot"
    if state == "NEW":
        return "idle", "не авторизован"
    if state != "READY":
        return "warn", "ждёт код или пароль"
    until = account["sync_retry_at"]
    if until and until > datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%fZ"):
        return "warn", account["last_error"] or "пауза"
    if account["last_error"]:
        return "warn", account["last_error"]
    if account["spam_state"] == "unknown":
        return "warn", "ответ @SpamBot не распознан"
    synced = account["synced_at"]
    if stale_minutes and synced:
        try:
            moment = datetime.fromisoformat(synced.replace("Z", "+00:00"))
            if (datetime.now(timezone.utc) - moment).total_seconds() > stale_minutes * 60:
                return "warn", "давно не синхронизирован"
        except ValueError:
            pass
    return "ok", "всё в порядке"
