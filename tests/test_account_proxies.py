"""Прокси аккаунта: разбор, шифрование, список, режим и failover."""

from __future__ import annotations

import asyncio

import pytest
from fastapi.testclient import TestClient

from core import account_proxies as proxies
from core import accounts as repo
from core.auth_fsm import AuthService
from core.bootstrap import _session_factory
from core.errors import ConflictError, FloodWait, TransportError, VaultError
from core.network_service import NetworkService
from tests.test_web import FakePort, csrf, login, make_settings
from web.app import create_app

PASSWORD = "proxy-pass"
SECRET = "0123456789abcdef0123456789abcdef"


def spec(**overrides):
    values = {"protocol": "socks5", "host": "127.0.0.1", "port": "1080"}
    values.update(overrides)
    return proxies.parse_spec(**values)


def test_parse_links_and_fields():
    assert spec().label == "SOCKS5 127.0.0.1:1080"
    assert spec(protocol="socks4", port=1081).protocol == "socks4"
    assert spec(protocol="http", port=8080).protocol == "http"
    assert spec(protocol="mtproxy", port=443, secret=SECRET).secret == SECRET
    for protocol in ("socks5", "http"):
        parsed = spec(host=f"{protocol}://user:p%40ss@proxy.example:9000", protocol="mtproxy")
        assert parsed.protocol == protocol
        assert parsed.host == "proxy.example" and parsed.port == 9000
        assert parsed.username == "user" and parsed.password == "p@ss"
    socks4 = spec(host="socks4://user@proxy.example:9000", protocol="mtproxy")
    assert socks4.protocol == "socks4" and socks4.username == "user" and socks4.password == ""
    tg = spec(protocol="mtproxy", host=f"tg://proxy?server=1.2.3.4&port=443&secret=dd{SECRET}")
    assert (tg.protocol, tg.host, tg.port, tg.secret) == (
        "mtproxy", "1.2.3.4", 443, SECRET
    )


@pytest.mark.parametrize("kwargs", [
    {"protocol": "https", "host": "proxy.example:443"},
    {"protocol": "socks5", "host": "proxy.example", "port": ""},
    {"protocol": "socks5", "host": "bad host", "port": "1080"},
    {"protocol": "socks5", "host": "proxy.example", "port": "70000"},
    {"protocol": "mtproxy", "host": "proxy.example", "port": "443", "secret": "short"},
    {"protocol": "mtproxy", "host": "proxy.example", "port": "443", "secret": "ee" + SECRET},
])
def test_parse_rejects_bad_values(kwargs):
    with pytest.raises(ConflictError):
        proxies.parse_spec(**kwargs)


def test_add_encrypts_credentials_and_lists(db, vault, ready_account):
    proxy_id = proxies.add_proxy(db, vault, ready_account, spec(password=PASSWORD))

    row = db.conn.execute("SELECT * FROM account_proxies WHERE id = ?", (proxy_id,)).fetchone()
    assert row["protocol"] == "socks5" and row["host"] == "127.0.0.1"
    assert PASSWORD.encode() not in bytes(row["secret_enc"])
    assert proxies.credentials(vault, row) == (PASSWORD, "")

    items = proxies.public_list(db.conn, vault, ready_account)
    assert len(items) == 1 and items[0]["primary"] and items[0]["has_secret"]
    assert "password" not in items[0]

    account = repo.get_account(db.conn, ready_account)
    assert account["proxy_mode"] == "panel" and account["proxy_id"] == proxy_id


def test_mode_primary_delete_and_fallback(db, vault, ready_account):
    with pytest.raises(ConflictError):
        proxies.set_mode(db, ready_account, "account")

    first = proxies.add_proxy(db, vault, ready_account, spec())
    second = proxies.add_proxy(db, vault, ready_account, spec(protocol="http", port="8080"))
    proxies.set_mode(db, ready_account, "account")
    assert repo.get_account(db.conn, ready_account)["proxy_mode"] == "account"
    assert proxies.account_network(db.conn, vault, ready_account).candidates[0].proxy_id == first

    proxies.set_primary(db, ready_account, second)
    network = proxies.account_network(db.conn, vault, ready_account)
    assert [item.proxy_id for item in network.candidates] == [second, first]
    assert network.candidates[0].kwargs["proxy"]["proxy_type"] == "http"

    proxies.delete_proxy(db, ready_account, second)
    assert repo.get_account(db.conn, ready_account)["proxy_id"] == first
    proxies.delete_proxy(db, ready_account, first)
    account = repo.get_account(db.conn, ready_account)
    assert account["proxy_mode"] == "panel" and account["proxy_id"] is None
    assert proxies.public_list(db.conn, vault, ready_account) == []


def test_session_factory_uses_account_mode(db, vault, tmp_path, ready_account):
    settings = make_settings(tmp_path, api_id=11, api_hash="0123456789abcdef0123456789abcdef")
    network = NetworkService(db, settings.net)
    factory = _session_factory(settings, network, db, vault)

    panel = factory("", ready_account)
    assert type(panel).__name__ == "TelethonPort"

    proxies.add_proxy(db, vault, ready_account, spec())
    proxies.set_mode(db, ready_account, "account")
    account = factory("", ready_account)
    assert type(account).__name__ == "FailoverTelethonPort"
    asyncio.run(account.close())


def test_soft_delete_removes_proxy_secrets(db, vault, ready_account):
    proxies.add_proxy(db, vault, ready_account, spec(password=PASSWORD))
    repo.soft_delete(db, ready_account, "+79991234567")

    assert db.conn.execute("SELECT COUNT(*) FROM account_proxies").fetchone()[0] == 0
    assert repo.get_account(db.conn, ready_account) is None
    assert db.conn.execute(
        "SELECT 1 FROM account_tombstones WHERE account_id = ?", (ready_account,)
    ).fetchone() is not None


def test_secret_aad_is_bound_to_proxy(db, vault, ready_account):
    first = proxies.add_proxy(db, vault, ready_account, spec(password="one"))
    second = proxies.add_proxy(db, vault, ready_account, spec(password="two"))
    row = db.conn.execute("SELECT * FROM account_proxies WHERE id = ?", (first,)).fetchone()
    blob = row["secret_enc"]
    db.conn.execute("UPDATE account_proxies SET secret_enc = ? WHERE id = ?", (blob, second))
    moved = db.conn.execute("SELECT * FROM account_proxies WHERE id = ?", (second,)).fetchone()
    with pytest.raises(VaultError):
        proxies.credentials(vault, moved)


class Port:
    def __init__(self, *, fail: bool = False):
        self.fail = fail
        self.closed = False
        self.connected = False

    async def connect(self):
        if isinstance(self.fail, BaseException):
            raise self.fail
        if self.fail:
            raise ConnectionError("proxy down")
        self.connected = True

    async def close(self):
        self.closed = True

    def export_session(self):
        return "session"


def candidate(proxy_id: int) -> proxies.ProxyCandidate:
    return proxies.ProxyCandidate(proxy_id, f"proxy-{proxy_id}", {"proxy": proxy_id})


def test_failover_tries_next_proxy():
    ok: list[int] = []
    failed: list[tuple[int, str]] = []
    attempts: list[int] = []

    def factory(api_id, api_hash, **kwargs):
        proxy_id = kwargs["connection_kwargs"]["proxy"]
        attempts.append(proxy_id)
        return Port(fail=proxy_id == 1)

    port = proxies.FailoverTelethonPort(
        "session", 1, "hash", (candidate(1), candidate(2)),
        on_ok=ok.append,
        on_error=lambda proxy_id, kind: failed.append((proxy_id, kind)),
        port_factory=factory,
    )
    asyncio.run(port.connect())

    assert attempts == [1, 2] and ok == [2]
    assert failed and failed[0][0] == 1
    assert port.used == "proxy-2" and port.export_session() == "session"
    asyncio.run(port.close())


def test_failover_all_failed_and_non_transport_stops():
    def factory(api_id, api_hash, **kwargs):
        return Port(fail=True)

    port = proxies.FailoverTelethonPort(
        "session", 1, "hash", (candidate(1), candidate(2)), port_factory=factory
    )
    with pytest.raises(TransportError):
        asyncio.run(port.connect())
    asyncio.run(port.close())

    attempts = []

    def flood_factory(api_id, api_hash, **kwargs):
        attempts.append(kwargs["connection_kwargs"]["proxy"])
        return Port(fail=FloodWait(30))

    port = proxies.FailoverTelethonPort(
        "session", 1, "hash", (candidate(1), candidate(2)),
        port_factory=flood_factory,
    )
    with pytest.raises(FloodWait):
        asyncio.run(port.connect())
    assert attempts == [1]


def test_check_proxy_verifies_telegram_api(db, vault, tmp_path, ready_account, monkeypatch):
    import core.telethon_port as telethon_port

    settings = make_settings(
        tmp_path, api_id=11, api_hash="0123456789abcdef0123456789abcdef"
    )
    proxy_id = proxies.add_proxy(db, vault, ready_account, spec())
    calls: list[str] = []

    class FakeHealthPort:
        def __init__(self, api_id, api_hash, **kwargs):
            self.kwargs = kwargs

        async def connect(self):
            calls.append("connect")

        async def check_api(self):
            calls.append("api")

        async def close(self):
            calls.append("close")

    monkeypatch.setattr(telethon_port, "TelethonPort", FakeHealthPort)
    label = asyncio.run(
        proxies.check_proxy(db, vault, settings, ready_account, proxy_id)
    )
    assert label == "SOCKS5 127.0.0.1:1080"
    assert calls == ["connect", "api", "close"]
    row = db.conn.execute(
        "SELECT last_ok_at, last_error FROM account_proxies WHERE id = ?", (proxy_id,)
    ).fetchone()
    assert row["last_ok_at"] and row["last_error"] is None

    class FailingPort(FakeHealthPort):
        async def check_api(self):
            calls.append("api_fail")
            raise TransportError("api dead")

    monkeypatch.setattr(telethon_port, "TelethonPort", FailingPort)
    calls.clear()
    with pytest.raises(TransportError):
        asyncio.run(proxies.check_proxy(db, vault, settings, ready_account, proxy_id))
    assert calls == ["connect", "api_fail", "close"]
    row = db.conn.execute(
        "SELECT last_ok_at, last_error FROM account_proxies WHERE id = ?", (proxy_id,)
    ).fetchone()
    assert row["last_error"] == "TransportError"


def test_account_page_and_routes(db, vault, tmp_path, ready_account):
    app = create_app(
        make_settings(tmp_path), db, vault,
        AuthService(db, vault, FakePort),
    )
    client = TestClient(app, base_url="http://127.0.0.1:8081", follow_redirects=False)
    login(client)

    page = client.get(f"/accounts/{ready_account}/edit").text
    assert "Прокси аккаунта" in page and "Добавить прокси" in page

    added = client.post(
        f"/accounts/{ready_account}/proxy/add",
        data={"csrf": csrf(client), "protocol": "socks5", "host": "127.0.0.1",
              "port": "1080", "password": PASSWORD},
    )
    assert added.status_code == 200 and "Прокси добавлен" in added.text
    row = db.conn.execute("SELECT * FROM account_proxies").fetchone()
    assert row is not None and PASSWORD not in added.text

    mode = client.post(
        f"/accounts/{ready_account}/proxy/mode",
        data={"csrf": csrf(client), "mode": "account"},
    )
    assert mode.status_code == 200 and "Режим сети аккаунта сохранён" in mode.text

    primary = client.post(
        f"/accounts/{ready_account}/proxy/{row['id']}/primary",
        data={"csrf": csrf(client)},
    )
    assert primary.status_code == 200 and "Основной прокси выбран" in primary.text

    deleted = client.post(
        f"/accounts/{ready_account}/proxy/{row['id']}/delete",
        data={"csrf": csrf(client)},
    )
    assert deleted.status_code == 200 and "Прокси удалён" in deleted.text
    assert repo.get_account(db.conn, ready_account)["proxy_mode"] == "panel"
