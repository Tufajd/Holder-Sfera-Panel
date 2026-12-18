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


CLI_HELP = """Holder Sfera — команды (без аргументов запускается панель):

  python main.py                      запустить панель
  python main.py --version            показать версию
  python main.py lookup <IP|домен>    страна, город и провайдер (ipwho.is / ip-api.com)
        --json                        ответ в JSON
  python main.py backups              список резервных копий базы
  python main.py backups create       создать резервную копию базы сейчас
        --keep N                      сколько копий хранить (по умолчанию из настроек)
  python main.py --help               эта справка
"""


def _cli_fail(message: object) -> int:
    print(f"Ошибка: {message}", file=sys.stderr)
    return 2


def _run_cli(argv: list[str]) -> int:
    """Локальные команды без запуска сервера: версия, справочник IP, резервные копии."""
    command = argv[0].strip().lower()
    if command in {"--help", "-h", "help"}:
        print(CLI_HELP)
        return 0
    if command in {"--version", "-v", "version"}:
        from core.version import APP_VERSION

        print(f"Holder Sfera {APP_VERSION}")
        return 0
    if command == "lookup":
        args = argv[1:]
        as_json = "--json" in args
        hosts = [item for item in args if item != "--json" and item.strip()]
        if not hosts:
            return _cli_fail("укажите IP-адрес или домен: python main.py lookup 8.8.8.8")
        try:
            from core import net_lookup
        except ModuleNotFoundError as exc:
            return _cli_fail(f"не установлены зависимости ({exc.name})")
        import json

        try:
            result = net_lookup.lookup(hosts[0])
        except ValueError as exc:
            return _cli_fail(exc)
        if as_json:
            print(json.dumps(result, ensure_ascii=False, indent=2))
            return 0 if result.get("ok") else 1
        if not result.get("ok"):
            print(f"Не удалось: {result.get('error')}", file=sys.stderr)
            return 1
        place = ", ".join(part for part in (result.get("city"), result.get("region")) if part)
        flag = (result.get("flag") or "").strip()
        country = result.get("country") or "страна не указана"
        print(f"{result.get('host')}: {flag} {country}" + (f" · {place}" if place else ""))
        if result.get("isp"):
            print(f"  Провайдер: {result['isp']}")
        if result.get("org"):
            print(f"  Организация: {result['org']}")
        if result.get("asn"):
            print(f"  ASN: {result['asn']}")
        if result.get("timezone"):
            print(f"  Часовой пояс: {result['timezone']}")
        source = str(result.get("source") or "—")
        if result.get("cached"):
            source += " · из кэша"
        print(f"  Источник: {source}")
        return 0
    if command == "backups":
        try:
            from core import backup as backup_repo
            from core.config import ConfigError, settings_from_env
        except ModuleNotFoundError as exc:
            return _cli_fail(f"не установлены зависимости ({exc.name})")
        _load_env_files(BASE_DIR)
        try:
            settings = settings_from_env(BASE_DIR, password_lookup=_ask_password)
        except ConfigError as exc:
            return _cli_fail(exc)
        rest = argv[1:]
        action = "list"
        if rest and not rest[0].startswith("-"):
            action = rest.pop(0).strip().lower()
        keep = settings.backup_keep
        if "--keep" in rest:
            pos = rest.index("--keep")
            if pos + 1 >= len(rest):
                return _cli_fail("после --keep укажите число от 1 до 60")
            try:
                keep = int(rest[pos + 1])
            except ValueError:
                return _cli_fail("--keep должен быть числом от 1 до 60")
            if not 1 <= keep <= 60:
                return _cli_fail("--keep должен быть от 1 до 60")
        folder = settings.backups_dir
        if action in {"list", "ls"}:
            items = backup_repo.list_backup_info(folder)
            if not items:
                print(f"Резервных копий нет: {folder}")
                return 0
            print(f"Резервные копии ({folder}):")
            for item in items:
                print(
                    f"  {item['name']}  {int(item['size']) / 1024:.1f} КБ  {item['modified_text']}"
                )
            return 0
        if action == "create":
            try:
                path = backup_repo.create_file_backup(settings.db_path, folder, keep=keep)
            except Exception as exc:  # noqa: BLE001 — печатаем причину отказа
                return _cli_fail(exc)
            print(f"Резервная копия создана: {path.name}")
            print(f"  Папка: {folder}")
            print(f"  Размер: {path.stat().st_size / 1024:.1f} КБ · хранить копий: {keep}")
            return 0
        return _cli_fail(f"неизвестное действие: {action} (доступно: list, create)")
    return _cli_fail(f"неизвестная команда: {argv[0]}. Справка: python main.py --help")


def main(argv: list[str] | None = None) -> int:
    """Запустить панель или выполнить CLI-команду и вернуть код выхода."""
    args = list(sys.argv[1:] if argv is None else argv)
    if args:
        return _run_cli(args)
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
