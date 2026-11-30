"""Профили устройств: страница, импорт списка, чекер и применение."""

from __future__ import annotations

import asyncio
from typing import Any

from fastapi import APIRouter, Depends, Request
from fastapi.responses import HTMLResponse, JSONResponse, Response
from starlette.datastructures import UploadFile

from core import device_profile_guard as guard
from core import device_profiles, runtime_settings
from core.errors import HolderError
from web import security
from web.deps import AppDeps, get_deps, read_form

router = APIRouter()
MAX_LIST_BYTES = 8 * 1024 * 1024


def _csrf_ok(request: Request) -> bool:
    return security.csrf_ok(
        request.cookies.get(security.COOKIE_CSRF), request.headers.get("x-csrf-token")
    )


def _view(
    request: Request, deps: AppDeps, *, status: int = 200,
    notice: str | None = None, error: str | None = None,
    report: dict[str, Any] | None = None,
) -> HTMLResponse:
    return deps.renderer.render(
        request, "device_profiles.html", page="device-profiles", status=status,
        notice=notice, error=error, report=report,
        counts=device_profiles.counts(deps.db.conn),
        profiles=device_profiles.list_profiles(deps.db.conn, limit=300),
        auto_assign=runtime_settings.device_auto_assign(deps.db.conn),
        strict=runtime_settings.device_strict(deps.db.conn),
        apply_on_import=runtime_settings.apply_profile_on_import(deps.db.conn),
        export_ttl=runtime_settings.export_ttl_minutes(deps.db.conn),
        tdata_mode=runtime_settings.tdata_export_mode(deps.db.conn),
    )


@router.get("/settings/device-profiles", response_class=HTMLResponse)
async def profiles_page(request: Request, deps: AppDeps = Depends(get_deps)) -> HTMLResponse:
    """Список профилей, импорт и чекер."""
    return _view(request, deps)


@router.post("/settings/device-profiles/import", response_class=HTMLResponse)
async def profiles_import(request: Request, deps: AppDeps = Depends(get_deps)) -> Response:
    """Принять .json/.csv/.txt со списком устройств."""
    form = await request.form()
    try:
        upload = form.get("file")
        if not isinstance(upload, UploadFile) or not upload.filename:
            return _view(request, deps, status=400, error="Выберите файл .json, .csv или .txt")
        raw = await upload.read(MAX_LIST_BYTES + 1)
        if len(raw) > MAX_LIST_BYTES:
            return _view(request, deps, status=413, error="Список слишком большой")
        text = raw.decode("utf-8", errors="replace")
        items, errors = device_profiles.parse_profiles(text, upload.filename)
        if not items and errors:
            return _view(request, deps, status=422, error="; ".join(errors[:5]))
        added, skipped, more = device_profiles.import_profiles(
            deps.db, items, source="import"
        )
    finally:
        await form.close()
    return _view(
        request, deps,
        notice=f"Добавлено профилей: {added}, пропущено дублей: {skipped}, ошибок: {len(more) + len(errors)}",
        report={"added": added, "skipped": skipped, "errors": (errors + more)[:20]},
    )


@router.post("/settings/device-profiles/settings", response_class=HTMLResponse)
async def profiles_settings(request: Request, deps: AppDeps = Depends(get_deps)) -> Response:
    """Переключатели назначения профилей."""
    form = await read_form(request)
    runtime_settings.set_device_settings(
        deps.db.conn,
        auto_assign=form.get("auto_assign") == "1",
        strict=form.get("strict") == "1",
        apply_on_import=form.get("apply_on_import") == "1",
    )
    try:
        runtime_settings.set_export_settings(
            deps.db.conn,
            ttl_minutes=int(form.get("export_ttl", "30")),
            mode=form.get("tdata_mode", "single_common"),
        )
    except (ValueError, runtime_settings.SettingError) as exc:
        return _view(request, deps, status=422, error=str(exc))
    return _view(request, deps, notice="Настройки профилей сохранены")


@router.post("/api/device-profiles/check")
async def profiles_check(request: Request, deps: AppDeps = Depends(get_deps)) -> JSONResponse:
    """Ручной запуск чекера."""
    if not _csrf_ok(request):
        return JSONResponse({"success": False, "error_code": "CSRF",
                             "message": "Обновите страницу"}, status_code=403)
    result = await asyncio.to_thread(guard.run_check, deps.db)
    return JSONResponse({"success": True, **result})


@router.post("/api/device-profiles/{profile_id}/disable")
async def profiles_disable(profile_id: int, request: Request, deps: AppDeps = Depends(get_deps)) -> JSONResponse:
    if not _csrf_ok(request):
        return JSONResponse({"success": False, "error_code": "CSRF",
                             "message": "Обновите страницу"}, status_code=403)
    if not device_profiles.disable(deps.db, profile_id):
        return JSONResponse({"success": False, "error_code": "NOT_FOUND",
                             "message": "Профиль не найден"}, status_code=404)
    return JSONResponse({"success": True})


@router.post("/api/device-profiles/{profile_id}/release")
async def profiles_release(profile_id: int, request: Request, deps: AppDeps = Depends(get_deps)) -> JSONResponse:
    if not _csrf_ok(request):
        return JSONResponse({"success": False, "error_code": "CSRF",
                             "message": "Обновите страницу"}, status_code=403)
    if device_profiles.release_profile(deps.db, profile_id) is None:
        return JSONResponse({"success": False, "error_code": "NOT_FOUND",
                             "message": "Профиль не найден"}, status_code=404)
    return JSONResponse({"success": True})


async def _apply(deps: AppDeps, account_id: int) -> dict[str, Any]:
    if deps.device_apply is None:
        return {"account_id": account_id, "ok": False, "error": "применение недоступно"}
    try:
        result = await deps.device_apply.apply(account_id)
        return {"account_id": account_id, "ok": True, **result}
    except HolderError as exc:
        return {"account_id": account_id, "ok": False, "error": str(exc)}
    except Exception as exc:  # noqa: BLE001
        return {"account_id": account_id, "ok": False, "error": type(exc).__name__}


@router.post("/api/accounts/{account_id}/apply-profile")
async def account_apply_profile(
    account_id: int, request: Request, deps: AppDeps = Depends(get_deps)
) -> JSONResponse:
    """Применить профиль к аккаунту без перелогина."""
    if not _csrf_ok(request):
        return JSONResponse({"success": False, "error_code": "CSRF",
                             "message": "Обновите страницу"}, status_code=403)
    result = await _apply(deps, account_id)
    if not result.get("ok"):
        return JSONResponse(
            {"success": False, "error_code": "PROFILE_APPLY_FAILED",
             "message": result.get("error") or "Не удалось применить профиль"},
            status_code=409,
        )
    return JSONResponse({"success": True, **result})


@router.post("/api/accounts/apply-profile")
async def accounts_apply_profile(request: Request, deps: AppDeps = Depends(get_deps)) -> JSONResponse:
    """Пакетное применение профилей."""
    if not _csrf_ok(request):
        return JSONResponse({"success": False, "error_code": "CSRF",
                             "message": "Обновите страницу"}, status_code=403)
    try:
        payload = await request.json()
    except Exception:  # noqa: BLE001
        payload = {}
    ids = payload.get("account_ids") if isinstance(payload, dict) else None
    if not isinstance(ids, list) or not ids:
        return JSONResponse({"success": False, "error_code": "NO_ACCOUNTS_SELECTED",
                             "message": "Выберите аккаунты"}, status_code=400)
    results = [await _apply(deps, int(item)) for item in ids]
    return JSONResponse({"success": True, "results": results})
