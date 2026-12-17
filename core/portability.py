"""Экспорт, импорт и слияние панели: архивы `.holder`.

Формат: `HLDR` + версия (1 байт) + nonce (12) + AES-GCM(ZIP) с тегом в конце.
Шифрование делает `Vault` тем же ключом, что и сессии аккаунтов: защита это
ключ хранилища, а не секретность формата. AAD один на формат (`HLDR\x01`).

Внутри ZIP: `holder.db` (согласованный снимок), `avatars/<id>.jpg`, `meta.json`.

Импорт ничего не меняет в рабочей базе, пока слияние во временной копии не
прошло проверки. Перед заменой делается `holder.db.bak`.
"""

from __future__ import annotations

import io
import json
import os
import shutil
import sqlite3
import tempfile
import time
import zipfile
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from core import integrity
from core import accounts as account_repo
from core.account_proxies import MODE_ACCOUNT, proxy_aad
from core.crypto import Vault, session_aad
from core.db import Database
from core.errors import ArchiveError, VaultError
from core.events import log_event
from core.version import APP_VERSION, TDATA_PARSER_VERSION

MAGIC = b"HLDR"
FORMAT = 1
AAD = "HLDR\x01"
MAX_UNPACKED = 600 * 1024 * 1024
VISUAL_SETTINGS = ("accounts_view",)
MSG_NOT_ARCHIVE = "Это не архив Держателя или файл повреждён"
MSG_NEWER = "Архив новее панели, обновите приложение"
MSG_WRONG_KEY = "Не подходит пароль хранилища или архив из другого хранилища"


@dataclass(frozen=True)
class ExportResult:
    """Что получилось при экспорте."""

    path: Path
    size: int
    accounts: int
    folders: int
    avatars: int


POLICIES = ("skip", "overwrite", "copies")


@dataclass(frozen=True)
class ImportResult:
    """Итог слияния для окна результата."""

    added_accounts: int
    skipped_accounts: int
    added_folders: int
    avatars_copied: int
    overwritten: int = 0
    copied: int = 0
    warnings: tuple[str, ...] = ()


@dataclass(frozen=True)
class ArchiveInfo:
    """Что внутри архива до слияния: сколько аккаунтов и какие конфликтуют с текущими.

    Attributes:
        accounts: Живых аккаунтов в архиве.
        conflicts: Подписи аккаунтов, чей номер или Telegram-id уже есть в панели.
        schema_version: Версия схемы базы в архиве (номер последней миграции).
        warnings: Предупреждения, например о несовпадении версий схемы.
    """

    accounts: int
    conflicts: tuple[str, ...]
    schema_version: int
    warnings: tuple[str, ...]


def schema_version(conn: sqlite3.Connection) -> int:
    """Номер последней применённой миграции (по таблице schema_migrations)."""
    try:
        names = [row[0] for row in conn.execute("SELECT name FROM schema_migrations")]
    except sqlite3.DatabaseError:
        return 0
    return max((int(n.split("_", 1)[0]) for n in names if n.split("_", 1)[0].isdigit()), default=0)


def encrypt_archive(vault: Vault, data: bytes) -> bytes:
    """Упаковать ZIP в защищённый файл `.holder`."""
    return MAGIC + vault.encrypt(data, AAD)


def decrypt_archive(vault: Vault, blob: bytes) -> bytes:
    """Проверить заголовок и расшифровать ZIP.

    Raises:
        ArchiveError: Не наш файл, версия новее или не подошёл ключ.
    """
    if len(blob) < 5 + 12 + 16 or not blob.startswith(MAGIC):
        raise ArchiveError(MSG_NOT_ARCHIVE)
    if blob[4] != FORMAT:
        raise ArchiveError(MSG_NEWER)
    try:
        return vault.decrypt(blob[4:], AAD)
    except VaultError:
        raise ArchiveError(MSG_WRONG_KEY) from None


def data_root(db: Database) -> Path:
    """Корень приложения: для `<root>/Database/holder.db` это `<root>`, иначе каталог базы."""
    parent = db.path.parent
    return parent.parent if parent.name.lower() == "database" else parent


def exports_dir(db: Database) -> Path:
    """`<root>/Files`: готовые архивы, разложенные по типам экспорта."""
    return data_root(db) / "Files"


EXPORT_SUBDIRS: dict[str, tuple[str, ...]] = {
    "panel": ("Panel",),
    "tdata": ("Accounts", "tdata"),
    "telethon": ("Accounts", "telethon"),
    "convertor": ("Accounts", "convertor"),
    "logs": ("Logs",),
    "diagnostics": ("Diagnostics",),
}


def export_kind_dir(db: Database, kind: str) -> Path:
    """Каталог экспорта по типу: `Files/Panel`, `Files/Accounts/tdata` и так далее."""
    key = kind.split(":", 1)[0]
    if key.startswith("tgconvertor"):
        key = "convertor"
    parts = EXPORT_SUBDIRS.get(key, ("Other",))
    return exports_dir(db).joinpath(*parts)


def imports_dir(db: Database) -> Path:
    """`<root>/imports`: временные загрузки для импорта."""
    return data_root(db) / "imports"


def _migrate_flat_exports(db: Database) -> None:
    """Старые `.holder` из корня `exports/` перенести в `Files/Panel/`."""
    legacy = data_root(db) / "exports"
    if not legacy.is_dir():
        return
    target = export_kind_dir(db, "panel")
    for path in legacy.glob("*.holder"):
        try:
            target.mkdir(parents=True, exist_ok=True)
            path.replace(target / path.name)
        except OSError:
            continue


def list_exports(db: Database) -> list[dict[str, Any]]:
    """Готовые архивы панели (`.holder`): имя, размер, время изменения; новые сверху."""
    _migrate_flat_exports(db)
    folder = export_kind_dir(db, "panel")
    if not folder.is_dir():
        return []
    items = []
    for path in folder.glob("*.holder"):
        stat = path.stat()
        items.append({"name": path.name, "size": stat.st_size,
                      "at": datetime.fromtimestamp(stat.st_mtime, timezone.utc)})
    return sorted(items, key=lambda i: i["name"], reverse=True)


def saved_path_header(path: Path) -> dict[str, str]:
    """Заголовок `X-Holder-Saved-Path` — только для ASCII-путей (иначе HTTP-заголовок не кодируется)."""
    text = str(path)
    try:
        text.encode("ascii")
    except UnicodeEncodeError:
        return {}
    return {"X-Holder-Saved-Path": text}


def panel_export_path(db: Database, name: str) -> Path | None:
    """Найти `.holder` по имени в `Files/Panel/` (только простое имя файла)."""
    if not name or "/" in name or "\\" in name or name in {".", ".."}:
        return None
    path = export_kind_dir(db, "panel") / name
    return path if path.is_file() else None


def _snapshot(db: Database, target: Path) -> None:
    """Согласованная копия базы через backup API (WAL уже сброшен)."""
    db.wal_checkpoint_truncate()
    dest = sqlite3.connect(target)
    try:
        db.conn.backup(dest)
    finally:
        dest.close()


def _count(conn: sqlite3.Connection, sql: str) -> int:
    return int(conn.execute(sql).fetchone()[0])


def export_panel(db: Database, vault: Vault, avatar_dir: Path) -> ExportResult:
    """Собрать зашифрованный архив панели в `Files/Panel/`.

    Неудавшийся экспорт не оставляет ни `.tmp`, ни битого `.holder`.

    Raises:
        ArchiveError: Экспорт не удался; причина в журнале.
    """
    _migrate_flat_exports(db)
    folder = export_kind_dir(db, "panel")
    folder.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
    final = folder / f"holder-{stamp}.holder"
    tmp = final.with_suffix(".tmp")
    stage = "snapshot"
    try:
        with tempfile.TemporaryDirectory(dir=db.path.parent) as work:
            snap = Path(work) / "holder.db"
            _snapshot(db, snap)
            stage = "zip"
            avatars = sorted(p for p in Path(avatar_dir).glob("*.jpg") if p.is_file())
            listing = [
                {"id": int(r["id"]), "phone": r["phone"], "username": r["username"], "name": r["custom_name"]}
                for r in db.conn.execute(
                    "SELECT id, phone, username, custom_name FROM accounts WHERE deleted_at IS NULL ORDER BY id")
            ]
            meta = {
                "format": FORMAT, "app": "holder",
                "app_version": APP_VERSION,
                "tdata_parser_version": TDATA_PARSER_VERSION,
                "schema_version": schema_version(db.conn),
                "created_at": datetime.now(timezone.utc).isoformat(),
                "accounts": len(listing), "accounts_list": listing,
                "folders": _count(db.conn, "SELECT COUNT(*) FROM folders"),
                "avatars": len(avatars),
            }
            buffer = io.BytesIO()
            with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
                archive.write(snap, "holder.db")
                for path in avatars:
                    archive.write(path, f"avatars/{path.name}")
                archive.writestr("manifest.json", json.dumps(meta, ensure_ascii=False))
        stage = "write"
        tmp.write_bytes(encrypt_archive(vault, buffer.getvalue()))
        os.replace(tmp, final)
    except Exception:
        tmp.unlink(missing_ok=True)
        _log(db, "warn", "panel_export_failed", stage=stage)
        raise ArchiveError("Экспорт не удался, подробности в журнале") from None
    size = final.stat().st_size
    _log(db, "info", "panel_exported", file=final.name, bytes=size)
    return ExportResult(final, size, meta["accounts"], meta["folders"], meta["avatars"])


def _log(db: Database, level: str, event: str, **meta: Any) -> None:
    """Запись в журнал, не мешающая основному потоку."""
    try:
        log_event(db.conn, level, event, **meta)
    except Exception:  # noqa: BLE001
        pass


def _open_archive(inner: bytes, work: Path) -> tuple[Path, set[str], dict]:
    """Безопасно распаковать нужные файлы; вернуть путь к БД и имена аватаров."""
    try:
        archive = zipfile.ZipFile(io.BytesIO(inner))
    except zipfile.BadZipFile:
        raise ArchiveError(MSG_NOT_ARCHIVE) from None
    infos = archive.infolist()
    if sum(i.file_size for i in infos) > MAX_UNPACKED:
        raise ArchiveError("Архив слишком большой после распаковки")
    names = {i.filename for i in infos}
    manifest_name = "manifest.json" if "manifest.json" in names else "meta.json"
    if "holder.db" not in names or manifest_name not in names:
        raise ArchiveError(MSG_NOT_ARCHIVE)
    try:
        meta = json.loads(archive.read(manifest_name))
    except ValueError:
        raise ArchiveError(MSG_NOT_ARCHIVE) from None
    if meta.get("format") != FORMAT:
        raise ArchiveError(MSG_NEWER)
    incoming = work / "incoming.db"
    incoming.write_bytes(archive.read("holder.db"))
    avatars = work / "avatars_in"
    avatars.mkdir()
    found: set[str] = set()
    for info in infos:
        name = info.filename
        if name.startswith("avatars/") and name.endswith(".jpg"):
            base = Path(name).name
            if base == name[len("avatars/"):] and base.replace(".jpg", "").isdigit():
                (avatars / base).write_bytes(archive.read(name))
                found.add(base)
    return incoming, found, meta


def _check_incoming(path: Path) -> sqlite3.Connection:
    """Открыть чужую БД только для чтения и проверить, что это наша база."""
    conn = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    try:
        conn.row_factory = sqlite3.Row
        if conn.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
            raise ArchiveError("База внутри архива повреждена")
        tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if not {"accounts", "folders", "settings"} <= tables:
            raise ArchiveError(MSG_NOT_ARCHIVE)
    except sqlite3.DatabaseError:
        conn.close()
        raise ArchiveError("База внутри архива повреждена") from None
    except ArchiveError:
        # Windows держит файл открытым, пока соединение живо: без close
        # временный каталог не удаляется и исходная ошибка теряется.
        conn.close()
        raise
    return conn


def _columns(conn: sqlite3.Connection, table: str) -> list[str]:
    return [r["name"] for r in conn.execute(f"PRAGMA table_info({table})")]


def _conflict_id(merged: sqlite3.Connection, phone: str, tg: Any) -> int | None:
    """Id живого аккаунта панели с тем же номером или Telegram-id."""
    row = merged.execute("SELECT id FROM accounts WHERE phone = ? AND deleted_at IS NULL", (phone,)).fetchone()
    if row is None and tg is not None:
        row = merged.execute("SELECT id FROM accounts WHERE tg_user_id = ?", (tg,)).fetchone()
    return int(row[0]) if row else None


def _copy_phone(phone: str, taken: set[str]) -> str:
    """Номер для копии: исходный с пометкой `#copyN` (схема запрещает два живых аккаунта с одним номером)."""
    number = 1
    while f"{phone}#copy{number}" in taken:
        number += 1
    return f"{phone}#copy{number}"


def _merge_proxies(merged: sqlite3.Connection, src: sqlite3.Connection, vault: Vault,
                   old_account_id: int, new_account_id: int, mode: str,
                   selected: Any, replace: bool) -> None:
    """Перенести список прокси аккаунта, перешифровав секреты под новые id."""
    if "proxy_mode" not in _columns(merged, "accounts"):
        return
    src_cols = _columns(src, "account_proxies")
    if not src_cols:
        return
    rows = src.execute(
        "SELECT * FROM account_proxies WHERE account_id = ? ORDER BY position, id",
        (old_account_id,),
    ).fetchall()
    if replace and rows:
        merged.execute("UPDATE accounts SET proxy_id = NULL WHERE id = ?", (new_account_id,))
        merged.execute("DELETE FROM account_proxies WHERE account_id = ?", (new_account_id,))
    target_cols = _columns(merged, "account_proxies")
    fields = [
        c for c in src_cols
        if c not in ("id", "account_id", "secret_enc") and c in target_cols
    ]
    if not fields:
        return
    marks = ",".join("?" for _ in fields)
    id_map: dict[int, int] = {}
    for row in rows:
        cur = merged.execute(
            f"INSERT INTO account_proxies(account_id,{','.join(fields)}) VALUES (?,{marks})",
            [new_account_id] + [row[c] for c in fields],
        )
        proxy_id = int(cur.lastrowid or 0)
        raw = row["secret_enc"] if "secret_enc" in row.keys() else b""
        if raw:
            try:
                plain = vault.decrypt(raw, proxy_aad(int(row["id"])))
            except VaultError:
                raise ArchiveError(MSG_WRONG_KEY) from None
            merged.execute(
                "UPDATE account_proxies SET secret_enc = ? WHERE id = ?",
                (vault.encrypt(plain, proxy_aad(proxy_id)), proxy_id),
            )
        id_map[int(row["id"])] = proxy_id
    if mode == MODE_ACCOUNT and id_map:
        new_selected = id_map.get(int(selected)) if selected else None
        if new_selected is None:
            new_selected = next(iter(id_map.values()))
        merged.execute(
            "UPDATE accounts SET proxy_mode = 'account', proxy_id = ? WHERE id = ?",
            (new_selected, new_account_id),
        )
    else:
        merged.execute(
            "UPDATE accounts SET proxy_mode = 'panel', proxy_id = NULL WHERE id = ?",
            (new_account_id,),
        )


def _merge(merged: sqlite3.Connection, src: sqlite3.Connection, vault: Vault,
           avatar_dir: Path, have_avatars: set[str], policy: str = "skip",
           ) -> tuple[ImportResult, dict[int, int]]:
    """Влить аккаунты, папки и привязки из `src` в `merged` (в одной транзакции).

    Политика конфликтов (номер или Telegram-id уже есть в панели):
    `skip` оставляет текущий аккаунт, `overwrite` заменяет его данные и сессию
    данными из архива, `copies` добавляет архивный аккаунт новой записью.
    """
    merged_cols = _columns(merged, "accounts")
    managed_cols = {"device_profile_id", "device_profile_applied_at"}
    cols = [
        c for c in _columns(src, "accounts")
        if c in merged_cols and c not in ("id", "proxy_mode", "proxy_id")
        and c not in managed_cols
    ]
    keep_cols = {
        "phone", "tg_user_id", "deleted_at", "avatar_path", "created_at", "session_enc",
        *managed_cols,
    }
    update_cols = [c for c in cols if c not in keep_cols]
    phones = {r[0] for r in merged.execute("SELECT phone FROM accounts WHERE deleted_at IS NULL")}
    profile_map, added_profiles = _merge_profile_rows(merged, src)
    used_profiles = {
        int(r[0]) for r in merged.execute(
            "SELECT device_profile_id FROM accounts WHERE device_profile_id IS NOT NULL"
        )
    }
    now = time.time()
    id_map: dict[int, int] = {}
    skipped = overwritten = copied = 0
    copy_avatars: dict[int, int] = {}
    marks = ",".join("?" for _ in cols)

    def attach_profile(row: sqlite3.Row, new_id: int) -> None:
        """Привязать профиль из архива, только если он свободен в этой панели."""
        keys = row.keys()
        if "device_profile_id" not in keys or "device_profile_id" not in merged_cols:
            return
        raw = row["device_profile_id"]
        if raw is None:
            return
        mapped = profile_map.get(int(raw))
        if mapped is None or mapped in used_profiles:
            return
        state_row = merged.execute(
            "SELECT state FROM device_profiles WHERE id = ?", (mapped,)
        ).fetchone()
        if state_row is None or state_row["state"] == "disabled":
            return
        applied = None
        if mapped not in added_profiles and "device_profile_applied_at" in keys:
            applied = row["device_profile_applied_at"]
        merged.execute(
            "UPDATE accounts SET device_profile_id = ?, device_profile_applied_at = ? WHERE id = ?",
            (mapped, applied, new_id),
        )
        merged.execute(
            "UPDATE device_profiles SET state = 'assigned', updated_at = ? WHERE id = ?",
            (now, mapped),
        )
        merged.execute("DELETE FROM device_profile_reservations WHERE profile_id = ?", (mapped,))
        used_profiles.add(mapped)

    def reencrypt(row: sqlite3.Row, new_id: int) -> bytes | None:
        raw = row["session_enc"] if "session_enc" in row.keys() else None
        if not raw:
            return None
        try:
            plain = vault.decrypt(raw, session_aad(int(row["id"])))
        except VaultError:
            raise ArchiveError(MSG_WRONG_KEY) from None
        return vault.encrypt(plain, session_aad(new_id))

    def mark_avatar(row: sqlite3.Row, new_id: int) -> None:
        if f"{int(row['id'])}.jpg" in have_avatars:
            target = Path(avatar_dir) / f"{new_id}.jpg"
            merged.execute("UPDATE accounts SET avatar_path = ? WHERE id = ?", (str(target), new_id))
            copy_avatars[int(row["id"])] = new_id
        elif account_repo.is_fallback_avatar(row["avatar_path"]):
            # Заглушка «профиль недоступен» файла не имеет: сохраняем метку,
            # иначе после импорта аккаунт снова показывал бы пустое место.
            merged.execute(
                "UPDATE accounts SET avatar_path = ? WHERE id = ?",
                (account_repo.AVATAR_FALLBACK, new_id),
            )

    for row in src.execute("SELECT * FROM accounts WHERE deleted_at IS NULL ORDER BY id"):
        tg = row["tg_user_id"] if "tg_user_id" in row.keys() else None
        existing = _conflict_id(merged, row["phone"], tg)
        if existing is not None and policy == "skip":
            skipped += 1
            continue
        if existing is not None and policy == "overwrite":
            sets = ", ".join(f"{c} = ?" for c in update_cols)
            merged.execute(f"UPDATE accounts SET {sets} WHERE id = ?", [row[c] for c in update_cols] + [existing])
            blob = reencrypt(row, existing)
            if blob is not None:
                merged.execute("UPDATE accounts SET session_enc = ? WHERE id = ?", (blob, existing))
            if tg is not None and not merged.execute(
                    "SELECT 1 FROM accounts WHERE tg_user_id = ? AND id <> ?", (tg, existing)).fetchone():
                merged.execute("UPDATE accounts SET tg_user_id = ? WHERE id = ?", (tg, existing))
            mark_avatar(row, existing)
            _merge_proxies(
                merged, src, vault, int(row["id"]), existing,
                row["proxy_mode"] if "proxy_mode" in row.keys() else "panel",
                row["proxy_id"] if "proxy_id" in row.keys() else None,
                replace=True,
            )
            id_map[int(row["id"])] = existing
            overwritten += 1
            continue
        values = {c: row[c] for c in cols}
        is_copy = existing is not None  # политика copies
        if is_copy:
            values["phone"] = _copy_phone(row["phone"], phones)
            values["tg_user_id"] = None
        values["avatar_path"] = None
        plain_present = bool(values.get("session_enc"))
        cur = merged.execute(
            f"INSERT INTO accounts({','.join(cols)}) VALUES ({marks})", [values[c] for c in cols])
        new_id = int(cur.lastrowid or 0)
        if plain_present:
            merged.execute("UPDATE accounts SET session_enc = ? WHERE id = ?", (reencrypt(row, new_id), new_id))
        mark_avatar(row, new_id)
        attach_profile(row, new_id)
        _merge_proxies(
            merged, src, vault, int(row["id"]), new_id,
            row["proxy_mode"] if "proxy_mode" in row.keys() else "panel",
            row["proxy_id"] if "proxy_id" in row.keys() else None,
            replace=False,
        )
        id_map[int(row["id"])] = new_id
        phones.add(values["phone"])
        copied += 1 if is_copy else 0
    added_folders, fmap = _merge_folders(merged, src)
    for link in src.execute("SELECT account_id, folder_id FROM account_folders"):
        acc, fol = id_map.get(int(link["account_id"])), fmap.get(int(link["folder_id"]))
        if acc is None or fol is None:
            continue
        if policy == "overwrite":
            merged.execute("DELETE FROM account_folders WHERE account_id = ?", (acc,))
        merged.execute("INSERT OR IGNORE INTO account_folders(account_id, folder_id) VALUES (?, ?)", (acc, fol))
    for key in VISUAL_SETTINGS:
        row = src.execute("SELECT value FROM settings WHERE key = ?", (key,)).fetchone()
        if row is not None:
            merged.execute("INSERT OR IGNORE INTO settings(key, value) VALUES (?, ?)", (key, row["value"]))
    added = len(id_map) - overwritten
    return (ImportResult(added, skipped, added_folders, len(copy_avatars), overwritten, copied), copy_avatars)


def _merge_profile_rows(merged: sqlite3.Connection, src: sqlite3.Connection) -> tuple[dict[int, int], set[int]]:
    """Перенести профили устройств по fingerprint; вернуть карту id и новые id."""
    merged_cols = _columns(merged, "device_profiles")
    src_cols = _columns(src, "device_profiles")
    if not merged_cols or not src_cols:
        return {}, set()
    merged_set = set(merged_cols)
    fields = [c for c in src_cols if c in merged_set and c not in ("id", "state", "updated_at")]
    mapping: dict[int, int] = {}
    added: set[int] = set()
    known = {
        str(r["fingerprint"]): int(r["id"])
        for r in merged.execute("SELECT id, fingerprint FROM device_profiles")
    }
    now = time.time()
    for row in src.execute("SELECT * FROM device_profiles ORDER BY id"):
        fp = str(row["fingerprint"])
        if fp in known:
            mapping[int(row["id"])] = known[fp]
            continue
        vals = [row[c] for c in fields]
        cur = merged.execute(
            f"INSERT INTO device_profiles({','.join(fields)}, state, updated_at) "
            f"VALUES ({','.join('?' for _ in fields)}, 'free', ?)",
            vals + [now],
        )
        new_id = int(cur.lastrowid or 0)
        known[fp] = new_id
        mapping[int(row["id"])] = new_id
        added.add(new_id)
    return mapping, added


def _merge_folders(merged: sqlite3.Connection, src: sqlite3.Connection) -> tuple[int, dict[int, int]]:
    """Папки по пути от корня: существующие переиспользуются, недостающие создаются."""
    rows = {int(r["id"]): r for r in src.execute("SELECT * FROM folders")}
    have_emoji = "emoji" in _columns(merged, "folders") and "emoji" in _columns(src, "folders")
    existing = {(r["parent_id"], r["name"]): int(r["id"]) for r in merged.execute("SELECT id, parent_id, name FROM folders")}
    fmap: dict[int, int] = {}
    added = 0

    def resolve(old: int, depth: int = 0) -> int | None:
        nonlocal added
        if old in fmap:
            return fmap[old]
        row = rows.get(old)
        if row is None or depth > 32:
            return None
        parent = row["parent_id"]
        new_parent = resolve(int(parent), depth + 1) if parent is not None else None
        if parent is not None and new_parent is None:
            return None
        key = (new_parent, row["name"])
        if key not in existing:
            fields = ["parent_id", "name", "position"] + (["emoji"] if have_emoji else [])
            vals = [new_parent, row["name"], row["position"]] + ([row["emoji"]] if have_emoji else [])
            cur = merged.execute(
                f"INSERT INTO folders({','.join(fields)}) VALUES ({','.join('?' for _ in fields)})", vals)
            existing[key] = int(cur.lastrowid or 0)
            added += 1
        fmap[old] = existing[key]
        return fmap[old]

    for old in rows:
        resolve(old)
    return added, fmap


def _version_warnings(manifest: dict, current: int) -> tuple[str, ...]:
    """Предупреждение, если версия схемы в архиве не совпадает с версией панели."""
    theirs = manifest.get("schema_version")
    if theirs is None:
        return ("В архиве не указана версия схемы базы (архив из прежней версии панели).",)
    if int(theirs) != current:
        side = "новее" if int(theirs) > current else "старее"
        return (f"Версия схемы архива ({theirs}) {side} версии панели ({current}). "
                "Перенесены только поля, известные этой панели.",)
    return ()


def inspect_archive(db: Database, vault: Vault, blob: bytes) -> ArchiveInfo:
    """Расшифровать архив и найти конфликты с текущими аккаунтами, ничего не меняя.

    Raises:
        ArchiveError: Архив не принят (чужой файл, версия новее, чужой ключ, повреждён).
    """
    inner = decrypt_archive(vault, blob)
    with tempfile.TemporaryDirectory(dir=db.path.parent) as tmp:
        incoming, _, manifest = _open_archive(inner, Path(tmp))
        src = _check_incoming(incoming)
        try:
            rows = src.execute("SELECT * FROM accounts WHERE deleted_at IS NULL ORDER BY id").fetchall()
            conflicts = []
            for row in rows:
                tg = row["tg_user_id"] if "tg_user_id" in row.keys() else None
                if _conflict_id(db.conn, row["phone"], tg) is not None:
                    label = (row["custom_name"] if "custom_name" in row.keys() else None) \
                        or (f"@{row['username']}" if row["username"] else None) \
                        or "+" + str(row["phone"]).lstrip("+")[:1] + " ••• " + str(row["phone"])[-4:]
                    conflicts.append(str(label))
        finally:
            src.close()
    return ArchiveInfo(len(rows), tuple(conflicts), int(manifest.get("schema_version") or 0),
                       _version_warnings(manifest, schema_version(db.conn)))


def import_panel(db: Database, vault: Vault, avatar_dir: Path, blob: bytes,
                 policy: str = "skip") -> ImportResult:
    """Влить архив в рабочую панель с резервной копией и откатом.

    Рабочая база заменяется только после успешной проверки результата. Все
    текущие записи сохраняются: чужие аккаунты с тем же номером пропускаются.

    Raises:
        ArchiveError: Архив не принят или слияние не удалось; рабочая база цела.
    """
    if policy not in POLICIES:
        raise ArchiveError("Неизвестная политика конфликтов")
    inner = decrypt_archive(vault, blob)
    backup = db.path.with_name(db.path.name + ".bak")
    swapped = False
    avatar_backup: dict[Path, bytes | None] = {}
    try:
        with tempfile.TemporaryDirectory(dir=db.path.parent) as tmp:
            work = Path(tmp)
            incoming, have_avatars, manifest = _open_archive(inner, work)
            src = _check_incoming(incoming)
            _snapshot(db, backup)
            merged_path = work / "merged.db"
            shutil.copyfile(backup, merged_path)
            part = Database(merged_path)
            part.migrate()
            try:
                with part.transaction() as tx:
                    result, copy = _merge(tx, src, vault, avatar_dir, have_avatars, policy)
                if part.conn.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
                    raise ArchiveError("Проверка базы после слияния не пройдена")
                part.conn.execute("PRAGMA journal_mode = DELETE")
            finally:
                part.close()
                src.close()
            db.close()
            for suffix in ("-wal", "-shm"):
                db.path.with_name(db.path.name + suffix).unlink(missing_ok=True)
            os.replace(merged_path, db.path)
            swapped = True
            Path(avatar_dir).mkdir(parents=True, exist_ok=True)
            for old, new in copy.items():
                target = Path(avatar_dir) / f"{new}.jpg"
                avatar_backup[target] = target.read_bytes() if target.exists() else None
                shutil.copyfile(work / "avatars_in" / f"{old}.jpg", target)
        db.conn.execute("SELECT 1 FROM accounts LIMIT 1")
        integrity.mark_running(db)
        warnings = _version_warnings(manifest, schema_version(db.conn))
        _log(db, "info", "panel_imported", added=result.added_accounts, skipped=result.skipped_accounts,
             overwritten=result.overwritten, copies=result.copied, folders=result.added_folders, policy=policy)
        return ImportResult(result.added_accounts, result.skipped_accounts, result.added_folders,
                            result.avatars_copied, result.overwritten, result.copied, warnings)
    except ArchiveError:
        _restore_avatars(avatar_backup)
        _restore(db, backup, swapped)
        raise
    except Exception as exc:
        _restore_avatars(avatar_backup)
        _restore(db, backup, swapped)
        _log(db, "error", "panel_import_failed", error=f"{type(exc).__name__}: {exc}"[:300])
        raise ArchiveError("Импорт не удался, текущая база не изменена; подробности в журнале") from None


def _restore_avatars(saved: dict[Path, bytes | None]) -> None:
    """Вернуть аватары, перезаписанные до сбоя импорта."""
    for path, blob in saved.items():
        try:
            if blob is None:
                path.unlink(missing_ok=True)
            else:
                path.write_bytes(blob)
        except OSError:
            pass


def _restore(db: Database, backup: Path, swapped: bool) -> None:
    """Вернуть рабочую базу из копии, если файл уже успели заменить."""
    if swapped and backup.exists():
        db.close()
        for suffix in ("-wal", "-shm"):
            db.path.with_name(db.path.name + suffix).unlink(missing_ok=True)
        shutil.copyfile(backup, db.path)
    integrity.mark_running(db)
