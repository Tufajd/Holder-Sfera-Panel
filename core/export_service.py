"""Фоновый экспорт аккаунтов: Telethon-пакет и TData, импорт пакета обратно."""

from __future__ import annotations

import asyncio
import io
import json
import shutil
import tempfile
import time
import uuid
import zipfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from core import accounts as repo
from core import export_jobs, runtime_settings
from core.config import Settings
from core.crypto import Vault, new_salt
from core.db import Database, get_setting, set_setting
from core.errors import ExportError, ImportSessionError, TDataConversionError
from core.export_validation import (
    validate_telethon_archive,
    validate_tdata_archive,
    validate_written_file,
    validate_zip,
)
from core.events import log_event
from core.tdata_write import account_from_session, write_archive
from core.telethon_import import TelethonImportService
from core.telethon_port import sqlite_session_from_string, string_session_from_sqlite
from core.converters import opentele2_adapter
from core.converters.bridge import WorkerError
from core.converters.tgconvertor_adapter import (
    convert_telethon_string,
    in_process_tgconvertor_version,
)

SECTION = "Экспорт аккаунтов"
PANEL_ID_KEY = "panel.id"
CRYPTO_AAD = "telethon-export"
KDF = {"n": 16384, "r": 8, "p": 1}
STAMP = "%Y%m%d-%H%M%S"


def _mask_phone(phone: str | None) -> str:
    digits = "".join(ch for ch in (phone or "") if ch.isdigit())
    return f"+{digits[:2]}***{digits[-2:]}" if len(digits) >= 6 else "+***"


def panel_id(conn) -> str:
    value = get_setting(conn, PANEL_ID_KEY)
    if not value:
        value = uuid.uuid4().hex
        set_setting(conn, PANEL_ID_KEY, value)
    return value


def _zip_directory(root: Path) -> bytes:
    """Упаковать каталог в ZIP с путями относительно корня."""
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        for path in sorted(root.rglob("*")):
            if path.is_file():
                archive.write(path, path.relative_to(root).as_posix())
    return buffer.getvalue()


class ExportService:
    """Создаёт архивы в фоне и импортирует Telethon-пакет обратно."""

    def __init__(
        self,
        db: Database,
        vault: Vault,
        settings: Settings,
        importer: TelethonImportService | None = None,
    ) -> None:
        self._db = db
        self._vault = vault
        self._settings = settings
        self._importer = importer
        self._tasks: dict[str, asyncio.Task[None]] = {}
        export_jobs.cleanup(db)

    @property
    def busy(self) -> bool:
        return any(not task.done() for task in self._tasks.values())

    async def shutdown(self) -> None:
        """Прервать фоновые экспорты и сохранить понятный статус прерывания."""
        tasks = [task for task in self._tasks.values() if not task.done()]
        for task in tasks:
            task.cancel()
        if tasks:
            _done, pending = await asyncio.wait(tasks, timeout=1.0)
            for task in pending:
                task.cancel()
            if pending:
                await asyncio.wait(pending, timeout=0.5)
        rows = self._db.conn.execute(
            "SELECT id FROM export_jobs WHERE status IN (?, ?)",
            (export_jobs.QUEUED, export_jobs.PROCESSING),
        ).fetchall()
        for row in rows:
            export_jobs.update(
                self._db, str(row["id"]), status=export_jobs.FAILED,
                message="Экспорт прерван при остановке Holder.",
                error_code="INTERRUPTED",
            )

    def status(self, job_id: str) -> dict[str, Any] | None:
        row = export_jobs.get(self._db.conn, job_id)
        return export_jobs.public(row) if row is not None else None

    def recent(self, limit: int = 20) -> list[dict[str, Any]]:
        return [export_jobs.public(row) for row in export_jobs.recent(self._db.conn, limit)]

    async def wait(self, job_id: str) -> dict[str, Any] | None:
        task = self._tasks.get(job_id)
        if task is not None:
            await task
        return self.status(job_id)

    def download(self, job_id: str) -> tuple[Path, str] | None:
        row = export_jobs.get(self._db.conn, job_id)
        if row is None or row["status"] != export_jobs.COMPLETED or not row["file_path"]:
            return None
        expires = float(row["expires_at"] or 0)
        if expires and expires <= time.time():
            export_jobs.cleanup(self._db)
            return None
        path = Path(str(row["file_path"]))
        if not path.is_file():
            return None
        if str(row["type"]).startswith("tgconvertor:"):
            suffix = str(row["type"]).replace(":", "-")
        else:
            suffix = "tdata" if row["type"] == "tdata" else "telethon"
        return path, f"holder-{suffix}-{job_id[:8]}.zip"

    # --- запуск ------------------------------------------------------

    async def start_telethon(
        self, account_ids: list[int], *, password: str | None = None, actor: str = "admin"
    ) -> str:
        job_id = export_jobs.create(self._db, "telethon", len(account_ids))
        self._spawn(job_id, self._run_telethon(job_id, account_ids, password, actor))
        return job_id

    async def start_tdata(
        self, account_ids: list[int], *, passcode: str | None = None,
        mode: str | None = None, engine: str = "native",
        adapter_python: Path | None = None, actor: str = "admin",
    ) -> str:
        chosen = mode or runtime_settings.tdata_export_mode(self._db.conn)
        if engine not in {"native", "opentele2"}:
            raise ExportError("EXPORT_FORMAT_UNSUPPORTED", "Неизвестный движок TData.")
        python: Path | None = None
        if engine == "opentele2":
            python = Path(adapter_python) if adapter_python is not None else None
            if python is None or not python.is_file():
                raise ExportError(
                    "EXPORT_ENGINE_UNAVAILABLE",
                    "OpenTele2 не установлен. Установите движок в «Эксперт хранилища».",
                )
        job_id = export_jobs.create(self._db, "tdata", len(account_ids))
        self._spawn(job_id, self._run_tdata(
            job_id, account_ids, passcode or "", chosen, actor, engine, python,
        ))
        return job_id

    async def start_converted(
        self, account_ids: list[int], *, target_format: str, adapter_python: Path | None,
        password: str | None = None, actor: str = "admin",
    ) -> str:
        if target_format not in {"pyrogram", "kurigram", "gramjs"}:
            raise ExportError("EXPORT_FORMAT_UNSUPPORTED", "Неподдерживаемый формат конвертации.")
        engine = Path(adapter_python) if adapter_python is not None else None
        if engine is not None and not engine.is_file():
            raise ExportError("EXPORT_ENGINE_UNAVAILABLE", "Адаптер TGConvertor не установлен.")
        if engine is None and in_process_tgconvertor_version() is None:
            raise ExportError("EXPORT_ENGINE_UNAVAILABLE", "Адаптер TGConvertor не установлен.")
        kind = f"tgconvertor:{target_format}"
        job_id = export_jobs.create(self._db, kind, len(account_ids))
        self._spawn(job_id, self._run_converted(
            job_id, account_ids, target_format, engine, password, actor
        ))
        return job_id

    def _spawn(self, job_id: str, coro) -> None:
        task = asyncio.create_task(coro)
        self._tasks[job_id] = task
        task.add_done_callback(lambda _: self._tasks.pop(job_id, None))

    # --- экспорт Telethon --------------------------------------------

    async def _run_telethon(
        self, job_id: str, account_ids: list[int], password: str | None, actor: str
    ) -> None:
        started = time.monotonic()
        export_jobs.update(self._db, job_id, status=export_jobs.PROCESSING,
                           message="Собираем сессии...")
        try:
            rows = self._rows(account_ids)
            if not rows:
                raise ExportError("EXPORT_SOURCE_INVALID", "Нет доступных аккаунтов.", stage="source")

            # Все обращения к SQLite и Vault выполняются в основном event loop.
            # Поток архивации получает только подготовленные значения и может
            # безопасно завершаться после отмены asyncio-задачи при Ctrl+C.
            prepared: list[dict[str, Any]] = []
            for row in rows:
                try:
                    session = repo.load_session(self._db.conn, int(row["id"]), self._vault)
                except Exception as exc:  # noqa: BLE001 — источник
                    raise ExportError(
                        "EXPORT_SOURCE_INVALID", "Не удалось прочитать сессию аккаунта.",
                        stage="source",
                    ) from exc
                fingerprint_row = self._db.conn.execute(
                    "SELECT p.fingerprint FROM accounts a "
                    "JOIN device_profiles p ON p.id = a.device_profile_id WHERE a.id = ?",
                    (int(row["id"]),),
                ).fetchone()
                prepared.append({
                    "account_id": int(row["id"]),
                    "telegram_id": row["tg_user_id"],
                    "phone": _mask_phone(row["phone"]),
                    "username": row["username"],
                    "source": row["source_type"],
                    "fingerprint": fingerprint_row["fingerprint"] if fingerprint_row is not None else None,
                    "session": session,
                })
            current_panel_id = panel_id(self._db.conn)
            blob, manifest = await asyncio.to_thread(
                self._build_telethon, prepared, password, current_panel_id
            )
            validate_telethon_archive(blob, manifest, stage="archive")
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # noqa: BLE001 — фон не должен падать
            self._fail(job_id, exc, len(account_ids), actor, "telethon")
            return
        await self._save(job_id, blob, "telethon", len(rows), actor, started)

    def _build_telethon(
        self, prepared: list[dict[str, Any]], password: str | None, current_panel_id: str
    ) -> tuple[bytes, dict[str, Any]]:
        """Собрать архив из уже подготовленных данных; SQLite здесь не используется."""
        items: list[dict[str, Any]] = []
        sessions: list[dict[str, Any]] = []
        self._settings.exports_dir.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=self._settings.exports_dir) as work:
            workdir = Path(work)
            for item in prepared:
                name = f"{item['telegram_id'] or item['account_id']}.session"
                items.append({
                    "account_id": item["account_id"],
                    "telegram_id": item["telegram_id"],
                    "phone": item["phone"],
                    "username": item["username"],
                    "source": item["source"],
                    "device_profile_fingerprint": item["fingerprint"],
                    "session_file": None if password else f"sessions/{name}",
                })
                sessions.append({
                    "account_id": item["account_id"],
                    "telegram_id": item["telegram_id"],
                    "session": item["session"],
                })
                if not password:
                    try:
                        sqlite_session_from_string(item["session"], workdir / name)
                    except Exception as exc:  # noqa: BLE001
                        raise ExportError(
                            "EXPORT_SOURCE_INVALID", "Сессия аккаунта не преобразуется в .session.",
                            stage="source",
                        ) from exc
            encrypted = None
            salt = None
            if password:
                salt = new_salt()
                vault = Vault.from_password(
                    password, salt, n=KDF["n"], r=KDF["r"], p=KDF["p"]
                )
                payload = "\n".join(
                    json.dumps(item, ensure_ascii=False) for item in sessions
                ).encode("utf-8")
                encrypted = vault.encrypt(payload, CRYPTO_AAD)
            manifest: dict[str, Any] = {
                "schema_version": 1,
                "panel_id": current_panel_id,
                "exported_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                "format": "telethon",
                "items": items,
            }
            if encrypted is not None and salt is not None:
                manifest["crypto"] = {"salt": salt.hex(), **KDF}
            buffer = io.BytesIO()
            with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
                archive.writestr("manifest.json", json.dumps(manifest, ensure_ascii=False))
                if encrypted is not None:
                    archive.writestr("sessions.jsonl.enc", encrypted)
                else:
                    for name in workdir.glob("*.session"):
                        archive.write(name, f"sessions/{name.name}")
        return buffer.getvalue(), manifest

    # --- экспорт TData ------------------------------------------------

    async def _run_tdata(
        self, job_id: str, account_ids: list[int], passcode: str, mode: str,
        actor: str, engine: str = "native", adapter_python: Path | None = None,
    ) -> None:
        started = time.monotonic()
        export_jobs.update(self._db, job_id, status=export_jobs.PROCESSING,
                           message="Собираем TData...")
        validation = "legacy"
        try:
            rows = self._rows(account_ids)
            accounts = []
            sources: list[dict[str, Any]] = []
            for row in rows:
                if row["tg_user_id"] is None:
                    continue
                try:
                    session = repo.load_session(self._db.conn, int(row["id"]), self._vault)
                    accounts.append(account_from_session(
                        int(row["tg_user_id"]), session, row["session_dc"]
                    ))
                except Exception as exc:  # noqa: BLE001 — источник
                    raise ExportError(
                        "EXPORT_SOURCE_INVALID", "Сессия аккаунта не подходит для TData.",
                        stage="source",
                    ) from exc
                sources.append({"session": session, "user_id": int(row["tg_user_id"])})
            if not accounts:
                raise ExportError("EXPORT_SOURCE_INVALID", "Нет аккаунтов с telegram_id.", stage="source")
            if engine == "opentele2":
                blob = await self._build_opentele2_tdata(
                    job_id, sources, passcode, mode, adapter_python,
                )
                validation = "opentele2"
            else:
                blob, validation = await self._build_native_tdata(accounts, passcode, mode)
        except Exception as exc:  # noqa: BLE001
            self._fail(job_id, exc, len(account_ids), actor, "tdata")
            return
        await self._save(
            job_id, blob, "tdata", len(accounts), actor, started, mode,
            validation=validation,
        )

    async def _build_native_tdata(
        self, accounts: list[Any], passcode: str, mode: str,
    ) -> tuple[bytes, str]:
        from core import hub
        use_hub = await asyncio.to_thread(hub.available)
        if use_hub:
            try:
                blob = await hub.write_tdata_async(accounts, passcode=passcode, mode=mode)
                hub.validate_tdata_blob(blob)
            except hub.HubError as exc:
                raise ExportError(
                    "EXPORT_HUB_FAILED",
                    f"Core Hub не собрал tdata: {exc.message}",
                    stage="tdata",
                ) from exc
            return blob, "hub"
        if await asyncio.to_thread(hub.is_android):
            raise ExportError("EXPORT_HUB_UNAVAILABLE", "Ядро Core Hub не установлено или не отвечает.",
                              stage="tdata")
        try:
            blob = await asyncio.to_thread(
                write_archive, accounts, passcode=passcode, mode=mode
            )
        except TDataConversionError as exc:
            raise ExportError(
                "EXPORT_VALIDATION_FAILED", "TData не прошёл самопроверку.",
                stage="selfcheck",
            ) from exc
        validate_tdata_archive(blob, len(accounts), mode=mode, stage="archive")
        return blob, "legacy"

    async def _build_opentele2_tdata(
        self, job_id: str, sources: list[dict[str, Any]], passcode: str,
        mode: str, adapter_python: Path | None,
    ) -> bytes:
        """Собрать TData движком OpenTele2 и упаковать каталог в ZIP."""
        folder = self._settings.exports_dir
        folder.mkdir(parents=True, exist_ok=True)
        work_root = folder / f"opentele2-{job_id[:8]}"
        try:
            work_root.mkdir(parents=True, exist_ok=True)
            if mode == "separate":
                for index, item in enumerate(sources, start=1):
                    target = work_root / f"account_{index:02d}" / "tdata"
                    target.parent.mkdir(parents=True, exist_ok=True)
                    await opentele2_adapter.write_tdata(
                        adapter_python, [item], target, passcode=passcode,
                    )
                    export_jobs.update(
                        self._db, job_id, done=index,
                        message=f"OpenTele2: собрано {index} из {len(sources)} TData...",
                    )
            else:
                await opentele2_adapter.write_tdata(
                    adapter_python, list(sources), work_root / "tdata", passcode=passcode,
                )
                export_jobs.update(
                    self._db, job_id, done=len(sources),
                    message=f"OpenTele2: собрано {len(sources)} аккаунтов в один TData...",
                )
            blob = await asyncio.to_thread(_zip_directory, work_root)
        except WorkerError as exc:
            raise ExportError(
                "EXPORT_VALIDATION_FAILED",
                f"OpenTele2 не собрал TData: {str(exc)[:200]}",
                stage="tdata",
            ) from exc
        finally:
            shutil.rmtree(work_root, ignore_errors=True)
        validate_zip(blob, set(), stage="archive")
        return blob

    # --- внешние форматы TGConvertor ---------------------------------

    async def _run_converted(
        self, job_id: str, account_ids: list[int], target_format: str,
        adapter_python: Path | None, password: str | None, actor: str,
    ) -> None:
        started = time.monotonic()
        kind = f"tgconvertor:{target_format}"
        export_jobs.update(self._db, job_id, status=export_jobs.PROCESSING,
                           message="Подготавливаем сессии для TGConvertor...")
        try:
            rows = self._rows(account_ids)
            if not rows:
                raise ExportError("EXPORT_SOURCE_INVALID", "Нет доступных аккаунтов.", stage="source")
            self._settings.exports_dir.mkdir(parents=True, exist_ok=True)
            with tempfile.TemporaryDirectory(dir=self._settings.exports_dir, prefix="tgconvertor-") as work:
                workdir = Path(work)
                files: list[Path] = []
                items: list[dict[str, Any]] = []
                for index, row in enumerate(rows, start=1):
                    account_id = int(row["id"])
                    telegram_id = row["tg_user_id"]
                    if target_format in {"pyrogram", "kurigram"} and telegram_id is None:
                        raise ExportError(
                            "EXPORT_SOURCE_INVALID",
                            "Для Pyrogram/Kurigram нужен подтверждённый Telegram user ID.",
                            stage="source",
                        )
                    try:
                        session = repo.load_session(self._db.conn, account_id, self._vault)
                    except Exception as exc:  # noqa: BLE001
                        raise ExportError(
                            "EXPORT_SOURCE_INVALID", "Не удалось прочитать сессию аккаунта.",
                            stage="source",
                        ) from exc
                    extension = ".txt" if target_format == "gramjs" else ".session"
                    output = workdir / f"account_{index:03d}{extension}"
                    try:
                        await convert_telethon_string(
                            adapter_python, session, target_format, output,
                            user_id=int(telegram_id) if telegram_id is not None else None,
                        )
                    except Exception as exc:  # noqa: BLE001 — секреты не включаем в журнал
                        raise ExportError(
                            "EXPORT_CONVERSION_FAILED",
                            f"Конвертация аккаунта {index}/{len(rows)} не удалась: {type(exc).__name__}.",
                            stage="conversion",
                        ) from exc
                    files.append(output)
                    items.append({
                        "account_id": account_id,
                        "telegram_id": telegram_id,
                        "phone": _mask_phone(row["phone"]),
                        "username": row["username"],
                        "file": output.name,
                    })
                    export_jobs.update(
                        self._db, job_id, done=index,
                        message=f"Конвертировано {index} из {len(rows)} аккаунтов...",
                    )
                manifest = {
                    "schema_version": 1,
                    "format": "tgconvertor",
                    "target_format": target_format,
                    "engine": "TGConvertor",
                    "engine_version": "0.3.0",
                    "limitations": [
                        "Authorization data is converted offline; entity and peer caches are not copied.",
                        "Telethon StringSession does not carry bot flag, API ID or takeout ID.",
                    ],
                    "exported_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                    "items": items,
                }
                blob = self._build_converted_archive(manifest, files, password)
            self._validate_converted_archive(blob, len(rows), target_format, encrypted=bool(password))
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # noqa: BLE001
            self._fail(job_id, exc, len(account_ids), actor, kind)
            return
        await self._save(job_id, blob, kind, len(rows), actor, started)

    @staticmethod
    def _build_converted_archive(
        manifest: dict[str, Any], files: list[Path], password: str | None,
    ) -> bytes:
        def make_zip(entries: list[tuple[str, bytes]]) -> bytes:
            buffer = io.BytesIO()
            with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
                for name, data in entries:
                    archive.writestr(name, data)
            return buffer.getvalue()

        file_entries = [(f"sessions/{path.name}", path.read_bytes()) for path in files]
        if not password:
            entries = [("manifest.json", json.dumps(manifest, ensure_ascii=False).encode("utf-8"))]
            entries.extend(file_entries)
            return make_zip(entries)
        salt = new_salt()
        vault = Vault.from_password(password, salt, n=KDF["n"], r=KDF["r"], p=KDF["p"])
        inner = make_zip(file_entries)
        encrypted = vault.encrypt(inner, "tgconvertor-export")
        outer_manifest = {
            **manifest,
            "crypto": {"algorithm": "Holder-Vault", "aad": "tgconvertor-export",
                       "salt": salt.hex(), **KDF},
            "encrypted_payload": "payload.zip.enc",
        }
        return make_zip([
            ("manifest.json", json.dumps(outer_manifest, ensure_ascii=False).encode("utf-8")),
            ("payload.zip.enc", encrypted),
        ])

    @staticmethod
    def _validate_converted_archive(
        blob: bytes, expected_accounts: int, target_format: str, *, encrypted: bool,
    ) -> None:
        try:
            with zipfile.ZipFile(io.BytesIO(blob), "r") as archive:
                bad = archive.testzip()
                if bad:
                    raise ValueError(f"CRC failed: {bad}")
                names = set(archive.namelist())
                if "manifest.json" not in names:
                    raise ValueError("manifest missing")
                manifest = json.loads(archive.read("manifest.json"))
                if manifest.get("format") != "tgconvertor" or manifest.get("target_format") != target_format:
                    raise ValueError("manifest mismatch")
                items = manifest.get("items")
                if not isinstance(items, list) or len(items) != expected_accounts:
                    raise ValueError("account count mismatch")
                if encrypted:
                    if "payload.zip.enc" not in names:
                        raise ValueError("encrypted payload missing")
                else:
                    for item in items:
                        name = "sessions/" + str(item.get("file") or "")
                        if name not in names or archive.getinfo(name).file_size <= 0:
                            raise ValueError("converted session missing")
        except Exception as exc:  # noqa: BLE001
            raise ExportError(
                "EXPORT_ARCHIVE_CORRUPTED", "Архив конвертации не прошёл проверку.", stage="validation"
            ) from exc

    # --- сохранение и ошибки ----------------------------------------

    async def _save(
        self, job_id: str, blob: bytes, kind: str, total: int, actor: str, started: float,
        mode: str = "single_common", validation: str = "legacy",
    ) -> None:
        folder = self._settings.exports_dir
        folder.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now(timezone.utc).strftime(STAMP)
        safe_kind = kind.replace(":", "-")
        target = folder / f"{safe_kind}-export-{stamp}-{job_id[:8]}.zip"
        tmp = target.with_suffix(".tmp")
        try:
            tmp.write_bytes(blob)
            if kind.startswith("tgconvertor:"):
                converted_blob = tmp.read_bytes()
                try:
                    with zipfile.ZipFile(io.BytesIO(converted_blob), "r") as check_zip:
                        check_manifest = json.loads(check_zip.read("manifest.json"))
                    is_encrypted = bool(check_manifest.get("crypto"))
                except Exception:
                    is_encrypted = False
                self._validate_converted_archive(
                    converted_blob, total, kind.split(":", 1)[1], encrypted=is_encrypted,
                )
            elif kind == "tdata" and validation in {"hub", "opentele2"}:
                pass
            else:
                validate_written_file(tmp, kind=kind, accounts=total, mode=mode)
            tmp.replace(target)
        except ExportError as exc:
            tmp.unlink(missing_ok=True)
            target.unlink(missing_ok=True)
            self._fail(job_id, exc, total, actor, kind)
            return
        except OSError:
            tmp.unlink(missing_ok=True)
            target.unlink(missing_ok=True)
            self._fail(
                job_id, ExportError("EXPORT_WRITE_FAILED", stage="write"),
                total, actor, kind,
            )
            return
        ttl = runtime_settings.export_ttl_minutes(self._db.conn)
        export_jobs.update(
            self._db, job_id, status=export_jobs.COMPLETED,
            message=f"Готово: {total}", done=total,
            file_path=str(target), expires_at=time.time() + ttl * 60,
        )
        log_event(
            self._db.conn, "info", "export_finished", section=SECTION,
            subject_type="export_job", subject_id=job_id,
            subject_label=f"export_job={job_id[:8]}, аккаунтов: {total}",
            export_type=kind, accounts=total,
            duration_ms=int((time.monotonic() - started) * 1000),
        )

    def _fail(self, job_id: str, exc: BaseException, total: int, actor: str, kind: str) -> None:
        code = getattr(exc, "error_code", None) or _code_for(exc)
        if str(code).startswith("TDATA_"):
            code = "EXPORT_VALIDATION_FAILED"
        stage = getattr(exc, "stage", "") or "unknown"
        message = getattr(exc, "message", None) or _message_for(code)
        if stage and stage != "unknown":
            message = f"{message} (этап: {stage})"
        export_jobs.update(
            self._db, job_id, status=export_jobs.FAILED,
            message=message, error_code=code,
        )
        log_event(
            self._db.conn, "error", "export_failed", section=SECTION,
            subject_type="export_job", subject_id=job_id,
            subject_label=f"export_job={job_id[:8]}, аккаунтов: {total}",
            error_code=code, export_type=kind, stage=stage,
            detail=type(exc).__name__,
        )

    # --- импорт Telethon-пакета -------------------------------------

    async def import_package(self, blob: bytes, *, password: str | None = None) -> dict[str, Any]:
        if self._importer is None:
            raise ImportSessionError("IMPORT_UNAVAILABLE")
        manifest, sessions = await asyncio.to_thread(self._read_package, blob, password)
        items = manifest.get("items") if isinstance(manifest, dict) else None
        if not isinstance(items, list) or not items:
            raise ImportSessionError("INVALID_ARCHIVE", "В пакете нет аккаунтов.")
        restored = created = 0
        errors: list[dict[str, str]] = []
        total = len(items)
        for position, item in enumerate(items, start=1):
            if not isinstance(item, dict):
                continue
            telegram_id = item.get("telegram_id")
            session = sessions.get(telegram_id) or sessions.get(item.get("account_id"))
            label = f"строка {position} из {total}"
            if not session:
                errors.append({"error_code": "INVALID_ARCHIVE", "message": label})
                continue
            existing = None
            if telegram_id is not None:
                existing = self._db.conn.execute(
                    "SELECT id FROM accounts WHERE tg_user_id = ? AND deleted_at IS NULL",
                    (telegram_id,),
                ).fetchone()
            try:
                if existing is not None:
                    await self._importer.restore(int(existing["id"]), session)
                    restored += 1
                else:
                    await self._importer.import_string(session)
                    created += 1
            except ImportSessionError as exc:
                errors.append({"error_code": exc.error_code, "message": label})
                log_event(
                    self._db.conn, "error", "package_import_failed",
                    section="Импорт аккаунтов", subject_type="system",
                    subject_id=str(telegram_id or position),
                    subject_label=label, error_code=exc.error_code,
                )
            except Exception as exc:  # noqa: BLE001
                errors.append({"error_code": "INTERNAL_ERROR", "message": label})
                log_event(
                    self._db.conn, "error", "package_import_failed",
                    section="Импорт аккаунтов", subject_type="system",
                    subject_id=str(telegram_id or position),
                    subject_label=label, error_code="INTERNAL_ERROR",
                    detail=type(exc).__name__,
                )
        log_event(
            self._db.conn, "info", "package_imported",
            section="Импорт аккаунтов", subject_type="system", subject_id="package",
            subject_label=f"создано: {created}, восстановлено: {restored}, ошибок: {len(errors)}",
            created=created, restored=restored, errors=len(errors),
        )
        return {
            "success": bool(created or restored),
            "total": total, "created": created, "restored": restored,
            "errors": errors,
        }

    def _read_package(self, blob: bytes, password: str | None) -> tuple[dict[str, Any], dict[Any, str]]:
        try:
            archive = zipfile.ZipFile(io.BytesIO(blob))
        except zipfile.BadZipFile as exc:
            raise ImportSessionError("INVALID_ARCHIVE") from exc
        names = set(archive.namelist())
        if "manifest.json" not in names:
            raise ImportSessionError("INVALID_ARCHIVE", "В пакете нет manifest.json.")
        try:
            manifest = json.loads(archive.read("manifest.json"))
        except (ValueError, KeyError) as exc:
            raise ImportSessionError("INVALID_ARCHIVE") from exc
        if not isinstance(manifest, dict) or manifest.get("format") != "telethon":
            raise ImportSessionError("INVALID_ARCHIVE", "Это не Telethon-пакет панели.")
        sessions: dict[Any, str] = {}
        crypto = manifest.get("crypto")
        if crypto:
            if not password:
                raise ImportSessionError("INVALID_ARCHIVE", "Пакет зашифрован: нужен пароль.")
            if "sessions.jsonl.enc" not in names:
                raise ImportSessionError("INVALID_ARCHIVE")
            try:
                key = Vault.from_password(
                    password, bytes.fromhex(str(crypto["salt"])),
                    n=int(crypto.get("n", KDF["n"])),
                    r=int(crypto.get("r", KDF["r"])),
                    p=int(crypto.get("p", KDF["p"])),
                ).decrypt(archive.read("sessions.jsonl.enc"), CRYPTO_AAD)
                for line in crypto_lines(key):
                    sessions[line.get("telegram_id")] = str(line.get("session"))
                    sessions[line.get("account_id")] = str(line.get("session"))
            except ImportSessionError:
                raise
            except Exception as exc:  # noqa: BLE001
                raise ImportSessionError("INVALID_ARCHIVE", "Не подошёл пароль пакета.") from exc
        else:
            with tempfile.TemporaryDirectory() as work:
                for item in manifest.get("items") or []:
                    name = item.get("session_file") if isinstance(item, dict) else None
                    if not name or name not in names:
                        continue
                    target = Path(work) / "session.session"
                    target.write_bytes(archive.read(name))
                    try:
                        session = string_session_from_sqlite(target)
                    except Exception:  # noqa: BLE001
                        continue
                    sessions[item.get("telegram_id")] = session
                    sessions[item.get("account_id")] = session
        return manifest, sessions

    def _rows(self, account_ids: list[int]) -> list[Any]:
        result = []
        for account_id in account_ids:
            row = repo.get_account(self._db.conn, int(account_id))
            if row is not None and row["deleted_at"] is None:
                result.append(row)
        return result


def crypto_lines(payload: bytes):
    """Разобрать расшифрованный JSONL (по одной сессии на строку)."""
    for line in payload.decode("utf-8").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            value = json.loads(line)
        except ValueError:
            continue
        if isinstance(value, dict):
            yield value


def _code_for(exc: BaseException) -> str:
    if isinstance(exc, ExportError):
        return exc.error_code
    if isinstance(exc, (ImportSessionError, TDataConversionError)):
        return exc.error_code
    return "EXPORT_FAILED"


def _message_for(code: str) -> str:
    from core.import_errors import text_for

    return text_for(code)
