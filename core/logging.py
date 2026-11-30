"""Структурные логи панели: JSON в файл и читаемая строка в консоль.

Файловый журнал ротируется раз в сутки, поэтому каждый день начинается с
нового `holder.log`, а вчерашний получает дату в имени. Хранятся записи за
последнюю неделю: всё, что старше, удаляется при ротации и при запуске,
чтобы журнал не занимал место бесконечно.
"""

from __future__ import annotations

import logging
import time
from logging.handlers import TimedRotatingFileHandler
from pathlib import Path

import structlog

LOG_FILENAME = "holder.log"
DEFAULT_LOG_KEEP_DAYS = 7
_LOG_PREFIXES = ("holder.log", "panel.log")


def _is_log_file(path: Path) -> bool:
    """Файл журнала: `holder.log`, `holder.log.2026-11-01` или `panel.log`."""
    return any(path.name.startswith(prefix) for prefix in _LOG_PREFIXES)


def prune_old_logs(
    log_dir: Path, keep_days: int = DEFAULT_LOG_KEEP_DAYS
) -> int:
    """Удалить файлы журнала старше `keep_days` суток.

    Args:
        log_dir: Каталог с журналами.
        keep_days: Сколько суток хранить, 0 — не удалять.

    Returns:
        Сколько файлов удалено.
    """
    if keep_days <= 0 or not log_dir.is_dir():
        return 0
    cutoff = time.time() - keep_days * 86400
    removed = 0
    for path in log_dir.iterdir():
        if not path.is_file() or not _is_log_file(path):
            continue
        try:
            if path.stat().st_mtime < cutoff:
                path.unlink()
                removed += 1
        except OSError:  # файл занят или уже удалён — пропускаем
            continue
    return removed


def _file_handler(log_dir: Path, keep_days: int) -> TimedRotatingFileHandler:
    """Суточная ротация с хранением последних `keep_days` файлов."""
    handler = TimedRotatingFileHandler(
        log_dir / LOG_FILENAME,
        when="midnight",
        interval=1,
        backupCount=max(1, keep_days),
        encoding="utf-8",
        utc=True,
    )
    handler.suffix = "%Y-%m-%d"
    return handler


def configure_logging(
    log_dir: Path, keep_days: int = DEFAULT_LOG_KEEP_DAYS
) -> None:
    """Настроить stdlib+structlog один раз на процесс."""
    log_dir.mkdir(parents=True, exist_ok=True)
    prune_old_logs(log_dir, keep_days)
    logfile = _file_handler(log_dir, keep_days)
    logfile.setFormatter(
        structlog.stdlib.ProcessorFormatter(
            processor=structlog.processors.JSONRenderer(ensure_ascii=False),
            foreign_pre_chain=[
                structlog.contextvars.merge_contextvars,
                structlog.stdlib.add_log_level,
                structlog.processors.TimeStamper(fmt="iso", utc=True),
            ],
        )
    )
    console = logging.StreamHandler()
    console.setFormatter(
        structlog.stdlib.ProcessorFormatter(
            processor=structlog.dev.ConsoleRenderer(colors=False),
            foreign_pre_chain=[
                structlog.contextvars.merge_contextvars,
                structlog.stdlib.add_log_level,
                structlog.processors.TimeStamper(fmt="%H:%M:%S", utc=True),
            ],
        )
    )
    logging.basicConfig(
        level=logging.INFO, handlers=[logfile, console], force=True,
    )
    # URL внешних каналов может содержать токен: не пускаем httpx в журнал.
    logging.getLogger("httpx").setLevel(logging.WARNING)
    logging.getLogger("httpcore").setLevel(logging.WARNING)
    structlog.configure(
        processors=[
            structlog.contextvars.merge_contextvars,
            structlog.stdlib.add_log_level,
            structlog.processors.TimeStamper(fmt="iso", utc=True),
            structlog.processors.StackInfoRenderer(),
            structlog.processors.format_exc_info,
            structlog.stdlib.ProcessorFormatter.wrap_for_formatter,
        ],
        logger_factory=structlog.stdlib.LoggerFactory(),
        wrapper_class=structlog.stdlib.BoundLogger,
        cache_logger_on_first_use=True,
    )
