"""Аватары аккаунтов: скачивание при синхронизации и по кнопке.

Файл лежит рядом с базой в `avatars/<id>.jpg` и отдаётся панелью только
после входа. Фото — необязательная часть профиля: сбой загрузки не должен
ломать синхронизацию, поэтому `SyncJobHandler` ловит ошибку и пишет
предупреждение, а отдельная задача `avatar_update` считается неудачной.
"""

from __future__ import annotations

import json
import sqlite3
from dataclasses import dataclass
from pathlib import Path
from typing import Any

try:
    from PIL import Image, ImageOps  # type: ignore[reportMissingImports]
except ImportError:  # Pillow может отсутствовать (Termux): фото необязательно
    Image = None
    ImageOps = None

from core import accounts as repo
from core import jobs, regdate
from core.account_job import AccountJob
from core.auth_fsm import TelegramPort
from core.db import Database
from core.errors import FloodWait, PeerFlood, SessionInvalidError
from core.events import log_event
from core.worker import Job, Worker


class AvatarStore:
    """Каталог аватаров и загрузка одного файла через транспорт."""

    def __init__(self, root: Path) -> None:
        self.root = Path(root)

    def path_for(self, account_id: int) -> Path:
        """Путь к аватару аккаунта."""
        return self.root / f"{account_id}.jpg"

    async def fetch(self, port: TelegramPort, account_id: int) -> str | None:
        """Скачать актуальный аватар, заменив старый файл.

        Args:
            port: Подключённый транспорт аккаунта.
            account_id: Аккаунт.

        Returns:
            Путь к файлу или None, если фотографии нет.

        Raises:
            TransportError: Сеть недоступна.
            OSError: Файл не удалось записать.
        """
        self.root.mkdir(parents=True, exist_ok=True)
        target = self.path_for(account_id)
        found = await port.download_profile_photo(str(target))
        if not found or not target.is_file():
            target.unlink(missing_ok=True)
            return None
        _normalize_avatar(target)
        return str(target)

    def remove(self, account_id: int) -> None:
        """Удалить файл аватара, если он есть."""
        self.path_for(account_id).unlink(missing_ok=True)


def _normalize_avatar(path: Path) -> None:
    """Пережать фото в небольшой JPEG без EXIF.

    Неизвестный формат (например, тестовые байты) не ошибка: файл остаётся
    как есть, чтобы не ломать синхронизацию из-за одного аватара.
    """
    if Image is None or ImageOps is None:
        return
    tmp = path.with_name(path.name + ".tmp")
    try:
        with Image.open(path) as source:
            image = ImageOps.exif_transpose(source).convert("RGB")
            image.thumbnail((512, 512), Image.Resampling.LANCZOS)
            image.save(tmp, "JPEG", quality=85, optimize=True)
        tmp.replace(path)
    except Exception:  # noqa: BLE001, S110 — необязательное оформление
        tmp.unlink(missing_ok=True)


async def update_avatar(
    db: Database,
    store: AvatarStore,
    port: TelegramPort,
    account_id: int,
) -> str | None:
    """Скачать аватар и записать путь в аккаунт.

    Заглушка «профиль недоступен» живёт до первого настоящего фото: если
    аккаунт снова отвечает, но без фотографии, метка остаётся на месте.
    """
    path = await store.fetch(port, account_id)
    if path is None and _is_fallback(db.conn, account_id):
        log_event(
            db.conn, "info", "avatar_updated",
            account_id=account_id, found=False, fallback=True,
        )
        return None
    repo.set_avatar(db.conn, account_id, path)
    log_event(
        db.conn, "info", "avatar_updated",
        account_id=account_id, found=path is not None,
    )
    return path


def _is_fallback(conn: sqlite3.Connection, account_id: int) -> bool:
    """У аккаунта сейчас стоит заглушка вместо фото."""
    row = repo.get_account(conn, account_id)
    return row is not None and repo.is_fallback_avatar(row["avatar_path"])


def repair_paths(db: Database, store: AvatarStore) -> int:
    """Перепривязать фото к текущему каталогу панели.

    Путь в базе абсолютный: после переноса на другой диск или с Android он
    перестаёт существовать, и карточка показывает битую картинку. Файлы
    лежат рядом с базой под тем же id — берём их; если файла нет, поле
    очищается и возвращается обычная заглушка.

    Returns:
        Сколько записей поправлено.
    """
    rows = db.conn.execute(
        """SELECT id, avatar_path FROM accounts
            WHERE deleted_at IS NULL AND avatar_path IS NOT NULL"""
    ).fetchall()
    fixed = 0
    with db.transaction() as tx:
        for row in rows:
            raw = row["avatar_path"]
            if repo.is_fallback_avatar(raw) or Path(raw).is_file():
                continue
            local = store.path_for(int(row["id"]))
            tx.execute(
                """UPDATE accounts
                       SET avatar_path = ?,
                           updated_at = strftime('%Y-%m-%dT%H:%M:%fZ','now')
                     WHERE id = ?""",
                (str(local) if local.is_file() else None, int(row["id"])),
            )
            fixed += 1
    if fixed:
        log_event(db.conn, "info", "avatars_repaired", count=fixed)
    return fixed


class AvatarHandler(AccountJob):
    """Обработчик задачи `avatar_update`."""

    def __init__(self, db, vault, session_factory, store: AvatarStore) -> None:
        super().__init__(db, vault, session_factory)
        self._store = store

    async def __call__(self, job: Job) -> dict[str, Any]:
        """Скачать фото профиля заново.

        Args:
            job: Задача с заполненным `account_id`.

        Returns:
            `{"avatar": bool, "reg_date": bool}`.

        Raises:
            ConflictError: Аккаунт не готов или занят.
            FloodWait: Telegram просит подождать.
            SessionInvalidError: Сессия отозвана.
        """
        async def action(port, account_id: int) -> tuple[str | None, bool]:
            path = await update_avatar(self._db, self._store, port, account_id)
            return path, await self._detect_registration(port, account_id)

        path, reg_found = await self._with_port(job.account_id, action)
        return {"avatar": path is not None, "reg_date": reg_found}

    async def _detect_registration(self, port: TelegramPort, account_id: int) -> bool:
        """Определить дату регистрации тем же подключением, если поле пусто.

        Это и есть разовая проверка при добавлении аккаунта: рядом с id,
        номером и фото. Заполненное поле пропускается без запроса. Сбой
        парсинга остаётся в карточке и не срывает обновление фото; наверх
        уходят только ошибки, которые касаются аккаунта целиком.
        """
        if not regdate.needs_detection(self._db.conn, account_id):
            return False
        try:
            return (await regdate.detect(self._db, port, account_id)).found
        except (FloodWait, SessionInvalidError, PeerFlood):
            raise
        except Exception:  # noqa: BLE001 — дата необязательна
            return False


@dataclass(frozen=True)
class AvatarOutcome:
    """Итог ручного обновления фото."""

    job_id: int
    status: str
    found: bool = False

    @property
    def failed(self) -> bool:
        """Задача не выполнена или её исход неизвестен."""
        return self.status != jobs.SUCCEEDED


class AvatarService:
    """Ручное обновление фото: поставить задачу и сразу выполнить."""

    def __init__(self, db: Database, worker: Worker) -> None:
        self._db = db
        self._worker = worker

    async def refresh(self, account_id: int) -> AvatarOutcome:
        """Обновить аватар готового аккаунта.

        Args:
            account_id: Аккаунт в состоянии READY без паузы.

        Returns:
            Итог задачи и признак наличия фото.

        Raises:
            ConflictError: Аккаунт не готов или у него уже есть задача.
        """
        repo.require_ready(self._db, account_id)
        job_id = jobs.enqueue(self._db, "avatar_update", account_id=account_id)
        status = await self._worker.run_job(job_id)
        return AvatarOutcome(
            job_id=job_id,
            status=status,
            found=_job_found(self._db, job_id),
        )


def _job_found(db: Database, job_id: int) -> bool:
    """Достать `avatar` из результата задачи."""
    row = jobs.get_job(db.conn, job_id)
    if row is None or not row["result"]:
        return False
    try:
        result = json.loads(row["result"])
    except (TypeError, json.JSONDecodeError):
        return False
    return bool(isinstance(result, dict) and result.get("avatar"))
