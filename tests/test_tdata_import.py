"""TData: разбор архива, фоновый импорт, статусы и API."""

from __future__ import annotations

import asyncio
import hashlib
import os
import struct
import tarfile
import time
import zipfile
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from telethon.crypto import AuthKey
from telethon.crypto.aes import AES
from telethon.sessions import StringSession

from core import accounts as repo
from core.auth_fsm import AuthService
from core.avatars import AvatarStore
from core.errors import TDataConversionError
from core.tdata_import import TdataImportService
from core.tdata_read import read_tdata_session, read_tdata_sessions
from core.telethon_import import ImportResult, TelethonImportService
from tests.test_telethon_import import ImportPort, make_settings
from tests.test_web import FakePort, csrf, login
from web.app import create_app

API_HASH = "0123456789abcdef0123456789abcdef"
DC_ADDRESS = {
    1: "149.154.175.53",
    2: "149.154.167.51",
    3: "149.154.175.100",
    4: "149.154.167.91",
    5: "91.108.56.130",
}


def qba(data: bytes) -> bytes:
    return len(data).to_bytes(4, "big") + data


def oldmtp_keys(key: bytes, msg_key: bytes) -> tuple[bytes, bytes]:
    x = 8
    head = msg_key[:16]
    a = hashlib.sha1(head + key[x:x + 32]).digest()
    b = hashlib.sha1(key[x + 32:x + 48] + head + key[x + 48:x + 64]).digest()
    c = hashlib.sha1(key[x + 64:x + 96] + head).digest()
    d = hashlib.sha1(head + key[x + 96:x + 128]).digest()
    return a[:8] + b[8:20] + c[4:16], a[8:20] + b[:8] + c[16:20] + d[:8]


def local_key(salt: bytes, passcode: str) -> bytes:
    material = hashlib.sha512(salt)
    material.update(passcode.encode("utf-8"))
    material.update(salt)
    rounds = 100000 if passcode else 1
    return hashlib.pbkdf2_hmac("sha512", material.digest(), salt, rounds, 256)


def encrypted_blob(inner: bytes, key: bytes) -> bytes:
    plain = b"\0\0\0\0" + inner
    plain += b"\0" * ((-len(plain)) % 16)
    plain = len(plain).to_bytes(4, "little") + plain[4:]
    msg_key = hashlib.sha1(plain).digest()[:16]
    aes_key, aes_iv = oldmtp_keys(key, msg_key)
    return msg_key + AES.encrypt_ige(plain, aes_key, aes_iv)


def tdf_file(content: bytes, version: int = 3000000) -> bytes:
    return (
        b"TDF$"
        + version.to_bytes(4, "little")
        + content
        + hashlib.md5(
            content
            + len(content).to_bytes(4, "little")
            + version.to_bytes(4, "little")
            + b"TDF$"
        ).digest()
    )


def file_part(name: str) -> str:
    value = int.from_bytes(hashlib.md5(name.encode()).digest(), "little")
    letters = []
    for _ in range(16):
        digit = value & 0xF
        letters.append("0123456789ABCDEF"[digit])
        value >>= 4
    return "".join(letters)


def auth_payload(
    dc_id: int,
    key: bytes,
    user_id: int = 777,
    *,
    wide: bool = False,
    destroy: bool = True,
) -> bytes:
    if wide:
        data = (
            struct.pack(">ii", -1, -1)
            + struct.pack(">Q", user_id)
            + struct.pack(">i", dc_id)
        )
    else:
        data = struct.pack(">ii", user_id, dc_id)
    data += struct.pack(">i", 1) + struct.pack(">i", dc_id) + key
    if destroy:
        data += struct.pack(">i", 0)
    return data


def legacy_local_key(salt: bytes, passcode: str) -> bytes:
    rounds = 4000 if passcode else 4
    return hashlib.pbkdf2_hmac(
        "sha1", passcode.encode("utf-8"), salt, rounds, 136
    )


def make_tdata(
    root: Path,
    *,
    passcode: str = "",
    dc_id: int = 2,
    key: bytes | None = None,
    user_id: int = 777,
    wide: bool = False,
    auth_prefix: bytes = b"",
    destroy: bool = True,
    version: int = 3000000,
    legacy: bool = False,
) -> tuple[Path, bytes]:
    key = key or os.urandom(256)
    tdata = root / "tdata"
    tdata.mkdir(parents=True)
    salt = os.urandom(32)
    passkey = (
        legacy_local_key(salt, passcode)
        if legacy
        else local_key(salt, passcode)
    )
    local = os.urandom(256)
    info_inner = struct.pack(">i", 1) + struct.pack(">i", 0) + struct.pack(">i", 0)
    key_blob = encrypted_blob(local, passkey)
    info_blob = encrypted_blob(info_inner, local)
    (tdata / "key_datas").write_bytes(
        tdf_file(qba(salt) + qba(key_blob) + qba(info_blob), version=version)
    )
    payload = auth_payload(dc_id, key, user_id, wide=wide, destroy=destroy)
    auth_inner = auth_prefix + struct.pack(">i", 75) + qba(payload)
    auth_blob = encrypted_blob(auth_inner, local)
    (tdata / (file_part("data") + "s")).write_bytes(
        tdf_file(qba(auth_blob), version=version)
    )
    return tdata, key


def make_tdata_multi(root: Path, count: int, *, passcode: str = "") -> list[bytes]:
    tdata = root / "tdata"
    tdata.mkdir(parents=True)
    salt = os.urandom(32)
    passkey = local_key(salt, passcode)
    local = os.urandom(256)
    info = struct.pack(">i", count)
    info += b"".join(struct.pack(">i", index) for index in range(count))
    info += struct.pack(">i", 0)
    keys: list[bytes] = []
    for index in range(count):
        key = os.urandom(256)
        keys.append(key)
        stem = "data" if index == 0 else f"data#{index + 1}"
        auth_inner = struct.pack(">i", 75) + qba(auth_payload(2, key, 700 + index))
        auth_blob = encrypted_blob(auth_inner, local)
        (tdata / (file_part(stem) + "s")).write_bytes(tdf_file(qba(auth_blob)))
    key_blob = encrypted_blob(local, passkey)
    info_blob = encrypted_blob(info, local)
    (tdata / "key_datas").write_bytes(
        tdf_file(qba(salt) + qba(key_blob) + qba(info_blob))
    )
    return keys


def zip_dir(source: Path, target: Path, prefix: str = "") -> Path:
    with zipfile.ZipFile(target, "w") as bundle:
        for path in source.rglob("*"):
            if path.is_file():
                bundle.write(path, prefix + str(path.relative_to(source)))
    return target


def make_archive(tmp_path: Path, name: str = "tdata.zip", **kwargs) -> tuple[Path, bytes]:
    tdata, key = make_tdata(tmp_path / "src", **kwargs)
    archive = zip_dir(tdata, tmp_path / name, prefix="tdata/")
    return archive, key


def run(coro):
    return asyncio.run(coro)


def run_start(service, archive, work, **kwargs):
    async def scenario():
        job_id = await service.start(archive, work, **kwargs)
        return await service.wait(job_id)
    return scenario()


def code_of(exc: pytest.ExceptionInfo) -> str:
    return exc.value.error_code


class FakeImportPort(ImportPort):
    def __init__(self, session, api_id, api_hash, **opts):
        super().__init__(session, api_id, api_hash, **opts)


def importer_for(db, vault, tmp_path, **opts):
    settings = make_settings(tmp_path, api_id=11, api_hash=API_HASH)
    ports: list[FakeImportPort] = []

    def factory(session, api_id, api_hash):
        port = FakeImportPort(session, api_id, api_hash, **opts)
        ports.append(port)
        return port

    service = TelethonImportService(
        db, vault, factory, AvatarStore(tmp_path / "avatars"), settings
    )
    return service, ports, settings


# --- разбор TData --------------------------------------------------------


def test_plain_tdata_becomes_session(tmp_path):
    archive, key = make_archive(tmp_path)
    result = read_tdata_session(archive, tmp_path / "work")
    session = StringSession(result)
    assert session.dc_id == 2
    assert session.server_address == DC_ADDRESS[2]
    assert session.auth_key.key == key


def test_legacy_kdf_without_passcode(tmp_path):
    tdata, key = make_tdata(tmp_path / "src", legacy=True, version=1000000)
    archive = zip_dir(tdata, tmp_path / "legacy.zip", prefix="tdata/")
    result = read_tdata_session(archive, tmp_path / "work")
    assert StringSession(result).auth_key.key == key


def test_legacy_kdf_with_passcode(tmp_path):
    tdata, key = make_tdata(
        tmp_path / "src", passcode="1234", legacy=True, version=1000000
    )
    archive = zip_dir(tdata, tmp_path / "legacy-pass.zip", prefix="tdata/")
    with pytest.raises(TDataConversionError) as info:
        read_tdata_session(archive, tmp_path / "work")
    assert code_of(info) == "ENCRYPTED_TDATA"
    result = read_tdata_session(archive, tmp_path / "work2", "1234")
    assert StringSession(result).auth_key.key == key


def test_wide_user_id_and_offset_auth_block(tmp_path):
    wide_id = 8_000_000_000
    tdata, key = make_tdata(
        tmp_path / "src",
        user_id=wide_id,
        wide=True,
        destroy=False,
        auth_prefix=struct.pack(">ii", 999, 0),
    )
    archive = zip_dir(tdata, tmp_path / "wide.zip", prefix="tdata/")
    sessions = read_tdata_sessions(archive, tmp_path / "work")
    assert len(sessions) == 1
    assert sessions[0].user_id == wide_id
    assert sessions[0].dc_id == 2
    assert StringSession(sessions[0].session).auth_key.key == key


def test_broken_authorization_block_is_rejected():
    from core.tdata_read import _find_mtp_authorization

    assert _find_mtp_authorization(b"\x00\x00\x00\x4b\x00\x00\x01\x00short") is None
    assert _find_mtp_authorization(bytearray(b"\x00\x00\x00\x4b" * 8)) is None


def test_multiple_accounts_are_returned(tmp_path):
    keys = make_tdata_multi(tmp_path / "src", 2)
    archive = zip_dir(tmp_path / "src" / "tdata", tmp_path / "multi.zip", prefix="tdata/")
    from core.tdata_read import read_tdata_sessions

    sessions = read_tdata_sessions(archive, tmp_path / "work")
    assert [item.index for item in sessions] == [0, 1]
    assert [StringSession(item.session).auth_key.key for item in sessions] == keys


def test_passcode_protected_tdata(tmp_path):
    archive, key = make_archive(tmp_path / "src", passcode="1234")
    with pytest.raises(TDataConversionError) as info:
        read_tdata_session(archive, tmp_path / "work")
    assert code_of(info) == "ENCRYPTED_TDATA"
    with pytest.raises(TDataConversionError) as info:
        read_tdata_session(archive, tmp_path / "work2", "bad")
    assert code_of(info) == "WRONG_LOCAL_PASSCODE"
    session = StringSession(read_tdata_session(archive, tmp_path / "work3", "1234"))
    assert session.auth_key.key == key


def test_archive_without_tdata(tmp_path):
    archive = tmp_path / "empty.zip"
    with zipfile.ZipFile(archive, "w") as bundle:
        bundle.writestr("readme.txt", "nothing")
    with pytest.raises(TDataConversionError) as info:
        read_tdata_session(archive, tmp_path / "work")
    assert code_of(info) == "MISSING_TDATA_FILES"


def test_broken_archive_and_unsupported_magic(tmp_path):
    broken = tmp_path / "broken.zip"
    broken.write_bytes(b"not a zip")
    with pytest.raises(TDataConversionError) as info:
        read_tdata_session(broken, tmp_path / "work")
    assert code_of(info) == "INVALID_ARCHIVE"

    tdata = tmp_path / "src" / "tdata"
    tdata.mkdir(parents=True)
    (tdata / "key_datas").write_bytes(b"OLD!" + b"\0" * 40)
    archive = zip_dir(tdata, tmp_path / "old.zip", prefix="tdata/")
    with pytest.raises(TDataConversionError) as info:
        read_tdata_session(archive, tmp_path / "work2")
    assert code_of(info) == "UNSUPPORTED_TDATA_VERSION"


def test_zip_slip_is_rejected(tmp_path):
    archive = tmp_path / "evil.zip"
    with zipfile.ZipFile(archive, "w") as bundle:
        bundle.writestr("../escape.txt", "bad")
    with pytest.raises(TDataConversionError) as info:
        read_tdata_session(archive, tmp_path / "work")
    assert code_of(info) == "INVALID_ARCHIVE"
    assert not (tmp_path / "escape.txt").exists()


def test_tar_symlink_is_rejected(tmp_path):
    archive = tmp_path / "evil.tar.gz"
    with tarfile.open(archive, "w:gz") as bundle:
        info = tarfile.TarInfo("tdata/link")
        info.type = tarfile.SYMTYPE
        info.linkname = "/etc/passwd"
        bundle.addfile(info)
    with pytest.raises(TDataConversionError) as info:
        read_tdata_session(archive, tmp_path / "work")
    assert code_of(info) == "INVALID_ARCHIVE"


def test_targz_archive_is_supported(tmp_path):
    tdata, key = make_tdata(tmp_path / "src")
    archive = tmp_path / "tdata.tar.gz"
    with tarfile.open(archive, "w:gz") as bundle:
        for path in tdata.rglob("*"):
            if path.is_file():
                bundle.add(path, arcname=str(Path("tdata") / path.relative_to(tdata)))
    session = StringSession(read_tdata_session(archive, tmp_path / "work"))
    assert session.auth_key.key == key


# --- фоновый импорт ------------------------------------------------------


def test_service_completes_and_cleans_up(db, vault, tmp_path):
    importer, ports, settings = importer_for(db, vault, tmp_path)
    service = TdataImportService(db, importer, settings)
    archive, key = make_archive(tmp_path / "src")
    work = tmp_path / "uploads" / "job"

    data = run(run_start(service, archive, work))

    assert data["status"] == "completed" and data["account_id"]
    row = repo.get_account(db.conn, data["account_id"])
    assert row["auth_state"] == repo.READY
    assert row["source_type"] == "tdata"
    assert row["tg_user_id"] == 777
    assert StringSession(repo.load_session(db.conn, row["id"], vault)).auth_key.key == key
    assert ports[0].closed and not work.exists()


def test_journal_has_no_secrets(db, vault, tmp_path):
    importer, _, settings = importer_for(db, vault, tmp_path)
    service = TdataImportService(db, importer, settings)
    archive, _key = make_archive(tmp_path / "src", passcode="supersecret")

    data = run(run_start(
        service, archive, tmp_path / "work",
        passcode="supersecret", api_id=5, api_hash=API_HASH,
    ))

    assert data["status"] == "completed"
    session = repo.load_session(db.conn, data["account_id"], vault)
    text = " ".join(str(tuple(row)) for row in db.conn.execute("SELECT event, meta FROM logs"))
    assert "tdata_import" in text
    assert "supersecret" not in text
    assert API_HASH not in text
    assert session[:32] not in text


def test_converter_with_limits_flag_receives_limits(db, vault, tmp_path):
    importer, _, settings = importer_for(db, vault, tmp_path)
    seen = {}

    def converter(archive, workdir, passcode, limits):
        seen["limits"] = limits
        return make_string_session()

    converter.accepts_limits = True
    service = TdataImportService(db, importer, settings, converter=converter)
    work = tmp_path / "uploads" / "job-limits"
    work.mkdir(parents=True)
    (work / "archive.zip").write_bytes(b"x")

    data = run(run_start(service, work / "archive.zip", work))

    assert data["status"] == "completed"
    assert seen["limits"] is not None


real_python = os.environ.get("HOLDER_TEST_OPENTELE2_PYTHON")


@pytest.mark.skipif(
    not real_python, reason="нужен установленный OpenTele2 (HOLDER_TEST_OPENTELE2_PYTHON)"
)
def test_opentele2_engine_import_end_to_end(db, vault, tmp_path):
    """Настоящий OpenTele2: собрать tdata движком и импортировать его через сервис."""
    from core.converters import opentele2_adapter

    importer, _, settings = importer_for(db, vault, tmp_path)
    session = make_string_session()
    python = Path(real_python)
    source = tmp_path / "opentele2-src"
    asyncio.run(
        opentele2_adapter.write_tdata(
            python, [{"session": session, "user_id": 42424242}], source
        )
    )
    archive = zip_dir(source, tmp_path / "opentele2.zip", prefix="tdata/")
    service = TdataImportService(db, importer, settings)
    work = tmp_path / "uploads" / "job-opentele2"
    work.mkdir(parents=True)

    data = run(
        run_start(
            service, archive, work,
            converter=opentele2_adapter.import_converter(python),
        )
    )

    assert data["status"] == "completed", data
    assert data["total"] == 1


def test_service_reports_conversion_error(db, vault, tmp_path):
    importer, _, settings = importer_for(db, vault, tmp_path)

    def broken(archive, workdir, passcode):
        raise TDataConversionError("WRONG_LOCAL_PASSCODE")

    service = TdataImportService(db, importer, settings, converter=broken)
    work = tmp_path / "uploads" / "job"
    work.mkdir(parents=True)
    (work / "archive.zip").write_bytes(b"x")

    data = run(run_start(service, work / "archive.zip", work))

    assert data["status"] == "failed"
    assert data["error_code"] == "WRONG_LOCAL_PASSCODE"
    assert not work.exists()


def test_service_reports_timeout_and_duplicate(db, vault, tmp_path):
    importer, _, settings = importer_for(db, vault, tmp_path)
    object.__setattr__(settings, "tdata_timeout", 0.05)

    def slow(archive, workdir, passcode):
        time.sleep(0.2)
        return "session"

    service = TdataImportService(db, importer, settings, converter=slow)
    work = tmp_path / "a"
    work.mkdir()
    (work / "x.zip").write_bytes(b"x")
    data = run(run_start(service, work / "x.zip", work))
    assert data["status"] == "failed" and data["error_code"] == "TIMEOUT"

    object.__setattr__(settings, "tdata_timeout", 5)
    service._converter = lambda archive, workdir, passcode: make_string_session()
    first = run(run_start(service, archive_path(tmp_path, "1.zip"), folder(tmp_path, "b")))
    second = run(run_start(service, archive_path(tmp_path, "2.zip"), folder(tmp_path, "c")))
    assert first["status"] == "completed"
    assert second["status"] == "failed" and second["error_code"] == "DUPLICATE_ACCOUNT"


def archive_path(tmp_path, name):
    path = tmp_path / name
    path.write_bytes(b"x")
    return path


def folder(tmp_path, name):
    path = tmp_path / name
    path.mkdir()
    return path


class RecordingImporter:
    def __init__(self, db, vault, *, fail_on: set[int] | None = None):
        self.db = db
        self.vault = vault
        self.calls: list[str] = []
        self.fail_on = fail_on or set()

    async def import_tdata(self, session, **kwargs):
        number = len(self.calls) + 1
        self.calls.append(session)
        if number in self.fail_on:
            from core.errors import ImportSessionError

            raise ImportSessionError("DUPLICATE_ACCOUNT")
        account_id = repo.create_account(self.db, f"+7999000{number:04d}")
        repo.mark_ready(
            self.db, account_id, self.vault,
            session=session, dc_id=2,
            profile={"id": 700 + number, "username": f"u{number}",
                     "first_name": "И", "last_name": str(number)},
        )
        return ImportResult(account_id, "tdata", True)


def test_service_imports_all_accounts(db, vault, tmp_path):
    keys = make_tdata_multi(tmp_path / "src", 2)
    archive = zip_dir(tmp_path / "src" / "tdata", tmp_path / "multi.zip", prefix="tdata/")
    importer = RecordingImporter(db, vault)
    service = TdataImportService(db, importer, make_settings(tmp_path))

    data = run(run_start(service, archive, tmp_path / "work"))

    assert data["status"] == "completed"
    assert data["total"] == 2 and len(data["account_ids"]) == 2
    assert data.get("errors", []) == [] and len(importer.calls) == 2
    stored = [StringSession(repo.load_session(db.conn, item, vault)).auth_key.key
              for item in data["account_ids"]]
    assert stored == keys


def test_service_keeps_partial_success(db, vault, tmp_path):
    make_tdata_multi(tmp_path / "src", 2)
    archive = zip_dir(tmp_path / "src" / "tdata", tmp_path / "multi.zip", prefix="tdata/")
    importer = RecordingImporter(db, vault, fail_on={2})
    service = TdataImportService(db, importer, make_settings(tmp_path))

    data = run(run_start(service, archive, tmp_path / "work"))

    assert data["status"] == "completed"
    assert len(data["account_ids"]) == 1
    assert data["errors"][0]["error_code"] == "DUPLICATE_ACCOUNT"
    assert "1 из 2" in data["message"]


def test_service_all_failed(db, vault, tmp_path):
    make_tdata_multi(tmp_path / "src", 2)
    archive = zip_dir(tmp_path / "src" / "tdata", tmp_path / "multi.zip", prefix="tdata/")
    importer = RecordingImporter(db, vault, fail_on={1, 2})
    service = TdataImportService(db, importer, make_settings(tmp_path))

    data = run(run_start(service, archive, tmp_path / "work"))

    assert data["status"] == "failed"
    assert data["error_code"] == "DUPLICATE_ACCOUNT"
    assert len(data["errors"]) == 2


def test_status_unknown(db, vault, tmp_path):
    importer, _, settings = importer_for(db, vault, tmp_path)
    service = TdataImportService(db, importer, settings)
    assert service.status("missing") is None


# --- HTTP ----------------------------------------------------------------


@pytest.fixture()
def api(db, vault, tmp_path):
    importer, ports, settings = importer_for(db, vault, tmp_path)
    service = TdataImportService(
        db, importer, settings,
        converter=lambda archive, workdir, passcode: make_string_session(),
    )
    app = create_app(
        settings, db, vault, AuthService(db, vault, FakePort),
        importer=importer, tdata=service,
    )
    client = TestClient(app, base_url="http://127.0.0.1:8081", follow_redirects=False)
    login(client)
    client.ports = ports
    client.settings = settings
    return client


def make_string_session() -> str:
    session = StringSession()
    session.set_dc(2, DC_ADDRESS[2], 443)
    session.auth_key = AuthKey(os.urandom(256))
    return session.save()


def post_archive(client, name="tdata.zip", content=b"PK", token=True):
    headers = {"X-CSRF-Token": csrf(client)} if token else {}
    return client.post(
        "/api/accounts/import/tdata",
        files={"file": (name, content, "application/zip")},
        data={"local_passcode": "1234"},
        headers=headers,
    )


def wait_status(client, job_id, timeout=3.0):
    deadline = time.time() + timeout
    while time.time() < deadline:
        response = client.get(f"/api/accounts/import/tdata/status/{job_id}")
        body = response.json()
        if body.get("status") in ("completed", "failed"):
            return body
        time.sleep(0.05)
    raise AssertionError("job did not finish")


def test_api_requires_login_and_csrf(db, vault, tmp_path):
    importer, _, settings = importer_for(db, vault, tmp_path)
    service = TdataImportService(db, importer, settings, converter=lambda *a: make_string_session())
    app = create_app(settings, db, vault, AuthService(db, vault, FakePort), importer=importer, tdata=service)
    anon = TestClient(app, base_url="http://127.0.0.1:8081", follow_redirects=False)
    assert anon.post("/api/accounts/import/tdata", files={"file": ("a.zip", b"x")}).status_code == 401

    client = TestClient(app, base_url="http://127.0.0.1:8081", follow_redirects=False)
    login(client)
    assert post_archive(client, token=False).status_code == 403


def test_api_rejects_uninstalled_engine(api, tmp_path, monkeypatch):
    import web.routes.tdata as tdata_routes
    from core.converters.manager import ConverterManager

    clean = ConverterManager(tmp_path / "clean-runtime")
    monkeypatch.setattr(tdata_routes, "manager_for", lambda request: clean)
    response = api.post(
        "/api/accounts/import/tdata",
        files={"file": ("tdata.zip", b"PK", "application/zip")},
        data={"engine": "opentele2"},
        headers={"X-CSRF-Token": csrf(api)},
    )
    assert response.status_code == 409
    assert response.json()["error_code"] == "IMPORT_ENGINE_UNAVAILABLE"


def test_api_validation(api):
    assert post_archive(api, name="a.txt").json()["error_code"] == "INVALID_FILE"
    assert post_archive(api, content=b"").json()["error_code"] == "INVALID_ARCHIVE"
    missing = api.post(
        "/api/accounts/import/tdata", data={},
        headers={"X-CSRF-Token": csrf(api)},
    )
    assert missing.json()["error_code"] == "INVALID_FILE"


def test_api_start_status_and_completed_account(api):
    response = post_archive(api)
    assert response.status_code == 200
    body = response.json()
    assert body["success"] is True and body["job_id"]

    status = wait_status(api, body["job_id"])
    assert status["status"] == "completed" and status["success"] is True
    account = status["account"]
    assert account["source_type"] == "tdata"
    assert account["tg_user_id"] == 777
    assert account["phone"] == "+7 ••• 0001"
    assert status["warnings"] == []


def test_api_failed_status(db, vault, tmp_path):
    importer, _, settings = importer_for(db, vault, tmp_path)

    def broken(archive, workdir, passcode):
        raise TDataConversionError("MISSING_TDATA_FILES")

    service = TdataImportService(db, importer, settings, converter=broken)
    app = create_app(settings, db, vault, AuthService(db, vault, FakePort), importer=importer, tdata=service)
    client = TestClient(app, base_url="http://127.0.0.1:8081", follow_redirects=False)
    login(client)

    job = post_archive(client).json()["job_id"]
    status = wait_status(client, job)
    assert status["success"] is False and status["status"] == "failed"
    assert status["error_code"] == "MISSING_TDATA_FILES"
    assert status["message"] == "Внутри нет файлов, похожих на TData."
    assert status["errors"] == [] and status["total"] == 0


def test_api_over_limit_inside_body_allowance(api):
    object.__setattr__(api.settings, "tdata_max_mb", 1)
    response = post_archive(api, content=b"x" * (1024 * 1024 + 10000))
    assert response.status_code == 413
    assert response.json()["error_code"] == "FILE_TOO_LARGE"


def test_api_status_unknown(api):
    response = api.get("/api/accounts/import/tdata/status/nope")
    assert response.status_code == 404
    assert response.json()["error_code"] == "JOB_NOT_FOUND"


def test_accounts_page_has_tdata_step(api):
    page = api.get("/accounts").text
    assert "data-open-tdata" in page
    assert "Импорт из TData" in page
    assert "Локальный пароль от Telegram Desktop" in page
