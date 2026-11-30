"""JSON API аккаунтов: чтение и частичное обновление оформления.

Защита та же, что у форм: вход, проверка Origin и CSRF-токен. Токен для
запросов не из формы передаётся заголовком `X-CSRF-Token`
(значение лежит в `<meta name="csrf-token">`). Секретов в ответе нет,
номер телефона отдаётся в маске.
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse

from core import accounts as repo
from core import assignments as assignment_repo
from core import status as status_repo
from core.errors import ConflictError
from web import security
from web.deps import AppDeps, get_deps
from web.routes.pages import stale_minutes

router = APIRouter(prefix="/api/accounts")

FIELDS = ("custom_name", "custom_emoji", "custom_tag", "custom_color", "custom_note")


def account_json(deps: AppDeps, row: Any) -> dict[str, Any]:
    """Публичное представление аккаунта: статус, карантин, оформление."""
    state = status_repo.states_for(deps.db.conn, [row], stale_minutes=stale_minutes(deps))[int(row["id"])]
    folders = assignment_repo.folders_by_account(deps.db.conn).get(int(row["id"]), [])
    return {
        "id": int(row["id"]),
        "phone": repo.display_phone(row["phone"]),
        "username": row["username"], "first_name": row["first_name"], "last_name": row["last_name"],
        "tg_user_id": row["tg_user_id"], "auth_state": row["auth_state"], "spam_state": row["spam_state"],
        "status": state.status, "quarantine": state.quarantine, "reason": state.reason,
        "last_check_at": state.last_check_at or None, "synced_at": row["synced_at"],
        "folder": folders[0]["name"] if folders else None,
        **{field: row[field] for field in FIELDS},
    }


def _error(status: int, error: str, **extra: Any) -> JSONResponse:
    return JSONResponse({"error": error, **extra}, status_code=status)


def _row_or_none(deps: AppDeps, account_id: int):
    row = repo.get_account(deps.db.conn, account_id)
    return row if row is not None and row["deleted_at"] is None else None


@router.get("/{account_id}")
async def get_account(account_id: int, deps: AppDeps = Depends(get_deps)) -> JSONResponse:
    """Один аккаунт в публичном виде."""
    row = _row_or_none(deps, account_id)
    if row is None:
        return _error(404, "not_found")
    return JSONResponse(account_json(deps, row))


@router.patch("/{account_id}")
async def patch_account(
    request: Request, account_id: int, deps: AppDeps = Depends(get_deps)
) -> JSONResponse:
    """Частично обновить `custom_name`, `custom_emoji`, `custom_tag`, `custom_color`, `custom_note`.

    Передавать можно любое подмножество полей; пустая строка или null очищает поле.
    Ответ 422 при неверном HEX-цвете, слишком длинном поле или лишнем ключе.
    """
    if not security.csrf_ok(request.cookies.get(security.COOKIE_CSRF), request.headers.get("x-csrf-token")):
        return _error(403, "csrf")
    row = _row_or_none(deps, account_id)
    if row is None:
        return _error(404, "not_found")
    try:
        payload = await request.json()
    except ValueError:
        return _error(422, "validation", message="тело запроса должно быть JSON-объектом")
    if not isinstance(payload, dict):
        return _error(422, "validation", message="тело запроса должно быть JSON-объектом")
    unknown = sorted(set(payload) - set(FIELDS))
    if unknown:
        return _error(422, "validation", fields={key: "неизвестное поле" for key in unknown})
    bad = {key: "нужна строка или null" for key, value in payload.items()
           if value is not None and not isinstance(value, str)}
    if bad:
        return _error(422, "validation", fields=bad)
    merged = {field: payload[field] if field in payload else row[field] for field in FIELDS}
    try:
        repo.set_customization(
            deps.db.conn, account_id,
            name=merged["custom_name"], emoji=merged["custom_emoji"], tag=merged["custom_tag"],
            color=merged["custom_color"], note=merged["custom_note"],
        )
    except ConflictError as exc:
        field = ("custom_color" if "цвет" in str(exc) else
                 next((f"custom_{key}" for key, title in
                       (("name", "имя"), ("emoji", "эмодзи"), ("tag", "метка"), ("note", "заметка"))
                       if str(exc).startswith(title)), None))
        return _error(422, "validation", message=str(exc), **({"fields": {field: str(exc)}} if field else {}))
    return JSONResponse(account_json(deps, _row_or_none(deps, account_id)))
