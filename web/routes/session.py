"""Вход в панель и выход из неё."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from starlette.responses import Response

from core.events import log_event
from core.runtime_settings import session_ttl_seconds, sessions_cut
from web import security
from web.deps import (
    AppDeps, active_panel_token, client_ip as ip_of, cookie_flags, get_deps, read_form,
)

router = APIRouter()


@router.get("/login", response_class=HTMLResponse)
async def login_page(request: Request, deps: AppDeps = Depends(get_deps)) -> Response:
    """Показать форму входа или увести на обзор, если сессия жива."""
    if not deps.settings.auth_enabled or security.verify_session(
        request.cookies.get(security.COOKIE_SESSION), active_panel_token(deps),
        ttl=session_ttl_seconds(deps.db.conn),
        not_before=sessions_cut(deps.db.conn),
    ):
        return RedirectResponse("/", status_code=303)
    return deps.renderer.render(request, "login.html")


@router.post("/login", response_class=HTMLResponse)
async def login_submit(request: Request, deps: AppDeps = Depends(get_deps)) -> Response:
    """Проверить токен и выдать подписанную cookie."""
    limiter = request.app.state.limiter
    client_ip = ip_of(request)

    if limiter.blocked(client_ip):
        return deps.renderer.render(
            request, "login.html", status=429,
            error="Слишком много попыток. Подождите несколько минут.",
        )

    form = await read_form(request)
    if not security.token_ok(active_panel_token(deps), form.get("token", "")):
        limiter.fail(client_ip)
        log_event(deps.db.conn, "warn", "panel_login_failed", ip=client_ip)
        return deps.renderer.render(
            request, "login.html", status=401, error="Неверный токен"
        )

    limiter.reset(client_ip)
    log_event(deps.db.conn, "info", "panel_login", ip=client_ip)
    return _authorized(request, deps)


@router.post("/logout")
async def logout(request: Request) -> RedirectResponse:
    """Стереть обе cookie и вернуть на форму входа."""
    await read_form(request)
    response = RedirectResponse("/login", status_code=303)
    secure = bool(cookie_flags(request)["secure"])
    for name in (security.COOKIE_SESSION, security.COOKIE_CSRF):
        response.delete_cookie(name, httponly=True, samesite="strict", secure=secure)
    return response


def _authorized(request: Request, deps: AppDeps) -> RedirectResponse:
    response = RedirectResponse("/", status_code=303)
    flags = cookie_flags(request)
    ttl = session_ttl_seconds(deps.db.conn)
    response.set_cookie(
        security.COOKIE_SESSION, security.issue_session(active_panel_token(deps), ttl=ttl),
        max_age=ttl, **flags,
    )
    response.set_cookie(
        security.COOKIE_CSRF, security.new_csrf(),
        max_age=ttl, **flags,
    )
    return response
