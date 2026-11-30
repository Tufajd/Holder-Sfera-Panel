"""Дата регистрации аккаунта по первому сообщению служебного чата Telegram.

Источник: самое старое доступное сообщение чата 777000 (+42777). Аккаунт
не мог получить сообщение раньше, чем зарегистрировался, поэтому дата
сообщения — оценка «не раньше, чем». Если пользователь чистил историю,
оценка сдвигается вперёд, и поэтому в интерфейсе значение всегда идёт
с «~» и счётчиком возраста, а не как точный факт.

Правила из ТЗ:
  * проверка один раз при добавлении аккаунта, как id, номер и фото (шаг внутри
    задачи `avatar_update`, отдельного типа задачи нет: на `jobs.kind` стоит CHECK);
  * ручная и фоновая синхронизация снова парсят чат только у тех, у кого
    поле не заполнено; заполненные пропускаются без запроса и без очереди;
  * сбой парсинга пишется в `reg_error`: карточка краснеет, тепловая карта
    показывает аккаунт оранжевым;
  * дату можно ввести руками, она тоже остаётся с «~».

Возраст и число прошедших дней не хранятся: они считаются при показе
от сохранённой даты до текущего времени панели, поэтому не устаревают
без всякой синхронизации.
"""

from __future__ import annotations

import calendar
import re
import sqlite3
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any

from core.auth_fsm import TelegramPort
from core.db import Database
from core.errors import ConflictError, FloodWait, PeerFlood, SessionInvalidError
from core.events import log_event

SOURCE_AUTO = "auto"
SOURCE_MANUAL = "manual"

# Telegram открылся 14 августа 2013: раньше этой даты аккаунта быть не может.
EARLIEST = datetime(2013, 8, 14, tzinfo=timezone.utc)
FUTURE_SLACK = timedelta(days=1)

MSG_EMPTY_CHAT = "в служебном чате нет сообщений: история очищена"
MSG_BAD_RANGE = "дата сообщения вне допустимого диапазона"
MSG_NO_METHOD = "транспорт не умеет читать служебный чат"

_ISO = "%Y-%m-%dT%H:%M:%SZ"
_MANUAL_FORMATS = (
    "%Y-%m-%d %H:%M",
    "%Y-%m-%dT%H:%M",
    "%d.%m.%Y %H:%M",
    "%Y-%m-%d",
    "%d.%m.%Y",
)


# --- чистые функции: разбор, возраст, подпись ---------------------------


def _now() -> datetime:
    """Текущее время UTC (вынесено, чтобы подменять в тестах)."""
    return datetime.now(timezone.utc)


def _parse_iso(value: str | None) -> datetime | None:
    """ISO-время из базы в aware-datetime UTC; None, если не разобрать."""
    text = (value or "").strip()
    if not text:
        return None
    try:
        moment = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return None
    return moment if moment.tzinfo else moment.replace(tzinfo=timezone.utc)


def check_range(moment: datetime, *, now: datetime | None = None) -> None:
    """Проверить, что дата правдоподобна для регистрации в Telegram.

    Raises:
        ConflictError: Раньше запуска Telegram или в будущем.
    """
    current = now or _now()
    if moment < EARLIEST:
        raise ConflictError("дата раньше запуска Telegram (14.08.2013)")
    if moment > current + FUTURE_SLACK:
        raise ConflictError("дата в будущем")


def parse_manual(raw: str | None, *, now: datetime | None = None) -> datetime | None:
    """Разобрать дату, введённую руками.

    Принимает `2024-03-14`, `2024-03-14 09:12`, `14.03.2024`, `14.03.2024 09:12`.
    Время без часов считается полуночью, пояс — UTC.

    Args:
        raw: Строка из формы.
        now: Текущее время для проверки «не в будущем».

    Returns:
        Момент в UTC или None для пустой строки (сброс поля).

    Raises:
        ConflictError: Формат не распознан или дата невозможна.
    """
    text = re.sub(r"\s+", " ", (raw or "").strip().removesuffix("UTC").strip())
    text = text.lstrip("~").strip()
    if not text:
        return None
    for fmt in _MANUAL_FORMATS:
        try:
            moment = datetime.strptime(text, fmt).replace(tzinfo=timezone.utc)
        except ValueError:
            continue
        check_range(moment, now=now)
        return moment
    raise ConflictError("дата должна быть вида 14.03.2024 или 14.03.2024 09:12")


def _add_months(start: datetime, months: int) -> datetime:
    """Прибавить месяцы, прижимая день к концу короткого месяца."""
    index = start.year * 12 + (start.month - 1) + months
    year, month = divmod(index, 12)
    day = min(start.day, calendar.monthrange(year, month + 1)[1])
    return start.replace(year=year, month=month + 1, day=day)


def age_parts(start: datetime, end: datetime) -> tuple[int, int, int]:
    """Календарная разница: годы, месяцы, дни между двумя моментами.

    Месяцы считаются по календарю, а не по 30 дням: с 31 января на 1 марта
    приходится 1 месяц и 1 день (31 янв → 28 фев → 1 мар), а не «2 месяца».
    """
    if end <= start:
        return 0, 0, 0
    months = (end.year - start.year) * 12 + (end.month - start.month)
    anchor = _add_months(start, months)
    if anchor > end:
        months -= 1
        anchor = _add_months(start, months)
    years, rest = divmod(months, 12)
    return years, rest, (end - anchor).days


def _plural(number: int, one: str, few: str, many: str) -> str:
    """Русское склонение: 1 год, 2 года, 5 лет."""
    tail, hundreds = number % 10, number % 100
    if tail == 1 and hundreds != 11:
        return one
    if 2 <= tail <= 4 and not 12 <= hundreds <= 14:
        return few
    return many


def age_text(start: datetime, end: datetime | None = None) -> str:
    """Возраст словами: `1 год 3 месяца 28 дней`; нули опускаются."""
    years, months, days = age_parts(start, end or _now())
    parts = []
    if years:
        parts.append(f"{years} {_plural(years, 'год', 'года', 'лет')}")
    if months:
        parts.append(f"{months} {_plural(months, 'месяц', 'месяца', 'месяцев')}")
    if days:
        parts.append(f"{days} {_plural(days, 'день', 'дня', 'дней')}")
    return " ".join(parts) or "меньше суток"


def total_days(start: datetime, end: datetime | None = None) -> int:
    """Сколько полных суток прошло с даты регистрации.

    Считается от сохранённого момента до текущего времени панели (UTC):
    значение всегда актуально при открытии карточки, хранить его не нужно.
    """
    current = end or _now()
    if current <= start:
        return 0
    return (current - start).days


def days_text(start: datetime, end: datetime | None = None) -> str:
    """Число прошедших дней словами: `596 дней`."""
    days = total_days(start, end)
    return f"{days} {_plural(days, 'день', 'дня', 'дней')}"


def display(reg_date: str | None, *, now: datetime | None = None) -> str | None:
    """Строка для карточки: `~ 2024-03-14 09:12 UTC · 1 год 3 месяца 28 дней`.

    Returns:
        Готовая подпись или None, если даты нет или она не читается.
    """
    moment = _parse_iso(reg_date)
    if moment is None:
        return None
    stamp = moment.strftime("%Y-%m-%d %H:%M")
    return f"~ {stamp} UTC · {age_text(moment, now)}"


def form_value(reg_date: str | None) -> str:
    """Значение для поля ручного ввода: `14.03.2024 09:12`."""
    moment = _parse_iso(reg_date)
    return moment.strftime("%d.%m.%Y %H:%M") if moment else ""


def view(account: Any, *, now: datetime | None = None) -> dict[str, Any]:
    """Всё, что нужно шаблону карточки, одним словарём.

    Returns:
        `text` — подпись с «~» или None; `error` — причина сбоя, пока даты
        нет; `manual` — дата введена руками; `value` — для поля ввода;
        `days`/`days_text` — сколько полных суток прошло с даты регистрации.
    """
    reg_date = _column(account, "reg_date")
    text = display(reg_date, now=now)
    error = None if text else _column(account, "reg_error")
    moment = _parse_iso(reg_date) if text else None
    return {
        "text": text,
        "error": error,
        "manual": text is not None and _column(account, "reg_source") == SOURCE_MANUAL,
        "value": form_value(reg_date),
        "days": total_days(moment, now) if moment else None,
        "days_text": days_text(moment, now) if moment else None,
    }


def has_error(account: Any) -> bool:
    """Парсинг не удался и даты нет: аккаунт горит оранжевым на карте."""
    return not _column(account, "reg_date") and bool(_column(account, "reg_error"))


def _column(account: Any, name: str) -> Any:
    """Значение колонки или None, если строки без неё (старая база, заглушки)."""
    try:
        return account[name]
    except (KeyError, IndexError):
        return None


# --- база ----------------------------------------------------------------


def needs_detection(conn: sqlite3.Connection, account_id: int) -> bool:
    """Нужно ли парсить: аккаунт жив, а поле даты не заполнено."""
    row = conn.execute(
        "SELECT reg_date FROM accounts WHERE id = ? AND deleted_at IS NULL", (account_id,)
    ).fetchone()
    return row is not None and not row["reg_date"]


def save_detected(db: Database, account_id: int, moment: datetime) -> bool:
    """Записать распарсенную дату, если поле всё ещё пустое.

    Условие `reg_date IS NULL` в самом UPDATE защищает от гонки: дата,
    введённая руками в ту же секунду, не перезаписывается парсером.

    Returns:
        True, если дата записана.
    """
    with db.transaction() as tx:
        cur = tx.execute(
            """UPDATE accounts
                  SET reg_date = ?, reg_source = ?, reg_error = NULL,
                      reg_checked_at = strftime('%Y-%m-%dT%H:%M:%fZ','now'),
                      updated_at = strftime('%Y-%m-%dT%H:%M:%fZ','now')
                WHERE id = ? AND deleted_at IS NULL AND reg_date IS NULL""",
            (moment.astimezone(timezone.utc).strftime(_ISO), SOURCE_AUTO, account_id),
        )
        return cur.rowcount == 1


def save_error(db: Database, account_id: int, reason: str) -> None:
    """Записать сбой парсинга; заполненное поле не трогается."""
    with db.transaction() as tx:
        tx.execute(
            """UPDATE accounts
                  SET reg_error = ?,
                      reg_checked_at = strftime('%Y-%m-%dT%H:%M:%fZ','now'),
                      updated_at = strftime('%Y-%m-%dT%H:%M:%fZ','now')
                WHERE id = ? AND deleted_at IS NULL AND reg_date IS NULL""",
            (reason[:200], account_id),
        )


def set_manual(db: Database, account_id: int, raw: str | None) -> str | None:
    """Ввести дату руками или сбросить поле пустой строкой.

    Ручная дата снимает ошибку и дальше не перепарсивается. Пустая строка
    возвращает аккаунт в очередь на автоопределение при следующей синхронизации.

    Returns:
        Сохранённая дата в ISO или None после сброса.

    Raises:
        ConflictError: Формат не распознан, дата вне диапазона или аккаунта нет.
    """
    moment = parse_manual(raw)
    stored = moment.strftime(_ISO) if moment else None
    with db.transaction() as tx:
        cur = tx.execute(
            """UPDATE accounts
                  SET reg_date = ?, reg_source = ?, reg_error = NULL,
                      reg_checked_at = strftime('%Y-%m-%dT%H:%M:%fZ','now'),
                      updated_at = strftime('%Y-%m-%dT%H:%M:%fZ','now')
                WHERE id = ? AND deleted_at IS NULL""",
            (stored, SOURCE_MANUAL if stored else None, account_id),
        )
        if cur.rowcount == 0:
            raise ConflictError("аккаунт не найден")
    log_event(
        db.conn, "info", "reg_date_manual", account_id=account_id, cleared=stored is None
    )
    return stored


# --- парсинг -------------------------------------------------------------


@dataclass(frozen=True)
class DetectResult:
    """Итог одной попытки определить дату."""

    status: str  # found | skipped | error
    reg_date: str | None = None
    error: str | None = None

    @property
    def found(self) -> bool:
        return self.status == "found"


async def detect(db: Database, port: TelegramPort, account_id: int) -> DetectResult:
    """Прочитать самое старое сообщение чата 777000 и записать дату.

    Заполненное поле пропускается без обращения к сети. Сбои Telegram,
    которые должны остановить аккаунт целиком (FLOOD_WAIT, отозванная
    сессия, PEER_FLOOD), уходят наверх, остальное записывается в `reg_error`.

    Args:
        db: Открытая база.
        port: Подключённый транспорт аккаунта.
        account_id: Аккаунт.

    Returns:
        `found` — дата записана, `skipped` — поле уже занято, `error` — сбой.

    Raises:
        FloodWait: Telegram просит подождать.
        SessionInvalidError: Сессия отозвана или аккаунт заблокирован.
        PeerFlood: Telegram ограничил аккаунт.
    """
    if not needs_detection(db.conn, account_id):
        return DetectResult("skipped")

    reader = getattr(port, "first_service_message", None)
    if reader is None:
        return DetectResult("skipped", error=MSG_NO_METHOD)

    try:
        message = await reader()
    except (FloodWait, SessionInvalidError, PeerFlood):
        raise
    except Exception as exc:  # noqa: BLE001 — любой другой сбой это «не определили»
        return _failed(db, account_id, _reason(exc))

    moment = _parse_iso(getattr(message, "sent_at", None)) if message else None
    if moment is None:
        return _failed(db, account_id, MSG_EMPTY_CHAT)
    try:
        check_range(moment)
    except ConflictError:
        return _failed(db, account_id, MSG_BAD_RANGE)

    saved = save_detected(db, account_id, moment)
    stored = moment.strftime(_ISO)
    log_event(db.conn, "info", "reg_date_detected", account_id=account_id, saved=saved)
    return DetectResult("found" if saved else "skipped", reg_date=stored)


def _failed(db: Database, account_id: int, reason: str) -> DetectResult:
    """Записать сбой и вернуть его итогом."""
    save_error(db, account_id, reason)
    log_event(db.conn, "warn", "reg_date_failed", account_id=account_id, reason=reason)
    return DetectResult("error", error=reason)


def _reason(exc: BaseException) -> str:
    """Короткая причина сбоя для карточки без секретов."""
    return str(exc).strip() or type(exc).__name__
