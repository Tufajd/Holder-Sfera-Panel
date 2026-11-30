"""Генерирует иконки лаунчера Holder Sfera во все mipmap-плотности.

Запуск: .venv/bin/python android/tools/make_icons.py
"""
from __future__ import annotations

import os
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parents[2]
RES = ROOT / "android" / "res"
FONT_PATH = "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"

SIZES = {
    "mdpi": 48,
    "hdpi": 72,
    "xhdpi": 96,
    "xxhdpi": 144,
    "xxxhdpi": 192,
}

BG = (15, 23, 42, 255)        # #0F172A
ACCENT = (59, 130, 246, 255)  # #3B82F6
WHITE = (248, 250, 252, 255)  # #F8FAFC


def make_icon(size: int) -> Image.Image:
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)

    radius = int(size * 0.22)
    draw.rounded_rectangle([0, 0, size - 1, size - 1], radius=radius, fill=BG)

    cx = cy = size / 2
    ring = size * 0.36
    draw.ellipse(
        [cx - ring, cy - ring, cx + ring, cy + ring],
        outline=ACCENT,
        width=max(2, int(size * 0.045)),
    )

    font = ImageFont.truetype(FONT_PATH, int(size * 0.52))
    text = "H"
    bbox = draw.textbbox((0, 0), text, font=font)
    tw = bbox[2] - bbox[0]
    th = bbox[3] - bbox[1]
    draw.text(
        (cx - tw / 2 - bbox[0], cy - th / 2 - bbox[1]),
        text,
        font=font,
        fill=WHITE,
    )
    return img


def main() -> None:
    for density, size in SIZES.items():
        out_dir = RES / f"mipmap-{density}"
        out_dir.mkdir(parents=True, exist_ok=True)
        path = out_dir / "ic_launcher.png"
        make_icon(size).save(path, "PNG")
        print(f"{path.relative_to(ROOT)}  {size}x{size}  {os.path.getsize(path)}B")


if __name__ == "__main__":
    main()
