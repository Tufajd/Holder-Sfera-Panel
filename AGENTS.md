# Holder Sfera — project rules

## What this is
Telegram account manager / panel: FastAPI + Telethon + encrypted SQLite.
This directory is the git checkout (`Tufajd/Holder-Sfera-Panel`, branch `main`). It originally ran on Termux/Android and must stay portable (Termux, Linux, Windows, macOS).

## Layout
- `main.py` — entrypoint; `core/` — business logic; `web/` — FastAPI app + Jinja templates (`web/templates/`).
- `database/` — `holder.db` (encrypted SQLite), migrations, avatars, uploads. **Do not edit or delete** the db, `backups/`, `exports/`, `sessions/` by hand.
- `tests/` — pytest suite; `tools/` — build/diagnostic helpers; `docs/` — architecture and worklog.
- `.env` holds secrets (`HOLDER_PASSWORD`, `TG_API_ID/HASH`, tokens). Never print or commit it.

## Run
```powershell
.\.venv\Scripts\python.exe main.py
```
Panel: `HOLDER_HOST:HOLDER_PORT` from `.env` (currently http://0.0.0.0:4433, `ACCESS_MODE=external`).

## Verify
```powershell
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\python.exe -m ruff check .
```
Run the suite before calling work done. Read the failure output, do not guess.

## Style
- Python 3.12 target, line length 120, ruff E4/E7/E9/F.
- Keep functions small; comments only where the code is not obvious.
- New UI text in Russian, matching existing templates.
- Preserve Windows/Linux compatibility in paths (`pathlib`, no hardcoded `/root`).
