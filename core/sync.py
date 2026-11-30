"""Фоновая синхронизация профилей: джиттер и одна операция на аккаунт.

Синхронизация только обновляет данные профиля: номер, id, username, имя
и фото. Проверка у @SpamBot и остальные действия запускаются исключительно
вручную, фоновый цикл их не ставит.

Цикл спит между проходами со случайным разбросом, затем ставит задачи в
общую очередь и отдаёт их исполнителю. Ручной запуск из панели идёт тем же
путём, поэтому «одна операция на аккаунт» держится индексом базы, а не
надеждой на аккуратность вызывающего кода.
"""

from __future__ import annotations

import asyncio
import random
import sqlite3
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any, Callable

from core import accounts as repo
from core import device_profiles
from core import jobs
from core.account_job import AccountJob
from core.avatars import AvatarStore, update_avatar
from core.db import Database
from core import regdate
from core.errors import AuthError, ConflictError, FloodWait, HolderError, PeerFlood, SessionInvalidError
from core.events import log_event, redact
from core.worker import DrainResult, Job, Worker

STATUS_SUCCEEDED = "succeeded"
STATUS_PARTIAL = "partial"
STATUS_FAILED = "failed"
QUIET_POLL_SECONDS = 300.0

SYNC = "sync"
SPAM = "spambot_check"


def _now_iso() -> str:
    """Текущее время в формате, который пишет SQLite."""
    moment = datetime.now(timezone.utc)
    return moment.strftime("%Y-%m-%dT%H:%M:%S.") + f"{moment.microsecond // 1000:03d}Z"


@dataclass(frozen=True)
class SyncOutcome:
    """Итог одного прохода."""

    run_id: int
    status: str
    ok: int
    failed: int
    enqueued: int


class SyncJobHandler(AccountJob):
    """Обработчик задач `sync`: читает профиль и обновляет запись."""

    def __init__(self, db, vault, session_factory, store: AvatarStore | None = None) -> None:
        super().__init__(db, vault, session_factory)
        self._store = store

    async def __call__(self, job: Job) -> dict[str, Any]:
        """Синхронизировать один аккаунт.

        Args:
            job: Задача типа `sync` с заполненным `account_id`.

        Returns:
            Краткий результат для журнала задач.

        Raises:
            ConflictError: Аккаунт не готов или на паузе.
            SessionInvalidError: Сессия отозвана.
            FloodWait: Telegram просит подождать.
        """
        return await self._with_port(job.account_id, self._read_profile)

    async def _read_profile(self, port, account_id: int) -> dict[str, Any]:
        """Прочитать профиль и записать его в аккаунт."""
        profile = await port.get_me()
        if not profile.id:
            raise AuthError("Telegram не вернул профиль")
        repo.mark_synced(
            self._db, account_id,
            {
                "id": profile.id,
                "username": profile.username,
                "first_name": profile.first_name,
                "last_name": profile.last_name,
                "phone": profile.phone,
                "synced_at": _now_iso(),
            },
        )
        if device_profiles.profile_for_account(self._db.conn, account_id) is not None:
            device_profiles.set_applied(self._db, account_id)
        await self._refresh_avatar(port, account_id)
        await self._refresh_registration(port, account_id)
        return {"tg_user_id": profile.id, "username": profile.username}

    async def _refresh_registration(self, port, account_id: int) -> None:
        """Определить дату регистрации, только если поле ещё пустое.

        Заполненное поле пропускается без запроса и без отдельной задачи.
        Сбой парсинга записывается в карточку и не срывает синхронизацию;
        наверх уходят только ошибки, которые касаются аккаунта целиком.
        """
        if not regdate.needs_detection(self._db.conn, account_id):
            return
        try:
            await regdate.detect(self._db, port, account_id)
        except (FloodWait, SessionInvalidError, PeerFlood):
            raise
        except Exception as exc:  # noqa: BLE001 — дата необязательна
            log_event(
                self._db.conn, "warn", "reg_date_failed",
                account_id=account_id, reason=type(exc).__name__,
            )

    async def _refresh_avatar(self, port, account_id: int) -> None:
        """Обновить фото, не срывая синхронизацию из-за косметики."""
        if self._store is None:
            return
        try:
            await update_avatar(self._db, self._store, port, account_id)
        except HolderError:
            raise
        except Exception as exc:  # noqa: BLE001 — фото необязательно
            log_event(
                self._db.conn, "warn", "avatar_failed",
                account_id=account_id, error=type(exc).__name__,
            )


class SyncService:
    """Планировщик фоновых проходов с джиттером."""

    def __init__(
        self,
        db: Database,
        worker: Worker,
        *,
        interval: float,
        jitter: float = 0.0,
        batch: int = 20,
        rng: random.Random | None = None,
        autostart: Callable[[], bool] | None = None,
        schedule: Callable[[], tuple[float, float]] | None = None,
        quiet: Callable[[], bool] | None = None,
    ) -> None:
        self._db = db
        self._worker = worker
        self._interval = max(1.0, float(interval))
        self._jitter = max(0.0, float(jitter))
        self._batch = max(1, int(batch))
        self._rng = rng or random.Random()
        self._lock = asyncio.Lock()
        self._stop = asyncio.Event()
        self._next_at: datetime | None = None
        # Первый проход сразу после запуска панели: по желанию, решает настройка админа.
        self._autostart = autostart or (lambda: True)
        # Живое расписание: интервал/джиттер и тихие часы читаются без перезапуска.
        self._schedule = schedule
        self._quiet = quiet or (lambda: False)
        self._quiet_logged = False
        self._schedule_changed = False
        # Пауза: таймер замирает и помнит остаток, идущий проход останавливается.
        self._wake = asyncio.Event()
        self._paused = False
        self._left: float | None = None  # остаток таймера на паузе, секунды
        self._resume_delay: float | None = None
        self._abort_pass = False
        self._interrupted = False  # последний проход был остановлен на середине

    @property
    def paused(self) -> bool:
        """Остановлена ли синхронизация (таймер и проходы)."""
        return self._paused

    @property
    def paused_left(self) -> float | None:
        """Сколько секунд оставалось до прохода в момент остановки."""
        if not self._paused:
            return None
        return 0.0 if self._interrupted else self._left

    @property
    def interrupted(self) -> bool:
        """Остановка пришлась на идущий проход."""
        return self._paused and self._interrupted

    @property
    def busy(self) -> bool:
        """Идёт ли проход прямо сейчас."""
        return self._lock.locked()

    @property
    def next_run_at(self) -> datetime | None:
        """Когда планируется следующий фоновый проход, если он на паузе."""
        return self._next_at

    def pause(self) -> None:
        """Остановить: замереть таймер с остатком или прервать идущий проход.

        Проход доделывает текущий аккаунт и прекращает работу, нетронутые
        задачи в очереди отменяются.
        """
        if self._paused:
            return
        self._paused = True
        if self.busy:
            self._abort_pass = True
        elif self._next_at is not None:
            left = (self._next_at - datetime.now(timezone.utc)).total_seconds()
            self._left = max(0.0, left)
            self._next_at = None
        log_event(self._db.conn, "info", "sync_paused", left=int(self._left or 0))
        self._wake.set()

    def resume(self, *, reset: bool = False) -> None:
        """Продолжить с того же места или начать отсчёт заново (`reset`)."""
        if not self._paused:
            return
        if reset:
            self._resume_delay = self.next_delay()
            self._interrupted = False
        elif self._interrupted:
            self._resume_delay = 0.0  # прерванный проход продолжаем сразу
        else:
            self._resume_delay = self._left if self._left is not None else self.next_delay()
        self._left = None
        self._paused = False
        log_event(self._db.conn, "info", "sync_resumed", reset=reset)
        self._wake.set()

    def _refresh_schedule(self) -> None:
        """Перечитать интервал и джиттер из настроек, не роняя цикл."""
        if self._schedule is None:
            return
        try:
            interval, jitter = self._schedule()
            self._interval = max(1.0, float(interval))
            self._jitter = max(0.0, float(jitter))
        except Exception:  # noqa: BLE001 — испорченная настройка не должна убивать цикл
            pass

    def _quiet_now(self) -> bool:
        """Сейчас тихие часы? Ошибка чтения считается «нет»."""
        try:
            return bool(self._quiet())
        except Exception:  # noqa: BLE001
            return False

    def schedule_changed(self) -> None:
        """Разбудить таймер: новый интервал вступит в силу сразу."""
        self._schedule_changed = True
        self._wake.set()

    def next_delay(self) -> float:
        """Пауза до следующего прохода с разбросом ±jitter, но не меньше 1 с."""
        self._refresh_schedule()
        return max(1.0, self._interval + self._rng.uniform(-self._jitter, self._jitter))

    def first_delay(self) -> float:
        """Первый проход после старта: не ждать полный интервал."""
        self._refresh_schedule()
        return min(self._interval, 30.0)

    async def run_cycle(self, trigger: str = "background") -> SyncOutcome:
        """Синхронизировать все готовые аккаунты, которым пора.

        Args:
            trigger: `background` или `manual` — попадает в `sync_runs`.

        Returns:
            Итог прохода.

        Raises:
            ConflictError: Предыдущий проход ещё не закончился.
        """
        if self.busy:
            raise ConflictError("синхронизация уже идёт")
        async with self._lock:
            run_id = self._open_run(trigger)
            self._abort_pass = False
            try:
                enqueued, drained = await self._drain_cycle()
            except BaseException:
                self._close_run(run_id, STATUS_FAILED, DrainResult())
                raise
            if self._abort_pass:
                self._abort_pass = False
                # прерван только если остались непройденные аккаунты
                self._interrupted = self._cancel_queued() > 0
            else:
                self._interrupted = False
            return self._complete(run_id, trigger, drained, enqueued)

    async def run_account(self, account_id: int, trigger: str = "manual") -> SyncOutcome:
        """Синхронизировать один аккаунт по кнопке."""
        return await self._run_single(trigger, account_id, SYNC)

    async def run_spam_check(
        self, account_id: int, trigger: str = "manual"
    ) -> SyncOutcome:
        """Проверить ограничения одного аккаунта у @SpamBot."""
        return await self._run_single(trigger, account_id, SPAM)

    async def run(self) -> None:
        """Крутить проходы до `request_stop`."""
        self._refresh_schedule()
        log_event(
            self._db.conn, "info", "sync_loop_started",
            interval=int(self._interval), jitter=int(self._jitter),
        )
        # Без автозапуска панель не дёргает аккаунты сразу: сначала идёт обычный отсчёт.
        first = self.first_delay() if self._autostart() else self.next_delay()
        if await self._wait(first):
            return
        while not self._stop.is_set():
            if self._quiet_now():
                if not self._quiet_logged:
                    self._quiet_logged = True
                    log_event(self._db.conn, "info", "sync_quiet_wait")
                delay = min(self._interval, QUIET_POLL_SECONDS)
                if await self._wait(max(1.0, delay)):
                    break
                continue
            self._quiet_logged = False
            await self._safe_cycle()
            delay = 0.0 if self._interrupted else self.next_delay()
            if await self._wait(delay):
                break
        log_event(self._db.conn, "info", "sync_loop_stopped")

    def request_stop(self) -> None:
        """Остановить цикл и попросить текущий проход прекратиться между задачами."""
        self._stop.set()
        if self.busy:
            # Worker проверяет этот флаг между аккаунтами. Текущий сетевой
            # запрос завершается или отменяется общим shutdown deadline.
            self._abort_pass = True
        self._wake.set()

    # --- один аккаунт по кнопке ---------------------------------------

    async def _run_single(
        self, trigger: str, account_id: int, kind: str
    ) -> SyncOutcome:
        """Поставить и сразу выполнить задачу одного аккаунта."""
        if self.busy:
            raise ConflictError("синхронизация уже идёт")
        async with self._lock:
            repo.require_ready(self._db, account_id)
            if jobs.active_for_account(self._db.conn, account_id) is not None:
                raise ConflictError("у аккаунта уже есть активная задача")
            run_id = self._open_run(trigger)
            try:
                job_id = jobs.enqueue(self._db, kind, account_id=account_id)
                status = await self._worker.run_job(job_id)
            except BaseException:
                self._close_run(run_id, STATUS_FAILED, DrainResult())
                raise
            drained = DrainResult.from_status(status)
            return self._complete(run_id, trigger, drained, 1)

    # --- проход по всем -------------------------------------------------

    def _complete(
        self, run_id: int, trigger: str, drained: DrainResult, enqueued: int
    ) -> SyncOutcome:
        """Закрыть запись о проходе и вернуть итог."""
        status = _run_status(drained)
        self._close_run(run_id, status, drained)
        log_event(
            self._db.conn, "info", "sync_finished",
            run=run_id, trigger=trigger, status=status,
            ok=drained.ok, failed=drained.failed,
        )
        return SyncOutcome(run_id, status, drained.ok, drained.failed, enqueued)

    async def _drain_cycle(self) -> tuple[int, DrainResult]:
        """Поставить `sync` на каждый свободный аккаунт и выполнить очередь.

        @SpamBot здесь намеренно не участвует: его запускают вручную.
        """
        enqueued = self._enqueue(SYNC, self._due_accounts())
        drained = await self._worker.drain(
            limit=max(enqueued, self._batch), kinds={SYNC},
            should_stop=lambda: self._abort_pass,
        )
        return enqueued, drained

    def _cancel_queued(self) -> int:
        """Снять задачи синхронизации, которые не успели начаться."""
        rows = self._db.conn.execute(
            "SELECT id FROM jobs WHERE status = 'queued' AND kind = ?", (SYNC,)
        ).fetchall()
        return sum(1 for row in rows if jobs.cancel(self._db, int(row["id"])))

    def _due_accounts(self) -> list[sqlite3.Row]:
        """Готовые аккаунты без активной задачи и без паузы."""
        return self._db.conn.execute(
            """SELECT a.id FROM accounts a
                WHERE a.deleted_at IS NULL
                  AND a.auth_state = 'READY'
                  AND (a.sync_retry_at IS NULL
                       OR a.sync_retry_at <= strftime('%Y-%m-%dT%H:%M:%fZ','now'))
                  AND NOT EXISTS (
                      SELECT 1 FROM jobs j
                       WHERE j.account_id = a.id
                         AND j.status IN ('queued','running'))
                ORDER BY COALESCE(a.synced_at, ''), a.id
                LIMIT ?""",
            (self._batch,),
        ).fetchall()

    def _enqueue(self, kind: str, accounts: list[sqlite3.Row]) -> int:
        """Поставить задачу указанного типа на каждый свободный аккаунт."""
        enqueued = 0
        for row in accounts:
            try:
                jobs.enqueue(self._db, kind, account_id=int(row["id"]))
            except ConflictError:
                continue  # задача уже стоит — нормальный гоночный случай
            enqueued += 1
        return enqueued

    def _open_run(self, trigger: str) -> int:
        """Открыть запись о проходе; второй одновременный запрещён базой."""
        with self._db.transaction() as tx:
            try:
                cursor = tx.execute(
                    "INSERT INTO sync_runs(trigger) VALUES (?)", (trigger,)
                )
            except sqlite3.IntegrityError as exc:
                raise ConflictError("синхронизация уже идёт") from exc
            return int(cursor.lastrowid or 0)

    def _close_run(self, run_id: int, status: str, drained: DrainResult) -> None:
        """Закрыть запись о проходе с итоговыми счётчиками."""
        with self._db.transaction() as tx:
            tx.execute(
                """UPDATE sync_runs
                      SET status = ?, accounts_total = ?, accounts_ok = ?,
                          accounts_failed = ?,
                          finished_at = strftime('%Y-%m-%dT%H:%M:%fZ','now')
                    WHERE id = ?""",
                (status, drained.done, drained.ok, drained.failed, run_id),
            )

    async def _wait(self, delay: float) -> bool:
        """Подождать `delay` с учётом паузы; True, если пришла команда остановиться.

        На паузе отсчёт стоит и хранит остаток; после `resume` он идёт дальше
        с того же места либо заново.
        """
        loop = asyncio.get_running_loop()
        remaining = max(0.0, delay)
        try:
            while not self._stop.is_set():
                if not self._paused and self._resume_delay is not None:
                    remaining, self._resume_delay = self._resume_delay, None
                if self._paused:
                    self._next_at = None
                    if self._left is None:
                        self._left = remaining
                    remaining = self._left
                    self._wake.clear()
                    await self._wake.wait()
                    continue
                self._wake.clear()
                self._next_at = datetime.now(timezone.utc) + timedelta(seconds=remaining)
                started = loop.time()
                try:
                    await asyncio.wait_for(self._wake.wait(), timeout=remaining)
                except TimeoutError:
                    return False
                remaining = max(0.0, remaining - (loop.time() - started))
                if self._schedule_changed:
                    self._schedule_changed = False
                    remaining = self.next_delay()
            return True
        finally:
            self._next_at = None

    async def _safe_cycle(self) -> None:
        """Проход по расписанию: ошибки не должны убивать цикл."""
        try:
            await self.run_cycle("background")
        except asyncio.CancelledError:
            raise
        except HolderError as exc:
            log_event(self._db.conn, "warn", "sync_skipped", reason=str(exc))
        except Exception as exc:  # noqa: BLE001 — цикл живёт дальше
            log_event(self._db.conn, "error", "sync_failed", error=redact(str(exc)))


def _run_status(drained: DrainResult) -> str:
    """Статус прохода: succeeded, partial или failed."""
    if drained.failed == 0:
        return STATUS_SUCCEEDED
    return STATUS_FAILED if drained.ok == 0 else STATUS_PARTIAL


def last_run(conn: sqlite3.Connection) -> sqlite3.Row | None:
    """Последний проход синхронизации для панели."""
    return conn.execute("SELECT * FROM sync_runs ORDER BY id DESC LIMIT 1").fetchone()
