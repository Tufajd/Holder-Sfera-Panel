"""Административный каталог конверторов и поток состояния обновлений."""

from __future__ import annotations

import asyncio
import json
import time
from typing import AsyncIterator

from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse, StreamingResponse

from core import hub as hub_client
from core.converters.manager import ConverterManager
from web import security
from web.deps import AppDeps, get_deps

router = APIRouter()


def manager_for(request: Request) -> ConverterManager:
    manager = getattr(request.app.state, "converter_manager", None)
    if manager is None:
        manager = ConverterManager(request.app.state.deps.settings.root / "runtime")
        request.app.state.converter_manager = manager
    return manager


def csrf_ok(request: Request) -> bool:
    return security.csrf_ok(
        request.cookies.get(security.COOKIE_CSRF), request.headers.get("x-csrf-token")
    )


@router.get("/expert")
async def expert_page(request: Request, deps: AppDeps = Depends(get_deps)):
    if not _admin(request):
        from fastapi.responses import JSONResponse
        return JSONResponse({"error": "admin_required"}, status_code=403)
    return deps.renderer.render(request, "converter_expert.html", page="expert")


def _admin(request: Request) -> bool:
    from web.deps import is_admin
    return is_admin(request)


@router.get("/api/converters/catalog")
async def catalog(request: Request):
    if not _admin(request):
        return JSONResponse({"error": "admin_required"}, status_code=403)
    return JSONResponse(manager_for(request).catalog())


@router.post("/api/converters/check")
async def check_updates(request: Request):
    if not _admin(request):
        return JSONResponse({"error": "admin_required"}, status_code=403)
    if not csrf_ok(request):
        return JSONResponse({"error": "csrf"}, status_code=403)
    try:
        payload = await request.json()
    except Exception:  # noqa: BLE001
        payload = {}
    force = bool(payload.get("force")) if isinstance(payload, dict) else False
    result = await manager_for(request).check_updates(force=force)
    return JSONResponse(result)




@router.post("/api/converters/install")
async def install_converter(request: Request):
    if not _admin(request):
        return JSONResponse({"error": "admin_required"}, status_code=403)
    if not csrf_ok(request):
        return JSONResponse({"error": "csrf"}, status_code=403)
    try:
        payload = await request.json()
    except Exception:  # noqa: BLE001
        payload = {}
    converter_id = payload.get("converter_id") if isinstance(payload, dict) else None
    try:
        result = await manager_for(request).install(str(converter_id or ""))
    except ValueError as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)
    return JSONResponse(result, status_code=200 if result.get("installed") else 409)

@router.post("/api/converters/select")
async def select_converter(request: Request):
    if not _admin(request):
        return JSONResponse({"error": "admin_required"}, status_code=403)
    if not csrf_ok(request):
        return JSONResponse({"error": "csrf"}, status_code=403)
    try:
        payload = await request.json()
    except Exception:  # noqa: BLE001
        payload = {}
    converter_id = payload.get("converter_id") if isinstance(payload, dict) else None
    try:
        return JSONResponse(manager_for(request).select(str(converter_id or "")))
    except (ValueError, RuntimeError) as exc:
        return JSONResponse({"error": str(exc)}, status_code=409)


@router.get("/api/converters/hub")
async def hub_status(request: Request):
    if not _admin(request):
        return JSONResponse({"error": "admin_required"}, status_code=403)
    return JSONResponse(await asyncio.to_thread(_hub_payload))


@router.post("/api/converters/hub/check")
async def hub_check(request: Request):
    if not _admin(request):
        return JSONResponse({"error": "admin_required"}, status_code=403)
    if not csrf_ok(request):
        return JSONResponse({"error": "csrf"}, status_code=403)
    return JSONResponse(await asyncio.to_thread(_hub_payload))


def _hub_payload() -> dict:
    info = hub_client.ping()
    return {
        "host": "android" if hub_client.is_android() else "desktop",
        "ok": info.ok,
        "api": info.api,
        "version": info.version,
        "core": info.core,
        "core_version": info.core_version,
        "main_sig_ok": info.main_sig_ok,
        "error": info.error,
    }


@router.get("/api/converters/events")
async def converter_events(request: Request):
    if not _admin(request):
        return JSONResponse({"error": "admin_required"}, status_code=403)

    async def stream() -> AsyncIterator[str]:
        manager = manager_for(request)
        previous = json.dumps(manager.catalog(), sort_keys=True, ensure_ascii=False)
        yield "retry: 3000\n\n"
        while not await request.is_disconnected():
            await asyncio.sleep(2)
            current_data = manager.catalog()
            current = json.dumps(current_data, sort_keys=True, ensure_ascii=False)
            if current != previous:
                previous = current
                body = json.dumps({"event": "converter.catalog", "timestamp": int(time.time()),
                                   "data": current_data}, ensure_ascii=False)
                yield f"event: converter.catalog\ndata: {body}\n\n"
            else:
                yield ": ping\n\n"

    return StreamingResponse(stream(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"})
