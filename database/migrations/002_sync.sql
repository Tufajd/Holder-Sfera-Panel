-- 002_sync.sql — пауза синхронизации по аккаунту.
-- retry_after хранит длительность последнего FLOOD_WAIT (для интерфейса),
-- sync_retry_at — момент, раньше которого аккаунт не трогаем.

ALTER TABLE accounts ADD COLUMN sync_retry_at TEXT;

CREATE INDEX IF NOT EXISTS ix_accounts_sync_retry ON accounts(sync_retry_at);
