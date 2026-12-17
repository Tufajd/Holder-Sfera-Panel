from __future__ import annotations

import os

import pytest

from core.process_lock import AlreadyRunningError, ProcessLock


def test_process_lock_rejects_second_holder_for_same_database(tmp_path):
    database = tmp_path / "holder.db"
    first = ProcessLock(database).acquire()
    try:
        with pytest.raises(AlreadyRunningError):
            ProcessLock(database).acquire()
    finally:
        first.release()


def test_process_lock_released_and_reacquirable(tmp_path):
    database = tmp_path / "holder.db"
    first = ProcessLock(database).acquire()
    first.release()
    second = ProcessLock(database).acquire()
    second.release()


def test_process_lock_is_scoped_to_database_path(tmp_path):
    first = ProcessLock(tmp_path / "one.db").acquire()
    second = ProcessLock(tmp_path / "two.db").acquire()
    first.release()
    second.release()


@pytest.mark.skipif(os.name == "nt", reason="HOME-семантика Termux/POSIX, на Windows лок хранится в LOCALAPPDATA")
def test_process_lock_is_stored_outside_android_shared_database_directory(tmp_path, monkeypatch):
    private_home = tmp_path / "termux-home"
    private_home.mkdir()
    shared_storage = tmp_path / "storage" / "emulated" / "0" / "holder" / "database"
    shared_storage.mkdir(parents=True)
    monkeypatch.setenv("HOME", str(private_home))

    lock = ProcessLock(shared_storage / "holder.db")

    assert lock.path.is_relative_to(private_home)
    assert not lock.path.is_relative_to(shared_storage)


def test_process_lock_uses_same_path_for_same_database_from_different_projects(tmp_path, monkeypatch):
    private_home = tmp_path / "termux-home"
    private_home.mkdir()
    monkeypatch.setenv("HOME", str(private_home))
    database = tmp_path / "shared" / "holder.db"

    first = ProcessLock(database)
    second = ProcessLock(database.parent / ".." / "shared" / "holder.db")

    assert first.path == second.path
