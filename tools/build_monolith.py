#!/usr/bin/env python3
"""Собрать монолит: один файл `holder.py` со всем кодом панели.

Внутри лежит сжатый архив: core/, web/ (шаблоны, стили, шрифты), миграции базы,
main.py и requirements.txt. Снаружи, открытыми и доступными для правки, остаются:
`.env`, `database/`, `sessions/`, `exports/`, `imports/`, `logs/`, `tmp/`, `backups/`.
Данные в монолит не попадают.

Запуск монолита одинаков в Termux, Linux, macOS и Windows (cmd, PowerShell):

    python holder.py              запустить панель
    python holder.py --check      проверить зависимости, ничего не запуская
    python holder.py --install    доустановить зависимости через pip и запустить
    python holder.py --version    показать версию сборки

Код при первом запуске распаковывается в `.app/<версия>/` рядом с монолитом;
при обновлении старые версии удаляются. Сборка:  python tools/build_monolith.py
"""

from __future__ import annotations

import argparse
import base64
import hashlib
import io
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
INCLUDE_DIRS = ("core", "web", "database/migrations", "tools")
INCLUDE_FILES = ("main.py", "requirements.txt", "proxytest.py")
SKIP_PARTS = {"__pycache__", ".pytest_cache", "tests", ".app"}
SKIP_SUFFIXES = (".pyc", ".bak", ".db", ".db-wal", ".db-shm", ".env", ".swp")
# Большие бинарные ассеты (например, шрифт эмодзи на десятки мегабайт) в
# монолит не встраиваем: base64-полезная нагрузка раздувает holder.py на
# сотни тысяч строк и запуск/сборка становятся неприемлемо медленными.
MAX_ASSET_BYTES = 2 * 1024 * 1024
LINE = 100

LOADER = '''#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Holder Sfera: монолитный запуск (сборка __VERSION__).

Код панели упакован внутри этого файла. Рядом остаются открытыми .env и каталоги
данных (database, sessions, exports, imports, logs, tmp, backups).

    python holder.py            запустить панель
    python holder.py --check    проверить зависимости
    python holder.py --install  доустановить зависимости и запустить
    python holder.py --version  версия сборки
"""
import base64
import importlib.util
import io
import os
import runpy
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path

VERSION = "__VERSION__"
SHA = "__SHA__"
PIP_TO_MODULE = {"python-multipart": "multipart", "python-socks": "python_socks", "pyyaml": "yaml"}
PAYLOAD = (
__PAYLOAD__
)


def _utf8() -> None:
    """Русский текст в консоли Windows и Termux без кракозябр."""
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except Exception:  # noqa: BLE001
            pass


def _home() -> Path:
    """Каталог данных: рядом с монолитом или HOLDER_BASE_DIR."""
    return Path(os.environ.get("HOLDER_BASE_DIR") or Path(__file__).resolve().parent)


def _extract(base: Path) -> Path:
    """Распаковать код в `.app/<версия>` один раз; старые версии удалить."""
    root = base / ".app"
    target = root / SHA[:12]
    if (target / ".ok").exists():
        return target
    shutil.rmtree(target, ignore_errors=True)
    target.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(io.BytesIO(base64.b64decode("".join(PAYLOAD)))) as archive:
        for item in archive.infolist():
            path = (target / item.filename).resolve()
            if target.resolve() not in path.parents and path != target.resolve():
                raise SystemExit(f"Небезопасный путь в архиве: {item.filename}")
        archive.extractall(target)
    (target / ".ok").write_text(VERSION, encoding="utf-8")
    for old in root.iterdir():
        if old.is_dir() and old.name != target.name:
            shutil.rmtree(old, ignore_errors=True)
    return target


def _missing(app: Path) -> list[str]:
    """Пакеты из requirements.txt, которых нет в этом Python."""
    lost = []
    for line in (app / "requirements.txt").read_text(encoding="utf-8").splitlines():
        line = line.split("#", 1)[0].strip()
        if not line:
            continue
        name = line.split("[")[0]
        for mark in ("==", ">=", "<=", "~=", ">", "<"):
            name = name.split(mark)[0]
        name = name.strip()
        module = PIP_TO_MODULE.get(name.lower(), name.lower().replace("-", "_"))
        if importlib.util.find_spec(module) is None:
            lost.append(line)
    return lost


def main() -> int:
    _utf8()
    args = sys.argv[1:]
    if "--version" in args:
        print(f"Holder Sfera, монолит {VERSION}")
        return 0
    base = _home()
    app = _extract(base)
    os.environ["HOLDER_BASE_DIR"] = str(base)
    missing = _missing(app)
    if missing and "--install" in args:
        print("Устанавливаю зависимости: " + ", ".join(missing))
        code = subprocess.call([sys.executable, "-m", "pip", "install", *missing])
        if code != 0:
            return code
        missing = _missing(app)
    if "--check" in args:
        print("Зависимости: " + ("все на месте" if not missing else "нет " + ", ".join(missing)))
        print(f"Данные и .env: {base}")
        return 1 if missing else 0
    if missing:
        print("Не хватает пакетов: " + ", ".join(missing))
        print(f'Поставьте их командой: "{sys.executable}" -m pip install -r "{app / "requirements.txt"}"')
        print("Или запустите:  python " + Path(__file__).name + " --install")
        return 3
    sys.path.insert(0, str(app))
    os.chdir(base)
    sys.argv = [sys.argv[0]] + [a for a in args if a not in ("--install", "--check")]
    runpy.run_path(str(app / "main.py"), run_name="__main__")
    return 0


if __name__ == "__main__":
    sys.exit(main())
'''


def collect() -> list[tuple[str, bytes]]:
    """Файлы для упаковки: относительный путь внутри архива и содержимое."""
    found: dict[str, bytes] = {}
    for name in INCLUDE_FILES:
        path = ROOT / name
        if path.exists():
            found[name] = path.read_bytes()
    for folder in INCLUDE_DIRS:
        base = ROOT / folder
        if not base.is_dir():
            continue
        for path in sorted(base.rglob("*")):
            relative = path.relative_to(ROOT)
            if not path.is_file() or SKIP_PARTS & set(relative.parts) or path.name.endswith(SKIP_SUFFIXES):
                continue
            if path.stat().st_size > MAX_ASSET_BYTES:
                continue
            found[relative.as_posix()] = path.read_bytes()
    return sorted(found.items())


def build(output: Path) -> tuple[Path, int, int]:
    """Собрать монолит и вернуть путь, число файлов и размер."""
    files = collect()
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as archive:
        for name, data in files:
            info = zipfile.ZipInfo(name, date_time=(2026, 1, 1, 0, 0, 0))  # повторяемая сборка
            info.compress_type = zipfile.ZIP_DEFLATED
            archive.writestr(info, data)
    raw = buffer.getvalue()
    sha = hashlib.sha256(raw).hexdigest()
    encoded = base64.b64encode(raw).decode("ascii")
    chunks = [encoded[i:i + LINE] for i in range(0, len(encoded), LINE)]
    payload = "\n".join(f'    "{chunk}"' for chunk in chunks)
    version = sha[:12]
    text = LOADER.replace("__VERSION__", version).replace("__SHA__", sha).replace("__PAYLOAD__", payload)
    output.write_text(text, encoding="utf-8")
    return output, len(files), output.stat().st_size


def main() -> int:
    parser = argparse.ArgumentParser(description="Собрать монолитный holder.py")
    parser.add_argument("-o", "--output", default=str(ROOT / "holder.py"))
    args = parser.parse_args()
    path, count, size = build(Path(args.output))
    print(f"Готово: {path} ({count} файлов, {size // 1024} КБ)")
    print("Запуск: python holder.py   (рядом положите .env; данные создаются рядом с файлом)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
