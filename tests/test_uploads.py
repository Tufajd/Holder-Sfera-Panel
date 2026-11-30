"""Приём файла: имя, лимит размера и уборка брошенных каталогов."""

from __future__ import annotations

import asyncio
import io
import os
import time
import uuid
from pathlib import Path

import pytest
from starlette.datastructures import UploadFile

from core.errors import SendError
from web.uploads import cleanup_orphans, safe_name, store_upload


def run(coro):
    """Выполнить корутину без pytest-asyncio."""
    return asyncio.run(coro)


def upload_of(body: bytes, name: str = "note.txt") -> UploadFile:
    return UploadFile(file=io.BytesIO(body), filename=name)


def test_safe_name_strips_paths_and_bad_chars():
    assert safe_name("../../etc/passwd") == "passwd"
    assert safe_name(r"C:\temp\фото 1.jpg") == "фото 1.jpg"
    assert safe_name('a<b>c:"d".txt') == "a_b_c__d_.txt"
    assert safe_name(None) == "file"
    assert safe_name("   ") == "file"


def test_store_upload_writes_file(tmp_path):
    root = tmp_path / "uploads"

    stored = run(store_upload(upload_of(b"hello", "note.txt"), root, 1024))

    assert stored.name == "note.txt"
    assert stored.size == 5
    assert stored.path.read_bytes() == b"hello"
    assert stored.path.parent.parent == root
    assert stored.path.parent.name.startswith("holder-")


def test_store_upload_rejects_oversize(tmp_path):
    root = tmp_path / "uploads"

    with pytest.raises(SendError, match="больше"):
        run(store_upload(upload_of(b"x" * 64), root, 10))

    assert list(root.iterdir()) == []


def test_store_upload_rejects_empty(tmp_path):
    root = tmp_path / "uploads"

    with pytest.raises(SendError, match="пустой"):
        run(store_upload(upload_of(b"", "empty.txt"), root, 1024))

    assert list(root.iterdir()) == []


def test_cleanup_orphans_only_removes_old(tmp_path):
    root = tmp_path / "uploads"
    old = root / f"holder-{uuid.uuid4().hex}"
    fresh = root / f"holder-{uuid.uuid4().hex}"
    old.mkdir(parents=True)
    fresh.mkdir(parents=True)
    (old / "a.txt").write_text("a")
    (fresh / "b.txt").write_text("b")
    aged = time.time() - 7200
    os.utime(old, (aged, aged))

    removed = cleanup_orphans(root, max_age=3600)

    assert removed == 1
    assert not old.exists()
    assert (fresh / "b.txt").exists()


def test_cleanup_orphans_missing_root(tmp_path):
    assert cleanup_orphans(Path(tmp_path) / "nope") == 0
