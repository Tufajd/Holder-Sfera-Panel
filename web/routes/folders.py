"""Папки: список, создание, переименование, перенос, удаление."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from starlette.responses import Response

from core import assignments as assignment_repo
from core import folders as folder_repo
from core import accounts as account_repo
from core import status as status_repo
from core.errors import FolderError
from web.routes.pages import stale_minutes
from web.deps import AppDeps, folders_context, get_deps, read_form

router = APIRouter(prefix="/folders")


def _view(
    request: Request,
    deps: AppDeps,
    *,
    status: int = 200,
    error: str | None = None,
    notice: str | None = None,
) -> HTMLResponse:
    """Отрисовать страницу папок вместе с деревом."""
    context = folders_context(deps.db)
    accounts = account_repo.list_accounts(deps.db.conn)
    states = status_repo.states_for(deps.db.conn, accounts, stale_minutes=stale_minutes(deps))
    loose = status_repo.sort_accounts(assignment_repo.accounts_without_folder(deps.db.conn), states)
    return deps.renderer.render(
        request, "folders.html", page="folders", status=status,
        error=error, notice=notice,
        counts=assignment_repo.counts_with_subfolders(deps.db.conn),
        blocked=_blocked(context["tree"]),
        total=len(accounts),
        unfiled=len(loose),
        loose=loose,
        members=_members(accounts, assignment_repo.folders_by_account(deps.db.conn), states),
        states=states,
        sync_available=deps.sync is not None and deps.settings.api_configured,
        **context,
    )


def _members(accounts: list, by_account: dict, states: dict) -> dict[int, list]:
    """Аккаунты, лежащие прямо в папке: id папки → список строк аккаунтов."""
    result: dict[int, list] = {}
    for account in status_repo.sort_accounts(accounts, states):
        for folder in by_account.get(int(account["id"]), []):
            result.setdefault(int(folder["id"]), []).append(account)
    return result


def _blocked(nodes: list[dict]) -> dict[int, set[int]]:
    """Для каждой папки: она сама и её потомки (их нельзя выбрать родителем)."""
    result: dict[int, set[int]] = {}

    def walk(node: dict) -> set[int]:
        ids = {node["id"]}
        for child in node["children"]:
            ids |= walk(child)
        result[node["id"]] = ids
        return ids

    for root in nodes:
        walk(root)
    return result


def _parent_id(raw: str | None) -> int | None:
    """Разобрать значение селекта «родитель» в id или None."""
    if not raw:
        return None
    try:
        return int(raw)
    except ValueError as exc:
        raise FolderError("некорректная родительская папка") from exc


@router.get("", response_class=HTMLResponse)
async def folders_page(request: Request, deps: AppDeps = Depends(get_deps)) -> HTMLResponse:
    """Дерево папок и формы управления."""
    return _view(request, deps)


@router.post("", response_class=HTMLResponse)
async def folder_create(request: Request, deps: AppDeps = Depends(get_deps)) -> Response:
    """Создать папку в корне или внутри выбранной."""
    form = await read_form(request)
    try:
        folder_repo.create_folder(
            deps.db,
            form.get("name", ""),
            _parent_id(form.get("parent_id")),
            emoji=form.get("emoji"),
        )
    except FolderError as exc:
        return _view(request, deps, status=400, error=str(exc))
    return RedirectResponse("/folders", status_code=303)


@router.post("/{folder_id}/edit", response_class=HTMLResponse)
async def folder_edit(
    request: Request, folder_id: int, deps: AppDeps = Depends(get_deps)
) -> Response:
    """Сохранить имя, эмодзи и расположение папки одним действием."""
    form = await read_form(request)
    try:
        folder_repo.update_folder(
            deps.db, folder_id, form.get("name", ""), form.get("emoji"),
            _parent_id(form.get("parent_id")),
        )
    except FolderError as exc:
        return _view(request, deps, status=400, error=str(exc))
    return RedirectResponse("/folders", status_code=303)


@router.post("/{folder_id}/emoji", response_class=HTMLResponse)
async def folder_emoji(
    request: Request, folder_id: int, deps: AppDeps = Depends(get_deps)
) -> Response:
    """Поставить или убрать эмодзи папки."""
    form = await read_form(request)
    try:
        folder_repo.set_emoji(deps.db, folder_id, form.get("emoji"))
    except FolderError as exc:
        return _view(request, deps, status=400, error=str(exc))
    return RedirectResponse("/folders", status_code=303)


@router.post("/{folder_id}/rename", response_class=HTMLResponse)
async def folder_rename(
    request: Request, folder_id: int, deps: AppDeps = Depends(get_deps)
) -> Response:
    """Переименовать папку."""
    form = await read_form(request)
    try:
        folder_repo.rename_folder(deps.db, folder_id, form.get("name", ""))
    except FolderError as exc:
        return _view(request, deps, status=400, error=str(exc))
    return RedirectResponse("/folders", status_code=303)


@router.post("/{folder_id}/move", response_class=HTMLResponse)
async def folder_move(
    request: Request, folder_id: int, deps: AppDeps = Depends(get_deps)
) -> Response:
    """Перенести папку, запрещая циклы и превышение глубины."""
    form = await read_form(request)
    try:
        folder_repo.move_folder(deps.db, folder_id, _parent_id(form.get("parent_id")))
    except FolderError as exc:
        return _view(request, deps, status=400, error=str(exc))
    return RedirectResponse("/folders", status_code=303)


@router.post("/{folder_id}/delete", response_class=HTMLResponse)
async def folder_delete(
    request: Request, folder_id: int, deps: AppDeps = Depends(get_deps)
) -> Response:
    """Удалить папку вместе с поддеревом."""
    await read_form(request)
    try:
        folder_repo.delete_folder(deps.db, folder_id)
    except FolderError as exc:
        return _view(request, deps, status=400, error=str(exc))
    return RedirectResponse("/folders", status_code=303)
