"""PATCH /api/accounts/{id} и SSE-поток /events."""

from __future__ import annotations

import asyncio
import json

from core import accounts as repo
from core import assignments as assignment_repo
from core import quarantine
from tests.test_web import client, csrf, login  # noqa: F401 — фикстура client и помощники
from web.routes import events


def _patch(client, account_id, body, *, token=True):
    headers = {"X-CSRF-Token": csrf(client)} if token else {}
    return client.patch(f"/api/accounts/{account_id}", json=body, headers=headers)


def test_patch_updates_only_given_fields_and_returns_object(client, db):
    account_id = repo.create_account(db, "+79990002001")
    repo.set_customization(db.conn, account_id, name="Старое", emoji="🙂", tag="т", color="#112233", note="н")
    login(client)

    reply = _patch(client, account_id, {"custom_tag": "новая", "custom_color": "#FF0000"})

    assert reply.status_code == 200
    body = reply.json()
    assert body["custom_tag"] == "новая" and body["custom_color"] == "#ff0000"
    assert body["custom_name"] == "Старое" and body["custom_emoji"] == "🙂"  # остальное не тронуто
    assert body["status"] == "unauthorized" and body["quarantine"] is False
    assert body["phone"] == "+7 ••• 2001" and "session" not in json.dumps(body)


def test_patch_can_clear_fields_with_null_or_empty(client, db):
    account_id = repo.create_account(db, "+79990002002")
    repo.set_customization(db.conn, account_id, name="Имя", emoji=None, tag="м", color="#112233", note=None)
    login(client)
    body = _patch(client, account_id, {"custom_name": None, "custom_color": ""}).json()
    assert body["custom_name"] is None and body["custom_color"] is None and body["custom_tag"] == "м"


def test_patch_validation_errors_are_422(client, db):
    account_id = repo.create_account(db, "+79990002003")
    login(client)
    bad_color = _patch(client, account_id, {"custom_color": "red"})
    assert bad_color.status_code == 422 and "custom_color" in bad_color.json()["fields"]
    assert _patch(client, account_id, {"custom_color": "#12345"}).status_code == 422
    assert _patch(client, account_id, {"custom_name": "x" * 65}).status_code == 422
    assert _patch(client, account_id, {"custom_name": "x" * 64}).status_code == 200
    assert _patch(client, account_id, {"custom_emoji": "e" * 17}).status_code == 422
    assert _patch(client, account_id, {"custom_tag": "t" * 33}).status_code == 422
    assert _patch(client, account_id, {"custom_note": "n" * 513}).status_code == 422
    assert _patch(client, account_id, {"custom_note": "n" * 512}).status_code == 200
    unknown = _patch(client, account_id, {"phone": "+1"})
    assert unknown.status_code == 422 and "phone" in unknown.json()["fields"]
    assert _patch(client, account_id, {"custom_name": 5}).status_code == 422
    assert client.patch(f"/api/accounts/{account_id}", content=b"not json",
                        headers={"X-CSRF-Token": csrf(client), "Content-Type": "application/json"}).status_code == 422
    assert client.patch(f"/api/accounts/{account_id}", json=[1],
                        headers={"X-CSRF-Token": csrf(client)}).status_code == 422


def test_patch_requires_login_csrf_and_existing_account(client, db):
    account_id = repo.create_account(db, "+79990002004")
    assert client.patch(f"/api/accounts/{account_id}", json={}).status_code == 401  # без входа
    login(client)
    assert _patch(client, account_id, {"custom_tag": "x"}, token=False).status_code == 403
    assert _patch(client, 9999, {"custom_tag": "x"}).status_code == 404
    repo.soft_delete_account(db, account_id) if hasattr(repo, "soft_delete_account") else db.conn.execute(
        "UPDATE accounts SET deleted_at = '2026-01-01T00:00:00Z' WHERE id = ?", (account_id,))
    assert _patch(client, account_id, {"custom_tag": "x"}).status_code == 404
    assert client.get("/api/accounts/9999").status_code == 404


def test_get_account_shows_quarantine_folder(client, db):
    account_id = repo.create_account(db, "+79990002005")
    quarantine.quarantine_account(db, account_id, "PEER_FLOOD")
    login(client)
    body = client.get(f"/api/accounts/{account_id}").json()
    assert body["folder"] == "Карантин"


# ---------- SSE ----------

class _Request:
    """Минимальная замена Request: клиент «отключается» через заданное число проверок."""

    def __init__(self, alive_checks: int):
        self._left = alive_checks

    async def is_disconnected(self) -> bool:
        self._left -= 1
        return self._left < 0


def _collect(deps, request, **kw):
    async def run():
        return [chunk async for chunk in events.stream(request, deps, **kw)]
    return asyncio.run(run())


def test_stream_sends_status_change_event_in_spec_format(client, db, vault):
    account_id = repo.create_account(db, "+79990002006")
    deps = client.app.state.deps
    repo.mark_ready(db, account_id, vault, session="s", dc_id=2,
                    profile={"id": 9, "username": None, "first_name": "A", "last_name": None})

    async def run():
        chunks = []
        gen = events.stream(_Request(10), deps, poll=0.01, heartbeat=100, max_ticks=4)
        chunks.append(await gen.__anext__())          # retry
        db.conn.execute("UPDATE accounts SET last_error = 'сбой' WHERE id = ?", (account_id,))
        async for chunk in gen:
            chunks.append(chunk)
        return chunks
    chunks = asyncio.run(run())

    assert chunks[0] == "retry: 3000\n\n"
    changed = [c for c in chunks if c.startswith("event: account.status_changed")]
    assert len(changed) == 1
    message = json.loads(changed[0].split("data: ", 1)[1])
    assert message["event"] == "account.status_changed" and isinstance(message["timestamp"], int)
    assert message["data"] == {"id": account_id, "status": "risk", "quarantine": False, "label": "risk"}


def test_stream_heartbeat_when_quiet_and_stops_on_disconnect(client, db):
    repo.create_account(db, "+79990002007")
    deps = client.app.state.deps
    quiet = _collect(deps, _Request(100), poll=0.01, heartbeat=0.02, max_ticks=5)
    assert ": ping\n\n" in quiet and not any("status_changed" in c for c in quiet)
    short = _collect(deps, _Request(1), poll=0.01, heartbeat=100)
    assert short == ["retry: 3000\n\n"]  # клиент ушёл, поток закрылся


def test_stream_reports_quarantine_flag(client, db, vault):
    account_id = repo.create_account(db, "+79990002008")
    repo.mark_ready(db, account_id, vault, session="s", dc_id=2,
                    profile={"id": 10, "username": None, "first_name": "A", "last_name": None})
    deps = client.app.state.deps

    async def run():
        gen = events.stream(_Request(10), deps, poll=0.01, heartbeat=100, max_ticks=3)
        out = [await gen.__anext__()]
        quarantine.quarantine_account(db, account_id, "PEER_FLOOD")
        async for chunk in gen:
            out.append(chunk)
        return out
    changed = [c for c in asyncio.run(run()) if "status_changed" in c]
    data = json.loads(changed[0].split("data: ", 1)[1])["data"]
    assert data["quarantine"] is True and data["label"] == "risk · карантин"


def test_events_endpoint_requires_login(client):
    reply = client.get("/events")
    assert reply.status_code == 401
