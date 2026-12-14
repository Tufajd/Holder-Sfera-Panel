"""JSON API импорта TData: запуск фоновой задачи и её статус.

Загрузка идёт обычным multipart-запросом, проверка CSRF и прав — как у
остальных `/api/accounts`. Ответ на запуск содержит `job_id`, состояние
читается отдельным GET-запросом.
"""

from __future__ import annotations

import shutil
import tempfile
from pathlib import Path

from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse
from starlette.datastructures import UploadFile

from core import runtime_settings
from core.converters import opentele2_adapter
from core.errors import ImportSessionError, TDataConversionError
from core.import_errors import status_for
from core.tdata_read import ARCHIVE_SUFFIXES
from core.version import TDATA_PARSER_VERSION
from web import security
from web.deps import AppDeps, get_deps, is_admin
from web.routes.converters import manager_for
from web.routes.imports import payload_for
from web.uploads import upload_root

PREFIX = "/api/accounts/import/tdata"
PREVIEW_PREFIX = "/api/import/tdata"
CHUNK = 64 * 1024
ALLOWED_SUFFIXES = ARCHIVE_SUFFIXES

router = APIRouter(prefix=PREFIX)
preview_router = APIRouter(prefix=PREVIEW_PREFIX)


def _failure(error: ImportSessionError | str, message: str | None = None) -> JSONResponse:
    from core.import_errors import text_for

    code = error.error_code if isinstance(error, ImportSessionError) else error
    text = error.message if isinstance(error, ImportSessionError) else (message or text_for(code))
    return JSONResponse(
        {"success": False, "error_code": code, "message": text},
        status_code=status_for(code),
    )


def _suffix(name: str) -> str | None:
    lowered = name.lower()
    for suffix in ALLOWED_SUFFIXES:
        if lowered.endswith(suffix):
            return suffix
    return None


class EngineUnavailable(Exception):
    """Запрошенный движок разбора не установлен."""


def _parser_for(request: Request, engine: str):
    """Конвертер архива под выбранный движок; None — встроенный разбор."""
    if not engine or engine == "native":
        return None
    if engine != "opentele2":
        raise ValueError("Неизвестный движок разбора")
    manager = manager_for(request)
    python = manager.converter_python("opentele2")
    if python is None or not manager.converter_available("opentele2"):
        raise EngineUnavailable
    return opentele2_adapter.import_converter(python)


async def _save(upload: UploadFile, target: Path, limit: int) -> int:
    from core.import_errors import text_for

    size = 0
    with target.open("wb") as out:
        while chunk := await upload.read(CHUNK):
            size += len(chunk)
            if size > limit:
                raise ImportSessionError("FILE_TOO_LARGE")
            out.write(chunk)
    if size == 0:
        raise ImportSessionError("INVALID_ARCHIVE", text_for("INVALID_ARCHIVE"))
    return size


async def _precheck(request: Request, deps: AppDeps) -> JSONResponse | None:
    if not security.csrf_ok(
        request.cookies.get(security.COOKIE_CSRF), request.headers.get("x-csrf-token")
    ):
        return _failure("CSRF")
    if deps.tdata is None:
        return _failure("IMPORT_UNAVAILABLE")
    return None


@router.post("")
@router.post("/")
async def start(request: Request, deps: AppDeps = Depends(get_deps)) -> JSONResponse:
    """Принять архив TData и запустить фоновую задачу."""
    if (blocked := await _precheck(request, deps)) is not None:
        return blocked
    tdata = deps.tdata
    if tdata is None:
        return _failure("IMPORT_UNAVAILABLE")
    try:
        form = await request.form()
    except Exception:  # noqa: BLE001 — битый multipart
        return _failure("INVALID_ARCHIVE")
    folder: Path | None = None
    try:
        engine = str(form.get("engine") or "native")
        try:
            converter = _parser_for(request, engine)
        except EngineUnavailable:
            return _failure("IMPORT_ENGINE_UNAVAILABLE")
        except ValueError as exc:
            return _failure("INVALID_INPUT", str(exc))
        upload = form.get("file")
        if not isinstance(upload, UploadFile) or not upload.filename:
            return _failure("INVALID_FILE", "Выберите архив .zip или .tar.gz.")
        suffix = _suffix(upload.filename)
        if suffix is None:
            return _failure("INVALID_FILE", "Выберите архив .zip или .tar.gz.")
        limit = deps.settings.tdata_max_bytes
        if upload.size is not None and upload.size > limit:
            return _failure("FILE_TOO_LARGE")
        root = upload_root(deps.settings)
        root.mkdir(parents=True, exist_ok=True)
        folder = Path(tempfile.mkdtemp(prefix="holder-tdata-", dir=root))
        archive = folder / f"archive{suffix}"
        await _save(upload, archive, limit)
        job_id = await tdata.start(
            archive, folder,
            passcode=str(form.get("local_passcode") or ""),
            api_id=form.get("api_id"), api_hash=form.get("api_hash"),
            actor="admin" if is_admin(request) else "guest",
            converter=converter,
        )
    except ImportSessionError as exc:
        if folder is not None:
            shutil.rmtree(folder, ignore_errors=True)
        return _failure(exc)
    except Exception:  # noqa: BLE001 — загрузка не должна оставлять мусор
        if folder is not None:
            shutil.rmtree(folder, ignore_errors=True)
        return _failure("INTERNAL_ERROR")
    finally:
        await form.close()
    return JSONResponse({"success": True, "job_id": job_id})


@router.get("/status/{job_id}")
async def status(job_id: str, deps: AppDeps = Depends(get_deps)) -> JSONResponse:
    """Текущее состояние фонового импорта TData."""
    if deps.tdata is None:
        return _failure("IMPORT_UNAVAILABLE")
    data = deps.tdata.status(job_id)
    if data is None:
        return _failure("JOB_NOT_FOUND")
    if data["status"] == "completed" and data.get("account_id") is not None:
        first = payload_for(deps, int(data["account_id"]), data.get("warnings"))
        ids = data.get("account_ids") or [data["account_id"]]
        accounts = [
            payload_for(deps, int(account_id))["account"] for account_id in ids
        ]
        first.update(
            status="completed",
            message=data.get("message") or "Готово",
            accounts=accounts,
            total=data.get("total", len(accounts)),
            errors=data.get("errors", []),
        )
        return JSONResponse(first)
    if data["status"] == "failed":
        return JSONResponse(
            {
                "success": False,
                "status": "failed",
                "error_code": data.get("error_code") or "INTERNAL_ERROR",
                "message": data.get("message") or "",
                "total": data.get("total", 0),
                "errors": data.get("errors", []),
            }
        )
    return JSONResponse(
        {
            "success": True,
            "status": data["status"],
            "message": data.get("message", ""),
            "total": data.get("total", 0),
        }
    )


# --- двухфазный импорт: анализ → выбор → импорт ---------------------

def _has_csrf(request: Request) -> bool:
    return security.csrf_ok(
        request.cookies.get(security.COOKIE_CSRF), request.headers.get("x-csrf-token")
    )


def _tdata_limit(deps: AppDeps) -> int:
    value = runtime_settings.effective_limits(deps.db.conn, deps.settings)
    return int(value["tdata_max_mb"]) * 1024 * 1024


@preview_router.post("/analyze")
async def analyze(request: Request, deps: AppDeps = Depends(get_deps)) -> JSONResponse:
    """Фаза 1: разобрать архив без Telegram и вернуть список аккаунтов."""
    if not _has_csrf(request):
        return _failure("CSRF")
    previews = deps.previews
    if previews is None:
        return _failure("IMPORT_UNAVAILABLE")
    try:
        form = await request.form()
    except Exception:  # noqa: BLE001 — битый multipart
        return _failure("INVALID_ARCHIVE")
    folder: Path | None = None
    try:
        engine = str(form.get("engine") or "native")
        try:
            converter = _parser_for(request, engine)
        except EngineUnavailable:
            return _failure("IMPORT_ENGINE_UNAVAILABLE")
        except ValueError as exc:
            return _failure("INVALID_INPUT", str(exc))
        upload = form.get("file")
        if not isinstance(upload, UploadFile) or not upload.filename:
            return _failure("INVALID_FILE", "Выберите архив .zip или .tar.gz.")
        suffix = _suffix(upload.filename)
        if suffix is None:
            return _failure("INVALID_FILE", "Выберите архив .zip или .tar.gz.")
        limit = _tdata_limit(deps)
        if upload.size is not None and upload.size > limit:
            return _failure("FILE_TOO_LARGE")
        root = upload_root(deps.settings)
        root.mkdir(parents=True, exist_ok=True)
        folder = Path(tempfile.mkdtemp(prefix="holder-tdata-preview-", dir=root))
        archive = folder / f"archive{suffix}"
        await _save(upload, archive, limit)
        dry = str(form.get("dry_run") or "").lower() in {"1", "true", "on", "yes"}
        passcode = str(form.get("passcode") or form.get("local_passcode") or "")
        result = await previews.analyze(
            archive, folder / "work", passcode=passcode, dry_run=dry,
            converter=converter,
        )
    except ImportSessionError as exc:
        return _failure(exc)
    except TDataConversionError as exc:
        return _failure(exc.error_code, exc.message)
    except Exception:  # noqa: BLE001 — загрузка не должна оставлять мусор
        return _failure("INTERNAL_ERROR")
    finally:
        if folder is not None:
            shutil.rmtree(folder, ignore_errors=True)
        await form.close()
    return JSONResponse(result)


@preview_router.get("/preview/{preview_id}")
async def preview_state(preview_id: str, deps: AppDeps = Depends(get_deps)) -> JSONResponse:
    """Состояние окна выбора без сессий."""
    previews = deps.previews
    if previews is None:
        return _failure("IMPORT_UNAVAILABLE")
    try:
        return JSONResponse(previews.get(preview_id))
    except ImportSessionError as exc:
        return _failure(exc)


@preview_router.post("/commit")
async def commit(request: Request, deps: AppDeps = Depends(get_deps)) -> JSONResponse:
    """Фаза 2: импортировать выбранные аккаунты."""
    if not _has_csrf(request):
        return _failure("CSRF")
    previews = deps.previews
    tdata = deps.tdata
    if previews is None or tdata is None:
        return _failure("IMPORT_UNAVAILABLE")
    try:
        payload = await request.json()
    except Exception:  # noqa: BLE001
        return _failure("INVALID_INPUT", "Тело запроса должно быть JSON-объектом.")
    if not isinstance(payload, dict):
        return _failure("INVALID_INPUT", "Тело запроса должно быть JSON-объектом.")
    preview_id = str(payload.get("preview_id") or "")
    raw_indexes = payload.get("indexes") or []
    try:
        indexes = [int(item) for item in raw_indexes]
    except (TypeError, ValueError):
        return _failure("NO_ACCOUNTS_SELECTED")
    if not indexes:
        return _failure("NO_ACCOUNTS_SELECTED")
    try:
        sessions = previews.consume(preview_id, indexes)
    except ImportSessionError as exc:
        return _failure(exc)
    job_id = await tdata.start_sessions(
        sessions,
        api_id=payload.get("api_id"),
        api_hash=payload.get("api_hash"),
        actor="admin" if is_admin(request) else "guest",
        preview_id=preview_id,
        correlation_id=preview_id,
    )
    return JSONResponse({
        "success": True,
        "job_id": job_id,
        "total": len(sessions),
        "parser_version": TDATA_PARSER_VERSION,
    })


@preview_router.delete("/preview/{preview_id}")
async def preview_delete(preview_id: str, request: Request, deps: AppDeps = Depends(get_deps)) -> JSONResponse:
    """Удалить превью досрочно."""
    if not _has_csrf(request):
        return _failure("CSRF")
    previews = deps.previews
    if previews is None:
        return _failure("IMPORT_UNAVAILABLE")
    previews.delete(preview_id)
    return JSONResponse({"success": True})
