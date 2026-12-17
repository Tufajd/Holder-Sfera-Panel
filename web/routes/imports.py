"""JSON API импорта сессии Telethon: строка и файл `.session`.

Защита та же, что у остальных `/api/`: вход, проверка Origin и CSRF-токен в
заголовке `X-CSRF-Token`. Ответ всегда `{"success": ...}`; ошибки несут
`error_code` и безопасный текст. Сессия, файл и api_hash в ответ и журнал
не попадают.
"""

from __future__ import annotations

import shutil
import tempfile
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse
from starlette.datastructures import UploadFile

from core import accounts as repo
from core.errors import ImportSessionError
from core.import_errors import status_for, text_for
from core.telethon_import import ImportResult
from web import security
from web.deps import AppDeps, get_deps
from web.routes.api import account_json
from web.uploads import upload_root

PREFIX = "/api/accounts/import/telethon"
FILE_PATH = f"{PREFIX}/file"
ALLOWED_SUFFIXES = (".session", ".sqlite", ".db")
CHUNK = 64 * 1024

router = APIRouter(prefix=PREFIX)


def _failure(error: ImportSessionError | str, message: str | None = None) -> JSONResponse:
    """Ответ-ошибка импорта с кодом и текстом."""
    code = error.error_code if isinstance(error, ImportSessionError) else error
    text = error.message if isinstance(error, ImportSessionError) else (message or text_for(code))
    return JSONResponse(
        {"success": False, "error_code": code, "message": text},
        status_code=status_for(code),
    )


def payload_for(
    deps: AppDeps,
    account_id: int,
    warnings: list[dict[str, str]] | None = None,
) -> dict[str, Any]:
    """Публичное представление аккаунта для ответа об успешном импорте."""
    row = repo.get_account(deps.db.conn, account_id)
    if row is None:
        raise LookupError("импортированный аккаунт не найден")
    account = account_json(deps, row)
    account.update(
        avatar=f"/accounts/{account_id}/avatar?v={row['updated_at']}" if row["avatar_path"] else None,
        source_type=row["source_type"],
        imported_at=row["imported_at"],
    )
    return {"success": True, "account": account, "warnings": list(warnings or ())}


def _success(deps: AppDeps, result: ImportResult) -> JSONResponse:
    """Аккаунт в публичном виде (номер в маске, как во всём JSON API) плюс сведения импорта."""
    return JSONResponse(payload_for(deps, result.account_id, list(result.warnings)))


async def _precheck(request: Request, deps: AppDeps) -> JSONResponse | None:
    """CSRF и доступность сервиса; None — можно продолжать."""
    if not security.csrf_ok(
        request.cookies.get(security.COOKIE_CSRF), request.headers.get("x-csrf-token")
    ):
        return _failure("CSRF")
    if deps.importer is None:
        return _failure("IMPORT_UNAVAILABLE")
    return None


async def _after(deps: AppDeps, result: ImportResult) -> None:
    """Закрыть висящую авторизацию по номеру, если запись заняла импортированная."""
    if result.adopted:
        await deps.auth.discard(result.account_id)


@router.post("/string")
async def import_string(request: Request, deps: AppDeps = Depends(get_deps)) -> JSONResponse:
    """Импортировать аккаунт по строке сессии Telethon."""
    if (blocked := await _precheck(request, deps)) is not None:
        return blocked
    importer = deps.importer
    if importer is None:
        return _failure("IMPORT_UNAVAILABLE")
    try:
        payload: Any = await request.json()
    except ValueError:
        return _failure("INVALID_INPUT", "Тело запроса должно быть JSON-объектом.")
    if not isinstance(payload, dict):
        return _failure("INVALID_INPUT", "Тело запроса должно быть JSON-объектом.")
    try:
        result = await importer.import_string(
            payload.get("session"),
            api_id=payload.get("api_id"), api_hash=payload.get("api_hash"),
        )
        await _after(deps, result)
    except ImportSessionError as exc:
        return _failure(exc)
    return _success(deps, result)


async def _save_upload(upload: UploadFile, folder: Path, limit: int) -> Path:
    """Записать загрузку во временный файл, не превышая лимит.

    Имя на диске фиксированное: имя из формы не участвует в пути.

    Raises:
        ImportSessionError: Файл пустой или больше лимита.
    """
    target = folder / "session.bin"
    size = 0
    with target.open("wb") as out:
        while chunk := await upload.read(CHUNK):
            size += len(chunk)
            if size > limit:
                raise ImportSessionError("FILE_TOO_LARGE")
            out.write(chunk)
    if size == 0:
        raise ImportSessionError("INVALID_FILE")
    return target


@router.post("/file")
async def import_file(request: Request, deps: AppDeps = Depends(get_deps)) -> JSONResponse:
    """Импортировать аккаунт из файла `.session` (multipart/form-data)."""
    if (blocked := await _precheck(request, deps)) is not None:
        return blocked
    importer = deps.importer
    if importer is None:
        return _failure("IMPORT_UNAVAILABLE")
    try:
        form = await request.form()
    except Exception:  # noqa: BLE001 — битый multipart
        return _failure("INVALID_INPUT", "Выберите файл сессии.")
    folder: Path | None = None
    try:
        upload = form.get("file")
        if not isinstance(upload, UploadFile) or not upload.filename:
            return _failure("INVALID_INPUT", "Выберите файл сессии.")
        if not upload.filename.lower().endswith(ALLOWED_SUFFIXES):
            return _failure("INVALID_FILE")
        limit = deps.settings.import_max_bytes
        if upload.size is not None and upload.size > limit:
            return _failure("FILE_TOO_LARGE")
        root = upload_root(deps.settings)
        root.mkdir(parents=True, exist_ok=True)
        folder = Path(tempfile.mkdtemp(prefix="holder-import-", dir=root))
        try:
            path = await _save_upload(upload, folder, limit)
            result = await importer.import_file(
                path, api_id=form.get("api_id"), api_hash=form.get("api_hash"),
            )
            await _after(deps, result)
        except ImportSessionError as exc:
            return _failure(exc)
        return _success(deps, result)
    finally:
        if folder is not None:
            shutil.rmtree(folder, ignore_errors=True)
        await form.close()


@router.post("")
@router.post("/")
async def import_any(request: Request, deps: AppDeps = Depends(get_deps)) -> JSONResponse:
    """Базовый адрес импорта: способ выбирается по Content-Type.

    `multipart/form-data` — файл `.session`, любой другой (JSON) — строка
    сессии. Так работает ссылка из `app.js`, где `IMPORT_ENDPOINT`
    заканчивается слэшем, и любой клиент может постить на один адрес.
    """
    ctype = request.headers.get("content-type", "").split(";", 1)[0].strip().lower()
    if ctype == "multipart/form-data":
        return await import_file(request, deps)
    return await import_string(request, deps)
