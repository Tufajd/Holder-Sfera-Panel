-- 007_single_folder.sql — по ТЗ у аккаунта одна папка.
-- Старые many-to-many-связи сводим к последней добавленной, затем
-- запрещаем вторую папку уникальным индексом на уровне базы.

DELETE FROM account_folders
 WHERE rowid NOT IN (
       SELECT MAX(rowid) FROM account_folders GROUP BY account_id
 );

CREATE UNIQUE INDEX IF NOT EXISTS ux_account_folders_one
    ON account_folders(account_id);
