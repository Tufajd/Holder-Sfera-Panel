-- 014_device_profiles_export.sql — профили устройств, чекер и фоновый экспорт.
--
-- Один активный аккаунт = один уникальный профиль. Уникальность держит
-- частичный индекс на accounts.device_profile_id; освобождение при удалении
-- аккаунта делает soft_delete и чекер.

CREATE TABLE IF NOT EXISTS device_profiles (
    id               INTEGER PRIMARY KEY AUTOINCREMENT,
    name             TEXT NOT NULL,
    platform         TEXT NOT NULL,
    device_model     TEXT NOT NULL,
    system_version   TEXT NOT NULL,
    app_version      TEXT NOT NULL,
    lang_code        TEXT NOT NULL DEFAULT 'ru',
    system_lang_code TEXT NOT NULL DEFAULT 'ru-RU',
    source           TEXT NOT NULL DEFAULT 'manual'
                     CHECK (source IN ('import','manual','generated')),
    state            TEXT NOT NULL DEFAULT 'free'
                     CHECK (state IN ('free','reserved','assigned','disabled')),
    fingerprint      TEXT NOT NULL UNIQUE,
    created_at       REAL NOT NULL,
    updated_at       REAL NOT NULL
);

CREATE INDEX IF NOT EXISTS ix_device_profiles_state
    ON device_profiles(state);

ALTER TABLE accounts ADD COLUMN device_profile_id INTEGER REFERENCES device_profiles(id);
ALTER TABLE accounts ADD COLUMN device_profile_applied_at REAL;

CREATE UNIQUE INDEX IF NOT EXISTS ux_accounts_device_profile_live
    ON accounts(device_profile_id)
    WHERE device_profile_id IS NOT NULL;

CREATE TABLE IF NOT EXISTS device_profile_reservations (
    profile_id INTEGER PRIMARY KEY REFERENCES device_profiles(id) ON DELETE CASCADE,
    job_id     TEXT NOT NULL,
    created_at REAL NOT NULL,
    expires_at REAL NOT NULL
);

CREATE INDEX IF NOT EXISTS ix_device_profile_reservations_expires
    ON device_profile_reservations(expires_at);

CREATE TABLE IF NOT EXISTS device_profile_log (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    profile_id INTEGER,
    account_id INTEGER,
    action     TEXT NOT NULL,
    detail     TEXT,
    ts         REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS export_jobs (
    id         TEXT PRIMARY KEY,
    type       TEXT NOT NULL,
    status     TEXT NOT NULL,
    message    TEXT NOT NULL DEFAULT '',
    total      INTEGER NOT NULL DEFAULT 0,
    done       INTEGER NOT NULL DEFAULT 0,
    error_code TEXT,
    file_path  TEXT,
    expires_at REAL,
    created    REAL NOT NULL,
    updated    REAL NOT NULL
);

CREATE INDEX IF NOT EXISTS ix_export_jobs_updated
    ON export_jobs(updated DESC);
