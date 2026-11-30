"""Карантин при PEER_FLOOD и ограничении, сессии аккаунта."""

from __future__ import annotations

import asyncio

import pytest

from core import accounts as repo
from core import assignments as assignment_repo
from core import quarantine
from core.account_job import AccountJob
from core.errors import ConflictError, PeerFlood
from core.sessions import SessionsService
from tests.test_sync import FakePort

SESSIONS = [
    {"hash": "111", "current": True, "official": True, "device": "Panel", "platform": "Linux", "system": "",
     "app": "Tg", "app_version": "1", "ip": "1.1.1.1", "country": "RU", "region": "", "created": None, "active": None},
    {"hash": "222", "current": False, "official": False, "device": "Phone", "platform": "Android", "system": "14",
     "app": "Telegram", "app_version": "11", "ip": "2.2.2.2", "country": "DE", "region": "", "created": None, "active": None},
]


class SessionPort(FakePort):
    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        self.reset: list[int] = []

    async def list_authorizations(self):
        return [dict(s) for s in SESSIONS]

    async def reset_authorization(self, auth_hash):
        self.reset.append(auth_hash)


class FloodingJob(AccountJob):
    async def run(self, account_id):
        async def action(port, _):
            raise PeerFlood("PEER_FLOOD")
        return await self._with_port(account_id, action)


def test_peer_flood_pauses_moves_to_quarantine_and_logs(db, vault, ready_account):
    job = FloodingJob(db, vault, lambda session, account_id=None: FakePort(session))
    with pytest.raises(PeerFlood):
        asyncio.run(job.run(ready_account))
    row = repo.get_account(db.conn, ready_account)
    assert row["sync_retry_at"] and row["last_error"] == "PEER_FLOOD"
    folder = assignment_repo.folders_by_account(db.conn)[ready_account][0]
    assert folder["name"] == quarantine.QUARANTINE_FOLDER
    assert db.conn.execute("SELECT COUNT(*) FROM logs WHERE event='account_quarantined'").fetchone()[0] == 1
    with pytest.raises(ConflictError):  # во всех очередях аккаунт на паузе
        repo.require_ready(db, ready_account)


def test_quarantine_reuses_folder_and_is_repeatable(db, ready_account):
    assert quarantine.quarantine_account(db, ready_account, "тест")
    assert quarantine.quarantine_account(db, ready_account, "тест")
    names = [n["name"] for n in __import__("core.folders", fromlist=["tree"]).tree(db.conn)]
    assert names.count(quarantine.QUARANTINE_FOLDER) == 1


def test_sessions_list_and_revoke_other_but_not_current(db, vault, ready_account):
    port = SessionPort()
    service = SessionsService(db, vault, lambda _, account_id=None: port)
    items = asyncio.run(service.list(ready_account))
    assert items[0]["current"] is True
    asyncio.run(service.revoke(ready_account, "222"))
    assert port.reset == [222]
    with pytest.raises(ConflictError, match="текущая"):
        asyncio.run(service.revoke(ready_account, "111"))
    with pytest.raises(ConflictError, match="не найдена"):
        asyncio.run(service.revoke(ready_account, "999"))
    with pytest.raises(ConflictError):
        asyncio.run(service.revoke(ready_account, "abc"))
    assert port.reset == [222]
