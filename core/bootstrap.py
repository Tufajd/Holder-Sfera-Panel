"""Сборка ядра: база, хранилище, восстановление задач, сервис авторизации.

Держит порядок запуска в одном месте, чтобы `main.py` оставался тонким, а
тесты могли поднять ядро без веб-слоя.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import cast

from core import account_proxies, backup, integrity, jobs, runtime_settings
from core import device_profiles
from core.account_job import SessionFactory
from core.alerts import AlertsService
from core.auth_fsm import AuthService, PortFactory
from core.avatars import AvatarHandler, AvatarService, AvatarStore, repair_paths
from core.codes import CodeHandler, CodeService
from core.config import Settings
from core.crypto import Vault
from core.db import Database, bootstrap_vault, get_setting
from core.device_apply import DeviceApplyService
from core.device_context import current_profile
from core.errors import ConflictError
from core.events import log_event
from core.export_service import ExportService
from core.logging import configure_logging
from core.maintenance import DatabaseMaintenance
from core.network_service import NetworkService
from core.problems import ProblemsService
from core.proxy_health import ProxyHealthService
from core.send import SendHandler, SendService
from core.sessions import SessionsService
from core.spambot import SpamBotHandler
from core.sync import SyncJobHandler, SyncService
from core.tdata_import import TdataImportService
from core.tdata_preview import PreviewService
from core.telethon_import import TelethonImportService
from core.telethon_port import TelethonPort
from core.worker import Worker


@dataclass
class Core:
    """Поднятое ядро приложения.

    Attributes:
        settings: Настройки процесса.
        db: Открытая база с накатанными миграциями.
        vault: Хранилище ключей для сессий.
        auth: Сервис авторизации аккаунтов.
        worker: Исполнитель очереди задач.
        sync: Планировщик фоновой синхронизации.
        send: Ручная отправка сообщений.
        codes: Ручное получение кода входа.
        avatars: Ручное обновление фото профиля.
        avatar_store: Каталог аватаров.
        network: Текущий сетевой режим и preflight.
        recovered_jobs: Сколько задач помечено unknown при старте.
        requeued_jobs: Сколько задач возвращено в очередь.
        sessions: Ручное управление сессиями Telegram.
        integrity: Итог проверки файла базы при старте.
        importer: Импорт готовых сессий Telethon (строка или файл).
        tdata: Фоновый импорт архивов TData.
        alerts: Telegram-бот уведомлений.
        proxy_health: Фоновая проверка здоровья прокси.
    """

    settings: Settings
    db: Database
    vault: Vault
    auth: AuthService
    worker: Worker
    sync: SyncService
    send: SendService
    codes: CodeService
    avatars: AvatarService
    avatar_store: AvatarStore
    network: NetworkService
    recovered_jobs: int
    requeued_jobs: int
    sessions: SessionsService
    integrity: integrity.IntegrityState
    importer: TelethonImportService | None = None
    tdata: TdataImportService | None = None
    previews: PreviewService | None = None
    alerts: AlertsService | None = None
    proxy_health: ProxyHealthService | None = None
    device_apply: DeviceApplyService | None = None
    exports: ExportService | None = None
    problems: ProblemsService | None = None
    housekeeping: DatabaseMaintenance | None = None


def _require_api(settings: Settings) -> tuple[int, str]:
    """Вернуть ключи Telegram API или объяснить, чего не хватает.

    Raises:
        ConflictError: Ключи не заданы в `.env`.
    """
    api_id, api_hash = settings.api_id, settings.api_hash
    if api_id is None or not api_hash:
        raise ConflictError(
            "Telegram API не настроен: добавьте TG_API_ID и TG_API_HASH в .env"
        )
    return api_id, api_hash


def _panel_port(
    settings: Settings, network: NetworkService, session: str = "",
    device: "device_profiles.DeviceProfile | None" = None,
) -> TelethonPort:
    """Клиент через сеть панели."""
    api_id, api_hash = _require_api(settings)
    return TelethonPort(
        api_id, api_hash,
        session=session,
        connection_kwargs=network.connection_kwargs(),
        device=device,
    )


def _session_factory(
    settings: Settings, network: NetworkService, db: Database, vault: Vault
) -> SessionFactory:
    """Фабрика транспорта с учётом режима сети и профиля устройства аккаунта."""

    def factory(session: str, account_id: int) -> TelethonPort:
        api_id, api_hash = _require_api(settings)
        device = device_profiles.profile_for_account(db.conn, account_id)
        choice = account_proxies.account_network(db.conn, vault, account_id)
        if choice.mode != account_proxies.MODE_ACCOUNT:
            return _panel_port(settings, network, session, device)
        if not choice.candidates:
            raise ConflictError(
                "у аккаунта нет рабочих прокси: добавьте прокси или выберите сеть панели"
            )
        return cast(TelethonPort, account_proxies.FailoverTelethonPort(
            session, api_id, api_hash, choice.candidates,
            on_ok=lambda proxy_id: account_proxies.mark_ok(db, proxy_id),
            on_error=lambda proxy_id, kind: account_proxies.mark_error(db, proxy_id, kind),
            timeout=float(settings.import_connect_timeout),
            device=device,
        ))

    return factory


def _import_factory(settings: Settings, network: NetworkService):
    """Фабрика транспорта для импорта: ключи API могут прийти из запроса."""

    def factory(session: str, api_id: int, api_hash: str) -> TelethonPort:
        return TelethonPort(
            api_id, api_hash,
            session=session,
            connection_kwargs=network.connection_kwargs(),
            timeout=float(settings.import_connect_timeout),
            device=current_profile(),
        )

    return factory


def _auth_factory(settings: Settings, network: NetworkService) -> PortFactory:
    """Для входа каждый раз нужен новый клиент с пустой сессией."""

    def new_port() -> TelethonPort:
        return _panel_port(settings, network, device=current_profile())

    return new_port


def _open_database(settings: Settings) -> tuple[Database, integrity.IntegrityState]:
    """Открыть базу: сначала проверка целостности, потом миграции (они меняют файл)."""
    db = Database(settings.db_path)
    state = integrity.verify_integrity(db)
    db.migrate()
    integrity.mark_running(db)
    return db, state


def build_core(settings: Settings) -> Core:
    """Поднять базу, хранилище и сервисы.

    Args:
        settings: Проверенные настройки.

    Returns:
        Собранное ядро.

    Raises:
        VaultError: Пароль не подошёл к существующему хранилищу.
    """
    settings.log_dir.mkdir(parents=True, exist_ok=True)
    configure_logging(settings.log_dir, settings.log_keep_days)
    db, integrity_state = _open_database(settings)
    storage = runtime_settings.storage_policy(
        db.conn,
        default_hours=settings.backup_hours,
        default_keep=settings.backup_keep,
    )
    backup.maybe_backup(
        db, settings.backups_dir, keep=storage.backup_keep,
        every_hours=storage.backup_hours,
    )
    runtime_settings.prune_logs(db.conn, storage)

    try:
        vault = bootstrap_vault(
            db, settings.password,
            n=settings.scrypt_n, r=settings.scrypt_r, p=settings.scrypt_p,
        )
    except Exception:
        db.close()
        raise

    recovered = jobs.recover_interrupted(db)
    requeued, skipped = jobs.requeue_recoverable(db)
    log_event(db.conn, "info", "core_started",
              recovered=recovered, requeued=requeued, skipped=skipped)

    network = NetworkService(db, settings.net)

    factory = _session_factory(settings, network, db, vault)
    avatar_store = AvatarStore(settings.db_path.parent / "avatars")
    repair_paths(db, avatar_store)
    worker = Worker(
        db,
        {
            "sync": SyncJobHandler(db, vault, factory, avatar_store),
            "spambot_check": SpamBotHandler(db, vault, factory),
            "send_text": SendHandler(db, vault, factory),
            "send_media": SendHandler(db, vault, factory),
            "codes_fetch": CodeHandler(db, vault, factory),
            "avatar_update": AvatarHandler(db, vault, factory, avatar_store),
        },
    )
    sync_defaults = (
        max(1, settings.sync_minutes),
        max(0, min(50, settings.sync_jitter)),
    )

    def _sync_schedule() -> tuple[float, float]:
        schedule = runtime_settings.sync_schedule(
            db.conn, default_minutes=sync_defaults[0],
            default_jitter_pct=sync_defaults[1],
        )
        return schedule.interval_seconds, schedule.jitter_seconds

    def _sync_quiet() -> bool:
        schedule = runtime_settings.sync_schedule(
            db.conn, default_minutes=sync_defaults[0],
            default_jitter_pct=sync_defaults[1],
        )
        return runtime_settings.quiet_active(schedule)

    sync = SyncService(
        db, worker,
        interval=settings.sync_interval_seconds,
        jitter=settings.sync_jitter_seconds,
        autostart=lambda: get_setting(db.conn, "sync_on_start") == "1",
        schedule=_sync_schedule,
        quiet=_sync_quiet,
    )

    importer = TelethonImportService(
        db, vault, _import_factory(settings, network), avatar_store, settings
    )
    core = Core(
        settings=settings,
        db=db,
        vault=vault,
        auth=AuthService(db, vault, _auth_factory(settings, network)),
        worker=worker,
        sync=sync,
        send=SendService(db, worker),
        codes=CodeService(db, worker),
        avatars=AvatarService(db, worker),
        avatar_store=avatar_store,
        network=network,
        recovered_jobs=recovered,
        requeued_jobs=requeued,
        sessions=SessionsService(db, vault, factory),
        integrity=integrity_state,
        importer=importer,
    )
    core.tdata = TdataImportService(db, importer, settings)
    core.previews = PreviewService(db, vault, settings)
    core.device_apply = DeviceApplyService(db, vault, factory)
    core.exports = ExportService(db, vault, settings, importer)
    core.problems = ProblemsService(db, settings, integrity_state)
    core.housekeeping = DatabaseMaintenance(
        db, settings,
        busy=lambda: bool(sync.busy or (core.tdata is not None and core.tdata.busy)),
        quiet=_sync_quiet,
    )
    # В локальном приложении Telegram-бот уведомлений выключен: телефон работает сам по себе.
    core.alerts = None if settings.local_only else AlertsService(db, vault, settings, network)
    core.proxy_health = ProxyHealthService(db, vault, settings)
    return core


async def shutdown(core: Core, *, clean: bool = True) -> None:
    """Финализировать БД после остановки фоновых задач в ASGI lifespan.

    Сетевые клиенты и фоновые задачи останавливает lifespan приложения:
    там доступны также задачи, созданные HTTP-роутерами. Здесь остаётся только
    закрытие SQLite и запись контрольной суммы, чтобы не выполнять disconnect
    повторно и не задерживать Ctrl+C вторым циклом очистки.
    """
    if clean:
        integrity.record_integrity(core.db)
    else:
        # Не подтверждаем целостность после неудачного старта/bind:
        # рядом может работать другой экземпляр, продолжающий менять БД.
        core.db.close()
