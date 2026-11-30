-- Дата регистрации аккаунта по самому первому доступному сообщению
-- служебного чата Telegram (777000). Значение приблизительное: история
-- чата могла быть очищена, поэтому в интерфейсе оно всегда с «~».
--
--   reg_date        момент первого сообщения, ISO UTC; NULL — не определена
--   reg_source      'auto' (распарсено) или 'manual' (введено руками)
--   reg_error       причина последнего сбоя парсинга; NULL — сбоя нет
--   reg_checked_at  когда парсинг пробовали в последний раз
ALTER TABLE accounts ADD COLUMN reg_date TEXT;
ALTER TABLE accounts ADD COLUMN reg_source TEXT;
ALTER TABLE accounts ADD COLUMN reg_error TEXT;
ALTER TABLE accounts ADD COLUMN reg_checked_at TEXT;
