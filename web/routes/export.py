"""Пакетный экспорт аккаунтов и импорт Telethon-пакета."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Request
from fastapi.responses import FileResponse, JSONResponse
from starlette.responses import Response
from starlette.datastructures import UploadFile

from core.errors import ImportSessionError
from web.routes.converters import manager_for
from core.import_errors import status_for
from web import security
from web.deps import AppDeps, get_deps

router = APIRouter()
MAX_PACKAGE = 200 * 1024 * 1024


def _csrf_ok(request: Request) -> bool:
    return security.csrf_ok(
        request.cookies.get(security.COOKIE_CSRF), request.headers.get("x-csrf-token")
    )


def _failure(code: str, message: str | None = None) -> JSONResponse:
    from core.import_errors import text_for

    return JSONResponse(
        {"success": False, "error_code": code, "message": message or text_for(code)},
        status_code=status_for(code),
    )


def _ids(payload: object) -> list[int]:
    if not isinstance(payload, dict):
        return []
    raw = payload.get("account_ids") or payload.get("ids") or []
    if not isinstance(raw, list):
        return []
    result = []
    for item in raw:
        try:
            result.append(int(item))
        except (TypeError, ValueError):
            continue
    return result


@router.post("/api/accounts/export/telethon")
async def export_telethon(request: Request, deps: AppDeps = Depends(get_deps)) -> JSONResponse:
    """Запустить фоновый экспорт Telethon-пакета."""
    if not _csrf_ok(request):
        return _failure("CSRF")
    if deps.exports is None:
        return _failure("EXPORT_FAILED", "Экспорт недоступен")
    try:
        payload = await request.json()
    except Exception:  # noqa: BLE001
        payload = {}
    ids = _ids(payload)
    if not ids:
        return _failure("NOTHING_TO_IMPORT", "Выберите аккаунты")
    password = payload.get("password") if isinstance(payload, dict) else None
    job_id = await deps.exports.start_telethon(
        ids, password=(str(password) if password else None)
    )
    return JSONResponse({"success": True, "job_id": job_id, "type": "telethon"})


@router.post("/api/accounts/export/tdata")
async def export_tdata(request: Request, deps: AppDeps = Depends(get_deps)) -> JSONResponse:
    """Запустить фоновый экспорт TData."""
    if not _csrf_ok(request):
        return _failure("CSRF")
    if deps.exports is None:
        return _failure("EXPORT_FAILED", "Экспорт недоступен")
    try:
        payload = await request.json()
    except Exception:  # noqa: BLE001
        payload = {}
    ids = _ids(payload)
    if not ids:
        return _failure("NOTHING_TO_IMPORT", "Выберите аккаунты")
    passcode = payload.get("passcode") or payload.get("password") if isinstance(payload, dict) else None
    mode = payload.get("mode") if isinstance(payload, dict) else None
    engine = str(payload.get("engine") or "native") if isinstance(payload, dict) else "native"
    if engine not in {"native", "opentele2"}:
        return _failure("EXPORT_FORMAT_UNSUPPORTED", "Неизвестный движок TData.")
    adapter_python = None
    if engine == "opentele2":
        manager = manager_for(request)
        adapter_python = manager.converter_python("opentele2")
        if not manager.converter_available("opentele2") or adapter_python is None:
            return _failure(
                "EXPORT_ENGINE_UNAVAILABLE",
                "OpenTele2 не установлен. Установите движок в «Эксперт хранилища».",
            )
    try:
        job_id = await deps.exports.start_tdata(
            ids,
            passcode=str(passcode) if passcode else "",
            mode=str(mode) if mode in ("single_common", "separate") else None,
            engine=engine,
            adapter_python=adapter_python,
        )
    except Exception as exc:  # noqa: BLE001
        return _failure(getattr(exc, "error_code", "EXPORT_FAILED"), str(exc))
    return JSONResponse({"success": True, "job_id": job_id, "type": "tdata"})


@router.post("/api/accounts/export/converted")
async def export_converted(request: Request, deps: AppDeps = Depends(get_deps)) -> JSONResponse:
    """Экспортировать сессии через установленный TGConvertor."""
    if not _csrf_ok(request):
        return _failure("CSRF")
    if deps.exports is None:
        return _failure("EXPORT_FAILED", "Экспорт недоступен")
    try:
        payload = await request.json()
    except Exception:  # noqa: BLE001
        payload = {}
    ids = _ids(payload)
    if not ids:
        return _failure("NOTHING_TO_IMPORT", "Выберите аккаунты")
    target_format = payload.get("target_format") if isinstance(payload, dict) else None
    if target_format not in {"pyrogram", "kurigram", "gramjs"}:
        return JSONResponse({"success": False, "message": "Неподдерживаемый формат."}, status_code=400)
    manager = manager_for(request)
    catalog = manager.catalog()
    if catalog.get("selected_converter") != "tgconvertor":
        return JSONResponse({"success": False, "message": "Сначала выберите TGConvertor в разделе «Эксперт хранилища»."}, status_code=409)
    adapter_python = manager.converter_python("tgconvertor")
    if not manager.converter_available("tgconvertor"):
        return JSONResponse({"success": False, "message": "TGConvertor не установлен. Установите его в «Эксперт хранилища»."}, status_code=409)
    password = payload.get("password") if isinstance(payload, dict) else None
    try:
        job_id = await deps.exports.start_converted(
            ids, target_format=str(target_format), adapter_python=adapter_python,
            password=str(password) if password else None,
        )
    except Exception as exc:  # noqa: BLE001
        return JSONResponse({"success": False, "message": str(exc)}, status_code=409)
    return JSONResponse({"success": True, "job_id": job_id, "type": f"tgconvertor:{target_format}"})


@router.get("/api/export/jobs/{job_id}")
async def export_job(job_id: str, deps: AppDeps = Depends(get_deps)) -> JSONResponse:
    if deps.exports is None:
        return _failure("EXPORT_NOT_FOUND")
    data = deps.exports.status(job_id)
    if data is None:
        return _failure("EXPORT_NOT_FOUND")
    return JSONResponse({"success": True, **data})


@router.get("/api/export/jobs/{job_id}/download")
async def export_download(job_id: str, deps: AppDeps = Depends(get_deps)) -> Response:
    if deps.exports is None:
        return _failure("EXPORT_NOT_FOUND")
    found = deps.exports.download(job_id)
    if found is None:
        return _failure("EXPORT_NOT_FOUND")
    path, name = found
    return FileResponse(
        path, media_type="application/zip", filename=name,
        headers={"Cache-Control": "no-store"},
    )


@router.post("/api/import/telethon/package")
async def import_package(request: Request, deps: AppDeps = Depends(get_deps)) -> JSONResponse:
    """Импортировать Telethon-пакет обратно без дублей."""
    if deps.exports is None:
        return _failure("IMPORT_UNAVAILABLE")
    form = await request.form()
    try:
        expected = request.cookies.get(security.COOKIE_CSRF)
        token = form.get("csrf")
        if not security.csrf_ok(expected, token if isinstance(token, str) else None):
            return _failure("CSRF")
        upload = form.get("file")
        if not isinstance(upload, UploadFile) or not upload.filename:
            return _failure("INVALID_FILE", "Выберите архив пакета.")
        blob = await upload.read(MAX_PACKAGE + 1)
        if len(blob) > MAX_PACKAGE:
            return _failure("FILE_TOO_LARGE")
        password = form.get("password")
        result = await deps.exports.import_package(
            blob, password=str(password) if isinstance(password, str) and password else None
        )
    except ImportSessionError as exc:
        return _failure(exc.error_code, exc.message)
    except Exception:  # noqa: BLE001
        return _failure("INTERNAL_ERROR")
    finally:
        await form.close()
    return JSONResponse(result)
