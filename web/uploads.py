"""Приём файла из формы панели.

Файл кладётся в отдельный каталог `holder-<uuid>`, поэтому после отправки
удаляется и сам файл, и каталог. Имя из формы очищается от разделителей
пути: оно нужно только для отображения в Telegram, а не для адреса.
"""

from __future__ import annotations

import re
import time
import uuid
from dataclasses import dataclass
from pathlib import Path

from starlette.datastructures import UploadFile

from core.config import Settings
from core.errors import SendError
from core.send import remove_upload

CHUNK = 64 * 1024
_NAME_BAD = re.compile(r'[\\/:*?"<>|\x00-\x1f]')


@dataclass(frozen=True)
class StoredUpload:
    """Файл, дожидающийся отправки."""

    path: Path
    name: str
    size: int


def upload_root(settings: Settings) -> Path:
    """Каталог для временных файлов рядом с базой."""
    return settings.db_path.parent / "uploads"


async def store_upload(upload: UploadFile, root: Path, limit: int) -> StoredUpload:
    """Сохранить файл из формы, не превышая лимит.

    Args:
        upload: Файл из multipart-формы.
        root: Каталог для временных файлов.
        limit: Предельный размер в байтах.

    Returns:
        Путь, отображаемое имя и размер.

    Raises:
        SendError: Файл пустой или больше лимита.
    """
    name = safe_name(upload.filename)
    folder = root / f"holder-{uuid.uuid4().hex}"
    folder.mkdir(parents=True, exist_ok=False)
    path = folder / name
    try:
        size = await _write(upload, path, limit)
    except BaseException:
        remove_upload(path)
        raise
    if size == 0:
        remove_upload(path)
        raise SendError("пустой файл")
    return StoredUpload(path=path, name=name, size=size)


async def _write(upload: UploadFile, path: Path, limit: int) -> int:
    """Писать файл порциями, не превышая лимит.

    Raises:
        SendError: Размер превысил лимит.
    """
    size = 0
    with path.open("wb") as out:
        while chunk := await upload.read(CHUNK):
            size += len(chunk)
            if size > limit:
                raise SendError(f"файл больше {limit // (1024 * 1024)} МБ")
            out.write(chunk)
    return size


def safe_name(raw: str | None) -> str:
    """Оставить от имени файла безопасную основу."""
    base = Path(str(raw or "").replace("\\", "/")).name.strip()
    cleaned = _NAME_BAD.sub("_", base).strip(". ")
    return (cleaned or "file")[:120]


def cleanup_orphans(root: Path, max_age: float = 3600.0) -> int:
    """Убрать файлы, оставшиеся от прерванных отправок.

    Args:
        root: Каталог временных файлов.
        max_age: Возраст в секундах, после которого каталог считается брошенным.

    Returns:
        Сколько каталогов удалено.
    """
    if not root.exists():
        return 0
    now = time.time()
    return sum(
        1 for folder in root.iterdir() if _remove_if_stale(folder, now, max_age)
    )


def _remove_if_stale(folder: Path, now: float, max_age: float) -> bool:
    """Удалить каталог отправки, если он старше `max_age`; True при успехе."""
    if not folder.is_dir():
        return False
    try:
        age = now - folder.stat().st_mtime
    except OSError:
        return False
    if age < max_age:
        return False
    for item in folder.iterdir():
        try:
            item.unlink()
        except OSError:
            pass
    try:
        folder.rmdir()
    except OSError:
        return False
    return True
