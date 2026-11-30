-- 001_init.sql — базовая схема «Держателя».
-- Инварианты, которые держит не приложение, а сама база:
--   * одна живая запись на номер телефона;
--   * не больше одной активной задачи на аккаунт;
--   * не больше одного идущего цикла синхронизации;
--   * у папки не может быть сама себе родителем.

CREATE TABLE IF NOT EXISTS accounts (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    phone         TEXT    NOT NULL,
    tg_user_id    INTEGER UNIQUE,
    username      TEXT,
    first_name    TEXT,
    last_name     TEXT,
    avatar_path   TEXT,
    auth_state    TEXT    NOT NULL DEFAULT 'NEW'
                  CHECK (auth_state IN ('NEW','AWAIT_CODE','AWAIT_PASSWORD','READY','ERROR','CANCELLED')),
    session_enc   BLOB,
    session_dc    INTEGER,
    last_error    TEXT,
    retry_after   INTEGER,
    created_at    TEXT    NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')),
    updated_at    TEXT    NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')),
    synced_at     TEXT,
    deleted_at    TEXT,
    -- READY без сохранённой сессии не имеет смысла
    CHECK (auth_state <> 'READY' OR session_enc IS NOT NULL),
    CHECK (phone <> '')
);

CREATE UNIQUE INDEX IF NOT EXISTS ux_accounts_phone_live
    ON accounts(phone) WHERE deleted_at IS NULL;

CREATE INDEX IF NOT EXISTS ix_accounts_state ON accounts(auth_state);

CREATE TABLE IF NOT EXISTS folders (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    parent_id  INTEGER REFERENCES folders(id) ON DELETE CASCADE,
    name       TEXT    NOT NULL,
    position   INTEGER NOT NULL DEFAULT 0,
    created_at TEXT    NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')),
    updated_at TEXT    NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')),
    CHECK (name <> ''),
    CHECK (parent_id IS NULL OR parent_id <> id)
);

CREATE INDEX IF NOT EXISTS ix_folders_parent ON folders(parent_id);

-- Имена не повторяются в пределах одного родителя (для корня parent_id = NULL)
CREATE UNIQUE INDEX IF NOT EXISTS ux_folders_sibling_name
    ON folders(COALESCE(parent_id, -1), name);

CREATE TABLE IF NOT EXISTS settings (
    key        TEXT PRIMARY KEY,
    value      TEXT NOT NULL,
    updated_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now'))
);

CREATE TABLE IF NOT EXISTS jobs (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    account_id      INTEGER REFERENCES accounts(id) ON DELETE CASCADE,
    kind            TEXT    NOT NULL
                    CHECK (kind IN ('sync','send_text','send_media','spambot_check','codes_fetch','avatar_update')),
    payload         TEXT    NOT NULL DEFAULT '{}',
    status          TEXT    NOT NULL DEFAULT 'queued'
                    CHECK (status IN ('queued','running','succeeded','failed','cancelled','unknown')),
    -- повтор с тем же ключом не создаёт вторую задачу
    idempotency_key TEXT UNIQUE,
    -- 0 для операций отправки: неизвестный исход не повторяется автоматически
    auto_retry      INTEGER NOT NULL DEFAULT 1,
    attempts        INTEGER NOT NULL DEFAULT 0,
    result          TEXT,
    error           TEXT,
    created_at      TEXT    NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')),
    started_at      TEXT,
    finished_at     TEXT
);

CREATE INDEX IF NOT EXISTS ix_jobs_status ON jobs(status, created_at);

-- один аккаунт — не больше одной операции одновременно
CREATE UNIQUE INDEX IF NOT EXISTS ux_jobs_one_active
    ON jobs(account_id) WHERE status IN ('queued','running');

CREATE TABLE IF NOT EXISTS logs (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    ts         TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')),
    level      TEXT NOT NULL CHECK (level IN ('debug','info','warn','error')),
    event      TEXT NOT NULL,
    account_id INTEGER REFERENCES accounts(id) ON DELETE SET NULL,
    meta       TEXT
);

CREATE INDEX IF NOT EXISTS ix_logs_ts ON logs(ts);

CREATE TABLE IF NOT EXISTS sync_runs (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    trigger        TEXT NOT NULL CHECK (trigger IN ('manual','background')),
    status         TEXT NOT NULL DEFAULT 'running'
                   CHECK (status IN ('running','succeeded','partial','failed')),
    accounts_total INTEGER NOT NULL DEFAULT 0,
    accounts_ok    INTEGER NOT NULL DEFAULT 0,
    accounts_failed INTEGER NOT NULL DEFAULT 0,
    error          TEXT,
    started_at     TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')),
    finished_at    TEXT
);

-- циклы синхронизации не накладываются друг на друга
CREATE UNIQUE INDEX IF NOT EXISTS ux_sync_one_running
    ON sync_runs(status) WHERE status = 'running';
