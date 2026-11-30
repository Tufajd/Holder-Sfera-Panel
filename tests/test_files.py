"""Тип файла по расширению: что реально ушло, а не что написано в подписи."""

from __future__ import annotations

import pytest

from core.files import describe_file


@pytest.mark.parametrize(
    ("name", "expected"),
    [
        ("photo.JPG", "Фото: .jpg"),
        ("clip.mp4", "Видео: .mp4"),
        ("anim.gif", "GIF: .gif"),
        ("track.mp3", "Аудио: .mp3"),
        ("app.apk", "APK: .apk"),
        ("backup.zip", "Архив: .zip"),
        ("report.pdf", "Документ: .pdf"),
        ("script.bin", "Документ: .bin"),
        ("README", "Документ"),
        (None, "Документ"),
    ],
)
def test_describe_file(name, expected):
    assert describe_file(name) == expected
