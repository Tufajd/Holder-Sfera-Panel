from __future__ import annotations

import asyncio

from fastapi import FastAPI

from web.app import _bounded_shutdown_call, _lifespan, _stop_task_group


def run(coro):
    return asyncio.run(coro)


class _LoopService:
    def __init__(self) -> None:
        self.stop = asyncio.Event()
        self.started = False

    async def run(self) -> None:
        self.started = True
        await self.stop.wait()

    def request_stop(self) -> None:
        self.stop.set()


class _AsyncStop:
    def __init__(self) -> None:
        self.stopped = False

    async def shutdown(self) -> None:
        self.stopped = True


class _AuthStop:
    def __init__(self) -> None:
        self.closed = False

    async def close_all(self) -> None:
        self.closed = True


def test_lifespan_stops_background_services_and_export_jobs():
    async def scenario():
        service = _LoopService()
        tdata = _AsyncStop()
        exports = _AsyncStop()
        auth = _AuthStop()
        app = FastAPI()
        app.state.sync_task = None

        async with _lifespan(
            service, True, None, auth=auth, tdata=tdata, exports=exports
        )(app):
            await asyncio.sleep(0)
            assert service.started

        assert service.stop.is_set()
        assert tdata.stopped
        assert exports.stopped
        assert auth.closed

    run(scenario())


def test_stop_task_group_cancels_task_after_grace_period():
    async def scenario():
        blocker = asyncio.Event()
        task = asyncio.create_task(blocker.wait())
        await _stop_task_group([task], graceful_timeout=0.01, cancel_timeout=0.1)
        assert task.cancelled()

    run(scenario())


def test_bounded_shutdown_call_does_not_wait_forever():
    async def scenario():
        blocker = asyncio.Event()
        await _bounded_shutdown_call("test", blocker.wait(), timeout=0.01)

    run(scenario())
