"""Страницы аккаунтов и шаги авторизации."""

from __future__ import annotations

import os
import re
import sqlite3
import tempfile
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, RedirectResponse
from starlette.background import BackgroundTask
from starlette.responses import Response

from core import account_proxies as proxy_repo
from core import accounts as account_repo
from core import device_profiles
from core import assignments as assignment_repo
from core import folders as folder_repo
from core import jobs as job_repo
from core import regdate as regdate_repo
from core import status as status_repo
from core.db import get_setting, set_setting
from core.errors import ConflictError, FolderError, HolderError
from core.events import log_event
from core.sessions import SessionsService
from core.telethon_port import sqlite_session_from_string
from web.deps import (
    AppDeps,
    account_or_404,
    describe_error,
    folders_context,
    get_deps,
    is_admin,
    read_form,
    read_form_lists,
)
from web.routes.pages import stale_minutes

router = APIRouter(prefix="/accounts")

# Заглушка для аккаунтов, которые больше не отдают профиль.
FALLBACK_AVATAR_FILE = Path(__file__).resolve().parent.parent / "static" / "avatar-ghost.png"


def _context(deps: AppDeps, account: sqlite3.Row) -> dict:
    """Данные, общие для карточки, страницы редактирования и полных данных."""
    flat = folders_context(deps.db)["flat"]
    assigned_ids = assignment_repo.folder_ids(deps.db.conn, account["id"])
    return {
        "reg": regdate_repo.view(account),
        "assigned": [item for item in flat if item["id"] in assigned_ids],
        "available": [item for item in flat if item["id"] not in assigned_ids],
        "sync_available": deps.sync is not None and deps.settings.api_configured,
        "codes_available": deps.codes is not None and deps.settings.api_configured,
        "avatar_available": deps.avatars is not None and deps.settings.api_configured,
        "sessions_available": deps.sessions is not None and deps.settings.api_configured,
        "proxy_mode": account["proxy_mode"] or proxy_repo.MODE_PANEL,
        "proxies": proxy_repo.public_list(deps.db.conn, deps.vault, account["id"]),
        "proxy_api": deps.settings.api_configured,
        "device": device_profiles.profile_for_account(deps.db.conn, account["id"]),
        "profile_applied": account["device_profile_applied_at"],
    }


def _view(
    request: Request,
    deps: AppDeps,
    account: sqlite3.Row,
    *,
    status: int = 200,
    error: str | None = None,
    notice: str | None = None,
    warning: str | None = None,
) -> HTMLResponse:
    """Отрисовать карточку аккаунта в текущем состоянии."""
    return deps.renderer.render(
        request, "account.html", page="accounts", status=status,
        acc=account, error=error, notice=notice, warning=warning,
        **_context(deps, account),
    )


def _edit_view(
    request: Request,
    deps: AppDeps,
    account: sqlite3.Row,
    *,
    status: int = 200,
    error: str | None = None,
    notice: str | None = None,
    warning: str | None = None,
) -> HTMLResponse:
    """Отрисовать страницу редактирования аккаунта."""
    return deps.renderer.render(
        request, "account_edit.html", page="accounts", status=status,
        acc=account, error=error, notice=notice, warning=warning,
        **_context(deps, account),
    )


def _credentials(deps: AppDeps, account: sqlite3.Row) -> dict:
    """Валидные реквизиты сессии для раздела «Полные данные».

    Auth Key и DC берутся из сохранённой сессии (единый источник правды):
    ключ выдаёт Telegram один раз при входе, DC фиксируется в `session_dc`
    при авторизации и дальше не меняется. Секреты не пишутся в журнал.
    """
    result = {
        "available": False, "error": None, "auth_key_hex": "", "dc_id": None,
        "combined": "", "session_string": "", "valid": False, "key_bytes": 0,
        "dc_matches": True,
    }
    if not account["session_enc"]:
        result["error"] = "Сессия ещё не сохранена: аккаунт не авторизован."
        return result
    try:
        session = account_repo.load_session(deps.db.conn, account["id"], deps.vault)
    except HolderError as exc:
        result["error"] = "Не удалось расшифровать сессию: " + describe_error(exc)
        return result
    try:
        from telethon.sessions import StringSession

        parsed = StringSession("".join(session.split()))
        key = parsed.auth_key.key if parsed.auth_key is not None else b""
        dc = int(parsed.dc_id or 0)
    except Exception:  # noqa: BLE001 — битую строку не показываем как данные
        result["error"] = "Строка сессии повреждена и не разбирается."
        return result
    stored_dc = int(account["session_dc"] or 0)
    dc_matches = stored_dc == 0 or stored_dc == dc
    key_hex = key.hex().upper()
    result.update({
        "available": True,
        "auth_key_hex": key_hex,
        "dc_id": dc,
        "combined": f"{key_hex}:{dc}" if key_hex and dc else "",
        "session_string": session,
        "key_bytes": len(key),
        "dc_matches": dc_matches,
        "valid": len(key) == 256 and any(key) and 1 <= dc <= 5 and dc_matches,
    })
    return result


def _data_view(
    request: Request, deps: AppDeps, account: sqlite3.Row
) -> HTMLResponse:
    """Страница «Полные данные»: всё, что известно об аккаунте, включая ключи."""
    context = _context(deps, account)
    state = status_repo.compute_state(account, stale_minutes=stale_minutes(deps))
    return deps.renderer.render(
        request, "account_data.html", page="accounts",
        acc=account, state=state,
        reg=context["reg"], device=context["device"],
        folders=context["assigned"],
        proxy_mode=context["proxy_mode"],
        credentials=_credentials(deps, account),
    )


def _back(account_id: int) -> RedirectResponse:
    return RedirectResponse(f"/accounts/{account_id}", status_code=303)


async def _refresh_avatar(deps: AppDeps, account_id: int) -> None:
    """Скачать фото сразу после входа; сбой не отменяет авторизацию."""
    if deps.avatars is None or not deps.settings.api_configured:
        return
    try:
        await deps.avatars.refresh(account_id)
    except HolderError:
        return


VIEW_KEY = "accounts_view"
VIEWS = ("table", "cards")
SORTS = ("status", "name", "checked", "created")
STATUS_FILTERS = ("", "ok", "risk", "banned", "unauthorized")


CARD_LEVEL = {"ok": "ok", "risk": "warn", "banned": "err", "unauthorized": "idle"}


def _cards(accounts: list, by_folder: dict, states: dict) -> list[dict]:
    """Данные карточек и шторки; телефон только в маске, секретов нет."""
    result = []
    for acc in accounts:
        name = account_repo.display_name(acc)
        folders = by_folder.get(int(acc["id"]), [])
        state = states[int(acc["id"])]
        result.append({
            "id": int(acc["id"]), "name": name, "initial": name.lstrip("@+•")[:1].upper() or "?",
            "emoji": acc["custom_emoji"] or "", "tag": acc["custom_tag"] or "",
            "color": account_repo.safe_color(acc["custom_color"]) or "",
            "level": CARD_LEVEL.get(state.status, state.status), "status": state.status,
            "quarantine": state.quarantine, "state": state.label, "reason": state.reason,
            "last_check": state.last_check_at, "phone": account_repo.display_phone(acc["phone"]),
            "username": acc["username"] or "", "tg_id": acc["tg_user_id"] or "",
            "synced_at": acc["synced_at"] or "", "folder": folders[0]["name"] if folders else "",
            "avatar": f"/accounts/{acc['id']}/avatar?v={acc['updated_at']}" if acc["avatar_path"] else "",
            "custom": {k: acc[f"custom_{k}"] or "" for k in ("name", "emoji", "tag", "color", "note")},
        })
    return result


def _list_view(
    request: Request,
    deps: AppDeps,
    *,
    folder: str | None,
    query: str,
    state: str = "",
    sort: str = "status",
    status: int = 200,
    error: str | None = None,
    notice: str | None = None,
) -> HTMLResponse:
    """Список аккаунтов: папка, поиск, статус и выбранный порядок."""
    conn = deps.db.conn
    accounts = account_repo.list_accounts(conn)
    selected: int | str | None = None
    folder_path = None
    if folder == "none":
        selected = "none"
        accounts = assignment_repo.accounts_without_folder(conn)
        folder_path = "Без папки"
    elif folder:
        try:
            selected = int(folder)
        except ValueError as exc:
            raise HTTPException(status_code=404, detail="папка не найдена") from exc
        folder_path = _folder_path(deps, selected)
        accounts = assignment_repo.accounts_in_folder(conn, selected)
    in_scope = len(accounts)
    query = (query or "").strip()[:80]
    accounts = account_repo.filter_accounts(accounts, query)
    states = status_repo.states_for(conn, accounts, stale_minutes=stale_minutes(deps))
    state = state if state in STATUS_FILTERS else ""
    if state:
        accounts = [a for a in accounts if states[int(a["id"])].status == state]
    sort = sort if sort in SORTS else "status"
    accounts = _sort_accounts(accounts, states, sort)
    filter_qs = _filter_qs(query, state, sort)
    return deps.renderer.render(
        request, "accounts.html", page="accounts", status=status,
        accounts=accounts, in_scope=in_scope, q=query, state_filter=state,
        sort=sort, filter_qs=filter_qs,
        error=error, notice=notice,
        folders=folders_context(deps.db)["flat"],
        counts=assignment_repo.counts_with_subfolders(conn),
        total=len(account_repo.list_accounts(conn)),
        unfiled=len(assignment_repo.accounts_without_folder(conn)),
        selected=selected,
        folder_path=folder_path,
        a_folders=assignment_repo.folders_by_account(conn),
        view_mode=_view_mode(deps),
        cards=_cards(accounts, assignment_repo.folders_by_account(conn), states),
        states=states,
    )


def _sort_accounts(accounts: list, states: dict, sort: str) -> list:
    """Порядок списка: по статусу, имени, последней проверке или добавлению."""
    if sort == "name":
        return sorted(
            accounts,
            key=lambda a: (account_repo.display_name(a).casefold(), int(a["id"])),
        )
    if sort == "checked":
        return sorted(
            accounts,
            key=lambda a: (states[int(a["id"])].last_check_at, int(a["id"])),
            reverse=True,
        )
    if sort == "created":
        return sorted(
            accounts,
            key=lambda a: (a["created_at"] or "", int(a["id"])),
            reverse=True,
        )
    return status_repo.sort_accounts(accounts, states)


def _filter_qs(query: str, state: str, sort: str) -> str:
    """Query-строка без `?`: её подставляют ссылки папок и формы."""
    from urllib.parse import urlencode

    filters = {}
    if query:
        filters["q"] = query
    if state:
        filters["status"] = state
    if sort != "status":
        filters["sort"] = sort
    return urlencode(filters)


def _view_mode(deps: AppDeps) -> str:
    """Сохранённый вид списка; по умолчанию таблица."""
    value = get_setting(deps.db.conn, VIEW_KEY)
    return value if value in VIEWS else "table"


@router.post("/view", response_class=HTMLResponse)
async def set_view(request: Request, deps: AppDeps = Depends(get_deps)) -> Response:
    """Запомнить вид списка «Таблица / Карточки» и вернуться к списку."""
    from urllib.parse import urlencode

    form = await read_form(request)
    mode = form.get("view", "")
    if mode in VIEWS:
        set_setting(deps.db.conn, VIEW_KEY, mode)
    keep = {k: form[k] for k in ("folder", "q", "status", "sort") if form.get(k)}
    return RedirectResponse("/accounts" + (f"?{urlencode(keep)}" if keep else ""), status_code=303)


@router.get("", response_class=HTMLResponse)
async def accounts_page(
    request: Request,
    folder: str | None = None,
    q: str = "",
    status: str = "",
    sort: str = "status",
    moved: int | None = None,
    deps: AppDeps = Depends(get_deps),
) -> HTMLResponse:
    """Список живых аккаунтов: папка, поиск, статус, порядок и итог переноса."""
    notice = f"Перенесено аккаунтов: {moved}" if moved else None
    return _list_view(
        request, deps, folder=folder, query=q, state=status, sort=sort,
        notice=notice,
    )


@router.post("/bulk", response_class=HTMLResponse)
async def bulk_folder(request: Request, deps: AppDeps = Depends(get_deps)) -> Response:
    """Переместить выбранные аккаунты в папку или убрать их из папок."""
    form, raw_ids = await read_form_lists(request, "account_ids")
    folder, query = form.get("folder") or None, form.get("q", "")
    state, sort = form.get("status", ""), form.get("sort", "status")
    target_raw = form.get("folder_id", "")
    try:
        if not raw_ids:
            raise ConflictError("выберите аккаунты галочками")
        if not target_raw:
            raise FolderError("выберите папку")
        target = None if target_raw == "none" else _folder_id(target_raw)
        changed = assignment_repo.assign_many(deps.db, [int(i) for i in raw_ids], target)
    except (HolderError, ValueError) as exc:
        return _list_view(
            request, deps, folder=folder, query=query, state=state, sort=sort,
            status=400, error=describe_error(exc),
        )
    params = f"?moved={changed}" if changed else "?"
    if folder:
        params += f"&folder={folder}"
    if query:
        from urllib.parse import quote
        params += f"&q={quote(query)}"
    if state:
        from urllib.parse import quote
        params += f"&status={quote(state)}"
    if sort and sort != "status":
        from urllib.parse import quote
        params += f"&sort={quote(sort)}"
    return RedirectResponse("/accounts" + params.replace("?&", "?"), status_code=303)


@router.get("/new", response_class=HTMLResponse)
async def add_page(request: Request, deps: AppDeps = Depends(get_deps)) -> HTMLResponse:
    """Форма с номером телефона."""
    return deps.renderer.render(request, "add.html", page="accounts")


@router.post("/new", response_class=HTMLResponse)
async def add_submit(request: Request, deps: AppDeps = Depends(get_deps)) -> Response:
    """Начать авторизацию: запросить код у Telegram."""
    form = await read_form(request)
    try:
        result = await deps.auth.start(form.get("phone", ""))
    except HolderError as exc:
        return deps.renderer.render(
            request, "add.html", page="accounts", status=400,
            error=describe_error(exc),
        )
    return _back(result["account_id"])


@router.get("/{account_id}", response_class=HTMLResponse)
async def account_page(
    request: Request, account_id: int, deps: AppDeps = Depends(get_deps)
) -> HTMLResponse:
    """Карточка аккаунта с нужной формой шага."""
    return _view(request, deps, account_or_404(deps.db, account_id))


@router.get("/{account_id}/edit", response_class=HTMLResponse)
async def account_edit_page(
    request: Request, account_id: int, deps: AppDeps = Depends(get_deps)
) -> HTMLResponse:
    """Редактирование аккаунта: вид, прокси, дата, папки, экспорт, удаление."""
    return _edit_view(request, deps, account_or_404(deps.db, account_id))


@router.get("/{account_id}/data", response_class=HTMLResponse)
async def account_data_page(
    request: Request, account_id: int, deps: AppDeps = Depends(get_deps)
) -> HTMLResponse:
    """Полные данные аккаунта, включая ключи сессии; только для администратора."""
    if not is_admin(request):
        raise HTTPException(status_code=403, detail="полные данные доступны только администратору")
    return _data_view(request, deps, account_or_404(deps.db, account_id))


@router.get("/{account_id}/avatar")
async def account_avatar(
    account_id: int, deps: AppDeps = Depends(get_deps)
) -> Response:
    """Отдать скачанный аватар аккаунта из локального каталога."""
    account = account_or_404(deps.db, account_id)
    raw = account["avatar_path"]
    if not raw:
        raise HTTPException(status_code=404, detail="аватар не найден")
    if account_repo.is_fallback_avatar(raw):
        return FileResponse(
            FALLBACK_AVATAR_FILE, media_type="image/png",
            headers={"Cache-Control": "private, max-age=300"},
        )
    path = Path(raw)
    if not path.is_file():
        # Путь в базе мог остаться с другого диска или с телефона: файл
        # ищем в текущем каталоге аватаров под тем же id.
        local = (
            deps.avatar_store.path_for(account_id)
            if deps.avatar_store is not None
            else deps.db.path.parent / "avatars" / f"{account_id}.jpg"
        )
        if not local.is_file():
            raise HTTPException(status_code=404, detail="аватар не найден")
        path = local
    return FileResponse(
        path, media_type="image/jpeg",
        headers={"Cache-Control": "private, max-age=300"},
    )


@router.post("/{account_id}/avatar", response_class=HTMLResponse)
async def refresh_avatar(
    request: Request, account_id: int, deps: AppDeps = Depends(get_deps)
) -> Response:
    """Скачать фото профиля заново по кнопке."""
    await read_form(request)
    account = account_or_404(deps.db, account_id)
    if deps.avatars is None or not deps.settings.api_configured:
        return _view(request, deps, account, status=409,
                     error="Обновление фото недоступно: нет Telegram API")

    try:
        outcome = await deps.avatars.refresh(account_id)
    except HolderError as exc:
        fresh = account_repo.get_account(deps.db.conn, account_id) or account
        return _view(request, deps, fresh, status=409, error=describe_error(exc))

    fresh = account_repo.get_account(deps.db.conn, account_id) or account
    if outcome.failed:
        return _view(
            request, deps, fresh,
            error=_job_error(deps, account_id, "avatar_update"),
        )
    if not outcome.found:
        return _view(
            request, deps, fresh,
            warning="У аккаунта нет фото профиля",
        )
    return _view(request, deps, fresh, notice="Фото профиля обновлено")


@router.post("/{account_id}/session")
async def export_session(
    request: Request, account_id: int, deps: AppDeps = Depends(get_deps)
) -> Response:
    """Скачать сохранённую сессию файлом `.session` (SQLite Telethon)."""
    await read_form(request)
    account = account_or_404(deps.db, account_id)
    try:
        raw = account_repo.load_session(deps.db.conn, account_id, deps.vault)
    except HolderError as exc:
        return _view(request, deps, account, status=409, error=describe_error(exc))

    handle, tmp = tempfile.mkstemp(prefix=f"holder_{account_id}_", suffix=".session")
    os.close(handle)
    try:
        sqlite_session_from_string(raw, tmp)
    except HolderError as exc:
        os.unlink(tmp)
        return _view(request, deps, account, status=409, error=describe_error(exc))
    except OSError:
        os.unlink(tmp)
        return _view(request, deps, account, status=500,
                     error="Не удалось подготовить файл сессии")

    stem = re.sub(
        r"[^0-9A-Za-z_.-]+", "_",
        (account["username"] or account["phone"] or str(account_id)).lstrip("+"),
    ) or f"account_{account_id}"
    log_event(deps.db.conn, "info", "session_exported", account_id=account_id)
    return FileResponse(
        tmp,
        media_type="application/octet-stream",
        filename=f"{stem}.session",
        headers={"Cache-Control": "no-store"},
        background=BackgroundTask(os.unlink, tmp),
    )


@router.post("/{account_id}/proxy/mode", response_class=HTMLResponse)
async def set_proxy_mode(
    request: Request, account_id: int, deps: AppDeps = Depends(get_deps)
) -> Response:
    """Выбрать сеть аккаунта: панель или его собственный список прокси."""
    form = await read_form(request)
    account = account_or_404(deps.db, account_id)
    try:
        proxy_repo.set_mode(deps.db, account_id, form.get("mode", ""))
    except HolderError as exc:
        return _edit_view(request, deps, account, status=400, error=describe_error(exc))
    log_event(
        deps.db.conn, "info", "account_proxy_mode",
        account_id=account_id, mode=form.get("mode", ""),
    )
    fresh = account_repo.get_account(deps.db.conn, account_id) or account
    return _edit_view(request, deps, fresh, notice="Режим сети аккаунта сохранён")


@router.post("/{account_id}/proxy/add", response_class=HTMLResponse)
async def add_proxy(
    request: Request, account_id: int, deps: AppDeps = Depends(get_deps)
) -> Response:
    """Добавить прокси в личный список аккаунта."""
    form = await read_form(request)
    account = account_or_404(deps.db, account_id)
    try:
        spec = proxy_repo.parse_spec(
            form.get("protocol", ""), form.get("host", ""), form.get("port", ""),
            form.get("username", ""), form.get("password", ""), form.get("secret", ""),
        )
        proxy_repo.add_proxy(deps.db, deps.vault, account_id, spec)
    except HolderError as exc:
        return _edit_view(request, deps, account, status=400, error=describe_error(exc))
    log_event(
        deps.db.conn, "info", "account_proxy_added",
        account_id=account_id, protocol=spec.protocol,
        host=spec.host, port=spec.port,
    )
    fresh = account_repo.get_account(deps.db.conn, account_id) or account
    return _edit_view(request, deps, fresh, notice=f"Прокси добавлен: {spec.label}")


@router.post("/{account_id}/proxy/{proxy_id}/delete", response_class=HTMLResponse)
async def delete_proxy(
    request: Request, account_id: int, proxy_id: int,
    deps: AppDeps = Depends(get_deps),
) -> Response:
    """Удалить прокси из списка аккаунта."""
    await read_form(request)
    account = account_or_404(deps.db, account_id)
    try:
        proxy_repo.delete_proxy(deps.db, account_id, proxy_id)
    except HolderError as exc:
        return _edit_view(request, deps, account, status=400, error=describe_error(exc))
    log_event(deps.db.conn, "info", "account_proxy_deleted",
              account_id=account_id, proxy_id=proxy_id)
    fresh = account_repo.get_account(deps.db.conn, account_id) or account
    return _edit_view(request, deps, fresh, notice="Прокси удалён")


@router.post("/{account_id}/proxy/{proxy_id}/primary", response_class=HTMLResponse)
async def primary_proxy(
    request: Request, account_id: int, proxy_id: int,
    deps: AppDeps = Depends(get_deps),
) -> Response:
    """Сделать прокси основным: он пробуется первым."""
    await read_form(request)
    account = account_or_404(deps.db, account_id)
    try:
        proxy_repo.set_primary(deps.db, account_id, proxy_id)
    except HolderError as exc:
        return _edit_view(request, deps, account, status=400, error=describe_error(exc))
    fresh = account_repo.get_account(deps.db.conn, account_id) or account
    return _edit_view(request, deps, fresh, notice="Основной прокси выбран")


@router.post("/{account_id}/proxy/check-all", response_class=HTMLResponse)
async def check_all_proxies(
    request: Request, account_id: int, deps: AppDeps = Depends(get_deps)
) -> Response:
    """Проверить все прокси аккаунта и показать сводку."""
    await read_form(request)
    account = account_or_404(deps.db, account_id)
    try:
        results = await proxy_repo.check_account_proxies(
            deps.db, deps.vault, deps.settings, account_id
        )
    except HolderError as exc:
        fresh = account_repo.get_account(deps.db.conn, account_id) or account
        return _edit_view(request, deps, fresh, status=409, error=describe_error(exc))
    failed = [item for item in results if not item["ok"]]
    log_event(deps.db.conn, "info", "account_proxies_checked",
              account_id=account_id, checked=len(results), failed=len(failed))
    fresh = account_repo.get_account(deps.db.conn, account_id) or account
    if failed:
        return _edit_view(
            request, deps, fresh, status=409,
            error=f"Проверено {len(results)}, не отвечают: {len(failed)}. "
                  "Подробности — в списке прокси.",
        )
    return _edit_view(
        request, deps, fresh,
        notice=f"Все прокси отвечают: {len(results)}",
    )


@router.post("/{account_id}/proxy/{proxy_id}/check", response_class=HTMLResponse)
async def check_proxy(
    request: Request, account_id: int, proxy_id: int,
    deps: AppDeps = Depends(get_deps),
) -> Response:
    """Проверить прокси реальным подключением к Telegram."""
    await read_form(request)
    account = account_or_404(deps.db, account_id)
    try:
        label = await proxy_repo.check_proxy(
            deps.db, deps.vault, deps.settings, account_id, proxy_id
        )
    except HolderError as exc:
        fresh = account_repo.get_account(deps.db.conn, account_id) or account
        return _edit_view(request, deps, fresh, status=409, error=describe_error(exc))
    log_event(deps.db.conn, "info", "account_proxy_checked",
              account_id=account_id, proxy_id=proxy_id, ok=True)
    fresh = account_repo.get_account(deps.db.conn, account_id) or account
    return _edit_view(request, deps, fresh, notice=f"Прокси отвечает: {label}")


@router.post("/{account_id}/customize", response_class=HTMLResponse)
async def customize(
    request: Request, account_id: int, deps: AppDeps = Depends(get_deps)
) -> Response:
    """Сохранить отображаемое имя, эмодзи, метку, цвет и заметку."""
    form = await read_form(request)
    account = account_or_404(deps.db, account_id)
    try:
        account_repo.set_customization(
            deps.db.conn, account_id,
            name=form.get("custom_name"),
            emoji=form.get("custom_emoji"),
            tag=form.get("custom_tag"),
            color=form.get("custom_color"),
            note=form.get("custom_note"),
        )
    except HolderError as exc:
        return _edit_view(request, deps, account, status=400, error=describe_error(exc))
    fresh = account_repo.get_account(deps.db.conn, account_id) or account
    return _edit_view(request, deps, fresh, notice="Отображение сохранено")


@router.post("/{account_id}/regdate", response_class=HTMLResponse)
async def set_reg_date(
    request: Request, account_id: int, deps: AppDeps = Depends(get_deps)
) -> Response:
    """Ввести дату регистрации руками; пустое поле сбрасывает значение.

    Введённая дата тоже показывается с «~»: источник недостоверен. Сброс
    возвращает аккаунт в очередь на автоопределение при следующей синхронизации.
    """
    form = await read_form(request)
    account = account_or_404(deps.db, account_id)
    try:
        stored = regdate_repo.set_manual(deps.db, account_id, form.get("reg_date", ""))
    except HolderError as exc:
        return _edit_view(request, deps, account, status=400, error=describe_error(exc))
    fresh = account_repo.get_account(deps.db.conn, account_id) or account
    notice = "Дата регистрации сохранена" if stored else "Дата сброшена: определится при синхронизации"
    return _edit_view(request, deps, fresh, notice=notice)


@router.post("/{account_id}/code", response_class=HTMLResponse)
async def submit_code(
    request: Request, account_id: int, deps: AppDeps = Depends(get_deps)
) -> Response:
    """Принять код из Telegram."""
    form = await read_form(request)
    account = account_or_404(deps.db, account_id)
    try:
        await deps.auth.submit_code(account_id, form.get("code", ""))
    except HolderError as exc:
        return _view(request, deps, account, status=400, error=describe_error(exc))
    await _refresh_avatar(deps, account_id)
    return _back(account_id)


@router.post("/{account_id}/password", response_class=HTMLResponse)
async def submit_password(
    request: Request, account_id: int, deps: AppDeps = Depends(get_deps)
) -> Response:
    """Принять пароль 2FA."""
    form = await read_form(request)
    account = account_or_404(deps.db, account_id)
    try:
        await deps.auth.submit_password(account_id, form.get("password", ""))
    except HolderError as exc:
        return _view(request, deps, account, status=400, error=describe_error(exc))
    await _refresh_avatar(deps, account_id)
    return _back(account_id)


@router.post("/{account_id}/cancel")
async def cancel_auth(
    request: Request, account_id: int, deps: AppDeps = Depends(get_deps)
) -> RedirectResponse:
    """Отменить начатую авторизацию."""
    await read_form(request)
    account_or_404(deps.db, account_id)
    await deps.auth.cancel(account_id)
    return _back(account_id)


@router.post("/{account_id}/restart", response_class=HTMLResponse)
async def restart_auth(
    request: Request, account_id: int, deps: AppDeps = Depends(get_deps)
) -> Response:
    """Начать авторизацию заново, запросив новый код."""
    await read_form(request)
    account = account_or_404(deps.db, account_id)
    if account["auth_state"] == account_repo.READY:
        return _view(request, deps, account, status=409,
                     error="Аккаунт уже авторизован")

    try:
        await deps.auth.start(account["phone"])
    except HolderError as exc:
        fresh = account_repo.get_account(deps.db.conn, account_id) or account
        return _view(request, deps, fresh, status=400, error=describe_error(exc))
    return _back(account_id)


@router.post("/{account_id}/sync", response_class=HTMLResponse)
async def sync_account(
    request: Request, account_id: int, deps: AppDeps = Depends(get_deps)
) -> Response:
    """Синхронизировать один аккаунт прямо сейчас."""
    await read_form(request)
    account = account_or_404(deps.db, account_id)
    if deps.sync is None or not deps.settings.api_configured:
        return _view(request, deps, account, status=409,
                     error="Синхронизация недоступна: нет Telegram API")

    try:
        outcome = await deps.sync.run_account(account_id)
    except HolderError as exc:
        fresh = account_repo.get_account(deps.db.conn, account_id) or account
        return _view(request, deps, fresh, status=409, error=describe_error(exc))

    fresh = account_repo.get_account(deps.db.conn, account_id) or account
    if outcome.failed:
        return _view(request, deps, fresh, error=_job_error(deps, account_id, "sync"))
    return _view(request, deps, fresh, notice="Профиль обновлён")


@router.post("/{account_id}/spam", response_class=HTMLResponse)
async def check_spam(
    request: Request, account_id: int, deps: AppDeps = Depends(get_deps)
) -> Response:
    """Проверить ограничения аккаунта у @SpamBot."""
    await read_form(request)
    account = account_or_404(deps.db, account_id)
    if deps.sync is None or not deps.settings.api_configured:
        return _view(request, deps, account, status=409,
                     error="Проверка недоступна: нет Telegram API")

    try:
        outcome = await deps.sync.run_spam_check(account_id)
    except HolderError as exc:
        fresh = account_repo.get_account(deps.db.conn, account_id) or account
        return _view(request, deps, fresh, status=409, error=describe_error(exc))

    fresh = account_repo.get_account(deps.db.conn, account_id) or account
    if outcome.failed:
        return _view(
            request, deps, fresh,
            error=_job_error(deps, account_id, "spambot_check"),
        )
    return _view(request, deps, fresh, notice="Ответ @SpamBot сохранён")


@router.post("/{account_id}/codes", response_class=HTMLResponse)
async def fetch_code(
    request: Request, account_id: int, deps: AppDeps = Depends(get_deps)
) -> Response:
    """Прочитать последние сообщения Telegram и показать код входа."""
    await read_form(request)
    account = account_or_404(deps.db, account_id)
    if deps.codes is None or not deps.settings.api_configured:
        return _view(request, deps, account, status=409,
                     error="Получение кода недоступно: нет Telegram API")

    try:
        outcome = await deps.codes.fetch(account_id)
    except HolderError as exc:
        fresh = account_repo.get_account(deps.db.conn, account_id) or account
        return _view(request, deps, fresh, status=409, error=describe_error(exc))

    fresh = account_repo.get_account(deps.db.conn, account_id) or account
    if outcome.failed:
        return _view(
            request, deps, fresh,
            error=_job_error(deps, account_id, "codes_fetch"),
        )
    if outcome.found:
        return _view(
            request, deps, fresh,
            notice=f"Код: {outcome.code} · сообщение от {outcome.sent_at}",
        )
    return _view(
        request, deps, fresh,
        warning="Код не найден в последних 5 сообщениях",
    )


def _job_error(deps: AppDeps, account_id: int, kind: str) -> str:
    """Понятная причина сбоя из последней задачи нужного типа."""
    row = job_repo.last_for_account(deps.db.conn, account_id, kind)
    if row is None or not row["error"]:
        return "Не получилось: подробности в журнале"
    return f"Не получилось: {row['error']}"


def _folder_path(deps: AppDeps, folder_id: int) -> str:
    """Полный путь папки для фильтра.

    Raises:
        HTTPException: 404, если папки нет.
    """
    if folder_repo.get_folder(deps.db.conn, folder_id) is None:
        raise HTTPException(status_code=404, detail="папка не найдена")
    return folder_repo.path_of(deps.db.conn, folder_id)


def _folder_id(raw: str | None) -> int:
    """Разобрать id папки из формы.

    Raises:
        FolderError: Значение пустое или не число.
    """
    try:
        return int(raw or "")
    except ValueError as exc:
        raise FolderError("выберите папку") from exc


@router.post("/{account_id}/folders", response_class=HTMLResponse)
async def folder_assign(
    request: Request, account_id: int, deps: AppDeps = Depends(get_deps)
) -> Response:
    """Переместить аккаунт в папку, заменив прежнюю."""
    form = await read_form(request)
    account = account_or_404(deps.db, account_id)
    try:
        changed = assignment_repo.assign(deps.db, account_id, _folder_id(form.get("folder_id")))
    except HolderError as exc:
        return _edit_view(request, deps, account, status=400, error=describe_error(exc))
    fresh = account_repo.get_account(deps.db.conn, account_id) or account
    notice = "Папка изменена" if changed else "Аккаунт уже в этой папке"
    return _edit_view(request, deps, fresh, notice=notice)


@router.post("/{account_id}/folders/{folder_id}/delete", response_class=HTMLResponse)
async def folder_unassign(
    request: Request,
    account_id: int,
    folder_id: int,
    deps: AppDeps = Depends(get_deps),
) -> Response:
    """Убрать аккаунт из папки."""
    await read_form(request)
    account = account_or_404(deps.db, account_id)
    removed = assignment_repo.unassign(deps.db, account_id, folder_id)
    fresh = account_repo.get_account(deps.db.conn, account_id) or account
    notice = "Аккаунт убран из папки" if removed else "Этой папки у аккаунта нет"
    return _edit_view(request, deps, fresh, notice=notice)


@router.post("/{account_id}/delete")
async def delete_account(
    request: Request, account_id: int, deps: AppDeps = Depends(get_deps)
) -> Response:
    """Удалить аккаунт после подтверждения номером или username.

    Аккаунт стирается из базы полностью; в журнале остаётся только факт
    удаления с id, без ссылки на несуществующую строку.
    """
    form = await read_form(request)
    account = account_or_404(deps.db, account_id)
    confirm = form.get("confirm", "")

    try:
        account_repo.verify_deletion(account, confirm)
    except ConflictError as exc:
        return _edit_view(request, deps, account, status=400, error=describe_error(exc))

    await deps.auth.discard(account_id)
    account_repo.soft_delete(deps.db, account_id, confirm)
    if deps.avatar_store is not None:
        deps.avatar_store.remove(account_id)
    log_event(deps.db.conn, "info", "account_deleted", removed_id=account_id)
    return RedirectResponse("/accounts", status_code=303)


# сессии Telegram


def _sessions_or_error(deps: AppDeps) -> SessionsService | JSONResponse:
    """Сервис сессий или JSON-ошибка, если он недоступен."""
    if deps.sessions is None or not deps.settings.api_configured:
        return JSONResponse({"ok": False, "error": "Сессии недоступны: Telegram API не настроен"}, status_code=409)
    return deps.sessions


@router.get("/{account_id}/sessions")
async def sessions_list(account_id: int, deps: AppDeps = Depends(get_deps)) -> JSONResponse:
    """Список активных сессий аккаунта у Telegram."""
    account_or_404(deps.db, account_id)
    sessions = _sessions_or_error(deps)
    if isinstance(sessions, JSONResponse):
        return sessions
    try:
        items = await sessions.list(account_id)
    except HolderError as exc:
        return JSONResponse({"ok": False, "error": describe_error(exc)}, status_code=409)
    return JSONResponse({"ok": True, "sessions": items})


@router.post("/{account_id}/sessions/revoke")
async def sessions_revoke(
    request: Request, account_id: int, deps: AppDeps = Depends(get_deps)
) -> JSONResponse:
    """Завершить одну чужую сессию по хэшу."""
    form = await read_form(request)
    account_or_404(deps.db, account_id)
    sessions = _sessions_or_error(deps)
    if isinstance(sessions, JSONResponse):
        return sessions
    try:
        await sessions.revoke(account_id, form.get("hash", ""))
    except HolderError as exc:
        return JSONResponse({"ok": False, "error": describe_error(exc)}, status_code=409)
    return JSONResponse({"ok": True})
