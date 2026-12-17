"""JSON API для нативного Android-приложения Holder Sfera (Jetpack Compose).

Клиент внутри APK ходит сюда по loopback. Каждый запрос обязан нести
заголовок `X-Holder-Native: 1` и, если в окружении задан `HOLDER_LOCAL_SECRET`,
совпадающий заголовок `X-Holder-Secret` (иначе 403 ещё на middleware): без
секрета любой процесс на устройстве мог бы дёргать сервер с `AUTH_ENABLED=false`.
"""

from __future__ import annotations

import asyncio
import os
import re
import secrets
import shutil
import tempfile
import time
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse
from starlette.datastructures import UploadFile

from core import account_proxies as proxy_repo
from core import accounts as account_repo
from core import assignments as assignment_repo
from core import audit
from core import device_profile_guard as profile_guard
from core import device_profiles
from core import folders as folder_repo
from core import integrity as integrity_repo
from core import portability
from core import regdate as regdate_repo
from core import runtime_settings
from core import status as status_repo
from core.errors import ConflictError, FolderError, HolderError, ImportSessionError
from core.events import log_event, tail
from core.telethon_port import sqlite_session_from_string
from core.version import APP_VERSION, TDATA_PARSER_VERSION
from web import security
from web.deps import AppDeps, account_or_404, describe_error, folders_context, get_deps
from web.routes import accounts as accounts_routes
from web.routes import diagnostics as diagnostics_routes
from web.routes import pages as pages_routes
from web.routes import settings as settings_routes
from web.routes.imports import payload_for
from web.uploads import store_upload, upload_root

router = APIRouter(prefix="/api/native")

AUTH_RU = {
    "READY": "авторизован", "AWAIT_CODE": "ждём код", "AWAIT_PASSWORD": "ждём пароль",
    "ERROR": "ошибка", "CANCELLED": "отменён", "NEW": "новый",
}
SOURCE_RU = {"phone": "номер", "string": "строка", "session_file": "файл", "tdata": "TData"}
CARD_LEVEL = accounts_routes.CARD_LEVEL
STATUS_FILTERS = accounts_routes.STATUS_FILTERS
SORTS = accounts_routes.SORTS


def _guard(request: Request, deps: AppDeps = Depends(get_deps)) -> None:
    if request.headers.get("x-holder-native") != "1":
        raise HTTPException(status_code=403, detail="native client required")
    secret = deps.settings.local_secret
    if secret and not security.token_ok(secret, request.headers.get("x-holder-secret", "")):
        raise HTTPException(status_code=403, detail="native secret required")


router.dependencies.append(Depends(_guard))


def _err(message: str, status: int = 400, **extra: Any) -> JSONResponse:
    return JSONResponse({"ok": False, "error": message, **extra}, status_code=status)


async def _body(request: Request) -> dict[str, Any]:
    if request.method in ("GET", "HEAD"):
        return {}
    ctype = (request.headers.get("content-type") or "").split(";")[0].strip().lower()
    if ctype == "application/json":
        try:
            data = await request.json()
            return data if isinstance(data, dict) else {}
        except ValueError:
            return {}
    try:
        form = await request.form()
    except Exception:  # noqa: BLE001 — пустое или нестандартное тело
        return {}
    result: dict[str, Any] = {}
    for key in form.keys():
        values = form.getlist(key)
        result[key] = values if len(values) > 1 else values[0]
    return result


def _state(state: status_repo.AccountState) -> dict[str, Any]:
    return {
        "status": state.status, "label": state.label, "reason": state.reason or "",
        "quarantine": bool(state.quarantine), "last_check_at": state.last_check_at or "",
        "reg_error": bool(state.reg_error), "group": state.group,
    }


def _account(row: Any) -> dict[str, Any]:
    """Публичные поля аккаунта без сессии и прочих секретов."""
    keys = set(row.keys())
    reg_source = row["reg_source"] if "reg_source" in keys else ""
    return {
        "id": int(row["id"]),
        "phone": row["phone"] or "",
        "phone_masked": account_repo.display_phone(row["phone"]),
        "first_name": row["first_name"] or "",
        "last_name": row["last_name"] or "",
        "username": row["username"] or "",
        "tg_user_id": row["tg_user_id"] if row["tg_user_id"] is not None else "",
        "auth_state": row["auth_state"] or "",
        "spam_state": row["spam_state"] or "",
        "spam_details": row["spam_details"] or "",
        "spam_checked_at": row["spam_checked_at"] or "",
        "custom_name": row["custom_name"] or "",
        "custom_emoji": row["custom_emoji"] or "",
        "custom_tag": row["custom_tag"] or "",
        "custom_color": account_repo.safe_color(row["custom_color"]) or "",
        "custom_note": row["custom_note"] or "",
        "display_name": account_repo.display_name(row),
        "avatar_url": f"/accounts/{int(row['id'])}/avatar?v={row['updated_at']}" if row["avatar_path"] else "",
        "source_type": row["source_type"] or "phone",
        "created_at": row["created_at"] or "",
        "updated_at": row["updated_at"] or "",
        "imported_at": (row["imported_at"] or "") if "imported_at" in keys else "",
        "synced_at": row["synced_at"] or "",
        "last_error": row["last_error"] or "",
        "retry_after": row["retry_after"] if row["retry_after"] is not None else 0,
        "reg_date": row["reg_date"] or "",
        "reg_error": row["reg_error"] or "",
        "reg_source": reg_source or "",
        "proxy_mode": row["proxy_mode"] or proxy_repo.MODE_PANEL,
        "session_dc": int(row["session_dc"] or 0) if "session_dc" in keys else 0,
        "device_profile_applied_at": float(row["device_profile_applied_at"] or 0)
        if "device_profile_applied_at" in keys else 0.0,
    }


def _folder_ref(row: Any) -> dict[str, Any]:
    """Ссылка на папку из выборки account_folders: id, имя, эмодзи и подпись."""
    keys = set(row.keys())
    name = row["name"] or ""
    emoji = (row["emoji"] or "") if "emoji" in keys else ""
    return {
        "id": int(row["id"]),
        "name": name,
        "emoji": emoji,
        "label": f"{emoji} {name}" if emoji else name,
    }


def _device(profile: Any) -> dict[str, Any] | None:
    if profile is None:
        return None
    return {
        "id": profile.id, "name": profile.name, "platform": profile.platform,
        "device_model": profile.device_model, "system_version": profile.system_version,
        "app_version": profile.app_version, "lang_code": profile.lang_code,
        "system_lang_code": profile.system_lang_code,
    }


def _preflight(result: Any) -> dict[str, Any] | None:
    if result is None:
        return None
    return {
        "ok": bool(result.ok), "mode": result.mode, "seconds": result.seconds,
        "recommendation": result.recommendation or "",
        "checks": [
            {"title": item.title, "ok": bool(item.ok), "detail": item.detail}
            for item in result.checks
        ],
    }


def _sidebar(deps: AppDeps) -> list[dict[str, Any]]:
    def walk(nodes: list[dict[str, Any]]) -> list[dict[str, Any]]:
        return [
            {"id": n["id"], "name": n["name"], "emoji": n.get("emoji") or "",
             "children": walk(n.get("children") or [])}
            for n in nodes
        ]
    return walk(folder_repo.tree(deps.db.conn))


# ---------------------------------------------------------------- bootstrap


@router.get("/bootstrap")
async def native_bootstrap(deps: AppDeps = Depends(get_deps)) -> dict[str, Any]:
    return {
        "ok": True, "version": APP_VERSION, "parser_version": TDATA_PARSER_VERSION,
        "api_configured": bool(deps.settings.api_configured),
        "local_only": bool(deps.settings.local_only),
        "pid": os.getpid(), "root": str(deps.settings.root),
        "sidebar": _sidebar(deps),
    }


# ---------------------------------------------------------------- dashboard


def _attention_item(row: Any, state: status_repo.AccountState) -> dict[str, Any]:
    item = _account(row)
    item.update(
        badge=state.label, badge_status=state.status, quarantine=bool(state.quarantine),
        reason=state.reason or "", last_check_at=state.last_check_at or "",
    )
    return item


@router.get("/dashboard")
async def native_dashboard(deps: AppDeps = Depends(get_deps)) -> dict[str, Any]:
    everyone = account_repo.list_accounts(deps.db.conn)
    states = status_repo.states_for(
        deps.db.conn, everyone, stale_minutes=pages_routes.stale_minutes(deps),
    )
    everyone = status_repo.sort_accounts(everyone, states)
    attention = pages_routes._attention(everyone, states)
    network = deps.network
    net = network.config if network is not None else deps.settings.net
    net_check = network.last_check if network is not None else None
    sync = pages_routes.sync_context(deps)
    sync["state"] = pages_routes._sync_state(deps)
    sync["status_ru"] = pages_routes.SYNC_STATUS_RU
    last = sync.get("last_sync")
    if last:
        sync["last_sync"] = {
            "status": last.get("status"), "started_at": last.get("started_at"),
            "finished_at": last.get("finished_at"),
            "accounts_ok": int(last.get("accounts_ok") or 0),
            "accounts_failed": int(last.get("accounts_failed") or 0),
        }
    return {
        "ok": True,
        "api_configured": bool(deps.settings.api_configured),
        "pid": os.getpid(),
        "problems": pages_routes._problems(deps),
        "stats": account_repo.stats(deps.db.conn),
        "net": {
            "mode": net.mode, "title": pages_routes.NET_TITLES.get(net.mode, net.mode),
            "detail": f"{net.host}:{net.port}" if net.mode in {"mtproxy", "socks5"} and net.host else "",
            "check": _preflight(net_check),
        },
        "sync": sync,
        "heat": pages_routes._heat(everyone, states),
        "attention": [_attention_item(a, states[int(a["id"])]) for a in attention[: pages_routes.PREVIEW_LIMIT]],
        "attention_total": len(attention),
        "accounts_total": len(everyone),
        "events": pages_routes._preview_events(tail(deps.db.conn, 8)),
        "integrity_notice": integrity_repo.banner_visible(deps.db, deps.integrity),
        "version": APP_VERSION, "parser_version": TDATA_PARSER_VERSION,
        "sidebar": _sidebar(deps),
    }


@router.post("/sync/{action}")
async def native_sync(action: str, request: Request, deps: AppDeps = Depends(get_deps)) -> JSONResponse:
    body = await _body(request)
    service = deps.sync
    if service is None or not deps.settings.api_configured:
        return _err("синхронизация недоступна", 409)
    if action == "pause":
        service.pause()
        return JSONResponse({"ok": True, **pages_routes._sync_state(deps)})
    if action == "resume":
        service.resume(reset=str(body.get("mode") or "") == "reset")
        return JSONResponse({"ok": True, **pages_routes._sync_state(deps)})
    if action == "run":
        try:
            pages_routes.spawn_cycle(request.app, deps)
        except HTTPException as exc:
            return _err(str(exc.detail), exc.status_code)
        return JSONResponse({"ok": True, "started": True, "busy": True})
    return _err("неизвестное действие", 404)


@router.post("/integrity/ack")
async def native_integrity_ack(deps: AppDeps = Depends(get_deps)) -> dict[str, Any]:
    integrity_repo.acknowledge(deps.db, deps.integrity)
    return {"ok": True}


# ---------------------------------------------------------------- logs


@router.get("/logs")
async def native_logs(
    level: str = "", event: str = "", account: str = "", days: int = 7, q: str = "",
    deps: AppDeps = Depends(get_deps),
) -> dict[str, Any]:
    filters = audit.clean_filters(level=level, event=event, account=account, days=days, query=q)
    rows, total = audit.search(deps.db.conn, filters)
    return {
        "ok": True,
        "rows": pages_routes._log_rows(rows),
        "total": total,
        "filters": filters,
        "events": [{"value": k, "label": v} for k, v in sorted(
            pages_routes.EVENT_LABELS.items(), key=lambda item: item[1],
        )],
        "levels": [
            {"value": "", "label": "все"}, {"value": "debug", "label": "отладка"},
            {"value": "info", "label": "инфо"}, {"value": "warn", "label": "предупреждение"},
            {"value": "error", "label": "ошибка"},
        ],
        "periods": [
            {"value": 1, "label": "за сутки"}, {"value": 7, "label": "за 7 дней"},
            {"value": 30, "label": "за 30 дней"}, {"value": 90, "label": "за 90 дней"},
            {"value": 365, "label": "за год"},
        ],
    }


# ---------------------------------------------------------------- accounts


def _folder_counts(deps: AppDeps) -> tuple[list[dict[str, Any]], dict[str, int], int, int]:
    flat = folders_context(deps.db)["flat"]
    counts = assignment_repo.counts_with_subfolders(deps.db.conn)
    total = len(account_repo.list_accounts(deps.db.conn))
    unfiled = len(assignment_repo.accounts_without_folder(deps.db.conn))
    return flat, counts, total, unfiled


def _list_payload(deps: AppDeps, *, folder: str | None, query: str, state: str = "",
                  sort: str = "status") -> dict[str, Any]:
    conn = deps.db.conn
    accounts = account_repo.list_accounts(conn)
    selected: int | str | None = None
    folder_path = ""
    if folder == "none":
        selected = "none"
        accounts = assignment_repo.accounts_without_folder(conn)
        folder_path = "Без папки"
    elif folder:
        try:
            selected = int(folder)
        except ValueError:
            selected = None
        else:
            if folder_repo.get_folder(conn, selected) is None:
                selected = None
            else:
                folder_path = folder_repo.path_of(conn, selected)
                accounts = assignment_repo.accounts_in_folder(conn, selected)
    in_scope = len(accounts)
    query = (query or "").strip()[:80]
    accounts = account_repo.filter_accounts(accounts, query)
    states = status_repo.states_for(conn, accounts, stale_minutes=pages_routes.stale_minutes(deps))
    state = state if state in STATUS_FILTERS else ""
    if state:
        accounts = [a for a in accounts if states[int(a["id"])].status == state]
    sort = sort if sort in SORTS else "status"
    accounts = accounts_routes._sort_accounts(accounts, states, sort)
    by_folder = assignment_repo.folders_by_account(conn)
    flat, counts, total, unfiled = _folder_counts(deps)
    items = []
    for acc in accounts:
        st = states[int(acc["id"])]
        item = _account(acc)
        item.update(
            badge=st.label, badge_status=st.status, quarantine=bool(st.quarantine),
            reason=st.reason or "", last_check_at=st.last_check_at or "",
            level=CARD_LEVEL.get(st.status, st.status),
            folders=[_folder_ref(f) for f in by_folder.get(int(acc["id"]), [])],
            first_folder=by_folder[int(acc["id"])][0]["name"] if by_folder.get(int(acc["id"])) else "",
            initial=(account_repo.display_name(acc).lstrip("@+•")[:1].upper() or "?"),
        )
        items.append(item)
    return {
        "ok": True,
        "accounts": items,
        "in_scope": in_scope,
        "q": query, "state_filter": state, "sort": sort,
        "selected": selected, "folder_path": folder_path,
        "folders": flat,
        "counts": {str(k): int(v) for k, v in counts.items()},
        "total": total, "unfiled": unfiled,
        "view_mode": accounts_routes._view_mode(deps),
        "sort_options": [
            {"value": "status", "label": "по статусу"}, {"value": "name", "label": "по имени"},
            {"value": "checked", "label": "по проверке"}, {"value": "created", "label": "по созданию"},
        ],
        "status_options": [
            {"value": "", "label": "все статусы"}, {"value": "ok", "label": "в порядке"},
            {"value": "risk", "label": "риск"}, {"value": "banned", "label": "забанен"},
            {"value": "unauthorized", "label": "не авторизован"},
        ],
        "sync_available": deps.sync is not None and deps.settings.api_configured,
    }


@router.get("/accounts")
async def native_accounts(
    folder: str | None = None, q: str = "", status: str = "", sort: str = "status",
    deps: AppDeps = Depends(get_deps),
) -> dict[str, Any]:
    return _list_payload(deps, folder=folder, query=q, state=status, sort=sort)


@router.post("/accounts/view")
async def native_accounts_view(request: Request, deps: AppDeps = Depends(get_deps)) -> dict[str, Any]:
    body = await _body(request)
    mode = str(body.get("view") or "")
    if mode in accounts_routes.VIEWS:
        from core.db import set_setting

        set_setting(deps.db.conn, accounts_routes.VIEW_KEY, mode)
    return {"ok": True, "view_mode": accounts_routes._view_mode(deps)}


@router.post("/accounts/bulk")
async def native_accounts_bulk(request: Request, deps: AppDeps = Depends(get_deps)) -> JSONResponse:
    body = await _body(request)
    raw_ids = body.get("account_ids") or []
    if not isinstance(raw_ids, list):
        raw_ids = [raw_ids]
    target_raw = str(body.get("folder_id") or "")
    try:
        if not raw_ids:
            raise ConflictError("выберите аккаунты галочками")
        if not target_raw:
            raise FolderError("выберите папку")
        target = None if target_raw == "none" else accounts_routes._folder_id(target_raw)
        changed = assignment_repo.assign_many(deps.db, [int(i) for i in raw_ids], target)
    except (HolderError, ValueError) as exc:
        return _err(describe_error(exc), 400)
    return {"ok": True, "moved": changed}


@router.post("/accounts/new")
async def native_account_new(request: Request, deps: AppDeps = Depends(get_deps)) -> JSONResponse:
    body = await _body(request)
    try:
        result = await deps.auth.start(str(body.get("phone") or ""))
    except HolderError as exc:
        return _err(describe_error(exc), 400)
    return JSONResponse({"ok": True, "account_id": result["account_id"]})


def _detail(deps: AppDeps, account: Any) -> dict[str, Any]:
    ctx = accounts_routes._context(deps, account)
    state = status_repo.compute_state(account, stale_minutes=pages_routes.stale_minutes(deps))
    reg = ctx["reg"]
    return {
        "account": _account(account),
        "state": _state(state),
        "reg": {
            "text": reg.get("text") or "", "value": reg.get("value") or "",
            "error": reg.get("error") or "", "manual": bool(reg.get("manual")),
            "days": reg.get("days"),
        },
        "auth_label": AUTH_RU.get(account["auth_state"], account["auth_state"] or ""),
        "source_label": SOURCE_RU.get(account["source_type"] or "phone", account["source_type"] or ""),
        "assigned": ctx["assigned"],
        "available": ctx["available"],
        "proxies": ctx["proxies"],
        "proxy_mode": ctx["proxy_mode"],
        "device": _device(ctx["device"]),
        "profile_applied": bool(ctx["profile_applied"]),
        "sync_available": bool(ctx["sync_available"]),
        "codes_available": bool(ctx["codes_available"]),
        "avatar_available": bool(ctx["avatar_available"]),
        "sessions_available": bool(ctx["sessions_available"]),
        "proxy_api": bool(ctx["proxy_api"]),
        "proxy_protocols": [
            {"value": "socks5", "label": "SOCKS5"}, {"value": "socks4", "label": "SOCKS4"},
            {"value": "http", "label": "HTTP"}, {"value": "mtproxy", "label": "MTProxy"},
        ],
        "color_options": [
            {"value": "", "label": "— без цвета —"}, {"value": "#ef6b6b", "label": "Красный"},
            {"value": "#35c58a", "label": "Зелёный"}, {"value": "#4f8cff", "label": "Синий"},
            {"value": "#8b94a7", "label": "Серый"},
        ],
    }


def _fresh(deps: AppDeps, account_id: int) -> Any:
    return account_or_404(deps.db, account_id)


@router.get("/accounts/{account_id}")
async def native_account(account_id: int, deps: AppDeps = Depends(get_deps)) -> dict[str, Any]:
    return {"ok": True, **_detail(deps, _fresh(deps, account_id))}


@router.get("/accounts/{account_id}/data")
async def native_account_data(account_id: int, deps: AppDeps = Depends(get_deps)) -> dict[str, Any]:
    account = _fresh(deps, account_id)
    ctx = accounts_routes._context(deps, account)
    state = status_repo.compute_state(account, stale_minutes=pages_routes.stale_minutes(deps))
    creds = accounts_routes._credentials(deps, account)
    return {
        "ok": True,
        "account": _account(account),
        "state": _state(state),
        "auth_label": AUTH_RU.get(account["auth_state"], account["auth_state"] or ""),
        "source_label": SOURCE_RU.get(account["source_type"] or "phone", account["source_type"] or ""),
        "folders": ctx["assigned"],
        "proxy_mode": ctx["proxy_mode"],
        "device": _device(ctx["device"]),
        "reg": {
            "text": ctx["reg"].get("text") or "", "value": ctx["reg"].get("value") or "",
            "error": ctx["reg"].get("error") or "", "manual": bool(ctx["reg"].get("manual")),
            "days": ctx["reg"].get("days"),
        },
        "credentials": {
            "available": bool(creds["available"]), "error": creds["error"] or "",
            "auth_key_hex": creds["auth_key_hex"], "dc_id": creds["dc_id"],
            "combined": creds["combined"], "session_string": creds["session_string"],
            "valid": bool(creds["valid"]), "key_bytes": creds["key_bytes"],
            "dc_matches": bool(creds["dc_matches"]),
        },
    }


@router.post("/accounts/{account_id}/code")
async def native_account_code(account_id: int, request: Request, deps: AppDeps = Depends(get_deps)) -> JSONResponse:
    body = await _body(request)
    _fresh(deps, account_id)
    try:
        await deps.auth.submit_code(account_id, str(body.get("code") or ""))
    except HolderError as exc:
        return _err(describe_error(exc), 400)
    await accounts_routes._refresh_avatar(deps, account_id)
    return JSONResponse({"ok": True, **_detail(deps, _fresh(deps, account_id))})


@router.post("/accounts/{account_id}/password")
async def native_account_password(account_id: int, request: Request, deps: AppDeps = Depends(get_deps)) -> JSONResponse:
    body = await _body(request)
    _fresh(deps, account_id)
    try:
        await deps.auth.submit_password(account_id, str(body.get("password") or ""))
    except HolderError as exc:
        return _err(describe_error(exc), 400)
    await accounts_routes._refresh_avatar(deps, account_id)
    return JSONResponse({"ok": True, **_detail(deps, _fresh(deps, account_id))})


@router.post("/accounts/{account_id}/cancel")
async def native_account_cancel(account_id: int, deps: AppDeps = Depends(get_deps)) -> dict[str, Any]:
    _fresh(deps, account_id)
    await deps.auth.cancel(account_id)
    return {"ok": True, **_detail(deps, _fresh(deps, account_id))}


@router.post("/accounts/{account_id}/restart")
async def native_account_restart(account_id: int, deps: AppDeps = Depends(get_deps)) -> JSONResponse:
    account = _fresh(deps, account_id)
    if account["auth_state"] == account_repo.READY:
        return _err("Аккаунт уже авторизован", 409)
    try:
        await deps.auth.start(account["phone"])
    except HolderError as exc:
        return _err(describe_error(exc), 400)
    return JSONResponse({"ok": True, **_detail(deps, _fresh(deps, account_id))})


def _action_error(deps: AppDeps, account_id: int, kind: str) -> str:
    return accounts_routes._job_error(deps, account_id, kind)


async def _single_action(deps: AppDeps, account_id: int, kind: str) -> JSONResponse:
    _fresh(deps, account_id)
    if kind == "sync":
        if deps.sync is None or not deps.settings.api_configured:
            return _err("Синхронизация недоступна: нет Telegram API", 409)
        try:
            outcome = await deps.sync.run_account(account_id)
        except HolderError as exc:
            return _err(describe_error(exc), 409)
        if outcome.failed:
            return JSONResponse(
                {"ok": True, "warning": _action_error(deps, account_id, "sync"),
                 **_detail(deps, _fresh(deps, account_id))},
            )
        return JSONResponse({"ok": True, "notice": "Профиль обновлён",
                             **_detail(deps, _fresh(deps, account_id))})
    if kind == "spam":
        if deps.sync is None or not deps.settings.api_configured:
            return _err("Проверка недоступна: нет Telegram API", 409)
        try:
            outcome = await deps.sync.run_spam_check(account_id)
        except HolderError as exc:
            return _err(describe_error(exc), 409)
        if outcome.failed:
            return JSONResponse(
                {"ok": True, "warning": _action_error(deps, account_id, "spambot_check"),
                 **_detail(deps, _fresh(deps, account_id))},
            )
        return JSONResponse({"ok": True, "notice": "Ответ @SpamBot сохранён",
                             **_detail(deps, _fresh(deps, account_id))})
    if kind == "codes":
        if deps.codes is None or not deps.settings.api_configured:
            return _err("Получение кода недоступно: нет Telegram API", 409)
        try:
            outcome = await deps.codes.fetch(account_id)
        except HolderError as exc:
            return _err(describe_error(exc), 409)
        if outcome.failed:
            return JSONResponse(
                {"ok": True, "warning": _action_error(deps, account_id, "codes_fetch"),
                 **_detail(deps, _fresh(deps, account_id))},
            )
        if outcome.found:
            return JSONResponse(
                {"ok": True, "notice": f"Код: {outcome.code} · сообщение от {outcome.sent_at}",
                 **_detail(deps, _fresh(deps, account_id))},
            )
        return JSONResponse(
            {"ok": True, "warning": "Код не найден в последних 5 сообщениях",
             **_detail(deps, _fresh(deps, account_id))},
        )
    if kind == "avatar":
        if deps.avatars is None or not deps.settings.api_configured:
            return _err("Обновление фото недоступно: нет Telegram API", 409)
        try:
            outcome = await deps.avatars.refresh(account_id)
        except HolderError as exc:
            return _err(describe_error(exc), 409)
        if outcome.failed:
            return JSONResponse(
                {"ok": True, "warning": _action_error(deps, account_id, "avatar_update"),
                 **_detail(deps, _fresh(deps, account_id))},
            )
        if not outcome.found:
            return JSONResponse(
                {"ok": True, "warning": "У аккаунта нет фото профиля",
                 **_detail(deps, _fresh(deps, account_id))},
            )
        return JSONResponse({"ok": True, "notice": "Фото профиля обновлено",
                             **_detail(deps, _fresh(deps, account_id))})
    return _err("неизвестное действие", 404)


@router.post("/accounts/{account_id}/sync")
async def native_account_sync(account_id: int, deps: AppDeps = Depends(get_deps)) -> JSONResponse:
    return await _single_action(deps, account_id, "sync")


@router.post("/accounts/{account_id}/spam")
async def native_account_spam(account_id: int, deps: AppDeps = Depends(get_deps)) -> JSONResponse:
    return await _single_action(deps, account_id, "spam")


@router.post("/accounts/{account_id}/codes")
async def native_account_codes(account_id: int, deps: AppDeps = Depends(get_deps)) -> JSONResponse:
    return await _single_action(deps, account_id, "codes")


@router.post("/accounts/{account_id}/avatar")
async def native_account_avatar(account_id: int, deps: AppDeps = Depends(get_deps)) -> JSONResponse:
    return await _single_action(deps, account_id, "avatar")


@router.post("/accounts/{account_id}/apply-profile")
async def native_account_apply_profile(account_id: int, deps: AppDeps = Depends(get_deps)) -> JSONResponse:
    _fresh(deps, account_id)
    if deps.device_apply is None:
        return _err("применение недоступно", 409)
    try:
        result = await deps.device_apply.apply(account_id)
    except HolderError as exc:
        return _err(str(exc), 409)
    except Exception as exc:  # noqa: BLE001
        return _err(type(exc).__name__, 409)
    return JSONResponse({"ok": True, "result": result, "notice": "Профиль применён без перелогина"})


@router.post("/accounts/{account_id}/customize")
async def native_account_customize(account_id: int, request: Request, deps: AppDeps = Depends(get_deps)) -> JSONResponse:
    body = await _body(request)
    _fresh(deps, account_id)
    try:
        account_repo.set_customization(
            deps.db.conn, account_id,
            name=str(body.get("custom_name") or ""),
            emoji=str(body.get("custom_emoji") or ""),
            tag=str(body.get("custom_tag") or ""),
            color=str(body.get("custom_color") or ""),
            note=str(body.get("custom_note") or ""),
        )
    except HolderError as exc:
        return _err(describe_error(exc), 400)
    return JSONResponse({"ok": True, "notice": "Отображение сохранено",
                         **_detail(deps, _fresh(deps, account_id))})


@router.post("/accounts/{account_id}/regdate")
async def native_account_regdate(account_id: int, request: Request, deps: AppDeps = Depends(get_deps)) -> JSONResponse:
    body = await _body(request)
    _fresh(deps, account_id)
    try:
        stored = regdate_repo.set_manual(deps.db, account_id, str(body.get("reg_date") or ""))
    except HolderError as exc:
        return _err(describe_error(exc), 400)
    notice = "Дата регистрации сохранена" if stored else "Дата сброшена: определится при синхронизации"
    return JSONResponse({"ok": True, "notice": notice, **_detail(deps, _fresh(deps, account_id))})


@router.post("/accounts/{account_id}/proxy/mode")
async def native_proxy_mode(account_id: int, request: Request, deps: AppDeps = Depends(get_deps)) -> JSONResponse:
    body = await _body(request)
    _fresh(deps, account_id)
    mode = str(body.get("mode") or "")
    try:
        proxy_repo.set_mode(deps.db, account_id, mode)
    except HolderError as exc:
        return _err(describe_error(exc), 400)
    log_event(deps.db.conn, "info", "account_proxy_mode", account_id=account_id, mode=mode)
    return JSONResponse({"ok": True, "notice": "Режим сети аккаунта сохранён",
                         **_detail(deps, _fresh(deps, account_id))})


@router.post("/accounts/{account_id}/proxy/add")
async def native_proxy_add(account_id: int, request: Request, deps: AppDeps = Depends(get_deps)) -> JSONResponse:
    body = await _body(request)
    _fresh(deps, account_id)
    try:
        spec = proxy_repo.parse_spec(
            str(body.get("protocol") or ""), str(body.get("host") or ""),
            str(body.get("port") or ""), str(body.get("username") or ""),
            str(body.get("password") or ""), str(body.get("secret") or ""),
        )
        proxy_repo.add_proxy(deps.db, deps.vault, account_id, spec)
    except HolderError as exc:
        return _err(describe_error(exc), 400)
    log_event(deps.db.conn, "info", "account_proxy_added", account_id=account_id,
              protocol=spec.protocol, host=spec.host, port=spec.port)
    return JSONResponse({"ok": True, "notice": f"Прокси добавлен: {spec.label}",
                         **_detail(deps, _fresh(deps, account_id))})


@router.post("/accounts/{account_id}/proxy/check-all")
async def native_proxy_check_all(account_id: int, deps: AppDeps = Depends(get_deps)) -> JSONResponse:
    _fresh(deps, account_id)
    try:
        results = await proxy_repo.check_account_proxies(deps.db, deps.vault, deps.settings, account_id)
    except HolderError as exc:
        return _err(describe_error(exc), 409)
    failed = [item for item in results if not item["ok"]]
    log_event(deps.db.conn, "info", "account_proxies_checked", account_id=account_id,
              checked=len(results), failed=len(failed))
    if failed:
        return JSONResponse({
            "ok": True,
            "warning": f"Проверено {len(results)}, не отвечают: {len(failed)}. Подробности — в списке прокси.",
            **_detail(deps, _fresh(deps, account_id)),
        })
    return JSONResponse({"ok": True, "notice": f"Все прокси отвечают: {len(results)}",
                         **_detail(deps, _fresh(deps, account_id))})


@router.post("/accounts/{account_id}/proxy/{proxy_id}/{action}")
async def native_proxy_action(account_id: int, proxy_id: int, action: str,
                              deps: AppDeps = Depends(get_deps)) -> JSONResponse:
    _fresh(deps, account_id)
    try:
        if action == "delete":
            proxy_repo.delete_proxy(deps.db, account_id, proxy_id)
            log_event(deps.db.conn, "info", "account_proxy_deleted", account_id=account_id, proxy_id=proxy_id)
            notice = "Прокси удалён"
        elif action == "primary":
            proxy_repo.set_primary(deps.db, account_id, proxy_id)
            notice = "Основной прокси выбран"
        elif action == "check":
            label = await proxy_repo.check_proxy(deps.db, deps.vault, deps.settings, account_id, proxy_id)
            log_event(deps.db.conn, "info", "account_proxy_checked", account_id=account_id,
                      proxy_id=proxy_id, ok=True)
            notice = f"Прокси отвечает: {label}"
        else:
            return _err("неизвестное действие", 404)
    except HolderError as exc:
        return _err(describe_error(exc), 409)
    return JSONResponse({"ok": True, "notice": notice, **_detail(deps, _fresh(deps, account_id))})


@router.post("/accounts/{account_id}/folders")
async def native_account_folder(account_id: int, request: Request, deps: AppDeps = Depends(get_deps)) -> JSONResponse:
    body = await _body(request)
    _fresh(deps, account_id)
    try:
        changed = assignment_repo.assign(
            deps.db, account_id, accounts_routes._folder_id(str(body.get("folder_id") or "")),
        )
    except HolderError as exc:
        return _err(describe_error(exc), 400)
    notice = "Папка изменена" if changed else "Аккаунт уже в этой папке"
    return JSONResponse({"ok": True, "notice": notice, **_detail(deps, _fresh(deps, account_id))})


@router.post("/accounts/{account_id}/folders/{folder_id}/delete")
async def native_account_folder_remove(account_id: int, folder_id: int,
                                       deps: AppDeps = Depends(get_deps)) -> JSONResponse:
    _fresh(deps, account_id)
    removed = assignment_repo.unassign(deps.db, account_id, folder_id)
    notice = "Аккаунт убран из папки" if removed else "Этой папки у аккаунта нет"
    return JSONResponse({"ok": True, "notice": notice, **_detail(deps, _fresh(deps, account_id))})


@router.post("/accounts/{account_id}/delete")
async def native_account_delete(account_id: int, request: Request, deps: AppDeps = Depends(get_deps)) -> JSONResponse:
    body = await _body(request)
    account = _fresh(deps, account_id)
    confirm = str(body.get("confirm") or "")
    try:
        account_repo.verify_deletion(account, confirm)
    except ConflictError as exc:
        return _err(describe_error(exc), 400)
    await deps.auth.discard(account_id)
    account_repo.soft_delete(deps.db, account_id, confirm)
    if deps.avatar_store is not None:
        deps.avatar_store.remove(account_id)
    log_event(deps.db.conn, "info", "account_deleted", removed_id=account_id)
    return {"ok": True, "deleted": account_id}


@router.get("/accounts/{account_id}/sessions")
async def native_sessions(account_id: int, deps: AppDeps = Depends(get_deps)) -> JSONResponse:
    _fresh(deps, account_id)
    if deps.sessions is None or not deps.settings.api_configured:
        return _err("Сессии недоступны: Telegram API не настроен", 409)
    try:
        items = await deps.sessions.list(account_id)
    except HolderError as exc:
        return _err(describe_error(exc), 409)
    return JSONResponse({"ok": True, "sessions": items})


@router.post("/accounts/{account_id}/sessions/revoke")
async def native_session_revoke(account_id: int, request: Request, deps: AppDeps = Depends(get_deps)) -> JSONResponse:
    body = await _body(request)
    _fresh(deps, account_id)
    if deps.sessions is None or not deps.settings.api_configured:
        return _err("Сессии недоступны: Telegram API не настроен", 409)
    try:
        await deps.sessions.revoke(account_id, str(body.get("hash") or ""))
    except HolderError as exc:
        return _err(describe_error(exc), 409)
    return {"ok": True}


@router.post("/accounts/{account_id}/session")
async def native_export_session(account_id: int, deps: AppDeps = Depends(get_deps)) -> Any:
    account = _fresh(deps, account_id)
    try:
        raw = account_repo.load_session(deps.db.conn, account_id, deps.vault)
    except HolderError as exc:
        return _err(describe_error(exc), 409)
    handle, tmp = tempfile.mkstemp(prefix=f"holder_{account_id}_", suffix=".session")
    os.close(handle)
    try:
        sqlite_session_from_string(raw, tmp)
    except HolderError as exc:
        os.unlink(tmp)
        return _err(describe_error(exc), 409)
    except OSError:
        os.unlink(tmp)
        return _err("Не удалось подготовить файл сессии", 500)
    stem = re.sub(r"[^0-9A-Za-z_.-]+", "_",
                  (account["username"] or account["phone"] or str(account_id)).lstrip("+")) or f"account_{account_id}"
    log_event(deps.db.conn, "info", "session_exported", account_id=account_id)
    from starlette.background import BackgroundTask

    return FileResponse(tmp, media_type="application/octet-stream", filename=f"{stem}.session",
                        headers={"Cache-Control": "no-store"}, background=BackgroundTask(os.unlink, tmp))


# ---------------------------------------------------------------- imports


@router.post("/import/telethon/string")
async def native_import_string(request: Request, deps: AppDeps = Depends(get_deps)) -> JSONResponse:
    body = await _body(request)
    if deps.importer is None:
        return _err("Импорт недоступен", 503)
    try:
        result = await deps.importer.import_string(
            body.get("session"), api_id=body.get("api_id"), api_hash=body.get("api_hash"),
        )
        if result.adopted:
            await deps.auth.discard(result.account_id)
    except ImportSessionError as exc:
        return _err(exc.message, 400, error_code=exc.error_code)
    payload = payload_for(deps, result.account_id, list(result.warnings))
    return JSONResponse({"ok": True, **payload})


@router.post("/import/telethon/file")
async def native_import_file(request: Request, deps: AppDeps = Depends(get_deps)) -> JSONResponse:
    if deps.importer is None:
        return _err("Импорт недоступен", 503)
    form = await request.form()
    folder: Path | None = None
    try:
        upload = form.get("file")
        if not isinstance(upload, UploadFile) or not upload.filename:
            return _err("Выберите файл сессии.", 400)
        if not upload.filename.lower().endswith((".session", ".sqlite", ".db")):
            return _err("Неподдерживаемый файл сессии.", 400)
        root = upload_root(deps.settings)
        root.mkdir(parents=True, exist_ok=True)
        folder = Path(tempfile.mkdtemp(prefix="holder-import-", dir=root))
        target = folder / "session.bin"
        size = 0
        with target.open("wb") as out:
            while chunk := await upload.read(64 * 1024):
                size += len(chunk)
                if size > deps.settings.import_max_bytes:
                    return _err("Файл слишком большой.", 413)
                out.write(chunk)
        if size == 0:
            return _err("Файл пустой.", 400)
        result = await deps.importer.import_file(
            target, api_id=form.get("api_id"), api_hash=form.get("api_hash"),
        )
        if result.adopted:
            await deps.auth.discard(result.account_id)
    except ImportSessionError as exc:
        return _err(exc.message, 400, error_code=exc.error_code)
    finally:
        if folder is not None:
            shutil.rmtree(folder, ignore_errors=True)
        await form.close()
    payload = payload_for(deps, result.account_id, list(result.warnings))
    return JSONResponse({"ok": True, **payload})


@router.post("/import/tdata")
async def native_import_tdata(request: Request, deps: AppDeps = Depends(get_deps)) -> JSONResponse:
    tdata = deps.tdata
    if tdata is None:
        return _err("Импорт TData недоступен", 503)
    form = await request.form()
    folder: Path | None = None
    try:
        upload = form.get("file")
        if not isinstance(upload, UploadFile) or not upload.filename:
            return _err("Выберите архив .zip или .tar.gz.", 400)
        suffix = next((s for s in (".tar.gz", ".tgz", ".zip") if upload.filename.lower().endswith(s)), None)
        if suffix is None:
            return _err("Выберите архив .zip или .tar.gz.", 400)
        limit = deps.settings.tdata_max_bytes
        if upload.size is not None and upload.size > limit:
            return _err("Архив слишком большой.", 413)
        root = upload_root(deps.settings)
        root.mkdir(parents=True, exist_ok=True)
        folder = Path(tempfile.mkdtemp(prefix="holder-tdata-", dir=root))
        archive = folder / f"archive{suffix}"
        size = 0
        with archive.open("wb") as out:
            while chunk := await upload.read(64 * 1024):
                size += len(chunk)
                if size > limit:
                    return _err("Архив слишком большой.", 413)
                out.write(chunk)
        if size == 0:
            return _err("Архив пустой.", 400)
        job_id = await tdata.start(
            archive, folder,
            passcode=str(form.get("local_passcode") or ""),
            api_id=form.get("api_id"), api_hash=form.get("api_hash"),
            actor="admin", converter=None,
        )
    except ImportSessionError as exc:
        if folder is not None:
            shutil.rmtree(folder, ignore_errors=True)
        return _err(exc.message, 400, error_code=exc.error_code)
    except Exception:  # noqa: BLE001
        if folder is not None:
            shutil.rmtree(folder, ignore_errors=True)
        return _err("Внутренняя ошибка импорта", 500)
    finally:
        await form.close()
    return {"ok": True, "job_id": job_id}


@router.get("/import/tdata/status/{job_id}")
async def native_import_tdata_status(job_id: str, deps: AppDeps = Depends(get_deps)) -> JSONResponse:
    if deps.tdata is None:
        return _err("Импорт TData недоступен", 503)
    data = deps.tdata.status(job_id)
    if data is None:
        return _err("Задача не найдена", 404)
    result = {
        "ok": data["status"] != "failed",
        "status": data["status"], "message": data.get("message", ""),
        "total": data.get("total", 0), "errors": data.get("errors", []),
    }
    if data["status"] == "completed":
        ids = data.get("account_ids") or data.get("account_id")
        if ids is None:
            ids = []
        if not isinstance(ids, list):
            ids = [ids]
        result["accounts"] = [payload_for(deps, int(i))["account"] for i in ids]
    return JSONResponse(result)


# ---------------------------------------------------------------- exports


@router.post("/accounts/export/telethon")
async def native_export_telethon(request: Request, deps: AppDeps = Depends(get_deps)) -> JSONResponse:
    if deps.exports is None:
        return _err("Экспорт недоступен", 409)
    body = await _body(request)
    ids = accounts_routes_ids(body)
    if not ids:
        return _err("Выберите аккаунты", 400)
    password = body.get("password")
    job_id = await deps.exports.start_telethon(ids, password=str(password) if password else None)
    return {"ok": True, "job_id": job_id, "type": "telethon"}


@router.post("/accounts/export/tdata")
async def native_export_tdata(request: Request, deps: AppDeps = Depends(get_deps)) -> JSONResponse:
    if deps.exports is None:
        return _err("Экспорт недоступен", 409)
    body = await _body(request)
    ids = accounts_routes_ids(body)
    if not ids:
        return _err("Выберите аккаунты", 400)
    passcode = body.get("passcode") or body.get("password") or ""
    mode = body.get("mode")
    try:
        job_id = await deps.exports.start_tdata(
            ids, passcode=str(passcode),
            mode=str(mode) if mode in ("single_common", "separate") else None,
            engine="native", adapter_python=None,
        )
    except Exception as exc:  # noqa: BLE001
        return _err(str(exc) or "Экспорт не удался", 400)
    return {"ok": True, "job_id": job_id, "type": "tdata"}


def accounts_routes_ids(body: dict[str, Any]) -> list[int]:
    raw = body.get("account_ids") or body.get("ids") or []
    if not isinstance(raw, list):
        raw = [raw]
    result: list[int] = []
    for item in raw:
        try:
            result.append(int(item))
        except (TypeError, ValueError):
            continue
    return result


@router.get("/export/jobs/{job_id}")
async def native_export_job(job_id: str, deps: AppDeps = Depends(get_deps)) -> JSONResponse:
    if deps.exports is None:
        return _err("Экспорт не найден", 404)
    data = deps.exports.status(job_id)
    if data is None:
        return _err("Экспорт не найден", 404)
    return JSONResponse({"ok": True, **data})


@router.get("/export/jobs/{job_id}/download")
async def native_export_download(job_id: str, deps: AppDeps = Depends(get_deps)) -> Any:
    if deps.exports is None:
        return _err("Экспорт не найден", 404)
    found = deps.exports.download(job_id)
    if found is None:
        return _err("Экспорт не найден", 404)
    path, name = found
    return FileResponse(path, media_type="application/zip", filename=name,
                        headers={"Cache-Control": "no-store", **portability.saved_path_header(path)})


@router.post("/import/package")
async def native_import_package(request: Request, deps: AppDeps = Depends(get_deps)) -> JSONResponse:
    if deps.exports is None:
        return _err("Импорт недоступен", 503)
    form = await request.form()
    try:
        upload = form.get("file")
        if not isinstance(upload, UploadFile) or not upload.filename:
            return _err("Выберите архив пакета.", 400)
        blob = await upload.read(200 * 1024 * 1024 + 1)
        if len(blob) > 200 * 1024 * 1024:
            return _err("Файл слишком большой.", 413)
        password = form.get("password")
        result = await deps.exports.import_package(
            blob, password=str(password) if isinstance(password, str) and password else None,
        )
    except ImportSessionError as exc:
        return _err(exc.message, 400, error_code=exc.error_code)
    except Exception as exc:  # noqa: BLE001
        return _err(str(exc) or "Внутренняя ошибка", 400)
    finally:
        await form.close()
    return JSONResponse({"ok": True, **result})


# ---------------------------------------------------------------- folders


def _folder_tree_payload(deps: AppDeps) -> dict[str, Any]:
    ctx = folders_context(deps.db)
    accounts = account_repo.list_accounts(deps.db.conn)
    states = status_repo.states_for(deps.db.conn, accounts, stale_minutes=pages_routes.stale_minutes(deps))
    by_account = assignment_repo.folders_by_account(deps.db.conn)
    members: dict[int, list[Any]] = {}
    for account in status_repo.sort_accounts(accounts, states):
        for folder in by_account.get(int(account["id"]), []):
            members.setdefault(int(folder["id"]), []).append(account)
    loose = status_repo.sort_accounts(assignment_repo.accounts_without_folder(deps.db.conn), states)
    flat_ids = {item["id"] for item in ctx["flat"]}

    def item(acc: Any) -> dict[str, Any]:
        st = states[int(acc["id"])]
        data = _account(acc)
        data.update(badge=st.label, badge_status=st.status, quarantine=bool(st.quarantine))
        return data

    blocked = folders_routes_blocked(ctx["tree"])

    def node(n: dict[str, Any]) -> dict[str, Any]:
        return {
            "id": n["id"], "name": n["name"], "emoji": n.get("emoji") or "",
            "parent_id": n.get("parent_id"), "children": [node(c) for c in n.get("children", [])],
            "accounts": [item(a) for a in members.get(int(n["id"]), [])],
        }

    return {
        "ok": True,
        "tree": [node(n) for n in ctx["tree"]],
        "flat": [f for f in ctx["flat"] if f["id"] in flat_ids],
        "blocked": {str(k): sorted(v) for k, v in blocked.items()},
        "counts": {str(k): int(v) for k, v in assignment_repo.counts_with_subfolders(deps.db.conn).items()},
        "total": len(accounts),
        "unfiled": len(loose),
        "loose": [item(a) for a in loose],
        "max_depth": folder_repo.MAX_DEPTH,
        "sync_available": deps.sync is not None and deps.settings.api_configured,
    }


def folders_routes_blocked(tree: list[dict[str, Any]]) -> dict[int, set[int]]:
    result: dict[int, set[int]] = {}

    def walk(node: dict[str, Any]) -> set[int]:
        ids = {node["id"]}
        for child in node.get("children", []):
            ids |= walk(child)
        result[node["id"]] = ids
        return ids

    for root in tree:
        walk(root)
    return result


@router.get("/folders")
async def native_folders(deps: AppDeps = Depends(get_deps)) -> dict[str, Any]:
    return _folder_tree_payload(deps)


@router.post("/folders")
async def native_folder_create(request: Request, deps: AppDeps = Depends(get_deps)) -> JSONResponse:
    body = await _body(request)
    try:
        folder_repo.create_folder(
            deps.db, str(body.get("name") or ""),
            accounts_routes_folder_parent(body.get("parent_id")), emoji=body.get("emoji"),
        )
    except FolderError as exc:
        return _err(str(exc), 400)
    return JSONResponse({"ok": True, "notice": "Папка создана", **_folder_tree_payload(deps)})


def accounts_routes_folder_parent(raw: Any) -> int | None:
    if raw in (None, "", "null"):
        return None
    try:
        return int(str(raw))
    except ValueError as exc:
        raise FolderError("некорректная родительская папка") from exc


@router.post("/folders/{folder_id}/edit")
async def native_folder_edit(folder_id: int, request: Request, deps: AppDeps = Depends(get_deps)) -> JSONResponse:
    body = await _body(request)
    try:
        folder_repo.update_folder(
            deps.db, folder_id, str(body.get("name") or ""), body.get("emoji"),
            accounts_routes_folder_parent(body.get("parent_id")),
        )
    except FolderError as exc:
        return _err(str(exc), 400)
    return JSONResponse({"ok": True, "notice": "Папка сохранена", **_folder_tree_payload(deps)})


@router.post("/folders/{folder_id}/delete")
async def native_folder_delete(folder_id: int, deps: AppDeps = Depends(get_deps)) -> JSONResponse:
    try:
        folder_repo.delete_folder(deps.db, folder_id)
    except FolderError as exc:
        return _err(str(exc), 400)
    return JSONResponse({"ok": True, "notice": "Папка удалена", **_folder_tree_payload(deps)})


# ---------------------------------------------------------------- send


@router.get("/send")
async def native_send_page(deps: AppDeps = Depends(get_deps)) -> dict[str, Any]:
    ready = []
    for row in account_repo.list_accounts(deps.db.conn):
        if row["auth_state"] == account_repo.READY:
            data = _account(row)
            ready.append({
                "id": data["id"], "label": f"{row['first_name'] or row['phone']} · {row['phone']}",
                "display_name": data["display_name"],
            })
    from web.routes import messages as messages_routes

    return {
        "ok": True,
        "accounts": ready,
        "recent": messages_routes._recent(deps),
        "api_ready": bool(deps.settings.api_configured and deps.send is not None),
        "upload_mb": deps.settings.upload_mb,
        "formats": [
            {"value": "", "label": "Без формата"}, {"value": "html", "label": "HTML"},
            {"value": "md", "label": "Markdown"},
        ],
    }


@router.post("/send")
async def native_send(request: Request, deps: AppDeps = Depends(get_deps)) -> JSONResponse:
    from web.routes import messages as messages_routes

    form = await request.form()
    try:
        data = {k: str(v) for k, v in form.items() if isinstance(v, str)}
        service = deps.send
        if not deps.settings.api_configured or service is None:
            return _err("Отправка недоступна: нет Telegram API", 409)
        upload = form.get("file")
        upload = upload if isinstance(upload, UploadFile) and upload.filename else None
        try:
            outcome = await messages_routes._deliver(deps, service, data, upload)
        except HolderError as exc:
            return _err(describe_error(exc), 400)
        from core import jobs as job_repo

        job = job_repo.get_job(deps.db.conn, outcome.job_id)
        chat = messages_routes._field(job, "payload", "target") if job is not None else "—"
        if outcome.ok:
            message_id = messages_routes._field(job, "result", "message_id") if job is not None else None
            kind = messages_routes._file_kind(job) if job is not None else None
            suffix = f" · {kind}" if kind else ""
            return JSONResponse({"ok": True, "notice": f"Отправлено: {chat}, сообщение {message_id}{suffix}"})
        if outcome.unknown:
            return JSONResponse({"ok": True, "warning": (
                f"Исход неизвестен: сообщение в {chat} могло уйти. "
                "Проверьте чат вручную — автоматического повтора нет."
            )})
        error = job["error"] if job is not None else outcome.status
        return _err(f"Не отправлено: {error}", 400)
    finally:
        await form.close()


# ---------------------------------------------------------------- settings


def _sync_schedule(deps: AppDeps) -> dict[str, Any]:
    schedule = runtime_settings.sync_schedule(
        deps.db.conn,
        default_minutes=max(1, deps.settings.sync_minutes),
        default_jitter_pct=max(0, deps.settings.sync_jitter),
    )
    return {
        "minutes": schedule.minutes, "jitter_pct": schedule.jitter_pct,
        "quiet": bool(schedule.quiet), "quiet_from": schedule.quiet_from,
        "quiet_to": schedule.quiet_to, "tz_minutes": schedule.tz_minutes,
    }


@router.get("/settings")
async def native_settings(deps: AppDeps = Depends(get_deps)) -> dict[str, Any]:
    network = deps.network
    config = network.config if network is not None else deps.settings.net
    schedule = _sync_schedule(deps)
    storage = runtime_settings.storage_policy(
        deps.db.conn, default_hours=deps.settings.backup_hours, default_keep=deps.settings.backup_keep,
    )
    limits = runtime_settings.effective_limits(deps.db.conn, deps.settings)
    specs = []
    for spec in runtime_settings.LIMIT_SPECS:
        specs.append({
            "key": spec.key, "title": spec.title, "unit": spec.unit, "low": spec.low,
            "high": spec.high, "recommended": spec.recommended,
            "value": limits.get(spec.key),
            "source": runtime_settings.limit_sources(deps.db.conn, deps.settings).get(spec.key, ""),
        })
    maintenance = runtime_settings.maintenance_settings(deps.db.conn)
    return {
        "ok": True,
        "network": {
            "available": network is not None,
            "mode": config.mode, "link_value": settings_routes._link_value(config),
            "label": config.label(),
            "modes": settings_routes.network_modes(),
            "last_check": _preflight(network.last_check if network is not None else None),
        },
        "sync": {
            "available": deps.sync is not None and deps.settings.sync_enabled,
            "on_start": _setting(deps, "sync_on_start") == "1",
            "schedule": schedule,
            "quiet_zones": list(runtime_settings.QUIET_ZONES),
        },
        "storage": {
            "backup_hours": storage.backup_hours, "backup_keep": storage.backup_keep,
            "log_days": storage.log_days, "log_rows": storage.log_rows,
            "session_ttl_hours": runtime_settings.session_ttl_seconds(deps.db.conn) // 3600,
        },
        "limits": specs,
        "maintenance": {
            "enabled": bool(maintenance.enabled), "hours": maintenance.hours,
            "wal_mb": maintenance.wal_threshold_bytes // 1048576,
            "vacuum_pct": maintenance.vacuum_threshold_pct,
            "state": runtime_settings.maintenance_state(deps.db.conn),
        },
        "exports": [
            {"name": item["name"], "size_kb": round(item["size"] / 1024),
             "at": item["at"].strftime("%Y-%m-%d %H:%M") if hasattr(item["at"], "strftime") else str(item["at"])}
            for item in portability.list_exports(deps.db)
        ],
        "app_version": APP_VERSION, "parser_version": TDATA_PARSER_VERSION,
        "device_profiles": {
            "counts": device_profiles.counts(deps.db.conn),
        },
    }


def _setting(deps: AppDeps, key: str) -> str:
    from core.db import get_setting

    return get_setting(deps.db.conn, key) or ""


@router.post("/settings/network")
async def native_save_network(request: Request, deps: AppDeps = Depends(get_deps)) -> JSONResponse:
    body = await _body(request)
    if deps.network is None:
        return _err("Настройки сети недоступны", 409)
    try:
        config = deps.network.update(str(body.get("mode") or ""), str(body.get("link") or ""))
    except HolderError as exc:
        return _err(describe_error(exc), 400)
    return {"ok": True, "notice": f"Режим сохранён: {config.label()}"}


@router.post("/settings/network/check")
async def native_check_network(deps: AppDeps = Depends(get_deps)) -> JSONResponse:
    if deps.network is None:
        return _err("Проверка недоступна", 409)
    result = await deps.network.check()
    return JSONResponse({"ok": True, "notice": "Проверка завершена", "checked": _preflight(result)})


@router.post("/settings/sync-start")
async def native_sync_start(request: Request, deps: AppDeps = Depends(get_deps)) -> dict[str, Any]:
    from core.db import set_setting

    body = await _body(request)
    value = _truthy(body.get("enabled"))
    set_setting(deps.db.conn, "sync_on_start", "1" if value else "0")
    return {"ok": True, "enabled": value}


@router.post("/settings/sync-schedule")
async def native_sync_schedule(request: Request, deps: AppDeps = Depends(get_deps)) -> JSONResponse:
    body = await _body(request)
    try:
        minutes = int(body.get("minutes"))
        jitter = int(body.get("jitter"))
        quiet_from = int(body.get("quiet_from", 23))
        quiet_to = int(body.get("quiet_to", 7))
        tz_minutes = int(body.get("tz_minutes", 0))
        if not 1 <= minutes <= 1440:
            raise ValueError("интервал: от 1 до 1440 минут")
        if not 0 <= jitter <= 50:
            raise ValueError("разброс: от 0 до 50 %")
        if not 0 <= quiet_from <= 23 or not 0 <= quiet_to <= 23:
            raise ValueError("тихие часы: от 0 до 23")
        if tz_minutes not in runtime_settings.QUIET_ZONES:
            raise ValueError("неизвестный часовой пояс")
    except (ValueError, TypeError) as exc:
        return _err(str(exc), 400)
    runtime_settings.set_int(deps.db.conn, runtime_settings.SYNC_MINUTES_KEY, minutes, 1, 1440)
    runtime_settings.set_int(deps.db.conn, runtime_settings.SYNC_JITTER_KEY, jitter, 0, 50)
    runtime_settings.set_flag(deps.db.conn, runtime_settings.QUIET_ON_KEY, _truthy(body.get("quiet")))
    runtime_settings.set_int(deps.db.conn, runtime_settings.QUIET_FROM_KEY, quiet_from, 0, 23)
    runtime_settings.set_int(deps.db.conn, runtime_settings.QUIET_TO_KEY, quiet_to, 0, 23)
    runtime_settings.set_int(deps.db.conn, runtime_settings.QUIET_TZ_KEY, tz_minutes, -720, 840)
    if deps.sync is not None:
        deps.sync.schedule_changed()
    log_event(deps.db.conn, "info", "sync_schedule_saved", minutes=minutes, jitter=jitter,
              quiet_from=quiet_from, quiet_to=quiet_to, tz_minutes=tz_minutes)
    return {"ok": True, "notice": "Расписание синхронизации сохранено"}


def _truthy(value: Any) -> bool:
    if isinstance(value, bool):
        return value
    return str(value or "").strip().lower() in {"1", "true", "on", "yes"}


@router.post("/settings/storage")
async def native_save_storage(request: Request, deps: AppDeps = Depends(get_deps)) -> JSONResponse:
    body = await _body(request)
    try:
        backup_hours = int(body.get("backup_hours", "12"))
        backup_keep = int(body.get("backup_keep", "7"))
        log_days = int(body.get("log_days", "7"))
        log_rows = int(body.get("log_rows", "20000"))
        session_hours = int(body.get("session_ttl_hours", "12"))
        if not 1 <= backup_hours <= 168:
            raise runtime_settings.SettingError("резервные копии: от 1 до 168 часов")
        if not 1 <= backup_keep <= 60:
            raise runtime_settings.SettingError("хранить копий: от 1 до 60")
        if not 0 <= log_days <= 365:
            raise runtime_settings.SettingError("журнал: от 0 до 365 дней")
        if not 1000 <= log_rows <= 200000:
            raise runtime_settings.SettingError("строк журнала: от 1000 до 200000")
        if not 1 <= session_hours <= 720:
            raise runtime_settings.SettingError("сессия панели: от 1 до 720 часов")
    except (ValueError, runtime_settings.SettingError) as exc:
        return _err(str(exc), 400)
    runtime_settings.set_int(deps.db.conn, runtime_settings.BACKUP_HOURS_KEY, backup_hours, 1, 168)
    runtime_settings.set_int(deps.db.conn, runtime_settings.BACKUP_KEEP_KEY, backup_keep, 1, 60)
    runtime_settings.set_int(deps.db.conn, runtime_settings.LOG_DAYS_KEY, log_days, 0, 365)
    runtime_settings.set_int(deps.db.conn, runtime_settings.LOG_ROWS_KEY, log_rows, 1000, 200000)
    runtime_settings.set_session_ttl(deps.db.conn, session_hours)
    if _truthy(body.get("cut_sessions")):
        runtime_settings.cut_sessions(deps.db.conn)
    policy = runtime_settings.storage_policy(
        deps.db.conn, default_hours=deps.settings.backup_hours, default_keep=deps.settings.backup_keep,
    )
    removed = runtime_settings.prune_logs(deps.db.conn, policy)
    log_event(deps.db.conn, "info", "storage_settings_saved", backup_hours=policy.backup_hours,
              backup_keep=policy.backup_keep, log_days=policy.log_days, log_rows=policy.log_rows,
              session_ttl_hours=session_hours, logs_removed=removed)
    notice = "Настройки хранения сохранены"
    if removed:
        notice += f". Удалено старых записей: {removed}"
    return {"ok": True, "notice": notice}


@router.post("/settings/limits")
async def native_save_limits(request: Request, deps: AppDeps = Depends(get_deps)) -> JSONResponse:
    body = await _body(request)
    if _truthy(body.get("reset_limits")):
        runtime_settings.reset_limits(deps.db.conn)
        log_event(deps.db.conn, "info", "limits_reset")
        return {"ok": True, "notice": "Лимиты сброшены к значениям по умолчанию"}
    saved: list[str] = []
    try:
        for spec in runtime_settings.LIMIT_SPECS:
            if spec.key in body:
                runtime_settings.set_limit(deps.db.conn, spec.key, body[spec.key])
                saved.append(spec.key)
    except runtime_settings.SettingError as exc:
        return _err(str(exc), 422)
    log_event(deps.db.conn, "info", "limits_saved", keys=", ".join(saved))
    return {"ok": True, "notice": f"Сохранено лимитов: {len(saved)}"}


@router.post("/settings/maintenance")
async def native_save_maintenance(request: Request, deps: AppDeps = Depends(get_deps)) -> JSONResponse:
    body = await _body(request)
    try:
        enabled = _truthy(body.get("enabled"))
        hours = int(body.get("hours", "24"))
        wal_mb = int(body.get("wal_mb", "64"))
        vacuum_pct = int(body.get("vacuum_pct", "25"))
        runtime_settings.set_flag(deps.db.conn, runtime_settings.MAINTENANCE_ENABLED_KEY, enabled)
        runtime_settings.set_int(deps.db.conn, runtime_settings.MAINTENANCE_HOURS_KEY, hours, 1, 168)
        runtime_settings.set_int(deps.db.conn, runtime_settings.MAINTENANCE_WAL_MB_KEY, wal_mb, 4, 1024)
        runtime_settings.set_int(deps.db.conn, runtime_settings.MAINTENANCE_VACUUM_PCT_KEY, vacuum_pct, 1, 90)
    except (ValueError, runtime_settings.SettingError) as exc:
        return _err(str(exc), 422)
    log_event(deps.db.conn, "info", "maintenance_settings_saved", enabled=enabled,
              hours=hours, wal_mb=wal_mb, vacuum_pct=vacuum_pct)
    return {"ok": True, "notice": "Обслуживание сохранено"}


@router.post("/settings/export")
async def native_export_panel(deps: AppDeps = Depends(get_deps)) -> JSONResponse:
    try:
        done = await asyncio.to_thread(
            portability.export_panel, deps.db, deps.vault, settings_routes._avatar_dir(deps),
        )
    except HolderError as exc:
        return _err(str(exc), 500)
    return {
        "ok": True, "notice": "Экспорт готов", "download": done.path.name,
        "lines": [
            f"Файл: {done.path.name}", f"Размер: {done.size // 1024} КБ",
            f"Аккаунтов: {done.accounts}", f"Папок: {done.folders}", f"Аватаров: {done.avatars}",
        ],
    }


@router.post("/settings/import")
async def native_import_panel(request: Request, deps: AppDeps = Depends(get_deps)) -> JSONResponse:
    from core.errors import ArchiveError, SendError
    from core.send import remove_upload

    form = await request.form()
    try:
        upload = form.get("file")
        if not isinstance(upload, UploadFile) or not upload.filename:
            return _err("Выберите файл .holder", 400)
        if settings_routes._busy(deps):
            return _err("Дождитесь окончания синхронизации и задач, затем повторите", 409)
        try:
            stored = await store_upload(upload, portability.imports_dir(deps.db), web_import_limit(deps.settings))
        except SendError as exc:
            return _err(str(exc), 400)
        try:
            blob = stored.path.read_bytes()
        finally:
            remove_upload(stored.path)
        try:
            info = portability.inspect_archive(deps.db, deps.vault, blob)
        except ArchiveError as exc:
            return _err(str(exc), 400)
        if info.conflicts:
            settings_routes._cleanup_pending(deps)
            token = secrets.token_hex(16)
            path = settings_routes._pending_path(deps, token)
            if path is None:
                return _err("Не удалось подготовить импорт, повторите", 400)
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(blob)
            return JSONResponse({
                "ok": True, "kind": "conflicts", "title": "Найдены совпадения",
                "token": token, "filename": upload.filename, "accounts": info.accounts,
                "conflicts": list(info.conflicts[:5]), "more": max(0, len(info.conflicts) - 5),
                "total": len(info.conflicts), "warnings": list(info.warnings),
            })
        result = await _apply_panel_import(deps, blob, "skip", upload.filename)
        return JSONResponse(result)
    finally:
        await form.close()


def web_import_limit(settings: Any) -> int:
    from web.deps import import_limit

    return import_limit(settings)


async def _apply_panel_import(deps: AppDeps, blob: bytes, policy: str, filename: str) -> dict[str, Any]:
    from core.errors import ArchiveError

    sync = deps.sync
    was_paused = bool(sync is not None and sync.paused)
    if sync is not None and not was_paused:
        sync.pause()
    try:
        await deps.maintenance.begin()
        if sync is not None and sync.busy:
            deadline = time.monotonic() + 5
            while sync.busy and time.monotonic() < deadline:
                await asyncio.sleep(0.05)
            if sync.busy:
                return {"ok": False, "error": "Синхронизация не успела остановиться, повторите"}
        try:
            done = portability.import_panel(deps.db, deps.vault, settings_routes._avatar_dir(deps), blob, policy)
        except ArchiveError as exc:
            return {"ok": False, "error": str(exc)}
        deps.integrity.ok = True
        deps.integrity.hash = integrity_repo.hash_file(deps.db.path)
        return {"ok": True, "title": "Импорт завершён",
                "lines": settings_routes._result_lines(done) + [f"Файл: {filename}"], "notice": "Импорт завершён"}
    finally:
        deps.maintenance.end()
        if sync is not None and not was_paused:
            sync.resume(reset=True)


@router.post("/settings/import/confirm")
async def native_import_confirm(request: Request, deps: AppDeps = Depends(get_deps)) -> JSONResponse:
    body = await _body(request)
    path = settings_routes._pending_path(deps, str(body.get("pending") or ""))
    if path is None or not path.is_file():
        return _err("Архив не найден или устарел: загрузите его снова", 400)
    policy = str(body.get("policy") or "")
    try:
        blob = path.read_bytes()
    finally:
        if policy == "cancel" or policy not in portability.POLICIES:
            path.unlink(missing_ok=True)
    if policy == "cancel":
        return {"ok": True, "title": "Импорт отменён", "lines": ["Данные не изменены."], "notice": "Импорт отменён"}
    if policy not in portability.POLICIES:
        return _err("Выберите вариант: пропустить, перезаписать или копии", 400)
    if settings_routes._busy(deps):
        return _err("Дождитесь окончания синхронизации и задач, затем повторите", 409)
    try:
        result = await _apply_panel_import(deps, blob, policy, str(body.get("filename") or "архив"))
    finally:
        path.unlink(missing_ok=True)
    return JSONResponse(result)


# ---------------------------------------------------------------- diagnostics


@router.get("/diagnostics")
async def native_diagnostics(request: Request, deps: AppDeps = Depends(get_deps)) -> dict[str, Any]:
    overview = diagnostics_routes._overview(deps, request)
    service = diagnostics_routes._service(deps)
    return {
        "ok": True,
        "overview": {
            "problems": overview["problems"], "queue": overview["queue"],
            "imports_today": overview["imports_today"],
            "size": overview["size"], "uptime_seconds": overview["uptime_seconds"],
            "parser_version": overview["parser_version"],
            "app_version": overview["app_version"],
            "crypto": overview["crypto"],
            "sync": {
                "last_sync": pages_routes.sync_context(deps).get("last_sync"),
                "available": pages_routes.sync_context(deps).get("sync_available"),
            },
        },
        "problems": [item.as_dict() for item in service.all()],
        "imports": diagnostics_routes._imports_feed(deps.db.conn),
        "errors": diagnostics_routes._import_errors(deps.db.conn),
        "maintenance": overview["housekeeping"],
        "metrics_periods": [
            {"value": "24h", "label": "24 ч"}, {"value": "7d", "label": "7 дней"},
            {"value": "30d", "label": "30 дней"},
        ],
    }


@router.get("/diagnostics/metrics")
async def native_diagnostics_metrics(period: str = "24h", deps: AppDeps = Depends(get_deps)) -> dict[str, Any]:
    from core import metrics as metrics_repo

    days = diagnostics_routes._period_days(period)
    keys = (
        "imports_total", "import_errors_total", "tdata_sessions_found",
        "tdata_sessions_imported", "tdata_sessions_skipped", "tdata_parser_versions",
        "preview_created", "preview_committed", "preview_expired",
        "flood_wait_total", "sync_cycle", "jobs_queue", "db_size_bytes",
        "wal_size_bytes",
    )
    return {
        "ok": True, "period": period,
        "metrics": {key: metrics_repo.series(deps.db.conn, key, days) for key in keys},
    }


@router.post("/diagnostics/problems/{uid}/mute")
async def native_problem_mute(uid: str, deps: AppDeps = Depends(get_deps)) -> JSONResponse:
    service = diagnostics_routes._service(deps)
    if not service.mute(uid, actor="admin"):
        return _err("Проблема не найдена", 404)
    return {"ok": True, "problems": service.summary().as_dict()}


@router.post("/diagnostics/problems/{uid}/unmute")
async def native_problem_unmute(uid: str, deps: AppDeps = Depends(get_deps)) -> dict[str, Any]:
    service = diagnostics_routes._service(deps)
    service.unmute(uid)
    return {"ok": True, "problems": service.summary().as_dict()}


@router.post("/maintenance/run")
async def native_maintenance_run(deps: AppDeps = Depends(get_deps)) -> JSONResponse:
    if deps.housekeeping is None:
        return _err("Обслуживание недоступно", 503)
    result = await deps.housekeeping.run_once(force=True)
    return JSONResponse({"ok": bool(result.get("ok")), "notice": "Обслуживание завершено", **result})


# ---------------------------------------------------------------- device profiles


@router.get("/device-profiles")
async def native_profiles(deps: AppDeps = Depends(get_deps)) -> dict[str, Any]:
    return {
        "ok": True,
        "counts": device_profiles.counts(deps.db.conn),
        "profiles": [dict(row) for row in device_profiles.list_profiles(deps.db.conn, limit=300)],
        "auto_assign": runtime_settings.device_auto_assign(deps.db.conn),
        "strict": runtime_settings.device_strict(deps.db.conn),
        "apply_on_import": runtime_settings.apply_profile_on_import(deps.db.conn),
        "export_ttl": runtime_settings.export_ttl_minutes(deps.db.conn),
        "tdata_mode": runtime_settings.tdata_export_mode(deps.db.conn),
        "tdata_modes": [
            {"value": "single_common", "label": "Один общий"},
            {"value": "separate", "label": "Отдельный на аккаунт"},
        ],
    }


@router.post("/device-profiles/import")
async def native_profiles_import(request: Request, deps: AppDeps = Depends(get_deps)) -> JSONResponse:
    form = await request.form()
    try:
        upload = form.get("file")
        if not isinstance(upload, UploadFile) or not upload.filename:
            return _err("Выберите файл .json, .csv или .txt", 400)
        raw = await upload.read(8 * 1024 * 1024 + 1)
        if len(raw) > 8 * 1024 * 1024:
            return _err("Список слишком большой", 413)
        text = raw.decode("utf-8", errors="replace")
        items, errors = device_profiles.parse_profiles(text, upload.filename)
        if not items and errors:
            return _err("; ".join(errors[:5]), 422)
        added, skipped, more = device_profiles.import_profiles(deps.db, items, source="import")
    finally:
        await form.close()
    all_errors = (errors + more)[:20]
    return {
        "ok": True,
        "notice": f"Добавлено профилей: {added}, пропущено дублей: {skipped}, ошибок: {len(all_errors)}",
        "report": {"added": added, "skipped": skipped, "errors": all_errors},
    }


@router.post("/device-profiles/settings")
async def native_profiles_settings(request: Request, deps: AppDeps = Depends(get_deps)) -> JSONResponse:
    body = await _body(request)
    runtime_settings.set_device_settings(
        deps.db.conn, auto_assign=_truthy(body.get("auto_assign")),
        strict=_truthy(body.get("strict")), apply_on_import=_truthy(body.get("apply_on_import")),
    )
    try:
        runtime_settings.set_export_settings(
            deps.db.conn, ttl_minutes=int(body.get("export_ttl", 30)),
            mode=str(body.get("tdata_mode") or "single_common"),
        )
    except (ValueError, runtime_settings.SettingError) as exc:
        return _err(str(exc), 422)
    return {"ok": True, "notice": "Настройки профилей сохранены"}


@router.post("/device-profiles/check")
async def native_profiles_check(deps: AppDeps = Depends(get_deps)) -> dict[str, Any]:
    result = await asyncio.to_thread(profile_guard.run_check, deps.db)
    return {"ok": True, **result}


@router.post("/device-profiles/{profile_id}/{action}")
async def native_profile_action(profile_id: int, action: str, deps: AppDeps = Depends(get_deps)) -> JSONResponse:
    if action == "disable":
        if not device_profiles.disable(deps.db, profile_id):
            return _err("Профиль не найден", 404)
        return {"ok": True, "notice": "Профиль выключен"}
    if action == "release":
        if device_profiles.release_profile(deps.db, profile_id) is None:
            return _err("Профиль не найден", 404)
        return {"ok": True, "notice": "Профиль освобождён"}
    return _err("неизвестное действие", 404)
