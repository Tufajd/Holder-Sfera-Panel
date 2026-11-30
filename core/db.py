"""Подключение к SQLite, миграции, транзакции, настройки и хранилище.

Одна база, один файл. Внешние ключи включены на каждом соединении,
миграции накатываются по имени файла и записываются в schema_migrations.
"""

from __future__ import annotations

import sqlite3
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

from core.crypto import Vault, new_salt
from core.errors import ConflictError, VaultError

BASE_DIR = Path(__file__).resolve().parent.parent
MIGRATIONS_DIR = BASE_DIR / "database" / "migrations"

SALT_KEY = "vault.salt"
VERIFIER_KEY = "vault.verifier"
SCRYPT_N_KEY = "vault.scrypt_n"
SCRYPT_R_KEY = "vault.scrypt_r"
SCRYPT_P_KEY = "vault.scrypt_p"


def _split_sql(text: str) -> Iterator[str]:
    """Режем SQL на операторы по sqlite3.complete_statement, чтобы не
    ломаться на точках с запятой внутри строк."""
    buf: list[str] = []
    for line in text.splitlines(keepends=True):
        buf.append(line)
        chunk = "".join(buf)
        if sqlite3.complete_statement(chunk):
            stripped = chunk.strip()
            if stripped:
                yield stripped
            buf = []
    tail = "".join(buf).strip()
    if tail:
        yield tail


def _ensure_migrations_table(conn: sqlite3.Connection) -> None:
    """Создать таблицу учёта миграций, если её ещё нет."""
    conn.execute(
        """CREATE TABLE IF NOT EXISTS schema_migrations (
               name       TEXT PRIMARY KEY,
               applied_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now'))
           )"""
    )


def _applied_migrations(conn: sqlite3.Connection) -> set[str]:
    """Имена уже применённых файлов."""
    return {row["name"] for row in conn.execute("SELECT name FROM schema_migrations")}


def _execute_statement(conn: sqlite3.Connection, source: str, statement: str) -> None:
    """Выполнить оператор миграции, прощая PRAGMA внутри транзакции."""
    try:
        conn.execute(statement)
    except sqlite3.OperationalError as exc:
        if statement.lstrip().upper().startswith("PRAGMA"):
            return
        raise ConflictError(f"{source}: {exc}") from exc


class Database:
    def __init__(self, path: str | Path, *, timeout: float = 5.0) -> None:
        self.path = Path(path).expanduser()
        self.timeout = timeout
        self._conn: sqlite3.Connection | None = None
        self._savepoint_seq = 0

    # --- соединение -------------------------------------------------

    @property
    def conn(self) -> sqlite3.Connection:
        if self._conn is None:
            self._conn = self._connect()
        return self._conn

    def _connect(self) -> sqlite3.Connection:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(
            self.path,
            isolation_level=None,
            timeout=self.timeout,
            check_same_thread=False,
        )
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        conn.execute("PRAGMA journal_mode = WAL")
        conn.execute("PRAGMA synchronous = NORMAL")
        conn.execute("PRAGMA busy_timeout = 5000")
        return conn

    def wal_checkpoint_truncate(self) -> None:
        """Сбросить WAL в основной файл: после этого файл БД содержит все данные."""
        self.conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")

    def close(self) -> None:
        if self._conn is not None:
            self._conn.close()
            self._conn = None

    def __enter__(self) -> "Database":
        return self

    def __exit__(self, *exc_info) -> None:
        self.close()

    # --- транзакции -------------------------------------------------

    @contextmanager
    def transaction(self) -> Iterator[sqlite3.Connection]:
        """BEGIN IMMEDIATE: чужие писатели ждут, а не вклиниваются между
        проверкой инварианта и записью. Вложенный вызов — через SAVEPOINT."""
        conn = self.conn
        if conn.in_transaction:
            self._savepoint_seq += 1
            name = f"sp_{self._savepoint_seq}"
            conn.execute(f"SAVEPOINT {name}")
            try:
                yield conn
            except BaseException:
                conn.execute(f"ROLLBACK TO {name}")
                conn.execute(f"RELEASE {name}")
                raise
            else:
                conn.execute(f"RELEASE {name}")
            return

        conn.execute("BEGIN IMMEDIATE")
        try:
            yield conn
        except BaseException:
            conn.execute("ROLLBACK")
            raise
        else:
            conn.execute("COMMIT")

    # --- миграции ---------------------------------------------------

    def migrate(self, directory: Path | None = None) -> list[str]:
        """Накатить недостающие миграции.

        Args:
            directory: Каталог с `.sql`-файлами, по умолчанию `database/migrations`.

        Returns:
            Имена применённых файлов в порядке выполнения.

        Raises:
            ConflictError: Файл миграции не выполнился.
        """
        source = directory or MIGRATIONS_DIR
        conn = self.conn
        _ensure_migrations_table(conn)
        applied = _applied_migrations(conn)
        return [
            path.name
            for path in sorted(source.glob("*.sql"))
            if self._apply_migration(conn, path, applied)
        ]

    def _apply_migration(
        self, conn: sqlite3.Connection, path: Path, applied: set[str]
    ) -> bool:
        """Выполнить один файл миграции в транзакции."""
        if path.name in applied:
            return False
        with self.transaction() as tx:
            for statement in _split_sql(path.read_text(encoding="utf-8")):
                _execute_statement(tx, path.name, statement)
            tx.execute("INSERT INTO schema_migrations(name) VALUES (?)", (path.name,))
        return True

    # --- служебное --------------------------------------------------

    def fk_enabled(self) -> bool:
        """Включены ли внешние ключи на текущем соединении."""
        return bool(self.conn.execute("PRAGMA foreign_keys").fetchone()[0])

    def integrity(self) -> str:
        """Результат `PRAGMA integrity_check`."""
        return self.conn.execute("PRAGMA integrity_check").fetchone()[0]


# --- settings -------------------------------------------------------


def get_setting(conn: sqlite3.Connection, key: str) -> str | None:
    row = conn.execute("SELECT value FROM settings WHERE key = ?", (key,)).fetchone()
    return None if row is None else row["value"]


def set_setting(conn: sqlite3.Connection, key: str, value: str) -> None:
    conn.execute(
        """INSERT INTO settings(key, value) VALUES (?, ?)
           ON CONFLICT(key) DO UPDATE SET
               value = excluded.value,
               updated_at = strftime('%Y-%m-%dT%H:%M:%fZ','now')""",
        (key, value),
    )


# --- хранилище ------------------------------------------------------


def bootstrap_vault(
    db: Database,
    password: str,
    *,
    n: int = 32768,
    r: int = 8,
    p: int = 1,
) -> Vault:
    """Открыть хранилище: создать при первом запуске или проверить пароль.

    Параметры scrypt фиксируются при создании и дальше берутся из базы:
    старый пароль обязан проверяться теми же n/r/p.

    Args:
        db: База с накатанными миграциями.
        password: Пароль хранилища.
        n: Параметр N для scrypt при первом создании.
        r: Параметр r для scrypt при первом создании.
        p: Параметр p для scrypt при первом создании.

    Returns:
        Открытое хранилище.

    Raises:
        VaultError: Пароль не подошёл или данные повреждены.
    """
    if get_setting(db.conn, SALT_KEY) is None:
        return _create_vault(db, password, n=n, r=r, p=p)
    return _unlock_vault(db, password)


def _create_vault(
    db: Database, password: str, *, n: int, r: int, p: int
) -> Vault:
    """Первый запуск: сгенерировать соль и записать verifier."""
    salt = new_salt()
    vault = Vault.from_password(password, salt, n=n, r=r, p=p)
    with db.transaction() as tx:
        set_setting(tx, SALT_KEY, salt.hex())
        set_setting(tx, SCRYPT_N_KEY, str(n))
        set_setting(tx, SCRYPT_R_KEY, str(r))
        set_setting(tx, SCRYPT_P_KEY, str(p))
        set_setting(tx, VERIFIER_KEY, vault.verifier().hex())
    return vault


def _stored_scrypt(conn: sqlite3.Connection) -> tuple[int, int, int]:
    """Достать зафиксированные параметры scrypt."""
    return (
        int(get_setting(conn, SCRYPT_N_KEY) or 32768),
        int(get_setting(conn, SCRYPT_R_KEY) or 8),
        int(get_setting(conn, SCRYPT_P_KEY) or 1),
    )


def _unlock_vault(db: Database, password: str) -> Vault:
    """Проверить пароль по сохранённому verifier-у."""
    conn = db.conn
    salt = bytes.fromhex(get_setting(conn, SALT_KEY) or "")
    n, r, p = _stored_scrypt(conn)
    vault = Vault.from_password(password, salt, n=n, r=r, p=p)

    verifier = get_setting(conn, VERIFIER_KEY)
    if verifier is None:  # база осталась от прерванной инициализации
        with db.transaction() as tx:
            set_setting(tx, VERIFIER_KEY, vault.verifier().hex())
        return vault
    if not vault.check_verifier(bytes.fromhex(verifier)):
        raise VaultError("неверный пароль хранилища")
    return vault
