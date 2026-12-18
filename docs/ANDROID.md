# Android-приложение «Holder Sfera» (нативное, Jetpack Compose)

English version: [ANDROID.en.md](ANDROID.en.md).

Одно приложение `com.tufajd.holdersfera`: внутри APK живёт Python-бэкенд (Chaquopy 17.2,
Python 3.13, `arm64-v8a`) и нативный интерфейс на Jetpack Compose. Веб-панель в приложении
не используется — она осталась для компьютера/Termux.

## Что внутри

- **Сервер внутри APK.** `Backend.java` распаковывает `main.py`, `core/`, `web/`, `database/migrations/`
  в `filesDir/holder-app`, поднимает Chaquopy и вызывает `bootstrap.start(...)`.
  Uvicorn слушает только `127.0.0.1:4433`. Данные лежат в `/sdcard/Sfera Panel`
  (каталог можно изменить в `SharedPreferences("holder")`, ключ `data_root`).
  Раскладка создаётся автоматически: `Database/` (`holder.db`, `avatars/`, `backups/`,
  `sessions/`), `Files/` (`Panel/`, `Accounts/tdata/`, `Accounts/telethon/`,
  `Accounts/convertor/`, `Logs/`, `Diagnostics/`), `Settings/` (`.env`) и служебное —
  в `.runtime/` (`logs/`, `tmp/`, `imports/`). Старое `/sdcard/holder` один раз переносится
  в новую раскладку; старый `.env` из корня данных или `/sdcard/holder` переносится в `Settings/.env`.
- **Мастер первого запуска.** Пока `Settings/.env` нет, вместо сервера открывается экран
  настройки: обязательные поля (`HOLDER_PASSWORD`, `TG_API_ID`, `TG_API_HASH`) отмечены
  звёздочкой, остальные можно пропустить. Неверные значения подсвечиваются красным и не
  дают продолжить; после «Сохранить и запустить» полный `.env` пишется в
  `<корень данных>/Settings/.env` и поднимается встроенный сервер. При следующих запусках
  мастер не показывается; `.env` можно править вручную и перезапускать приложение.
- **Секреты в `.env`.** Поля `HOLDER_PASSWORD`, `TG_API_HASH`, `HOLDER_TOKEN`,
  `HOLDER_TG_BOT_TOKEN` и `HOLDER_TG_BACKUP_KEY` в `Settings/.env` хранятся зашифрованными
  (`enc:v1:…`, AES-256-GCM ключом Android Keystore в приватном хранилище приложения).
  `Backend.java` расшифровывает их перед запуском и передаёт Python через окружение
  (`bootstrap.py`), поэтому другие приложения с доступом к общей памяти видят только
  шифротекст. При ручной правке этих полей можно вписать открытый текст — при следующем
  запуске приложение зашифрует его на месте. Если данные приложения очищены или приложение
  переустановлено, ключ теряется: зашифрованные значения не расшифровать, и секретные поля
  нужно вписать в `.env` заново (пароль хранилища при этом должен совпадать с прежним,
  иначе база не откроется). `Secrets.java` — шифрование, `EnvSetup.secretsForPython` — разбор.
- **Локальный режим.** `bootstrap.py` выставляет `HOLDER_LOCAL_ONLY=1`, `ACCESS_MODE=local`,
  `AUTH_ENABLED=false` и `HOLDER_LOCAL_SECRET`. В этом режиме вырезано всё сетевое, кроме
  подключения к Telegram: нет входа по токену, гостей, внешнего доступа, устройств панели,
  туннелей, Telegram-бота уведомлений и каналов (webhook/ntfy/Gotify), конвертеров/Core Hub,
  загрузки обоев по URL. Автобэкап TData работает: токен и чат он берёт из
  `HOLDER_TG_BOT_TOKEN` / `HOLDER_TG_CHAT_ID` в `Settings/.env`, а архив шифрует
  `HOLDER_TG_BACKUP_KEY` (пусто — `HOLDER_PASSWORD`). Режим сети (direct / tun0 / MTProxy / SOCKS5), прокси аккаунтов,
  синхронизация и проверка соединения с Telegram остаются.
- **API для Compose.** `web/routes/native.py` — JSON-эндпоинты `/api/native/*`. Каждый запрос
  обязан нести заголовок `X-Holder-Native: 1`, а при заданном `HOLDER_LOCAL_SECRET` — ещё и
  `X-Holder-Secret` (случайный секрет из приватных prefs приложения; без него любой локальный
  процесс получал бы 403 на всех маршрутах, включая `/healthz`). Тесты — `tests/test_native_api.py`.
- **Интерфейс (1:1 с вебом).**
  - Каркас: `App.kt` — верхняя шапка с логотипом и ролью, нижняя панель вкладок на телефоне
    (Обзор, Аккаунты, Папки, Отправка, Ещё), верхние вкладки на широких экранах, шторка «Ещё»
    (Настройки, Журнал, Диагностика, Профили устройств).
  - Экраны: `Screens1.kt` — Обзор (плитки, тепловая карта, «Требуют внимания», события, кнопки
    синхронизации), Аккаунты (поиск, фильтры, сохранённые виды, таблица/карточки, массовый перенос,
    диалог экспорта Telethon/TData), Добавление аккаунта (номер, импорт Telethon-строки/файла, TData).
    `Screens2.kt` — карточка аккаунта (состояние, @SpamBot, код/пароль 2FA, синхронизация, профиль
    устройства, меню ⋮), редактирование (Отображение, Прокси, Дата регистрации, Папки, Сессии,
    Экспорт, Удаление), Полные данные (Auth Key HEX, DC ID, пара, Session String, скрытие/копирование,
    `.session`). `Screens3.kt` — Папки (дерево, аккаунты, правка/удаление), Отправка (аккаунт,
    получатель, формат, текст, файл, последние отправки), Журнал (фильтры, CSV/JSON, таблица).
    `Screens4.kt` — Настройки: Оформление (темы, анимированные темы, палитра из цвета, своя тема,
    матовость, облегчённый режим), Сеть, Синхронизация, Данные (перенос `.holder`, пакет Telethon,
    хранение, лимиты, обслуживание). `Screens5.kt` — Диагностика (6 вкладок), Профили устройств.
  - Оформление: `Theme.kt` — 10 статических + 7 анимированных тем, Material-палитра из цвета,
    своя тема (фон/панели/акцент, эффект, сила, скорость, углы, масштаб, картинка и её подгонка),
    матовость панелей. Всё хранится в `SharedPreferences("holder_ui")`.
  - Фон: `Bgfx.kt` — Compose Canvas-движок эффектов (aurora, waves, stars, grid, embers, rain,
    snow, matrix, sakura, fireflies, meteor, bubbles, nebula; картинка в режимах zoom/scaled/
    stretched/centered/wallpaper). В облегчённом режиме рисуется статичный кадр.
  - Компоненты: `Ui.kt` — стеклянные карточки, кнопки, поля, свои выпадающие списки, переключатели,
    сегменты, бейджи, диалоги/шторки, тосты, выбор файла. Длинные списки рендерятся лениво
    с общим `LazyListState`.
  - Сохранение и порядок: сериализация моделей (`kotlinx.serialization`) в `LocalModels.kt` для
    сохранённых видов и настроек; `sh.calvin.reorderable` — перетаскивание профилей устройств
    в списке (`Screens5.kt`); `cloudy` — размытые/матовые подложки стеклянных панелей.
  - Ввод/вывод: `Api.kt` — HTTP-клиент к loopback (`HttpURLConnection`), multipart-загрузка,
    скачивание в Downloads, кэш аватаров, форматирование времени.
  - `MainActivity.kt` — запуск сервера (сплэш, экран разрешения памяти, ошибка и повтор),
    биометрическая блокировка (если включена в prefs), приём файлов через «Поделиться» в `imports`
    (только `content://`/`file://`, подтверждение, лимит 200 МБ с удалением недописанного файла).
- **Манифест.** `allowBackup=false`, `dataExtractionRules` (без облачного бэкапа и переноса),
  `networkSecurityConfig`: cleartext разрешён только для `127.0.0.1`/`localhost`, глобальный
  `usesCleartextTraffic` убран.
- **Служба.** `HolderService` — foreground-служба, держит сервер живым, уведомления о событиях.
- **Меню «Ещё»** на телефоне и вкладки на широком экране открывают Журнал, Диагностику и
  Профили устройств; в вебе «Эксперт» (конвертеры) вырезан как сетевой.

## Сборка

Нужны: JDK 17+, Android SDK (platform 34, build-tools 34.0.0), Gradle 8.9+ (проверено на 9.2.1), Python 3.13
(Chaquopy использует его для установки pip-пакетов). Пути к SDK и Python — в
`android-chaquopy/local.properties`:

```properties
sdk.dir=C\:/Android
python.dir=C\:/Users/<user>/AppData/Local/Programs/Python/Python313/python.exe
```

Либо `-Pholder.buildPython=...` в командной строке. Сборка:

```bash
cd android-chaquopy
gradle :app:assembleDebug        # debug APK (подпись из ~/.holder-sfera/signing.properties; ключи в репо не хранятся)
gradle :app:assembleRelease      # release APK (R8)
```

Подпись берётся из переменных окружения `HOLDER_STORE_FILE`, `HOLDER_STORE_PASSWORD`,
`HOLDER_KEY_ALIAS`, `HOLDER_KEY_PASSWORD` или из `~/.holder-sfera/signing.properties`.

APK: `android-chaquopy/app/build/outputs/apk/debug/app-debug.apk`.

## Установка и запуск

- Установить APK, открыть «Holder Sfera», выдать «Доступ ко всем файлам» (для `/sdcard/Sfera Panel`)
  и разрешение на уведомления.
- При первом запуске приложение само попросит заполнить `.env` (обязательные поля —
  `HOLDER_PASSWORD`, `TG_API_ID`, `TG_API_HASH`). Заполненный файл сохраняется в
  `/sdcard/Sfera Panel/Settings/.env`; его можно править вручную (после правки — перезапуск).
  Секретные поля хранятся зашифрованными (см. «Секреты в `.env`»).
  Вход по токену и внешний доступ в приложении не нужны и принудительно выключены.
- Старый `/sdcard/Sfera Panel/.env` или `/sdcard/holder/.env` при наличии переносится
  в `Settings/.env` автоматически, мастер тогда не показывается.
- Данные из прошлой версии (база, сессии, аватары) подхватываются из того же каталога.
- Если ядро не поднялось, причина пишется в `/sdcard/Sfera Panel/.runtime/logs/boot-error.txt`
  и показывается на экране запуска.

## Ограничения

- Только `arm64-v8a` (Chaquopy 17.2 + Python 3.13).
- Core Hub / OpenTele2 и конвертеры TGConvertor в интерфейс не входят; экспорт — Telethon-пакет
  и TData Holder Native.
- При смене `HOLDER_PORT` или путей (`HOLDER_DB`, `HOLDER_LOG_DIR` и др.) в `Settings/.env`
  приложение всё равно поднимает сервер на порту из prefs (`holder.port`, по умолчанию 4433)
  и в раскладке `/sdcard/Sfera Panel`: `bootstrap.py` задаёт эти переменные при старте.
- Анимированный фон в release по умолчанию ограничен 30 fps (в debug — 60), вне фокуса — 1 fps.
