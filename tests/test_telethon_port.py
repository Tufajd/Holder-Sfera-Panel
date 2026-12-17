"""Транспорт Telethon: @SpamBot ищется по username, а не по числовому id."""

from __future__ import annotations

import asyncio
from typing import Any

import pytest

from core import telethon_port
from core.errors import TransportError
from core.telethon_port import TelethonPort


class FakeMessage:
    def __init__(self, message_id: int, text: str, *, out: bool = False) -> None:
        self.id = message_id
        self.text = text
        self.out = out


class FakeSpamBotClient:
    def __init__(self) -> None:
        self.looked_up: list[str] = []
        self.sent: list[tuple[str, str]] = []

    async def get_entity(self, target: str) -> str:
        self.looked_up.append(target)
        return "spambot-entity"

    async def get_messages(self, entity: str, **kwargs: Any) -> list[FakeMessage]:
        assert entity == "spambot-entity"
        if kwargs.get("min_id") is None:
            return []
        return [FakeMessage(11, "Good news, no limits are currently applied.")]

    async def send_message(self, entity: str, text: str) -> None:
        self.sent.append((entity, text))


def build_port(client: Any) -> TelethonPort:
    port = object.__new__(TelethonPort)
    port._client = client  # noqa: SLF001 — подменяем только транспорт
    return port


def test_spambot_resolves_username_and_reads_reply(monkeypatch):
    monkeypatch.setattr(telethon_port, "SPAMBOT_POLL", 0.0)
    client = FakeSpamBotClient()
    port = build_port(client)

    reply = asyncio.run(port.spambot_message(timeout=1))

    assert "no limits" in reply.lower()
    assert client.looked_up == ["SpamBot"]
    assert client.sent == [("spambot-entity", "/start")]


def test_check_api_requests_nearest_dc():
    from telethon.tl.functions.help import GetNearestDcRequest

    class FakeApiClient:
        def __init__(self) -> None:
            self.requests: list[Any] = []

        async def __call__(self, request: Any) -> Any:
            self.requests.append(request)
            return object()

    client = FakeApiClient()
    port = build_port(client)
    asyncio.run(port.check_api())

    assert len(client.requests) == 1
    assert isinstance(client.requests[0], GetNearestDcRequest)


def test_spambot_missing_entity_is_domain_error():
    class MissingClient:
        async def get_entity(self, target: str) -> str:
            raise ValueError("Could not find the input entity")

    port = build_port(MissingClient())

    with pytest.raises(TransportError, match="@SpamBot"):
        asyncio.run(port.spambot_message(timeout=1))
