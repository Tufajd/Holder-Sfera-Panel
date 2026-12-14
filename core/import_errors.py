"""Коды и тексты ошибок импорта Telethon-сессии (п. 19 ТЗ).

Тексты безопасны для показа: в них нет сессий, ключей и деталей библиотеки.
"""

from __future__ import annotations

ERROR_TEXT: dict[str, str] = {
    "INVALID_INPUT": "Заполните строку сессии.",
    "INVALID_STRING_FORMAT": "Некорректный формат строки сессии.",
    "INVALID_FILE": "Файл не похож на валидную сессию Telethon.",
    "FILE_TOO_LARGE": "Размер файла превышает допустимый лимит.",
    "MISSING_API_CREDENTIALS": "Укажите API ID и API Hash.",
    "API_CREDENTIALS_INVALID": "Не удалось подключиться: проверьте API ID и API Hash.",
    "SESSION_INVALID": "Сессия недействительна или была отозвана.",
    "NETWORK_ERROR": "Не удалось подключиться к Telegram.",
    "TIMEOUT": "Превышено время ожидания ответа от Telegram.",
    "FLOOD_WAIT": "Telegram временно ограничил запросы. Повторите позже.",
    "ACCOUNT_UNAVAILABLE": "Не удалось получить данные аккаунта.",
    "DUPLICATE_ACCOUNT": "Этот аккаунт уже добавлен в панель.",
    "INTERNAL_ERROR": "Не удалось импортировать сессию. Подробности в логах.",
    "INVALID_ARCHIVE": "Не удалось прочитать архив.",
    "MISSING_TDATA_FILES": "Внутри нет файлов, похожих на TData.",
    "ENCRYPTED_TDATA": "TData зашифрована, нужен локальный пароль.",
    "WRONG_LOCAL_PASSCODE": "Неверный локальный пароль.",
    "UNSUPPORTED_TDATA_VERSION": "Эта версия TData пока не поддерживается.",
    "CONVERSION_FAILED": "Не удалось преобразовать TData в сессию.",
    "PREVIEW_EXPIRED": "Время выбора истекло. Загрузите архив заново.",
    "PREVIEW_NOT_FOUND": "Предпросмотр не найден или уже использован.",
    "NO_ACCOUNTS_SELECTED": "Не выбран ни один аккаунт.",
    "LIMIT_ACCOUNTS_EXCEEDED": "В архиве больше аккаунтов, чем разрешено лимитом. Увеличьте лимит в настройках.",
    "LIMIT_EXCEEDED": "Превышен установленный лимит.",
    "MAINTENANCE_BUSY": "Идёт обслуживание базы, попробуйте через минуту.",
    "NOTHING_TO_IMPORT": "В архиве нет аккаунтов, доступных для импорта.",
    "BACKUP_FAILED": "Не удалось сделать резервную копию базы.",
    "MAINTENANCE_FAILED": "Обслуживание базы завершилось ошибкой.",
    "NO_FREE_DEVICE_PROFILE": "Нет свободных профилей устройств. Добавьте профили и повторите импорт.",
    "DEVICE_PROFILE_BUSY": "Профиль устройства уже занят другим аккаунтом.",
    "PROFILE_APPLY_FAILED": "Не удалось применить профиль устройства.",
    "TDATA_WRITE_FAILED": "Не удалось собрать TData (самопроверка не прошла).",
    "EXPORT_FAILED": "Экспорт аккаунтов завершился ошибкой.",
    "EXPORT_NOT_FOUND": "Экспорт не найден или срок хранения истёк.",
    "EXPORT_SOURCE_INVALID": "Источник экспорта некорректен: проверьте сессии и данные аккаунтов.",
    "EXPORT_ARCHIVE_CORRUPTED": "Архив повреждён: не совпала контрольная сумма или ZIP не читается.",
    "EXPORT_MISSING_FILES": "В архиве не хватает обязательных файлов.",
    "EXPORT_PATH_INVALID": "В архиве небезопасные пути.",
    "EXPORT_WRITE_FAILED": "Не удалось записать архив на диск.",
    "EXPORT_VALIDATION_FAILED": "Архив не прошёл проверку структуры.",
    "EXPORT_ENGINE_UNAVAILABLE": "Движок конвертации не установлен. Установите его в «Эксперт хранилища».",
    "EXPORT_FORMAT_UNSUPPORTED": "Этот формат экспорта не поддерживается.",
    "IMPORT_ENGINE_UNAVAILABLE": "Выбранный движок разбора не установлен. Установите его в «Эксперт хранилища».",
    # служебные коды веб-слоя
    "CSRF": "Страница устарела: обновите её и повторите.",
    "IMPORT_UNAVAILABLE": "Импорт недоступен.",
    "JOB_NOT_FOUND": "Задача импорта не найдена.",
}

HTTP_STATUS: dict[str, int] = {
    "INVALID_INPUT": 400,
    "INVALID_STRING_FORMAT": 400,
    "INVALID_FILE": 400,
    "FILE_TOO_LARGE": 413,
    "MISSING_API_CREDENTIALS": 400,
    "API_CREDENTIALS_INVALID": 400,
    "SESSION_INVALID": 422,
    "NETWORK_ERROR": 502,
    "TIMEOUT": 504,
    "FLOOD_WAIT": 429,
    "ACCOUNT_UNAVAILABLE": 422,
    "DUPLICATE_ACCOUNT": 409,
    "INTERNAL_ERROR": 500,
    "INVALID_ARCHIVE": 400,
    "MISSING_TDATA_FILES": 400,
    "ENCRYPTED_TDATA": 400,
    "WRONG_LOCAL_PASSCODE": 400,
    "UNSUPPORTED_TDATA_VERSION": 422,
    "CONVERSION_FAILED": 422,
    "PREVIEW_EXPIRED": 410,
    "PREVIEW_NOT_FOUND": 404,
    "NO_ACCOUNTS_SELECTED": 400,
    "LIMIT_ACCOUNTS_EXCEEDED": 422,
    "LIMIT_EXCEEDED": 413,
    "MAINTENANCE_BUSY": 503,
    "NOTHING_TO_IMPORT": 422,
    "BACKUP_FAILED": 500,
    "MAINTENANCE_FAILED": 500,
    "NO_FREE_DEVICE_PROFILE": 409,
    "DEVICE_PROFILE_BUSY": 409,
    "PROFILE_APPLY_FAILED": 502,
    "TDATA_WRITE_FAILED": 500,
    "EXPORT_FAILED": 500,
    "EXPORT_NOT_FOUND": 404,
    "EXPORT_SOURCE_INVALID": 422,
    "EXPORT_ARCHIVE_CORRUPTED": 500,
    "EXPORT_MISSING_FILES": 500,
    "EXPORT_PATH_INVALID": 500,
    "EXPORT_WRITE_FAILED": 500,
    "EXPORT_VALIDATION_FAILED": 500,
    "EXPORT_ENGINE_UNAVAILABLE": 409,
    "EXPORT_FORMAT_UNSUPPORTED": 400,
    "IMPORT_ENGINE_UNAVAILABLE": 409,
    "CSRF": 403,
    "IMPORT_UNAVAILABLE": 503,
    "JOB_NOT_FOUND": 404,
}


def text_for(code: str) -> str:
    """Текст для кода; неизвестный код сводится к внутренней ошибке."""
    return ERROR_TEXT.get(code, ERROR_TEXT["INTERNAL_ERROR"])


def status_for(code: str) -> int:
    """HTTP-статус для кода."""
    return HTTP_STATUS.get(code, 500)
