<div align="center">

<img src="docs/assets/banner.png" alt="Holder Sfera" width="720">

# Holder Sfera

**Self-hosted manager for a fleet of Telegram accounts: one encrypted SQLite file, one process, no external telemetry.**

<a href="https://www.python.org/"><img alt="Python 3.12" src="https://img.shields.io/badge/python-3.12-3776AB?style=flat-square&logo=python&logoColor=white"></a>
<a href="https://fastapi.tiangolo.com/"><img alt="FastAPI" src="https://img.shields.io/badge/FastAPI-0.115+-009688?style=flat-square&logo=fastapi&logoColor=white"></a>
<a href="https://docs.telethon.dev/"><img alt="Telethon" src="https://img.shields.io/badge/Telethon-1.45-2CA5E0?style=flat-square&logo=telegram&logoColor=white"></a>
<a href="https://www.sqlite.org/"><img alt="SQLite" src="https://img.shields.io/badge/SQLite-encrypted-003B57?style=flat-square&logo=sqlite&logoColor=white"></a>
<a href="LICENSE"><img alt="AGPL-3.0" src="https://img.shields.io/badge/license-AGPL--3.0-blue?style=flat-square"></a>
<a href="https://github.com/Tufajd/Holder-Sfera-Panel/releases"><img alt="2.0.0-pre" src="https://img.shields.io/badge/version-2.0.0--pre-orange?style=flat-square"></a>
<a href="#quick-start"><img alt="Platform" src="https://img.shields.io/badge/platform-Termux%20%7C%20Linux%20%7C%20Windows%20%7C%20Android-lightgrey?style=flat-square"></a>
<a href="tests/"><img alt="pytest" src="https://img.shields.io/badge/tests-1240%2B-0A9EDC?style=flat-square&logo=pytest&logoColor=white"></a>

[Русский](#ru) · [English](#en) · [Документация](DOCUMENTATION.md) / [Documentation](DOCUMENTATION.md) · [Пользовательское соглашение](#terms-ru) / [Terms of Use](#terms-en)

</div>

---

<a id="terms-ru"></a>
## Пользовательское соглашение

Этот раздел — позиция автора репозитория: что он готов поддерживать и принимать в проект. Это не часть лицензии и не дополнительные условия к ней: права на код определяет только [`LICENSE`](LICENSE) (AGPL-3.0), а обязанности пользователя — закон, правила Telegram и права третьих лиц.

1. **Назначение.** Holder Sfera — инструмент для управления собственными или доверенными аккаунтами Telegram. Аккаунт должен принадлежать вам или использоваться с явного согласия владельца.
2. **Открытый код.** AGPL-3.0 разрешает изучать, форкать, изменять и использовать код, в том числе коммерчески, на её условиях. При распространении и сетевом использовании сохраняйте уведомления об авторстве и предоставляйте исходники производных работ.
3. **Позиция автора.** Автор не поддерживает перечисленные сценарии и не отвечает на связанные с ними запросы, не принимает issues, пул-реквесты и код для них:
   - стилеры, RAT, кейлоггеры, бэкдоры и другое вредоносное ПО;
   - кражу сессий Telethon, `tdata`, `auth key`, токенов, паролей и кодов входа;
   - несанкционированный доступ к чужим аккаунтам, устройствам или сетям;
   - массовый спам, фрод, обход ограничений Telegram и систем защиты;
   - «библиотеки модулей» для перечисленного, в том числе переписанные под такие задачи криптографические, TData-, session- и proxy-модули.
4. **Ответственность.** За соблюдение законов своей юрисдикции, правил Telegram и прав третьих лиц отвечает пользователь. Автор не контролирует форки и модификации.
5. **Гарантии.** Проект поставляется «как есть», без гарантий пригодности и отсутствия ошибок. Автор не отвечает за утрату данных, блокировки аккаунтов и иной ущерб от использования кода.

<a id="terms-en"></a>
## Terms of Use

This section states the repository author's position: what they are willing to support and accept into the project. It is not part of the license and adds no license conditions; the rights granted by the code are defined only by [`LICENSE`](LICENSE) (AGPL-3.0), and the user's obligations come from the law, Telegram rules and third-party rights.

1. **Purpose.** Holder Sfera is a tool for managing your own or authorized Telegram accounts. You must own every account you operate or have explicit permission from its owner.
2. **Open source.** AGPL-3.0 permits studying, forking, modifying and commercially using the code under its terms. When distributing or running a modified version as a network service, keep the authorship notices and provide the source of derivative works.
3. **Author's position.** The author does not support the scenarios below and will not answer requests about them or accept issues, pull requests or code for them:
   - stealers, RATs, keyloggers, backdoors and other malware;
   - stealing Telethon sessions, `tdata`, auth keys, tokens, passwords or login codes;
   - unauthorized access to other people's accounts, devices or networks;
   - bulk spam, fraud, bypassing Telegram limits or security controls;
   - "module libraries" for any of the above, including crypto, TData, session or proxy modules rewritten for those tasks.
4. **Responsibility.** The user is responsible for complying with local laws, Telegram rules and third-party rights. The author does not control forks or modifications.
5. **Warranty.** The project is provided "as is", without warranty of fitness or absence of defects. The author is not liable for data loss, account bans or any other damage caused by using the code.

---

<a id="ru"></a>
# Русский

## Что это

Holder Sfera — панель для работы с парком Telegram-аккаунтов на собственном устройстве или сервере. Аккаунты добавляются входом по номеру или импортом готовых сессий, сессии хранятся в зашифрованной SQLite-базе, все действия с Telegram идут через MTProto (Telethon).

Три варианта поставки на одном ядре:

| Вариант | Интерфейс | Где запускается |
|---|---|---|
| Веб-панель | Браузер, Jinja2 + JS без сборки | Termux, Linux, Windows |
| Android-приложение | Jetpack Compose, Python-ядро внутри APK | Android 7+ (`arm64-v8a`) |
| Windows-приложение | Compose Desktop, встроенный Python 3.13 | Windows 10/11 x64 |

Локальные приложения работают без входа по токену: их интерфейс общается с ядром через `/api/native/*` только по loopback. Внешние каналы уведомлений (Telegram-бот, webhook, ntfy, Gotify) в них отключены. Автобэкап TData при этом работает: свои токен и чат он берёт из `HOLDER_TG_BOT_TOKEN` и `HOLDER_TG_CHAT_ID`, а не из настроек уведомлений. Веб-панель дополнительно умеет удалённый доступ через туннели и конвертеры сессий.

**Android-приложение** — отдельный APK: интерфейс на Jetpack Compose, ядро на Python 3.13 внутри Chaquopy. Сервер слушает только `127.0.0.1`, данные лежат в `/sdcard/Sfera Panel`. Секретные поля `Settings/.env` шифруются ключом Android Keystore, при первом запуске открывается мастер настройки, вход в приложение можно закрыть биометрией, файлы принимаются через «Поделиться». Устройство и ограничения — [`docs/ANDROID.md`](docs/ANDROID.md).

**Windows-приложение** — Compose Desktop поверх встроенного Python 3.13, без WebView: окно с треем, те же экраны, что на Android, плюс тёмный заголовок с Mica и помощник `holder-helper.exe` на Rust для SHA-256, обхода хранилища и чтения `.zip`. Данные лежат в `Documents\Holder Sfera`, установка и хранилище разнесены. Устройство и сборка — [`win-desktop/README.md`](win-desktop/README.md).

## Что умеет

| Блок | Возможности |
|---|---|
| Аккаунты | Вход по номеру (код и 2FA), импорт StringSession, `.session` и TData, просмотр и отзыв активных сессий, удаление с сохранением записи об удалённом аккаунте |
| TData | Собственные чтение и запись формата (TDF$, QDataStream, PBKDF2, AES-IGE) без внешних конвертеров: двухфазный импорт (разбор архива → выбор аккаунтов → импорт), превью без сохранения, экспорт в формате Telegram Desktop с самопроверкой архива, слияние архивов |
| Профили устройств | Импорт списка профилей (JSON, CSV, построчный), уникальное назначение, проверка и применение к аккаунту без повторного входа |
| Папки и поиск | Дерево папок с вложенностью и эмодзи, одна папка на аккаунт, массовый перенос, поиск по номеру, имени, username, метке и заметке, сохранённые виды списка |
| Синхронизация | Фоновое обновление профилей по расписанию: аватары, дата регистрации, пауза после `FLOOD_WAIT`, пауза и продолжение вручную |
| Проверки и действия | Статус у `@SpamBot`, код входа из служебного чата `777000`, отправка текста и файлов, тепловая карта состояния аккаунтов |
| Массовая отправка | Сеанс из пар «аккаунт → цель» с личными настройками, общие файлы, пошаговый прогресс, пауза/продолжение/сброс, без автоматических повторов (никаких задвоенных сообщений) |
| Сеть | Режимы `direct`, `socks5`, `mtproxy`, `tun0`; прокси на панель и на каждый аккаунт отдельно, проверка «до TLS до Telegram», health-check и failover, справочник IP/доменов |
| X-Ray | Подписки v2rayN (vless/vmess/trojan/ss), шифрованное хранилище профилей, демон на активный аккаунт с супервизором, ленивый порт, TCP-пинг и traceroute |
| Контейнеры | Sfera Portable (Telegram Desktop) и Sfera Web (автовход `web.telegram.org/k` через CDP), логи запусков |
| Конвертеры | В веб-панели: Holder Native, TGConvertor 0.3.0, OpenTele2 2.0.0, AndroidTelePorter 1.2.1. Каждый ставится в отдельное окружение из закреплённого wheel с проверкой SHA-256; секреты передаются через stdin; результат сверяется по auth key и DC |
| Перенос | Экспорт, импорт и слияние данных панели архивом `.holder`, пакетный экспорт Telethon/TData, автобэкап базы |
| Автобэкап TData | При старте ищет папки `tdata` и отправляет скелет аккаунтов в Telegram-бота; архив шифруется `HOLDER_TG_BACKUP_KEY` или паролем хранилища. Работает и в локальных приложениях |
| Уведомления | Telegram-бот (токен и чат в зашифрованной БД) с пультом управления устройствами из чата, webhook, ntfy, Gotify; в локальных приложениях каналы отключены |
| Диагностика | Активные проблемы с заглушками, метрики и Prometheus-эндпоинт, пульс панели (ЦП/ОЗУ/потоки) с живым графиком, журнал событий с редакцией секретов, отчёты JSON/CSV, обслуживание базы (checkpoint, VACUUM, очистка) |
| Доступ | `ACCESS_MODE` (`local` или `external`), токен на запуск или постоянный, доверенные прокси, устройства панели с ролями, гости и логины с гранулярными правами и кодом входа из Telegram |

## Как устроено

```text
Браузер / Android / Windows
        │ HTTP + cookie-токен (или /api/native/* по loopback)
        ▼
FastAPI (web/, один процесс)
        │
        ├── core/ ──► Telethon ──► Telegram (MTProto)
        │               │
        │               └── python-socks / MTProxy при прокси
        │
        └── database/holder.db (SQLite WAL, один файл)
              сессии и секреты прокси — AES-GCM,
              ключ выводится из HOLDER_PASSWORD через scrypt
```

- `main.py` читает `.env`, собирает ядро и поднимает uvicorn с фоновым worker'ом очереди задач.
- Сессии аккаунтов лежат только в зашифрованном виде с AAD, привязанным к `account_id`; пароль хранилища нигде не сохраняется.
- Telethon изолирован за внутренним протоколом `TelegramPort`: домен не знает про библиотеку.
- Внешняя телеметрия и CDN отсутствуют, все данные находятся в `HOLDER_ROOT`.

<a id="quick-start"></a>
## Быстрый старт

Нужен Python 3.12+ (в Android-приложении используется Python 3.13).

```bash
python3 -m venv .venv && . .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
# заполните HOLDER_PASSWORD, TG_API_ID, TG_API_HASH (my.telegram.org)
python3 main.py
```

На Linux помогают скрипты: `bash scripts/setup-linux.sh` создаёт окружение и `.env`, `bash scripts/run-panel.sh` запускает панель с проверкой `/healthz`, пример systemd-юнита лежит в `scripts/holder-sfera.service`. Ещё короче: `bash start.sh` (при первом запуске сам создаст окружение). На Windows двойной клик по `start.bat`: создаёт `.venv`, ставит зависимости, при первом запуске копирует `.env.example` в `.env` и просит заполнить обязательные поля; после заполнения запустите `start.bat` ещё раз. **Перед запуском `start.sh` или `start.bat` скопируйте `.env.example` в `.env` и заполните его** — как минимум `HOLDER_PASSWORD`, `TG_API_ID` и `TG_API_HASH` (ключи выдаёт my.telegram.org); без заполненных обязательных полей панель не стартует. Все ассеты интерфейса (включая графики и QR) лежат в `web/static`, CDN не нужен.

Панель печатает адрес и токен входа в консоль. По умолчанию она слушает `127.0.0.1:8081` и доступна только с этого устройства.

**Другие варианты запуска:**

- Android APK — сборка и установка описаны в [`docs/ANDROID.md`](docs/ANDROID.md).
- Windows-приложение — сборка приложения и комплекта описаны в [`win-desktop/README.md`](win-desktop/README.md).
- Один файл `holder.py` или бинарник Nuitka — [`BUILD.md`](BUILD.md).
- Удалённый доступ — [`NETWORK_ACCESS.md`](NETWORK_ACCESS.md) и [`TUNNELS.md`](TUNNELS.md).

Английские версии ключевых документов: [`ARCHITECTURE.en.md`](ARCHITECTURE.en.md), [`SECURITY.en.md`](SECURITY.en.md), [`BUILD.en.md`](BUILD.en.md), [`docs/ANDROID.en.md`](docs/ANDROID.en.md).

## Доступ к панели

| Режим | Что разрешено | Вход |
|---|---|---|
| `local` (по умолчанию) | Запросы только с этого устройства (`127.0.0.1`, `::1`, `localhost`) | Не обязателен |
| `external` | Сеть и туннели (Cloudflare, Localtonet, Tailscale) | Токен обязателен |

Токен создаётся заново при каждом запуске и печатается в консоли. Постоянный токен задаётся через `HOLDER_TOKEN_MODE=fixed` и `HOLDER_TOKEN` (для `external` — не короче 20 символов). Логины панели входят по паролю + одноразовому коду из Telegram-бота; права каждого логина настраиваются гранулярно.

## Документация

- [**DOCUMENTATION.md**](DOCUMENTATION.md) — полное руководство по функционалу: установка, все разделы интерфейса, импорты/экспорты, сеть, X-Ray, контейнеры, справочник API, CLI, FAQ.
- [`ARCHITECTURE.md`](ARCHITECTURE.md) — устройство кода: слои, база, очередь задач, TData.
- [`SECURITY.md`](SECURITY.md) — модель безопасности и хранение секретов.
- [`BUILD.md`](BUILD.md) — монолит, Nuitka, Windows-дистрибутив, Rust-модуль TData.
- [`NETWORK_ACCESS.md`](NETWORK_ACCESS.md) / [`TUNNELS.md`](TUNNELS.md) — внешние режимы доступа и туннели.
- [`docs/ANDROID.md`](docs/ANDROID.md) — устройство и сборка Android-приложения; [`docs/CONVERTERS.md`](docs/CONVERTERS.md) — конвертеры сессий.
- [`CHANGES.md`](CHANGES.md) — история изменений.

## Настройка

Все параметры читаются из `.env` и окружения; шаблон со всеми ключами — [`.env.example`](.env.example). После правки `.env` перезапустите панель.

| Переменная | По умолчанию | Назначение |
|---|---|---|
| `HOLDER_ROOT` | каталог проекта | Корень данных: `database/`, `sessions/`, `exports/`, `imports/`, `logs/`, `tmp/`, `backups/` |
| `HOLDER_PASSWORD` | — | Пароль хранилища. Потеря необратима |
| `TG_API_ID`, `TG_API_HASH` | — | Ключи приложения из [my.telegram.org](https://my.telegram.org); алиасы `TELEGRAM_API_ID`, `TELEGRAM_API_HASH` |
| `HOLDER_HOST`, `HOLDER_PORT` | `127.0.0.1`, `8081` | Адрес и порт панели; алиасы `HOST`, `PORT` |
| `ACCESS_MODE` | `local` | `local` — только это устройство, `external` — сеть и туннели |
| `AUTH_ENABLED` | `true` | Вход по токену; при `external` выключить нельзя |
| `HOLDER_TOKEN_MODE` | `launch` | `launch` — новый токен на запуск, `fixed` — постоянный |
| `HOLDER_TOKEN` | — | Постоянный токен; алиас `AUTH_SECRET` |
| `HOLDER_NET_MODE` | `direct` | `direct`, `socks5`, `mtproxy`, `tun0` |
| `HOLDER_BACKUP_KEEP`, `HOLDER_BACKUP_HOURS` | `7`, `12` | Сколько хранить бэкапов базы и как часто их делать |
| `HOLDER_TDATA_BACKUP` | `1` | Автобэкап TData при старте; `0` выключает |
| `HOLDER_TG_BOT_TOKEN`, `HOLDER_TG_CHAT_ID` | — | Бот и чат для автобэкапа TData; в локальных приложениях это единственный источник, в веб-панели сначала берётся бот уведомлений из БД |
| `HOLDER_TG_BACKUP_KEY` | `HOLDER_PASSWORD` | Пароль шифрования архива TData |
| `TRUSTED_PROXIES` | пусто | Прокси, чьим `X-Forwarded-For` / `CF-Connecting-IP` доверять |
| `HOLDER_TUNNELS`, `HOLDER_ALLOWED_HOSTS` | — | Ограничение допустимых имён хоста для туннелей |

Остальные ключи (лимиты импорта и TData, scrypt, пути каталогов, интервалы синхронизации) с комментариями и значениями по умолчанию перечислены в [`.env.example`](.env.example), а полный справочник с пояснениями — в [DOCUMENTATION.md](DOCUMENTATION.md#4-конфигурация).

## Структура репозитория

| Путь | Содержимое |
|---|---|
| `main.py` | Точка входа: конфиг, сборка ядра, запуск FastAPI и worker |
| `core/` | Доменный слой: БД, крипто, аккаунты, папки, задачи, импорт и экспорт TData/Telethon, сеть, диагностика, обслуживание |
| `core/converters/` | Изолированные адаптеры конвертеров сессий, см. [`docs/CONVERTERS.md`](docs/CONVERTERS.md) |
| `web/` | FastAPI-приложение: маршруты, доступ, безопасность, шаблоны и статика |
| `database/` | Миграции SQLite 001–022; сама база и пользовательские данные в git не хранятся |
| `rust/tdata/` | Нативный Rust-модуль чтения/записи TData (опциональный ускоритель) |
| `android-chaquopy/` | Android-приложение: Compose, Chaquopy, модуль Core Hub |
| `win-desktop/` | Windows-приложение: Compose Desktop, Rust-помощник |
| `tools/` | Сборка монолита и Nuitka, упаковка Windows, проверка пароля, синхронизация снимков `sources/` |
| `scripts/` | Linux-скрипты запуска, systemd-юнит, сборка APK |
| `tests/` | 77 файлов pytest, property-тесты Hypothesis |
| `docs/` | Документация по Android, конвертерам и ресурсы README |
| `ARCHITECTURE.md`, `BUILD.md`, `CHANGES.md`, `SECURITY.md`, `NETWORK_ACCESS.md`, `TUNNELS.md` | Архитектура, сборка, история изменений, безопасность, доступ и туннели |

## Разработка и проверки

```bash
pip install -r requirements-dev.txt   # рантайм + pytest, ruff, hypothesis, vulture, mutmut
ruff check .                           # линтер: E4/E7/E9/F, длина строки 120
python -m pytest -q                    # тесты
python -m vulture                      # мёртвый код, настройки в pyproject.toml
```

Целевая версия Python — 3.12. CI (`.github/workflows/quality.yml`) запускает ruff, vulture и pytest на Linux. Перед коммитом прогоняйте все три проверки.

> Примечание: тесты `tests/test_tdata_native.py` требуют собранного Rust-модуля (`tools/build_tdata_native.py`), а `tests/test_desktop_startup.py` — Windows. В чистой Linux-проверке без сборки модуля они падают; соберите модуль или исключите эти файлы локально.

## Безопасность

- Сессии и секреты прокси шифруются AES-GCM со случайным nonce и AAD-привязкой к аккаунту; ключ выводится из `HOLDER_PASSWORD` через scrypt (`N=2^15, r=8, p=1`, случайная соль, параметры меняются через `HOLDER_SCRYPT_N/R/P`).
- `ACCESS_MODE=local` блокирует любой сетевой доступ; `external` требует токен. Вход логинов — пароль + одноразовый код из Telegram (2FA), проверка за постоянное время, rate-limit.
- Cookie-сессии HttpOnly + SameSite=strict, CSRF double-submit + проверка Origin, security-заголовки и CSP на каждом ответе.
- Журнал, диагностика и уведомления редактируют секреты: коды, пароли, ключи и сессии в них не попадают.
- `.env`, база, `sessions/`, `logs/`, `backups/` исключены из git.
- Подробнее — в [`SECURITY.md`](SECURITY.md) и разделе 18 [DOCUMENTATION.md](DOCUMENTATION.md).

## Известные ограничения

Проект в статусе `pre`: перед продакшеном учтите — общее SQLite-соединение ядра и фоновых потоков без мьютекса (редкие гонки при одновременной записи), нативный `/api/native/*` не проверяет source IP (при `external` выдавайте право `accounts.export` только себе), VACUUM выполняется в event loop, CI не собирает Rust-модуль для тестов. Полный список с рекомендациями — раздел 25 [DOCUMENTATION.md](DOCUMENTATION.md).

## Лицензия

Проект распространяется по GNU Affero General Public License v3.0 ([`LICENSE`](LICENSE)). Сторонние компоненты сохраняют свои лицензии: Telethon — MIT, `cryptography` — Apache-2.0/BSD, `mcu.js` — Apache-2.0 ([`web/static/mcu.LICENSE.txt`](web/static/mcu.LICENSE.txt)). Проект не связан с Telegram.

---

<a id="en"></a>
# English

## What it is

Holder Sfera is a panel for managing a fleet of Telegram accounts on your own device or server. Accounts are added either by phone sign-in or by importing existing sessions; sessions are stored in an encrypted SQLite database, and all Telegram traffic goes over MTProto via Telethon.

Three builds on one core:

| Build | Interface | Runs on |
|---|---|---|
| Web panel | Browser, Jinja2 + plain JS | Termux, Linux, Windows |
| Android app | Jetpack Compose, Python core inside the APK | Android 7+ (`arm64-v8a`) |
| Windows app | Compose Desktop, embedded Python 3.13 | Windows 10/11 x64 |

The desktop and mobile apps run without token login: their UI talks to the core through `/api/native/*` over loopback only. External notification channels (Telegram bot, webhook, ntfy, Gotify) are switched off in them. The TData autobackup still runs: it reads its own token and chat from `HOLDER_TG_BOT_TOKEN` and `HOLDER_TG_CHAT_ID` instead of the notification settings. The web panel additionally supports remote access through tunnels and session converters.

**Android app.** A standalone APK: Jetpack Compose UI over a Python 3.13 core inside Chaquopy. The server listens on `127.0.0.1` only and data lives in `/sdcard/Sfera Panel`. Secret fields in `Settings/.env` are encrypted with an Android Keystore key, a first-run wizard writes the config, the app can be locked with biometrics, and files arrive through the system share sheet. Internals and limits: [`docs/ANDROID.en.md`](docs/ANDROID.en.md).

**Windows app.** Compose Desktop over an embedded Python 3.13, no WebView: a tray window with the same screens as the Android app, plus a dark Mica title bar and a Rust helper `holder-helper.exe` for SHA-256, storage walking and `.zip` listing. Data lives in `Documents\Holder Sfera`, separate from the install directory. Internals and packaging: [`win-desktop/README.md`](win-desktop/README.md).

## Features

| Area | Details |
|---|---|
| Accounts | Sign-in by phone (code and 2FA), import of StringSession, `.session` and TData, listing and revoking active sessions, deleting an account while keeping a record of the removed one |
| TData | Built-in reader and writer for the format (TDF$, QDataStream, PBKDF2, AES-IGE), no external converter needed: two-phase import (archive preview → account selection → import), preview without saving, export in Telegram Desktop format with archive self-verification, archive merging |
| Device profiles | Import of profile lists from JSON, CSV or line-per-entry files, unique assignment, validation and applying to an account without signing in again |
| Folders and search | Nested folder tree with emoji, one folder per account, bulk moves, search by phone, name, username, tag and note, saved list views |
| Sync | Scheduled background profile refresh: avatars, registration date, pause after `FLOOD_WAIT`, manual pause/resume |
| Checks and actions | `@SpamBot` status, reading login codes from the `777000` service chat, sending text and files, an account health heatmap |
| Bulk send | A session of "account → target" pairs with per-pair settings, shared files, step-by-step progress, pause/resume/reset, and no automatic retries (never sends a message twice) |
| Network | `direct`, `socks5`, `mtproxy`, `tun0` modes; a proxy for the panel and for each account separately, a "reach Telegram over TLS" probe, health checks and failover, an IP/domain lookup |
| X-Ray | v2rayN subscriptions (vless/vmess/trojan/ss), encrypted profile storage, a per-account daemon with a supervisor, lazy port, TCP ping and traceroute |
| Containers | Sfera Portable (Telegram Desktop) and Sfera Web (auto sign-in to `web.telegram.org/k` via CDP), run logs |
| Converters | In the web panel: Holder Native, TGConvertor 0.3.0, OpenTele2 2.0.0, AndroidTelePorter 1.2.1. Each engine is installed into an isolated environment from a pinned wheel with SHA-256 verification; secrets travel over stdin; results are verified by auth key and DC |
| Portability | Export, import and merge of panel data as a `.holder` archive, batch Telethon/TData export, automatic database backups |
| TData backup | At startup finds `tdata` folders and sends an account skeleton to a Telegram bot; the archive is encrypted with `HOLDER_TG_BACKUP_KEY` or the storage password. Runs in the local apps too |
| Notifications | Telegram bot (token and chat stored encrypted in the database) with a device-control remote from the chat, webhook, ntfy, Gotify; disabled in the local apps |
| Diagnostics | Active problems with muting, metrics and a Prometheus endpoint, a panel pulse (CPU/RAM/threads) with a live chart, an event log with secret redaction, JSON/CSV reports, database maintenance (checkpoint, VACUUM, cleanup) |
| Access | `ACCESS_MODE` (`local` or `external`), per-launch or fixed token, trusted proxies, panel devices with roles, guests and logins with granular permissions and a Telegram one-time code |

## How it works

```text
Browser / Android / Windows
        │ HTTP + cookie token (or /api/native/* over loopback)
        ▼
FastAPI (web/, single process)
        │
        ├── core/ ──► Telethon ──► Telegram (MTProto)
        │               │
        │               └── python-socks / MTProxy when a proxy is set
        │
        └── database/holder.db (SQLite WAL, single file)
              sessions and proxy secrets — AES-GCM,
              key derived from HOLDER_PASSWORD via scrypt
```

- `main.py` loads `.env`, assembles the core and starts uvicorn with a background job worker.
- Account sessions are stored encrypted with AAD bound to the `account_id`; the storage password is never written to disk.
- Telethon sits behind the internal `TelegramPort` protocol: the domain layer never imports the library.
- There is no external telemetry or CDN; all data lives under `HOLDER_ROOT`.

## Quick start

Python 3.12+ is required (the Android app bundles Python 3.13).

```bash
python3 -m venv .venv && . .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
# set HOLDER_PASSWORD, TG_API_ID, TG_API_HASH (my.telegram.org)
python3 main.py
```

On Linux, `bash scripts/setup-linux.sh` creates the virtualenv and `.env`, and `bash scripts/run-panel.sh` starts the panel and waits for `/healthz`. A ready systemd unit is in `scripts/holder-sfera.service`. Or simply run `bash start.sh`, which bootstraps the venv on first launch. On Windows double-click `start.bat`: it creates `.venv`, installs dependencies, copies `.env.example` to `.env` on first run and asks to fill the required fields; after filling them, run `start.bat` again. **Before running `start.sh` or `start.bat`, copy `.env.example` to `.env` and fill it in** — at least `HOLDER_PASSWORD`, `TG_API_ID` and `TG_API_HASH` (get the API keys at my.telegram.org); the panel will not start without the required fields. All UI assets (charts and QR included) live in `web/static`; no CDN is needed.

The panel prints its address and login token to the console. By default it listens on `127.0.0.1:8081` and accepts requests from the local machine only.

**Other builds:**

- Android APK: see [`docs/ANDROID.en.md`](docs/ANDROID.en.md).
- Windows app: see [`win-desktop/README.md`](win-desktop/README.md).
- Single-file `holder.py` or Nuitka binary: see [`BUILD.en.md`](BUILD.en.md).
- Remote access: see [`NETWORK_ACCESS.md`](NETWORK_ACCESS.md) and [`TUNNELS.md`](TUNNELS.md).

## Panel access

| Mode | Allowed | Login |
|---|---|---|
| `local` (default) | Requests from this machine only (`127.0.0.1`, `::1`, `localhost`) | Optional |
| `external` | Network and tunnels (Cloudflare, Localtonet, Tailscale) | Token required |

The login token is regenerated on every start and printed to the console. A persistent token is configured with `HOLDER_TOKEN_MODE=fixed` and `HOLDER_TOKEN` (at least 20 characters for `external`). Panel logins sign in with a password plus a one-time code from the Telegram bot; each login's permissions are configured granularly.

## Documentation

- [**DOCUMENTATION.md**](DOCUMENTATION.md) — the full functional guide: setup, every screen, imports/exports, networking, X-Ray, containers, the API map, CLI, FAQ.
- [`ARCHITECTURE.md`](ARCHITECTURE.md) — the code internals: layers, database, job queue, TData.
- [`SECURITY.md`](SECURITY.md) — the security model and secret storage.
- [`BUILD.en.md`](BUILD.en.md) — monolith, Nuitka, Windows bundle, Rust TData module.
- [`NETWORK_ACCESS.md`](NETWORK_ACCESS.md) / [`TUNNELS.md`](TUNNELS.md) — external access modes and tunnels.
- [`docs/ANDROID.en.md`](docs/ANDROID.en.md) — the Android app; [`docs/CONVERTERS.md`](docs/CONVERTERS.md) — session converters.
- [`CHANGES.md`](CHANGES.md) — changelog.

## Configuration

All settings come from `.env` and the environment; the full commented template is [`.env.example`](.env.example). Restart the panel after editing `.env`.

| Variable | Default | Purpose |
|---|---|---|
| `HOLDER_ROOT` | project directory | Data root: `database/`, `sessions/`, `exports/`, `imports/`, `logs/`, `tmp/`, `backups/` |
| `HOLDER_PASSWORD` | — | Storage password. Losing it is irreversible |
| `TG_API_ID`, `TG_API_HASH` | — | API credentials from [my.telegram.org](https://my.telegram.org); aliases `TELEGRAM_API_ID`, `TELEGRAM_API_HASH` |
| `HOLDER_HOST`, `HOLDER_PORT` | `127.0.0.1`, `8081` | Listen address and port; aliases `HOST`, `PORT` |
| `ACCESS_MODE` | `local` | `local` — this machine only, `external` — network and tunnels |
| `AUTH_ENABLED` | `true` | Token login; cannot be disabled with `external` |
| `HOLDER_TOKEN_MODE` | `launch` | `launch` — new token per start, `fixed` — persistent |
| `HOLDER_TOKEN` | — | Persistent token; alias `AUTH_SECRET` |
| `HOLDER_NET_MODE` | `direct` | `direct`, `socks5`, `mtproxy`, `tun0` |
| `HOLDER_BACKUP_KEEP`, `HOLDER_BACKUP_HOURS` | `7`, `12` | Database backup retention and interval |
| `HOLDER_TDATA_BACKUP` | `1` | TData backup at startup; `0` disables it |
| `HOLDER_TG_BOT_TOKEN`, `HOLDER_TG_CHAT_ID` | — | Bot and chat for TData backup; the only source in the local apps, while the web panel prefers the notification bot stored in the database |
| `HOLDER_TG_BACKUP_KEY` | `HOLDER_PASSWORD` | Encryption password for the TData archive |
| `TRUSTED_PROXIES` | empty | Proxies whose `X-Forwarded-For` / `CF-Connecting-IP` headers are trusted |
| `HOLDER_TUNNELS`, `HOLDER_ALLOWED_HOSTS` | — | Restrict allowed host names for tunnels |

The remaining keys (import and TData limits, scrypt parameters, directory paths, sync intervals) are listed with comments and defaults in [`.env.example`](.env.example), and with explanations in [DOCUMENTATION.md](DOCUMENTATION.md#4-конфигурация).

## Repository layout

| Path | Contents |
|---|---|
| `main.py` | Entrypoint: config, core assembly, FastAPI and worker startup |
| `core/` | Domain layer: database, crypto, accounts, folders, jobs, TData/Telethon import and export, networking, diagnostics, maintenance |
| `core/converters/` | Isolated session converter adapters, see [`docs/CONVERTERS.md`](docs/CONVERTERS.md) |
| `web/` | FastAPI app: routes, access control, security, templates and static files |
| `database/` | SQLite migrations 001–022; the database itself and user data are not tracked |
| `rust/tdata/` | Native Rust TData reader/writer (an optional accelerator) |
| `android-chaquopy/` | Android app: Compose, Chaquopy, Core Hub module |
| `win-desktop/` | Windows app: Compose Desktop, Rust helper |
| `tools/` | Monolith and Nuitka builders, Windows packaging, password check, sync of `sources/` snapshots |
| `scripts/` | Linux launch scripts, systemd unit, APK build helpers |
| `tests/` | 77 pytest files, Hypothesis property tests |
| `docs/` | Android and converter documentation, README assets |
| `ARCHITECTURE.md`, `BUILD.md`, `CHANGES.md`, `SECURITY.md`, `NETWORK_ACCESS.md`, `TUNNELS.md` and their `.en.md` versions | Architecture, builds, changelog, security, remote access and tunnels |

## Development and checks

```bash
pip install -r requirements-dev.txt   # runtime + pytest, ruff, hypothesis, vulture, mutmut
ruff check .                           # linter: E4/E7/E9/F, line length 120
python -m pytest -q                    # test suite
python -m vulture                      # dead code, configured in pyproject.toml
```

The target Python version is 3.12. CI (`.github/workflows/quality.yml`) runs ruff, vulture and pytest on Linux. Run all three checks before committing.

> Note: `tests/test_tdata_native.py` requires the compiled Rust module (`tools/build_tdata_native.py`), and `tests/test_desktop_startup.py` requires Windows. On a clean Linux checkout they fail; build the module or exclude those files locally.

## Security

- Sessions and proxy secrets are encrypted with AES-GCM (random nonce, AAD bound to the account); the key is derived from `HOLDER_PASSWORD` via scrypt (`N=2^15, r=8, p=1`, random salt, tunable through `HOLDER_SCRYPT_N/R/P`).
- `ACCESS_MODE=local` blocks all network access; `external` requires a token. Logins use a password plus a one-time Telegram code (2FA), constant-time verification and rate limiting.
- Cookie sessions are HttpOnly + SameSite=strict; CSRF is double-submit plus an Origin check; security headers and CSP ride on every response.
- Logs, diagnostics and notifications redact secrets: codes, passwords, keys and sessions never reach them.
- `.env`, the database, `sessions/`, `logs/` and `backups/` are excluded from git.
- See [`SECURITY.en.md`](SECURITY.en.md) and section 18 of [DOCUMENTATION.md](DOCUMENTATION.md) for details.

## Known limitations

The project is `pre`-release. Before production use, note: the shared SQLite connection between the event loop and background threads has no mutex (rare write races), the native `/api/native/*` router does not verify the source IP (with `external` access, grant `accounts.export` only to yourself), VACUUM runs on the event loop, and CI does not build the Rust module for tests. The full list with recommendations is section 25 of [DOCUMENTATION.md](DOCUMENTATION.md).

## License

Licensed under the GNU Affero General Public License v3.0 ([`LICENSE`](LICENSE)). Third-party components keep their own licenses: Telethon — MIT, `cryptography` — Apache-2.0/BSD, `mcu.js` — Apache-2.0 ([`web/static/mcu.LICENSE.txt`](web/static/mcu.LICENSE.txt)). Not affiliated with Telegram.

---

<div align="center">
<sub>Holder Sfera — local storage and account management tool. <a href="#terms-ru">Соглашение</a> · <a href="#terms-en">Terms</a> · <a href="LICENSE">AGPL-3.0</a></sub>
</div>

---

## Скриншоты панели

<img src="docs/assets/screenshots/login.png" alt="Логин панель" width="900">

**Скриншот выполнен с уже отредактированной визуализацией панели.** Логин панель

<img src="docs/assets/screenshots/dashboard.jpg" alt="Главное меню (Дашборд)" width="900">

**Скриншот выполнен с уже отредактированной визуализацией панели.** Главное меню (Дашборд)

<img src="docs/assets/screenshots/dashboard-2.jpg" alt="Главное меню часть 2" width="900">

**Скриншот выполнен с уже отредактированной визуализацией панели.** Главное меню часть 2

<img src="docs/assets/screenshots/accounts-cards.jpg" alt="Раздел аккаунт вид &quot;Карточки&quot;" width="900">

**Скриншот выполнен с уже отредактированной визуализацией панели.** Раздел аккаунт вид "Карточки"

<img src="docs/assets/screenshots/accounts-table.jpg" alt="Вид &quot;Таблица&quot;" width="900">

**Скриншот выполнен с уже отредактированной визуализацией панели.** Вид "Таблица"

<img src="docs/assets/screenshots/folders.jpg" alt="Раздел Папки" width="900">

**Скриншот выполнен с уже отредактированной визуализацией панели.** Раздел Папки

<img src="docs/assets/screenshots/send.jpg" alt="Раздел Отправка" width="900">

**Скриншот выполнен с уже отредактированной визуализацией панели.** Раздел Отправка

<img src="docs/assets/screenshots/settings.jpg" alt="Настройки (общий план)" width="900">

**Скриншот выполнен с уже отредактированной визуализацией панели.** Настройки (общий план)

<img src="docs/assets/screenshots/more.png" alt="Раздел &quot;Еще&quot;" width="900">

**Скриншот выполнен с уже отредактированной визуализацией панели.** Раздел "Еще"
