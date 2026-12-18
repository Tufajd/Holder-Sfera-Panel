# Holder Sfera Android app (native, Jetpack Compose)

One application, `com.tufajd.holdersfera`. Inside the APK sits a Python backend (Chaquopy 17.2, Python 3.13, `arm64-v8a`) behind a native Jetpack Compose interface. The app does not use the web panel; the panel remains for desktop and Termux. Russian version: [ANDROID.md](ANDROID.md).

## What is inside

- **Server inside the APK.** `Backend.java` unpacks `main.py`, `core/`, `web/` and `database/migrations/` into `filesDir/holder-app`, initializes Chaquopy and calls `bootstrap.start(...)`. Uvicorn listens on `127.0.0.1:4433` only. Data lives in `/sdcard/Sfera Panel` (the directory can be changed in `SharedPreferences("holder")`, key `data_root`). The layout is created automatically: `Database/` (`holder.db`, `avatars/`, `backups/`, `sessions/`), `Files/` (`Panel/`, `Accounts/tdata/`, `Accounts/telethon/`, `Accounts/convertor/`, `Logs/`, `Diagnostics/`), `Settings/` (`.env`), and service data in `.runtime/` (`logs/`, `tmp/`, `imports/`). The old `/sdcard/holder` directory is migrated once into the new layout; an old `.env` from the data root or `/sdcard/holder` is moved to `Settings/.env`.
- **First-run wizard.** While `Settings/.env` does not exist, the app shows a setup screen instead of starting the server. Required fields (`HOLDER_PASSWORD`, `TG_API_ID`, `TG_API_HASH`) are marked with an asterisk; the rest may be left empty. `HOLDER_PASSWORD` must be exactly 36 characters; the "Generate 36 characters" button creates a random hex password (18 bytes from SecureRandom) and shows it to save; if a database already exists in the root, the previous password of any length is accepted. Invalid values are highlighted and block continuation; the example values from the hints (`12345678` and `0123456789abcdef0123456789abcdef`) are rejected with an explanation. `TG_API_ID` and `TG_API_HASH` come only from the my.telegram.org account page — random digits or strings are rejected by Telegram on the first sign-in. After "Save and start" the complete `.env` is written to `<data root>/Settings/.env` and the embedded server starts. On later launches the wizard is skipped; `.env` can be edited by hand and the app restarted. The wizard also opens over an existing `.env` when `HOLDER_PASSWORD` is missing or secrets cannot be decrypted (see below): non-secret fields are prefilled from the file.
- **Root discovery.** Before starting the core the app searches for an existing Holder root: the path from preferences, `/sdcard/Sfera Panel`, `/sdcard/holder`, and folders named `Sfera Panel` or containing `Settings/.env`, a root `.env` or `Database/holder.db` on shared storage (up to two levels deep). A root is accepted only if its skeleton is ours: our `.env` with `HOLDER_*`/`TG_*` keys or the `Holder Sfera` header, or `Database/holder.db`, or at least two key folders (`Database`, `Settings`, `Files`, `.runtime`); a foreign skeleton is discarded. The found root is saved to preferences and used for startup, so after clearing app data the settings are read from the existing `.env` again. If only the root folder is deleted while app data remains, the wizard opens and recreates the root; when a database exists without `.env`, the wizard hints to enter that database's password.
- **Secrets in `.env`.** The fields `HOLDER_PASSWORD`, `TG_API_HASH`, `HOLDER_TOKEN`, `HOLDER_TG_BOT_TOKEN` and `HOLDER_TG_BACKUP_KEY` in `Settings/.env` are stored encrypted (`enc:v1:…`, AES-256-GCM with a key held by Android Keystore in the app's private storage). `Backend.java` decrypts them before start and passes them to Python through the environment (`bootstrap.py`), so other apps with access to shared memory see only ciphertext. These fields may be edited as plain text by hand; on the next start the app encrypts them in place. If app data is cleared or the app is reinstalled, the Keystore key is lost and the encrypted values cannot be decrypted. The app detects this before starting the core and opens the setup wizard with a warning: non-secret fields are prefilled from the file, secret fields must be entered again (the storage password must still match the old one or the database will not open). Starting the core with an unreadable secret fails with exit code 2 ("пустой пароль хранилища"), so every `enc:v1:` secret is checked before start. `Secrets.java` handles encryption, `EnvSetup.secretsForPython` handles parsing, `EnvSetup.unreadableSecrets` checks the key.
- **Local mode.** `bootstrap.py` sets `HOLDER_LOCAL_ONLY=1`, `ACCESS_MODE=local`, `AUTH_ENABLED=false` and `HOLDER_LOCAL_SECRET`. Everything network-related is cut except connecting to Telegram: no token login, guests, external access, panel devices, tunnels, notification Telegram bot or channels (webhook/ntfy/Gotify), converters/Core Hub, or wallpaper download by URL. The TData autobackup still works: it reads the token and chat from `HOLDER_TG_BOT_TOKEN` / `HOLDER_TG_CHAT_ID` in `Settings/.env` and encrypts the archive with `HOLDER_TG_BACKUP_KEY` (empty → `HOLDER_PASSWORD`). Network modes (direct / tun0 / MTProxy / SOCKS5), account proxies, sync and the Telegram connectivity check remain.
- **API for Compose.** `web/routes/native.py` exposes JSON endpoints under `/api/native/*`. Every request must carry `X-Holder-Native: 1`, and when `HOLDER_LOCAL_SECRET` is set, also `X-Holder-Secret` (a random secret kept in the app's private prefs — without it a local process would get `403` on every route, including `/healthz`). Tests: `tests/test_native_api.py`.
- **Interface (1:1 with the web panel).**
  - Shell: `App.kt` — top bar with logo and role, bottom tab bar on phones (Overview, Accounts, Folders, Sending, More), top tabs on wide screens, a "More" drawer (Settings, Log, Diagnostics, Device profiles).
  - Screens: `Screens1.kt` — Overview (tiles, heatmap, "Needs attention", events, sync buttons), Accounts (search, filters, saved views, table/card layout, bulk move, Telethon/TData export dialog), Add account (phone, Telethon string/file import, TData). `Screens2.kt` — account card (state, @SpamBot, code/2FA password, sync, device profile, ⋮ menu), editing (Display, Proxy, Registration date, Folders, Sessions, Export, Delete), Full data (Auth Key HEX, DC ID, pair, Session String, hide/copy, `.session`). `Screens3.kt` — Folders (tree, accounts, edit/delete), Sending (account, recipient, format, text, file, recent sends), Log (filters, CSV/JSON, table). `Screens4.kt` — Settings: Appearance (themes, animated themes, palette from a color, custom theme, glass, lite mode), Network, Sync, Data (`.holder` transfer, Telethon package, storage, limits, maintenance). `Screens5.kt` — Diagnostics (6 tabs), Device profiles.
  - Appearance: `Theme.kt` — 10 static + 7 animated themes, Material palette from a color, custom theme (background/panels/accent, effect, intensity, speed, corners, scale, picture and its fit), panel glass. Everything is stored in `SharedPreferences("holder_ui")`.
  - Background: `Bgfx.kt` — Compose Canvas effect engine (aurora, waves, stars, grid, embers, rain, snow, matrix, sakura, fireflies, meteor, bubbles, nebula; picture in zoom/scaled/stretched/centered/wallpaper modes). In lite mode a static frame is drawn.
  - Components: `Ui.kt` — glass cards, buttons, fields, custom dropdowns, switches, segments, badges, dialogs/sheets, toasts, file picker. Long lists render lazily with a shared `LazyListState`.
  - Persistence and ordering: model serialization (`kotlinx.serialization`) in `LocalModels.kt` for saved views and settings; `sh.calvin.reorderable` for dragging device profiles in the list (`Screens5.kt`); `cloudy` for blurred/matte backdrops of glass panels.
  - I/O: `Api.kt` — HTTP client to loopback (`HttpURLConnection`), multipart upload, downloads to Downloads, avatar cache, time formatting.
  - `MainActivity.kt` — starts the server (splash, storage permission screen, error and retry), biometric lock when enabled in prefs, accepts files shared into the app into `imports` (`content://`/`file://` only, confirmation, 200 MB limit with the partial file removed on overflow).
- **Manifest.** `allowBackup=false`, `dataExtractionRules` (no cloud backup or transfer), `networkSecurityConfig`: cleartext allowed only for `127.0.0.1`/`localhost`, global `usesCleartextTraffic` removed.
- **Service.** `HolderService` — a foreground service that keeps the server alive and posts event notifications.
- **"More" menu.** On phones the drawer and on wide screens the top tabs open Log, Diagnostics and Device profiles. The web "Expert" section (converters) is cut as network-dependent.

## Build

Requirements: JDK 17+, Android SDK (platform 34, build-tools 34.0.0), Gradle 8.9+ (tested on 9.2.1), Python 3.13 (Chaquopy uses it to install pip packages). SDK and Python paths go into `android-chaquopy/local.properties`:

```properties
sdk.dir=C\:/Android
python.dir=C\:/Users/<user>/AppData/Local/Programs/Python/Python313/python.exe
```

Alternatively pass `-Pholder.buildPython=...` on the command line. Build:

```bash
cd android-chaquopy
gradle :app:assembleDebug        # debug APK (signing from ~/.holder-sfera/signing.properties; keys are not in the repo)
gradle :app:assembleRelease      # release APK (R8)
```

Signing material is read from the environment variables `HOLDER_STORE_FILE`, `HOLDER_STORE_PASSWORD`, `HOLDER_KEY_ALIAS`, `HOLDER_KEY_PASSWORD` or from `~/.holder-sfera/signing.properties`.

APK output: `android-chaquopy/app/build/outputs/apk/debug/app-debug.apk`.

## Install and run

- Install the APK, open "Holder Sfera", grant "All files access" (for `/sdcard/Sfera Panel`) and notification permission.
- On first launch the app asks for `.env` values (required: `HOLDER_PASSWORD`, `TG_API_ID`, `TG_API_HASH`). The saved file goes to `/sdcard/Sfera Panel/Settings/.env`; it can be edited by hand (restart after editing). Secret fields are stored encrypted (see "Secrets in `.env`"). Token login and external access are not used in the app and are forced off.
- An older `/sdcard/Sfera Panel/.env` or `/sdcard/holder/.env` is migrated to `Settings/.env` automatically, and the wizard is then skipped.
- Data from a previous version (database, sessions, avatars) is picked up from the same directory.
- If the core fails to start, the reason is written to `/sdcard/Sfera Panel/.runtime/logs/boot-error.txt` and shown on the startup screen: the refusal text plus the exit code (2 — configuration or dependencies, 3 — storage, 4 — panel already running, 5 — port busy).

## Limitations

- `arm64-v8a` only (Chaquopy 17.2 + Python 3.13).
- Core Hub / OpenTele2 and TGConvertor converters are not part of the interface; export is the Telethon package and TData Holder Native.
- Changing `HOLDER_PORT` or paths (`HOLDER_DB`, `HOLDER_LOG_DIR`, etc.) in `Settings/.env` has no effect: the app still starts the server on the port from prefs (`holder.port`, default 4433) and in the `/sdcard/Sfera Panel` layout, because `bootstrap.py` sets these variables at start.
- The animated background is capped at 30 fps in release (60 in debug) and drops to 1 fps when the app is not in focus.
