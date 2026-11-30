"""FSM авторизации: шаги, ошибки, отсутствие автоповторов, шифрование сессии."""

from __future__ import annotations

import asyncio

import pytest

from core import accounts as repo
from core.auth_fsm import AuthService, Profile, Step
from core.errors import AuthError, ConflictError, FloodWait, TransportError


class FakePort:
    """Управляемый транспорт вместо Telegram."""

    def __init__(self, cfg: dict) -> None:
        self.cfg = cfg
        self.connected = False
        self.closed = False
        self.session_exports = 0

    async def connect(self) -> None:
        if self.cfg.get("connect_error"):
            raise self.cfg["connect_error"]
        self.connected = True

    async def send_code(self, phone: str) -> str:
        if self.cfg.get("flood_start"):
            raise FloodWait(self.cfg["flood_start"])
        return "phone-code-hash"

    async def sign_in_code(self, phone: str, code: str, phone_code_hash: str) -> str:
        if self.cfg.get("flood_code"):
            raise FloodWait(self.cfg["flood_code"])
        if self.cfg.get("bad_code"):
            raise AuthError("неверный или просроченный код")
        if self.cfg.get("need_password") and not self.cfg.get("password_ok"):
            return "password"
        return "ok"

    async def sign_in_password(self, password: str) -> None:
        if password != self.cfg.get("password", "123456"):
            raise AuthError("неверный пароль 2FA")
        self.cfg["password_ok"] = True

    async def get_me(self) -> Profile:
        return Profile(id=777, username="tester", first_name="Test", last_name="User")

    def export_session(self) -> str:
        self.session_exports += 1
        return "fake-session-string"

    def dc_id(self) -> int | None:
        return 2

    async def close(self) -> None:
        self.closed = True


def make_service(db, vault, cfg=None):
    cfg = cfg or {}
    made: list[FakePort] = []

    def factory() -> FakePort:
        port = FakePort(cfg)
        made.append(port)
        return port

    return AuthService(db, vault, factory), made, cfg


def run(coro):
    return asyncio.run(coro)


def test_happy_path_without_2fa(db, vault):
    service, made, _ = make_service(db, vault)

    result = run(service.start("+79990000001"))
    account_id = result["account_id"]
    assert result["step"] == Step.CODE.value
    assert repo.get_account(db.conn, account_id)["auth_state"] == repo.AWAIT_CODE

    result = run(service.submit_code(account_id, "12345"))
    assert result["step"] == Step.READY.value

    row = repo.get_account(db.conn, account_id)
    assert row["auth_state"] == repo.READY
    assert row["tg_user_id"] == 777
    assert row["username"] == "tester"
    assert row["session_dc"] == 2
    assert made[0].closed is True
    assert repo.load_session(db.conn, account_id, vault) == "fake-session-string"


def test_session_is_encrypted_at_rest(db, vault):
    service, _, _ = make_service(db, vault)
    account_id = run(service.start("+79990000002"))["account_id"]
    run(service.submit_code(account_id, "12345"))
    db.close()
    raw = db.path.read_bytes()
    assert b"fake-session-string" not in raw


def test_two_factor_path(db, vault):
    service, _, cfg = make_service(db, vault, {"need_password": True})
    account_id = run(service.start("+79990000003"))["account_id"]

    result = run(service.submit_code(account_id, "12345"))
    assert result["step"] == Step.PASSWORD.value
    assert repo.get_account(db.conn, account_id)["auth_state"] == repo.AWAIT_PASSWORD

    run(service.submit_password(account_id, "123456"))
    assert repo.get_account(db.conn, account_id)["auth_state"] == repo.READY


def test_wrong_password_keeps_state(db, vault):
    service, _, _ = make_service(db, vault, {"need_password": True})
    account_id = run(service.start("+79990000004"))["account_id"]
    run(service.submit_code(account_id, "12345"))

    with pytest.raises(AuthError):
        run(service.submit_password(account_id, "wrong"))
    row = repo.get_account(db.conn, account_id)
    assert row["auth_state"] == repo.AWAIT_PASSWORD
    assert row["last_error"]


def test_wrong_code_no_auto_retry_then_error(db, vault):
    service, _, _ = make_service(db, vault, {"bad_code": True})
    account_id = run(service.start("+79990000005"))["account_id"]

    for attempt in range(1, 5):
        with pytest.raises(AuthError):
            run(service.submit_code(account_id, "00000"))
        assert repo.get_account(db.conn, account_id)["auth_state"] == repo.AWAIT_CODE

    with pytest.raises(AuthError):
        run(service.submit_code(account_id, "00000"))  # пятая попытка
    assert repo.get_account(db.conn, account_id)["auth_state"] == repo.ERROR


def test_flood_wait_on_start(db, vault):
    service, _, _ = make_service(db, vault, {"flood_start": 120})
    with pytest.raises(FloodWait):
        run(service.start("+79990000006"))
    row = db.conn.execute("SELECT * FROM accounts WHERE phone='+79990000006'").fetchone()
    assert row["auth_state"] == repo.ERROR
    assert row["retry_after"] == 120


def test_flood_wait_on_code_keeps_step(db, vault):
    service, _, _ = make_service(db, vault, {"flood_code": 60})
    account_id = run(service.start("+79990000007"))["account_id"]
    with pytest.raises(FloodWait):
        run(service.submit_code(account_id, "12345"))
    row = repo.get_account(db.conn, account_id)
    assert row["auth_state"] == repo.AWAIT_CODE
    assert row["retry_after"] == 60


def test_connect_failure_marks_error(db, vault):
    service, _, _ = make_service(db, vault, {"connect_error": TransportError("нет сети")})
    with pytest.raises(TransportError):
        run(service.start("+79990000008"))
    row = db.conn.execute("SELECT * FROM accounts WHERE phone='+79990000008'").fetchone()
    assert row["auth_state"] == repo.ERROR


def test_wrong_step_rejected(db, vault):
    service, _, _ = make_service(db, vault)
    account_id = run(service.start("+79990000009"))["account_id"]
    with pytest.raises(ConflictError):
        run(service.submit_password(account_id, "123456"))


def test_lost_pending_after_restart(db, vault):
    service, _, _ = make_service(db, vault)
    account_id = run(service.start("+79990000010"))["account_id"]

    restarted, _, _ = make_service(db, vault)  # новый процесс, память пуста
    with pytest.raises(ConflictError):
        run(restarted.submit_code(account_id, "12345"))


def test_only_one_operation_at_a_time(db, vault):
    service, _, _ = make_service(db, vault)
    account_id = run(service.start("+79990000011"))["account_id"]

    async def burst():
        first = asyncio.create_task(service.submit_code(account_id, "11111"))
        second = asyncio.create_task(service.submit_code(account_id, "22222"))
        return await asyncio.gather(first, second, return_exceptions=True)

    results = run(burst())
    ok = [r for r in results if isinstance(r, dict)]
    bad = [r for r in results if isinstance(r, ConflictError)]
    assert len(ok) == 1 and len(bad) == 1
    assert repo.get_account(db.conn, account_id)["auth_state"] == repo.READY


def test_cancel_and_ready_guard(db, vault):
    service, made, _ = make_service(db, vault)
    account_id = run(service.start("+79990000012"))["account_id"]
    run(service.cancel(account_id))
    assert repo.get_account(db.conn, account_id)["auth_state"] == repo.CANCELLED
    assert made[0].closed is True

    ok_service, _, _ = make_service(db, vault)
    ready_id = run(ok_service.start("+79990000013"))["account_id"]
    run(ok_service.submit_code(ready_id, "12345"))
    with pytest.raises(ConflictError):
        run(ok_service.start("+79990000013"))  # уже авторизован
