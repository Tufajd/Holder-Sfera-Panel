"""Запуск бэкенда Holder Sfera внутри процесса приложения.

Код панели распакован Java-стороной в приватный каталог `app_dir`.
Данные (БД, сессии, .env) лежат в `data_root` на общей памяти.
uvicorn поднимается в фоновом потоке, WebView открывает 127.0.0.1:4433.
"""
import os
import sys
import threading


def start(app_dir: str, data_root: str, home_dir: str, port: int = 4433) -> str:
    os.environ["HOME"] = home_dir
    os.environ["HOLDER_BASE_DIR"] = app_dir
    os.environ["HOLDER_ROOT"] = data_root
    os.environ["HOLDER_HOST"] = "127.0.0.1"
    os.environ["HOLDER_PORT"] = str(port)
    os.environ.setdefault("PYTHONUNBUFFERED", "1")

    if app_dir not in sys.path:
        sys.path.insert(0, app_dir)

    import main as holder_main

    def _serve() -> None:
        try:
            holder_main.main()
        except BaseException:
            import traceback
            traceback.print_exc()

    threading.Thread(target=_serve, name="holder-server", daemon=True).start()
    return "started"
