-- 012_tdata_jobs_proxy_health.sql — переживание перезапуска и health прокси.
-- TData-задачи больше не теряются при рестарте: статус хранится в базе.
CREATE TABLE IF NOT EXISTS tdata_jobs (
    id          TEXT PRIMARY KEY,
    status      TEXT NOT NULL,
    message     TEXT NOT NULL DEFAULT '',
    account_id  INTEGER,
    account_ids TEXT NOT NULL DEFAULT '[]',
    error_code  TEXT,
    errors      TEXT NOT NULL DEFAULT '[]',
    warnings    TEXT NOT NULL DEFAULT '[]',
    total       INTEGER NOT NULL DEFAULT 0,
    created     REAL NOT NULL,
    updated     REAL NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_tdata_jobs_updated
    ON tdata_jobs(updated DESC);

ALTER TABLE account_proxies ADD COLUMN last_checked_at TEXT;
