"""Мост к нативному Core Hub на Android.

В Android-сборке HubBridge — Java-класс, который вызывает ContentProvider
отдельного приложения Holder Core. На desktop/Linux мост недоступен, и
панель продолжает пользоваться встроенными Python-движками.
"""

from __future__ import annotations

import asyncio
import io
import json
import tempfile
import time
import zipfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterable

from core.tdata_write import TdataAccount

API_VERSION = 1
JOB_TIMEOUT = 300.0
POLL_INTERVAL = 0.4
BRIDGE_CLASS = "com.tufajd.holdersfera.HubBridge"


class HubError(RuntimeError):
    """Core Hub недоступен или отказал в задаче."""

    def __init__(self, code: str, message: str | None = None) -> None:
        self.code = code
        self.message = message or code
        super().__init__(self.message)


@dataclass(frozen=True)
class HubInfo:
    ok: bool
    api: int
    version: str
    core: bool
    core_version: str
    main_sig_ok: bool
    error: str

    @classmethod
    def from_payload(cls, payload: dict[str, Any]) -> "HubInfo":
        return cls(
            ok=bool(payload.get("ok")),
            api=int(payload.get("api") or 0),
            version=str(payload.get("hub_version") or ""),
            core=bool(payload.get("core_available")),
            core_version=str(payload.get("core_version") or ""),
            main_sig_ok=bool(payload.get("main_sig_ok", True)),
            error=str(payload.get("error") or ""),
        )


_BRIDGE: Any | None = None
_BRIDGE_ERROR: str | None = None


def _bridge() -> Any:
    global _BRIDGE, _BRIDGE_ERROR
    if _BRIDGE is not None:
        return _BRIDGE
    if _BRIDGE_ERROR is not None:
        raise HubError("hub_unavailable", _BRIDGE_ERROR)
    try:
        from java import jclass  # type: ignore[import-not-found]
    except Exception as exc:  # noqa: BLE001 — desktop Python
        _BRIDGE_ERROR = f"Android bridge is not available: {type(exc).__name__}"
        raise HubError("hub_unavailable", _BRIDGE_ERROR) from exc
    try:
        _BRIDGE = jclass(BRIDGE_CLASS)
    except Exception as exc:  # noqa: BLE001
        _BRIDGE_ERROR = f"HubBridge is missing: {type(exc).__name__}"
        raise HubError("hub_unavailable", _BRIDGE_ERROR) from exc
    return _BRIDGE


def _json(raw: Any) -> dict[str, Any]:
    if raw is None:
        raise HubError("empty_response")
    try:
        payload = json.loads(str(raw))
    except (TypeError, ValueError) as exc:
        raise HubError("bad_response", "Core Hub вернул некорректный JSON") from exc
    if not isinstance(payload, dict):
        raise HubError("bad_response", "Core Hub вернул не объект JSON")
    return payload


def _call(method: str, *args: Any) -> dict[str, Any]:
    bridge = _bridge()
    try:
        fn = getattr(bridge, method)
        raw = fn(*args) if args else fn()
    except HubError:
        raise
    except Exception as exc:  # noqa: BLE001 — Java exception
        raise HubError("bridge_failed", f"{method}: {type(exc).__name__}") from exc
    return _json(raw)


def is_android() -> bool:
    """Есть ли Chaquopy/Java-мост в текущем интерпретаторе."""
    try:
        import java  # type: ignore[import-not-found]  # noqa: F401
        return True
    except Exception:  # noqa: BLE001
        return False


def ping() -> HubInfo:
    try:
        return HubInfo.from_payload(_call("ping"))
    except HubError as exc:
        return HubInfo(False, 0, "", False, "", False, exc.code)


def catalog() -> dict[str, Any]:
    return _call("catalog")


def available() -> bool:
    info = ping()
    return info.ok and info.api >= API_VERSION and info.core


def start(job: dict[str, Any]) -> str:
    payload = _call("start", json.dumps(job, ensure_ascii=False))
    if not payload.get("ok"):
        raise HubError(str(payload.get("error") or "hub_start_failed"))
    job_id = str(payload.get("id") or "")
    if not job_id:
        raise HubError("hub_start_failed", "Core Hub не вернул id задачи")
    return job_id


def status(job_id: str) -> dict[str, Any]:
    payload = _call("status", job_id)
    if not payload.get("ok"):
        raise HubError(str(payload.get("error") or "job_not_found"))
    return payload


def delete(job_id: str) -> None:
    try:
        _call("delete", job_id)
    except HubError:
        pass


def push_input(path: Path) -> str:
    payload = _call("pushInput", str(path))
    if not payload.get("ok"):
        raise HubError(str(payload.get("error") or "input_failed"))
    input_id = str(payload.get("id") or "")
    if not input_id:
        raise HubError("input_failed", "Core Hub не вернул id входа")
    return input_id


def pull_result(job_id: str, destination: Path) -> Path:
    payload = _call("pullResult", job_id, str(destination))
    if not payload.get("ok"):
        raise HubError(str(payload.get("error") or "result_failed"))
    path = Path(str(payload.get("path") or destination))
    if not path.is_file() or path.stat().st_size == 0:
        raise HubError("result_failed", "Core Hub вернул пустой архив")
    return path


def _account_payload(account: TdataAccount) -> dict[str, Any]:
    key = bytes(account.auth_key)
    return {
        "user_id": int(account.telegram_id),
        "main_dc": int(account.dc_id),
        "keys": [{"dc": int(account.dc_id), "key": key.hex()}],
    }


def _wait(job_id: str, timeout: float = JOB_TIMEOUT) -> dict[str, Any]:
    deadline = time.monotonic() + max(1.0, timeout)
    while time.monotonic() < deadline:
        payload = status(job_id)
        state = str(payload.get("state") or "")
        if state == "done":
            if not payload.get("output_ready"):
                raise HubError("result_missing", "Core Hub не создал архив")
            return payload
        if state in {"failed", "cancelled"}:
            raise HubError(str(payload.get("error") or "job_failed"), str(payload.get("message") or ""))
        time.sleep(POLL_INTERVAL)
    raise HubError("timeout", "Core Hub не завершил задачу вовремя")


def _write_one(accounts: list[TdataAccount], passcode: str, active_index: int) -> bytes:
    if not accounts:
        raise HubError("accounts_required")
    job = {
        "kind": "tdata_write",
        "passcode": passcode,
        "active_index": int(active_index),
        "accounts": [_account_payload(account) for account in accounts],
    }
    job_id = start(job)
    try:
        _wait(job_id)
        with tempfile.TemporaryDirectory(prefix="holder-hub-") as work:
            target = Path(work) / "tdata.zip"
            pull_result(job_id, target)
            data = target.read_bytes()
            if not data:
                raise HubError("result_missing", "Core Hub вернул пустой архив")
            return data
    finally:
        delete(job_id)


def write_tdata(
    accounts: Iterable[TdataAccount], *, passcode: str = "", mode: str = "single_common"
) -> bytes:
    """Собрать tdata через нативный OpenTele2 на Android."""
    items = list(accounts)
    if not items:
        raise HubError("accounts_required")
    if mode != "separate":
        return _write_one(items, passcode, 0)
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as outer:
        for index, account in enumerate(items, start=1):
            data = _write_one([account], passcode, 0)
            with zipfile.ZipFile(io.BytesIO(data), "r") as inner:
                for name in inner.namelist():
                    if name.endswith("/"):
                        continue
                    outer.writestr(f"account_{index}/{name}", inner.read(name))
    return buffer.getvalue()


def read_tdata(archive: Path, passcode: str = "") -> dict[str, Any]:
    """Прочитать tdata нативным ядром и вернуть JSON аккаунтов."""
    input_id = push_input(archive)
    job_id = start({"kind": "tdata_read", "inputId": input_id, "passcode": passcode})
    try:
        _wait(job_id)
        with tempfile.TemporaryDirectory(prefix="holder-hub-read-") as work:
            target = Path(work) / "result.zip"
            pull_result(job_id, target)
            with zipfile.ZipFile(target, "r") as archive_zip:
                try:
                    raw = archive_zip.read("result.json")
                except KeyError as exc:
                    raise HubError("result_missing", "Core Hub не вернул result.json") from exc
            payload = json.loads(raw.decode("utf-8"))
            if not isinstance(payload, dict) or not payload.get("ok"):
                raise HubError(str((payload or {}).get("error") or "read_failed"))
            return payload
    finally:
        delete(job_id)


def validate_tdata_blob(blob: bytes) -> None:
    """Минимальная проверка ZIP, созданного Core Hub."""
    if not blob:
        raise HubError("empty_result")
    try:
        with zipfile.ZipFile(io.BytesIO(blob), "r") as archive:
            bad = archive.testzip()
            if bad:
                raise HubError("archive_corrupt", f"CRC: {bad}")
            names = set(archive.namelist())
            if not names:
                raise HubError("archive_empty")
            key_files = {"data", "key_data", "key_datas"}
            if not any(
                name in key_files
                or name.endswith("/data")
                or name.endswith("/key_data")
                or name.endswith("/key_datas")
                for name in names
            ):
                raise HubError("archive_invalid", "В архиве нет key_data")
    except HubError:
        raise
    except Exception as exc:  # noqa: BLE001
        raise HubError("archive_invalid", str(exc)) from exc


async def write_tdata_async(
    accounts: Iterable[TdataAccount], *, passcode: str = "", mode: str = "single_common"
) -> bytes:
    return await asyncio.to_thread(write_tdata, accounts, passcode=passcode, mode=mode)


async def read_tdata_async(archive: Path, passcode: str = "") -> dict[str, Any]:
    return await asyncio.to_thread(read_tdata, archive, passcode)
