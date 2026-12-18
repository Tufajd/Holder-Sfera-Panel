"""Запуск встроенного ядра Holder Sfera в Chaquopy.

Код приложения распакован в `app_dir`, данные лежат в `data_root` (на Android это
`/sdcard/Sfera Panel`). Раскладка каталогов создаётся автоматически:

    Sfera Panel/
      Database/            holder.db, backups/, sessions/, avatars/
      Files/               готовые экспорты, разложенные по типам:
        Panel/             .holder (экспорт всей панели)
        Accounts/tdata/    TData-архивы
        Accounts/telethon/ Telethon-архивы и .session
        Accounts/convertor/ конвертация (tgconvertor)
        Logs/              экспорт журналов
        Diagnostics/       отчёты диагностики
      Settings/            .env (настройки; создаёт мастер первого запуска)
      .runtime/            логи, tmp, imports (служебное)

Сервер слушает только loopback и работает в локальном режиме.
"""
import os
import sys
import threading
from pathlib import Path

PORT_DEFAULT = 4433


def layout_paths(root: str) -> dict[str, Path]:
    """Все каталоги раскладки данных относительно корня `root`."""
    base = Path(root)
    db = base / "Database"
    files = base / "Files"
    runtime = base / ".runtime"
    return {
        "root": base,
        "db_dir": db,
        "db": db / "holder.db",
        "avatars": db / "avatars",
        "backups": db / "backups",
        "sessions": db / "sessions",
        "files": files,
        "panel": files / "Panel",
        "tdata": files / "Accounts" / "tdata",
        "telethon": files / "Accounts" / "telethon",
        "convertor": files / "Accounts" / "convertor",
        "logs_export": files / "Logs",
        "diagnostics": files / "Diagnostics",
        "settings": base / "Settings",
        "runtime": runtime,
        "logs": runtime / "logs",
        "tmp": runtime / "tmp",
        "imports": runtime / "imports",
    }


def _prepare_layout(root: str) -> dict[str, Path]:
    paths = layout_paths(root)
    for key, path in paths.items():
        if key == "db":
            continue
        path.mkdir(parents=True, exist_ok=True)
    return paths


def start(app_dir: str, data_root: str, home_dir: str, port: int = PORT_DEFAULT,
          local_secret: str = "", secrets_json: str = "") -> str:
    paths = _prepare_layout(data_root)
    root = paths["root"]
    boot_error = paths["logs"] / "boot-error.txt"
    try:
        boot_error.unlink()
    except OSError:
        pass

    os.environ["HOME"] = home_dir
    os.environ["HOLDER_BASE_DIR"] = app_dir
    os.environ["HOLDER_ROOT"] = str(root)
    os.environ["HOLDER_DB"] = str(paths["db"])
    os.environ["HOLDER_BACKUPS_DIR"] = str(paths["backups"])
    os.environ["HOLDER_SESSIONS_DIR"] = str(paths["sessions"])
    os.environ["HOLDER_LOG_DIR"] = str(paths["logs"])
    os.environ["HOLDER_TMP_DIR"] = str(paths["tmp"])
    os.environ["HOLDER_IMPORTS_DIR"] = str(paths["imports"])
    os.environ["HOLDER_HOST"] = "127.0.0.1"
    os.environ["HOLDER_PORT"] = str(port)
    os.environ["HOLDER_LOCAL_ONLY"] = "1"
    os.environ["ACCESS_MODE"] = "local"
    os.environ["AUTH_ENABLED"] = "false"
    if local_secret:
        os.environ["HOLDER_LOCAL_SECRET"] = local_secret
    else:
        os.environ.pop("HOLDER_LOCAL_SECRET", None)
    os.environ["HOLDER_NO_PROMPT"] = "1"
    os.environ.setdefault("PYTHONUNBUFFERED", "1")

    # Секреты из Settings/.env приходят расшифрованными из Android Keystore:
    # load_env использует setdefault, поэтому эти значения главнее файла.
    if secrets_json:
        try:
            import json

            for key, value in json.loads(secrets_json).items():
                if isinstance(key, str) and key.startswith(("HOLDER_", "TG_")):
                    os.environ[key] = "" if value is None else str(value)
        except (ValueError, TypeError, AttributeError):
            pass

    if app_dir not in sys.path:
        sys.path.insert(0, app_dir)

    import main as holder_main

    def _serve() -> None:
        try:
            code = holder_main.main()
            if code not in (0, None):
                _record_exit_code(boot_error, code)
        except BaseException:
            import traceback
            traceback.print_exc()
            _record_boot_error(boot_error, traceback.format_exc())

    threading.Thread(target=_serve, name="holder-server", daemon=True).start()
    return "started"


_EXIT_HINTS = {
    2: "ошибка конфигурации или зависимостей",
    3: "не удалось открыть хранилище",
    4: "панель уже запущена",
    5: "порт занят",
}


def _record_boot_error(path: Path, text: str) -> None:
    try:
        path.write_text(text[-2000:], encoding="utf-8")
    except OSError:
        pass


def _record_exit_code(path: Path, code: int) -> None:
    """Дописать код выхода к причине, которую main уже записал в boot-error.txt."""
    hint = _EXIT_HINTS.get(code, "неизвестная ошибка")
    line = f"код выхода {code}: {hint}"
    try:
        if path.is_file():
            previous = path.read_text(encoding="utf-8").strip()
            if previous:
                path.write_text(f"{previous}\n({line})"[-2000:], encoding="utf-8")
                return
    except OSError:
        pass
    _record_boot_error(path, f"Ядро завершилось с кодом {code} ({hint})")
