# Android-приложение «Holder Sfera» (этап A)

Тонкий лаунчер: одна иконка открывает панель в `WebView` на `http://127.0.0.1:4433`.
Сам Python-бэкенд по-прежнему живёт в Termux и запускается отдельно (вручную или автозапуском).

## Что внутри

- Пакет `com.tufajd.holdersfera`, `minSdk 24`, `targetSdk 34`, без AndroidX.
- `WebView` грузит `http://127.0.0.1:4433` (порт задан константой `BACKEND_URL` в
  `android/src/com/tufajd/holdersfera/MainActivity.java`).
- Если бэкенд не отвечает — экран «Панель не запущена» с кнопками **Обновить** и **Запустить**.
- **Запустить** шлёт `com.termux.RUN_COMMAND` в Termux:API (best-effort): запускает
  `scripts/run-panel.sh` через `$PREFIX/bin/bash` Termux'а. Работает, только если установлен
  Termux:API, выдано разрешение `com.termux.permission.RUN_COMMAND`, включён `allow-external-apps`,
  а скрипт виден Termux'у по пути `/root/Holder/scripts/run-panel.sh`. Если Termux видит проект
  по другому пути — поправьте `PROJECT_DIR`/`RUN_SCRIPT` в `MainActivity.java` и пересоберите.
  При любой ошибке показывается подсказка «запустите вручную».
- Кнопка «Назад» ходит по истории WebView, на корне закрывает приложение.
- Импорт файлов (`<input type=file>`) открывает системный выбор файла (WebChromeClient).
- Экспорт (журнал CSV/JSON, архивы, диагностика) скачивается в папку Downloads через
  DownloadManager с куками сессии — так же, как в браузере.

## Собрать APK

На устройстве (в этом окружении), из корня проекта:

```bash
bash scripts/android/build-apk.sh
```

Требуется тулчейн: `javac`, `aapt2`, `zipalign`, `apksigner`, `zip`, `keytool`, а также
`android.jar` и `r8.jar` в `toolchain/`. Проверить всё разом:

```bash
bash scripts/android/toolchain-check.sh
```

Результат: `android/build/holder-sfera.apk` (подписан debug-ключом `android/debug.keystore`,
создаётся автоматически при первой сборке).

## Установить

- Открыть `android/build/holder-sfera.apk` на телефоне и разрешить установку из этого источника, **или**
- `adb install -r android/build/holder-sfera.apk`.

## Запустить бэкенд

Вручную в Termux (как обычно):

```bash
cd /path/to/Holder
python main.py
```

Либо идемпотентным скриптом (не стартует второй экземпляр, если панель уже на 4433):

```bash
bash scripts/run-panel.sh
```

Скрипт выставляет `HOLDER_ROOT` в корень проекта и пишет лог в `logs/panel.log`.

## Автозапуск (опционально)

Автозапуск не обязателен. Если нужен — поставьте Termux:Boot и положите в
`~/.termux/boot/` короткий скрипт:

```bash
#!/data/data/com.termux/files/usr/bin/sh
termux-wake-lock
bash /path/to/Holder/scripts/run-panel.sh &
```

`termux-wake-lock` (из Termux:API) не даёт Android усыпить процесс.

## Дымовой тест

- [ ] Установить APK, открыть иконку «Holder Sfera».
- [ ] При запущенном бэкенде панель грузится, вход по токену работает.
- [ ] Остановить бэкенд, открыть приложение → экран «Панель не запущена».
- [ ] Кнопка **Обновить** не виснет; **Запустить** либо поднимает панель, либо даёт подсказку.
- [ ] «Назад» ведёт по истории WebView, на корне закрывает приложение.

## Известные ограничения

- Порт `4433` зашит в приложение. Если меняете `HOLDER_PORT`, поправьте `BACKEND_URL` и
  пересоберите APK.
- Кнопка **Запустить** зависит от того, по какому пути Termux видит проект; при другом
  расположении поправьте `RUN_SCRIPT` в `MainActivity.java` и пересоберите.
- Самодостаточный APK (Python внутри, без Termux) — следующий этап (B), здесь не реализован.
