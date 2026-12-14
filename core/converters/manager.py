"""Каталог, проверка релизов и изолированная установка конвертеров."""

from __future__ import annotations

import asyncio
import hashlib
import importlib.util
import json
import logging
import os
import platform
import re
import shutil
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import unquote

import httpx

from . import androidteleporter_adapter, opentele2_adapter
from .bridge import worker_env
from .registry import BY_ID, CONVERTERS, WheelArtifact, release_candidates
from .tgconvertor_adapter import in_process_tgconvertor_version

log = logging.getLogger(__name__)
COOLDOWN_SECONDS = 3600
PYPI_JSON = "https://pypi.org/pypi/tgconvertor/0.3.0/json"
PYPI_PROJECT_JSON = "https://pypi.org/pypi/tgconvertor/json"
TGCONVERTOR_VERSION = "0.3.0"
MAX_WHEEL_BYTES = 64 * 1024 * 1024
TG_SMOKE = (
    "import asyncio; from TGConvertor import __version__, SessionManager, convert; "
    "m=SessionManager(dc_id=2, auth_key=bytes(range(256)), user_id=123456789); "
    "s=m.to_telethon_string(); "
    "g=asyncio.run(convert(s, 'telethon', 'gramjs', input_type='string')); "
    "assert isinstance(g, str) and len(g) > 32; print(__version__)"
)


@dataclass(frozen=True)
class InstallPlan:
    """Что именно ставится в отдельное окружение и как это проверить."""

    pypi_json: str
    version: str
    smoke: str
    success_line: str
    uses_panel_deps: bool = False


INSTALL_PLANS: dict[str, InstallPlan] = {
    "tgconvertor": InstallPlan(
        PYPI_JSON, TGCONVERTOR_VERSION, TG_SMOKE, TGCONVERTOR_VERSION,
    ),
    "opentele2": InstallPlan(
        "https://pypi.org/pypi/opentele2/2.0.0/json", "2.0.0",
        opentele2_adapter.SMOKE, "OK", uses_panel_deps=True,
    ),
    "android-teleporter": InstallPlan(
        "https://pypi.org/pypi/AndroidTelePorter/1.2.1/json", "1.2.1",
        androidteleporter_adapter.SMOKE, "OK", uses_panel_deps=True,
    ),
}

_PLATFORM_TAGS = {
    ("windows", "amd64"): "win_amd64",
    ("windows", "x86_64"): "win_amd64",
    ("windows", "arm64"): "win_arm64",
    ("darwin", "x86_64"): "macosx_10_12_x86_64",
    ("darwin", "arm64"): "macosx_11_0_arm64",
    ("linux", "x86_64"): "manylinux_2_17_x86_64",
    ("linux", "amd64"): "manylinux_2_17_x86_64",
    ("linux", "aarch64"): "manylinux_2_17_aarch64",
    ("linux", "arm64"): "manylinux_2_17_aarch64",
    ("linux", "armv7l"): "manylinux_2_17_armv7l",
    ("linux", "i686"): "manylinux_2_12_i686",
    ("linux", "i386"): "manylinux_2_12_i686",
}

_MUSL_TAGS = {
    ("linux", "x86_64"): "musllinux_1_2_x86_64",
    ("linux", "amd64"): "musllinux_1_2_x86_64",
    ("linux", "aarch64"): "musllinux_1_2_aarch64",
    ("linux", "arm64"): "musllinux_1_2_aarch64",
}


def _repo_from_url(url: str) -> str | None:
    match = re.search(r"/repos/([^/]+)/([^/]+)(?:/|$)", url)
    return f"https://github.com/{match.group(1)}/{match.group(2)}" if match else None


def _is_termux() -> bool:
    if os.environ.get("TERMUX_VERSION"):
        return True
    return "/com.termux/" in os.environ.get("PREFIX", "")


def select_artifact(
    artifacts: tuple[WheelArtifact, ...],
    *,
    system: str | None = None,
    machine: str | None = None,
    libc: str | None = None,
    termux: bool | None = None,
) -> WheelArtifact | None:
    """Выбрать разрешённый wheel под текущую платформу (без pip-резолвера)."""
    if not artifacts:
        return None
    if len(artifacts) == 1 and "py3-none-any" in artifacts[0].filename:
        return artifacts[0]
    if termux is None:
        termux = _is_termux()
    if termux:
        # Termux не принимает manylinux-колёса; нативная сборка не автоматизирована.
        return None
    system = (system or platform.system()).lower()
    machine = (machine or platform.machine()).lower()
    libc = (libc if libc is not None else platform.libc_ver()[0]).lower()
    key = (system, machine)
    tag = _MUSL_TAGS.get(key) if "musl" in libc else None
    tag = tag or _PLATFORM_TAGS.get(key)
    if tag is None:
        return None
    for artifact in artifacts:
        if tag in artifact.filename:
            return artifact
    return None


def install_capable() -> bool:
    """Может ли эта платформа создать отдельный venv для конвертера.

    Во встроенном Android-интерпретаторе venv недоступен: там нет полноценного
    pip и запускается app_process. В Termux/Linux установка работает.
    """
    executable = Path(sys.executable)
    if not executable.is_file() or executable.name in {"app_process", "app_process64"}:
        return False
    return importlib.util.find_spec("venv") is not None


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

    def _state_python(self, converter_id: str) -> Path | None:
        raw = self._states.get(converter_id, {}).get("active_python")
        if not raw:
            return None
        path = Path(str(raw))
        return path if path.is_file() else None

    def converter_python(self, converter_id: str) -> Path | None:
        """Внешний Python изолированного venv; None — адаптер не установлен."""
        return self._state_python(converter_id)

    def converter_in_process(self, converter_id: str) -> bool:
        """TGConvertor, вшитый в приложение (Chaquopy), работает без venv."""
        return converter_id == "tgconvertor" and in_process_tgconvertor_version() is not None

    def converter_available(self, converter_id: str) -> bool:
        return self.converter_python(converter_id) is not None or self.converter_in_process(converter_id)

    @staticmethod
    async def _release_tag(
        client: httpx.AsyncClient, source: str, url: str
    ) -> tuple[str, str | None, str | None]:
        """Возвращает (тег, ссылка на релиз, канонический репозиторий)."""
        if source == "redirect":
            response = await client.get(url, follow_redirects=False)
            if response.status_code not in {301, 302, 303, 307, 308}:
                raise ValueError(f"GitHub вернул HTTP {response.status_code}; релизов не найдено")
            location = response.headers.get("location") or ""
            tag_match = re.search(r"/releases/tag/([^/?#]+)", location)
            repo_match = re.search(r"https?://[^/]+/([^/]+)/([^/]+)/releases/", location)
            if not tag_match:
                raise ValueError("GitHub не вернул тег в редиректе")
            resolved = (
                f"https://github.com/{repo_match.group(1)}/{repo_match.group(2)}"
                if repo_match else None
            )
            tag = unquote(tag_match.group(1))
            release_url = f"{resolved}/releases/tag/{tag}" if resolved else None
            return tag, release_url, resolved
        response = await client.get(url)
        response.raise_for_status()
        resolved = _repo_from_url(str(response.url))
        if source == "tags":
            payload = response.json()
            if not isinstance(payload, list) or not payload:
                raise ValueError("GitHub tags API не вернул теги")
            tag = str(payload[0].get("name") or "").strip()
            if not tag or len(tag) > 64:
                raise ValueError("GitHub tags API не содержит корректный тег")
            release_url = f"{resolved}/releases/tag/{tag}" if resolved else None
            return tag, release_url, resolved
        payload = response.json()
        tag = str(payload.get("tag_name") or "").strip()
        if not tag or len(tag) > 64:
            raise ValueError("GitHub release не содержит корректный tag_name")
        return tag, payload.get("html_url"), resolved

    @staticmethod
    async def _pypi_version(client: httpx.AsyncClient) -> str:
        response = await client.get(
            PYPI_PROJECT_JSON, headers={"Accept": "application/json"}, follow_redirects=True
        )
        response.raise_for_status()
        version = str(response.json().get("info", {}).get("version") or "").strip()
        if not version:
            raise ValueError("PyPI не вернул версию tgconvertor")
        return version

    def catalog(self) -> dict[str, Any]:
        now = time.time()
        rows = []
        bundled_version = in_process_tgconvertor_version()
        for spec in CONVERTERS:
            state = self._states.get(spec.id, {})
            latest = state.get("latest_version")
            installed_version = state.get("installed_version")
            installed = self.converter_available(spec.id)
            if spec.id == "holder-native":
                installed_version = "Встроен"
            elif spec.id == "tgconvertor":
                installed_version = bundled_version or (installed_version if installed else None)
            elif not installed:
                installed_version = None
            latest_mismatch = bool(latest and spec.pinned_version and str(latest).lstrip("v") != spec.pinned_version)
            rows.append({
                **spec.public(),
                "repository": state.get("resolved_repository") or spec.repository,
                "status": self._status(spec.id),
                "reference_version": spec.pinned_version,
                "installed_version": installed_version,
                "selected": self._selected == spec.id,
                "latest_version": latest,
                "update_available": latest_mismatch,
                "release_url": state.get("release_url"),
                "release_source": state.get("release_source"),
                "pypi_version": state.get("pypi_version"),
                "last_error": state.get("error") or state.get("release_error"),
                "last_checked": state.get("checked_at"),
                "can_select": spec.integration == "ready" or installed,
                "install_supported": (
                    spec.id in INSTALL_PLANS
                    and install_capable()
                    and select_artifact(spec.artifacts) is not None
                ),
                "update_action": spec.id != "holder-native",
                "installing": bool(self._install.get("active") and self._install.get("converter_id") == spec.id),
            })
        elapsed = max(0, int(COOLDOWN_SECONDS - (now - self._last_check))) if self._last_check else 0
        return {
            "converters": rows,
            "cooldown_seconds": elapsed,
            "platform": {"system": platform.system(), "machine": platform.machine(),
                         "python": platform.python_version(), "implementation": platform.python_implementation()},
            "install_supported": install_capable(),
            "selected_converter": self._selected,
            "update_mode": "verified_wheel_install",
            "install_progress": dict(self._install),
        }

    def _status(self, converter_id: str) -> str:
        state = self._states.get(converter_id, {})
        if self._install.get("active") and self._install.get("converter_id") == converter_id:
            return "installing"
        if converter_id == "holder-native":
            return "built_in"
        if self.converter_available(converter_id):
            return "installed"
        if state.get("error"):
            return "error"
        if converter_id in INSTALL_PLANS:
            return "not_installed"
        return "not_integrated"

    def _progress(
        self, *, converter_id: str, stage: str, percent: int, message: str,
        log_text: str | None = None,
    ) -> None:
        self._install = {
            "active": True, "converter_id": converter_id, "stage": stage,
            "percent": max(0, min(100, int(percent))), "message": message,
            "log": (log_text or "")[-16000:], "updated_at": int(time.time()),
        }

    async def _run(self, *args: str, timeout: float = 300,
                   env: dict[str, str] | None = None) -> tuple[int, str]:
        proc = await asyncio.create_subprocess_exec(
            *args, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT,
            env=env,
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
        plan = INSTALL_PLANS.get(converter_id)
        if plan is None:
            raise ValueError("Для этого движка установка пока не поддерживается")
        if not install_capable():
            raise ValueError(
                "В этом окружении нельзя создать отдельный venv. "
                "Установка доступна в Termux или Linux-сборке панели."
            )
        spec = BY_ID[converter_id]
        artifact = select_artifact(spec.artifacts)
        if artifact is None:
            raise ValueError(
                f"Для {spec.name} нет проверенного wheel под эту платформу "
                f"({platform.system()} {platform.machine()}); автоматическая сборка не выполняется."
            )
        async with self._lock:
            active_python = self._state_python(converter_id)
            latest = str(self._states.get(converter_id, {}).get("latest_version") or "").lstrip("v")
            if latest and latest != plan.version:
                raise ValueError(
                    f"Найден релиз {latest}, но его wheel ещё не прошёл проверку и закрепление. "
                    "Текущая версия не будет автоматически заменена."
                )
            if active_python and self._states.get(converter_id, {}).get("installed_version") == plan.version:
                return {"installed": True, "already_installed": True, **self.catalog()}

            version_root = self.install_root / "versions"
            version_root.mkdir(parents=True, exist_ok=True)
            env_dir = version_root / f"{converter_id}-{plan.version}-{time.time_ns()}"
            # pip accepts a wheel filename ending in .whl, not the temporary
            # download suffix. Keep the partial download separate until its hash
            # has been verified, then atomically publish the final wheel.
            wheel_download_path = self.install_root / f"{artifact.filename}.download"
            wheel_path = self.install_root / artifact.filename
            log_parts: list[str] = []
            label = spec.name
            self._progress(
                converter_id=converter_id, stage="preparing", percent=5,
                message=f"Подготовка изолированного окружения {label}",
            )
            try:
                self._progress(
                    converter_id=converter_id, stage="metadata", percent=12,
                    message="Проверка метаданных PyPI",
                )
                async with httpx.AsyncClient(timeout=httpx.Timeout(25.0), follow_redirects=False) as client:
                    response = await client.get(plan.pypi_json, headers={"Accept": "application/json"})
                    response.raise_for_status()
                    metadata = response.json()
                    files = metadata.get("urls", [])
                    wheel = next((x for x in files if x.get("filename") == artifact.filename), None)
                    if not wheel:
                        raise RuntimeError("Закреплённый wheel отсутствует в метаданных PyPI")
                    digest = str(wheel.get("digests", {}).get("sha256", "")).lower()
                    if digest != artifact.sha256:
                        raise RuntimeError("SHA-256 PyPI не совпадает с закреплённым значением")
                    size = int(wheel.get("size", 0))
                    if size <= 0 or size > MAX_WHEEL_BYTES:
                        raise RuntimeError("Размер wheel выходит за допустимый предел")
                    self._progress(
                        converter_id=converter_id, stage="download", percent=25,
                        message="Загрузка проверенного wheel",
                    )
                    download = await client.get(str(wheel.get("url")), headers={"Accept": "application/octet-stream"})
                    download.raise_for_status()
                    blob = download.content
                if len(blob) > MAX_WHEEL_BYTES:
                    raise RuntimeError("Загруженный wheel превышает лимит размера")
                actual = hashlib.sha256(blob).hexdigest()
                if actual != artifact.sha256:
                    raise RuntimeError("SHA-256 загруженного wheel не совпадает")
                wheel_download_path.write_bytes(blob)
                wheel_download_path.replace(wheel_path)
                self._progress(
                    converter_id=converter_id, stage="venv", percent=40,
                    message="Создание отдельного Python-окружения",
                )
                code, output = await self._run(sys.executable, "-m", "venv", str(env_dir), timeout=120)
                log_parts.append(output)
                if code != 0:
                    raise RuntimeError("Не удалось создать venv: " + output[-3000:])
                python = env_dir / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
                if not python.is_file():
                    raise RuntimeError("В созданном venv не найден Python")
                self._progress(
                    converter_id=converter_id, stage="install", percent=65,
                    message="Установка wheel без изменения зависимостей панели",
                )
                code, output = await self._run(
                    str(python), "-m", "pip", "install", "--disable-pip-version-check",
                    "--no-index", "--no-deps", str(wheel_path), timeout=180,
                )
                log_parts.append(output)
                if code != 0:
                    raise RuntimeError("Установка wheel завершилась ошибкой: " + output[-5000:])
                self._progress(
                    converter_id=converter_id, stage="smoke_test", percent=88,
                    message="Проверка импорта и версии адаптера",
                )
                env = worker_env() if plan.uses_panel_deps else None
                code, output = await self._run(str(python), "-c", plan.smoke, timeout=60, env=env)
                log_parts.append(output)
                if code != 0 or output.strip().splitlines()[-1:] != [plan.success_line]:
                    raise RuntimeError(f"Smoke-test {label} не пройден: " + output[-3000:])
                previous = self._states.get(converter_id, {}).get("active_python")
                self._states[converter_id] = {
                    **self._states.get(converter_id, {}),
                    "installed_version": plan.version,
                    "active_python": str(python),
                    "previous_python": previous,
                    "error": None,
                    "installed_at": int(time.time()),
                    "wheel_sha256": actual,
                }
                self._save()
                self._install = {"active": False, "converter_id": converter_id,
                                 "stage": "completed", "percent": 100,
                                 "message": f"{label} установлен и прошёл smoke-test",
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

    async def check_updates(
        self, *, force: bool = False, client: httpx.AsyncClient | None = None
    ) -> dict[str, Any]:
        async with self._lock:
            now = time.time()
            if not force and self._last_check and now - self._last_check < COOLDOWN_SECONDS:
                return {"checked": False, "cooldown": int(COOLDOWN_SECONDS - (now - self._last_check)),
                        "results": [], "succeeded": 0, **self.catalog()}
            checked: list[dict[str, Any]] = []
            succeeded = 0
            own_client = client is None
            if own_client:
                client = httpx.AsyncClient(
                    timeout=httpx.Timeout(12.0),
                    headers={"Accept": "application/vnd.github+json",
                             "User-Agent": "Holder-Sfera-ConverterManager"},
                    follow_redirects=True,
                )
            try:
                for spec in CONVERTERS:
                    candidates = release_candidates(spec.release_api)
                    if not candidates:
                        continue
                    entry: dict[str, Any] = {"id": spec.id, "checked_at": int(now)}
                    errors: list[str] = []
                    for source, url in candidates:
                        try:
                            tag, release_url, resolved = await self._release_tag(client, source, url)
                            entry.update({
                                "latest_version": tag.lstrip("v"),
                                "release_url": release_url,
                                "release_source": source,
                                "resolved_repository": resolved,
                                "release_error": None,
                            })
                            succeeded += 1
                            break
                        except Exception as exc:  # noqa: BLE001
                            errors.append(f"{source}: {type(exc).__name__}: {exc}")
                    if errors and "release_error" not in entry:
                        entry["release_error"] = " | ".join(errors)[:1200]
                        log.warning("converter release check failed for %s after %d sources",
                                    spec.id, len(errors))
                    if spec.id == "tgconvertor":
                        try:
                            entry["pypi_version"] = await self._pypi_version(client)
                            entry["pypi_error"] = None
                        except Exception as exc:  # noqa: BLE001
                            entry["pypi_error"] = f"{type(exc).__name__}: {exc}"[:400]
                    previous = self._states.get(spec.id, {})
                    if "latest_version" not in entry and previous.get("latest_version"):
                        entry["latest_version"] = previous["latest_version"]
                    self._states[spec.id] = {**previous, **entry}
                    release_error = entry.get("release_error")
                    checked.append({
                        "id": spec.id,
                        "ok": release_error is None,
                        "source": entry.get("release_source"),
                        "repository": entry.get("resolved_repository") or spec.repository,
                        "latest_version": entry.get("latest_version"),
                        "error": release_error or entry.get("pypi_error"),
                    })
            finally:
                if own_client and client is not None:
                    await client.aclose()
            # Не запускаем часовой cooldown, если все источники промолчали:
            # иначе одна сетевая ошибка скрывает обновления на час.
            if succeeded or not checked:
                self._last_check = time.time()
            self._save()
            return {"checked": bool(checked), "succeeded": succeeded,
                    "results": checked, **self.catalog()}

    def select(self, converter_id: str) -> dict[str, Any]:
        spec = BY_ID.get(converter_id)
        if spec is None:
            raise ValueError("Неизвестный конвертор")
        available = spec.integration == "ready" or self.converter_available(converter_id)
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
