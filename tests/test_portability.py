"""Экспорт, импорт и слияние панели (.holder)."""

from __future__ import annotations

import io
import json
import sqlite3
import zipfile

import pytest

from core import accounts as repo
from core import account_proxies as proxy_repo
from core import assignments as assignment_repo
from core import device_profiles as profile_repo
from core import folders as folder_repo
from core import integrity
from core import portability as pt
from core.crypto import Vault, new_salt
from core.db import Database, get_setting, set_setting
from core.errors import ArchiveError


def _account(db, vault, phone, tg, username="u"):
    account_id = repo.create_account(db, phone)
    repo.mark_ready(db, account_id, vault, session=f"session-{phone}", dc_id=2,
                    profile={"id": tg, "username": username, "first_name": "N", "last_name": None})
    return account_id


def _other_panel(tmp_path, vault, name="other"):
    folder = tmp_path / name
    folder.mkdir()
    return Database(folder / "holder.db"), folder / "avatars"


def _export(db, vault, avatars):
    return pt.export_panel(db, vault, avatars).path.read_bytes()


def test_roundtrip_empty_and_filled(tmp_path, vault):
    src, src_av = _other_panel(tmp_path, vault, "src")
    src.migrate()
    empty = pt.export_panel(src, vault, src_av)
    assert empty.accounts == 0 and empty.path.name.endswith(".holder")
    first = _account(src, vault, "+79990000011", 501)
    folder = folder_repo.create_folder(src, "Работа")
    sub = folder_repo.create_folder(src, "Клиенты", folder)
    assignment_repo.assign(src, first, sub)
    src_av.mkdir()
    (src_av / f"{first}.jpg").write_bytes(b"jpeg")
    set_setting(src.conn, "accounts_view", "cards")
    blob = _export(src, vault, src_av)

    dst, dst_av = _other_panel(tmp_path, vault, "dst")
    dst.migrate()
    set_setting(dst.conn, "net_mode", "direct")
    done = pt.import_panel(dst, vault, dst_av, blob)

    assert (done.added_accounts, done.skipped_accounts, done.added_folders, done.avatars_copied) == (1, 0, 2, 1)
    row = repo.list_accounts(dst.conn)[0]
    assert row["phone"] == "+79990000011"
    assert repo.load_session(dst.conn, row["id"], vault) == "session-+79990000011"  # id сменился, сессия читается
    assert assignment_repo.folders_by_account(dst.conn)[row["id"]][0]["name"] == "Клиенты"
    assert (dst_av / f"{row['id']}.jpg").read_bytes() == b"jpeg"
    assert row["avatar_path"] == str(dst_av / f"{row['id']}.jpg")
    assert get_setting(dst.conn, "accounts_view") == "cards"
    assert get_setting(dst.conn, "net_mode") == "direct"  # сетевые настройки не тронуты
    assert dst.path.with_name("holder.db.bak").exists()


def test_phone_conflict_keeps_existing_and_adds_new(tmp_path, vault):
    src, src_av = _other_panel(tmp_path, vault, "src")
    src.migrate()
    _account(src, vault, "+79990000012", 601, "from_src")
    _account(src, vault, "+79990000013", 602)
    _account(src, vault, "+79990000014", 603)
    blob = _export(src, vault, src_av)
    dst, dst_av = _other_panel(tmp_path, vault, "dst")
    dst.migrate()
    _account(dst, vault, "+79990000012", 701, "mine")
    done = pt.import_panel(dst, vault, dst_av, blob)
    assert (done.added_accounts, done.skipped_accounts) == (2, 1)
    mine = [r for r in repo.list_accounts(dst.conn) if r["phone"] == "+79990000012"][0]
    assert mine["username"] == "mine"  # исходное устройство побеждает


def test_missing_avatar_in_archive_clears_path(tmp_path, vault):
    src, src_av = _other_panel(tmp_path, vault, "src")
    src.migrate()
    acc = _account(src, vault, "+79990000015", 801)
    src.conn.execute("UPDATE accounts SET avatar_path = '/nowhere.jpg' WHERE id = ?", (acc,))
    blob = _export(src, vault, src_av)
    dst, dst_av = _other_panel(tmp_path, vault, "dst")
    dst.migrate()
    done = pt.import_panel(dst, vault, dst_av, blob)
    assert done.avatars_copied == 0
    assert repo.list_accounts(dst.conn)[0]["avatar_path"] is None


def test_fallback_avatar_survives_import(tmp_path, vault):
    src, src_av = _other_panel(tmp_path, vault, "src")
    src.migrate()
    acc = _account(src, vault, "+79990000016", 802)
    repo.set_avatar_fallback(src.conn, acc)
    blob = _export(src, vault, src_av)
    dst, dst_av = _other_panel(tmp_path, vault, "dst")
    dst.migrate()
    done = pt.import_panel(dst, vault, dst_av, blob)
    assert done.added_accounts == 1
    assert repo.is_fallback_avatar(repo.list_accounts(dst.conn)[0]["avatar_path"])


def test_foreign_key_wrong_password_and_garbage_leave_db_untouched(tmp_path, vault):
    src, src_av = _other_panel(tmp_path, vault, "src")
    src.migrate()
    _account(src, vault, "+79990000016", 901)
    blob = _export(src, vault, src_av)
    dst, dst_av = _other_panel(tmp_path, vault, "dst")
    dst.migrate()
    before = len(repo.list_accounts(dst.conn))
    stranger = Vault.from_password("other", new_salt(), n=1024, r=8, p=1)
    with pytest.raises(ArchiveError, match="Не подходит пароль"):
        pt.import_panel(dst, stranger, dst_av, blob)
    with pytest.raises(ArchiveError, match="не архив Держателя"):
        pt.import_panel(dst, vault, dst_av, b"junk" * 20)
    newer = bytearray(blob); newer[4] = 2
    with pytest.raises(ArchiveError, match="новее панели"):
        pt.import_panel(dst, vault, dst_av, bytes(newer))
    assert len(repo.list_accounts(dst.conn)) == before


def test_broken_zip_and_wrong_format_rejected(tmp_path, vault):
    dst, dst_av = _other_panel(tmp_path, vault, "dst")
    dst.migrate()
    with pytest.raises(ArchiveError):
        pt.import_panel(dst, vault, dst_av, pt.encrypt_archive(vault, b"not a zip"))
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("holder.db", b"x"); z.writestr("meta.json", json.dumps({"format": 9}))
    with pytest.raises(ArchiveError, match="новее"):
        pt.import_panel(dst, vault, dst_av, pt.encrypt_archive(vault, buf.getvalue()))
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("holder.db", b"garbage"); z.writestr("meta.json", json.dumps({"format": 1}))
    with pytest.raises(ArchiveError, match="повреждена"):
        pt.import_panel(dst, vault, dst_av, pt.encrypt_archive(vault, buf.getvalue()))
    assert dst.conn.execute("SELECT COUNT(*) FROM accounts").fetchone()[0] == 0


def test_failed_export_leaves_no_files(tmp_path, vault, monkeypatch):
    db, av = _other_panel(tmp_path, vault, "src")
    db.migrate()
    monkeypatch.setattr(pt, "encrypt_archive", lambda *_: (_ for _ in ()).throw(RuntimeError("boom")))
    with pytest.raises(ArchiveError):
        pt.export_panel(db, vault, av)
    assert list(pt.export_kind_dir(db, "panel").glob("*")) == []
    assert db.conn.execute("SELECT COUNT(*) FROM logs WHERE event='panel_export_failed'").fetchone()[0] == 1


# --- политики конфликтов, manifest, версии ---------------------------


def _pair(tmp_path, vault):
    """Исходная панель с аккаунтом и целевая с тем же номером (конфликт)."""
    src, src_av = _other_panel(tmp_path, vault, "src")
    src.migrate()
    a = _account(src, vault, "+79990000020", 1001, "from_archive")
    repo.set_customization(src.conn, a, name="Из архива", emoji=None, tag="arch", color="#112233", note=None)
    folder = folder_repo.create_folder(src, "Архивная")
    assignment_repo.assign(src, a, folder)
    blob = _export(src, vault, src_av)
    dst, dst_av = _other_panel(tmp_path, vault, "dst")
    dst.migrate()
    mine = _account(dst, vault, "+79990000020", 2002, "mine")
    return blob, dst, dst_av, mine


def test_inspect_archive_lists_conflicts_without_changes(tmp_path, vault):
    blob, dst, _, _ = _pair(tmp_path, vault)
    info = pt.inspect_archive(dst, vault, blob)
    assert info.accounts == 1 and info.conflicts == ("Из архива",) and info.warnings == ()
    assert len(repo.list_accounts(dst.conn)) == 1


def test_policy_skip_keeps_existing(tmp_path, vault):
    blob, dst, dst_av, mine = _pair(tmp_path, vault)
    done = pt.import_panel(dst, vault, dst_av, blob, "skip")
    assert (done.added_accounts, done.skipped_accounts, done.overwritten, done.copied) == (0, 1, 0, 0)
    assert repo.get_account(dst.conn, mine)["username"] == "mine"


def test_policy_overwrite_replaces_data_and_session(tmp_path, vault):
    blob, dst, dst_av, mine = _pair(tmp_path, vault)
    done = pt.import_panel(dst, vault, dst_av, blob, "overwrite")
    assert (done.added_accounts, done.overwritten) == (0, 1)
    row = repo.get_account(dst.conn, mine)
    assert row["username"] == "from_archive" and row["custom_name"] == "Из архива" and row["tg_user_id"] == 1001
    assert repo.load_session(dst.conn, mine, vault) == "session-+79990000020"  # сессия из архива, id прежний
    assert assignment_repo.folders_by_account(dst.conn)[mine][0]["name"] == "Архивная"
    assert len(repo.list_accounts(dst.conn)) == 1


def test_policy_copies_adds_new_record_with_marked_phone(tmp_path, vault):
    blob, dst, dst_av, mine = _pair(tmp_path, vault)
    done = pt.import_panel(dst, vault, dst_av, blob, "copies")
    assert (done.added_accounts, done.copied, done.overwritten) == (1, 1, 0)
    rows = repo.list_accounts(dst.conn)
    assert len(rows) == 2
    copy = next(r for r in rows if int(r["id"]) != mine)
    assert copy["phone"] == "+79990000020#copy1" and copy["tg_user_id"] is None
    assert repo.load_session(dst.conn, copy["id"], vault) == "session-+79990000020"
    assert repo.get_account(dst.conn, mine)["username"] == "mine"
    again = pt.import_panel(dst, vault, dst_av, blob, "copies")  # повторная копия получает следующий номер
    assert any(r["phone"] == "+79990000020#copy2" for r in repo.list_accounts(dst.conn)) and again.copied == 1


def _profile(db, fingerprint: str, name: str = "Phone") -> int:
    with db.transaction() as tx:
        cur = tx.execute(
            """INSERT INTO device_profiles(
                   name, platform, device_model, system_version, app_version,
                   lang_code, system_lang_code, source, state, fingerprint,
                   created_at, updated_at
               ) VALUES (?, 'android', 'Pixel 7', 'Android 13', '10.15.0',
                         'ru', 'ru-RU', 'manual', 'free', ?, 1, 1)""",
            (name, fingerprint),
        )
        return int(cur.lastrowid)


def test_copies_with_device_profiles_does_not_hit_unique_index(tmp_path, vault):
    src, src_av = _other_panel(tmp_path, vault, "src")
    src.migrate()
    shared = _profile(src, "fp-shared")
    fresh = _profile(src, "fp-fresh", "Свежий")
    conflict_acc = _account(src, vault, "+79990000021", 3001, "from_archive")
    new_acc = _account(src, vault, "+79990000022", 3002, "brand_new")
    profile_repo.assign(src, shared, conflict_acc)
    profile_repo.assign(src, fresh, new_acc)
    blob = _export(src, vault, src_av)

    dst, dst_av = _other_panel(tmp_path, vault, "dst")
    dst.migrate()
    mine = _account(dst, vault, "+79990000021", 4001, "mine")
    mine_profile = _profile(dst, "fp-shared", "Мой")
    profile_repo.assign(dst, mine_profile, mine)

    done = pt.import_panel(dst, vault, dst_av, blob, "copies")
    assert (done.added_accounts, done.copied) == (2, 1)

    rows = {r["phone"]: r for r in repo.list_accounts(dst.conn)}
    assert repo.get_account(dst.conn, mine)["device_profile_id"] == mine_profile
    copy = rows["+79990000021#copy1"]
    assert copy["device_profile_id"] is None  # профиль уже занят, чужой не перехватываем
    added = rows["+79990000022"]
    mapped = _profile_row_src_to_dst(src, dst, fresh)
    assert added["device_profile_id"] == mapped
    state = dst.conn.execute("SELECT state FROM device_profiles WHERE id = ?", (mapped,)).fetchone()[0]
    assert state == "assigned"


def _profile_row_src_to_dst(src, dst, src_id: int) -> int:
    fp = src.conn.execute("SELECT fingerprint FROM device_profiles WHERE id = ?", (src_id,)).fetchone()[0]
    row = dst.conn.execute("SELECT id FROM device_profiles WHERE fingerprint = ?", (fp,)).fetchone()
    assert row is not None
    return int(row[0])


def test_unknown_policy_rejected_and_manifest_has_version_and_accounts(tmp_path, vault):
    blob, dst, dst_av, _ = _pair(tmp_path, vault)
    with pytest.raises(ArchiveError, match="политика"):
        pt.import_panel(dst, vault, dst_av, blob, "merge-all")
    inner = pt.decrypt_archive(vault, blob)
    with zipfile.ZipFile(io.BytesIO(inner)) as z:
        manifest = json.loads(z.read("manifest.json"))
    assert manifest["format"] == 1 and manifest["schema_version"] == pt.schema_version(dst.conn)
    assert manifest["accounts_list"][0]["phone"] == "+79990000020"


def test_schema_version_mismatch_is_a_warning_not_an_error(tmp_path, vault):
    blob, dst, dst_av, _ = _pair(tmp_path, vault)
    inner = pt.decrypt_archive(vault, blob)
    out = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(inner)) as zin, zipfile.ZipFile(out, "w") as zout:
        for item in zin.infolist():
            data = zin.read(item.filename)
            if item.filename == "manifest.json":
                meta = json.loads(data); meta["schema_version"] = 3; data = json.dumps(meta).encode()
            zout.writestr(item, data)
    older = pt.encrypt_archive(vault, out.getvalue())
    info = pt.inspect_archive(dst, vault, older)
    assert info.warnings and "старее" in info.warnings[0]
    done = pt.import_panel(dst, vault, dst_av, older, "skip")
    assert done.warnings and "(3)" in done.warnings[0]


def test_old_meta_json_archives_still_import(tmp_path, vault):
    blob, dst, dst_av, _ = _pair(tmp_path, vault)
    inner = pt.decrypt_archive(vault, blob)
    out = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(inner)) as zin, zipfile.ZipFile(out, "w") as zout:
        for item in zin.infolist():
            data = zin.read(item.filename)
            if item.filename == "manifest.json":
                legacy_meta = json.loads(data); legacy_meta.pop("schema_version", None); legacy_meta.pop("accounts_list", None)
                zout.writestr("meta.json", json.dumps(legacy_meta))
            else:
                zout.writestr(item.filename, data)
    legacy = pt.encrypt_archive(vault, out.getvalue())
    done = pt.import_panel(dst, vault, dst_av, legacy, "skip")
    assert done.skipped_accounts == 1 and done.warnings  # без schema_version: предупреждение


def test_account_proxies_move_and_secrets_are_reencrypted(tmp_path, vault):
    src, src_av = _other_panel(tmp_path, vault, "src")
    src.migrate()
    acc = _account(src, vault, "+79990000030", 3001)
    proxy_id = proxy_repo.add_proxy(
        src, vault, acc, proxy_repo.parse_spec("socks5", "1.2.3.4", 1080, "user", "pass")
    )
    proxy_repo.set_mode(src, acc, proxy_repo.MODE_ACCOUNT)
    src.conn.execute("UPDATE accounts SET proxy_id = ? WHERE id = ?", (proxy_id, acc))
    blob = _export(src, vault, src_av)

    dst, dst_av = _other_panel(tmp_path, vault, "dst")
    dst.migrate()
    pt.import_panel(dst, vault, dst_av, blob)
    row = repo.list_accounts(dst.conn)[0]
    rows = proxy_repo.list_rows(dst.conn, int(row["id"]))
    assert row["proxy_mode"] == proxy_repo.MODE_ACCOUNT
    assert len(rows) == 1 and rows[0]["host"] == "1.2.3.4"
    assert int(row["proxy_id"]) == int(rows[0]["id"])
    assert proxy_repo.credentials(vault, rows[0]) == ("pass", "")
    assert integrity.verify_integrity(Database(dst.path)).ok


def test_overwrite_replaces_account_proxies(tmp_path, vault):
    src, src_av = _other_panel(tmp_path, vault, "src")
    src.migrate()
    acc = _account(src, vault, "+79990000031", 3002)
    proxy_repo.add_proxy(src, vault, acc, proxy_repo.parse_spec("socks5", "5.6.7.8", 1080))
    proxy_repo.set_mode(src, acc, proxy_repo.MODE_ACCOUNT)
    blob = _export(src, vault, src_av)

    dst, dst_av = _other_panel(tmp_path, vault, "dst")
    dst.migrate()
    mine = _account(dst, vault, "+79990000031", 4002)
    old_id = proxy_repo.add_proxy(dst, vault, mine, proxy_repo.parse_spec("http", "9.9.9.9", 8080))
    proxy_repo.set_mode(dst, mine, proxy_repo.MODE_ACCOUNT)

    pt.import_panel(dst, vault, dst_av, blob, "overwrite")
    rows = proxy_repo.list_rows(dst.conn, mine)
    assert [row["host"] for row in rows] == ["5.6.7.8"]
    assert all(int(row["id"]) != old_id for row in rows)
