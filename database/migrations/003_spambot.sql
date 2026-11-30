-- 003_spambot.sql — результат проверки ограничений у @SpamBot.
-- Проверка не меняет auth_state: ограничения Telegram не мешают держать
-- сессию и работать с папками, это отдельный признак.

ALTER TABLE accounts ADD COLUMN spam_state TEXT;
ALTER TABLE accounts ADD COLUMN spam_details TEXT;
ALTER TABLE accounts ADD COLUMN spam_checked_at TEXT;

CREATE INDEX IF NOT EXISTS ix_accounts_spam_checked ON accounts(spam_checked_at);
