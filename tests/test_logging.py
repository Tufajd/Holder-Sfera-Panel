"""Структурный журнал пишется в holder.log и хранится неделю."""

from __future__ import annotations

import json
import logging
import os
import time
from logging.handlers import TimedRotatingFileHandler

import structlog

from core.logging import configure_logging, prune_old_logs


def test_configure_logging_writes_json(tmp_path):
    configure_logging(tmp_path)
    structlog.get_logger("holder.test").info("test_event", account_id=7)
    for handler in logging.getLogger().handlers:
        handler.flush()

    line = (tmp_path / "holder.log").read_text(encoding="utf-8").splitlines()[-1]
    record = json.loads(line)
    assert record["event"] == "test_event"
    assert record["account_id"] == 7
    assert record["level"] == "info"


def test_configure_logging_rotates_daily(tmp_path):
    configure_logging(tmp_path, keep_days=7)
    file_handlers = [
        handler
        for handler in logging.getLogger().handlers
        if isinstance(handler, TimedRotatingFileHandler)
    ]
    assert len(file_handlers) == 1
    handler = file_handlers[0]
    assert handler.when == "MIDNIGHT"
    assert handler.backupCount == 7
    assert handler.suffix == "%Y-%m-%d"


def _touch(path, age_days: int) -> None:
    path.write_text("old\n", encoding="utf-8")
    stamp = time.time() - age_days * 86400
    os.utime(path, (stamp, stamp))


def test_prune_old_logs_removes_only_stale_logs(tmp_path):
    _touch(tmp_path / "holder.log.2020-01-01", 30)
    _touch(tmp_path / "panel.log", 30)
    _touch(tmp_path / "holder.log.2026-01-01", 1)
    _touch(tmp_path / "notes.txt", 30)

    removed = prune_old_logs(tmp_path, keep_days=7)

    assert removed == 2
    assert not (tmp_path / "holder.log.2020-01-01").exists()
    assert not (tmp_path / "panel.log").exists()
    assert (tmp_path / "holder.log.2026-01-01").exists()
    assert (tmp_path / "notes.txt").exists()


def test_prune_old_logs_disabled(tmp_path):
    _touch(tmp_path / "holder.log.2020-01-01", 30)

    assert prune_old_logs(tmp_path, keep_days=0) == 0
    assert (tmp_path / "holder.log.2020-01-01").exists()
