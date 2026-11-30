"""Isolated worker bridge for TGConvertor; session strings never enter argv/logs."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path


_WORKER = r'''import asyncio, json, sys
from TGConvertor import convert

async def main():
    payload = json.loads(sys.stdin.read())
    target = payload["target"]
    backend = "kurigram" if target == "kurigram" else "auto"
    await convert(
        payload["session"], "telethon", target, payload["output"],
        user_id=payload.get("user_id"), input_type="string", backend=backend,
    )
    sys.stdout.write(json.dumps({"ok": True}))

try:
    asyncio.run(main())
except Exception as exc:
    # Never echo the input session, auth key or payload.
    sys.stderr.write(type(exc).__name__ + ": " + str(exc)[:1500])
    raise SystemExit(2)
'''


class TGConvertorError(RuntimeError):
    pass


async def convert_telethon_string(
    python: Path,
    session: str,
    target_format: str,
    output_path: Path,
    *,
    user_id: int | None,
    timeout: float = 90.0,
) -> Path:
    if target_format not in {"pyrogram", "kurigram", "gramjs"}:
        raise ValueError("Unsupported TGConvertor target format")
    if target_format in {"pyrogram", "kurigram"} and user_id is None:
        raise TGConvertorError("Для этого формата необходим Telegram user ID")
    if output_path.exists() or output_path.is_symlink():
        raise FileExistsError("Выходной файл уже существует")
    payload = json.dumps({
        "session": session,
        "target": target_format,
        "output": str(output_path),
        "user_id": int(user_id) if user_id is not None else None,
    }, ensure_ascii=False).encode("utf-8")
    proc = await asyncio.create_subprocess_exec(
        str(python), "-c", _WORKER,
        stdin=asyncio.subprocess.PIPE,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    try:
        stdout, stderr = await asyncio.wait_for(proc.communicate(payload), timeout=timeout)
    except asyncio.TimeoutError as exc:
        proc.kill()
        await proc.communicate()
        output_path.unlink(missing_ok=True)
        raise TGConvertorError("Конвертация превысила лимит времени") from exc
    except asyncio.CancelledError:
        proc.kill()
        await proc.communicate()
        output_path.unlink(missing_ok=True)
        raise
    if proc.returncode != 0 or not output_path.is_file() or output_path.stat().st_size <= 0:
        output_path.unlink(missing_ok=True)
        detail = stderr.decode("utf-8", "replace")[-1500:].strip()
        raise TGConvertorError(detail or "TGConvertor не создал выходной файл")
    try:
        result = json.loads(stdout.decode("utf-8", "replace"))
    except ValueError as exc:
        output_path.unlink(missing_ok=True)
        raise TGConvertorError("TGConvertor вернул некорректный результат") from exc
    if result.get("ok") is not True:
        output_path.unlink(missing_ok=True)
        raise TGConvertorError("TGConvertor не подтвердил завершение")
    return output_path
