"""SSE-поток `/events`: изменения статусов аккаунтов в реальном времени.

Клиент подключается через EventSource. Сервер раз в `POLL_SECONDS` сравнивает
статусы с предыдущим снимком и шлёт `account.status_changed` только при
изменении, а в тишине раз в `HEARTBEAT_SECONDS` отправляет комментарий `: ping`,
чтобы туннели и прокси не закрывали соединение.

Сообщение: `event: <имя>` и `data: {"event", "timestamp", "data"}`.
Внешним запросам при ACCESS_MODE=local поток отдаёт одно событие
`access.forbidden` и закрывается (см. `web.app._forbidden`).
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import time
from typing import Any, AsyncIterator

from fastapi import APIRouter, Depends, Request
from fastapi.responses import StreamingResponse

from core import accounts as account_repo
from core import devices as device_repo
from core import status as status_repo
from web import policy
from web.deps import AppDeps, get_deps, is_admin, is_external
from web.routes.pages import stale_minutes

router = APIRouter()

POLL_SECONDS = 2.0
HEARTBEAT_SECONDS = 15.0


def frame(event: str, data: dict[str, Any]) -> str:
    """Одно SSE-сообщение в формате `{event, timestamp, data}`."""
    body = json.dumps({"event": event, "timestamp": int(time.time()), "data": data}, ensure_ascii=False)
    return f"event: {event}\ndata: {body}\n\n"


def snapshot(deps: AppDeps) -> dict[int, dict[str, Any]]:
    """Статус, флаг карантина и подпись каждого аккаунта."""
    rows = account_repo.list_accounts(deps.db.conn)
    states = status_repo.states_for(deps.db.conn, rows, stale_minutes=stale_minutes(deps))
    return {i: {"id": i, "status": s.status, "quarantine": s.quarantine, "label": s.label}
            for i, s in states.items()}


async def stream(
    request: Request, deps: AppDeps, *,
    poll: float | None = None, heartbeat: float | None = None, max_ticks: int | None = None,
    external: bool = False, admin: bool = False, device_id: str | None = None,
) -> AsyncIterator[str]:
    """Генератор SSE. `max_ticks` нужен тестам, в работе поток идёт до отключения клиента.

    Внешний клиент (`external`) получает `access.forbidden` и закрытие потока в ту же
    секунду, как админ выключит внешний доступ. Остальные получают `access.changed`.

    Поток запоминает устройство: так оно считается онлайн, а адресные события
    (уведомление, блокировка, смена роли) приходят без опроса.
    """
    step = POLL_SECONDS if poll is None else poll
    beat = HEARTBEAT_SECONDS if heartbeat is None else heartbeat
    gate = deps.access
    wake = gate.subscribe() if gate is not None else None
    hub = deps.devices.hub if deps.devices is not None else None
    queue: asyncio.Queue | None = None
    signal: asyncio.Event | None = None
    if hub is not None and device_id:
        queue, signal = hub.attach(device_id)
    if gate is not None and external:
        gate.external_clients += 1
    try:
        previous = snapshot(deps)  # базовый снимок берётся при подключении клиента
        seen_problems = _problems(deps)
        seen_policy = gate.policy_version if gate is not None else 0
        last_open = gate.is_open if gate is not None else True
        last_clients = gate.external_clients if gate is not None else 0
        yield "retry: 3000\n\n"
        if queue is not None and device_id:
            for notice in device_repo.pending_notices(deps.db.conn, device_id):
                yield frame("device.notice", {**notice, "timeout": 3000})
        idle = 0.0
        ticks = 0
        while max_ticks is None or ticks < max_ticks:
            if await request.is_disconnected():
                return
            if gate is not None:
                gate.check_expiry()
            if gate is not None and external and not gate.is_open:
                yield FORBIDDEN_FRAME()
                return
            await _idle(step, wake, signal)
            if signal is not None:
                signal.clear()
            if gate is not None:
                gate.check_expiry()
            if gate is not None and external and not gate.is_open:
                yield FORBIDDEN_FRAME()
                return
            ticks += 1
            sent = False
            woke = wake.is_set() if wake is not None else False
            if wake is not None:
                wake.clear()
            if queue is not None:
                while True:
                    try:
                        name, body = queue.get_nowait()
                    except asyncio.QueueEmpty:
                        break
                    yield frame(name, body)
                    sent = True
            if gate is not None:
                gate.check_expiry()
            if gate is not None and external and not gate.is_open:
                yield FORBIDDEN_FRAME()
                return
            if gate is not None:
                if gate.policy_version != seen_policy:
                    seen_policy = gate.policy_version
                    yield frame("policy.changed", {
                        "policy": policy.load(deps.db.conn), "admin": admin,
                    })
                    sent = True
                elif woke or gate.is_open != last_open:
                    yield frame("access.changed", {
                        "open": gate.is_open, "clients": gate.external_clients,
                        "expires_in": gate.remaining(),
                    })
                    sent = True
                last_open = gate.is_open
                if gate.external_clients != last_clients:
                    last_clients = gate.external_clients
                    yield frame("presence.changed", {"clients": last_clients})
                    sent = True
            current = snapshot(deps)
            for account_id, item in current.items():
                if previous.get(account_id) != item:
                    yield frame("account.status_changed", item)
                    sent = True
            previous = current
            problems = _problems(deps)
            if problems != seen_problems:
                seen_problems = problems
                yield frame("problems.changed", problems)
                sent = True
            idle = 0.0 if sent else idle + step
            if idle >= beat:
                yield ": ping\n\n"
                idle = 0.0
    finally:
        if hub is not None and queue is not None and device_id:
            hub.detach(device_id, queue)
        if gate is not None and wake is not None:
            gate.unsubscribe(wake)
            if external:
                gate.external_clients = max(0, gate.external_clients - 1)


async def _idle(step: float, wake: Any, signal: Any) -> None:
    """Подождать шаг, но проснуться раньше по сигналу внешнего доступа или устройства."""
    waits = []
    if wake is not None:
        waits.append(asyncio.ensure_future(wake.wait()))
    if signal is not None:
        waits.append(asyncio.ensure_future(signal.wait()))
    if not waits:
        await asyncio.sleep(step)
        return
    done, pending = await asyncio.wait(waits, timeout=step, return_when=asyncio.FIRST_COMPLETED)
    for task in pending:
        task.cancel()
    for task in done:
        with contextlib.suppress(Exception):
            task.result()


def _problems(deps: AppDeps) -> dict[str, Any]:
    """Сводка проблем для SSE; без сервиса — пустое состояние."""
    service = deps.problems
    if service is None:
        return {"total": 0, "critical": 0, "warning": 0, "severity": "ok", "label": ""}
    return service.summary().as_dict()


def FORBIDDEN_FRAME() -> str:
    """Событие закрытия внешнего доступа: клиент останавливает переподключение."""
    return "retry: 86400000\n" + frame("access.forbidden", {"reason": "external_access_disabled"})


@router.get("/events")
async def events(request: Request, deps: AppDeps = Depends(get_deps)) -> StreamingResponse:
    """Открыть поток событий для EventSource."""
    return StreamingResponse(
        stream(
            request, deps, external=is_external(request), admin=is_admin(request),
            device_id=getattr(request.state, "device_id", None),
        ),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"},
    )
