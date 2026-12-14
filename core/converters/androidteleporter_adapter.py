"""Мост к AndroidTelePorter 1.2.1: tgnet ↔ строка Telethon.

Пакет импортирует opentele 1.x и lxml только ради метода `to_tdata`, который
нам не нужен: tdata собирает OpenTele2. Воркер подставляет вместо них
минимальные заглушки, пишет `userconfing.xml` стандартной библиотекой и
блокирует `to_tdata`, чтобы чужая несовместимая запись не включилась случайно.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from .bridge import WorkerError, run_worker
from .verify import ConversionVerifyError, telethon_session_meta, _telethon_parts

_SHIMS = r'''import base64, json, os, sys, types
import xml.etree.ElementTree as ET

def install_shims():
    opentele = types.ModuleType("opentele")
    class API:
        class TelegramAndroid:
            def __init__(self, **kwargs):
                self.kwargs = kwargs
    api = types.ModuleType("opentele.api")
    api.API = API
    class AuthKey:
        def __init__(self, *args, **kwargs):
            pass
    class TDesktop:
        def __init__(self, *args, **kwargs):
            pass
    class Account:
        def __init__(self, *args, **kwargs):
            pass
    class AuthKeyType:
        ReadFromFile = 0
    td = types.ModuleType("opentele.td")
    td.AuthKey, td.TDesktop = AuthKey, TDesktop
    td.Account, td.AuthKeyType = Account, AuthKeyType
    configs = types.ModuleType("opentele.td.configs")
    class DcId(int):
        pass
    configs.DcId = DcId
    td.configs = configs
    opentele.api, opentele.td = api, td
    etree = types.ModuleType("lxml.etree")
    etree.Element = ET.Element
    etree.SubElement = ET.SubElement
    etree.ElementTree = ET.ElementTree
    lxml = types.ModuleType("lxml")
    lxml.etree = etree
    sys.modules.update({
        "opentele": opentele, "opentele.api": api, "opentele.td": td,
        "opentele.td.configs": configs, "lxml": lxml, "lxml.etree": etree,
    })

def write_userconfig(userconfig_manager, path):
    os.makedirs(path, exist_ok=True)
    root = ET.Element("map")
    element = ET.SubElement(root, "string")
    element.set("name", "user")
    element.text = base64.b64encode(
        userconfig_manager.to_telethon_user()._bytes()
    ).decode("utf-8")
    ET.ElementTree(root).write(
        os.path.join(path, "userconfing.xml"), encoding="utf-8",
        xml_declaration=True,
    )
'''

WORKER = _SHIMS + r'''
install_shims()
from AndroidTelePorter import AndroidSession
from AndroidTelePorter import androidsession as android_module

android_module.write_userconfig = write_userconfig

def _blocked_tdata(self, *args, **kwargs):
    raise RuntimeError("to_tdata отключён: tdata собирает OpenTele2")

AndroidSession.to_tdata = _blocked_tdata

import sqlite3, tempfile
from telethon.sessions import StringSession

def split_session(text):
    parsed = StringSession(text)
    key = parsed.auth_key.key if parsed.auth_key is not None else b""
    if len(key) != 256 or not any(key):
        raise ValueError("сессия без корректного ключа")
    return int(parsed.dc_id), bytes(key)

def read_back(path):
    conn = sqlite3.connect(path)
    try:
        return conn.execute("SELECT dc_id, auth_key FROM sessions").fetchone()
    finally:
        conn.close()

def to_tgnet(payload):
    dc_id, key = split_session(payload["session"])
    user_id = int(payload["user_id"])
    session = AndroidSession.from_manual(auth_key=key, dc_id=dc_id, user_id=user_id)
    session.to_tgnet(payload["output"])
    tgnet = os.path.join(payload["output"], "files", "tgnet.dat")
    userconfig = os.path.join(payload["output"], "shared_prefs", "userconfing.xml")
    if not os.path.isfile(tgnet) or not os.path.isfile(userconfig):
        raise ValueError("tgnet: файлы не созданы")
    restored = AndroidSession.from_tgnet(tgnet, userconfig)
    check = os.path.join(tempfile.mkdtemp(prefix="holder-tgnet-"), "check.session")
    restored.to_telethon(check)
    row = read_back(check)
    if row is None or int(row[0]) != dc_id or bytes(row[1]) != key:
        raise ValueError("tgnet: ключ или DC не совпал")
    return {"ok": True, "dc_id": dc_id, "user_id": user_id}

def from_tgnet(payload):
    session = AndroidSession.from_tgnet(payload["tgnet"], payload["userconfig"])
    session.to_telethon(payload["output"])
    model = session._tgnet_manager.session
    config = session._userconfig_manager.userconfig
    dc_id = int(model.dc_id)
    user_id = int(config.id) if config.id else 0
    row = read_back(payload["output"])
    if row is None or int(row[0]) != dc_id:
        raise ValueError("tgnet: DC не совпал с файлом сессии")
    return {
        "ok": True, "user_id": user_id, "dc_id": dc_id,
        "bot": bool(config.bot),
    }

def main():
    payload = json.loads(sys.stdin.read())
    action = payload["action"]
    if action == "to_tgnet":
        return to_tgnet(payload)
    if action == "from_tgnet":
        return from_tgnet(payload)
    raise ValueError("неизвестное действие")

try:
    result = main()
    sys.stdout.write(json.dumps(result))
except Exception as exc:
    secrets = []
    try:
        body = locals().get("payload") or {}
        secrets = [str(body.get("session") or "")]
    except Exception:
        secrets = []
    text = str(exc)[:1500]
    for secret in secrets:
        if secret:
            text = text.replace(secret, "<session>")
    sys.stderr.write(type(exc).__name__ + ": " + text)
    raise SystemExit(2)
'''


class AndroidTelePorterError(WorkerError):
    pass


SMOKE = _SHIMS + r'''
install_shims()
import os, sqlite3, tempfile
from AndroidTelePorter import AndroidSession
from AndroidTelePorter import androidsession as android_module

android_module.write_userconfig = write_userconfig

work = tempfile.mkdtemp(prefix="holder-atp-smoke-")
key = bytes(range(256))
session = AndroidSession.from_manual(auth_key=key, dc_id=2, user_id=123456789)
session.to_telethon(os.path.join(work, "direct.session"))
session.to_tgnet(os.path.join(work, "android"))
restored = AndroidSession.from_tgnet(
    os.path.join(work, "android", "files", "tgnet.dat"),
    os.path.join(work, "android", "shared_prefs", "userconfing.xml"),
)
restored.to_telethon(os.path.join(work, "restored.session"))

for name in ("direct.session", "restored.session"):
    conn = sqlite3.connect(os.path.join(work, name))
    try:
        row = conn.execute("SELECT dc_id, auth_key FROM sessions").fetchone()
    finally:
        conn.close()
    assert row is not None and int(row[0]) == 2 and bytes(row[1]) == key, name
print("OK")
'''


def _require_python(python: Path | None) -> Path:
    if python is None or not Path(python).is_file():
        raise AndroidTelePorterError("AndroidTelePorter не установлен")
    return Path(python)


async def to_tgnet(
    python: Path | None,
    session: str,
    user_id: int,
    output_dir: Path,
    *,
    timeout: float = 120.0,
) -> dict[str, Any]:
    """Собрать Android tgnet-набор (`files/` + `shared_prefs/`) из сессии.

    Returns:
        Метаданные аккаунта: `user_id`, `dc_id`.
    """
    interpreter = _require_python(python)
    if user_id is None:
        raise AndroidTelePorterError("Для tgnet нужен Telegram user ID")
    source_dc, _ = _telethon_parts(session)
    target = Path(output_dir)
    if target.exists():
        raise FileExistsError("Каталог результата уже существует")
    result = await run_worker(
        interpreter, WORKER,
        {"action": "to_tgnet", "session": session,
         "user_id": int(user_id), "output": str(target)},
        timeout=timeout, error_type=AndroidTelePorterError,
    )
    if int(result.get("dc_id", 0)) != source_dc:
        raise AndroidTelePorterError("AndroidTelePorter перепутал DC аккаунта")
    if not (target / "files" / "tgnet.dat").is_file():
        raise AndroidTelePorterError("AndroidTelePorter не создал tgnet.dat")
    return {"user_id": int(result.get("user_id", user_id)), "dc_id": source_dc}


async def from_tgnet(
    python: Path | None,
    tgnet_path: Path,
    userconfig_path: Path,
    output_session: Path,
    *,
    timeout: float = 120.0,
) -> dict[str, Any]:
    """Прочитать Android tgnet-набор и записать Telethon `.session`.

    Returns:
        Метаданные аккаунта: `user_id`, `dc_id`, `bot`.
    """
    interpreter = _require_python(python)
    tgnet = Path(tgnet_path)
    userconfig = Path(userconfig_path)
    if not tgnet.is_file() or not userconfig.is_file():
        raise AndroidTelePorterError("Нужны tgnet.dat и userconfing.xml")
    target = Path(output_session)
    if target.exists():
        raise FileExistsError("Файл сессии уже существует")
    result = await run_worker(
        interpreter, WORKER,
        {"action": "from_tgnet", "tgnet": str(tgnet),
         "userconfig": str(userconfig), "output": str(target)},
        timeout=timeout, error_type=AndroidTelePorterError,
    )
    try:
        dc_id, _ = telethon_session_meta(target)
    except ConversionVerifyError as exc:
        target.unlink(missing_ok=True)
        raise AndroidTelePorterError(f"tgnet дал битую сессию: {exc}") from exc
    if dc_id != int(result.get("dc_id", 0)):
        target.unlink(missing_ok=True)
        raise AndroidTelePorterError("DC в сессии не совпал с заголовком tgnet")
    return {
        "user_id": int(result.get("user_id", 0)),
        "dc_id": dc_id,
        "bot": bool(result.get("bot")),
    }
