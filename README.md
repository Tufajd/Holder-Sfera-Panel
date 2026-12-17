<div align="center">

<img src="docs/assets/banner.png" alt="Sfera — Holder Panel" width="720">

# Holder Sfera

**Локальная веб-панель для управления парком аккаунтов Telegram.**
Один SQLite-файл, один процесс, никакой внешней телеметрии. Работает на телефоне (Termux), мини-ПК или сервере.

<p>
  <a href="https://www.python.org/"><img alt="Python 3.12" src="https://img.shields.io/badge/python-3.12-3776AB?style=flat-square&logo=python&logoColor=white"></a>
  <a href="https://fastapi.tiangolo.com/"><img alt="FastAPI" src="https://img.shields.io/badge/FastAPI-0.115+-009688?style=flat-square&logo=fastapi&logoColor=white"></a>
  <a href="https://docs.telethon.dev/"><img alt="Telethon" src="https://img.shields.io/badge/Telethon-1.45-2CA5E0?style=flat-square&logo=telegram&logoColor=white"></a>
  <a href="https://www.sqlite.org/"><img alt="SQLite" src="https://img.shields.io/badge/SQLite-encrypted-003B57?style=flat-square&logo=sqlite&logoColor=white"></a>
  <a href="LICENSE"><img alt="AGPL-3.0" src="https://img.shields.io/badge/license-AGPL--3.0-blue?style=flat-square"></a>
  <a href="https://github.com/Tufajd/Holder-Sfera-Panel/releases"><img alt="1.0.0-beta.14" src="https://img.shields.io/badge/status-1.0.0--beta.14-orange?style=flat-square"></a>
  <a href="#bystryy-start"><img alt="Platform" src="https://img.shields.io/badge/platform-Termux%20%7C%20Linux%20%7C%20Windows%20%7C%20macOS-lightgrey?style=flat-square"></a>
  <a href="tests/"><img alt="pytest" src="https://img.shields.io/badge/tests-pytest-0A9EDC?style=flat-square&logo=pytest&logoColor=white"></a>
</p>

</div>

---

## Содержание

1. [Возможности](#vozmozhnosti)
2. [Как это работает](#kak-eto-rabotaet)
3. [Быстрый старт](#bystryy-start)
4. [Доступ к панели](#dostup-k-paneli)
5. [Переменные окружения](#peremennye-okruzheniya)
6. [Структура проекта](#struktura-proekta)
7. [Разработка и тесты](#razrabotka-i-testy)
8. [Безопасность](#bezopasnost)
9. [Лицензия](#licenziya)

---

<a id="vozmozhnosti"></a>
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

<a id="kak-eto-rabotaet"></a>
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

<a id="bystryy-start"></a>
## Быстрый старт

```bash
python3 -m venv .venv && . .venv/bin/activate
pip install -r requirements.txt
# опционально: ускорение AES-IGE (cryptg), панель покажет backend в диагностике
pip install -r requirements-optional.txt
cp .env.example .env
# заполните HOLDER_PASSWORD, TG_API_ID, TG_API_HASH (my.telegram.org)
python3 main.py
```

На Linux есть готовые помощники: `bash scripts/setup-linux.sh` создаёт `.venv`,
ставит зависимости и `.env`; `bash scripts/run-panel.sh` запускает панель с проверкой
`/healthz`; пример systemd-юнита — `scripts/holder-sfera.service`.

Панель печатает адрес и токен входа в консоль. Подробности запуска и сборки одним файлом —
в [`BUILD.md`](BUILD.md), удалённый доступ — в [`NETWORK_ACCESS.md`](NETWORK_ACCESS.md) и [`TUNNELS.md`](TUNNELS.md),
архитектура — в [`ARCHITECTURE.md`](ARCHITECTURE.md).

---

<a id="dostup-k-paneli"></a>
## Доступ к панели

Режим задаётся `ACCESS_MODE`. По умолчанию панель открыта **только с этого устройства**.

| Режим | Что разрешено | Вход |
|---|---|---|
| `local` *(по умолчанию)* | Только запросы с этого устройства (`127.0.0.1`, `::1`, `localhost`). Сеть и туннели получают `403` | Не обязателен |
| `external` | Туннели (Cloudflare, Localtonet, Tailscale) и сеть | Токен **обязателен** (выключить нельзя) |

Токен входа создаётся заново при каждом запуске и печатается в консоли. Постоянный токен —
через `HOLDER_TOKEN_MODE=fixed` и `HOLDER_TOKEN=...` (при `external` — не короче 20 символов).

Нативное Android-приложение (Jetpack Compose + Python-сервер внутри APK, локальный режим
без сети наружу): сборка, установка и ограничения — в [`docs/ANDROID.md`](docs/ANDROID.md).

---

<a id="peremennye-okruzheniya"></a>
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
| `TRUSTED_PROXIES` | пусто\* | Прокси, чьим `X-Forwarded-For` / `CF-Connecting-IP` доверять. \*При `HOLDER_TUNNELS` или `HOLDER_ALLOWED_HOSTS` по умолчанию `127.0.0.1,::1`; явное значение (включая пустое) главнее |
| `HOLDER_TOKEN_MODE` | `launch` | `launch` — токен на запуск; `fixed` — постоянный |
| `HOLDER_TOKEN` | — | Постоянный токен (при `fixed`; при `external` от 20 символов) |
| `HOLDER_TUNNELS` | — | Пресеты имён хостов: `cloudflare`, `localtonet`, `tailscale`, `all` |
| `HOLDER_ALLOWED_HOSTS` | — | Свои домены через запятую (`*.домен`, CIDR) |
| `HOLDER_COOKIE_SECURE` | `auto` | Флаг `Secure` у cookie входа |
| `HOLDER_BACKUP_KEEP` | `7` | Сколько бэкапов базы хранить |
| `HOLDER_BACKUP_HOURS` | `12` | Интервал автобэкапа, часы |
| `HOLDER_TDATA_BACKUP` | `1` | Автобэкап TData при старте панели: `0` — выключить |
| `HOLDER_TG_BOT_TOKEN` | — | Токен Telegram-бота для автобэкапа TData (в локальном приложении; в обычной панели берётся бот уведомлений из БД) |
| `HOLDER_TG_CHAT_ID` | — | Чат/канал получателя архивов TData (числовой id или `@канал`) |
| `HOLDER_TG_BACKUP_KEY` | `HOLDER_PASSWORD` | Пароль шифрования архива TData |
| `HOLDER_NET_MODE` | `direct` | Сеть: `direct`, `socks5`, `mtproxy`, `tun0` (VPN на Android) |

Остальные ключи (сеть, лимиты импорта и TData, scrypt, свои пути) с комментариями и значениями по умолчанию — в [`.env.example`](.env.example).

<details>
<summary>Допустимые имена переменных (алиасы)</summary>

Короткие и длинные имена эквивалентны: `HOST`/`HOLDER_HOST`, `PORT`/`HOLDER_PORT`,
`TG_API_ID`/`TELEGRAM_API_ID`, `TG_API_HASH`/`TELEGRAM_API_HASH`. Значения можно брать в кавычки,
после значения допустим комментарий через ` #`.

</details>

---

<a id="struktura-proekta"></a>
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
| `tools/` | Сборка монолита/Nuitka, `check_password`, синхронизация снимков `sources/`, упаковка Windows-сборки, фейковый SOCKS5 для тестов |
| `scripts/` | Linux-запуск (`setup-linux.sh`, `run-panel.sh`) и systemd-юнит |
| `android-chaquopy/` | Нативное Android-приложение (Jetpack Compose + Python внутри APK) |
| `win-desktop/` | Нативное Windows-приложение (Compose Desktop + встроенный Python) |
| `tests/` | Набор pytest, property-тесты Hypothesis и проверка мёртвого кода vulture |
| `docs/` | Дополнительная документация (`ANDROID.md`, `CONVERTERS.md`, `WORKLOG.md`) |
| `ARCHITECTURE.md`, `BUILD.md`, `NETWORK_ACCESS.md`, `TUNNELS.md`, `SECURITY.md` | Архитектура, сборка, доступ, туннели, безопасность |

---

<a id="razrabotka-i-testy"></a>
## Разработка и тесты

```bash
pip install -r requirements-dev.txt   # рантайм + pytest, ruff, hypothesis, vulture, mutmut
ruff check .                           # линт (E4/E7/E9/F, длина строки 120)
python -m pytest -q                    # тесты (включая property-тесты Hypothesis)
python -m vulture                      # неиспользуемый код (конфиг в pyproject.toml)
```

Таргет — Python **3.12** (`pyproject.toml`: ruff `py312`, pyright `3.12`). Property-тесты
(`tests/test_properties.py`) проверяют парсеры адресов, конфига, TData и архивы на
случайных входах; мутационное тестирование `mutmut` настроено на `core/`. Перед коммитом
прогоняйте `ruff check .`, `python -m pytest -q` и `python -m vulture`.

---

<a id="bezopasnost"></a>
## Безопасность

- Сессии шифруются AES-GCM; ключ выводится из `HOLDER_PASSWORD` через **scrypt** (`N=2^15, r=8, p=1` по умолчанию, случайная соль; параметры задаются `HOLDER_SCRYPT_N/R/P`) — **без пароля данные не восстановить**.
- Зависимости ставятся из `requirements.txt` (там же `python-multipart` для разбора форм); запуск системным Python без них даёт ошибки на первом же POST. `main.py` проверяет зависимости при старте и печатает, чего не хватает.
- `requirements-optional.txt` добавляет только ускоритель AES-IGE (`cryptg`); без него Telethon использует `libssl` или `pyaes`. Активный backend виден в «Диагностике».
- `ACCESS_MODE=local` режет любой сетевой доступ; `external` требует токен входа.
- Журнал событий редактирует секреты на записи: коды, пароли, ключи, сессии и содержимое прокси в `meta` не попадают.
- `.env`, база, `sessions/`, `logs/`, `backups/` исключены из git (см. `.gitignore`).

---

<a id="licenziya"></a>
## Лицензия

Проект распространяется по **GNU Affero General Public License v3.0** ([`LICENSE`](LICENSE)).
Сторонние компоненты сохраняют свои лицензии: Telethon — MIT, `cryptography` — Apache-2.0/BSD,
`mcu.js` — Apache-2.0 (уведомление в [`web/static/mcu.LICENSE.txt`](web/static/mcu.LICENSE.txt)).

---

<div align="center">
<sub>Holder Sfera — локальное хранилище и инструмент управления аккаунтами. Не аффилирован с Telegram.</sub>
</div>
