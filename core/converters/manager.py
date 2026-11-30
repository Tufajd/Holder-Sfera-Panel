"""Каталог, проверка релизов и изолированная установка конвертеров."""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import os
import platform
import shutil
import sys
import time
from pathlib import Path
from typing import Any

import httpx

from .registry import BY_ID, CONVERTERS

log = logging.getLogger(__name__)
COOLDOWN_SECONDS = 3600
PYPI_JSON = "https://pypi.org/pypi/tgconvertor/0.3.0/json"
TGCONVERTOR_VERSION = "0.3.0"
MAX_WHEEL_BYTES = 2 * 1024 * 1024


class ConverterManager:
    """Управляет установкой адаптеров отдельно от Python-окружения панели."""

    def __init__(self, data_dir: Path) -> None:
        self.root = Path(data_dir) / "converters"
        self.root.mkdir(parents=True, exist_ok=True)
        self.state_file = self.root / "update_state.json"
        self.install_root = Path.home() / ".cache" / "holder" / "converters"
        self.install_root.mkdir(parents=True, exist_ok=True)
        self._lock = asyncio.Lock()
        self._states: dict[str, dict[str, Any]] = {}
        self._last_check = 0.0
        self._selected = "holder-native"
        self._install: dict[str, Any] = {"active": False, "converter_id": None}
        self._load()

    def _load(self) -> None:
        try:
            raw = json.loads(self.state_file.read_text("utf-8"))
            self._last_check = float(raw.get("last_check", 0))
            self._states = raw.get("states", {}) if isinstance(raw.get("states"), dict) else {}
            selected = raw.get("selected_converter", "holder-native")
            self._selected = selected if selected in BY_ID else "holder-native"
        except (OSError, ValueError, TypeError):
            self._states = {}
            self._last_check = 0.0

    def _save(self) -> None:
        payload = {"last_check": self._last_check, "states": self._states,
                   "selected_converter": self._selected}
        temp = self.state_file.with_suffix(".tmp")
        temp.write_text(json.dumps(payload, ensure_ascii=False, indent=2), "utf-8")
        temp.replace(self.state_file)

    def _tgconvertor_python(self) -> Path | None:
        state = self._states.get("tgconvertor", {})
        raw = state.get("active_python")
        if not raw:
            return None
        path = Path(str(raw))
        return path if path.is_file() else None

    def converter_python(self, converter_id: str) -> Path | None:
        if converter_id == "tgconvertor":
            state = self._states.get(converter_id, {})
            latest = str(state.get("latest_version") or "").lstrip("v")
            if latest and latest != TGCONVERTOR_VERSION:
                return None
            return self._tgconvertor_python()
        return None

    def catalog(self) -> dict[str, Any]:
        now = time.time()
        rows = []
        tg_python = self._tgconvertor_python()
        for spec in CONVERTERS:
            state = self._states.get(spec.id, {})
            latest = state.get("latest_version")
            installed_version = state.get("installed_version")
            installed = spec.id == "tgconvertor" and tg_python is not None
            if spec.id == "holder-native":
                installed_version = "Встроен"
            elif spec.id == "tgconvertor" and not installed:
                installed_version = None
            latest_mismatch = bool(latest and spec.pinned_version and str(latest).lstrip("v") != spec.pinned_version)
            can_select = (spec.integration == "ready" or (spec.id == "tgconvertor" and installed)) and not latest_mismatch
            rows.append({
                **spec.public(),
                "status": self._status(spec.id),
                "reference_version": spec.pinned_version,
                "installed_version": installed_version,
                "selected": self._selected == spec.id,
                "latest_version": latest,
                "update_available": latest_mismatch,
                "last_error": state.get("error") or state.get("release_error"),
                "last_checked": state.get("checked_at"),
                "can_select": can_select,
                "install_supported": spec.id == "tgconvertor",
                "update_action": spec.id != "holder-native",
                "installing": bool(self._install.get("active") and self._install.get("converter_id") == spec.id),
            })
        elapsed = max(0, int(COOLDOWN_SECONDS - (now - self._last_check))) if self._last_check else 0
        return {
            "converters": rows,
            "cooldown_seconds": elapsed,
            "platform": {"system": platform.system(), "machine": platform.machine(),
                         "python": platform.python_version(), "implementation": platform.python_implementation()},
            "selected_converter": self._selected,
            "update_mode": "verified_wheel_install",
            "install_progress": dict(self._install),
        }

    def _status(self, converter_id: str) -> str:
        state = self._states.get(converter_id, {})
        if self._install.get("active") and self._install.get("converter_id") == converter_id:
            return "installing"
        if state.get("error"):
            return "error"
        spec = BY_ID.get(converter_id)
        if state.get("latest_version") and spec and spec.pinned_version and str(state.get("latest_version")).lstrip("v") != spec.pinned_version:
            return "update_available"
        if converter_id == "holder-native":
            return "built_in"
        if converter_id == "tgconvertor":
            return "installed" if self._tgconvertor_python() else "not_installed"
        return "not_integrated"

    def _progress(self, *, stage: str, percent: int, message: str, log_text: str | None = None) -> None:
        self._install = {
            "active": True, "converter_id": "tgconvertor", "stage": stage,
            "percent": max(0, min(100, int(percent))), "message": message,
            "log": (log_text or "")[-16000:], "updated_at": int(time.time()),
        }

    async def _run(self, *args: str, timeout: float = 300) -> tuple[int, str]:
        proc = await asyncio.create_subprocess_exec(
            *args, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT,
        )
        try:
            output, _ = await asyncio.wait_for(proc.communicate(), timeout=timeout)
        except asyncio.TimeoutError:
            proc.kill()
            output, _ = await proc.communicate()
            raise RuntimeError(f"Команда превысила лимит {int(timeout)} секунд")
        except asyncio.CancelledError:
            if proc.returncode is None:
                proc.terminate()
                try:
                    await asyncio.wait_for(proc.wait(), timeout=2.0)
                except asyncio.TimeoutError:
                    proc.kill()
                    await proc.wait()
            raise
        return int(proc.returncode or 0), output.decode("utf-8", "replace")[-16000:]

    async def install(self, converter_id: str) -> dict[str, Any]:
        if converter_id != "tgconvertor":
            raise ValueError("Для этого движка установка пока не поддерживается")
        async with self._lock:
            spec = BY_ID[converter_id]
            active_python = self._tgconvertor_python()
            latest = str(self._states.get(converter_id, {}).get("latest_version") or "").lstrip("v")
            if latest and latest != TGCONVERTOR_VERSION:
                raise ValueError(
                    f"Найден релиз {latest}, но его wheel ещё не прошёл проверку и закрепление. "
                    "Текущая версия не будет автоматически заменена."
                )
            if active_python and self._states.get(converter_id, {}).get("installed_version") == TGCONVERTOR_VERSION:
                return {"installed": True, "already_installed": True, **self.catalog()}

            version_root = self.install_root / "versions"
            version_root.mkdir(parents=True, exist_ok=True)
            env_dir = version_root / f"tgconvertor-{TGCONVERTOR_VERSION}-{time.time_ns()}"
            # pip accepts a wheel filename ending in .whl, not the temporary
            # download suffix. Keep the partial download separate until its hash
            # has been verified, then atomically publish the final wheel.
            wheel_download_path = self.install_root / f"{spec.wheel_filename}.download"
            wheel_path = self.install_root / spec.wheel_filename
            log_parts: list[str] = []
            self._progress(stage="preparing", percent=5, message="Подготовка изолированного окружения")
            try:
                if not spec.wheel_filename or not spec.wheel_sha256:
                    raise RuntimeError("Для пакета не закреплены имя wheel и SHA-256")
                self._progress(stage="metadata", percent=12, message="Проверка метаданных PyPI")
                async with httpx.AsyncClient(timeout=httpx.Timeout(25.0), follow_redirects=False) as client:
                    response = await client.get(PYPI_JSON, headers={"Accept": "application/json"})
                    response.raise_for_status()
                    metadata = response.json()
                    files = metadata.get("urls", [])
                    wheel = next((x for x in files if x.get("filename") == spec.wheel_filename), None)
                    if not wheel:
                        raise RuntimeError("Закреплённый wheel отсутствует в метаданных PyPI")
                    digest = str(wheel.get("digests", {}).get("sha256", "")).lower()
                    if digest != spec.wheel_sha256:
                        raise RuntimeError("SHA-256 PyPI не совпадает с закреплённым значением")
                    size = int(wheel.get("size", 0))
                    if size <= 0 or size > MAX_WHEEL_BYTES:
                        raise RuntimeError("Размер wheel выходит за допустимый предел")
                    self._progress(stage="download", percent=25, message="Загрузка проверенного wheel")
                    download = await client.get(str(wheel.get("url")), headers={"Accept": "application/octet-stream"})
                    download.raise_for_status()
                    blob = download.content
                if len(blob) > MAX_WHEEL_BYTES:
                    raise RuntimeError("Загруженный wheel превышает лимит размера")
                actual = hashlib.sha256(blob).hexdigest()
                if actual != spec.wheel_sha256:
                    raise RuntimeError("SHA-256 загруженного wheel не совпадает")
                wheel_download_path.write_bytes(blob)
                wheel_download_path.replace(wheel_path)
                self._progress(stage="venv", percent=40, message="Создание отдельного Python-окружения")
                code, output = await self._run(sys.executable, "-m", "venv", str(env_dir), timeout=120)
                log_parts.append(output)
                if code != 0:
                    raise RuntimeError("Не удалось создать venv: " + output[-3000:])
                python = env_dir / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
                if not python.is_file():
                    raise RuntimeError("В созданном venv не найден Python")
                self._progress(stage="install", percent=65, message="Установка wheel без изменения зависимостей панели")
                code, output = await self._run(
                    str(python), "-m", "pip", "install", "--disable-pip-version-check",
                    "--no-index", "--no-deps", str(wheel_path), timeout=180,
                )
                log_parts.append(output)
                if code != 0:
                    raise RuntimeError("Установка wheel завершилась ошибкой: " + output[-5000:])
                self._progress(stage="smoke_test", percent=88, message="Проверка импорта и версии адаптера")
                smoke_code = (
                    "import asyncio; from TGConvertor import __version__, SessionManager, convert; "
                    "m=SessionManager(dc_id=2, auth_key=bytes(range(256)), user_id=123456789); "
                    "s=m.to_telethon_string(); "
                    "g=asyncio.run(convert(s, 'telethon', 'gramjs', input_type='string')); "
                    "assert isinstance(g, str) and len(g) > 32; print(__version__)"
                )
                code, output = await self._run(str(python), "-c", smoke_code, timeout=30)
                log_parts.append(output)
                if code != 0 or output.strip().splitlines()[-1:] != [TGCONVERTOR_VERSION]:
                    raise RuntimeError("Smoke-test TGConvertor не пройден: " + output[-3000:])
                previous = self._states.get(converter_id, {}).get("active_python")
                self._states[converter_id] = {
                    **self._states.get(converter_id, {}),
                    "installed_version": TGCONVERTOR_VERSION,
                    "active_python": str(python),
                    "previous_python": previous,
                    "error": None,
                    "installed_at": int(time.time()),
                    "wheel_sha256": actual,
                }
                self._save()
                self._install = {"active": False, "converter_id": converter_id,
                                 "stage": "completed", "percent": 100,
                                 "message": "TGConvertor установлен и прошёл smoke-test",
                                 "log": "\n".join(log_parts)[-16000:], "updated_at": int(time.time())}
                return {"installed": True, **self.catalog()}
            except asyncio.CancelledError:
                shutil.rmtree(env_dir, ignore_errors=True)
                self._install = {"active": False, "converter_id": converter_id,
                                 "stage": "cancelled", "percent": 100,
                                 "message": "Установка отменена; предыдущая версия сохранена",
                                 "log": "\n".join(log_parts)[-16000:], "updated_at": int(time.time())}
                raise
            except Exception as exc:
                log_text = "\n".join(log_parts + [f"{type(exc).__name__}: {exc}"])[-16000:]
                self._states[converter_id] = {
                    **self._states.get(converter_id, {}),
                    "error": f"{type(exc).__name__}: {exc}"[:1200],
                    "install_log": log_text,
                }
                self._save()
                self._install = {"active": False, "converter_id": converter_id,
                                 "stage": "failed", "percent": 100,
                                 "message": "Установка не прошла; предыдущая версия не изменена",
                                 "log": log_text, "updated_at": int(time.time())}
                shutil.rmtree(env_dir, ignore_errors=True)
                return {"installed": False, "error": str(exc), **self.catalog()}
            finally:
                wheel_download_path.unlink(missing_ok=True)
                wheel_path.unlink(missing_ok=True)

    async def check_updates(self, *, force: bool = False) -> dict[str, Any]:
        async with self._lock:
            now = time.time()
            if not force and self._last_check and now - self._last_check < COOLDOWN_SECONDS:
                return {"checked": False, "cooldown": int(COOLDOWN_SECONDS - (now - self._last_check)),
                        **self.catalog()}
            checked: list[dict[str, Any]] = []
            async with httpx.AsyncClient(
                timeout=httpx.Timeout(12.0),
                headers={"Accept": "application/vnd.github+json", "User-Agent": "Holder-Sfera-ConverterManager"},
                follow_redirects=False,
            ) as client:
                for spec in CONVERTERS:
                    if not spec.release_api:
                        continue
                    entry: dict[str, Any] = {"id": spec.id, "checked_at": int(now)}
                    try:
                        response = await client.get(spec.release_api)
                        response.raise_for_status()
                        release = response.json()
                        tag = str(release.get("tag_name") or "").strip()
                        if not tag or len(tag) > 64:
                            raise ValueError("GitHub release не содержит корректный tag_name")
                        entry.update({"latest_version": tag.lstrip("v"), "release_url": release.get("html_url"), "release_error": None})
                    except Exception as exc:  # noqa: BLE001
                        entry["release_error"] = f"{type(exc).__name__}: {exc}"[:1200]
                        log.warning("converter release check failed for %s: %s", spec.id, type(exc).__name__)
                    previous = self._states.get(spec.id, {})
                    if "latest_version" not in entry and previous.get("latest_version"):
                        entry["latest_version"] = previous["latest_version"]
                    self._states[spec.id] = {**previous, **entry}
                    checked.append({"id": spec.id, "ok": "release_error" not in entry,
                                    "latest_version": entry.get("latest_version"),
                                    "error": entry.get("release_error")})
            if checked:
                self._last_check = time.time()
            self._save()
            return {"checked": True, "results": checked, **self.catalog()}

    def select(self, converter_id: str) -> dict[str, Any]:
        spec = BY_ID.get(converter_id)
        if spec is None:
            raise ValueError("Неизвестный конвертор")
        latest = str(self._states.get(converter_id, {}).get("latest_version") or "").lstrip("v")
        update_blocked = bool(latest and spec.pinned_version and latest != spec.pinned_version)
        available = not update_blocked and (spec.integration == "ready" or (
            converter_id == "tgconvertor" and self._tgconvertor_python() is not None
        ))
        if not available:
            raise RuntimeError("Адаптер ещё не установлен или не подключён")
        self._selected = converter_id
        self._save()
        return self.catalog()

    def update_error_log(self, converter_id: str) -> str:
        if converter_id not in BY_ID:
            return "Неизвестный конвертор"
        state = self._states.get(converter_id, {})
        return str(state.get("install_log") or state.get("error") or "Журнал установки отсутствует.")
