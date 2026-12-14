-- 016_avatar_fallback.sql - заглушка вместо пустого места у недоступных профилей.
--
-- Аккаунт с отозванной сессией или баном больше не отдаёт профиль: держим за
-- ним общую картинку, пока удачная синхронизация не принесёт настоящее фото.
-- Дальше метку ставит core/account_job.py при SessionInvalidError.

UPDATE accounts
   SET avatar_path = '@fallback',
       updated_at = strftime('%Y-%m-%dT%H:%M:%fZ','now')
 WHERE deleted_at IS NULL
   AND auth_state = 'ERROR';
