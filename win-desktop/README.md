# Holder Sfera — нативное приложение для Windows

Compose Desktop (JVM). Интерфейс полностью нативный, без WebView: тот же набор экранов,
что в Android-приложении, плюс рабочие возможности ПК.

## Как устроено

```
win-desktop/
  build.gradle.kts        Compose Desktop 1.7.3, Kotlin 2.0.21, JDK 21
  holder-helper.exe       родной помощник на Rust (см. rust/)
  rust/                   исходники помощника: SHA-256, обход хранилища, .zip-каталог
  src/main/kotlin/com/tufajd/holdersfera/
    Main.kt               окно, трей, стартовая анимация загрузки хранилища
    Backend.kt            запуск встроенного Python-ядра, сеть/синхронизация из трея
    App.kt                каркас: верхняя панель, меню «три точки», выдвижное меню слева
    Screens1..5.kt        экраны (обзор, аккаунты, папки, отправка, настройки, журнал, диагностика)
    Api.kt                клиент локального JSON API (loopback)
    Theme.kt              темы, оформление, палитры, FPS анимации фона
    Bgfx.kt               анимированный фон (Canvas)
    Ui.kt                 общие компоненты, цветовой круг, диалоги
    Platform.kt           Windows-слой: настройки (реестр), картинки, диалоги файлов, хранилище
    NativeHelper.kt       вызовы holder-helper.exe
    WindowChrome.kt       тёмный заголовок окна, скруглённые углы, Mica
```

Ядро — тот же Python-бэкенд проекта (`main.py`, `core/`, `web/`). Приложение поднимает его
на `127.0.0.1:<свободный порт>` в режиме «только этот компьютер» (`HOLDER_LOCAL_ONLY=1`,
`ACCESS_MODE=local`, `AUTH_ENABLED=false`) и общается с ним по `http(s)://127.0.0.1/...`
через `/api/native/*`. Никакого внешнего сетевого доступа у панели нет: наружу ходит только
Telethon.

## Хранилище

`C:\Users\<пользователь>\Documents\Holder Sfera` (переопределяется `HOLDER_ROOT`):

```
database/  sessions/  exports/  imports/  backups/  logs/  tmp/  avatars/  uploads/  custom_bg/
```

База создаётся пустой при первом запуске; данные переносятся импортом `.holder`
(Настройки → Данные → Импорт). Каталог установки и данные разнесены: обновление
приложения хранилище не задевает.

## Запуск из исходников

```powershell
# Python-ядро должно быть готово: .venv в корне проекта
cd win-desktop
$env:_JAVA_OPTIONS=$null
gradle --console=plain :run
```

Приложение само находит `python.exe`: `runtime\python\python.exe` рядом → `.venv` проекта →
`py -3`. Код панели ищется в `app\`, родительском каталоге, корне проекта.

## Сборка дистрибутива

```powershell
# 1. образ приложения (jpackage): build/compose/binaries/main/app/HolderSfera
gradle --console=plain :createDistributable

# 2. встроенный Python один раз:
#    python-3.13.14-embed-amd64.zip → win-desktop\dist-stage\panel\runtime\python
#    в python313._pth:  python313.zip / . / Lib\site-packages / ..\.. / import site
#    pip install --target win-desktop\dist-stage\panel\runtime\python\Lib\site-packages -r requirements.txt

# 3. переносимый комплект + архив: dist\HolderSfera-win и dist\HolderSfera-2.0.0-win-x64.zip
.\.venv\Scripts\python.exe -X utf8 tools\package_win.py
```

Готовый комплект `dist\HolderSfera-win`:

```
HolderSfera.exe          запуск (ярлык можно ставить вручную или через :packageMsi)
app\                     JAR-ы приложения и JRE-рантайм (jpackage)
panel\                   main.py, core\, web\, database\migrations\, .env
panel\runtime\python\    автономный Python 3.13 со всеми зависимостями
holder-helper.exe        Rust-помощник (необязателен)
```

`panel\.env` в сборке — копия `.env` проекта (там ключ хранилища и TG API), чтобы ядро
стартовало без запроса пароля. Каталог хранилища при этом задаётся отдельно:
`Documents\Holder Sfera`.

Исходники для передачи лежат в `sources\win` и `sources\android`
(обновляются: `tools\sync_sources.py`).

## Трей

Крестик прячет окно, синхронизация продолжается. Окно запоминает размер и место и
открывается там же. Правая кнопка по значку:

- Аккаунты, Настройки — открыть окно на нужном разделе;
- Синхронизировать сейчас;
- **Закрыть сеть** — ставит синхронизацию на паузу и блокирует сетевые действия в интерфейсе;
- Перезапустить ядро, Хранилище (открыть папку), Выход.

## Rust-помощник

`rust/` собирается без внешних crate'ов:

```powershell
$env:PATH = "C:\...\mingw64\bin;" + $env:PATH
cargo build --release --target x86_64-pc-windows-gnu
```

Команды: `hash <file>` (потоковый SHA-256), `du <dir>` (файлы/байты/каталоги),
`zipinfo <archive>` (записи центрального каталога). Используется для контрольных сумм
экспортов и размера хранилища; при отсутствии бинарника всё работает на JVM.
