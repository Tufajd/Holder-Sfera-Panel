# Сборка и запуск одним файлом

## Монолит holder.py (Termux, Linux, macOS, Windows)
    python tools/build_monolith.py          # получится holder.py
    python holder.py                        # запуск
    python holder.py --check                # проверка зависимостей
    python holder.py --install              # доустановить зависимости и запустить

Внутри монолита код, шаблоны, стили, шрифты и миграции. Снаружи остаются `.env` и каталоги данных
(database, sessions, exports, imports, logs, tmp, backups): они создаются рядом с `holder.py`.
Код распаковывается в `.app/<версия>/`, при обновлении старая версия удаляется.
Нужен Python 3.10+ и пакеты из `requirements.txt`.

## Бинарник Nuitka
Собирается на той платформе, где будет работать. Для ARM64 Termux:
    pkg install python clang patchelf ccache binutils
    pip install -r requirements.txt nuitka ordered-set zstandard
    python tools/build_nuitka.py
Результат в `build/holder`. `.env` и данные кладутся рядом с бинарником.
Сборка в Termux занимает много времени и памяти. Перед раздачей запустите бинарник и откройте /login.
