"""Мост к OpenTele2 2.x: tdata ↔ строки Telethon в отдельном окружении.

Воркер запускается изолированным Python, сессии приходят через stdin и
никогда не попадают в argv или журнал. Результат записи tdata проверяется
двумя независимыми читателями: самим OpenTele2 (в воркере) и встроенным
разбором панели (после возврата).
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from core.tdata_read import (
    DEFAULT_LIMITS,
    TdataLimits,
    TdataSession,
    extract_tdata_archive,
)
from core.tdata_write import downgrade_tdata_version

from .bridge import WorkerError, run_worker
from .verify import ConversionVerifyError, verify_tdata_dir, _telethon_parts

WORKER = r'''import asyncio, json, os, sys
from telethon.sessions import StringSession
from opentele2.api import API, UseCurrentSession
from opentele2.td import Account, TDesktop
from opentele2.tl.telethon import TelegramClient

def scrub(text, secrets):
    for secret in secrets:
        if secret:
            text = text.replace(secret, "<session>")
    return text

def _api():
    return API.TelegramDesktop.Generate("windows", "holder-sfera")

def write_action(payload):
    accounts = payload["accounts"]
    api = _api()
    owner = None
    for item in accounts:
        client = TelegramClient(StringSession(item["session"]), api=api)
        client.UserId = int(item["user_id"])
        if owner is None:
            owner = asyncio.run(TDesktop.FromTelethon(client, flag=UseCurrentSession, api=api))
        else:
            asyncio.run(Account.FromTelethon(client, flag=UseCurrentSession, api=api, owner=owner))
    passcode = payload.get("passcode") or None
    owner.SaveTData(payload["output"], passcode)
    check = TDesktop(payload["output"], passcode=passcode)
    expected = {}
    for item in accounts:
        parsed = StringSession(item["session"])
        expected[int(item["user_id"])] = (int(parsed.dc_id), bytes(parsed.auth_key.key))
    loaded = {}
    for account in check.accounts:
        key = account.authKey
        if key is None:
            continue
        loaded[int(account.UserId)] = (int(account.MainDcId), bytes(key.key))
    if len(loaded) != len(expected):
        raise ValueError("tdata: число аккаунтов не совпало")
    for user_id, (dc_id, key) in expected.items():
        if loaded.get(user_id) != (dc_id, key):
            raise ValueError("tdata: ключ или DC аккаунта не совпал")
    return {"ok": True, "accounts": len(loaded)}

def read_action(payload):
    passcode = payload.get("passcode") or None
    td = TDesktop(payload["input"], passcode=passcode)
    api = _api()
    items = []
    for account in td.accounts:
        client = asyncio.run(account.ToTelethon(
            session=StringSession(), flag=UseCurrentSession, api=api,
        ))
        session = client.session
        if session is None or account.UserId is None:
            raise ValueError("tdata: аккаунт без сессии")
        items.append({
            "session": session.save(),
            "user_id": int(account.UserId),
            "dc_id": int(account.MainDcId),
        })
    fd = os.open(payload["output"], os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as handle:
        json.dump(items, handle)
    return {"ok": True, "count": len(items)}

def main():
    payload = json.loads(sys.stdin.read())
    action = payload["action"]
    if action == "write":
        return write_action(payload)
    if action == "read":
        return read_action(payload)
    raise ValueError("неизвестное действие")

try:
    result = main()
    sys.stdout.write(json.dumps(result))
except Exception as exc:
    secrets = []
    try:
        body = locals().get("payload") or {}
        secrets = [str(item.get("session") or "") for item in body.get("accounts", [])]
    except Exception:
        secrets = []
    sys.stderr.write(type(exc).__name__ + ": " + scrub(str(exc), secrets)[:1500])
    raise SystemExit(2)
'''


class OpenTele2Error(WorkerError):
    pass


SMOKE = r'''import asyncio, os, tempfile
from telethon.sessions import StringSession
from telethon.crypto import AuthKey
from opentele2.api import API, UseCurrentSession
from opentele2.td import TDesktop
from opentele2.tl.telethon import TelegramClient

key = bytes(range(256))
source = StringSession()
source.set_dc(2, "149.154.167.51", 443)
source.auth_key = AuthKey(key)
api = API.TelegramDesktop.Generate("windows", "holder-smoke")
client = TelegramClient(StringSession(source.save()), api=api)
client.UserId = 123456789
td = asyncio.run(TDesktop.FromTelethon(client, flag=UseCurrentSession, api=api))
folder = os.path.join(tempfile.mkdtemp(prefix="holder-smoke-"), "tdata")
td.SaveTData(folder)
loaded = TDesktop(folder)
account = loaded.mainAccount
assert account is not None and int(account.UserId) == 123456789
assert int(account.MainDcId) == 2
assert bytes(account.authKey.key) == key
print("OK")
'''


def _require_python(python: Path | None) -> Path:
    if python is None or not Path(python).is_file():
        raise OpenTele2Error("OpenTele2 не установлен")
    return Path(python)


def _check_accounts(accounts: list[dict[str, Any]]) -> list[dict[str, Any]]:
    if not accounts:
        raise OpenTele2Error("Нет аккаунтов для tdata")
    clean: list[dict[str, Any]] = []
    for item in accounts:
        session = str(item.get("session") or "").strip()
        user_id = item.get("user_id")
        if not session or user_id is None:
            raise OpenTele2Error("Для tdata нужна сессия и Telegram user ID")
        _telethon_parts(session)
        clean.append({"session": session, "user_id": int(user_id)})
    return clean


async def write_tdata(
    python: Path | None,
    accounts: list[dict[str, Any]],
    output_dir: Path,
    *,
    passcode: str = "",
    timeout: float = 180.0,
) -> Path:
    """Собрать tdata из строк Telethon и проверить результат."""
    interpreter = _require_python(python)
    clean = _check_accounts(accounts)
    target = Path(output_dir)
    if target.exists():
        raise FileExistsError("Каталог tdata уже существует")
    result = await run_worker(
        interpreter, WORKER,
        {"action": "write", "accounts": clean, "output": str(target),
         "passcode": passcode},
        timeout=timeout, error_type=OpenTele2Error,
    )
    if int(result.get("accounts", 0)) != len(clean):
        raise OpenTele2Error("OpenTele2 записал не все аккаунты")
    # OpenTele2 штампует файлы версией 7.3.1, а клиент 7.2.9 и старше
    # отвергает всё новее себя и показывает вход вместо аккаунтов.
    downgrade_tdata_version(target)
    try:
        verify_tdata_dir(target, clean, passcode=passcode)
    except ConversionVerifyError as exc:
        raise OpenTele2Error(f"tdata не прошёл проверку: {exc}") from exc
    return target


async def read_tdata(
    python: Path | None,
    tdata_dir: Path,
    output_json: Path,
    *,
    passcode: str = "",
    timeout: float = 180.0,
) -> list[dict[str, Any]]:
    """Прочитать каталог tdata и записать сессии в закрытый JSON.

    Сами сессии остаются в файле `output_json`; вызывающая сторона обязана
    удалить его после импорта.
    """
    interpreter = _require_python(python)
    source = Path(tdata_dir)
    if not source.is_dir():
        raise OpenTele2Error("Каталог tdata не найден")
    target = Path(output_json)
    if target.exists():
        raise FileExistsError("Файл результата уже существует")
    await run_worker(
        interpreter, WORKER,
        {"action": "read", "input": str(source), "output": str(target),
         "passcode": passcode},
        timeout=timeout, error_type=OpenTele2Error,
    )
    try:
        raw = json.loads(target.read_text("utf-8"))
    except (OSError, ValueError) as exc:
        raise OpenTele2Error("OpenTele2 не записал результат чтения") from exc
    items: list[dict[str, Any]] = []
    for row in raw if isinstance(raw, list) else []:
        try:
            session = str(row["session"])
            user_id = int(row["user_id"])
            dc_id = int(row["dc_id"])
            _telethon_parts(session)
        except (KeyError, TypeError, ValueError) as exc:
            raise OpenTele2Error("OpenTele2 вернул некорректную сессию") from exc
        items.append({"session": session, "user_id": user_id, "dc_id": dc_id})
    if not items:
        raise OpenTele2Error("В tdata не найдено ни одного аккаунта")
    return items


def read_tdata_archive(
    python: Path | None,
    archive: Path,
    workdir: Path,
    passcode: str = "",
    limits: TdataLimits | None = None,
) -> list[TdataSession]:
    """Адаптер под `TdataImportService`: архив tdata → сессии Telethon.

    Архив распаковывается встроенным безопасным разбором, затем каталог
    читается OpenTele2. Функция синхронная, как и конвертер импорта панели.
    """
    target = Path(workdir)
    interpreter = _require_python(python)
    tdata = extract_tdata_archive(Path(archive), target, limits or DEFAULT_LIMITS)
    output = target / "opentele2-sessions.json"
    try:
        import asyncio

        items = asyncio.run(
            read_tdata(interpreter, tdata, output, passcode=passcode)
        )
    finally:
        output.unlink(missing_ok=True)
    return [
        TdataSession(
            index=index,
            session=str(item["session"]),
            user_id=int(item["user_id"]),
            dc_id=int(item["dc_id"]),
            active=index == 0,
            slot="data" if index == 0 else f"data#{index + 1}",
        )
        for index, item in enumerate(items)
    ]


def import_converter(python: Path | None):
    """Конвертер для `TdataImportService` и `PreviewService`.

    Возвращает функцию с той же сигнатурой, что и `read_tdata_sessions`,
    и помечает её как принимающую лимиты разбора.
    """
    def convert(
        archive: Path, workdir: Path, passcode: str = "", limits: TdataLimits | None = None,
    ) -> list[TdataSession]:
        return read_tdata_archive(python, archive, workdir, passcode, limits)

    convert.accepts_limits = True
    return convert
