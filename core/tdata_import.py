"""Фоновый импорт TData: архив → сессия Telethon → аккаунт панели.

Задача хранится в SQLite (`tdata_jobs`), поэтому переживает перезапуск:
`queued` → `processing` → `completed` или `failed`. Прерванные при
остановке задачи помечаются `failed/INTERRUPTED`. Архив и распакованные
файлы удаляются в любом исходе, секреты не попадают в статус и журнал.
"""

from __future__ import annotations

import asyncio
import json
import shutil
import time
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from core import accounts as repo
from core import device_profiles
from core import metrics as metrics_repo
from core import runtime_settings
from core.config import Settings
from core.db import Database
from core.errors import ImportSessionError, TDataConversionError
from core.events import log_event
from core.import_errors import text_for
from core.tdata_read import TdataLimits, TdataSession, read_tdata_sessions
from core.telethon_import import ImportResult, TelethonImportService
from core.version import APP_VERSION, TDATA_PARSER_VERSION

QUEUED = "queued"
PROCESSING = "processing"
COMPLETED = "completed"
FAILED = "failed"

MAX_JOBS = 100
RUNNING_MESSAGE = "Разбираем TData..."
VERIFYING_MESSAGE = "Проверяем сессию в Telegram..."

Converter = Callable[..., list[TdataSession] | list[str] | str]


@dataclass
class TdataJob:
    """Состояние одной фоновой задачи импорта."""

    id: str
    status: str = QUEUED
    message: str = ""
    account_id: int | None = None
    account_ids: list[int] = field(default_factory=list)
    error_code: str | None = None
    errors: list[dict[str, str]] = field(default_factory=list)
    warnings: list[dict[str, str]] = field(default_factory=list)
    total: int = 0
    created: float = field(default_factory=time.time)
    updated: float = field(default_factory=time.time)
    parser_version: str = TDATA_PARSER_VERSION
    preview_id: str | None = None
    correlation_id: str | None = None


class TdataImportService:
    """Принимает архив, ведёт статус и вызывает общий пайплайн аккаунта."""

    def __init__(
        self,
        db: Database,
        importer: TelethonImportService,
        settings: Settings,
        converter: Converter = read_tdata_sessions,
    ) -> None:
        self._db = db
        self._importer = importer
        self._settings = settings
        self._converter = converter
        self._jobs: dict[str, TdataJob] = {}
        self._tasks: dict[str, asyncio.Task[None]] = {}
        self._load_jobs()

    async def start(
        self,
        archive: Path,
        workdir: Path,
        *,
        passcode: str = "",
        api_id: Any = None,
        api_hash: Any = None,
        actor: str = "admin",
        converter: Converter | None = None,
    ) -> str:
        """Поставить импорт в работу и вернуть id задачи."""
        job_id = uuid.uuid4().hex
        job = TdataJob(id=job_id)
        self._jobs[job_id] = job
        self._persist(job)
        self._prune()
        task = asyncio.create_task(
            self._run(
                job_id, archive, workdir, passcode, api_id, api_hash, actor,
                converter or self._converter,
            )
        )
        self._tasks[job_id] = task
        task.add_done_callback(lambda _: self._tasks.pop(job_id, None))
        return job_id

    async def start_sessions(
        self,
        sessions: list[TdataSession],
        *,
        api_id: Any = None,
        api_hash: Any = None,
        actor: str = "admin",
        preview_id: str | None = None,
        correlation_id: str | None = None,
    ) -> str:
        """Импортировать выбранные в превью сессии без повторного разбора архива."""
        job_id = uuid.uuid4().hex
        job = TdataJob(id=job_id, preview_id=preview_id, correlation_id=correlation_id)
        self._jobs[job_id] = job
        self._persist(job)
        self._prune()
        task = asyncio.create_task(
            self._run_sessions(job_id, list(sessions), api_id, api_hash, actor)
        )
        self._tasks[job_id] = task
        task.add_done_callback(lambda _: self._tasks.pop(job_id, None))
        return job_id

    @property
    def busy(self) -> bool:
        """Есть ли незавершённые фоновые импорты TData."""
        return any(not task.done() for task in self._tasks.values())

    def status(self, job_id: str) -> dict[str, Any] | None:
        """Публичное состояние задачи без путей и секретов."""
        job = self._jobs.get(job_id)
        if job is None:
            return None
        data: dict[str, Any] = {"status": job.status}
        if job.message:
            data["message"] = job.message
        if job.error_code:
            data["error_code"] = job.error_code
        if job.account_id is not None:
            data["account_id"] = job.account_id
        if job.account_ids:
            data["account_ids"] = list(job.account_ids)
        if job.total:
            data["total"] = job.total
        if job.errors:
            data["errors"] = list(job.errors)
        if job.warnings:
            data["warnings"] = list(job.warnings)
        data["parser_version"] = job.parser_version
        if job.preview_id:
            data["preview_id"] = job.preview_id
        if job.correlation_id:
            data["correlation_id"] = job.correlation_id
        return data

    async def wait(self, job_id: str) -> dict[str, Any] | None:
        """Дождаться завершения задачи (для тестов и сценариев)."""
        task = self._tasks.get(job_id)
        if task is not None:
            await task
        return self.status(job_id)

    async def _run(
        self,
        job_id: str,
        archive: Path,
        workdir: Path,
        passcode: str,
        api_id: Any,
        api_hash: Any,
        actor: str,
        converter: Converter | None = None,
    ) -> None:
        started = time.monotonic()
        job = self._jobs[job_id]
        self._set(job, PROCESSING, RUNNING_MESSAGE)
        convert = converter if converter is not None else self._converter
        try:
            if convert is read_tdata_sessions or getattr(convert, "accepts_limits", False):
                tdata_limits = self._tdata_limits()
                raw = await asyncio.wait_for(
                    asyncio.to_thread(
                        convert, archive, workdir / "tdata", passcode, tdata_limits
                    ),
                    self._settings.tdata_timeout,
                )
            else:
                raw = await asyncio.wait_for(
                    asyncio.to_thread(
                        convert, archive, workdir / "tdata", passcode
                    ),
                    self._settings.tdata_timeout,
                )
            sessions = _sessions(raw)
            if not sessions:
                raise TDataConversionError("MISSING_TDATA_FILES")
        except TDataConversionError as exc:
            self._fail(job, exc.error_code, exc.message, actor, started)
            return
        except ImportSessionError as exc:
            self._fail(job, exc.error_code, exc.message, actor, started)
            return
        except TimeoutError:
            self._fail(job, "TIMEOUT", None, actor, started)
            return
        except Exception as exc:  # noqa: BLE001 — фон не должен ронять процесс
            self._fail(
                job, "INTERNAL_ERROR", None, actor, started,
                detail=type(exc).__name__,
            )
            return
        finally:
            shutil.rmtree(workdir, ignore_errors=True)
        await self._import_sessions(job, sessions, api_id, api_hash, actor, started)

    async def _run_sessions(
        self,
        job_id: str,
        sessions: list[TdataSession],
        api_id: Any,
        api_hash: Any,
        actor: str,
    ) -> None:
        started = time.monotonic()
        job = self._jobs[job_id]
        self._set(job, PROCESSING, RUNNING_MESSAGE)
        await self._import_sessions(
            job, _sessions(sessions), api_id, api_hash, actor, started
        )

    async def _import_sessions(
        self,
        job: TdataJob,
        sessions: list[str],
        api_id: Any,
        api_hash: Any,
        actor: str,
        started: float,
    ) -> None:
        job.total = len(sessions)
        if (runtime_settings.device_auto_assign(self._db.conn)
                and runtime_settings.device_strict(self._db.conn)
                and device_profiles.free_count(self._db.conn) < len(sessions)):
            self._fail(
                job, "NO_FREE_DEVICE_PROFILE", text_for("NO_FREE_DEVICE_PROFILE"),
                actor, started,
            )
            self._rollup()
            return
        pause = max(0.0, min(30.0, self._limits().get("tdata_pause_between", 1.5)))
        results: list[ImportResult] = []
        try:
            for position, session in enumerate(sessions, start=1):
                self._set(job, PROCESSING, f"{VERIFYING_MESSAGE} {position}/{len(sessions)}")
                try:
                    result = await self._importer.import_tdata(
                        session, api_id=api_id, api_hash=api_hash
                    )
                except ImportSessionError as exc:
                    job.errors.append({"error_code": exc.error_code, "message": exc.message})
                    self._log(
                        actor, "error", started, ok=False, code=exc.error_code,
                        detail=f"аккаунт {position} из {len(sessions)}",
                        error=True, job=job,
                    )
                    await self._pause(pause, position, len(sessions))
                    continue
                except Exception as exc:  # noqa: BLE001 — один аккаунт не должен ронять пачку
                    job.errors.append(
                        {"error_code": "INTERNAL_ERROR", "message": text_for("INTERNAL_ERROR")}
                    )
                    self._log(
                        actor, "error", started, ok=False, code="INTERNAL_ERROR",
                        detail=type(exc).__name__, error=True, job=job,
                    )
                    await self._pause(pause, position, len(sessions))
                    continue
                results.append(result)
                job.account_ids.append(result.account_id)
                job.warnings.extend(result.warnings)
                await self._pause(pause, position, len(sessions))
        except Exception as exc:  # noqa: BLE001 — фон не должен ронять процесс
            self._fail(
                job, "INTERNAL_ERROR", None, actor, started,
                detail=type(exc).__name__,
            )
            return

        if not results:
            code = _batch_error(job.errors)
            self._set(job, FAILED, text_for(code))
            job.error_code = code
            self._log(actor, "warn", started, ok=False, code=code,
                      detail=f"ошибок: {len(job.errors)}", error=True, job=job)
            self._rollup()
            return

        job.account_id = results[0].account_id
        if job.errors:
            message = f"Добавлено {len(results)} из {job.total}, с ошибками: {len(job.errors)}"
        else:
            message = f"Добавлено аккаунтов: {len(results)}"
        self._set(job, COMPLETED, message)
        for result in results:
            row = repo.get_account(self._db.conn, result.account_id)
            self._log(
                actor, "info", started, ok=True,
                account_id=result.account_id,
                telegram_id=row["tg_user_id"] if row is not None else None,
            )
        if job.errors:
            self._log(actor, "warn", started, ok=True, code=job.errors[0]["error_code"],
                      detail=f"ошибок: {len(job.errors)}")
        self._rollup()

    def _rollup(self) -> None:
        try:
            metrics_repo.rollup(self._db.conn)
        except Exception:  # noqa: BLE001 — метрики вторичны
            pass

    async def _pause(self, pause: float, position: int, total: int) -> None:
        if pause > 0 and position < total:
            await asyncio.sleep(pause)

    def _limits(self) -> dict[str, float]:
        return runtime_settings.effective_limits(self._db.conn, self._settings)

    def _tdata_limits(self) -> TdataLimits:
        values = self._limits()
        return TdataLimits(
            max_accounts=int(values["tdata_max_accounts"]),
            extract_max_bytes=int(values["tdata_extract_max_mb"]) * 1024 * 1024,
            extract_max_files=int(values["tdata_extract_max_files"]),
            extract_max_depth=int(values["tdata_extract_max_depth"]),
        )

    def _fail(
        self,
        job: TdataJob,
        code: str,
        message: str | None,
        actor: str,
        started: float,
        *,
        detail: str | None = None,
    ) -> None:
        job.error_code = code
        self._set(job, FAILED, message or text_for(code))
        self._log(actor, "warn", started, ok=False, code=code, detail=detail, error=True, job=job)

    def _set(self, job: TdataJob, status: str, message: str) -> None:
        job.status = status
        job.message = message
        job.updated = time.time()
        self._persist(job)

    def _persist(self, job: TdataJob) -> None:
        """Сохранить состояние задачи; ошибка базы не должна терять сам импорт."""
        try:
            self._db.conn.execute(
                """INSERT INTO tdata_jobs(
                       id, status, message, account_id, account_ids, error_code,
                       errors, warnings, total, created, updated,
                       parser_version, preview_id, correlation_id
                   ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                   ON CONFLICT(id) DO UPDATE SET
                       status = excluded.status,
                       message = excluded.message,
                       account_id = excluded.account_id,
                       account_ids = excluded.account_ids,
                       error_code = excluded.error_code,
                       errors = excluded.errors,
                       warnings = excluded.warnings,
                       total = excluded.total,
                       updated = excluded.updated,
                       parser_version = excluded.parser_version,
                       preview_id = excluded.preview_id,
                       correlation_id = excluded.correlation_id""",
                (
                    job.id, job.status, job.message, job.account_id,
                    json.dumps(job.account_ids),
                    job.error_code,
                    json.dumps(job.errors, ensure_ascii=False),
                    json.dumps(job.warnings, ensure_ascii=False),
                    job.total, job.created, job.updated,
                    job.parser_version, job.preview_id, job.correlation_id,
                ),
            )
        except Exception:  # noqa: BLE001, S110 — импорт важнее записи статуса
            pass

    def _load_jobs(self) -> None:
        """Поднять историю; незавершённые задачи честно помечаем прерванными."""
        try:
            rows = self._db.conn.execute(
                "SELECT * FROM tdata_jobs ORDER BY created DESC"
            ).fetchall()
        except Exception:  # noqa: BLE001 — старая база без миграции
            return
        for row in rows:
            job = TdataJob(
                id=str(row["id"]),
                status=str(row["status"]),
                message=str(row["message"] or ""),
                account_id=row["account_id"],
                account_ids=_json_list(row["account_ids"]),
                error_code=row["error_code"],
                errors=_json_dicts(row["errors"]),
                warnings=_json_dicts(row["warnings"]),
                total=int(row["total"] or 0),
                created=float(row["created"]),
                updated=float(row["updated"]),
                parser_version=str(row["parser_version"] or TDATA_PARSER_VERSION),
                preview_id=row["preview_id"],
                correlation_id=row["correlation_id"],
            )
            if job.status in (QUEUED, PROCESSING):
                job.error_code = "INTERRUPTED"
                self._set(job, FAILED, "Импорт прерван перезапуском панели.")
            self._jobs[job.id] = job

    async def shutdown(self) -> None:
        """Отменить активные задачи с ограниченным ожиданием и записать прерывание."""
        tasks = [task for task in self._tasks.values() if not task.done()]
        for task in tasks:
            task.cancel()
        if tasks:
            _done, pending = await asyncio.wait(tasks, timeout=1.0)
            for task in pending:
                task.cancel()
            if pending:
                await asyncio.wait(pending, timeout=0.5)
        for job in self._jobs.values():
            if job.status in (QUEUED, PROCESSING):
                job.error_code = "INTERRUPTED"
                self._set(job, FAILED, "Импорт прерван остановкой панели.")

    def _prune(self) -> None:
        if len(self._jobs) <= MAX_JOBS:
            return
        finished = sorted(
            (job for job in self._jobs.values() if job.status in (COMPLETED, FAILED)),
            key=lambda item: item.updated,
        )
        for job in finished[: max(0, len(self._jobs) - MAX_JOBS)]:
            self._jobs.pop(job.id, None)
            try:
                self._db.conn.execute("DELETE FROM tdata_jobs WHERE id = ?", (job.id,))
            except Exception:  # noqa: BLE001, S110
                pass

    def _log(
        self,
        actor: str,
        level: str,
        started: float,
        *,
        ok: bool,
        account_id: int | None = None,
        telegram_id: int | None = None,
        code: str | None = None,
        detail: str | None = None,
        error: bool = False,
        job: TdataJob | None = None,
    ) -> None:
        job = job or next(
            (item for item in self._jobs.values() if item.status in (QUEUED, PROCESSING)),
            None,
        )
        subject_id = job.id if job is not None else "import"
        label = f"job={subject_id}" if job is not None else "без привязки"
        try:
            log_event(
                self._db.conn, level, "tdata_import",
                source="tdata", actor=actor, ok=ok,
                duration_ms=int((time.monotonic() - started) * 1000),
                account_id=account_id, telegram_id=telegram_id,
                error_code=code, detail=detail,
                parser_version=TDATA_PARSER_VERSION,
                app_version=APP_VERSION,
                correlation_id=job.correlation_id if job is not None else None,
                preview_id=job.preview_id if job is not None else None,
                section="Импорт аккаунтов" if error else None,
                subject_type="job" if error else None,
                subject_id=subject_id if error else None,
                subject_label=label if error else None,
            )
        except Exception:  # noqa: BLE001, S110 — журнал не должен ронять импорт
            pass


def _json_list(raw: Any) -> list[int]:
    try:
        value = json.loads(raw or "[]")
    except (TypeError, ValueError):
        return []
    return [int(item) for item in value if isinstance(item, (int, str)) and str(item).isdigit()]


def _json_dicts(raw: Any) -> list[dict[str, str]]:
    try:
        value = json.loads(raw or "[]")
    except (TypeError, ValueError):
        return []
    if not isinstance(value, list):
        return []
    return [
        {str(key): str(item) for key, item in entry.items()}
        for entry in value if isinstance(entry, dict)
    ]


def _sessions(raw: list[TdataSession] | list[str] | str) -> list[str]:
    """Привести результат конвертера к списку строк сессий."""
    if isinstance(raw, str):
        return [raw]
    result: list[str] = []
    for item in raw:
        if isinstance(item, TdataSession):
            result.append(item.session)
        elif isinstance(item, str):
            result.append(item)
    return result


def _batch_error(errors: list[dict[str, str]]) -> str:
    """Код ошибки, если не удалось импортировать ни одного аккаунта."""
    if not errors:
        return "CONVERSION_FAILED"
    codes = {item.get("error_code") for item in errors}
    if len(codes) == 1 and None not in codes:
        return str(next(iter(codes)))
    if codes == {"DUPLICATE_ACCOUNT"}:
        return "DUPLICATE_ACCOUNT"
    return "CONVERSION_FAILED"
