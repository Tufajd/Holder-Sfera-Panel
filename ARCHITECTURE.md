# Архитектура Holder Sfera

Документ описывает текущее устройство проекта: как он запускается, из каких слоёв состоит и где искать нужный модуль. Пользовательская часть и запуск — в [README.md](README.md). English version: [ARCHITECTURE.en.md](ARCHITECTURE.en.md).

## Стек

| Слой | Технологии |
|---|---|
| Backend | Python 3.12, FastAPI, Uvicorn, Jinja2 |
| Telegram | Telethon 1.45, `python-socks`, MTProxy |
| Хранилище | SQLite (WAL, внешние ключи), миграции из `database/migrations/` |
| Шифрование | `cryptography`: scrypt + AES-GCM; для Telethon — `cryptg`, `libssl` или `pyaes` |
| Логи | stdlib `logging` + `structlog`, JSON-файлы и суточная ротация |
| Frontend | Готовые JS/CSS без сборщика, SSE для живых обновлений |
| Android | Kotlin, Jetpack Compose, Chaquopy 3.13 (`arm64-v8a`) |
| Windows | Kotlin, Compose Desktop, встроенный Python 3.13, Rust-помощник |
| Проверки | pytest, Hypothesis, ruff, vulture, mutmut |

## Запуск

```text
python main.py
  ├─ _app_base()             # HOLDER_BASE_DIR, каталог бинарника или проекта
  ├─ load_env(.env)          # KEY=VALUE, кавычки и inline-комментарии
  ├─ settings_from_env()     # проверка значений → Settings
  ├─ ensure_layout()         # database/, sessions/, exports/, imports/, logs/, tmp/, backups/
  ├─ build_core(settings)    # Database, миграции, Vault, сервисы, worker
  └─ create_app(...)         # FastAPI, AppDeps, роутеры
       └─ uvicorn.run(host, port)
```

- `HOLDER_TOKEN_MODE=launch` создаёт новый токен входа при каждом запуске; `fixed` берёт значение из `HOLDER_TOKEN`.
- `ACCESS_MODE=external` не запускается с выключенным `AUTH_ENABLED`.
- При остановке вызывается `shutdown(core)`: воркер, бот и фоновые задачи завершаются, хеш базы записывается.

## Поток запроса

```text
Браузер ──HTTP──► middleware (Host, Origin, CSRF, лимит тела, сессия, права)
                       ▼
                  web/routes/* ──► core/* ──► SQLite
                       │            │
                       │            ├─ Worker ──► Sync / Send / SpamBot / ...
                       │            │               └─ AccountJob ──► TelethonPort ──► Telegram
                       │            └─ events.log_event ──► logs
                       ▼
                  HTML / JSON / SSE / файлы
```

Локальные приложения не используют браузерные страницы: они обращаются к `web/routes/native.py` (`/api/native/*`) с loopback. Каждый запрос обязан нести заголовок `X-Holder-Native: 1`, а при заданном `HOLDER_LOCAL_SECRET` — ещё и `X-Holder-Secret`.

## Каталоги

| Путь | Назначение |
|---|---|
| `main.py` | Точка входа |
| `core/` | Доменная логика: конфиг, БД, крипто, аккаунты, папки, задачи, импорт/экспорт, сеть, диагностика |
| `core/converters/` | Адаптеры внешних конвертеров и изолированные окружения |
| `web/` | HTTP-слой: `app.py`, `access.py`, `security.py`, `policy.py`, `deps.py`, `uploads.py` |
| `web/routes/` | Маршруты по областям: аккаунты, папки, отправка, настройки, импорт, экспорт, TData, устройства, диагностика, native API |
| `web/templates/`, `web/static/` | Jinja2-шаблоны, стили, скрипты, шрифты |
| `database/migrations/` | SQL-миграции 001–017 |
| `tools/` | Сборка монолита и Nuitka, упаковка Windows, проверка пароля, синхронизация `sources/` |
| `android-chaquopy/` | Android-приложение и модуль Core Hub |
| `win-desktop/` | Windows-приложение и Rust-помощник |
| `tests/` | pytest, property-тесты Hypothesis |

## Ядро

- **Конфиг и база.** `config.py` читает окружение и алиасы (`HOST`, `PORT`, `TELEGRAM_API_ID/HASH`, `AUTH_SECRET`), возвращает `Settings`. `db.py` открывает SQLite, накатывает миграции и держит транзакции.
- **Хранилище.** `crypto.py` выводит ключ из `HOLDER_PASSWORD` через scrypt; соль и verifier лежат в `settings`. Сессии привязаны к `account_id` через AAD, секреты прокси — к `proxy_id`.
- **Аккаунты.** `accounts.py` хранит состояния `NEW → AWAIT_CODE → AWAIT_PASSWORD → READY` (плюс `ERROR`, `CANCELLED`), `auth_fsm.py` ведёт вход, `telethon_import.py` и `tdata_import.py` — импорт готовых сессий.
- **TData.** `tdata_read.py`, `tdata_write.py`, `tdata_preview.py` и `tdata_autobackup.py` реализуют собственный разбор и сборку `tdata`: превью, импорт, экспорт, восстановление версии TDF-файлов и отправку скелета аккаунтов боту.
- **Задачи.** `jobs.py` хранит очередь в таблице `jobs`, `worker.py` выполняет обработчики, `account_job.py` даёт базовый класс для задач с сессией аккаунта.
- **Синхронизация и действия.** `sync.py` обновляет профили, `avatars.py` — фото и дату регистрации, `spambot.py` и `codes.py` проверяют ограничения и читают коды из `777000`, `send.py` отправляет сообщения и файлы, `sessions.py` управляет активными сессиями.
- **Сеть.** `network.py` описывает режимы `direct`, `tun0`, `socks5`, `mtproxy`; `network_service.py` применяет настройки; `preflight.py` и `netdiag.py` проверяют соединение; `account_proxies.py` и `proxy_health.py` ведут прокси аккаунтов и переключение при сбое.
- **Данные и обслуживание.** `portability.py` собирает и сливает архивы `.holder`, `backup.py` делает копии базы, `integrity.py` сверяет хеш файла при запуске, `maintenance.py` чистит и сжимает базу, `metrics.py` считает суточные показатели, `problems.py` собирает активные проблемы.
- **Уведомления.** `alerts.py` и `alerts_view.py` обслуживают Telegram-бота и внешние каналы; токен и чат бота хранятся в зашифрованной БД. В локальных приложениях сервис уведомлений не создаётся, а автобэкап TData берёт `HOLDER_TG_BOT_TOKEN` и `HOLDER_TG_CHAT_ID` из `.env`.

## База данных

SQLite в режиме WAL, один файл. Миграции нумеруются и применяются по имени.

Основные таблицы: `accounts`, `account_tombstones` (удалённые аккаунты с сохранённой записью о них), `account_proxies`, `folders`, `account_folders`, `jobs`, `sync_runs`, `logs`, `settings`, `tdata_jobs`, `tdata_previews`, `device_profiles`, `device_profile_reservations`, `device_profile_log`, `export_jobs`, `metrics_daily`, `problem_mutes`, `panel_devices`, `panel_notices`.

Ограничения держит сама БД: уникальный живой номер телефона, `READY` невозможен без сохранённой сессии, одна активная задача на аккаунт, один идущий проход синхронизации, одна папка на аккаунт, отсутствие циклов в дереве папок.

## Фоновые процессы

| Процесс | Запуск | Остановка |
|---|---|---|
| `SyncService` | при старте, если синхронизация включена и заданы ключи API | `request_stop` |
| Preflight-проверка | при старте | завершается сама |
| `AlertsService` | при старте, если это не локальное приложение | `stop()` |
| `ProxyHealthService` | если задан интервал проверки прокси | `request_stop` |
| `TdataImportService` | по запросу | `shutdown()` |
| `AuthService` | по запросам | `close_all()` |

Пауза синхронизации, гостевой доступ и незавершённый вход живут в памяти и сбрасываются при перезапуске.

## Доступ и безопасность

- Пароль → scrypt → AES-GCM; сам пароль не хранится.
- Cookie сессии — HMAC от токена с TTL и сравнением за постоянное время. CSRF проверяется по cookie и полю или заголовку.
- Запросы на изменение принимаются только с Origin/Referer страниц панели; Host сверяется со списком.
- `X-Forwarded-For` и `CF-Connecting-IP` учитываются только от доверенных прокси. Лимит попыток входа считается по реальному IP.
- Заголовки ответа: запрет встраивания во фрейм, `noindex`, `no-store` для страниц, HSTS при HTTPS.
- Журнал редактирует секреты по именам полей и маскирует длинные hex/base64.

## Проверки и сборка

```bash
pip install -r requirements-dev.txt
ruff check .
python -m pytest -q
python -m vulture
python -m pyright .
```

Property-тесты (`tests/test_properties.py`) проверяют разбор адресов, конфига, `.holder` и TData на случайных входах. `mutmut` настроен на `core/`.

Сборка:

- `python tools/build_monolith.py` — один файл `holder.py` с кодом, шаблонами, шрифтами и миграциями внутри.
- `python tools/build_nuitka.py` — бинарник под целевую платформу.
- `python tools/package_win.py` — переносимый комплект Windows.
- `tools/sync_sources.py` — обновление снимков `sources/win` и `sources/android`.
- `python tools/check_password.py` — read-only диагностика пароля хранилища.
- `python proxytest.py` — проверка MTProto через прокси.
