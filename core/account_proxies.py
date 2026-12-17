"""Прокси на уровне аккаунта: хранение, разбор и подключение.

У аккаунта есть режим сети: `panel` (как у всей панели) или `account`
(свой список). Список упорядочен: основной прокси пробуется первым,
остальные — как резерв при сбое подключения. Пароли и MTProxy-секреты
шифруются ключом хранилища и никогда не попадают в шаблон или журнал.
"""

from __future__ import annotations

import json
import re
import sqlite3
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any
from urllib.parse import parse_qs, unquote, urlsplit

from core import accounts as repo
from core.config import Settings
from core.crypto import Vault
from core.db import Database
from core.errors import (
    ApiCredentialsError,
    AuthError,
    ConflictError,
    FloodWait,
    SessionInvalidError,
    TransportError,
    VaultError,
)
from core.network import SECRET_HEX_LEN, parse_proxy_url

MODE_PANEL = "panel"
MODE_ACCOUNT = "account"
MODES = {MODE_PANEL, MODE_ACCOUNT}

SOCKS5 = "socks5"
SOCKS4 = "socks4"
HTTP = "http"
MTPROXY = "mtproxy"
PROTOCOLS = (SOCKS5, SOCKS4, HTTP, MTPROXY)
PROTOCOL_TITLES = {
    SOCKS5: "SOCKS5",
    SOCKS4: "SOCKS4",
    HTTP: "HTTP",
    MTPROXY: "MTProxy",
}
PROTOCOL_ALIASES = {
    "socks": SOCKS5,
    "socks5h": SOCKS5,
    "socks4a": SOCKS4,
    "mtproto": MTPROXY,
    "tg": MTPROXY,
}
HOST_MAX = 255
USER_MAX = 255
PASS_MAX = 512
LAST_ERROR_MAX = 300
HEALTH_TS = "strftime('%Y-%m-%dT%H:%M:%fZ','now')"


@dataclass(frozen=True)
class ProxySpec:
    """Проверенные параметры одного прокси."""

    protocol: str
    host: str
    port: int
    username: str = ""
    password: str = ""
    secret: str = ""

    @property
    def label(self) -> str:
        return f"{PROTOCOL_TITLES[self.protocol]} {self.host}:{self.port}"


@dataclass(frozen=True)
class ProxyCandidate:
    """Готовый к подключению прокси из списка аккаунта."""

    proxy_id: int
    label: str
    kwargs: dict[str, Any]


@dataclass(frozen=True)
class AccountNetwork:
    """Режим сети аккаунта и его список прокси."""

    mode: str
    candidates: tuple[ProxyCandidate, ...]


def parse_spec(
    protocol: str,
    host: str,
    port: str | int | None = "",
    username: str = "",
    password: str = "",
    secret: str = "",
) -> ProxySpec:
    """Разобрать поля формы или ссылку вида `socks5://user:pass@host:port`."""
    raw = (host or "").strip()
    proto = _protocol(protocol)
    user = (username or "").strip()
    passwd = password or ""
    sec = (secret or "").strip()

    if raw.startswith("tg://") or "t.me/proxy" in raw:
        cfg = parse_proxy_url(raw)
        return ProxySpec(MTPROXY, cfg.host, cfg.port, "", "", cfg.secret)

    if "://" in raw:
        parsed = urlsplit(raw)
        scheme = parsed.scheme.lower()
        if scheme == "https":
            raise ConflictError(
                "HTTPS-прокси пока не поддерживается: используйте http или socks5"
            )
        proto = _protocol(scheme)
        if parsed.hostname is None:
            raise ConflictError("в ссылке нет адреса прокси")
        raw = parsed.hostname
        if parsed.port is not None:
            port = parsed.port
        if parsed.username:
            user = unquote(parsed.username)
        if parsed.password:
            passwd = unquote(parsed.password)
        if proto == MTPROXY:
            values = parse_qs(parsed.query).get("secret") or []
            if values:
                sec = values[0]

    host, port = _split(raw, port)
    if not host or len(host) > HOST_MAX or any(ch.isspace() for ch in host) or "/" in host:
        raise ConflictError("адрес прокси заполнен неверно")
    host = host.strip("[]")
    number = _port(port)
    if len(user) > USER_MAX or len(passwd) > PASS_MAX:
        raise ConflictError("логин или пароль прокси слишком длинные")

    if proto == MTPROXY:
        return ProxySpec(MTPROXY, host, number, "", "", _mtproxy_secret(sec))
    if proto == SOCKS5:
        return ProxySpec(SOCKS5, host, number, user, passwd)
    if proto == SOCKS4:
        return ProxySpec(SOCKS4, host, number, user, "")
    return ProxySpec(HTTP, host, number, user, passwd)


def _protocol(raw: str) -> str:
    value = (raw or "").strip().lower()
    value = PROTOCOL_ALIASES.get(value, value)
    if value == "https":
        raise ConflictError(
            "HTTPS-прокси пока не поддерживается: используйте http или socks5"
        )
    if value not in PROTOCOLS:
        raise ConflictError("протокол прокси: socks5, socks4, http или mtproxy")
    return value


def _split(host: str, port: str | int | None) -> tuple[str, str]:
    text = (host or "").strip()
    if port not in (None, ""):
        return text, str(port)
    if text.startswith("["):
        end = text.find("]")
        if end != -1 and text[end + 1:].startswith(":"):
            return text[:end + 1], text[end + 2:]
    if ":" in text:
        name, _, value = text.rpartition(":")
        if value.isdigit() and name:
            return name, value
    raise ConflictError("укажите порт прокси")


def _port(raw: str | int | None) -> int:
    try:
        value = int(str(raw))
    except (TypeError, ValueError) as exc:
        raise ConflictError("порт прокси не число") from exc
    if not 1 <= value <= 65535:
        raise ConflictError("порт прокси вне диапазона")
    return value


def _mtproxy_secret(raw: str) -> str:
    value = (raw or "").strip().lower()
    if value.startswith("ee"):
        raise ConflictError(
            "FakeTLS-секрет (ee) Telethon не поддерживает: нужен dd-секрет или socks5"
        )
    value = value.removeprefix("dd")
    if len(value) != SECRET_HEX_LEN:
        raise ConflictError(f"secret должен быть {SECRET_HEX_LEN} hex-символа")
    try:
        bytes.fromhex(value)
    except ValueError as exc:
        raise ConflictError("secret не является hex") from exc
    return value


def connection_kwargs(spec: ProxySpec) -> dict[str, Any]:
    """Собрать аргументы `TelegramClient` для одного прокси."""
    from telethon.network import ConnectionTcpFull
    from telethon.network.connection import ConnectionTcpMTProxyRandomizedIntermediate

    if spec.protocol == MTPROXY:
        return {
            "connection": ConnectionTcpMTProxyRandomizedIntermediate,
            "proxy": (spec.host, spec.port, spec.secret),
        }
    proxy: dict[str, Any] = {
        "proxy_type": spec.protocol,
        "addr": spec.host,
        "port": spec.port,
        "rdns": True,
    }
    if spec.username:
        proxy["username"] = spec.username
    if spec.password:
        proxy["password"] = spec.password
    return {"connection": ConnectionTcpFull, "proxy": proxy}


def add_proxy(db: Database, vault: Vault, account_id: int, spec: ProxySpec) -> int:
    """Добавить прокси в конец списка аккаунта."""
    with db.transaction() as tx:
        account = tx.execute(
            "SELECT id FROM accounts WHERE id = ? AND deleted_at IS NULL",
            (account_id,),
        ).fetchone()
        if account is None:
            raise ConflictError("аккаунт не найден")
        row = tx.execute(
            "SELECT COALESCE(MAX(position), -1) + 1 AS next FROM account_proxies "
            "WHERE account_id = ?",
            (account_id,),
        ).fetchone()
        position = int(row["next"])
        cur = tx.execute(
            """INSERT INTO account_proxies(account_id, position, protocol, host, port, username)
               VALUES (?, ?, ?, ?, ?, ?)""",
            (account_id, position, spec.protocol, spec.host, spec.port, spec.username),
        )
        proxy_id = int(cur.lastrowid or 0)
        blob = _encrypt(vault, proxy_id, spec.password, spec.secret)
        tx.execute(
            "UPDATE account_proxies SET secret_enc = ? WHERE id = ?", (blob, proxy_id)
        )
        current = tx.execute(
            "SELECT proxy_id FROM accounts WHERE id = ?", (account_id,)
        ).fetchone()
        if current is not None and current["proxy_id"] is None:
            tx.execute(
                "UPDATE accounts SET proxy_id = ? WHERE id = ?", (proxy_id, account_id)
            )
        return proxy_id


def delete_proxy(db: Database, account_id: int, proxy_id: int) -> None:
    """Удалить прокси; при необходимости выбрать новый основной."""
    with db.transaction() as tx:
        cur = tx.execute(
            "DELETE FROM account_proxies WHERE id = ? AND account_id = ?",
            (proxy_id, account_id),
        )
        if cur.rowcount == 0:
            raise ConflictError("прокси не найден")
        left = tx.execute(
            "SELECT id FROM account_proxies WHERE account_id = ? "
            "ORDER BY position, id LIMIT 1",
            (account_id,),
        ).fetchone()
        selected = tx.execute(
            "SELECT proxy_id FROM accounts WHERE id = ?", (account_id,)
        ).fetchone()
        if left is None:
            tx.execute(
                "UPDATE accounts SET proxy_id = NULL, proxy_mode = 'panel' WHERE id = ?",
                (account_id,),
            )
        elif selected is not None and selected["proxy_id"] == proxy_id:
            tx.execute(
                "UPDATE accounts SET proxy_id = ? WHERE id = ?",
                (int(left["id"]), account_id),
            )


def set_primary(db: Database, account_id: int, proxy_id: int) -> None:
    """Сделать прокси основным (он пробуется первым)."""
    with db.transaction() as tx:
        row = tx.execute(
            "SELECT id FROM account_proxies WHERE id = ? AND account_id = ?",
            (proxy_id, account_id),
        ).fetchone()
        if row is None:
            raise ConflictError("прокси не найден")
        tx.execute(
            "UPDATE accounts SET proxy_id = ? WHERE id = ?", (proxy_id, account_id)
        )


def set_mode(db: Database, account_id: int, mode: str) -> None:
    """Переключить сеть аккаунта: панель или список аккаунта."""
    value = (mode or "").strip().lower()
    if value not in MODES:
        raise ConflictError("режим сети: panel или account")
    with db.transaction() as tx:
        if value == MODE_ACCOUNT:
            count = tx.execute(
                "SELECT COUNT(*) AS n FROM account_proxies WHERE account_id = ?",
                (account_id,),
            ).fetchone()["n"]
            if not count:
                raise ConflictError("сначала добавьте хотя бы один прокси")
        cur = tx.execute(
            "UPDATE accounts SET proxy_mode = ? WHERE id = ? AND deleted_at IS NULL",
            (value, account_id),
        )
        if cur.rowcount == 0:
            raise ConflictError("аккаунт не найден")


def list_rows(conn: sqlite3.Connection, account_id: int) -> list[sqlite3.Row]:
    """Прокси аккаунта в порядке списка."""
    return conn.execute(
        "SELECT * FROM account_proxies WHERE account_id = ? ORDER BY position, id",
        (account_id,),
    ).fetchall()


def public_list(
    conn: sqlite3.Connection, vault: Vault, account_id: int
) -> list[dict[str, Any]]:
    """Прокси для шаблона: без пароля и секрета."""
    account = conn.execute(
        "SELECT proxy_mode, proxy_id FROM accounts WHERE id = ?", (account_id,)
    ).fetchone()
    rows = list_rows(conn, account_id)
    selected = int(account["proxy_id"] or 0) if account is not None else 0
    if not selected and rows:
        selected = int(rows[0]["id"])
    result = []
    for row in rows:
        try:
            password, secret = credentials(vault, row)
            has_secret = bool(password or secret)
        except VaultError:
            has_secret = False
        result.append({
            "id": int(row["id"]),
            "protocol": row["protocol"],
            "protocol_title": PROTOCOL_TITLES.get(row["protocol"], row["protocol"]),
            "host": row["host"],
            "port": int(row["port"]),
            "username": row["username"],
            "has_secret": has_secret,
            "primary": int(row["id"]) == selected,
            "last_ok_at": row["last_ok_at"],
            "last_checked_at": row["last_checked_at"],
            "last_error": row["last_error"],
        })
    return result


def account_network(
    conn: sqlite3.Connection, vault: Vault, account_id: int
) -> AccountNetwork:
    """Режим и кандидаты для подключения; основной прокси идёт первым."""
    account = conn.execute(
        "SELECT proxy_mode, proxy_id FROM accounts WHERE id = ?", (account_id,)
    ).fetchone()
    mode = (account["proxy_mode"] if account is not None else MODE_PANEL) or MODE_PANEL
    if mode != MODE_ACCOUNT:
        return AccountNetwork(MODE_PANEL, ())
    rows = list_rows(conn, account_id)
    selected = int(account["proxy_id"] or 0) if account is not None else 0
    # Сначала рабочие, затем непроверенные, затем с ошибкой; внутри группы — основной.
    ordered = sorted(
        rows,
        key=lambda row: (
            _health_rank(row),
            int(row["id"]) != selected,
            int(row["position"]),
            int(row["id"]),
        ),
    )
    candidates = []
    for row in ordered:
        try:
            spec = _spec_from_row(row, vault)
        except VaultError:
            continue
        candidates.append(
            ProxyCandidate(
                proxy_id=int(row["id"]),
                label=spec.label,
                kwargs=connection_kwargs(spec),
            )
        )
    return AccountNetwork(MODE_ACCOUNT, tuple(candidates))


def credentials(vault: Vault, row: sqlite3.Row) -> tuple[str, str]:
    """Расшифровать пароль и MTProxy-секрет прокси."""
    blob = row["secret_enc"]
    if not blob:
        return "", ""
    try:
        raw = vault.decrypt(blob, proxy_aad(int(row["id"]))).decode("utf-8")
        data = json.loads(raw)
    except (VaultError, ValueError, UnicodeDecodeError) as exc:
        raise VaultError("секрет прокси не расшифровался") from exc
    if not isinstance(data, dict):
        return "", ""
    password = data.get("password")
    secret = data.get("secret")
    return (
        password if isinstance(password, str) else "",
        secret if isinstance(secret, str) else "",
    )


def proxy_aad(proxy_id: int) -> str:
    return f"account-proxy:{proxy_id}"


def _health_rank(row: sqlite3.Row) -> int:
    """0 — последняя проверка успешна, 1 — не проверялся, 2 — была ошибка."""
    if row["last_error"]:
        return 2
    return 0 if row["last_ok_at"] else 1


def mark_ok(db: Database, proxy_id: int) -> None:
    """Отметить успешное подключение через прокси."""
    with db.transaction() as tx:
        tx.execute(
            f"""UPDATE account_proxies
                   SET last_ok_at = {HEALTH_TS}, last_checked_at = {HEALTH_TS},
                       last_error = NULL, updated_at = {HEALTH_TS}
                 WHERE id = ?""",
            (proxy_id,),
        )


def mark_error(db: Database, proxy_id: int, error: str) -> None:
    """Записать безопасную причину сбоя прокси."""
    safe = re.sub(r"\s+", " ", str(error or "ошибка подключения")).strip()[:LAST_ERROR_MAX]
    with db.transaction() as tx:
        tx.execute(
            f"""UPDATE account_proxies
                   SET last_error = ?, last_checked_at = {HEALTH_TS},
                       updated_at = {HEALTH_TS}
                 WHERE id = ?""",
            (safe, proxy_id),
        )


async def check_account_proxies(
    db: Database, vault: Vault, settings: Settings, account_id: int
) -> list[dict[str, Any]]:
    """Последовательно проверить все прокси аккаунта и вернуть итоги."""
    rows = list_rows(db.conn, account_id)
    if not rows:
        raise ConflictError("у аккаунта нет прокси")
    results: list[dict[str, Any]] = []
    for row in rows:
        try:
            label = await check_proxy(db, vault, settings, account_id, int(row["id"]))
            results.append({"id": int(row["id"]), "ok": True, "label": label})
        except Exception as exc:  # noqa: BLE001 — проверяем остальные
            results.append({
                "id": int(row["id"]), "ok": False,
                "error": type(exc).__name__,
            })
    return results


async def check_proxy(
    db: Database, vault: Vault, settings: Settings, account_id: int, proxy_id: int
) -> str:
    """Подключиться к Telegram через выбранный прокси и обновить его здоровье."""
    from core.telethon_port import TelethonPort

    row = db.conn.execute(
        "SELECT * FROM account_proxies WHERE id = ? AND account_id = ?",
        (proxy_id, account_id),
    ).fetchone()
    if row is None:
        raise ConflictError("прокси не найден")
    if not settings.api_configured or settings.api_id is None or settings.api_hash is None:
        raise ConflictError("Telegram API не настроен: проверка прокси недоступна")
    spec = _spec_from_row(row, vault)
    session = repo.load_session(db.conn, account_id, vault)
    port = TelethonPort(
        settings.api_id, settings.api_hash, session=session,
        connection_kwargs=connection_kwargs(spec),
    )
    try:
        await port.connect()
        await port.check_api()
    except Exception as exc:
        mark_error(db, proxy_id, type(exc).__name__)
        raise
    finally:
        await port.close()
    mark_ok(db, proxy_id)
    return spec.label


class FailoverTelethonPort:
    """Порт, который при подключении перебирает прокси аккаунта по очереди."""

    def __init__(
        self,
        session: str,
        api_id: int,
        api_hash: str,
        candidates: tuple[ProxyCandidate, ...],
        *,
        on_ok: Callable[[int], None] | None = None,
        on_error: Callable[[int, str], None] | None = None,
        port_factory: Callable[..., Any] | None = None,
        timeout: float = 15.0,
        device: Any = None,
    ) -> None:
        self._session = session
        self._api_id = api_id
        self._api_hash = api_hash
        self._candidates = candidates
        self._on_ok = on_ok
        self._on_error = on_error
        self._factory = port_factory
        self._timeout = timeout
        self._device = device
        self._port: Any = None
        self.used: str | None = None

    async def connect(self) -> None:
        """Попробовать прокси по порядку; подключиться через первый рабочий."""
        from core.telethon_port import TelethonPort

        last_error: Exception | None = None
        for candidate in self._candidates:
            factory = self._factory or TelethonPort
            options: dict[str, Any] = {
                "session": self._session,
                "connection_kwargs": candidate.kwargs,
                "timeout": self._timeout,
            }
            if self._device is not None and factory is TelethonPort:
                options["device"] = self._device
            port = factory(self._api_id, self._api_hash, **options)
            try:
                await port.connect()
            except (FloodWait, ApiCredentialsError, SessionInvalidError, AuthError, ConflictError):
                await port.close()
                raise
            except Exception as exc:  # noqa: BLE001 — пробуем следующий прокси
                await port.close()
                last_error = exc
                _notify(self._on_error, candidate.proxy_id, type(exc).__name__)
                continue
            self._port = port
            self.used = candidate.label
            _notify(self._on_ok, candidate.proxy_id)
            return
        raise TransportError(
            "не удалось подключиться ни через один прокси аккаунта"
        ) from last_error

    async def close(self) -> None:
        if self._port is not None:
            await self._port.close()
            self._port = None

    def __getattr__(self, name: str) -> Any:
        if name.startswith("_") or self._port is None:
            raise AttributeError(name)
        return getattr(self._port, name)


def _encrypt(vault: Vault, proxy_id: int, password: str, secret: str) -> bytes:
    payload = json.dumps(
        {"password": password, "secret": secret}, ensure_ascii=False
    ).encode("utf-8")
    return vault.encrypt(payload, proxy_aad(proxy_id))


def _spec_from_row(row: sqlite3.Row, vault: Vault) -> ProxySpec:
    password, secret = credentials(vault, row)
    return ProxySpec(
        protocol=row["protocol"],
        host=row["host"],
        port=int(row["port"]),
        username=row["username"],
        password=password,
        secret=secret,
    )


def _notify(callback: Callable[..., None] | None, *args: Any) -> None:
    """Уведомить о здоровье прокси, не срывая подключение из-за БД."""
    if callback is None:
        return
    try:
        callback(*args)
    except Exception:  # noqa: BLE001, S110 — здоровье вторично
        pass
