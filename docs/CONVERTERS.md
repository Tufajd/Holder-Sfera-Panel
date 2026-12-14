# Converter architecture

## Current implementation stage

The converter catalog at `/expert` supports release metadata checks with a one-hour cooldown and an SSE stream for live installation state. `Holder Native` remains the default engine. Three external adapters are now connected to real operations: TGConvertor, OpenTele2 and AndroidTelePorter.

Each adapter is installed into its own versioned virtual environment. The installer downloads the exact wheel pinned in `registry.py`, verifies its SHA-256 against the pinned value, installs it without dependency resolution, then runs an offline synthetic smoke-test before activation. Failed installs do not replace the active adapter. The panel invokes every adapter in a child Python process; secrets are sent over stdin, never as a command-line argument.

TGConvertor is a pure-Python wheel, so its venv is fully isolated. OpenTele2 ships a compiled wheel per platform and AndroidTelePorter needs Telethon at runtime, so those two venvs get the panel's own Telethon through `PYTHONPATH` instead of a second copy. Only the pinned adapter wheel lives inside the venv.

## Adapters

| Engine | Direction | Worker actions |
|---|---|---|
| TGConvertor 0.3.0 | Telethon → Pyrogram / Kurigram / GramJS | `convert` (export only) |
| OpenTele2 2.0.0 | Telethon ↔ Telegram Desktop `tdata` | `write` (multi-account tdata), `read` (tdata → session strings) |
| AndroidTelePorter 1.2.1 | Telegram Android `tgnet` ↔ Telethon | `to_tgnet` (bundle `files/` + `shared_prefs/`), `from_tgnet` |

Supported TGConvertor export targets:

- Pyrogram SQLite session (`.session`)
- Kurigram SQLite session (`.session`)
- GramJS StringSession text (`.txt`)

These conversions are offline. They transfer authorization/session data, not a full client backup. Entity/peer caches and other client state are not copied. A Telethon StringSession does not carry the bot flag, API ID or takeout ID; those values cannot be reconstructed from that string alone. Pyrogram/Kurigram output therefore requires the Holder account's Telegram user ID.

OpenTele2 writes a real Telegram Desktop `tdata` folder, including multiple accounts and an optional local passcode. The result is verified twice: OpenTele2 reloads its own output and compares auth keys, then the panel's built-in reader (`core/tdata_read.py`) parses the same folder and compares the keys again. For import, the archive is unpacked by the built-in safe extractor (link/zip-slip/size limits) and only then handed to OpenTele2.

Every file in `tdata` is a `TDF$` container whose header carries an `int32` app version. Telegram Desktop refuses any file whose version is higher than its own `AppVersion` (`storage/details/storage_file_utilities.cpp`, `ReadFile`: `version > AppVersion` → skip). OpenTele2 hard-codes `7003001` (7.3.1), so a client on 7.2.9 or older saw an empty folder and asked to log in. After a successful write the adapter calls `core.tdata_write.downgrade_tdata_version()`, which re-stamps the header of every TDF file to `DESKTOP_COMPAT_VERSION` (7002009) and recomputes the trailing MD5; payload bytes are untouched, and files that are already at or below that version are left alone. The content itself (three-blob legacy `key_datas`, per-account `maps`, block 75 authorization in `tdata/<HASH>s`) is the same format 7.2.9 writes, and newer clients migrate it on start.

Both writers must also emit `tdata/<HASH>/maps` for each account. `Account::readMapWith` returns `ReadMapResult::Failed` when the file is missing, and `readMtpData()` — the reader of the root `<HASH>s` authorization file — is only reached after a successful map parse. The Holder-native writer therefore ships an empty map (empty salt/key blobs, empty encrypted stream, version below the client): the client immediately rewrites it with its own settings, but the authorization file gets read.

AndroidTelePorter is used as a `tgnet` codec, not as a `tdata` writer. Its `to_tdata` method depends on the OpenTele2 1.x API (and PyQt5/lxml at import time), so the worker replaces those imports with minimal in-process stubs, writes `userconfing.xml` with the standard library, and explicitly blocks `to_tdata`. `tdata` is always produced by the OpenTele2 adapter.

The existing Holder Native Telethon package and Holder-native TData backup writer are unchanged and remain a separate option.

## Wired into the panel flows

`tdata` export and `tdata` import both choose an engine explicitly:

- Export (`POST /api/accounts/export/tdata`, `engine` field, `accounts.html` → two format cards “TData · Holder” and “TData · Desktop”): `native` uses the Holder/Core Hub writer; `opentele2` builds a real Telegram Desktop `tdata` in the isolated venv. With `mode=separate` OpenTele2 writes one folder per account (`account_01/tdata`, `account_02/tdata`, …), with `single_common` one shared `tdata/`. The tree is zipped and checked by `validate_zip`; the job is saved with `validation="opentele2"`, so the legacy structural validator (which only understands the native layout) is skipped. The “TData · Desktop” card is enabled only when that engine reports `can_select`; otherwise the request fails with `409 EXPORT_ENGINE_UNAVAILABLE`. The hidden `engine` input follows the active card.
- Import (`POST /api/accounts/import/tdata` and `/api/import/tdata/analyze`, `engine` form field, `base.html` → “Движок разбора архива”): `native` uses `read_tdata_sessions`; `opentele2` gets `opentele2_adapter.import_converter(python)`, a converter marked `accepts_limits` so `TdataImportService` and `PreviewService` pass `TdataLimits` through. The archive is still unpacked by the built-in safe extractor first. Missing engine → `409 IMPORT_ENGINE_UNAVAILABLE`.
- The engine choice is per job. “Другой клиент” (TGConvertor → Pyrogram/Kurigram/GramJS) is enabled whenever TGConvertor is installed; the catalog’s global `selected_converter` no longer gates any export path.

Worker payloads are pure ASCII JSON on stdin and the child process runs in UTF-8 mode (`PYTHONUTF8`, `PYTHONIOENCODING`). Without this, Windows decoded stdin with the console code page and mangled Cyrillic paths, so the engine wrote `tdata` to a broken directory. `tests/test_converter_bridge.py` guards this.


## Engines

| Engine | Intended role | Current state |
|---|---|---|
| Holder Native | Holder's own Telethon sessions and internal backup formats. A `.session` file may be accepted by other Telethon-based applications, but the whole Holder storage is not a portable third-party format. | Selectable; unchanged |
| TGConvertor | Offline conversion between Telethon, Pyrogram, Kurigram and GramJS session representations. | Adapter connected; pinned 0.3.0 |
| OpenTele2 | Telegram Desktop `tdata` read/write and multi-account storage. | Adapter connected; pinned 2.0.0; Termux native build not automated |
| AndroidTelePorter | Telegram Android-native `tgnet` data and supported session conversions. Not a generic Desktop `tdata` writer. | Adapter connected; pinned 1.2.1 |

## Release and dependency policy

- GitHub Releases are queried only for explicitly listed repositories.
- The cooldown is one hour and is persisted under `HOLDER_ROOT/runtime/converters/update_state.json`.
- A failed network attempt is also rate-limited for one hour to avoid repeated requests on every export.
- A failed check is never interpreted as “no update”. The error remains visible in the catalog.
- Every engine is pinned to immutable wheel filenames and SHA-256 values. The installer picks the allowed wheel for the current platform without a dependency resolver; unsupported platforms are refused instead of rebuilt silently.
- If a newer release is detected but its package artifact has not been reviewed and pinned, selection/export is blocked rather than silently upgraded.
- The current installer does not yet implement arbitrary-version updates or a user-triggered rollback UI. Versioned environments are retained so rollback can be added without replacing the panel environment.

## Remaining implementation stages

1. Wire AndroidTelePorter into an explicit Android-source import screen that asks for `tgnet.dat` and the matching `userconfing.xml`; do not assume the app can read Telegram's private data directory.
2. Add verified update manifests for new releases, activation/rollback controls, and a complete install log UI with copy/retry/close actions.
3. Round-trip tests with real-world archives supplied by the user (synthetic sessions are already covered by the adapter tests; the OpenTele2 export→import loop is exercised by `HOLDER_TEST_OPENTELE2_PYTHON`).
4. Test Termux ARMv7/ARM64, GNU/Linux x86_64/ARM64, Windows and macOS separately. No Android runtime test is claimed by the current development environment; Termux currently has no automated OpenTele2 build.

The current screen and API are the foundation for these stages; they are not a claim that all external converters or the full self-updater are complete.
