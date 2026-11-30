-- 011_account_proxies.sql — прокси на каждом аккаунте.
--   accounts.proxy_mode  'panel' (сеть панели) или 'account' (список аккаунта)
--   accounts.proxy_id    основной прокси из account_proxies; NULL — первый по порядку
--
-- Пароль и MTProxy-секрет хранятся только в secret_enc (AES-GCM хранилища).
-- host/port/username нужны для показа и подключения, поэтому лежат открыто.
ALTER TABLE accounts ADD COLUMN proxy_mode TEXT NOT NULL DEFAULT 'panel';
ALTER TABLE accounts ADD COLUMN proxy_id INTEGER;

CREATE TABLE IF NOT EXISTS account_proxies (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    account_id  INTEGER NOT NULL REFERENCES accounts(id) ON DELETE CASCADE,
    position    INTEGER NOT NULL DEFAULT 0,
    protocol    TEXT NOT NULL,
    host        TEXT NOT NULL,
    port        INTEGER NOT NULL,
    username    TEXT NOT NULL DEFAULT '',
    secret_enc  BLOB NOT NULL DEFAULT X'',
    last_ok_at  TEXT,
    last_error  TEXT,
    created_at  TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')),
    updated_at  TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now'))
);

CREATE INDEX IF NOT EXISTS idx_account_proxies_account
    ON account_proxies(account_id, position, id);
