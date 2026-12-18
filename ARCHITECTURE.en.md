# Holder Sfera architecture

This document describes how the project is assembled: how it starts, which layers it has and where each module lives. User-facing usage is in [README.md](README.md); the Russian version of this file is [ARCHITECTURE.md](ARCHITECTURE.md).

## Stack

| Layer | Components |
|---|---|
| Backend | Python 3.12, FastAPI, Uvicorn, Jinja2 |
| Telegram | Telethon 1.45, `python-socks`, MTProxy |
| Storage | SQLite in WAL mode with foreign keys, migrations from `database/migrations/` |
| Encryption | `cryptography` for scrypt key derivation and AES-GCM; Telethon uses `cryptg`, `libssl` or `pyaes` |
| Logs | stdlib `logging` + `structlog`, JSON files with daily rotation |
| Frontend | Plain JS/CSS with no bundler; SSE for live updates |
| Android | Kotlin, Jetpack Compose, Chaquopy 3.13 (`arm64-v8a`) |
| Windows | Kotlin, Compose Desktop, embedded Python 3.13, Rust helper |
| Checks | pytest, Hypothesis, ruff, vulture, mutmut |

## Startup

```text
python main.py
  ├─ _app_base()             # HOLDER_BASE_DIR, binary directory or project root
  ├─ load_env(.env)          # KEY=VALUE with quotes and inline comments
  ├─ settings_from_env()     # validates values → Settings
  ├─ ensure_layout()         # database/, sessions/, exports/, imports/, logs/, tmp/, backups/
  ├─ build_core(settings)    # Database, migrations, Vault, services, worker
  └─ create_app(...)         # FastAPI, AppDeps, routers
       └─ uvicorn.run(host, port)
```

- `HOLDER_TOKEN_MODE=launch` creates a fresh login token on every start; `fixed` takes it from `HOLDER_TOKEN`.
- `ACCESS_MODE=external` refuses to start when `AUTH_ENABLED` is off.
- On shutdown `shutdown(core)` stops the worker, the notification bot and background tasks, then writes the database hash.

## Request flow

```text
Browser ──HTTP──► middleware (Host, Origin, CSRF, body limit, session, permissions)
                       ▼
                  web/routes/* ──► core/* ──► SQLite
                       │            │
                       │            ├─ Worker ──► Sync / Send / SpamBot / ...
                       │            │               └─ AccountJob ──► TelethonPort ──► Telegram
                       │            └─ events.log_event ──► logs
                       ▼
                  HTML / JSON / SSE / files
```

The local mobile and desktop apps do not load the browser pages. They call `web/routes/native.py` (`/api/native/*`) over loopback, and every request must carry `X-Holder-Native: 1`. If `HOLDER_LOCAL_SECRET` is set, the request must also carry `X-Holder-Secret`.

## Directories

| Path | Purpose |
|---|---|
| `main.py` | Entry point |
| `core/` | Domain logic: config, database, crypto, accounts, folders, jobs, import/export, networking, diagnostics |
| `core/converters/` | External converter adapters and their isolated environments |
| `web/` | HTTP layer: `app.py`, `access.py`, `security.py`, `policy.py`, `deps.py`, `uploads.py` |
| `web/routes/` | Routes grouped by area: accounts, folders, sending, settings, import, export, TData, devices, diagnostics, native API |
| `web/templates/`, `web/static/` | Jinja2 templates, styles, scripts, fonts |
| `database/migrations/` | SQL migrations 001–017 |
| `tools/` | Monolith and Nuitka builds, Windows packaging, password check, `sources/` sync |
| `android-chaquopy/` | Android app and Core Hub module |
| `win-desktop/` | Windows app and Rust helper |
| `tests/` | pytest suite and Hypothesis property tests |

## Core modules

- **Config and database.** `config.py` reads the environment and aliases (`HOST`, `PORT`, `TELEGRAM_API_ID/HASH`, `AUTH_SECRET`) and returns `Settings`. `db.py` opens SQLite, applies migrations and wraps transactions.
- **Storage.** `crypto.py` derives the key from `HOLDER_PASSWORD` with scrypt; salt and verifier are kept in `settings`. Session records are bound to `account_id` through AES-GCM AAD, proxy secrets to `proxy_id`.
- **Accounts.** `accounts.py` keeps the states `NEW → AWAIT_CODE → AWAIT_PASSWORD → READY` plus `ERROR` and `CANCELLED`. `auth_fsm.py` drives sign-in; `telethon_import.py` and `tdata_import.py` import ready-made sessions.
- **TData.** `tdata_read.py`, `tdata_write.py`, `tdata_preview.py` and `tdata_autobackup.py` read, write and preview `tdata` without external tools, lower the TDF file version on export and send the account skeleton to a bot.
- **Jobs.** `jobs.py` stores the queue in the `jobs` table, `worker.py` runs handlers, and `account_job.py` is the base class for tasks that need an account session.
- **Sync and actions.** `sync.py` refreshes profiles; `avatars.py` fetches photos and registration dates; `spambot.py` and `codes.py` check `@SpamBot` status and read login codes from `777000`; `send.py` sends text and files; `sessions.py` manages active sessions.
- **Network.** `network.py` defines the `direct`, `tun0`, `socks5` and `mtproxy` modes; `network_service.py` applies them; `preflight.py` and `netdiag.py` test connectivity; `account_proxies.py` and `proxy_health.py` assign per-account proxies and fail over.
- **Data and maintenance.** `portability.py` builds and merges `.holder` archives, `backup.py` copies the database, `integrity.py` compares the file hash at startup, `maintenance.py` checkpoints, vacuums and prunes the database, `metrics.py` aggregates daily figures, `problems.py` collects active problems.
- **Notifications.** `alerts.py` and `alerts_view.py` run the Telegram bot and external channels; the bot token and chat are stored in the encrypted database. The local apps do not start the notification service at all — their TData autobackup reads `HOLDER_TG_BOT_TOKEN` and `HOLDER_TG_CHAT_ID` from `.env`.

## Database

SQLite in WAL mode, one file. Migrations are numbered and applied by name.

Main tables: `accounts`, `account_tombstones` (removed accounts with a retained record), `account_proxies`, `folders`, `account_folders`, `jobs`, `sync_runs`, `logs`, `settings`, `tdata_jobs`, `tdata_previews`, `device_profiles`, `device_profile_reservations`, `device_profile_log`, `export_jobs`, `metrics_daily`, `problem_mutes`, `panel_devices`, `panel_notices`.

The schema enforces the key invariants: a live phone number is unique, `READY` is impossible without a stored session, an account has at most one active job, only one sync pass runs at a time, an account belongs to at most one folder, and the folder tree cannot contain cycles.

## Background processes

| Process | Started | Stopped |
|---|---|---|
| `SyncService` | at startup when sync is enabled and API keys are set | `request_stop` |
| Preflight check | at startup | finishes on its own |
| `AlertsService` | at startup unless this is a local app | `stop()` |
| `ProxyHealthService` | when a proxy check interval is set | `request_stop` |
| `TdataImportService` | on demand | `shutdown()` |
| `AuthService` | on demand | `close_all()` |

Sync pause state, guest access and pending sign-ins live in memory and reset on restart.

## Access and security

- Password → scrypt → AES-GCM; the password itself is never stored.
- The session cookie is an HMAC of the token with a TTL, compared in constant time. CSRF is checked against a cookie and a form field or header.
- Mutating requests are accepted only when `Origin`/`Referer` points at panel pages; `Host` is checked against an allowlist.
- `X-Forwarded-For` and `CF-Connecting-IP` are trusted only from configured proxies. Login attempts are rate-limited by the real client IP.
- Response headers: frame embedding blocked, `noindex`, `no-store` for pages, HSTS when the tunnel is HTTPS.
- The log redacts secrets by field name and masks long hex/base64 values.

## Checks and builds

```bash
pip install -r requirements-dev.txt
ruff check .
python -m pytest -q
python -m vulture
python -m pyright .
```

Property tests in `tests/test_properties.py` feed random inputs to address parsing, config loading, `.holder` archives and TData. `mutmut` is configured for `core/`.

Build helpers:

- `python tools/build_monolith.py` — one `holder.py` with code, templates, fonts and migrations inside.
- `python tools/build_nuitka.py` — a binary for the target platform.
- `python tools/package_win.py` — portable Windows bundle.
- `tools/sync_sources.py` — refreshes the `sources/win` and `sources/android` snapshots.
- `python tools/check_password.py` — read-only check of the storage password.
- `python proxytest.py` — MTProto connectivity test through a proxy.
