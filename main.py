#!/usr/bin/env python3
"""Точка входа «Держателя».

Читает настройки, поднимает ядро и отдаёт приложение uvicorn. Вся логика
сборки — в `core.bootstrap`, маршруты — в `web.routes`.
"""

from __future__ import annotations

import asyncio
import getpass
import sys
from pathlib import Path

import os

# Каталог с .env и данными: рядом с кодом или, для монолита, там, где его запустили.
def _app_base() -> Path:
    """Каталог с .env и данными: HOLDER_BASE_DIR, рядом с бинарником Nuitka или рядом с кодом."""
    if os.environ.get("HOLDER_BASE_DIR"):
        return Path(os.environ["HOLDER_BASE_DIR"])
    if "__compiled__" in globals():  # собрано Nuitka: __file__ указывает во временный каталог
        return Path(sys.argv[0]).resolve().parent
    return Path(__file__).resolve().parent


BASE_DIR = _app_base()


def _ask_password() -> str:
    """Спросить пароль хранилища, если его нет в `.env`. Без терминала не блокируем запуск."""
    if os.environ.get("HOLDER_NO_PROMPT") == "1":
        return ""
    try:
        if not sys.stdin or not sys.stdin.isatty():
            return ""
    except (AttributeError, OSError, ValueError):
        return ""
    return getpass.getpass("Пароль хранилища: ")


def _write_boot_error(text: str) -> None:
    """Сохранить причину отказа рядом с данными: приложение покажет её на сплэше."""
    root = os.environ.get("HOLDER_ROOT")
    if not root:
        return
    try:
        folder = Path(root) / ".runtime" / "logs"
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "boot-error.txt").write_text(text[:2000], encoding="utf-8")
    except OSError:
        pass


def _fail(message: object, code: int) -> int:
    """Напечатать причину отказа и вернуть код выхода."""
    print(f"Отказ: {message}", file=sys.stderr)
    _write_boot_error(f"Отказ: {message}")
    return code


def _check_port_available(host: str, port: int) -> None:
    """Проверить возможность bind до открытия БД, включая IPv4 и IPv6."""
    import socket

    errors: list[OSError] = []
    for family, socktype, proto, _canonname, sockaddr in socket.getaddrinfo(
        host, port, type=socket.SOCK_STREAM
    ):
        probe = socket.socket(family, socktype, proto)
        # Разрешаем bind поверх TIME_WAIT от прошлого экземпляра, иначе
        # перезапуск в течение ~60 с ложно падает с «Address already in use».
        probe.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            probe.bind(sockaddr)
            return
        except OSError as exc:
            errors.append(exc)
        finally:
            probe.close()
    if errors:
        raise errors[-1]
    raise OSError(f"Не удалось определить адрес для bind: {host}:{port}")


def _interactive_console() -> bool:
    """Печатать ли секреты в консоль: только живой терминал, не logcat/журнал."""
    try:
        return bool(sys.stdout and sys.stdout.isatty())
    except (OSError, ValueError):
        return False


def _announce(settings, net_label: str | None = None, active_token: str | None = None) -> None:
    """Рассказать, куда открывать панель и что делать с токеном."""
    label = net_label or settings.net.label()
    print(f"Holder Sfera: {settings.base_url}  (сеть: {label})")
    print(f"База: {settings.db_path}")
    if settings.public_mode:
        print("Внешний доступ включён (ACCESS_MODE=external): туннели и сеть разрешены, вход по токену обязателен.")
        if settings.allowed_hosts:
            print("Разрешённые имена: " + ", ".join(settings.allowed_hosts))
    else:
        print("Внешний доступ выключен (ACCESS_MODE=local): принимаются только запросы с этого устройства.")
    if not settings.auth_enabled:
        print("Вход по токену выключен (AUTH_ENABLED=false): панель открыта для всех на этом устройстве.")
    if settings.sync_enabled:
        print(
            f"Синхронизация: каждые {settings.sync_minutes} мин "
            f"± {settings.sync_jitter} мин."
        )
    else:
        print("Фоновая синхронизация выключена (HOLDER_SYNC_MINUTES=0).")
    if not settings.api_configured:
        print("Telegram API не настроен: TG_API_ID и TG_API_HASH пусты.")
    if settings.auth_enabled:
        token = active_token or settings.token
        source = "из настроек панели" if token != settings.token else "действует до остановки"
        if _interactive_console():
            print(f"Токен входа ({source}): {token}")
        else:
            from web.security import mask_token
            print(
                f"Токен входа ({source}): {mask_token(token)} — полностью только в интерактивной консоли; "
                "закрепите свой через HOLDER_TOKEN_MODE=fixed и HOLDER_TOKEN"
            )
        if settings.token_ignored and token == settings.token:
            print("HOLDER_TOKEN из .env не используется. Чтобы зафиксировать его, задайте HOLDER_TOKEN_MODE=fixed.")


REQUIRED_MODULES = (
    ("fastapi", "fastapi"),
    ("uvicorn", "uvicorn"),
    ("telethon", "telethon"),
    ("cryptography", "cryptography"),
    ("jinja2", "jinja2"),
    ("multipart", "python-multipart"),
    ("structlog", "structlog"),
    ("httpx", "httpx"),
    ("python_socks", "python-socks"),
)


def _check_dependencies() -> str | None:
    """Проверить зависимости до старта: без python-multipart падают все POST-формы."""
    import importlib.util

    missing = [
        package for module, package in REQUIRED_MODULES
        if importlib.util.find_spec(module) is None
    ]
    if missing:
        return (
            "не установлены зависимости: " + ", ".join(missing)
            + ". Установите: pip install -r requirements.txt"
        )
    return None


def _load_env_files(base_dir: Path) -> None:
    """Подхватить `.env`: каталог кода, затем `<HOLDER_ROOT>/Settings/.env` и старый `<HOLDER_ROOT>/.env`."""
    from core.config import load_env

    load_env(base_dir / ".env")
    extra = os.environ.get("HOLDER_ROOT")
    if not extra:
        return
    root_dir = Path(extra).expanduser()
    if root_dir == base_dir:
        return
    load_env(root_dir / "Settings" / ".env")
    load_env(root_dir / ".env")


def main() -> int:
    """Запустить панель и вернуть код выхода процесса."""
    missing = _check_dependencies()
    if missing:
        return _fail(missing, 2)
    from core.bootstrap import build_core, shutdown
    from core.config import ConfigError, ensure_layout, settings_from_env
    from core.errors import VaultError
    from core.process_lock import AlreadyRunningError, ProcessLock

    _load_env_files(BASE_DIR)

    try:
        settings = settings_from_env(BASE_DIR, password_lookup=_ask_password)
    except ConfigError as exc:
        return _fail(exc, 2)
    try:
        ensure_layout(settings)
    except ConfigError as exc:
        return _fail(exc, 2)

    # Блокировка привязана к пути БД, поэтому защищает и от второго запуска
    # из другой копии проекта, если обе копии используют одно хранилище.
    process_lock = ProcessLock(settings.db_path)
    try:
        process_lock.acquire()
    except AlreadyRunningError as exc:
        return _fail(exc, 4)

    try:
        # Проверяем порт до открытия БД: повторный запуск при занятом порте
        # не должен менять sidecar контрольной суммы действующего экземпляра.
        try:
            _check_port_available(settings.host, settings.port)
        except OSError as exc:
            process_lock.release()
            return _fail(
                f"Порт {settings.host}:{settings.port} недоступен. "
                "Остановите процесс, который его занимает, или измените HOLDER_PORT. "
                f"Подробности: {exc}", 5,
            )

        core = build_core(settings)
    except VaultError as exc:
        process_lock.release()
        return _fail(exc, 3)
    except Exception:
        process_lock.release()
        raise

    clean_shutdown = False
    try:
        from web.app import create_app

        app = create_app(
            settings, core.db, core.vault, core.auth,
            sync=core.sync, send=core.send, codes=core.codes,
            avatars=core.avatars, avatar_store=core.avatar_store,
            network=core.network, sessions=core.sessions,
            integrity=core.integrity, importer=core.importer, tdata=core.tdata,
            previews=core.previews, device_apply=core.device_apply, exports=core.exports, alerts=core.alerts, proxy_health=core.proxy_health,
            problems=core.problems, housekeeping=core.housekeeping,
        )
        from core.runtime_settings import panel_token

        _announce(
            settings, core.network.config.label(),
            panel_token(core.db.conn, core.vault, settings.token),
        )

        import uvicorn

        uvicorn.run(
            app, host=settings.host, port=settings.port,
            log_level="warning" if settings.local_only else "info",
            access_log=not settings.local_only,
            proxy_headers=False,  # X-Forwarded-* разбирает сама панель, только от локальных процессов
            timeout_graceful_shutdown=5,
            timeout_keep_alive=5,
        )
        clean_shutdown = True
    finally:
        try:
            asyncio.run(shutdown(core, clean=clean_shutdown))
        finally:
            process_lock.release()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
