"""Конфигурация «Держателя»: окружение, `.env`, проверка значений.

Модуль ничего не запускает и не подключается к базе — только читает
переменные и превращает их в неизменяемый `Settings`. Ошибки ввода
собираются в `ConfigError`, чтобы `main.py` показал их одной строкой.
"""

from __future__ import annotations

import ipaddress
import os
import secrets
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Mapping

from core.network import (
    MODE_DIRECT,
    MODE_TUN0,
    ProxyConfig,
    parse_proxy_url,
    parse_socks5,
)

LOOPBACK = frozenset({"127.0.0.1", "::1", "localhost"})

# Адреса, под которыми панель видна снаружи через известные туннели.
# Личные домены (именованный туннель Cloudflare, свой домен Localtonet)
# добавляются в HOLDER_ALLOWED_HOSTS.
TUNNEL_HOSTS = {
    "cloudflare": ("*.trycloudflare.com",),
    "localtonet": ("*.localto.net",),
    "tailscale": ("*.ts.net", "100.64.0.0/10"),
}
MIN_PUBLIC_TOKEN = 20
DEFAULT_PORT = 8081
TOKEN_BYTES = 24
DEFAULT_SYNC_MINUTES = 30
DEFAULT_SYNC_JITTER = 5
DEFAULT_UPLOAD_MB = 20
MAX_UPLOAD_MB = 100


class ConfigError(Exception):
    """Некорректная конфигурация: панель не должна стартовать."""


@dataclass(frozen=True)
class Settings:
    """Проверенные настройки процесса.

    Attributes:
        host: Адрес прослушивания (0.0.0.0 безопасен: внешние запросы режет ACCESS_MODE).
        port: TCP-порт панели.
        token: Токен входа в панель.
        password: Пароль хранилища (в память, не на диск).
        db_path: Путь к файлу SQLite.
        log_dir: Каталог для файловых логов.
        net: Сетевой режим Telegram.
        api_id: Telegram API ID или None, если не настроен.
        api_hash: Telegram API hash или None.
        scrypt_n: Параметр N для scrypt.
        scrypt_r: Параметр r для scrypt.
        scrypt_p: Параметр p для scrypt.
        token_generated: True, если токен сгенерирован при старте.
        version: Версия приложения для статуса.
        sync_minutes: Период фоновой синхронизации в минутах, 0 — выключить.
        sync_jitter: Случайный разброс периода в минутах.
        upload_mb: Предельный размер файла для отправки, МБ.
        allowed_hosts: Необязательный список разрешённых Host для внешнего доступа.
        root: Корень приложения (HOLDER_ROOT): database, sessions, exports, imports, logs, tmp, backups.
        access_mode: `local` или `external`.
        auth_enabled: Нужен ли вход по токену (при external всегда да).
        trusted_proxies: Адреса и сети прокси, чьим заголовкам X-Forwarded-For верят.
        token_mode: `launch` (новый токен при каждом запуске) или `fixed`.
        token_ignored: В окружении был токен, но он проигнорирован режимом `launch`.
        cookie_secure: `auto`, `1` или `0`: флаг Secure у cookie.
        log_keep_days: Сколько суток хранить файловые журналы.
    """

    host: str
    port: int
    token: str
    password: str
    db_path: Path
    log_dir: Path
    net: ProxyConfig
    api_id: int | None = None
    api_hash: str | None = None
    scrypt_n: int = 32768
    scrypt_r: int = 8
    scrypt_p: int = 1
    token_generated: bool = False
    version: str = "1.0.0-beta.14"
    sync_minutes: int = DEFAULT_SYNC_MINUTES
    sync_jitter: int = DEFAULT_SYNC_JITTER
    upload_mb: int = DEFAULT_UPLOAD_MB
    allowed_hosts: tuple[str, ...] = ()
    cookie_secure: str = "auto"
    root: Path = Path(".")
    sessions_root: Path | None = None
    imports_root: Path | None = None
    tmp_root: Path | None = None
    backups_root: Path | None = None
    access_mode: str = "local"
    auth_enabled: bool = True
    trusted_proxies: tuple[str, ...] = ("127.0.0.1", "::1")
    token_mode: str = "launch"
    token_ignored: bool = False
    local_secret: str = ""
    backup_keep: int = 7
    backup_hours: int = 12
    log_keep_days: int = 7
    local_only: bool = False
    import_max_mb: int = 10
    import_timeout: int = 30
    import_connect_timeout: int = 15
    avatar_timeout: int = 10
    tdata_max_mb: int = 200
    tdata_timeout: int = 180
    proxy_check_minutes: int = 0

    @property
    def import_max_bytes(self) -> int:
        """Предельный размер файла `.session` для импорта, байты."""
        return self.import_max_mb * 1024 * 1024

    @property
    def tdata_max_bytes(self) -> int:
        """Предельный размер архива TData, байты."""
        return self.tdata_max_mb * 1024 * 1024

    @property
    def public_mode(self) -> bool:
        """Внешний доступ включён: запросы через туннель и по сети разрешены (нужен вход)."""
        return self.access_mode == "external"

    @property
    def sessions_dir(self) -> Path:
        return self.sessions_root or self.root / "sessions"

    @property
    def exports_dir(self) -> Path:
        return self.root / "Files"

    @property
    def imports_dir(self) -> Path:
        return self.imports_root or self.root / "imports"

    @property
    def tmp_dir(self) -> Path:
        return self.tmp_root or self.root / "tmp"

    @property
    def backups_dir(self) -> Path:
        return self.backups_root or self.root / "backups"

    def is_trusted_proxy(self, ip: str) -> bool:
        """Входит ли адрес источника в TRUSTED_PROXIES (точный адрес или сеть)."""
        try:
            address = ipaddress.ip_address(ip)
        except ValueError:
            return False
        for entry in self.trusted_proxies:
            try:
                if address in ipaddress.ip_network(entry, strict=False):
                    return True
            except ValueError:
                continue
        return False

    def host_allowed(self, host: str) -> bool:
        """Разрешён ли заголовок Host.

        При внешнем доступе без списка имён принимается любое: защищают вход,
        проверка Origin и CSRF. Иначе нужен loopback или запись из списка.
        """
        if self.access_mode == "external" and not self.allowed_hosts:
            return True
        return self.host_listed(host)

    def host_listed(self, host: str) -> bool:
        """Host в списке: loopback, точное имя, `*.домен` или сеть CIDR."""
        name = (host or "").strip().lower()
        if name in LOOPBACK:
            return True
        for entry in self.allowed_hosts:
            if entry.startswith("*."):
                if name.endswith(entry[1:]) and len(name) > len(entry) - 1:
                    return True
            elif "/" in entry:
                try:
                    if ipaddress.ip_address(name) in ipaddress.ip_network(entry, strict=False):
                        return True
                except ValueError:
                    continue
            elif name == entry:
                return True
        return False

    @property
    def api_configured(self) -> bool:
        """Готовы ли ключи Telegram API для авторизации."""
        return self.api_id is not None and bool(self.api_hash)

    @property
    def sync_enabled(self) -> bool:
        """Включён ли фоновый цикл синхронизации."""
        return self.sync_minutes > 0

    @property
    def sync_interval_seconds(self) -> float:
        """Период цикла в секундах."""
        return self.sync_minutes * 60.0

    @property
    def sync_jitter_seconds(self) -> float:
        """Разброс периода в секундах."""
        return self.sync_jitter * 60.0

    @property
    def base_url(self) -> str:
        """Адрес панели для сообщений в консоли."""
        return f"http://{self.host}:{self.port}/"

    @property
    def upload_bytes(self) -> int:
        """Предел размера файла в байтах."""
        return self.upload_mb * 1024 * 1024


def load_env(path: Path) -> None:
    """Подхватить пары KEY=VALUE из файла, не перетирая уже заданные.

    Args:
        path: Путь к `.env`. Отсутствующий файл молча игнорируется.
    """
    if not path.exists():
        return
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        os.environ.setdefault(key.strip(), _clean_value(value))


def _clean_value(raw: str) -> str:
    """Значение из `.env`: строка в кавычках берётся целиком, иначе обрезается ` # комментарий`."""
    text = raw.strip()
    if text[:1] in ('"', "'"):
        end = text.find(text[0], 1)
        if end != -1:
            return text[1:end]
        return text[1:]
    cut = text.find(" #")
    if cut != -1:
        text = text[:cut]
    return text.strip().strip('"').strip("'")


def _first(environ: Mapping[str, str], *keys: str, default: str | None = None) -> str | None:
    """Первое непустое значение из списка имён (каноническое имя первым)."""
    for key in keys:
        value = _read(environ, key)
        if value is not None:
            return value
    return default


ALIASES = {
    "HOST": "HOLDER_HOST",
    "PORT": "HOLDER_PORT",
    "TELEGRAM_API_ID": "TG_API_ID",
    "TELEGRAM_API_HASH": "TG_API_HASH",
    "AUTH_SECRET": "HOLDER_TOKEN",
}


def _with_aliases(environ: Mapping[str, str]) -> dict[str, str]:
    """Копия окружения, где короткие имена из ТЗ заполняют канонические `HOLDER_*`."""
    merged = dict(environ)
    for short, canonical in ALIASES.items():
        if not merged.get(canonical) and merged.get(short):
            merged[canonical] = merged[short]
    return merged


def _read(environ: Mapping[str, str], key: str, default: str | None = None) -> str | None:
    value = environ.get(key)
    if value is None or value == "":
        return default
    return value


def _parse_int(environ: Mapping[str, str], key: str, default: int, *,
               minimum: int = 1, maximum: int | None = None) -> int:
    raw = _read(environ, key, str(default))
    try:
        value = int(str(raw))
    except ValueError as exc:
        raise ConfigError(f"{key} должно быть числом, получено {raw!r}") from exc
    if value < minimum:
        raise ConfigError(f"{key} должно быть не меньше {minimum}")
    if maximum is not None and value > maximum:
        raise ConfigError(f"{key} должно быть не больше {maximum}")
    return value


def _parse_hosts(environ: Mapping[str, str]) -> tuple[str, ...]:
    """Разрешённые Host: пресеты туннелей и свои записи из окружения."""
    result: list[str] = []
    names = str(_read(environ, "HOLDER_TUNNELS", "")).lower().replace(";", ",").split(",")
    for name in (n.strip() for n in names if n.strip()):
        if name == "all":
            for hosts in TUNNEL_HOSTS.values():
                result.extend(hosts)
        elif name in TUNNEL_HOSTS:
            result.extend(TUNNEL_HOSTS[name])
        else:
            raise ConfigError(
                f"HOLDER_TUNNELS: неизвестный туннель {name!r}, доступны {', '.join(TUNNEL_HOSTS)} или all"
            )
    for raw in str(_read(environ, "HOLDER_ALLOWED_HOSTS", "")).split(","):
        entry = raw.strip().lower()
        if not entry:
            continue
        if "://" in entry or "/" in entry and not _is_network(entry):
            raise ConfigError(f"HOLDER_ALLOWED_HOSTS: нужен домен или адрес без схемы, получено {raw.strip()!r}")
        result.append(entry.split(":")[0] if "/" not in entry and entry.count(":") == 1 else entry)
    return tuple(dict.fromkeys(result))


def _is_network(entry: str) -> bool:
    try:
        ipaddress.ip_network(entry, strict=False)
    except ValueError:
        return False
    return True


def _parse_flag(environ: Mapping[str, str], key: str, default: str) -> str:
    value = str(_read(environ, key, default)).lower()
    if value not in {"auto", "1", "0"}:
        raise ConfigError(f"{key} принимает auto, 1 или 0, получено {value!r}")
    return value


def _parse_host(environ: Mapping[str, str], hosts: tuple[str, ...]) -> str:
    """Проверить адрес прослушивания, не смешивая его с заголовком Host.

    `0.0.0.0` и `::` допустимы: снаружи их закрывает ACCESS_MODE/вход.
    """
    raw = str(_read(environ, "HOLDER_HOST", "127.0.0.1")).strip()
    if not raw or any(ch.isspace() for ch in raw) or "://" in raw or "/" in raw:
        raise ConfigError(f"HOLDER_HOST: некорректный адрес {raw!r}")
    try:
        ipaddress.ip_address(raw)
    except ValueError:
        if not raw.replace("-", "").replace(".", "").replace("_", "").isalnum():
            raise ConfigError(f"HOLDER_HOST: некорректный адрес {raw!r}") from None
        if len(raw) > 253:
            raise ConfigError("HOLDER_HOST: слишком длинный адрес")
    wildcard = raw in {"0.0.0.0", "::"}
    if not wildcard and raw not in LOOPBACK and not hosts:
        raise ConfigError(
            f"панель слушает только loopback, а не {raw!r}; чтобы открыть её через туннель, "
            "задайте HOLDER_TUNNELS или HOLDER_ALLOWED_HOSTS"
        )
    return raw


def _build_network(environ: Mapping[str, str]) -> ProxyConfig:
    mode = str(_read(environ, "HOLDER_NET_MODE", MODE_DIRECT)).lower()
    try:
        if mode == "mtproxy":
            return parse_proxy_url(str(_read(environ, "HOLDER_MT_PROXY_URL", "")))
        if mode == "tun0":
            return ProxyConfig(MODE_TUN0)
        if mode in {"vpn", "socks5"}:
            return parse_socks5(str(_read(environ, "HOLDER_SOCKS5", "127.0.0.1:1080")))
    except Exception as exc:  # доменные ошибки прокси -> ошибка конфигурации
        raise ConfigError(f"сетевой режим {mode!r}: {exc}") from exc
    return ProxyConfig(MODE_DIRECT)


def _parse_api(environ: Mapping[str, str]) -> tuple[int | None, str | None]:
    raw_id = _read(environ, "TG_API_ID")
    api_hash = _read(environ, "TG_API_HASH")
    if not raw_id or not api_hash:
        return None, None
    try:
        return int(raw_id), api_hash
    except ValueError as exc:
        raise ConfigError("TG_API_ID должно быть числом") from exc


def _parse_sync(environ: Mapping[str, str]) -> tuple[int, int]:
    """Период и разброс синхронизации: 0 минут выключает цикл."""
    minutes = _parse_int(
        environ, "HOLDER_SYNC_MINUTES", DEFAULT_SYNC_MINUTES, minimum=0
    )
    if minutes == 0:
        return 0, 0
    jitter = _parse_int(
        environ, "HOLDER_SYNC_JITTER", DEFAULT_SYNC_JITTER, minimum=0
    )
    if jitter > minutes:
        raise ConfigError(
            "HOLDER_SYNC_JITTER не может быть больше HOLDER_SYNC_MINUTES"
        )
    return minutes, jitter


def settings_from_env(
    base_dir: Path,
    environ: Mapping[str, str] | None = None,
    password_lookup: Callable[[], str] | None = None,
) -> Settings:
    """Собрать и проверить настройки из окружения.

    Args:
        base_dir: Каталог проекта; от него считаются пути по умолчанию.
        environ: Источник переменных, по умолчанию `os.environ`.
        password_lookup: Функция запроса пароля, если его нет в окружении.

    Returns:
        Готовые настройки.

    Raises:
        ConfigError: Значение отсутствует или некорректно.
    """
    source = _with_aliases(environ if environ is not None else os.environ)

    mode = str(_read(source, "ACCESS_MODE", "local")).lower()
    if mode not in {"local", "external"}:
        raise ConfigError(f"ACCESS_MODE принимает local или external, получено {mode!r}")
    auth_enabled = _parse_bool(source, "AUTH_ENABLED", True)
    if mode == "external" and not auth_enabled:
        raise ConfigError("ACCESS_MODE=external запрещён при AUTH_ENABLED=false: внешний доступ без входа не запускается")

    token_mode = str(_read(source, "HOLDER_TOKEN_MODE", "launch")).lower()
    if token_mode not in {"launch", "fixed"}:
        raise ConfigError(f"HOLDER_TOKEN_MODE принимает launch или fixed, получено {token_mode!r}")
    given = _read(source, "HOLDER_TOKEN")
    token_ignored = False
    if token_mode == "fixed" and given:
        token, token_generated = given, False
        if mode == "external" and (len(token) < MIN_PUBLIC_TOKEN or token.lower().startswith("change-me")):
            raise ConfigError(
                f"для внешнего доступа фиксированный токен должен быть случайным и не короче {MIN_PUBLIC_TOKEN} символов"
            )
    else:
        token, token_generated = secrets.token_urlsafe(TOKEN_BYTES), True
        token_ignored = bool(given)

    password = _read(source, "HOLDER_PASSWORD")
    if password is None:
        password = password_lookup() if password_lookup is not None else ""
    if not password:
        raise ConfigError("пустой пароль хранилища")

    api_id, api_hash = _parse_api(source)
    sync_minutes, sync_jitter = _parse_sync(source)
    upload_mb = _parse_int(source, "HOLDER_UPLOAD_MB", DEFAULT_UPLOAD_MB, minimum=1)
    if upload_mb > MAX_UPLOAD_MB:
        raise ConfigError(f"HOLDER_UPLOAD_MB не может быть больше {MAX_UPLOAD_MB}")

    root = Path(str(_read(source, "HOLDER_ROOT", str(base_dir)))).expanduser()
    allowed_hosts = _parse_hosts(source)
    return Settings(
        host=_parse_host(source, allowed_hosts),
        port=_parse_int(source, "HOLDER_PORT", DEFAULT_PORT, maximum=65535),
        token=token,
        password=password,
        db_path=Path(str(_read(source, "HOLDER_DB", str(root / "database" / "holder.db")))).expanduser(),
        log_dir=Path(str(_read(source, "HOLDER_LOG_DIR", str(root / "logs")))).expanduser(),
        net=_build_network(source),
        api_id=api_id,
        api_hash=api_hash,
        scrypt_n=_parse_int(source, "HOLDER_SCRYPT_N", 32768),
        scrypt_r=_parse_int(source, "HOLDER_SCRYPT_R", 8),
        scrypt_p=_parse_int(source, "HOLDER_SCRYPT_P", 1),
        token_generated=token_generated,
        sync_minutes=sync_minutes,
        sync_jitter=sync_jitter,
        upload_mb=upload_mb,
        allowed_hosts=allowed_hosts,
        cookie_secure=_parse_flag(source, "HOLDER_COOKIE_SECURE", "auto"),
        root=root,
        sessions_root=_optional_dir(source, "HOLDER_SESSIONS_DIR"),
        imports_root=_optional_dir(source, "HOLDER_IMPORTS_DIR"),
        tmp_root=_optional_dir(source, "HOLDER_TMP_DIR"),
        backups_root=_optional_dir(source, "HOLDER_BACKUPS_DIR"),
        access_mode=mode,
        auth_enabled=auth_enabled,
        local_only=_parse_bool(source, "HOLDER_LOCAL_ONLY", False),
        local_secret=str(_read(source, "HOLDER_LOCAL_SECRET", "") or "").strip(),
        trusted_proxies=_parse_proxies(source),
        token_mode=token_mode,
        token_ignored=token_ignored,
        backup_keep=_parse_int(source, "HOLDER_BACKUP_KEEP", 7, minimum=1),
        backup_hours=_parse_int(source, "HOLDER_BACKUP_HOURS", 12, minimum=1),
        log_keep_days=_parse_int(source, "HOLDER_LOG_KEEP_DAYS", 7, minimum=1),
        import_max_mb=_parse_int(source, "HOLDER_IMPORT_MAX_MB", 10, minimum=1),
        import_timeout=_parse_int(source, "HOLDER_IMPORT_TIMEOUT", 30, minimum=5),
        import_connect_timeout=_parse_int(source, "HOLDER_IMPORT_CONNECT_TIMEOUT", 15, minimum=3),
        avatar_timeout=_parse_int(source, "HOLDER_AVATAR_TIMEOUT", 10, minimum=3),
        tdata_max_mb=_parse_int(source, "HOLDER_TDATA_MAX_MB", 200, minimum=1),
        tdata_timeout=_parse_int(source, "HOLDER_TDATA_TIMEOUT", 180, minimum=10),
        proxy_check_minutes=_parse_int(
            source, "HOLDER_PROXY_CHECK_MINUTES", 0, minimum=0
        ),
    )


def _parse_bool(environ: Mapping[str, str], key: str, default: bool) -> bool:
    raw = _read(environ, key)
    if raw is None:
        return default
    value = raw.strip().lower()
    if value in {"1", "true", "yes", "on"}:
        return True
    if value in {"0", "false", "no", "off"}:
        return False
    raise ConfigError(f"{key} принимает true или false, получено {raw!r}")


def _parse_proxies(environ: Mapping[str, str]) -> tuple[str, ...]:
    """TRUSTED_PROXIES: адреса и сети через запятую.

    Явное значение (включая пустое) используется как есть. Без него loopback
    доверяется только при настроенном туннеле или списке имён: агент туннеля
    слушает 127.0.0.1 и передаёт заголовки клиента. В обычном локальном режиме
    заголовки прокси от loopback игнорируются, чтобы локальный процесс не мог
    подменить X-Forwarded-For и ключ лимитера входа.
    """
    raw = _read(environ, "TRUSTED_PROXIES")
    if raw is None:
        if "TRUSTED_PROXIES" in environ:
            return ()
        tunnels = str(_read(environ, "HOLDER_TUNNELS", "") or "").strip()
        hosts = str(_read(environ, "HOLDER_ALLOWED_HOSTS", "") or "").strip()
        return ("127.0.0.1", "::1") if (tunnels or hosts) else ()
    result = []
    for item in (part.strip() for part in raw.split(",")):
        if not item:
            continue
        try:
            ipaddress.ip_network(item, strict=False)
        except ValueError as exc:
            raise ConfigError(f"TRUSTED_PROXIES: {item!r} не адрес и не сеть") from exc
        result.append(item)
    return tuple(result)


def _optional_dir(source: Mapping[str, str] | None, key: str) -> Path | None:
    """Необязательный путь из окружения; пустое значение — брать по умолчанию."""
    raw = _read(source, key)
    if raw is None or not str(raw).strip():
        return None
    return Path(str(raw).strip()).expanduser()


def ensure_layout(settings: Settings) -> None:
    """Создать каталоги: Database (база, сессии, бэкапы) и Files (экспорты по типам)."""
    files = settings.exports_dir
    folders = (
        settings.db_path.parent, settings.sessions_dir, files,
        settings.imports_dir, settings.log_dir, settings.tmp_dir, settings.backups_dir,
        files / "Panel",
        files / "Accounts" / "tdata",
        files / "Accounts" / "telethon",
        files / "Accounts" / "convertor",
        files / "Logs",
        files / "Diagnostics",
    )
    for folder in folders:
        try:
            folder.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            raise ConfigError(f"не удалось создать каталог {folder}: {exc.strerror or exc}") from exc
