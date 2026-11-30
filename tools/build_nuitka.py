#!/usr/bin/env python3
"""Собрать одиночный исполняемый файл панели через Nuitka (onefile).

Собирать нужно на той платформе и архитектуре, для которой нужен бинарник:
бинарник для ARM64 Termux собирается в самом Termux, для Windows в Windows.
Данные (`.env`, database, logs и прочее) в бинарник не входят: они лежат рядом.

Подготовка в Termux (ARM64):
    pkg install python clang patchelf ccache binutils
    pip install -r requirements.txt nuitka ordered-set zstandard

Сборка:   python tools/build_nuitka.py          (команду покажет и запустит)
Только команда:   python tools/build_nuitka.py --print
"""

from __future__ import annotations

import argparse
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PACKAGES = ("core", "web", "uvicorn", "telethon", "python_socks", "multipart", "jinja2", "cryptography", "fastapi", "starlette", "anyio")
DATA_DIRS = (("web/templates", "web/templates"), ("web/static", "web/static"),
             ("database/migrations", "database/migrations"))


def command(output: str = "holder") -> list[str]:
    """Аргументы запуска Nuitka для onefile-сборки."""
    cmd = [sys.executable, "-m", "nuitka", "--onefile", "--assume-yes-for-downloads",
           f"--output-filename={output}", "--output-dir=build", "--remove-output"]
    cmd += [f"--include-package={name}" for name in PACKAGES]
    cmd += [f"--include-data-dir={src}={dst}" for src, dst in DATA_DIRS]
    cmd.append("main.py")
    return cmd


def prerequisites() -> list[str]:
    """Чего не хватает для сборки на этой машине."""
    problems = []
    try:
        import nuitka  # noqa: F401  # type: ignore[reportMissingImports]
    except ImportError:
        problems.append("не установлен nuitka: pip install nuitka ordered-set zstandard")
    if not (shutil.which("gcc") or shutil.which("clang") or shutil.which("cl")):
        problems.append("нет компилятора C (gcc, clang или MSVC)")
    if sys.platform.startswith("linux") and not shutil.which("patchelf"):
        problems.append("нет patchelf (нужен onefile на Linux и Termux)")
    return problems


def main() -> int:
    parser = argparse.ArgumentParser(description="Сборка бинарника Nuitka")
    parser.add_argument("--print", action="store_true", help="только показать команду")
    parser.add_argument("--name", default="holder.exe" if sys.platform == "win32" else "holder")
    args = parser.parse_args()
    cmd = command(args.name)
    print("Команда:\n  " + " ".join(cmd))
    if args.print:
        return 0
    if problems := prerequisites():
        print("\nСборка невозможна:\n  - " + "\n  - ".join(problems))
        return 2
    code = subprocess.call(cmd, cwd=ROOT)
    if code == 0:
        print(f"\nГотово: {ROOT / 'build' / args.name}\nПоложите рядом .env и запустите бинарник.")
    return code


if __name__ == "__main__":
    sys.exit(main())
