"""Страница отправки: одно сообщение с одного аккаунта.

Отправка идёт через общую очередь задач, поэтому на аккаунт по-прежнему
действует правило «одна операция». Файл принимается только на время
запроса и удаляется сразу после попытки.
"""

from __future__ import annotations

import json
import sqlite3
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import HTMLResponse
from starlette.datastructures import UploadFile

from core import accounts as account_repo
from core import jobs as job_repo
from core.errors import ConflictError, HolderError
from core.files import describe_file
from core.send import SendOutcome, SendService, remove_upload
from core.targets import Target, parse_target
from web import security
from web.deps import AppDeps, describe_error, get_deps
from web.uploads import StoredUpload, store_upload, upload_root

router = APIRouter()

STATUS_LABELS = {
    "queued": "в очереди",
    "running": "идёт",
    "succeeded": "отправлено",
    "failed": "ошибка",
    "unknown": "исход неизвестен",
    "cancelled": "отменено",
}


def _ready_accounts(deps: AppDeps) -> list[sqlite3.Row]:
    """Только готовые аккаунты: остальным отправлять нельзя."""
    rows = account_repo.list_accounts(deps.db.conn)
    return [row for row in rows if row["auth_state"] == account_repo.READY]


def _view(
    request: Request,
    deps: AppDeps,
    *,
    form: dict[str, str] | None = None,
    status: int = 200,
    error: str | None = None,
    notice: str | None = None,
    warning: str | None = None,
) -> HTMLResponse:
    """Отрисовать страницу отправки с последними задачами."""
    return deps.renderer.render(
        request, "send.html", page="send", status=status,
        accounts=_ready_accounts(deps),
        recent=_recent(deps),
        form=form or {},
        error=error, notice=notice, warning=warning,
        api_ready=deps.settings.api_configured and deps.send is not None,
        upload_mb=deps.settings.upload_mb,
    )


def _recent(deps: AppDeps) -> list[dict[str, Any]]:
    """Последние отправки в виде, удобном шаблону."""
    rows = job_repo.recent(deps.db.conn, {"send_text", "send_media"}, 15)
    return [
        {
            "id": row["id"],
            "status": row["status"],
            "label": STATUS_LABELS.get(row["status"], row["status"]),
            "chat": _field(row, "payload", "target") or "—",
            "file_name": _field(row, "payload", "file_name"),
            "file_kind": _file_kind(row),
            "text": _field(row, "payload", "text"),
            "error": row["error"],
            "created_at": row["created_at"],
        }
        for row in rows
    ]


def _file_kind(row: sqlite3.Row) -> str | None:
    """Тип файла из результата задачи или из имени в payload."""
    kind = _field(row, "result", "file_kind")
    if kind:
        return str(kind)
    name = _field(row, "payload", "file_name")
    return describe_file(name) if name else None


def _field(row: sqlite3.Row, column: str, key: str) -> Any:
    """Достать поле JSON-колонки, переживая мусор в базе."""
    try:
        value = json.loads(row[column] or "{}")
    except (json.JSONDecodeError, TypeError):
        return None
    return value.get(key) if isinstance(value, dict) else None


async def _read_form(request: Request) -> tuple[dict[str, str], UploadFile | None]:
    """Прочитать multipart-форму и проверить CSRF.

    Raises:
        HTTPException: 400, если CSRF-токен не совпал с cookie.
    """
    form = await request.form()
    data = {key: value for key, value in form.items() if isinstance(value, str)}
    expected = request.cookies.get(security.COOKIE_CSRF)
    if not security.csrf_ok(expected, data.get("csrf")):
        raise HTTPException(status_code=400, detail="CSRF token mismatch")
    file = form.get("file")
    return data, file if isinstance(file, UploadFile) else None


def _account_id(raw: str | None) -> int:
    """Разобрать id аккаунта из формы.

    Raises:
        ConflictError: Значение пустое или не число.
    """
    try:
        return int(raw or "")
    except ValueError as exc:
        raise ConflictError("выберите аккаунт") from exc


@router.get("/send", response_class=HTMLResponse)
async def send_page(request: Request, deps: AppDeps = Depends(get_deps)) -> HTMLResponse:
    """Форма отправки и история последних попыток."""
    form: dict[str, str] = {}
    account = (request.query_params.get("account") or "").strip()
    if account.isdigit():
        form["account_id"] = account
    return _view(request, deps, form=form)


@router.post("/send", response_class=HTMLResponse)
async def send_submit(
    request: Request, deps: AppDeps = Depends(get_deps)
) -> HTMLResponse:
    """Отправить текст и/или файл с выбранного аккаунта."""
    form, upload = await _read_form(request)
    service = deps.send
    if not deps.settings.api_configured or service is None:
        return _view(
            request, deps, form=form, status=409,
            error="Отправка недоступна: нет Telegram API",
        )
    try:
        outcome = await _deliver(deps, service, form, upload)
    except HolderError as exc:
        return _view(request, deps, form=form, status=400, error=describe_error(exc))
    return _result(request, deps, form, outcome)


async def _deliver(
    deps: AppDeps,
    service: SendService,
    form: dict[str, str],
    upload: UploadFile | None,
) -> SendOutcome:
    """Разобрать вход, сохранить файл и отправить; файл удаляется всегда."""
    target = parse_target(form.get("target", ""))
    account_id = _account_id(form.get("account_id"))
    stored = await _store(deps, upload)
    try:
        return await _send_stored(
            service, account_id, target, form.get("text", ""), stored,
            form.get("format", ""),
        )
    finally:
        if stored is not None:
            remove_upload(stored.path)


async def _send_stored(
    service: SendService,
    account_id: int,
    target: Target,
    text: str,
    stored: StoredUpload | None,
    parse_mode: str,
) -> SendOutcome:
    """Отправить с файлом или без него."""
    if stored is None:
        return await service.send(
            account_id, target.value, text, parse_mode=parse_mode
        )
    return await service.send(
        account_id, target.value, text,
        file_path=str(stored.path), file_name=stored.name,
        parse_mode=parse_mode,
    )


async def _store(deps: AppDeps, upload: UploadFile | None) -> StoredUpload | None:
    """Сохранить приложенный файл, если он есть."""
    if upload is None or not upload.filename:
        return None
    return await store_upload(
        upload, upload_root(deps.settings), deps.settings.upload_bytes
    )


def _result(
    request: Request, deps: AppDeps, form: dict[str, str], outcome: SendOutcome
) -> HTMLResponse:
    """Показать итог отправки: успех, отказ или неизвестный исход."""
    job = job_repo.get_job(deps.db.conn, outcome.job_id)
    chat = _field(job, "payload", "target") if job is not None else "—"
    if outcome.ok:
        message_id = _field(job, "result", "message_id") if job is not None else None
        kind = _file_kind(job) if job is not None else None
        suffix = f" · {kind}" if kind else ""
        return _view(
            request, deps, form=form,
            notice=f"Отправлено: {chat}, сообщение {message_id}{suffix}",
        )
    if outcome.unknown:
        return _view(
            request, deps, form=form,
            warning=(
                f"Исход неизвестен: сообщение в {chat} могло уйти. "
                "Проверьте чат вручную — автоматического повтора нет."
            ),
        )
    error = job["error"] if job is not None else outcome.status
    return _view(request, deps, form=form, error=f"Не отправлено: {error}")
