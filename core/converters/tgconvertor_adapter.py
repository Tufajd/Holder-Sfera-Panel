"""Isolated worker bridge for TGConvertor; session strings never enter argv/logs."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path

from .verify import ConversionVerifyError, verify_converted


_WORKER = r'''import asyncio, json, sys
from TGConvertor import convert

async def main():
    payload = json.loads(sys.stdin.read())
    target = payload["target"]
    to_format = "pyrogram" if target == "kurigram" else target
    backend = "kurigram" if target == "kurigram" else "auto"
    await convert(
        payload["session"], "telethon", to_format, payload["output"],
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


def in_process_tgconvertor_version() -> str | None:
    """Return the bundled TGConvertor version, or None if it is unavailable."""
    try:
        from TGConvertor import __version__
    except Exception:  # noqa: BLE001 — missing wheel or broken install
        return None
    return str(__version__)


def _conversion_args(target_format: str) -> tuple[str, str]:
    # TGConvertor 0.3.0 has no "kurigram" target format; Kurigram is the
    # Pyrogram schema with the kurigram backend.
    if target_format == "kurigram":
        return "pyrogram", "kurigram"
    return target_format, "auto"


async def _convert_in_process(
    session: str,
    target_format: str,
    output_path: Path,
    *,
    user_id: int | None,
) -> None:
    from TGConvertor import convert

    to_format, backend = _conversion_args(target_format)
    await convert(
        session, "telethon", to_format, str(output_path),
        user_id=user_id, input_type="string", backend=backend,
    )


def _check_output(output_path: Path, detail: str = "") -> Path:
    if not output_path.is_file() or output_path.stat().st_size <= 0:
        output_path.unlink(missing_ok=True)
        raise TGConvertorError(detail or "TGConvertor не создал выходной файл")
    return output_path


def _verified_output(
    target_format: str, output_path: Path, session: str, user_id: int | None
) -> Path:
    """Сверить файл с исходной сессией; битый результат удалить и не отдавать."""
    try:
        verify_converted(target_format, output_path, session, user_id=user_id)
    except ConversionVerifyError as exc:
        output_path.unlink(missing_ok=True)
        raise TGConvertorError(f"Результат не прошёл проверку: {exc}") from exc
    return _check_output(output_path)


async def convert_telethon_string(
    python: Path | None,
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
    if python is None:
        return await _convert_bundled(
            session, target_format, output_path, user_id=user_id, timeout=timeout
        )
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
    if proc.returncode != 0:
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
    return _verified_output(target_format, output_path, session, user_id)


async def _convert_bundled(
    session: str,
    target_format: str,
    output_path: Path,
    *,
    user_id: int | None,
    timeout: float,
) -> Path:
    if in_process_tgconvertor_version() is None:
        raise TGConvertorError("TGConvertor не установлен")
    try:
        await asyncio.wait_for(
            _convert_in_process(session, target_format, output_path, user_id=user_id),
            timeout=timeout,
        )
    except asyncio.TimeoutError as exc:
        output_path.unlink(missing_ok=True)
        raise TGConvertorError("Конвертация превысила лимит времени") from exc
    except asyncio.CancelledError:
        output_path.unlink(missing_ok=True)
        raise
    except TGConvertorError:
        raise
    except Exception as exc:  # noqa: BLE001 — never leak the session string
        output_path.unlink(missing_ok=True)
        raise TGConvertorError(_safe_detail(exc)) from exc
    return _verified_output(target_format, output_path, session, user_id)


def _safe_detail(exc: BaseException) -> str:
    text = str(exc)[:1500].strip()
    return f"{type(exc).__name__}: {text}" if text else type(exc).__name__