"""Контроль целостности: детектор подмены, который не блокирует работу."""

from __future__ import annotations

from core import integrity
from core.db import Database


def _cycle(path):
    """Один штатный запуск и выключение; возвращает состояние проверки."""
    db = Database(path)
    state = integrity.verify_integrity(db)
    db.migrate()
    integrity.record_integrity(db)
    return state


def test_first_run_is_ok_and_hash_file_matches_sha256(tmp_path):
    state = _cycle(tmp_path / "holder.db")
    assert state.ok
    assert (tmp_path / "holder.db.integrity").exists()
    import hashlib
    assert integrity.hash_file(tmp_path / "holder.db") == hashlib.sha256(
        (tmp_path / "holder.db").read_bytes()).hexdigest()


def test_normal_restart_has_no_banner(tmp_path):
    path = tmp_path / "holder.db"
    _cycle(path)
    db = Database(path)
    state = integrity.verify_integrity(db)
    assert state.ok and not integrity.banner_visible(db, state)
    db.close()


def test_tampering_shows_banner_and_ack_hides_it(tmp_path):
    path = tmp_path / "holder.db"
    _cycle(path)
    with open(path, "ab") as handle:
        handle.write(b"tampered")
    db = Database(path)
    state = integrity.verify_integrity(db)
    assert not state.ok and integrity.banner_visible(db, state)
    integrity.acknowledge(db, state)
    assert not integrity.banner_visible(db, state)
    db.close()


def test_rollback_to_previous_hash_is_silent(tmp_path):
    path = tmp_path / "holder.db"
    _cycle(path)
    first = path.read_bytes()
    db = Database(path)
    db.migrate()
    db.conn.execute("INSERT INTO settings(key, value) VALUES ('x', '1')")
    integrity.record_integrity(db)
    path.write_bytes(first)  # откат файла к состоянию прошлого выключения
    db = Database(path)
    assert integrity.verify_integrity(db).ok
    db.close()


def test_broken_sidecar_never_blocks(tmp_path):
    path = tmp_path / "holder.db"
    _cycle(path)
    (tmp_path / "holder.db.integrity").write_text("{не json", encoding="utf-8")
    db = Database(path)
    state = integrity.verify_integrity(db)
    assert state.ok
    integrity.record_integrity(db)  # и выключение не падает
    assert integrity.hash_file(path)


def test_unclean_shutdown_does_not_show_banner(tmp_path):
    path = tmp_path / "holder.db"
    db = Database(path)
    db.migrate()
    integrity.mark_running(db)  # панель работает
    db = Database(path)
    db.conn.execute("INSERT INTO settings(key, value) VALUES ('x', '1')")
    db.close()  # процесс убили: record_integrity не вызывался
    db = Database(path)
    state = integrity.verify_integrity(db)
    assert state.ok and not integrity.banner_visible(db, state)
    db.close()


def test_clean_shutdown_clears_dirty_flag(tmp_path):
    path = tmp_path / "holder.db"
    db = Database(path)
    db.migrate()
    integrity.mark_running(db)
    integrity.record_integrity(db)
    assert integrity._read(db).get(integrity.DIRTY) == "0"
