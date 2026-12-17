# Держатель (Holder Sfera) — архитектура и карта кода

> Документ для развития проекта: что уже есть, как это реализовано, какие
> технологии используются и где находятся точки роста. Описывает текущее
> состояние кода, а не пожелания из ТЗ.

---

## 1. Что это за проект

«Держатель» — локальная веб-панель для управления парком аккаунтов Telegram.
Запускается на телефоне (Termux), мини-ПК или сервере, хранит всё в одном
SQLite-файле, общается с Telegram через Telethon. Панель умеет:

- добавлять аккаунты по номеру (код + 2FA) и импортировать готовые сессии
  (StringSession, `.session`, TData из Telegram Desktop);
- держать аккаунты в папках, искать, массово переносить, кастомизировать
  отображение (имя, эмодзи, метка, цвет);
- фоново синхронизировать профили (имя, username, телефон, аватар, дата
  регистрации);
- проверять ограничения через @SpamBot, забирать код входа из чата 777000;
- отправлять сообщения и файлы с выбранного аккаунта;
- работать через прокси: общий сетевой режим панели и отдельные прокси на
  каждый аккаунт с failover;
- импортировать/экспортировать/сливать данные между панелями архивом `.holder`;
- уведомлять администратора через Telegram-бота, webhook, ntfy, Gotify;
- отдавать живые события в браузер через SSE (`/events`);
- разграничивать доступ: local/external, токен входа, права гостей,
  автозакрытие внешнего доступа.

---

## 2. Стек

| Слой | Технологии |
|---|---|
| Язык | Python 3.12 (`from __future__ import annotations`, `str \| None`) |
| Web | FastAPI + Starlette, Uvicorn |
| Шаблоны | Jinja2 (`web/templates`) |
| Frontend | Нативный JS без сборки (`web/static/app.js`, `login.js`, `mcu.js`), CSS, SSE |
| Telegram | Telethon 1.45 |
| БД | SQLite (WAL, foreign_keys, `sqlite3` из stdlib) |
| Крипто | `cryptography`: scrypt (KDF) + AES-GCM; Telethon — `cryptg` (опция) / `libssl` / `pyaes` |
| Логи | stdlib `logging` + `structlog`, JSON-файл с суточной ротацией |
| Сеть | `python-socks[asyncio]`, httpx (алерты), MTProxy через Telethon |
| Тесты | pytest, pytest-asyncio, Hypothesis; vulture, mutmut; ruff, pyright |
| Сборка | `tools/build_monolith.py` (один `holder.py`), `tools/build_nuitka.py` (onefile) |
| Платформы | Termux/Android, Linux, macOS, Windows (импорт `fcntl` опционален) |

Зависимости: `requirements.txt` (рантайм, включая Pillow для сжатия аватаров),
`requirements-optional.txt` (ускоритель AES-IGE `cryptg`, опционально),
`requirements-dev.txt` (тесты, ruff, Hypothesis, vulture, mutmut), `requirements-build.txt`
(Nuitka). Сборка монолита `holder.py` обходится без Pillow и Nuitka.

---

## 3. Структура репозитория

```
holder/
├── main.py                  # точка входа: env → Settings → ядро → uvicorn
├── proxytest.py             # dev-спайк: реальный MTProto через прокси
├── core/                    # вся доменная логика (Telethon изолирован)
│   ├── config.py            # окружение/.env → Settings
│   ├── db.py                # SQLite, миграции, транзакции, vault
│   ├── crypto.py            # scrypt + AES-GCM, AAD
│   ├── errors.py            # доменные ошибки
│   ├── logging.py           # structlog + суточная ротация
│   ├── events.py            # журнал событий с редакцией секретов
│   ├── accounts.py          # репозиторий accounts
│   ├── folders.py           # дерево папок
│   ├── assignments.py       # аккаунт ↔ папка
│   ├── status.py            # ok/risk/banned/unauthorized, карта
│   ├── regdate.py           # дата регистрации
│   ├── quarantine.py        # реакция на PEER_FLOOD
│   ├── avatars.py           # скачивание и нормализация фото
│   ├── jobs.py              # очередь задач
│   ├── worker.py            # исполнитель очереди
│   ├── account_job.py       # база для задач с сессией аккаунта
│   ├── auth_fsm.py          # FSM входа (код/2FA)
│   ├── telethon_port.py     # адаптер Telethon → TelegramPort
│   ├── telethon_import.py   # импорт готовых сессий
│   ├── tdata_read.py        # чтение TData без зависимостей
│   ├── tdata_import.py      # фоновый импорт TData
│   ├── sync.py              # планировщик синхронизации
│   ├── spambot.py           # разбор @SpamBot
│   ├── codes.py             # код из чата 777000
│   ├── send.py              # отправка текста/файла
│   ├── sessions.py          # активные сессии Telegram
│   ├── targets.py           # разбор получателя
│   ├── files.py             # тип файла по расширению
│   ├── network.py           # direct/tun0/socks5/mtproxy
│   ├── network_service.py   # сохранение сетевого режима
│   ├── netdiag.py           # интерфейсы/tun0/маршрут
│   ├── preflight.py         # проверка сети и MTProto
│   ├── account_proxies.py   # прокси на аккаунт + failover
│   ├── proxy_health.py      # фоновая проверка прокси
│   ├── alerts.py            # Telegram-бот и внешние каналы
│   ├── backup.py            # автобэкапы БД
│   ├── integrity.py         # детектор подмены файла БД
│   ├── portability.py       # экспорт/импорт .holder
│   ├── audit.py             # фильтры/экспорт журнала
│   ├── runtime_settings.py  # настройки без перезапуска
│   ├── import_errors.py     # коды ошибок импорта
│   └── bootstrap.py         # сборка ядра
├── web/                     # HTTP-слой
│   ├── app.py               # FastAPI, middleware, безопасность
│   ├── access.py            # внешний доступ и таймер
│   ├── deps.py              # AppDeps, CSRF, рендер, прокси-IP
│   ├── policy.py            # права гостей
│   ├── security.py          # токен, cookie, CSRF, лимитер
│   ├── uploads.py           # приём файлов
│   ├── routes/              # маршруты по областям
│   ├── templates/           # Jinja2
│   └── static/              # JS/CSS/шрифты
├── database/
│   ├── holder.db*           # рабочая база (WAL)
│   └── migrations/*.sql     # 001..012
├── tools/
│   ├── build_monolith.py
│   ├── build_nuitka.py
│   ├── check_password.py
│   └── fake_socks5.py
├── tests/                   # 39 файлов, ~539 тестов
├── logs/                    # holder.log + суточные ротации
├── backups/                 # автобэкапы и ручные копии
├── exports/ imports/ sessions/ tmp/ boot/
├── pyproject.toml
├── requirements.txt
├── BUILD.md
├── CHANGES.md
├── NETWORK_ACCESS.md
├── TUNNELS.md
└── ARCHITECTURE.md          # этот файл
```

---

## 4. Как всё запускается

```
python main.py
  │
  ├─ _app_base()            # HOLDER_BASE_DIR | рядом с бинарником | рядом с кодом
  ├─ load_env(.env)          # простой парсер KEY=VALUE с кавычками и inline-комментами
  ├─ settings_from_env()     # валидация → Settings (ConfigError → exit 2)
  ├─ ensure_layout()         # создаёт database/sessions/exports/imports/logs/tmp/backups
  ├─ build_core(settings)    # Database, миграции, Vault, backup, сервисы
  └─ create_app(...)         # FastAPI + AppDeps + роутеры
       └─ uvicorn.run(host, port)
```

Особенности:

- `HOLDER_TOKEN` по умолчанию генерируется заново при каждом запуске
  (`HOLDER_TOKEN_MODE=launch`). Постоянный токен — только `fixed`.
- `ACCESS_MODE=external` без `AUTH_ENABLED` не запускается.
- После остановки всегда вызывается `shutdown(core)`: закрываются порты,
  воркер, бот, записывается хеш БД.

### Диаграмма потоков

```
Браузер ──HTTP──► FastAPI middleware (_guard/_checked)
                        │
                        ├─ Host / Origin / CSRF / размер тела / сессия / права
                        ▼
                   routes/*  ──►  core/*  ──►  SQLite
                        │           │
                        │           ├─ Worker ─► handlers (sync/send/spam/...)
                        │           │              └─ AccountJob ─► TelethonPort
                        │           │                                  └─ Telethon
                        │           └─ events.log_event ─► logs
                        ▼
                   Jinja2 HTML / JSON / SSE / файлы
```

---

## 5. Конфигурация (`.env` и окружение)

`core/config.py` читает переменные, применяет алиасы и возвращает
`frozen dataclass Settings`. Каждое значение валидируется, ошибки собираются
в `ConfigError`.

Алиасы ТЗ: `HOST→HOLDER_HOST`, `PORT→HOLDER_PORT`,
`TELEGRAM_API_ID/HASH→TG_API_ID/HASH`, `AUTH_SECRET→HOLDER_TOKEN`.

| Переменная | По умолчанию | Назначение |
|---|---|---|
| `HOLDER_ROOT` | каталог проекта | корень данных: database/sessions/exports/imports/logs/tmp/backups |
| `HOLDER_DB` | `<root>/database/holder.db` | файл SQLite |
| `HOLDER_LOG_DIR` | `<root>/logs` | каталог файловых логов |
| `HOLDER_LOG_KEEP_DAYS` | 7 | сколько суток хранить файловые логи |
| `HOLDER_PASSWORD` | — | пароль хранилища (обязателен) |
| `TG_API_ID`, `TG_API_HASH` | — | ключи my.telegram.org |
| `HOLDER_HOST` | 127.0.0.1 | адрес прослушивания |
| `HOLDER_PORT` | 8081 | порт |
| `ACCESS_MODE` | local | `local` / `external` |
| `AUTH_ENABLED` | true | вход по токену |
| `TRUSTED_PROXIES` | пусто (loopback при туннеле) | кому верить в `X-Forwarded-*` |
| `HOLDER_TOKEN_MODE` | launch | `launch` / `fixed` |
| `HOLDER_TOKEN` | — | постоянный токен при `fixed` |
| `HOLDER_COOKIE_SECURE` | auto | `auto`/`1`/`0` |
| `HOLDER_TUNNELS` | — | пресеты cloudflare/localtonet/tailscale/all |
| `HOLDER_ALLOWED_HOSTS` | — | домены/CIDR для внешнего доступа |
| `HOLDER_SYNC_MINUTES` | 30 | период синхронизации (0 — выкл.) |
| `HOLDER_SYNC_JITTER` | 5 | разброс периода |
| `HOLDER_UPLOAD_MB` | 20 | лимит файла отправки |
| `HOLDER_BACKUP_KEEP` | 7 | сколько бэкапов БД хранить |
| `HOLDER_BACKUP_HOURS` | 12 | как часто делать бэкап |
| `HOLDER_NET_MODE` | direct | `direct`/`tun0`/`socks5`/`mtproxy` |
| `HOLDER_SOCKS5` | 127.0.0.1:1080 | SOCKS5-прокси панели |
| `HOLDER_MT_PROXY_URL` | — | `tg://proxy?...` |
| `HOLDER_IMPORT_MAX_MB` | 10 | лимит `.session` |
| `HOLDER_IMPORT_TIMEOUT` | 30 | таймаут импорта |
| `HOLDER_IMPORT_CONNECT_TIMEOUT` | 15 | таймаут подключения |
| `HOLDER_AVATAR_TIMEOUT` | 10 | таймаут аватара |
| `HOLDER_TDATA_MAX_MB` | 200 | лимит архива TData |
| `HOLDER_TDATA_TIMEOUT` | 180 | таймаут TData |
| `HOLDER_PROXY_CHECK_MINUTES` | 0 | фоновая проверка прокси (0 — выкл.) |
| `HOLDER_SCRYPT_N/R/P` | 32768/8/1 | параметры KDF (фиксируются в БД) |

Секреты (токены, пароли, сессии, секреты прокси) не пишутся в журнал:
`core/events.redact` вырезает поля по имени и маскирует длинный hex.

---

## 6. Ядро `core/` — по модулям

### 6.1 Основа: config, errors, db, crypto, logging, events

**`core/config.py`**
- `Settings` — неизменяемый снимок конфигурации; свойства-хелперы:
  `import_max_bytes`, `tdata_max_bytes`, `public_mode`, каталоги,
  `is_trusted_proxy`, `host_allowed`, `host_listed`, `api_configured`,
  `sync_enabled`, `sync_interval_seconds`, `sync_jitter_seconds`,
  `base_url`, `upload_bytes`.
- `load_env` — парсит `.env`, поддерживает кавычки и ` #`-комментарии.
- `_with_aliases`, `_read`, `_parse_int`, `_parse_hosts`, `_parse_flag`,
  `_parse_host`, `_build_network`, `_parse_api`, `_parse_sync`,
  `_parse_bool`, `_parse_proxies` — нормализация и проверка.
- `settings_from_env` — единственный вход; `ensure_layout` создаёт каталоги.

**`core/errors.py`** — иерархия доменных ошибок без зависимости от Telethon:
`HolderError` → `VaultError`, `ConflictError` (`FolderError`),
`AuthError` (`SessionInvalidError`, `AccountBanned`), `FloodWait`,
`TransportError`, `UnknownOutcome`, `SendError`, `PeerFlood`,
`ArchiveError`, `ApiCredentialsError`, `SessionFormatError`,
`ImportSessionError(code)`, `TDataConversionError(code)`.
Транспорт переводит исключения Telethon в эти типы.

**`core/db.py`**
- `Database` — ленивое соединение, `PRAGMA foreign_keys=ON`,
  `journal_mode=WAL`, `synchronous=NORMAL`, `busy_timeout=5000`.
- `transaction()` — `BEGIN IMMEDIATE`, вложенность через `SAVEPOINT`;
  внешние писатели ждут, а не вклиниваются.
- `migrate()` — читает `database/migrations/*.sql`, режет по
  `sqlite3.complete_statement`, пишет имена в `schema_migrations`.
- `_execute_statement` прощает `PRAGMA` внутри транзакции.
- `get_setting`/`set_setting` — key-value таблица `settings`.
- `bootstrap_vault`/`_create_vault`/`_unlock_vault` — scrypt-соль и
  verifier: первый запуск создаёт, последующие проверяют пароль.

**`core/crypto.py`**
- `derive_key` — scrypt (n=2¹⁵, r=8) → 32-байтный ключ.
- `Vault.encrypt/decrypt` — формат `version(1) + nonce(12) + AES-GCM`.
- AAD привязывает шифротекст к месту: `session_aad(account_id)`,
  `proxy_aad(proxy_id)`.
- `verifier()` — зашифрованная константа для проверки пароля.

**`core/logging.py`**
- `configure_logging(log_dir, keep_days)` — JSON в `holder.log` через
  `TimedRotatingFileHandler(when="midnight", backupCount=keep_days)`,
  читаемая строка в консоль.
- `prune_old_logs` — при старте удаляет `holder.log*`/`panel.log*` старше
  `keep_days`, освобождая место.
- `httpx`/`httpcore` приглушены, чтобы токены URL не попадали в лог.

**`core/events.py`**
- `redact` — рекурсивно заменяет чувствительные ключи и длинный hex на `***`.
- `log_event(conn, level, event, account_id=..., **meta)` — запись в `logs`.
- `tail(conn, limit)` — последние записи.

### 6.2 Аккаунты, папки, статусы

**`core/accounts.py`** — репозиторий таблицы `accounts`.
- `normalize_phone`, `create_account`, `get_account`, `list_accounts`, `stats`.
- `set_auth_state`, `mark_ready`, `load_session`, `update_profile`,
  `mark_synced`, `require_ready`.
- `note_flood_pause` — ставит `sync_retry_at` после FLOOD_WAIT.
- `save_spam_status`, `set_customization` (лимиты 64/16/32/512, цвет
  `#RRGGBB`), `set_avatar`.
- `expected_confirmations`/`verify_deletion`/`soft_delete` — удаление с
  подтверждением (номер + имя/id).
- `filter_accounts` — поиск по номеру/@username/имени/метке.
- `display_phone`, `display_name`, `safe_color`, `health` — представление.

**`core/folders.py`** — дерево папок с инвариантами.
- `tree`, `path_of`, `get_folder`, `create_folder`, `rename_folder`,
  `set_emoji`, `move_folder`, `update_folder`, `delete_folder`.
- `_depth`/`_height`, `_is_descendant`, `_check_move` — защита от циклов и
  ограничение глубины; уникальность имени у родителя держит индекс БД.
- `_count_subtree` — счётчики с подпапками.

**`core/assignments.py`** — связь аккаунт ↔ папка (одна папка на аккаунт,
индекс `ux_account_folders_one`).
- `assign`, `unassign`, `folder_ids`, `folders_of`, `folders_by_account`,
  `accounts_in_folder` (с поддеревом), `counts_with_subfolders`,
  `assign_many`, `accounts_without_folder`.

**`core/status.py`**
- `AccountState` — `status`, `quarantine`, `reason`, `last_check_at`,
  `reg_error`; `group` (0 бан/карантин, 1 риск, 2 остальные), `label`.
- `compute_state` — учитывает `auth_state`, текст бана, ограничение
  @SpamBot, папку «Карантин», свежесть синхронизации, ошибку даты.
- `states_for`, `sort_accounts` — массовый расчёт и порядок вывода.

**`core/regdate.py`** — дата регистрации по первому сообщению чата 777000.
- `parse_manual` (форматы ввода), `age_parts`/`age_text`/`total_days`/
  `days_text`/`display`/`form_value`/`view`.
- `needs_detection`, `save_detected`, `save_error`, `set_manual`.
- `detect(db, port, account_id)` — читает `first_service_message`, пишет
  `~`-дату; заполненное поле не трогает.

**`core/quarantine.py`**
- `ensure_folder` — создаёт папку «Карантин».
- `quarantine_account` — переносит аккаунт, ставит паузу и пишет событие.

**`core/avatars.py`**
- `AvatarStore` — путь `avatars/<id>.jpg`, `fetch`, `remove`.
- `_normalize_avatar` — Pillow (если есть): ресайз/сжатие; без Pillow —
  сохраняет как есть.
- `update_avatar`, `AvatarHandler`, `AvatarService.refresh`.

### 6.3 Очередь задач

**`core/jobs.py`**
- Статусы: `queued/running/succeeded/failed/cancelled/unknown`.
- Типы: `sync`, `send_text`, `send_media`, `spambot_check`, `codes_fetch`,
  `avatar_update`.
- `enqueue` — JSON-payload, `idempotency_key`, `auto_retry`; уникальный
  индекс не даёт двум активным задачам занять один аккаунт.
- `claim`, `finish`, `cancel` — переходы статусов.
- `recover_interrupted` — `running → unknown` при рестарте.
- `requeue_recoverable` — возвращает только не-отправки с `auto_retry=1`.
- `active_for_account`, `list_jobs`, `get_job`, `recent`, `last_for_account`.

**`core/worker.py`**
- `Job`, `DrainResult` (ok/failed/unknown, сложение, `from_status`).
- `Worker.drain(limit, kinds, should_stop)` — забирает по одной задаче,
  текущую всегда доделывает.
- `Worker.run_job(job_id)` — «сделать сейчас» без захвата чужой задачи.
- `_execute` — `FloodWait`/`HolderError` → `failed`,
  `UnknownOutcome` → `unknown`, прочее → `failed` с типом ошибки.
- `_finish` пишет событие только для неуспеха.

**`core/account_job.py`**
- `AccountJob._with_port(account_id, action)` — проверка `READY`, загрузка
  сессии, создание порта через `SessionFactory`, закрытие в `finally`.
- `SessionFactory = Callable[[str, int], TelegramPort]` — точка подмены
  транспорта в тестах.

### 6.4 Авторизация и Telegram

**`core/auth_fsm.py`** — FSM `NEW → AWAIT_CODE → [AWAIT_PASSWORD] → READY`,
ветка `ERROR/CANCELLED`.
- `Step`, `Profile`, `ServiceMessage`.
- `TelegramPort` — Protocol, которого требует FSM (ядро не импортирует
  Telethon).
- `AuthService.start` — создать/найти аккаунт, подключиться, запросить код.
- `submit_code` — код → 2FA или финализация; не более 5 попыток.
- `submit_password`, `cancel`, `discard`, `close_all`.
- Инварианты: `asyncio.Lock` на аккаунт, проверка состояния в БД,
  отсутствие автоповторов, сессия пишется только в `READY` и только
  зашифрованной.
- `_Pending` (порт, телефон, `phone_code_hash`, попытки) живёт в памяти и
  теряется при рестарте — это осознанно.

**`core/telethon_port.py`** — единственное место, где ядро касается Telethon.
- `_translate` — `FloodWaitError→FloodWait`, `PeerFloodError→PeerFlood`,
  бан, неверный код/пароль, `ApiIdInvalid`, и т.д.
- `_translated` — обёртка awaitable с переводом исключений.
- `TelethonPort` — `connect`, `check_api`, `send_code`, `sign_in_code`,
  `sign_in_password`, `get_me`, `list_authorizations`,
  `reset_authorization`, `send_message`, `service_messages`,
  `first_service_message`, `spambot_message`, `download_profile_photo`,
  `export_session`, `dc_id`, `close`.
- `check_api` — лёгкий запрос `help.getNearestDc` после `connect`; подтверждает,
  что через прокси отвечает именно API Telegram, а не просто открыт TCP-порт.
- `core/crypto_backend.py` — определяет активный AES-IGE backend Telethon
  (`cryptg` → `libssl` → `pyaes`) для диагностики; `cryptg` подключается
  опционально из `requirements-optional.txt`, без него всё работает.
- `normalize_string_session` — чистит пробелы/переводы строк.
- `string_session_from_sqlite` / `sqlite_session_from_string` — конвертация
  `.session` ↔ StringSession, права `0600`.

**`core/telethon_import.py`** — импорт готовых сессий.
- `TelethonImportService.import_string` / `import_file` / `import_tdata`.
- `_run` + `_import`: парсинг строки/файла, `get_me()`, дедупликация по
  `telegram_id`/номеру, аватар, дата регистрации, шифрование сессии.
- `_credentials` — ключи из запроса или `.env` (пара из одного места).
- `_note_flood`, `_to_import_error`, `_log` (без секретов).
- `ImportResult` — `account_id`, `source`, `adopted`, `warnings`.

**`core/tdata_read.py`** — чтение TData без сторонних библиотек.
- `_Reader` — uint32/int32/uint64/qbytearray.
- `_extract`/`_extract_zip`/`_extract_tar` — безопасная распаковка
  (лимиты, защита от zip-slip и симлинков).
- `_read_tdf_file` — проверка контейнера TDF$ и MD5, версия заголовка.
- `_create_local_key`/`_decrypt_passcode_key`/`_decrypt_local`/`_oldmtp_keys`/`_ige_decrypt` —
  локальный пароль Telegram Desktop и IGE. Учитывается версия TData: для
  заголовков `< 2001014` (до Desktop 2.1.14) используется legacy KDF
  PBKDF2-HMAC-SHA1 (136 байт, 4000 итераций с паролем или 4 без него),
  для современных — SHA512 + PBKDF2-HMAC-SHA512 (100000/1 итерация, 256 байт).
- `_read_keys_file` — `key_datas` (современная раскладка; префиксы `s`/`1`/`0`)
  и старые `key_data`; `_read_auth_file`/`_find_mtp_authorization`/
  `_parse_authorization`/`_read_auth_keys` — поиск блока `dbiMtpAuthorization` (75)
  в т.ч. со смещением, широкие user id (`0xFFFF...` → u64 + i32 DC).
- `read_tdata_sessions` — все аккаунты (до 3), активный первым;
  `read_tdata_session` — совместимость.
- MD5/SHA1 помечены `usedforsecurity=False`: это формат TData, не криптозащита.

**`core/tdata_import.py`** — фоновая задача «архив → сессия → аккаунт».
- `TdataImportService.start`, `busy`, `status`, `wait`, `shutdown`.
- Статусы и результаты переживают рестарт (`tdata_jobs` в БД).
- `_run` вызывает конвертер и `TelethonImportService.import_tdata`,
  собирает `accounts`/`errors`/`total`.
- Пароль, `api_hash`, сессия не логируются.

### 6.5 Синхронизация и действия с аккаунтом

**`core/sync.py`**
- `SyncJobHandler` — `get_me` → `mark_synced` → аватар → дата регистрации;
  косметические сбои не роняют задачу.
- `SyncService` — планировщик:
  - интервал/джиттер, живые настройки, тихие часы;
  - `pause`/`resume(reset)`: замораживает таймер с остатком, прерывает
    проход между аккаунтами;
  - `run_cycle(trigger)`, `run_account`, `run_spam_check`, `run`;
  - `_due_accounts` — `READY`, без активной задачи, без `sync_retry_at`;
  - `_open_run`/`_close_run` — таблица `sync_runs`, уникальный индекс не
    даёт двум проходам идти одновременно;
  - первый проход после старта — по настройке `sync_on_start`.
- Важно: фоновая синхронизация **не** трогает @SpamBot.

**`core/spambot.py`**
- `parse_spambot_reply` — состояния free/limited, сроки.
- `SpamBotHandler` — запрос `/start`, разбор, `save_spam_status`; при
  ограничении возможен карантин.

**`core/codes.py`**
- `parse_code` — ищет код в новых сообщениях 777000, отсекает просто
  шестизначные числа.
- `CodeHandler` — `service_messages`, результат в задачу; код не логируется.
- `CodeService.fetch` — поставить и выполнить задачу.

**`core/send.py`**
- `SendHandler` — `_deliver`: текст/файл, `parse_mode`; после отправки
  удаляет временный файл; `UnknownOutcome` не скрывает.
- `SendService.send` — валидация (текст или файл, длина, получатель,
  занятость аккаунта), постановка `send_text`/`send_media`.
- `remove_upload` — удаляет только свой каталог `uploads/holder-*`.
- `SendOutcome` — `ok`, `unknown`.

**`core/sessions.py`** — `SessionsService.list` и `revoke`: текущую сессию
панели завершать нельзя.

**`core/targets.py`** — `parse_target`: `@username`, числовой ID, телефон,
ссылка `t.me`; `Target.entity()`.
**`core/files.py`** — `describe_file` по расширению (что реально ушло).

### 6.6 Сеть, прокси, диагностика

**`core/network.py`**
- `ProxyConfig` + `label()`.
- `parse_proxy_url` (`tg://proxy`/`t.me/proxy`), `parse_socks5`.
- `connection_kwargs` — `ConnectionTcpFull` / MTProxy
  `ConnectionTcpMTProxyRandomizedIntermediate`.
- FakeTLS (`ee...`) намеренно отклоняется: Telethon его не поддерживает.

**`core/network_service.py`**
- `config_for(mode, link, current)` — разбор формы с сохранением текущего
  прокси при пустой ссылке.
- `NetworkService` — `config`, `last_check`, `update`, `connection_kwargs`,
  `check` (preflight + запись результата).

**`core/netdiag.py`**
- `Iface`, `NetSnapshot.vpn_name()`.
- `ipv4_of`, `is_up`, `default_iface`, `route_ip`, `snapshot`,
  `describe_route` — через `ioctl`/`/proc`, без root и netlink.
- `vpn_name` принимает VPN под любым именем, а не только `tun0`.

**`core/preflight.py`**
- `Check`, `PreflightResult`.
- `tun0_present`, `_tcp`, `_lookup`, `_resolve`, `_handshake` (настоящий
  MTProto DH), `preflight`, `recommend`.
- Проверяет DNS, интерфейс, TCP и транспорт, а не доступность
  `api.telegram.org`.

**`core/account_proxies.py`**
- `ProxySpec`, `ProxyCandidate`, `AccountNetwork`.
- `parse_spec`/`_protocol`/`_split`/`_port`/`_mtproxy_secret` — приём
  SOCKS5/SOCKS4/HTTP/MTProxy и ссылок.
- `add_proxy`, `delete_proxy`, `set_primary`, `set_mode`, `list_rows`,
  `public_list`, `account_network`.
- Пароль и MTProxy-секрет шифруются ключом хранилища (`secret_enc`,
  AAD по `proxy_id`).
- `mark_ok`, `mark_error`, `check_proxy`, `check_account_proxies`.
  `check_proxy` после `connect` вызывает `check_api` (`help.getNearestDc`):
  прокси, который принимает TCP, но режет/подменяет MTProto, помечается ошибкой.
- `FailoverTelethonPort` — перебирает прокси при подключении; при сбое
  идёт следующий; отправленные действия не повторяются. Реализует
  `TelegramPort` через `__getattr__`.

**`core/proxy_health.py`** — `ProxyHealthService.run/check_all` по
`HOLDER_PROXY_CHECK_MINUTES`.

### 6.7 Уведомления, перенос, служебное

**`core/alerts.py`** — Telegram-бот + внешние каналы.
- `AlertsService.apply/apply_channels` — токен бота и каналы шифруются.
- `start_binding`/`unbind` — одноразовый код `/start <code>`, привязка к
  одному профилю.
- `run`/`_connected`/`_dispatch_loop` — бот в сети панели, отдельный
  цикл опроса журнала.
- `_send_external` → `_post_webhook`/`_post_ntfy`/`_post_gotify`.
- `_collect`/`_format` — только значимые события; телефоны маскируются,
  секреты не пересылаются.
- `_maybe_digest` — дайджест раз в день.
- Команды `/status`, `/stop`; кнопки «проверка», «отвязать».

**`core/backup.py`**
- `list_backups` — новые первыми.
- `maybe_backup` — SQLite backup API, троттлинг `every_hours`, атомарная
  замена `.tmp`, хранение `keep`, ошибка не роняет запуск.

**`core/integrity.py`**
- `hash_file`, `sidecar(db)` (`holder.db.integrity`), `_read`/`_write`.
- `verify_integrity`, `mark_running`, `record_integrity`, `acknowledge`,
  `banner_visible` — детектор подмены, а не блокировка; маркер
  `db_integrity_dirty` не даёт ложных плашек после убийства процесса.

**`core/portability.py`** — архивы `.holder`.
- Формат: `HLDR + version + nonce + AES-GCM(ZIP)`; внутри `holder.db`,
  `avatars/`, `manifest.json` (`meta.json` — старый).
- `export_panel` — согласованный снимок через backup API.
- `inspect_archive` — конфликты без изменений.
- `import_panel` — слияние во временной БД, проверки, `holder.db.bak`,
  атомарная замена; политики `skip`/`overwrite`/`copies`.
- `_merge`/`_merge_folders`/`_merge_proxies` — перенос аккаунтов, папок,
  аватаров, прокси (перешифровка под новые id).

**`core/audit.py`** — `search`, `export_rows`, `clean_filters` для журнала.

**`core/runtime_settings.py`** — настройки в таблице `settings`:
`sync_schedule`, `quiet_active`, `StoragePolicy`/`storage_policy`,
`prune_logs` (журнал БД, по умолчанию 7 дней), `session_ttl_seconds`,
`sessions_cut`/`cut_sessions`, `panel_token`/`store_panel_token`.

**`core/import_errors.py`** — `text_for(code)`, `status_for(code)`.

**`core/bootstrap.py`** — сборка ядра:
- `_require_api`, `_panel_port`, `_session_factory` (панель/аккаунт с
  failover), `_import_factory`, `_auth_factory`.
- `_open_database` — миграции + integrity + backup + prune.
- `build_core` — база, vault, восстановление задач, все сервисы, `Core`.
- `shutdown` — корректная остановка.

---

## 7. Веб-слой `web/`

### 7.1 `web/app.py` — каркас и защита

`create_app(settings, db, vault, auth, ...)` собирает `FastAPI` (docs/openapi
отключены), монтирует `/static`, подключает роутеры и middleware.

Middleware `_guard` → `_checked`:

1. `Maintenance.blocking` → 503, иначе считает активный запрос.
2. `AccessGate.check_expiry()` и `is_open`.
3. `is_external` + доступ закрыт → `_forbidden` (HTML/JSON/SSE).
4. Проверка Host (`host_allowed`/`host_listed`).
5. Для небезопасных методов — `_origin_ok` (Origin/Referer).
6. `_body_too_large` с лимитом по маршруту (`/send`, импорт, TData,
   `/settings/import`).
7. Публичные пути (`/login`, `/healthz`, `/static/`) — без сессии.
8. `_authorized` — HMAC-cookie + TTL + `sessions_cut`.
9. Права гостя: `policy.cap_for(path, method)`, `ADMIN` только с устройства.
10. `_harden` — security-заголовки, HSTS по HTTPS, `no-store`.

`_lifespan` запускает фоновые задачи: sync, preflight, таймер доступа, бота,
health прокси; при остановке аккуратно отменяет и закрывает.

### 7.2 `web/access.py`

`AccessGate` — состояние внешнего доступа в памяти: `is_open`,
`set_open`, `set_expiry`, `check_expiry`, `remaining`, подписки
`subscribe`/`unsubscribe`, `touch_policy`, счётчик `external_clients`.
Начальное состояние — `ACCESS_MODE`; менять может только админ устройства.

### 7.3 `web/security.py`

- `issue_session`/`verify_session` — `ts.hmac(token, "session:ts")`,
  constant-time, TTL, `not_before`.
- `new_csrf`/`csrf_ok`/`token_ok`.
- `mask_token`.
- `LoginLimiter` — окно 300 с, 10 неудач, сброс после входа.

### 7.4 `web/policy.py`

- `load`/`save` — права гостей в `settings`.
- `readonly`, `describe`.
- `cap_for(path, method)` — какое право нужно для маршрута.
- `ADMIN` — раздел только для устройства.

### 7.5 `web/deps.py`

- `AppDeps` — единый контейнер сервисов для маршрутов.
- `Renderer` — Jinja2-контекст (CSRF, права, дерево папок, плашка integrity).
- `Maintenance` — короткая блокировка запросов на время подмены БД.
- `get_deps`, `host_of`, `peer_of`, `forwarded_ip`, `trusted_peer`,
  `is_external`, `is_admin`, `client_ip`, `active_panel_token`,
  `is_https`, `CookieFlags`/`cookie_flags`.
- `read_form`/`read_form_lists` — форма + CSRF.
- `describe_error`, `account_or_404`, `folders_context`, `import_limit`.

### 7.6 Маршруты `web/routes/`

| Файл | Что делает |
|---|---|
| `session.py` | `/login`, `/logout`, выдача cookie |
| `pages.py` | дашборд, журнал, экспорт логов, `/api/status`, `/healthz`, sync pause/resume/now |
| `accounts.py` | список/карточки, добавление, страница аккаунта, аватар, сессии, прокси, кастомизация, дата регистрации, код/пароль, sync, spam, папки, удаление |
| `api.py` | `GET/PATCH /api/accounts/{id}` (JSON, CSRF, 422) |
| `events.py` | SSE `/events`: статусы, heartbeat, `access.forbidden`, `policy.changed`, `presence.changed` |
| `folders.py` | CRUD папок, эмодзи, перенос, удаление |
| `imports.py` | JSON-импорт Telethon: строка и файл `.session` |
| `tdata.py` | запуск фонового импорта TData и статус |
| `messages.py` | страница отправки текста/файла |
| `settings.py` | сеть, доступ, токен, синхронизация, гости, хранилище, алерты, экспорт/импорт `.holder` |

### 7.7 Шаблоны и фронтенд

- `web/templates/`: `base.html`, `login.html`, `dashboard.html`,
  `accounts.html`, `account.html`, `add.html`, `folders.html`,
  `send.html`, `settings.html`, `logs.html`, `_folder_tree.html`.
- `web/static/`: `app.js` (SPA-переходы, шторки, темы, SSE),
  `login.js`, `mcu.js` (Material You, Apache-2.0), `style.css`, шрифты.
- Тёмная/светлая/AMOLED/пастельные темы, тема из цвета, без перезагрузки.
- Адаптивность: телефон/планшет/ПК, safe-area, `dvh`.

---

## 8. База данных

SQLite, один файл, WAL. Миграции `database/migrations/001..012`.

| Таблица | Назначение |
|---|---|
| `accounts` | аккаунты: телефон, профиль, `auth_state`, `session_enc`, ошибки, кастомизация, `proxy_mode`/`proxy_id`, `reg_date`, `spam_state` |
| `folders` | дерево папок (`parent_id`, `position`, `emoji`) |
| `account_folders` | связь аккаунт↔папка; уникальный индекс — одна папка |
| `account_proxies` | прокси аккаунта; `secret_enc` зашифрован |
| `settings` | key-value: соль/vault, токен панели, расписание, права, политика хранения |
| `jobs` | очередь: статусы, payload, `idempotency_key`, `auto_retry` |
| `sync_runs` | проходы синхронизации, уникальный «один running» |
| `logs` | журнал событий (уровень, событие, meta) |
| `tdata_jobs` | состояние фоновых импортов TData |

Инварианты держит сама БД:

- одна живая запись на телефон (`ux_accounts_phone_live`);
- `READY` невозможен без `session_enc`;
- одна активная задача на аккаунт (`ux_jobs_one_active`);
- один идущий `sync_runs`;
- у папки нет цикла, имя уникально у родителя;
- у аккаунта одна папка.

---

## 9. Фоновые процессы

| Процесс | Запуск | Остановка |
|---|---|---|
| `SyncService.run` | lifespan, если `sync_enabled` и API настроен | `request_stop` |
| `_preflight_once` | при старте | завершается сам |
| `_watch_gate` | при старте | отмена задачи |
| `AlertsService.run` | при старте | `alerts.stop()` |
| `ProxyHealthService.run` | если `proxy_check_minutes>0` | `request_stop` |
| `TdataImportService` | по API | `shutdown()` |
| `AuthService` | по запросам | `close_all()` |

Пауза синхронизации, доступ, незавершённая авторизация хранятся в памяти
и после перезапуска сбрасываются к значениям из `.env`/БД — это осознанное
поведение.

---

## 10. Безопасность

- Пароль хранилища → scrypt → AES-GCM; соль и verifier в `settings`,
  сам пароль нигде.
- AAD привязывает сессии к `account_id`, секреты прокси к `proxy_id`.
- Токен панели по умолчанию новый при каждом запуске; постоянный — только
  явным режимом.
- Cookie — HMAC от токена, TTL, constant-time сравнение.
- CSRF: cookie + поле/заголовок, сравнение constant-time.
- Origin/Referer только со своих страниц; Host whitelist.
- `TRUSTED_PROXIES`: `X-Forwarded-*` принимаются только от доверенных.
- Security-заголовки, HSTS по HTTPS, `noindex`, `no-store`.
- Редакция секретов в журнале; коды/пароли/сессии не логируются.
- Лимитер входа по реальному IP.
- Права гостей: серверный запрет + мгновенное SSE-уведомление.

---

## 11. Тесты

`tests/` — 39 файлов, ~539 тестов (`pytest`), покрывают:
доступ/CSRF/Host/лимиты, аккаунты и папки, FSM, импорт (строка/файл/TData),
прокси и failover, синхронизацию и паузу, отправку, коды, @SpamBot,
карантин и сессии, целостность, перенос `.holder`, алерты, статусы,
регдейт, сеть/preflight, логирование, сборку/бэкапы, веб-сценарии.

Команды:

```bash
python -m pytest tests/ -q
python -m ruff check .
python -m vulture
python -m pyright .
```

Property-тесты (`tests/test_properties.py`, Hypothesis) проверяют разбор
target'ов, конфигурацию, архивы `.holder`, TDF/TData-парсер на случайных
данных. `vulture` (конфиг в `pyproject.toml`, порог 80) ловит мёртвый код,
`mutmut` настроен на `core/` для мутационной проверки. CI-воркфлоу
`.github/workflows/quality.yml` гоняет ruff, vulture и pytest на Linux.

`pyright` анализирует продакшн-код; тесты исключены, потому что используют
duck-typed фейки.

---

## 12. Сборка и деплой

- **Монолит**: `python tools/build_monolith.py` → `holder.py` (код,
  шаблоны, стили, шрифты, миграции внутри; `.env` и данные снаружи).
- **Nuitka**: `python tools/build_nuitka.py` → `build/holder` (onefile,
  собирается на целевой платформе).
- **Termux**: `pkg install python clang patchelf ccache binutils`,
  затем зависимости и сборка.
- **Linux**: `scripts/setup-linux.sh` (venv, зависимости, `.env`),
  `scripts/run-panel.sh` (запуск + `/healthz`), `scripts/holder-sfera.service`
  (systemd-юнит, порт из `HOLDER_PORT`).
- Данные рядом с бинарником/`holder.py`: `database/`, `sessions/`,
  `exports/`, `imports/`, `logs/`, `tmp/`, `backups/`.
- Диагностика пароля: `python tools/check_password.py` (read-only).
- Локальный SOCKS5 для проверки: `python tools/fake_socks5.py`.
- Проверка транспорта: `python proxytest.py`.

---

## 13. Наблюдения и идеи для развития

Ниже — не баги, а точки роста, вытекающие из текущей реализации.

### Архитектура и надёжность

1. **Единое соединение SQLite без пула.** Сейчас `Database` держит одно
   соединение `check_same_thread=False`. Для одного процесса этого
   достаточно, но горизонтальное масштабирование и несколько воркеров
   невозможны. Варианты: пул соединений, вынос записи в отдельный поток,
   или миграция на PostgreSQL (потребует переписать диалект: `strftime`,
   `INSERT OR IGNORE`, `PRAGMA`, backup API).
2. **Состояние в памяти.** Пауза синхронизации, внешний доступ и
   незавершённая авторизация теряются при рестарте. Можно персистить
   паузу/таймер в `settings`, а `_Pending` — в отдельную таблицу с
   шифрованием, чтобы переживать перезапуск.
3. **Один процесс — один воркер.** `Worker` не имеет приоритетов,
   отложенных задач и ограничения параллелизма по аккаунтам. Можно добавить
   `priority`, `run_at`, `max_concurrent`, отдельные пулы для sync/send.
4. **Ретраи.** Сейчас `auto_retry` бинарный, экспоненциального backoff и
   лимита попыток нет. Логично добавить `next_attempt_at` и политику
   `attempts < N`.
5. **Наблюдаемость.** Нет метрик (Prometheus/OpenMetrics), трассировки и
   health-эндпоинта с деталями. `/healthz` минимален. Можно добавить
   счётчики задач, очередей, ошибок Telegram, latency preflight.

### Telegram и аккаунты

6. **@SpamBot только вручную.** Фоновый цикл его не трогает. Можно
   добавить отдельное расписание проверок и авто-карантин по порогам.
7. **Ротация прокси только при подключении.** Нет проверки «прокси жив»
   перед каждой задачей и умного выбора по latency/ошибкам. `proxy_health`
   есть, но failover не учитывает историю.
8. **Поддержка MTProxy FakeTLS (`ee`)** отсутствует из-за Telethon. Можно
   добавить отдельный транспорт/прокси-обёртку.
9. **TData**: поддерживается ограниченный набор версий; нет UI выбора,
   какие из нескольких аккаунтов импортировать.
10. **Массовые операции** (отправка, проверка, синхронизация по выборке)
    отсутствуют — только по одному аккаунту.
11. **Отложенные отправки** и шаблоны сообщений не реализованы.
12. **Мультиадминность**: сейчас админ — это «устройство панели», а бот
    привязан к одному профилю. Можно ввести роли пользователей и
    несколько получателей уведомлений.

### Web/UX

13. **Только SSE, без WebSocket** — нормально для текущих задач, но для
    двусторонних действий (прогресс импорта, live-лог) WebSocket удобнее.
14. **Нет OpenAPI/документации API** (`docs_url=None`). Для интеграций
    можно включить внутренний `/api/docs` за админ-доступом.
15. **Локализация**: интерфейс только на русском; тексты в шаблонах и
    коде. Можно вынести i18n.
16. **Фронтенд без сборки** — плюс для Termux, но JS растёт. При развитии
    стоит рассмотреть модули/бандлер или хотя бы разбиение `app.js`.
17. **Живой просмотр логов** — журнал читается из БД, файловый лог не
    стримится в UI. Можно добавить tail `holder.log` через SSE.

### Данные и эксплуатация

18. **Бэкапы только локальные.** Нет выгрузки в облако/S3/Telegram.
19. **Ротация ключа хранилища** (смена пароля) не реализована —
    потребует перешифровки сессий и секретов прокси.
20. **Экспорт `.holder`** привязан к тому же паролю/соли: перенос между
    разными паролями невозможен. Можно добавить «переупаковку» с
    промежуточным ключом.
21. **Нет миграции схемы «вперёд» с откатом.** Миграции только
    накатываются; для сложных изменений стоит добавить проверку
    совместимости и dry-run.
22. **Ограничение размера БД и WAL.** WAL не сжимается автоматически;
    `wal_checkpoint_truncate` есть, но по расписанию не вызывается.
    Можно добавить периодический checkpoint и `VACUUM`.
23. **Типизация тестов.** Продакшн-код проходит pyright, тесты — нет
    (duck-typed фейки). Можно постепенно ввести Protocol-фейки и включить
    тесты в pyright.

### Идеи фич

- Планировщик постов/рассылок с шаблонами и медиа.
- Автоответчик и обработка входящих (бот-режим для аккаунта).
- Аналитика: активность, доставка, ошибки, стоимость прокси.
- Групповые теги/метки и сохранённые фильтры.
- Импорт контактов/диалогов и экспорт истории.
- Плагины-обработчики задач (регистрация по строке).
- Резервный канал управления (CLI/Telegram-бот) при недоступности веб.
- Уведомления о деградации (рост FLOOD_WAIT, падение прокси, слетевшие
  сессии) с порогами.
- Мастер первичной настройки (API-ключи, пароль, сеть, токен).

---

## 14. Быстрый справочник «куда смотреть»

| Задача | Файлы |
|---|---|
| Добавить новый тип задачи | `core/jobs.py` (`KINDS`), `core/bootstrap.py` (handlers), обработчик |
| Новая страница/маршрут | `web/routes/*`, `web/templates/*`, `web/app.py` (router include) |
| Новый сетевой режим | `core/network.py`, `core/config.py`, `core/preflight.py` |
| Новая миграция | `database/migrations/0NN_name.sql` |
| Новая настройка без перезапуска | `core/runtime_settings.py`, `web/routes/settings.py`, шаблон |
| Новый канал уведомлений | `core/alerts.py` |
| Изменить политику логов | `core/logging.py`, `core/runtime_settings.py` |
| Изменить защиту доступа | `web/app.py`, `web/access.py`, `web/security.py`, `web/policy.py` |
| Логика Telegram | `core/telethon_port.py` (единственная точка Telethon) |
| Тесты новой функции | `tests/test_*.py`, фикстуры `tests/conftest.py` |

---

_Документ описывает состояние кода на момент создания. При изменении
архитектуры обновляйте соответствующие разделы._

---

## 15. Обновление v1.0-beta: наблюдаемость, лимиты, TData-превью

Этот раздел дополняет предыдущие; всё описанное ниже уже есть в коде.

### 15.1. Новые модули

| Модуль | Назначение |
|---|---|
| `core/version.py` | `APP_VERSION`, `TDATA_PARSER_VERSION`, `REPORT_FORMAT_VERSION`, `PREVIEW_FORMAT_VERSION` |
| `core/problems.py` | вычисляемый реестр активных проблем, дедупликация, mute, кэш 20 с |
| `core/metrics.py` | суточный роллап `metrics_daily`, ряды, OpenMetrics, чистка |
| `core/maintenance.py` | `DatabaseMaintenance`: WAL checkpoint, VACUUM, чистки, часовой роллап метрик |
| `core/tdata_preview.py` | анализ TData без сети, зашифрованное превью, выбор аккаунтов |
| `web/routes/diagnostics.py` | `/diagnostics`, API проблем/метрик/отчёта, `/metrics`, запуск обслуживания |

### 15.2. Проблемы и диагностика

- `ProblemsService.summary()` отдаёт `total/critical/warning/severity/label`.
  Правила: `account.unauthorized`, `account.banned`, `import.all_failed`,
  `import.partial`, `db.integrity`, `db.size`, `jobs.unknown`, `sync.stale`,
  `proxy.dead`, `flood.recent`.
- Одна проблема = правило + сущность (`uid = key:subject_id`) — сто событий
  дают одну запись. Mute хранится в `problem_mutes`, не влияет на список на
  странице, но убирает из счётчика.
- Плитка дашборда кликабельна при любом значении. SSE `/events` шлёт
  `problems.changed` при изменении сводки.
- `/diagnostics` доступна только админу устройства (`policy.cap_for`).
  Вкладки: Обзор, Проблемы, Импорты, Ошибки, Метрики, Обслуживание.
- Отчёт JSON/CSV проходит `events.redact` и дополнительный фильтр
  (`password=…`, длинные base64/hex). В шапке — версии и время.

### 15.3. Метрики

- `metrics.rollup()` пересчитывает сутки из `tdata_jobs`, `sync_runs`, `logs`,
  `jobs`, размеров БД; ключи: `imports_total`, `import_errors_total`,
  `tdata_sessions_*`, `tdata_parser_versions`, `preview_*`, `flood_wait_total`,
  `sync_cycle`, `jobs_queue`, `db_size_bytes`, `wal_size_bytes`.
- Роллап идёт раз в час в `DatabaseMaintenance.run()` и после импорта TData.
- `GET /metrics` — OpenMetrics, выключен настройкой `metrics_endpoint_enabled`.

### 15.4. Динамические лимиты

- `runtime_settings.LIMIT_SPECS` — единый реестр. Приоритет значений:
  настройка панели (`settings` → ключ лимита) → `.env` (через `Settings`) →
  дефолт. `effective_limits()` отдаёт числа, `limit_sources()` — источник.
- `web.app._body_limit` читает лимиты на каждый запрос, поэтому смена размера
  архива/файла применяется без перезапуска.
- `TdataLimits` (`core/tdata_read.py`) передаётся в `read_tdata_sessions`;
  константы распаковки больше не хардкод, ограничение «3 аккаунта» снято.
- UI: раздел «Лимиты» в настройках, валидация на сервере (422), кнопка сброса.

### 15.5. TData: две фазы

```
POST /api/import/tdata/analyze   multipart (file, passcode, dry_run)
  → preview_id + accounts[] (index/user_id/dc_id/slot/active/duplicate)
POST /api/import/tdata/commit    {preview_id, indexes[], api_id?, api_hash?}
  → job_id
GET  /api/import/tdata/preview/{id}
DELETE /api/import/tdata/preview/{id}
```

- `PreviewService.analyze` не делает сетевых вызовов; сессии шифруются
  (`Vault`, AAD `preview:<id>`) в `tdata_previews`, TTL из лимита.
- `--dry-run` возвращает структуру/пароль/количество и ничего не сохраняет.
- `commit` помечает превью использованным и запускает
  `TdataImportService.start_sessions`; между аккаунтами пауза
  `tdata_pause_between`.
- `TdataSession` дополнен `user_id`, `dc_id`, `active`, `slot`.
- Парсер-версия пишется в `tdata_jobs.parser_version` и в мета логов.

### 15.6. Авто-обслуживание

- `DatabaseMaintenance.run()` раз в час пересчитывает метрики и раз в
  `maintenance_interval_hours` запускает обслуживание.
- WAL checkpoint при превышении порога, VACUUM при доле свободных страниц
  выше порога (не чаще раза в сутки), **всегда** с бэкапом перед VACUUM.
- Чистит журнал, метрики, `tdata_jobs`, истёкшие превью. Работает только в
  тихие часы и при отсутствии активных задач; ошибка → `maintenance.failed`.
- Кнопка «Обслужить сейчас» — `POST /api/maintenance/run`.

### 15.7. Уведомления об ошибках

- Все ошибки пишутся через `log_event` с полями `section`, `subject_type`,
  `subject_id`, `subject_label`, `error_code`, `ok`.
- `AlertsService._error_alert` формирует фиксированный шаблон:
  `🔴 Ошибка`, «Что упало», «Раздел», «К чему привязано», локальное «Время».
- События `alerts_*` и `tdata_preview_expired` исключены: ошибка доставки не
  порождает новый алерт (нет рекурсии). Переключатели — в настройках.

### 15.8. База и API

Новые таблицы (миграция `013_diagnostics.sql`):
`tdata_previews`, `metrics_daily`, `problem_mutes`; новые поля
`tdata_jobs.parser_version/preview_id/correlation_id`; нормализация
`accounts.source_type`.

| Метод | Путь | Право |
|---|---|---|
| GET | `/diagnostics` | ADMIN |
| GET | `/api/diagnostics/summary` | ADMIN |
| GET | `/api/diagnostics/problems` | ADMIN |
| POST/DELETE | `/api/diagnostics/problems/{uid}/mute` | ADMIN + CSRF |
| GET | `/api/diagnostics/metrics?period=24h\|7d\|30d` | ADMIN |
| GET | `/api/diagnostics/report?format=json\|csv` | ADMIN |
| POST | `/api/import/tdata/analyze` | write + CSRF |
| GET/DELETE | `/api/import/tdata/preview/{id}` | write (+CSRF для DELETE) |
| POST | `/api/import/tdata/commit` | write + CSRF |
| POST | `/api/maintenance/run` | ADMIN + CSRF |
| GET | `/metrics` | ADMIN, выключен по умолчанию |

### 15.9. Тесты

`tests/test_diagnostics.py` покрывает: дедупликацию и тяжесть проблем, mute,
авто-сброс, кэш без повторного расчёта, отчёт без секретов, запрет гостю,
dry-run, выбор 2 из 3, TTL и повторное использование превью, лимит аккаунтов,
валидацию лимитов, обслуживание и бэкап, версию парсера, состав монолита,
формат алерта и отсутствие рекурсии.

### 15.10. Лицензия и документы

`LICENSE` (AGPL-3.0), `SECURITY.md`, `README.md` с дисклеймером,
обновлённый `.gitignore` (данные и секреты не попадают в репозиторий).

---

## 16. Обновление: профили устройств и пакетный экспорт

### 16.1. Новые модули

| Модуль | Назначение |
|---|---|
| `core/device_profiles.py` | приём списка устройств, fingerprint, резервирование, назначение, освобождение |
| `core/device_profile_guard.py` | чекер профилей и конфликтов |
| `core/device_context.py` | ContextVar с профилем для фабрики Telethon-портов |
| `core/device_apply.py` | «Применить профиль» без перелогина |
| `core/tdata_write.py` | генерация TData (TDF/IGE) и самопроверка |
| `core/export_jobs.py` | состояние фоновых экспортов |
| `core/export_service.py` | Telethon/TData экспорт и импорт пакета |
| `web/routes/profiles.py` | страница профилей, импорт списка, чекер, apply |
| `web/routes/export.py` | запуск экспорта, статус, скачивание, импорт пакета |

### 16.2. Модель данных (миграция `014_device_profiles_export.sql`)

- `device_profiles` — параметры клиента, `fingerprint UNIQUE`, `state` (free/reserved/assigned/disabled).
- `accounts.device_profile_id` + `accounts.device_profile_applied_at`;
  уникальный частичный индекс `ux_accounts_device_profile_live`.
- `device_profile_reservations` — TTL-резервы под импорт.
- `device_profile_log` — аудит действий с профилями.
- `export_jobs` — id, type, status, progress, error_code, file_path, expires_at.

### 16.3. Назначение профиля

```
импорт (телефон/строка/.session/TData)
  → reserve_free(job_id)  [state=reserved + TTL]
  → profile_context(profile) вокруг создания порта
  → get_me уже с device_model/system_version/app_version/lang
  → успех: assign(profile, account) + applied_at
  → ошибка/дубль: release_reservation(profile)
```

- Строгий режим (`device_profile_strict_mode`) не даёт импортировать без свободного профиля
  (`NO_FREE_DEVICE_PROFILE`).
- Пакетный TData заранее проверяет число свободных профилей.
- Удаление аккаунта (`accounts.soft_delete`) освобождает профиль в той же транзакции.
- Чекер освобождает истёкшие резервы и находит: аккаунт без профиля, двойное назначение,
  невалидные поля, неприменённый профиль, осиротевший профиль.

### 16.4. Применение без перелогина

`TelethonPort(..., device=profile)` передаёт параметры в `TelegramClient`.
Фабрики:
- `_session_factory` берёт профиль аккаунта из БД (синхронизация, отправка, сессии, apply);
- `_import_factory`/`_auth_factory` берут профиль из `device_context` (импорт/вход);
- `FailoverTelethonPort` передаёт профиль реальному `TelethonPort`.

Успешный `get_me` в синхронизации и в `DeviceApplyService.apply` отмечает `device_profile_applied_at`.

### 16.5. Экспорт

- `ExportService.start_telethon(ids, password?)` — фоновый zip:
  `manifest.json` + `sessions/<id>.session`; с паролем — `sessions.jsonl.enc`
  (scrypt + AES-GCM, параметры KDF в manifest). Manifest не содержит значений сессий.
- `ExportService.start_tdata(ids, passcode?, mode)` — `single_common` (один TData на всех)
  или `separate` (папка на аккаунт). Перед отдачей `tdata_write.write_archive` прогоняет
  `read_tdata_sessions` и сравнивает число аккаунтов.
- `import_package(blob, password?)`: свои аккаунты ищутся по `telegram_id`,
  сессия обновляется через `TelethonImportService.restore` (без дубля); новые создаются
  обычным импортом (с профилем).
- TTL архива из `export_ttl_minutes`, просроченные удаляет обслуживание и `download()`.

### 16.6. API

| Метод | Путь | Право |
|---|---|---|
| GET | `/settings/device-profiles` | ADMIN |
| POST | `/settings/device-profiles/import` | ADMIN + CSRF |
| POST | `/settings/device-profiles/settings` | ADMIN + CSRF |
| POST | `/api/device-profiles/check` | ADMIN + CSRF |
| POST | `/api/device-profiles/{id}/disable` | ADMIN + CSRF |
| POST | `/api/device-profiles/{id}/release` | ADMIN + CSRF |
| POST | `/api/accounts/{id}/apply-profile` | ADMIN + CSRF |
| POST | `/api/accounts/apply-profile` | ADMIN + CSRF |
| POST | `/api/accounts/export/telethon` | ADMIN + CSRF |
| POST | `/api/accounts/export/tdata` | ADMIN + CSRF |
| GET | `/api/export/jobs/{id}` | ADMIN |
| GET | `/api/export/jobs/{id}/download` | ADMIN |
| POST | `/api/import/telethon/package` | write + CSRF |

### 16.7. UI

- «Профили устройств» в настройках: счётчики, импорт `.json/.csv/.txt`, переключатели,
  чекер, список с освобождением/выключением.
- Карточка аккаунта показывает профиль и кнопку «Применить профиль».
- В списке аккаунтов выбор галочками, капсула «Экспортировать», окно формата
  (Telethon/TData, пароль/passcode, режим), статус и ссылка на скачивание.
- В настройках — импорт Telethon-пакета.

### 16.8. Тесты

`tests/test_device_profiles.py` и `tests/test_exports.py`: импорт списка и дубли,
уникальность резерва/назначения, освобождение при ошибке и удалении, чекер,
apply, TData 1/2/3/5 аккаунтов с паролем и без, отдельный режим, Telethon-экспорт,
раунд-трип без дублей, импорт в другую панель, пароль пакета, TData-экспорт из сервиса.

---

## 17. Экспорт: валидация и диагностика

- `core/export_validation.py` проверяет ZIP (`BadZipFile`, `testzip`/CRC), безопасность путей
  (абсолютные, `..`, диски), наличие обязательных файлов; для Telethon-пакета — `manifest.json`
  и сессии (файлы или `sessions.jsonl.enc`); для TData — `key_datas`, `prefix`, `usertag`,
  auth-файлы `^[0-9A-F]{16}s$`, TDF-подписи.
- Ошибки — `ExportError` с полями `error_code` и `stage`. Этапы: `source`, `archive`, `selfcheck`,
  `write`. Сообщение задачи содержит код и этап; журнал — код/этап/тип исключения без секретов.
- `ExportService._save` пишет во временный файл, проверяет его (`validate_written_file`), затем
  атомарно заменяет. При любой ошибке временный и целевой файлы удаляются.
- TData-экспорт — резервная копия Holder. Для Telegram Desktop применяется официальная
  авторизация; предупреждение есть в UI и README.
