# Журнал работ

## 2026-11-30 — этап B (Chaquopy), старт

**Контекст.** Этап A (тонкий WebView-лаунчер) слит в `main`. Дальше — самодостаточный APK с Python внутри.

**Скиллы.** Прочитал `impeccable` и `stop-slop`.
- `stop-slop` — применяю к этому журналу и к докам этапа B. Код не трогает.
- `impeccable` — про UI. Для упаковки не нужен, применю, если дойдём до нативных экранов (сплэш, ошибки).

**Окружение.**
- Java 21, интернет есть, свободно 57 ГБ.
- Gradle нет, NDK нет. Android SDK: только platform android-23 и build-tools 29.
- Chaquopy 17.2.0 поддерживает Python 3.10–3.15. Для 3.12 только 64-bit (`arm64-v8a`).
- NDK для Chaquopy не нужен: нативные библиотеки уже предсобраны.
- Готового колеса `cryptography>=43` под cp312 в старом зеркале `chaquo.com/pypi-13.1` нет (там cp38). Сборка `cryptography` — главный риск этапа.

**Решение.** Собирать в GitHub Actions: там есть Android SDK, Gradle и Python 3.12. Локальная сборка потребует поставить Gradle и компоненты SDK (около 1 ГБ), держу как запасной путь.

**Шаг 1 — спайк.** Отдельный проект `android-chaquopy/` (Gradle + Chaquopy 17.2, Python 3.12, arm64-v8a) с тривиальным приложением. Оно ставит и импортирует `cryptography`, `fastapi`, `uvicorn`, `telethon`. CI собирает debug-APK. Цель — доказать, что `cryptography` ставится, до переноса бэкенда.

**Дальше.** Если спайк зелёный: перенести бэкенд в `src/main/python`, поднять uvicorn в фоновом потоке, WebView на `127.0.0.1:4433`, данные в `os.environ["HOME"]`. Если `cryptography` не ставится: развилка — чистый Python для AES-GCM или другой способ упаковки.

### Результат спайка — зелёный

Три итерации CI:
1. `setup-android@v3` падал на интерактивных лицензиях. Убрал, принимаю лицензии предустановленным `sdkmanager`, ставлю `platforms;android-34` и `build-tools;34.0.0`.
2. `cryptography>=43` не резолвился: зеркало Chaquopy (`chaquo.com/pypi-13.1`) даёт максимум **42.0.8** под cp312/arm64. В коде нужны только `AESGCM`, `Scrypt`, `InvalidTag` — все есть в 42.0.8. Закрепил `==42.0.8`.
3. `telethon` тянет `pyaes`, у которого на PyPI только sdist, а зеркало его не содержит (Chaquopy ставит только колёса). Собрал `pyaes-1.6.1-py3-none-any.whl` и подложил в `app/wheels/`, `install("wheels/...")`.

Итог сборки: debug-APK **28 МБ**, только `arm64-v8a`. Внутри:
- `lib/arm64-v8a/libpython3.12.so`, `libchaquopy_java.so`, sqlite, ssl;
- `assets/chaquopy/requirements-common.imy`: `cryptography` с нативным `hazmat/bindings/_rust.so`, плюс `pyaes`, `telethon`, `fastapi`, `uvicorn`, `rsa`.

Главный риск этапа B снят: нативная `cryptography` собирается и упаковывается под Android.

**Следующий шаг.** Интегрировать настоящий бэкенд: код в `src/main/python`, данные в `filesDir`, uvicorn в фоновом потоке, WebView на `127.0.0.1:4433`. Отдельно решить доступ к `web/templates` и `web/static` (в APK они в assets, не на диске): распаковывать в `filesDir` при первом запуске либо грузить через ресурсы пакета.

### Интеграция бэкенда (в работе)

Данные — `/sdcard/holder` (его выбор). `.env` уже лежит там (скопирован из репозитория).

Устройство:
- Gradle-задача `stageBackend` копирует `main.py`, `core/`, `web/`, `database/migrations/` в assets `holder-app/`.
- `MainActivity` при первом запуске распаковывает их в `filesDir/holder-app`, проверяет доступ к памяти (`MANAGE_EXTERNAL_STORAGE`), поднимает Python и `bootstrap.start(...)`.
- `bootstrap.py` задаёт `HOME`, `HOLDER_BASE_DIR`, `HOLDER_ROOT=/sdcard/holder`, кладёт каталог кода в `sys.path`, запускает `main.main()` (uvicorn) в фоновом потоке.
- WebView ждёт ответа `127.0.0.1:4433` и открывает панель.
- Шаблоны и статика работают: `WEB_DIR` указывает на реальные файлы в распакованном каталоге.
- Конвертеры (`TGConvertor`) идут через подпроцесс и на Android недоступны — не блокируют старт.

Ограничения: нужен «Доступ ко всем файлам» для `/sdcard/holder`; пакет `com.tufajd.holdersfera` совпадает с фазой A, поэтому перед установкой B фазу A надо удалить (другая подпись).

### Сборка и предпроверка (готово)

- CI собрал debug-APK (29 МБ), внутри: `assets/holder-app/` (main.py, core/, web/templates+static, database/migrations) и `app.imy` с `bootstrap.pyc`.
- Манифест: `com.tufajd.holdersfera`, versionCode 2, `MANAGE_EXTERNAL_STORAGE` + legacy-чтение/запись.
- Локальный smoke-тест того же кода с `/sdcard/holder/.env`: сервер поднимается, миграции создают БД, `/` → 303, `/login` → 200.
- `uvicorn 0.55.0` (ровно как в Chaquopy) успешно работает в фоновом потоке — сигналы не роняют.
- `fcntl` присутствует в stdlib Chaquopy — ProcessLock рабочий.

APK положен в `/sdcard/Download/holder-sfera-b2.apk`.

Осталось: установить на устройство (сначала удалить фазу A — другая подпись), выдать «Доступ ко всем файлам», открыть. Проверка на железе — за ним.
