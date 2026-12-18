# Single-file build and deployment

Russian version: [BUILD.md](BUILD.md).

## Monolith holder.py (Termux, Linux, Windows)

```bash
python tools/build_monolith.py          # produces holder.py
python holder.py                        # run
python holder.py --check                # verify dependencies
python holder.py --install              # install missing dependencies and run
```

The monolith bundles the code, templates, styles, fonts and migrations. Only `.env` and the data directories (`database`, `sessions`, `exports`, `imports`, `logs`, `tmp`, `backups`) stay outside; they are created next to `holder.py`. The code is unpacked into `.app/<version>/`, and the old version is removed on upgrade. Python 3.10+ and the packages from `requirements.txt` are required.

## Nuitka binary

Built on the platform where it will run. For ARM64 Termux:

```bash
pkg install python clang patchelf ccache binutils
pip install -r requirements-build.txt
python tools/build_nuitka.py
```

The result is `build/holder`. `.env` and the data directories go next to the binary. The build takes a lot of time and memory in Termux. Before distributing, run the binary and open `/login`.

## Linux launch and service

```bash
bash scripts/setup-linux.sh               # .venv, requirements.txt, .env from the example
WITH_CRYPTG=1 bash scripts/setup-linux.sh # optional: AES-IGE speedup (cryptg)
bash scripts/run-panel.sh                 # start, waits for /healthz, log in logs/panel.log
```

For autostart, copy `scripts/holder-sfera.service` to `/etc/systemd/system/`, adjust `WorkingDirectory` and `ExecStart` to your path, then run `systemctl enable --now holder-sfera`. The port comes from `HOLDER_PORT` in `.env` (default `8081`).

## Development and checks

```bash
pip install -r requirements-dev.txt
ruff check .
python -m pytest -q
python -m vulture
python -m mutmut run                      # mutations over core/ (slow)
```

CI workflow `.github/workflows/quality.yml` runs ruff, vulture and pytest on Linux. Native app source snapshots (`sources/win`, `sources/android`) are refreshed with `python tools/sync_sources.py`; the Windows bundle is packaged with `python tools/package_win.py`.
