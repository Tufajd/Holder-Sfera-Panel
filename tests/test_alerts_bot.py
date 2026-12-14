"""Пульт в Telegram: карточки, команды и действия с устройствами."""

from __future__ import annotations

import asyncio

from core import alerts_view
from core import devices as repo
from core.alerts import AlertsService
from core.network import MODE_DIRECT, ProxyConfig
from core.network_service import NetworkService
from tests.test_web import make_settings

API_HASH = "0123456789abcdef0123456789abcdef"


class Event:
    """Сообщение от Telegram: собирает ответы и правки."""

    def __init__(self, text: str, sender: int = 42, private: bool = True) -> None:
        self.raw_text = text
        self.sender_id = sender
        self.is_private = private
        self.replies: list[str] = []

    async def reply(self, text: str, **_kwargs) -> None:
        self.replies.append(text)


class Callback:
    """Нажатие инлайн-кнопки."""

    def __init__(self, data: str, sender: int = 42) -> None:
        self.data = data.encode("utf-8")
        self.sender_id = sender
        self.edits: list[str] = []
        self.answers: list[str] = []

    async def edit(self, text: str, **_kwargs) -> None:
        self.edits.append(text)

    async def answer(self, text: str = "") -> None:
        self.answers.append(text)


def build(db, vault, tmp_path, *, started_at: float = 1_000.0):
    settings = make_settings(tmp_path, api_id=11, api_hash=API_HASH)
    service = AlertsService(db, vault, settings, NetworkService(db, ProxyConfig(MODE_DIRECT)))
    registry = repo.Registry(db, vault)
    service.attach_devices(registry, started_at=started_at)
    service._admin_id = "42"
    return service, registry


def add_device(db, *, ip: str = "10.0.0.1", ua: str = "Chrome/120 Windows", seen: float = 100.0) -> str:
    device_id = repo.new_id()
    repo.touch(db.conn, device_id, ip=ip, ua=ua, now=seen)
    return device_id


# ---------- карточки ----------


def test_status_card_shows_panel_state():
    snapshot = {
        "address": "http://192.168.10.68:4433",
        "uptime": "3 ч 12 мин",
        "accounts": {"total": 12, "ready": 9, "limited": 2},
        "jobs": {"running": 1, "queued": 4, "failed": 0},
        "devices": {"total": 3, "online": 1, "blocked": 1},
        "owner": "Chrome 159 · Windows",
        "alerts": {"enabled": True, "running": True, "error": ""},
        "last_event": {"ts": "2026-12-14T09:30:00+00:00", "label": "Бан", "detail": "аккаунт 3"},
    }

    text = alerts_view.status_card(snapshot)

    assert "<b>Holder Sfera</b>" in text
    assert "всего 12 · готовы 9 · ограничены 2" in text
    assert "в работе 1 · ждут 4 · ошибок 0" in text
    assert "всего 3 · онлайн 1 · заблокировано 1" in text
    assert "главный · Chrome 159 · Windows" in text
    assert "Бан" in text and "аккаунт 3" in text


def test_devices_card_marks_roles_and_escapes(db, vault, tmp_path):
    service, _registry = build(db, vault, tmp_path)
    owner = add_device(db, ip="10.0.0.5", ua="Chrome/159 Windows", seen=300.0)
    admin = add_device(db, ip="10.0.0.6", ua="Firefox/120 Linux", seen=200.0)
    repo.set_owner(db.conn, owner)
    repo.set_role(db.conn, admin, repo.ROLE_ADMIN)
    guest = add_device(db, ip="10.0.0.7", ua="", seen=100.0)
    repo.set_meta(db.conn, guest, {"model": "<script>alert(1)</script>"})

    text = alerts_view.devices_card(
        repo.list_devices(db.conn), online={admin}, owner=owner, now=1000.0,
    )

    assert "<b>Устройства</b> · 3" in text
    assert "онлайн 1 · заблокировано 0" in text
    assert "★ главный" in text and "◆ админ" in text and "· гость" in text
    assert "&lt;script&gt;" in text and "<script>" not in text
    assert guest  # устройство присутствует в списке


def test_device_card_keeps_history(db, vault, tmp_path):
    service, _registry = build(db, vault, tmp_path)
    owner = add_device(db, ip="10.0.0.5", seen=300.0)
    device_id = add_device(db, ip="10.0.0.9", seen=100.0)
    repo.set_owner(db.conn, owner)
    repo.touch(db.conn, device_id, login=True, now=200.0)
    device = repo.get(db.conn, device_id)

    text = alerts_view.device_card(device, index=2, owner=owner, online=False, now=260.0)

    assert "<b>2 · · гость</b>" in text
    assert "офлайн" in text and "мин назад" in text
    assert "входов 1" in text


# ---------- команды ----------


def test_bot_lists_devices_and_opens_card(db, vault, tmp_path):
    service, _registry = build(db, vault, tmp_path)
    first = add_device(db, ip="10.0.0.1", seen=300.0)
    second = add_device(db, ip="10.0.0.2", seen=200.0)
    repo.set_owner(db.conn, first)

    listing = Event("/devices")
    asyncio.run(service._on_message(listing))
    assert "★ главный" in listing.replies[-1] and "· гость" in listing.replies[-1]

    card = Event("/device 2")
    asyncio.run(service._on_message(card))
    assert "10.0.0.2" in card.replies[-1] and second[:8] not in card.replies[-1]


def test_bot_only_answers_bound_admin(db, vault, tmp_path):
    service, _registry = build(db, vault, tmp_path)
    add_device(db)

    foreign = Event("/devices", sender=777)
    asyncio.run(service._on_message(foreign))
    assert foreign.replies == []

    stranger = Event("/start", sender=777)
    asyncio.run(service._on_message(stranger))
    assert "личный бот" in stranger.replies[-1]


def test_bot_blocks_and_unblocks_guest(db, vault, tmp_path):
    service, _registry = build(db, vault, tmp_path)
    owner = add_device(db, ip="10.0.0.1", seen=300.0)
    guest = add_device(db, ip="10.0.0.2", seen=200.0)
    repo.set_owner(db.conn, owner)

    confirm = Callback(f"db:{guest[:8]}")
    asyncio.run(service._on_callback(confirm))
    assert "Заблокировать устройство" in confirm.edits[-1]

    block = Callback(f"db!:{guest[:8]}")
    asyncio.run(service._on_callback(block))
    assert repo.get(db.conn, guest).blocked is True
    assert "заблокировано" in block.edits[-1]

    unblock = Callback(f"du:{guest[:8]}")
    asyncio.run(service._on_callback(unblock))
    assert repo.get(db.conn, guest).blocked is False


def test_bot_refuses_to_block_owner(db, vault, tmp_path):
    service, _registry = build(db, vault, tmp_path)
    owner = add_device(db, ip="10.0.0.1", seen=300.0)
    repo.set_owner(db.conn, owner)

    event = Event("/block 1")
    asyncio.run(service._on_message(event))

    assert "Нельзя" in event.replies[-1]
    assert repo.get(db.conn, owner).blocked is False


def test_bot_admin_role_and_owner_transfer(db, vault, tmp_path):
    service, _registry = build(db, vault, tmp_path)
    first = add_device(db, ip="10.0.0.1", seen=300.0)
    second = add_device(db, ip="10.0.0.2", seen=200.0)
    repo.set_owner(db.conn, first)

    admin = Callback(f"da!:{second[:8]}")
    asyncio.run(service._on_callback(admin))
    assert repo.get(db.conn, second).role == repo.ROLE_ADMIN

    transfer = Callback(f"do!:{second[:8]}")
    asyncio.run(service._on_callback(transfer))
    assert repo.owner_id(db.conn) == second
    assert "главный" in transfer.edits[-1].lower()

    guest_again = Callback(f"dg:{first[:8]}")
    asyncio.run(service._on_callback(guest_again))
    assert repo.get(db.conn, first).role == repo.ROLE_GUEST


def test_bot_notice_is_queued_and_text_is_clean(db, vault, tmp_path):
    service, _registry = build(db, vault, tmp_path)
    device_id = add_device(db, ip="10.0.0.2", seen=200.0)

    event = Event("/notice 1   перезайдите    в панель")
    asyncio.run(service._on_message(event))
    pending = repo.pending_notices(db.conn, device_id)
    assert pending and pending[0]["text"] == "перезайдите в панель"

    empty = Event("/notice 1")
    asyncio.run(service._on_message(empty))
    assert "Формат" in empty.replies[-1]
