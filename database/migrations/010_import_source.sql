-- 010_import_source.sql — откуда пришёл аккаунт.
--   source_type  'phone' (вход по коду), 'telethon_string' или 'telethon_file'
--   imported_at  момент импорта готовой сессии; NULL для входа по номеру
ALTER TABLE accounts ADD COLUMN source_type TEXT NOT NULL DEFAULT 'phone';
ALTER TABLE accounts ADD COLUMN imported_at TEXT;
