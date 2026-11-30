-- 004_account_folders.sql — привязка аккаунтов к папкам (многие ко многим).
-- Один аккаунт может лежать в нескольких папках, папка — содержать много
-- аккаунтов. Повторная привязка не создаёт дубль: первичный ключ по паре.
-- Удаление папки или аккаунта убирает связи каскадом.

CREATE TABLE IF NOT EXISTS account_folders (
    account_id INTEGER NOT NULL REFERENCES accounts(id) ON DELETE CASCADE,
    folder_id  INTEGER NOT NULL REFERENCES folders(id)  ON DELETE CASCADE,
    added_at   TEXT    NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')),
    PRIMARY KEY (account_id, folder_id)
);

CREATE INDEX IF NOT EXISTS ix_account_folders_folder ON account_folders(folder_id);
