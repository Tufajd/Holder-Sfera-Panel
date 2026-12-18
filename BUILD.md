# Сборка и запуск одним файлом

English version: [BUILD.en.md](BUILD.en.md).

## Монолит holder.py (Termux, Linux, Windows)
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
    pip install -r requirements-build.txt
    python tools/build_nuitka.py
Результат в `build/holder`. `.env` и данные кладутся рядом с бинарником.
Сборка в Termux занимает много времени и памяти. Перед раздачей запустите бинарник и откройте /login.

## Linux-запуск и сервис

    bash scripts/setup-linux.sh              # .venv, requirements.txt, .env из примера
    WITH_CRYPTG=1 bash scripts/setup-linux.sh # опционально: ускорение AES-IGE (cryptg)
    bash scripts/run-panel.sh                # запуск с проверкой /healthz, лог в logs/panel.log

Для автозапуска скопируйте `scripts/holder-sfera.service` в `/etc/systemd/system/`,
поправьте `WorkingDirectory`/`ExecStart` под свой путь и выполните
`systemctl enable --now holder-sfera`. Порт берётся из `HOLDER_PORT` в `.env`
(по умолчанию `8081`).

## Разработка и проверки

    pip install -r requirements-dev.txt
    ruff check .
    python -m pytest -q
    python -m vulture
    python -m mutmut run                    # мутации по core/ (долго)

CI-воркфлоу `.github/workflows/quality.yml` гоняет ruff, vulture и pytest на Linux.
Снимки исходников нативных приложений (`sources/win`, `sources/android`) обновляются
командой `python tools/sync_sources.py`; Windows-комплект собирает `python tools/package_win.py`.
