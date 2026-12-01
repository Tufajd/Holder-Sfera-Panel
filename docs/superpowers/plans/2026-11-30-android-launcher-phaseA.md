# Android Launcher (Phase A) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Собрать на устройстве минимальный подписанный APK «Holder Sfera», который одной иконкой открывает панель в WebView, и скрипт запуска бэкенда.

**Architecture:** Тонкий Java-клиент (без AndroidX) — один `Activity` с `WebView` на `http://127.0.0.1:4433`; при недоступности бэкенда показывает экран retry с кнопкой «Запустить» (best-effort через `com.termux.RUN_COMMAND`) и «Обновить». Сборка на устройстве: `aapt2 → javac → d8 → zipalign → apksigner`. Python-ядро и веб-UI не меняются.

**Tech Stack:** Java 21 (`javac`), Android SDK build-tools (`aapt2`, `d8`, `zipalign`, `apksigner`), `android.jar`, `keytool`.

**Spec:** `docs/superpowers/specs/2026-11-30-android-launcher-phaseA-design.md`

## Global Constraints

- Пакет: `com.tufajd.holdersfera`. `versionCode 1`, `versionName "1.0"`.
- `minSdkVersion 24`, `targetSdkVersion 34`.
- Только `android.webkit.*` и `android.app.*` — **без AndroidX, без Compose, без Gradle**.
- URL бэкенда: `http://127.0.0.1:4433` (порт из `.env` пользователя; в коде — одна константа `BACKEND_URL`).
- `android:usesCleartextTraffic="true"` обязателен (localhost по http).
- Разрешение `android.permission.INTERNET`.
- Артефакты сборки (`build/`, `*.apk`, `*.keystore`) — в `.gitignore`, в git не коммитим.
- Никаких изменений в `core/`, `web/`, `main.py`.

## Review Focus

- **Бэкенд не поднят / стартует медленно** — приложение не должно показывать белый экран; нужен видимый экран retry с кнопкой.
- **Android блокирует cleartext** — без `usesCleartextTraffic` WebView молча не грузит `http://127.0.0.1`; манифест обязан это разрешать.
- **Termux:API не установлен / allow-external-apps выключен** — `RUN_COMMAND` ничего не делает; кнопка «Запустить» не должна вешать UI, а при отказе показывать инструкцию «запустите вручную».
- **Смена порта в `.env`** — приложение жёстко на 4433; расхождение = вечный retry. Значение порта в одном месте (`BACKEND_URL`) и отражено в README.
- **Поворот экрана / повторный запуск** — не должно быть лишних перезагрузок и дублей процесса; `configChanges` в манифесте.
- **Кнопка «Назад»** — внутри WebView идёт по истории, на корне — выход из приложения (не бесконечная навигация).

---

### Task 1: Тулчейн Android (d8 + android.jar) и smoke-сборка

**Files:**
- Create: `scripts/android/toolchain-check.sh`

**Interfaces:**
- Produces: окружение, где `D8`, `ANDROID_JAR`, `AAPT2`, `ZIPALIGN`, `APKSIGNER` доступны по известным путям (экспортируются скриптом).

- [ ] **Step 1: Поставить build-tools и получить android.jar**

```bash
apt-get install -y android-sdk-build-tools
# d8 обычно тут:
ls /usr/lib/android-sdk/build-tools/*/d8
```
Если `d8` нет в пакете — скачать build-tools или использовать `dx`-совместимый `d8` из пакета `d8`. Получить `android.jar` (platform, API 33):

```bash
mkdir -p /root/Holder/toolchain
# вариант A: пакет SDK
ls /usr/lib/android-sdk/platforms/*/android.jar
# вариант B: скачать platform jar
curl -fL -o /root/Holder/toolchain/android.jar \
  https://raw.githubusercontent.com/Sable/android-platforms/master/android-33/android.jar
```

- [ ] **Step 2: Написать `scripts/android/toolchain-check.sh`**

Скрипт находит `d8`, `aapt2`, `zipalign`, `apksigner`, `javac`, `android.jar` (ищет в `/usr/lib/android-sdk/platforms/*/android.jar` и `toolchain/android.jar`), печатает пути и падает с кодом 1, если чего-то нет. Экспортирует переменные `D8 AAPT2 ZIPALIGN APKSIGNER JAVAC ANDROID_JAR`.

- [ ] **Step 3: Проверить, что тулчейн собран**

Run: `bash scripts/android/toolchain-check.sh`
Expected: печатает 6 путей, exit 0.

- [ ] **Step 4: Commit**

```bash
git add scripts/android/toolchain-check.sh .gitignore
git commit -m "build(android): toolchain check for d8/android.jar"
```

---

### Task 2: Скрипт запуска бэкенда

**Files:**
- Create: `scripts/run-panel.sh`
- Modify: `.gitignore` (если нужно — `logs/panel.log`)

**Interfaces:**
- Produces: `scripts/run-panel.sh` — идемпотентный запуск панели на 4433.

- [ ] **Step 1: Написать `scripts/run-panel.sh`**

Поведение:
- `ROOT` = каталог репозитория; `cd "$ROOT"`.
- Если порт 4433 уже слушается (`curl -s -m 2 http://127.0.0.1:4433/healthz` успешен) — печатает `already running` и `exit 0`.
- Иначе: активирует `.venv` (`source .venv/bin/activate`), `export HOLDER_ROOT="$ROOT"`, запускает `python main.py` с логом в `logs/panel.log`, `exec`.
- `set -euo pipefail`.

- [ ] **Step 2: Проверить идемпотентность**

Run (при уже запущенной панели из прошлой сессии): `bash scripts/run-panel.sh`
Expected: `already running`, exit 0, дубль не стартует.

- [ ] **Step 3: Проверить запуск с нуля**

Run: остановить текущую панель, затем `bash scripts/run-panel.sh &`, подождать 5с, `curl -s http://127.0.0.1:4433/healthz`
Expected: `{"status":"ok",...}`.

- [ ] **Step 4: Commit**

```bash
git add scripts/run-panel.sh .gitignore
git commit -m "feat(android): idempotent backend runner script"
```

---

### Task 3: Android-приложение (исходники)

**Files:**
- Create: `android/AndroidManifest.xml`
- Create: `android/src/com/tufajd/holdersfera/MainActivity.java`
- Create: `android/res/values/strings.xml`
- Create: `android/res/mipmap-*/ic_launcher.png` (иконка, генерится Pillow)

**Interfaces:**
- Consumes: `BACKEND_URL = "http://127.0.0.1:4433"`.
- Produces: компилируемый `MainActivity` + манифест с launcher-активностью.

- [ ] **Step 1: Манифест `android/AndroidManifest.xml`**

`<manifest package="com.tufajd.holdersfera">`, `INTERNET`, `<application android:label="@string/app_name" android:icon="@mipmap/ic_launcher" android:usesCleartextTraffic="true" android:hardwareAccelerated="true">`, одна `activity .MainActivity` с `android:exported="true"`, `configChanges="orientation|screenSize|keyboardHidden"`, intent-filter `MAIN`/`LAUNCHER`.

- [ ] **Step 2: `MainActivity.java`**

Сигнатуры/структура (тело пишет реализатор):
- `private static final String BACKEND_URL = "http://127.0.0.1:4433";`
- `private WebView webView; private View status; private boolean loaded;`
- `onCreate`: `FrameLayout` = `WebView` + `LinearLayout status` (TextView «Панель не запущена» + Button «Запустить» + Button «Обновить»); `WebSettings`: `setJavaScriptEnabled(true)`, `setDomStorageEnabled(true)`; `WebViewClient`:
  - `onPageFinished` → `loaded=true`, скрыть `status`.
  - `onReceivedError` (основной фрейм) → показать `status`.
  - `shouldOverrideUrlLoading` → грузить внутри WebView (return false).
- `webView.loadUrl(BACKEND_URL)`.
- Кнопка «Обновить» → `status.hide(); webView.reload()`.
- Кнопка «Запустить» → `startTermux()`: `Intent("com.termux.RUN_COMMAND")`, extras `com.termux.RUN_COMMAND_PATH`=`/root/Holder/scripts/run-panel.sh`, `com.termux.RUN_COMMAND_BACKGROUND`=`true`; в `try/catch` — при `ActivityNotFoundException` показать `Toast` «Запустите панель вручную в Termux».
- `onBackPressed`: если `webView.canGoBack()` → `webView.goBack()`, иначе `super`.

- [ ] **Step 3: `res/values/strings.xml`**

`app_name` = `Holder Sfera`, строки для status/кнопок.

- [ ] **Step 4: Иконка**

Сгенерировать `ic_launcher.png` (Pillow, 48/72/96/144/192 px в `mipmap-mdpi..xxxhdpi`), простой знак «H» на тёмном фоне. Проверить: файлы существуют, размеры верные.

- [ ] **Step 5: Commit**

```bash
git add android/
git commit -m "feat(android): launcher activity, manifest, icon"
```

---

### Task 4: Скрипт сборки APK

**Files:**
- Create: `scripts/android/build-apk.sh`
- Modify: `.gitignore` (`android/build/`, `*.apk`, `*.keystore`, `android/gen/`)

**Interfaces:**
- Consumes: `scripts/android/toolchain-check.sh` (переменные тулчейна), `android/` (исходники).
- Produces: `android/build/holder-sfera.apk` (подписанный, zipaligned).

- [ ] **Step 1: Написать `scripts/android/build-apk.sh`**

Последовательность (точные команды):
1. `source scripts/android/toolchain-check.sh`.
2. `mkdir -p android/build/{gen,classes,dex}`.
3. `aapt2 compile --dir android/res -o android/build/res.zip`.
4. `aapt2 link -o android/build/base.apk -I "$ANDROID_JAR" --manifest android/AndroidManifest.xml --java android/build/gen --min-sdk-version 24 --target-sdk-version 34 android/build/res.zip`.
5. `javac -source 8 -target 8 -classpath "$ANDROID_JAR" -d android/build/classes android/build/gen/com/tufajd/holdersfera/R.java android/src/com/tufajd/holdersfera/MainActivity.java`.
6. `"$D8" --lib "$ANDROID_JAR" --min-api 24 --output android/build/dex $(find android/build/classes -name '*.class')`.
7. Добавить `classes.dex` в `base.apk`: `cd android/build && zip -q base.apk dex/classes.dex && cp dex/classes.dex classes.dex && zip -q base.apk classes.dex` (dex должен лежать в корне apk как `classes.dex`).
8. `zipalign -f 4 base.apk aligned.apk`.
9. Keystore: если нет `android/build/debug.keystore` — `keytool -genkeypair -keystore ... -alias androiddebugkey -storepass android -keypass android -keyalg RSA -keysize 2048 -validity 10000 -dname "CN=Android Debug,O=Android,C=US"`.
10. `apksigner sign --ks android/build/debug.keystore --ks-pass pass:android --key-pass pass:android --out android/build/holder-sfera.apk android/build/aligned.apk`.

- [ ] **Step 2: Собрать**

Run: `bash scripts/android/build-apk.sh`
Expected: `android/build/holder-sfera.apk` создан.

- [ ] **Step 3: Проверить APK**

```bash
aapt2 dump badging android/build/holder-sfera.apk | grep -E "package:|launchable-activity:|sdkVersion|targetSdkVersion"
apksigner verify android/build/holder-sfera.apk && echo SIGNED_OK
```
Expected: `package: name='com.tufajd.holdersfera'`, `launchable-activity: name='com.tufajd.holdersfera.MainActivity'`, `SIGNED_OK`.

- [ ] **Step 4: Commit**

```bash
git add scripts/android/build-apk.sh .gitignore
git commit -m "build(android): apk build script (aapt2/javac/d8/apksigner)"
```

---

### Task 5: Установка, дымовой тест, документация

**Files:**
- Create: `docs/ANDROID.md`
- Modify: `README.md` (ссылка на `docs/ANDROID.md`)

- [ ] **Step 1: `docs/ANDROID.md`**

Содержит: как собрать (`bash scripts/android/build-apk.sh`), как поставить APK (открыть файл на телефоне / `adb install`), как запускать бэкенд (`scripts/run-panel.sh` или вручную в Termux), порт 4433, что кнопка «Запустить» требует Termux:API + `allow-external-apps`, как включить автозапуск (Termux:Boot, опционально).

- [ ] **Step 2: Дымовой чек-лист (ручной, на устройстве)**

- Установить APK, открыть иконку «Holder Sfera».
- При поднятом бэкенде — панель грузится, вход по токену работает.
- Остановить бэкенд, открыть приложение → экран retry; кнопка «Обновить» не виснет; «Запустить» либо поднимает панель, либо даёт понятную подсказку.
- Кнопка «Назад» ведёт по истории WebView, на корне закрывает приложение.

- [ ] **Step 3: Commit**

```bash
git add docs/ANDROID.md README.md
git commit -m "docs(android): build, install and smoke test"
```

---

## Self-Review

- **Spec coverage:** лаунчер-APK (T3,T4), живучесть/идемпотентность бэкенда (T2), тулчейн (T1), установка/доки (T5), опциональный автозапуск (T5). Покрыто.
- **Step scan:** каждый шаг даёт одну проверяемую вещь; тела не переписаны целиком, кроме точных команд сборки.
- **Type consistency:** `BACKEND_URL` и порт 4433 — в T2 (скрипт), T3 (константа), T5 (доки) совпадают; `MainActivity`/пакет `com.tufajd.holdersfera` — везде одинаково.
- **Review Focus:** retry-экран, cleartext, Termux-отсутствие, порт, поворот, back — закреплены в T3/T4/T5 (build-проверки + ручной чек-лист).
- **Proportion:** план соразмерен небольшому изменению.
