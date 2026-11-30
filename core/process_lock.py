"""Межпроцессная блокировка экземпляра Holder для одной базы данных.

Файл блокировки хранится в приватном каталоге пользователя, а не рядом с БД:
Android shared storage (/storage/emulated/0) не гарантирует поддержку flock.
"""
from __future__ import annotations

import errno
import hashlib
import os
from pathlib import Path
from typing import IO


class AlreadyRunningError(RuntimeError):
    """Другой процесс уже использует эту базу Holder."""


class ProcessLock:
    """OS-level lock; автоматически освобождается ОС при завершении процесса."""

    def __init__(self, database_path: str | Path) -> None:
        db_path = Path(database_path).expanduser().resolve()
        # HOME у Termux расположен в приватной области приложения и поддерживает
        # flock. Не размещаем lock рядом с БД: она может лежать на emulated storage.
        home = Path(os.environ.get("HOME") or Path.home()).expanduser().resolve()
        if os.name == "nt":
            base = Path(os.environ.get("LOCALAPPDATA") or home)
        else:
            base = home / ".cache"
        digest = hashlib.sha256(os.fsencode(str(db_path))).hexdigest()
        self.path = base / "holder" / "locks" / f"{digest}.lock"
        self.database_path = db_path
        self._handle: IO[bytes] | None = None
        self._backend: str | None = None

    def acquire(self) -> "ProcessLock":
        self.path.parent.mkdir(parents=True, exist_ok=True)
        handle = open(self.path, "a+b")
        try:
            if os.name == "nt":
                import msvcrt
                handle.seek(0)
                if self.path.stat().st_size == 0:
                    handle.write(b"0")
                    handle.flush()
                handle.seek(0)
                try:
                    msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
                except OSError as exc:
                    if getattr(exc, "errno", None) in (errno.EACCES, errno.EDEADLK):
                        raise AlreadyRunningError(
                            "Другой процесс Holder уже использует эту базу данных."
                        ) from exc
                    raise
                self._backend = "windows"
            else:
                import fcntl
                try:
                    fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                except OSError as exc:
                    if exc.errno in (errno.EACCES, errno.EAGAIN, errno.EDEADLK):
                        raise AlreadyRunningError(
                            "Другой процесс Holder уже использует эту базу данных."
                        ) from exc
                    raise OSError(
                        exc.errno,
                        f"Не удалось установить блокировку Holder в {self.path}: {exc.strerror}. "
                        "Проверьте файловую систему и права доступа к приватному каталогу Termux.",
                    ) from exc
                self._backend = "posix"
            self._handle = handle
            return self
        except Exception:
            handle.close()
            raise

    def release(self) -> None:
        handle, self._handle = self._handle, None
        if handle is None:
            return
        try:
            if self._backend == "windows":
                import msvcrt
                handle.seek(0)
                msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
            elif self._backend == "posix":
                import fcntl
                fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
        finally:
            handle.close()
            self._backend = None

    def __enter__(self) -> "ProcessLock":
        return self.acquire()

    def __exit__(self, *_: object) -> None:
        self.release()
