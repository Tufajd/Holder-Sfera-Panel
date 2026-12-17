"""Собрать переносимый дистрибутив Windows в dist/HolderSfera-win и архивом.

Что нужно до запуска:
  1) :createDistributable — образ приложения в build/compose/binaries/main/app/HolderSfera;
  2) подготовленный Python в win-desktop/dist-stage/panel/runtime/python
     (embeddable 3.13 + pip install -r requirements.txt в Lib/site-packages).

Запуск:  .venv\\Scripts\\python.exe -X utf8 tools/package_win.py
"""

from __future__ import annotations

import os
import shutil
import stat
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
APP_IMAGE = ROOT / "win-desktop" / "build" / "compose" / "binaries" / "main" / "app" / "HolderSfera"
STAGE_PANEL = ROOT / "win-desktop" / "dist-stage" / "panel"
HELPER = ROOT / "win-desktop" / "holder-helper.exe"
OUT = ROOT / "dist" / "HolderSfera-win"
ZIP = ROOT / "dist" / "HolderSfera-2.0.0-win-x64.zip"

PANEL_FILES = ("main.py", "requirements.txt", ".env", ".env.example")
PANEL_DIRS = ("core", "web", ("database/migrations", "database/migrations"))


def remove_tree(path: Path) -> None:
    """jpackage оставляет exe «только для чтения» — снимаем атрибут и пробуем снова."""

    def on_error(func, name, _exc):
        os.chmod(name, stat.S_IWRITE)
        func(name)

    if path.exists():
        shutil.rmtree(path, onexc=on_error)


def copy_dir(src: Path, dst: Path, skip: tuple[str, ...] = ("__pycache__",)) -> None:
    shutil.copytree(src, dst, dirs_exist_ok=True, ignore=shutil.ignore_patterns(*skip))


def main() -> None:
    if not (APP_IMAGE / "HolderSfera.exe").is_file():
        raise SystemExit("нет образа приложения: сначала :createDistributable")
    python_dir = STAGE_PANEL / "runtime" / "python" / "python.exe"
    if not python_dir.is_file():
        raise SystemExit(f"нет встроенного Python: {python_dir}")

    try:
        remove_tree(OUT)
    except OSError as exc:
        raise SystemExit(
            f"не удалось очистить {OUT}: {exc}\n"
            "Закройте «Holder Sfera» (трей → Выход) и повторите: "
            "запущенное ядро держит файлы panel\\runtime."
        ) from exc
    shutil.copytree(APP_IMAGE, OUT)
    panel = OUT / "panel"
    panel.mkdir()

    for name in PANEL_FILES:
        src = ROOT / name
        if src.is_file():
            shutil.copy2(src, panel / name)
    for item in PANEL_DIRS:
        src_rel, dst_rel = item if isinstance(item, tuple) else (item, item)
        copy_dir(ROOT / src_rel, panel / dst_rel)
    copy_dir(STAGE_PANEL / "runtime" / "python", panel / "runtime" / "python")
    if HELPER.is_file():
        shutil.copy2(HELPER, OUT / HELPER.name)

    with zipfile.ZipFile(ZIP, "w", zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
        for path in sorted(OUT.rglob("*")):
            if path.is_file():
                zf.write(path, Path("HolderSfera-win") / path.relative_to(OUT))

    size = sum(p.stat().st_size for p in OUT.rglob("*") if p.is_file())
    print(f"dist: {OUT}  ({size / 1024 / 1024:.1f} МБ)")
    print(f"zip:  {ZIP}  ({ZIP.stat().st_size / 1024 / 1024:.1f} МБ)")


if __name__ == "__main__":
    main()
