"""Описание типа отправленного файла для журнала и панели.

Тип определяется по расширению, а не по подписи: подпись может говорить
одно, а файл — другое. Так в журнале видно, что реально ушло.
"""

from __future__ import annotations

from pathlib import Path

_PHOTO = {".jpg", ".jpeg", ".png", ".webp", ".heic", ".heif", ".bmp"}
_VIDEO = {".mp4", ".mov", ".mkv", ".avi", ".webm", ".m4v", ".3gp"}
_AUDIO = {".mp3", ".m4a", ".ogg", ".opus", ".wav", ".flac", ".aac", ".amr"}
_ARCHIVE = {".zip", ".rar", ".7z", ".tar", ".gz", ".bz2", ".xz"}
_DOCUMENT = {".pdf", ".doc", ".docx", ".xls", ".xlsx", ".ppt", ".pptx",
             ".txt", ".csv", ".rtf", ".epub", ".djvu"}


def describe_file(name: str | None) -> str:
    """Короткое описание файла по расширению.

    Args:
        name: Имя файла из формы или payload задачи.

    Returns:
        Строка вида `Фото: .jpg`, `Документ: .pdf` или `Документ`.
    """
    suffix = Path(name or "").suffix.lower()
    if not suffix:
        return "Документ"
    if suffix in _PHOTO:
        return f"Фото: {suffix}"
    if suffix == ".gif":
        return f"GIF: {suffix}"
    if suffix in _VIDEO:
        return f"Видео: {suffix}"
    if suffix in _AUDIO:
        return f"Аудио: {suffix}"
    if suffix == ".apk":
        return f"APK: {suffix}"
    if suffix in _ARCHIVE:
        return f"Архив: {suffix}"
    if suffix in _DOCUMENT:
        return f"Документ: {suffix}"
    return f"Документ: {suffix}"
