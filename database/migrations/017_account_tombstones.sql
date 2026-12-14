-- Удалённые аккаунты стираются из accounts полностью; остаётся только
-- факт удаления: id и время. Никаких номеров, имён и сессий.
CREATE TABLE IF NOT EXISTS account_tombstones (
    account_id INTEGER PRIMARY KEY,
    deleted_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now'))
);

-- Разовая чистка старых «мягких» удалений: переносим отметку и стираем строки.
INSERT OR REPLACE INTO account_tombstones(account_id, deleted_at)
SELECT id, COALESCE(deleted_at, strftime('%Y-%m-%dT%H:%M:%fZ','now'))
  FROM accounts
 WHERE deleted_at IS NOT NULL;

DELETE FROM accounts WHERE deleted_at IS NOT NULL;
