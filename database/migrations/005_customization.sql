-- Кастомизация отображения аккаунта: только панель, Telegram не меняется.
ALTER TABLE accounts ADD COLUMN custom_name TEXT;
ALTER TABLE accounts ADD COLUMN custom_emoji TEXT;
ALTER TABLE accounts ADD COLUMN custom_tag TEXT;
ALTER TABLE accounts ADD COLUMN custom_color TEXT;
ALTER TABLE accounts ADD COLUMN custom_note TEXT;
