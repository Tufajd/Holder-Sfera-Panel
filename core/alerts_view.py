"""Сборка сообщений Telegram-бота: статус панели, устройства, карточки.

Форматирование живёт отдельно от Telethon: модуль чистый, без сети и часов
приложения, поэтому проверяется обычными тестами. Наружу уходит HTML, который
Telegram понимает; всё, что пришло из данных, экранируется.
"""

from __future__ import annotations

import re
from datetime import datetime
from html import escape, unescape
from typing import Any, Iterable

from core import devices as device_repo

ROLE_MARK = {
    device_repo.ROLE_OWNER: "★",
    device_repo.ROLE_ADMIN: "◆",
    device_repo.ROLE_GUEST: "·",
    device_repo.ROLE_BLOCKED: "⛔",
}


def esc(value: Any) -> str:
    """Экранировать строку для HTML-разметки Telegram."""
    return escape(str(value if value is not None else ""), quote=False)


def to_plain(html_text: str) -> str:
    """Тот же текст без разметки — для внешних каналов и журнала."""
    return unescape(re.sub(r"<[^>]+>", "", html_text or ""))


def clock(value: float) -> str:
    """Локальное время `ЧЧ:ММ` из отметки времени."""
    try:
        return datetime.fromtimestamp(float(value)).strftime("%H:%M")
    except (TypeError, ValueError, OSError):
        return "—"


def day_clock(value: float) -> str:
    """Локальные дата и время `ДД.ММ ЧЧ:ММ`."""
    try:
        return datetime.fromtimestamp(float(value)).strftime("%d.%m %H:%M")
    except (TypeError, ValueError, OSError):
        return "—"


def duration(seconds: float) -> str:
    """Длительность словами: `3 ч 12 мин`, `5 мин`, `40 с`."""
    total = max(0, int(seconds))
    if total < 60:
        return f"{total} с"
    minutes = total // 60
    if minutes < 60:
        return f"{minutes} мин"
    hours, minutes = divmod(minutes, 60)
    if hours < 24:
        return f"{hours} ч {minutes} мин" if minutes else f"{hours} ч"
    days, hours = divmod(hours, 24)
    return f"{days} дн {hours} ч" if hours else f"{days} дн"


def ago(stamp: float, now: float) -> str:
    """Свежесть: `сейчас`, `3 мин назад`, `2 ч назад`, `13.12 18:20`."""
    delta = max(0, int(now - float(stamp or 0)))
    if delta < 60:
        return "сейчас"
    if delta < 3600:
        return f"{delta // 60} мин назад"
    if delta < 86400:
        return f"{delta // 3600} ч назад"
    return day_clock(stamp)


def role_label(role: str) -> str:
    """Подпись роли без повторов и в одном стиле."""
    return {
        device_repo.ROLE_OWNER: "главный",
        device_repo.ROLE_ADMIN: "админ",
        device_repo.ROLE_GUEST: "гость",
        device_repo.ROLE_BLOCKED: "заблокирован",
    }.get(role, role)


def device_role(device: Any, owner: str | None) -> str:
    """Та же роль, что видит панель: главный, админ, гость или блокировка."""
    if device.blocked:
        return device_repo.ROLE_BLOCKED
    if owner and owner == device.id:
        return device_repo.ROLE_OWNER
    return device_repo.ROLE_ADMIN if device.role == device_repo.ROLE_ADMIN else device_repo.ROLE_GUEST


def device_title(device: Any) -> str:
    """Короткое описание устройства без адреса."""
    return device_repo.label(device)


def status_card(snapshot: dict[str, Any]) -> str:
    """Сводка панели одним сообщением: связь, аккаунты, задачи, устройства."""
    accounts = snapshot.get("accounts") or {}
    jobs = snapshot.get("jobs") or {}
    devices = snapshot.get("devices") or {}
    alerts = snapshot.get("alerts") or {}

    head = "<b>Holder Sfera</b> · панель на связи"
    meta: list[str] = []
    if snapshot.get("address"):
        meta.append(f"<code>{esc(snapshot['address'])}</code>")
    if snapshot.get("uptime"):
        meta.append(f"работает {esc(snapshot['uptime'])}")
    if alerts.get("enabled") is False:
        meta.append("уведомления выключены")
    if alerts.get("running") is False:
        meta.append("бот не подключён")

    lines = [head, " · ".join(meta) if meta else ""]
    lines += [
        "",
        "<b>Аккаунты</b>",
        f"всего {accounts.get('total', 0)} · готовы {accounts.get('ready', 0)}"
        f" · ограничены {accounts.get('limited', 0)}",
        "",
        "<b>Задачи</b>",
        f"в работе {jobs.get('running', 0)} · ждут {jobs.get('queued', 0)}"
        f" · ошибок {jobs.get('failed', 0)}",
        "",
        "<b>Устройства</b>",
        f"всего {devices.get('total', 0)} · онлайн {devices.get('online', 0)}"
        f" · заблокировано {devices.get('blocked', 0)}",
    ]
    if snapshot.get("owner"):
        lines.append(f"главный · {esc(snapshot['owner'])}")

    last = snapshot.get("last_event")
    if last:
        lines += [
            "",
            "<b>Последнее событие</b>",
            f"{esc(clock(last.get('ts')))} · {esc(last.get('label', 'событие'))}",
        ]
        if last.get("detail"):
            lines.append(esc(last["detail"]))

    error = alerts.get("error")
    if error:
        lines += ["", f"<b>Связь с Telegram</b>\n{esc(error)}"]

    return "\n".join(line for line in lines if line is not None)


def devices_card(
    devices: Iterable[Any],
    *,
    online: set[str],
    owner: str | None,
    now: float,
    limit: int = 10,
) -> str:
    """Список устройств: номер, роль, свежесть, браузер и адрес."""
    rows = list(devices)
    shown = rows[:limit]
    blocked = sum(1 for row in rows if row.blocked)
    alive = sum(1 for row in rows if row.id in online)

    lines = [
        f"<b>Устройства</b> · {len(rows)}",
        f"онлайн {alive} · заблокировано {blocked}",
    ]
    for index, device in enumerate(shown, 1):
        role = device_role(device, owner)
        mark = ROLE_MARK.get(role, "·")
        stamp = clock(device.blocked_at) if device.blocked and device.blocked_at else (
            "сейчас" if device.id in online else ago(device.last_seen, now)
        )
        lines += [
            "",
            f"<b>{index}</b> {mark} {esc(role_label(role))} · {esc(stamp)}",
            f"{esc(device_title(device))} · {esc(device.last_ip or 'адрес неизвестен')}",
        ]
    if len(rows) > len(shown):
        lines += ["", f"ещё {len(rows) - len(shown)} — откройте панель"]
    if not rows:
        lines += ["", "ни одного устройства пока не было"]
    return "\n".join(lines)


def device_card(device: Any, *, index: int, owner: str | None, online: bool, now: float) -> str:
    """Карточка одного устройства с его состоянием и историей входов."""
    role = device_role(device, owner)
    mark = ROLE_MARK.get(role, "·")
    state = "заблокировано" if device.blocked else ("онлайн" if online else "офлайн")
    seen = ago(device.last_seen, now)

    lines = [
        f"<b>{index} · {mark} {esc(role_label(role))}</b>",
        esc(device_title(device)),
        f"<code>{esc(device.last_ip or 'адрес неизвестен')}</code> · {esc(state)} · {esc(seen)}",
    ]
    if device.blocked and device.blocked_at:
        lines.append(f"заблокировано {esc(day_clock(device.blocked_at))}")
    if device.last_path:
        lines.append(f"страница · {esc(device.last_path)}")
    if device.first_seen:
        lines.append(f"первый вход · {esc(day_clock(device.first_seen))} · входов {device.login_count}")
    return "\n".join(lines)


def _target(device: Any, index: int) -> str:
    return f"<b>{index}</b> · {esc(device_title(device))}"


def confirm_block(device: Any, index: int) -> str:
    """Подтверждение блокировки: что именно теряет доступ."""
    return "\n".join([
        f"<b>Заблокировать устройство</b> {_target(device, index)}?",
        "Оно получит 403, выйдет из панели и останется в списке для разблокировки.",
    ])


def confirm_admin(device: Any, index: int) -> str:
    """Подтверждение выдачи полного доступа."""
    return "\n".join([
        f"<b>Сделать админом</b> {_target(device, index)}?",
        "Устройство увидит аккаунты, отправку, настройки и уведомления. "
        "Страница «Устройства» остаётся у главного.",
    ])


def confirm_owner(device: Any, index: int, *, current: str | None) -> str:
    """Подтверждение передачи роли главного."""
    lines = [
        f"<b>Передать главного</b> {_target(device, index)}?",
        f"Сейчас главный · {esc(current or 'не выбран')}.",
        "Главный ровно один: прежнее устройство потеряет страницу «Устройства» "
        "и вернётся к своей роли — гостю или админу.",
    ]
    return "\n".join(lines)


def help_card() -> str:
    """Что умеет бот: команды и кнопки."""
    return "\n".join([
        "<b>Holder Sfera · пульт</b>",
        "",
        "<b>Панель</b>",
        "/status — сводка: аккаунты, задачи, устройства, последнее событие",
        "",
        "<b>Доступ</b>",
        "/devices — список устройств с номерами",
        "/device 2 — карточка устройства",
        "/block 2 · /unblock 2 — закрыть или вернуть доступ",
        "/admin 2 · /guest 2 — выдать или забрать полный доступ",
        "/owner 2 — передать роль главного",
        "/notice 2 текст — показать уведомление на устройстве",
        "",
        "Кнопки под списком работают так же, без набора команд.",
    ])
