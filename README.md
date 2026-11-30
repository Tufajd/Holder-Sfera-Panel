<div align="center">

# Holder Sfera

**Локальная веб-панель для управления парком аккаунтов Telegram.**
Один SQLite-файл, один процесс, никакой внешней телеметрии. Работает на телефоне (Termux), мини-ПК или сервере.

<p>
  <img alt="Python" src="https://img.shields.io/badge/python-3.12-3776AB?style=flat-square&logo=python&logoColor=white">
  <img alt="FastAPI" src="https://img.shields.io/badge/FastAPI-0.115+-009688?style=flat-square&logo=fastapi&logoColor=white">
  <img alt="Telethon" src="https://img.shields.io/badge/Telethon-1.45-2CA5E0?style=flat-square&logo=telegram&logoColor=white">
  <img alt="SQLite" src="https://img.shields.io/badge/SQLite-encrypted-003B57?style=flat-square&logo=sqlite&logoColor=white">
  <img alt="License" src="https://img.shields.io/badge/license-AGPL--3.0-blue?style=flat-square">
  <img alt="Status" src="https://img.shields.io/badge/status-1.0--beta-orange?style=flat-square">
  <img alt="Platform" src="https://img.shields.io/badge/platform-Termux%20%7C%20Linux%20%7C%20Windows%20%7C%20macOS-lightgrey?style=flat-square">
  <img alt="Tests" src="https://img.shields.io/badge/tests-pytest-0A9EDC?style=flat-square&logo=pytest&logoColor=white">
</p>

</div>

---

## Содержание

1. [Возможности](#возможности)
2. [Как это работает](#как-это-работает)
3. [Быстрый старт](#быстрый-старт)
4. [Доступ к панели](#доступ-к-панели)
5. [Переменные окружения](#переменные-окружения)
6. [Структура проекта](#структура-проекта)
7. [Разработка и тесты](#разработка-и-тесты)
8. [Безопасность](#безопасность)
9. [Лицензия](#лицензия)

---

## Возможности

| Раздел | Что умеет |
|---|---|
| Аккаунты | Добавление по номеру (код + 2FA), импорт готовых сессий: StringSession, `.session`, TData из Telegram Desktop |
| TData | Двухфазный импорт: анализ архива без сети → выбор аккаунтов → импорт. Парсер и писатель вынесены в отдельные модули |
| Профили устройств | Уникальные профили: импорт списка, автоназначение при импорте, чекер и применение без перелогина |
| Экспорт | Пакетный экспорт Telethon/TData с фоновыми задачами, манифестом и импортом пакета без дублей |
| Папки и поиск | Свои папки (по ТЗ — одна папка на аккаунт), поиск, массовый перенос, кастомное отображение |
| Синхронизация | Фоновое обновление профилей, аватары, дата регистрации |
| Проверки | `@SpamBot`, получение кода входа из служебного чата `777000`, отправка текста и файлов |
| Сеть | Прокси на панель и на каждый аккаунт отдельно, health-check и failover |
| Перенос | Экспорт/импорт/слияние панелей архивом `.holder` |
| Уведомления | Telegram-бот, webhook, ntfy, Gotify, единый шаблон для обязательных ошибок |
| Диагностика | Плитка «Состояние», активные проблемы, импорты, ошибки, метрики, обезличенные отчёты JSON/CSV |
| Обслуживание | Динамические лимиты и авто-обслуживание базы: checkpoint, VACUUM, чистка |

---

## Как это работает

```
Браузер ──HTTP + cookie-токен──▶ Holder (FastAPI)
                                    │  один Telethon-клиент на аккаунт
                                    ├─▶ Telegram (MTProto, python-socks для прокси)
                                    │
                                    └─▶ database/holder.db  (SQLite, один файл)
                                          сессии аккаунтов — AES-GCM,
                                          ключ выводится из HOLDER_PASSWORD
```

- Панель — единый процесс: `main.py` поднимает FastAPI и фоновый worker очереди задач.
- Сессии Telegram **никогда не лежат в базе открытым текстом**: AES-GCM, ключ выводится из `HOLDER_PASSWORD`.
- Внешняя телеметрия и CDN отсутствуют; всё хранится рядом с базой в `${HOLDER_ROOT}`.

---

## Быстрый старт

```bash
python3 -m venv .venv && . .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
# заполните HOLDER_PASSWORD, TG_API_ID, TG_API_HASH (my.telegram.org)
python3 main.py
```

Панель печатает адрес и токен входа в консоль. Подробности запуска и сборки одним файлом —
в [`BUILD.md`](BUILD.md), удалённый доступ — в [`NETWORK_ACCESS.md`](NETWORK_ACCESS.md) и [`TUNNELS.md`](TUNNELS.md),
архитектура — в [`ARCHITECTURE.md`](ARCHITECTURE.md).

---

## Доступ к панели

Режим задаётся `ACCESS_MODE`. По умолчанию панель открыта **только с этого устройства**.

| Режим | Что разрешено | Вход |
|---|---|---|
| `local` *(по умолчанию)* | Только запросы с этого устройства (`127.0.0.1`, `::1`, `localhost`). Сеть и туннели получают `403` | Не обязателен |
| `external` | Туннели (Cloudflare, Localtonet, Tailscale) и сеть | Токен **обязателен** (выключить нельзя) |

Токен входа создаётся заново при каждом запуске и печатается в консоли. Постоянный токен —
через `HOLDER_TOKEN_MODE=fixed` и `HOLDER_TOKEN=...` (при `external` — не короче 20 символов).

---

## Переменные окружения

Все настройки — в `.env` (шаблон — [`.env.example`](.env.example)). После изменения перезапустите панель.

| Переменная | По умолчанию | Описание |
|---|---|---|
| `HOLDER_ROOT` | каталог проекта | Корень приложения. Внутри создаются `database/`, `sessions/`, `exports/`, `imports/`, `logs/`, `tmp/`, `backups/` |
| `HOLDER_PASSWORD` | — | Пароль хранилища, шифрует сессии. **Не теряйте** — восстановить нельзя |
| `TG_API_ID` | — | API ID из [my.telegram.org](https://my.telegram.org). Алиас: `TELEGRAM_API_ID` |
| `TG_API_HASH` | — | API hash из my.telegram.org. Алиас: `TELEGRAM_API_HASH` |
| `HOLDER_HOST` | `127.0.0.1` | Адрес панели. Алиас: `HOST` |
| `HOLDER_PORT` | `8081` | Порт панели. Алиас: `PORT` |
| `ACCESS_MODE` | `local` | `local` — только это устройство; `external` — туннели и сеть (вход по токену) |
| `AUTH_ENABLED` | `true` | Вход по токену. При `external` выключить нельзя |
| `TRUSTED_PROXIES` | `127.0.0.1,::1` | Прокси, чьим `X-Forwarded-For` / `CF-Connecting-IP` доверять |
| `HOLDER_TOKEN_MODE` | `launch` | `launch` — токен на запуск; `fixed` — постоянный |
| `HOLDER_TOKEN` | — | Постоянный токен (при `fixed`; при `external` от 20 символов) |
| `HOLDER_TUNNELS` | — | Пресеты имён хостов: `cloudflare`, `localtonet`, `tailscale`, `all` |
| `HOLDER_ALLOWED_HOSTS` | — | Свои домены через запятую (`*.домен`, CIDR) |
| `HOLDER_COOKIE_SECURE` | `auto` | Флаг `Secure` у cookie входа |
| `HOLDER_BACKUP_KEEP` | `7` | Сколько бэкапов базы хранить |
| `HOLDER_BACKUP_HOURS` | `12` | Интервал автобэкапа, часы |

<details>
<summary>Допустимые имена переменных (алиасы)</summary>

Короткие и длинные имена эквивалентны: `HOST`/`HOLDER_HOST`, `PORT`/`HOLDER_PORT`,
`TG_API_ID`/`TELEGRAM_API_ID`, `TG_API_HASH`/`TELEGRAM_API_HASH`. Значения можно брать в кавычки,
после значения допустим комментарий через ` #`.

</details>

---

## Структура проекта

| Путь | Что |
|---|---|
| `main.py` | Точка входа: конфиг, сборка ядра, запуск FastAPI и worker |
| `core/` | Доменный слой: `db.py`, `crypto.py`, `auth_fsm.py`, Telethon-порты, импорт TData, задачи, экспорт, диагностика, обслуживание |
| `core/converters/` | Адаптеры конвертеров сессий (см. [`docs/CONVERTERS.md`](docs/CONVERTERS.md)) |
| `web/` | FastAPI-приложение: маршруты, безопасность доступа, шаблоны, статика |
| `web/routes/` | HTTP-маршруты панели |
| `web/static/`, `web/templates/` | Интерфейс: HTML + CSS + JS без сборки |
| `database/` | SQLite-база `holder.db`, миграции, аватары, загрузки *(данные не в git)* |
| `tools/` | Сборка монолита/Nuitka, `check_password`, фейковый SOCKS5 для тестов |
| `tests/` | Набор pytest (~45 файлов) |
| `docs/` | Дополнительная документация (`CONVERTERS.md`) |
| `ARCHITECTURE.md`, `BUILD.md`, `NETWORK_ACCESS.md`, `TUNNELS.md`, `SECURITY.md` | Архитектура, сборка, доступ, туннели, безопасность |

---

## Разработка и тесты

```bash
pip install -r requirements.txt
ruff check .        # линт
pytest -q           # тесты
```

Таргет — Python **3.12** (`pyproject.toml`: ruff `py312`, pyright `3.12`). Перед коммитом прогоняйте `ruff check .`
и `pytest -q`.

---

## Безопасность

- Сессии шифруются AES-GCM; ключ выводится из `HOLDER_PASSWORD` — **без него данные не восстановить**.
- `ACCESS_MODE=local` режет любой сетевой доступ; `external` требует токен входа.
- Журнал событий редактирует секреты на записи: коды, пароли, ключи, сессии и содержимое прокси в `meta` не попадают.
- `.env`, база, `sessions/`, `logs/`, `backups/` исключены из git (см. `.gitignore`).

---

## Лицензия

Проект распространяется по **GNU Affero General Public License v3.0** ([`LICENSE`](LICENSE)).
Сторонние компоненты сохраняют свои лицензии: Telethon — MIT, `cryptography` — Apache-2.0/BSD,
`mcu.js` — Apache-2.0 (уведомление в [`web/static/mcu.LICENSE.txt`](web/static/mcu.LICENSE.txt)).

---

<div align="center">
<sub>Holder Sfera — локальное хранилище и инструмент управления аккаунтами. Не аффилирован с Telegram.</sub>
</div>
