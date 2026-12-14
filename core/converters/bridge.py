"""Общий запуск изолированных воркеров конвертеров.

Секреты передаются только через stdin: командная строка и журналы их не видят.
Воркер обязан ответить одним JSON-объектом в stdout; при ошибке он пишет
краткое описание в stderr и завершается с ненулевым кодом.
"""

from __future__ import annotations

import asyncio
import json
import os
import sysconfig
from pathlib import Path
from typing import Any


class WorkerError(RuntimeError):
    """Воркер не смог выполнить операцию (текст безопасен для журнала)."""


def panel_site_packages() -> str:
    """Каталоги зависимостей панели.

    Изолированный venv конвертера получает их через PYTHONPATH, чтобы
    использовать ровно ту же Telethon, что и панель, а не вторую копию.
    """
    paths = sysconfig.get_paths()
    values = [paths.get("purelib"), paths.get("platlib")]
    return os.pathsep.join(dict.fromkeys(item for item in values if item))


def worker_env() -> dict[str, str]:
    env = dict(os.environ)
    env["PYTHONPATH"] = os.pathsep.join(
        item for item in (panel_site_packages(), env.get("PYTHONPATH", "")) if item
    )
    # Не даём посторонним путям из окружения перехватывать модули.
    env["PYTHONNOUSERSITE"] = "1"
    # Воркер читает payload из stdin: без UTF-8 режима Windows декодирует его
    # кодовой страницей консоли и ломает кириллицу в путях.
    env["PYTHONUTF8"] = "1"
    env["PYTHONIOENCODING"] = "utf-8"
    return env


async def run_worker(
    python: Path,
    code: str,
    payload: dict[str, Any],
    *,
    timeout: float,
    error_type: type[RuntimeError] = WorkerError,
) -> dict[str, Any]:
    """Выполнить `code` этим Python, передав payload в stdin.

    Returns:
        Разобранный JSON воркера.

    Raises:
        WorkerError: таймаут, ненулевой код или некорректный ответ.
    """
    # Только ASCII: тогда кодировка чтения stdin у воркера не важна.
    body = json.dumps(payload, ensure_ascii=True).encode("utf-8")
    proc = await asyncio.create_subprocess_exec(
        str(python), "-c", code,
        stdin=asyncio.subprocess.PIPE,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
        env=worker_env(),
    )
    try:
        stdout, stderr = await asyncio.wait_for(proc.communicate(body), timeout=timeout)
    except asyncio.TimeoutError as exc:
        proc.kill()
        await proc.communicate()
        raise error_type("Операция конвертера превысила лимит времени") from exc
    except asyncio.CancelledError:
        proc.kill()
        await proc.communicate()
        raise
    if proc.returncode != 0:
        detail = stderr.decode("utf-8", "replace")[-1500:].strip()
        raise error_type(detail or "Конвертер завершился с ошибкой")
    try:
        result = json.loads(stdout.decode("utf-8", "replace"))
    except ValueError as exc:
        raise error_type("Конвертер вернул некорректный результат") from exc
    if not isinstance(result, dict) or result.get("ok") is not True:
        raise error_type("Конвертер не подтвердил завершение")
    return result
