"""Доменные ошибки. Ядро не знает про Telethon: транспорт переводит
свои исключения в эти типы на границе."""

from __future__ import annotations


class HolderError(Exception):
    """Базовая ошибка приложения."""


class VaultError(HolderError):
    """Ключ не подошёл или шифротекст повреждён."""


class ConflictError(HolderError):
    """Нарушен инвариант: занято, дубликат, недопустимый переход."""


class FolderError(ConflictError):
    """Некорректная операция с папками (цикл, глубина, дубликат имени)."""


class AuthError(HolderError):
    """Telegram отказал в авторизации (код, пароль, номер)."""


class SessionInvalidError(AuthError):
    """Сохранённая сессия отозвана: нужна повторная авторизация."""


class FloodWait(HolderError):
    """Telegram просит подождать. Повторяем только после явного разрешения."""

    def __init__(self, seconds: int, message: str = "") -> None:
        self.seconds = int(seconds)
        super().__init__(message or f"FLOOD_WAIT: {self.seconds} с")


class TransportError(HolderError):
    """Сеть или прокси: соединение не установлено."""


class UnknownOutcome(HolderError):
    """Результат операции неизвестен (обрыв после отправки). Не повторяем."""


class SendError(HolderError):
    """Сообщение отправить нельзя: получатель, текст или файл не подходят."""


BAN_TEXT = "аккаунт заблокирован Telegram"


class AccountBanned(SessionInvalidError):
    """Telegram заблокировал или деактивировал аккаунт: статус `banned`."""


class PeerFlood(HolderError):
    """Telegram отказал в рассылке (PEER_FLOOD): аккаунту нужен карантин."""


class ArchiveError(HolderError):
    """Архив `.holder` не создан или не принят; текст безопасен для показа."""


class ApiCredentialsError(HolderError):
    """Telegram не принял API ID / API Hash (API_ID_INVALID)."""


class SessionFormatError(HolderError):
    """Строка или файл не похожи на сессию Telethon; текст безопасен для показа."""


class ImportSessionError(HolderError):
    """Импорт сессии не удался: код для API и понятный пользователю текст."""

    def __init__(self, error_code: str, message: str | None = None) -> None:
        from core.import_errors import text_for

        self.error_code = error_code
        self.message = message or text_for(error_code)
        super().__init__(self.message)


class ExportError(HolderError):
    """Ошибка экспорта с точным этапом и кодом для диагностики."""

    def __init__(self, error_code: str, message: str | None = None, *, stage: str = "") -> None:
        from core.import_errors import text_for

        self.error_code = error_code
        self.stage = stage
        self.message = message or text_for(error_code)
        super().__init__(self.message)


class TDataConversionError(HolderError):
    """Архив TData не удалось превратить в сессию Telethon."""

    def __init__(self, error_code: str, message: str | None = None) -> None:
        from core.import_errors import text_for

        self.error_code = error_code
        self.message = message or text_for(error_code)
        super().__init__(self.message)
