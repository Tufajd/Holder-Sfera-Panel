"""Мост конвертеров: окружение воркера и кодировка payload."""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path

from core.converters.bridge import run_worker, worker_env


def test_worker_env_forces_utf8_mode(monkeypatch) -> None:
    monkeypatch.delenv("PYTHONPATH", raising=False)
    env = worker_env()

    assert env["PYTHONUTF8"] == "1"
    assert env["PYTHONIOENCODING"] == "utf-8"
    assert env["PYTHONNOUSERSITE"] == "1"
    assert env["PYTHONPATH"]


def test_worker_reads_cyrillic_path_from_stdin(tmp_path: Path) -> None:
    """Путь с кириллицей должен дойти до воркера без искажений.

    Регрессия: без UTF-8 режима Windows декодировал stdin кодовой страницей
    консоли, и OpenTele2 создавал tdata по битому пути.
    """
    target = tmp_path / "Проект по умолчанию" / "tdata"
    target.mkdir(parents=True)
    code = (
        "import json, sys, pathlib\n"
        "payload = json.loads(sys.stdin.read())\n"
        "path = pathlib.Path(payload['path'])\n"
        "print(json.dumps({'ok': True, 'exists': path.is_dir(),"
        " 'echo': payload['echo']}))\n"
    )

    result = asyncio.run(
        run_worker(
            Path(sys.executable),
            code,
            {"path": str(target), "echo": "привет"},
            timeout=60,
        )
    )

    assert result["exists"] is True
    assert result["echo"] == "привет"
