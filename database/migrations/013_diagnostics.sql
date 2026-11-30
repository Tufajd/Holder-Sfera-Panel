-- 013_diagnostics.sql — наблюдаемость, предпросмотр TData и метрики.
--
-- accounts.source_type уже есть с миграции 010; приводим старые значения
-- к единому словарю (phone / string / session_file / tdata / unknown).

UPDATE accounts SET source_type = 'string'       WHERE source_type = 'telethon_string';
UPDATE accounts SET source_type = 'session_file' WHERE source_type = 'telethon_file';

ALTER TABLE tdata_jobs ADD COLUMN parser_version TEXT;
ALTER TABLE tdata_jobs ADD COLUMN preview_id TEXT;
ALTER TABLE tdata_jobs ADD COLUMN correlation_id TEXT;

CREATE TABLE IF NOT EXISTS tdata_previews (
    id           TEXT PRIMARY KEY,
    payload_enc  BLOB NOT NULL,
    meta_json    TEXT NOT NULL,
    total        INTEGER NOT NULL,
    created      REAL NOT NULL,
    expires_at   REAL NOT NULL,
    consumed     INTEGER NOT NULL DEFAULT 0
);

CREATE INDEX IF NOT EXISTS ix_tdata_previews_expires
    ON tdata_previews(expires_at);

CREATE TABLE IF NOT EXISTS metrics_daily (
    day         TEXT NOT NULL,
    key         TEXT NOT NULL,
    labels_json TEXT NOT NULL DEFAULT '{}',
    value       REAL NOT NULL DEFAULT 0,
    PRIMARY KEY (day, key, labels_json)
);

CREATE TABLE IF NOT EXISTS problem_mutes (
    key      TEXT PRIMARY KEY,
    muted_at REAL NOT NULL,
    actor    TEXT
);
