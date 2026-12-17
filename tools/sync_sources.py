"""Снимки исходников приложений: sources/win и sources/android.

Живые каталоги сборки — win-desktop/ и android-chaquopy/. Здесь только копии
для передачи, архива и ревью: без build/, .gradle/, target/ и прочего мусора.

Запуск:  .venv\\Scripts\\python.exe -X utf8 tools/sync_sources.py
"""
from __future__ import annotations

import shutil
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "sources"

WIN_GLOBS = [
    "win-desktop/settings.gradle.kts",
    "win-desktop/build.gradle.kts",
    "win-desktop/gradle.properties",
    "win-desktop/src/main/kotlin/**/*.kt",
    "win-desktop/src/main/resources/**/*",
    "win-desktop/rust/Cargo.toml",
    "win-desktop/rust/src/**/*.rs",
]

ANDROID_GLOBS = [
    "android-chaquopy/settings.gradle.kts",
    "android-chaquopy/build.gradle.kts",
    "android-chaquopy/gradle.properties",
    "android-chaquopy/app/build.gradle.kts",
    "android-chaquopy/app/src/main/AndroidManifest.xml",
    "android-chaquopy/app/src/main/java/**/*.java",
    "android-chaquopy/app/src/main/kotlin/**/*.kt",
    "android-chaquopy/app/src/main/python/**/*.py",
    "android-chaquopy/app/src/main/res/**/*",
]

SKIP_PARTS = {"build", ".gradle", "target", ".kotlin", "__pycache__"}


def copy_tree(label: str, globs: list[str], keep: dict[str, str] | None = None) -> int:
    dest = OUT / label
    if dest.exists():
        shutil.rmtree(dest)
    dest.mkdir(parents=True)
    count = 0
    for pattern in globs:
        for src in ROOT.glob(pattern):
            if not src.is_file():
                continue
            if SKIP_PARTS & set(src.parts):
                continue
            rel = Path(*src.relative_to(ROOT).parts[1:])  # без имени проекта: win/src/..., android/app/...
            target = dest / rel
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, target)
            count += 1
    for src_rel, name in (keep or {}).items():
        src = ROOT / src_rel
        if src.is_file():
            target = dest / name
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, target)
            count += 1
    return count


def main() -> None:
    OUT.mkdir(exist_ok=True)
    win = copy_tree("win", WIN_GLOBS, {
        "win-desktop/README.md": "README.md",
        "tools/package_win.py": "tools/package_win.py",
    })
    android = copy_tree("android", ANDROID_GLOBS)
    print(f"sources/win:    {win} файлов")
    print(f"sources/android:{android} файлов")


if __name__ == "__main__":
    main()
