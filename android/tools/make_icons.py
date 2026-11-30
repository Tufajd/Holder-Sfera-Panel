"""Генерирует иконки лаунчера Holder Sfera и favicon панели из мастер-файла.

Источник: android/tools/icon-source.png (квадратный, тёмный фон).
Запуск: .venv/bin/python android/tools/make_icons.py
"""
from __future__ import annotations

import os
from pathlib import Path

from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parents[2]
RES = ROOT / "android" / "res"
WEB = ROOT / "web" / "static"
SOURCE = Path(__file__).resolve().parent / "icon-source.png"

# legacy launcher icon (полный квадрат с закруглёнными углами)
LEGACY = {"mdpi": 48, "hdpi": 72, "xhdpi": 96, "xxhdpi": 144, "xxxhdpi": 192}
# adaptive foreground (108dp, контент в безопасной зоне)
FOREGROUND = {"mdpi": 108, "hdpi": 162, "xhdpi": 216, "xxhdpi": 324, "xxxhdpi": 432}

BG = (0, 0, 0, 255)
THRESHOLD = 14  # ярче этого считаем «контентом» (не чёрный фон)


def content_box(im: Image.Image) -> tuple[int, int, int, int]:
    gray = im.convert("L")
    mask = gray.point(lambda p: 255 if p > THRESHOLD else 0)
    return mask.getbbox() or (0, 0, im.width, im.height)


def crop_content(im: Image.Image, pad_frac: float = 0.08) -> Image.Image:
    x0, y0, x1, y1 = content_box(im)
    pad = int(max(x1 - x0, y1 - y0) * pad_frac)
    box = (
        max(0, x0 - pad),
        max(0, y0 - pad),
        min(im.width, x1 + pad),
        min(im.height, y1 + pad),
    )
    return im.crop(box)


def compose(
    crop: Image.Image, size: int, frac: float, *, rounded: bool, opaque: bool
) -> Image.Image:
    canvas = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    if opaque:
        if rounded:
            mask = Image.new("L", (size, size), 0)
            ImageDraw.Draw(mask).rounded_rectangle(
                [0, 0, size - 1, size - 1], radius=int(size * 0.22), fill=255
            )
            canvas.paste(Image.new("RGBA", (size, size), BG), (0, 0), mask)
        else:
            canvas.paste(Image.new("RGBA", (size, size), BG), (0, 0))

    inner = max(1, int(size * frac))
    scale = min(inner / crop.width, inner / crop.height)
    w = max(1, int(crop.width * scale))
    h = max(1, int(crop.height * scale))
    art = crop.resize((w, h), Image.LANCZOS)
    canvas.alpha_composite(art, ((size - w) // 2, (size - h) // 2))
    return canvas


def main() -> None:
    src = Image.open(SOURCE).convert("RGBA")
    crop = crop_content(src)

    for density, size in LEGACY.items():
        out = RES / f"mipmap-{density}" / "ic_launcher.png"
        out.parent.mkdir(parents=True, exist_ok=True)
        compose(crop, size, 0.80, rounded=True, opaque=True).save(out, "PNG")
        print(f"{out.relative_to(ROOT)}  {size}x{size}  {os.path.getsize(out)}B")

    for density, size in FOREGROUND.items():
        out = RES / f"mipmap-{density}" / "ic_launcher_foreground.png"
        out.parent.mkdir(parents=True, exist_ok=True)
        compose(crop, size, 0.60, rounded=False, opaque=False).save(out, "PNG")
        print(f"{out.relative_to(ROOT)}  {size}x{size}  {os.path.getsize(out)}B")

    WEB.mkdir(parents=True, exist_ok=True)
    fav = WEB / "icon.png"
    compose(crop, 256, 0.82, rounded=True, opaque=True).save(fav, "PNG")
    print(f"{fav.relative_to(ROOT)}  256x256  {os.path.getsize(fav)}B")
    touch = WEB / "icon-180.png"
    compose(crop, 180, 0.82, rounded=False, opaque=True).save(touch, "PNG")
    print(f"{touch.relative_to(ROOT)}  180x180  {os.path.getsize(touch)}B")


if __name__ == "__main__":
    main()
