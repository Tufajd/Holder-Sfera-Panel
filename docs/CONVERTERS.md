# Session converters

The converter catalog lives at `/expert`. It checks release metadata once per hour and streams installation state over SSE. Holder Native is the default engine.

## Engines

| Engine | Direction | Worker actions | Pinned version |
|---|---|---|---|
| Holder Native | Telethon sessions and Holder's own formats | export | built in |
| TGConvertor | Telethon → Pyrogram / Kurigram / GramJS | `convert` (export only) | 0.3.0 |
| OpenTele2 | Telethon ↔ Telegram Desktop `tdata` | `write`, `read` | 2.0.0 |
| AndroidTelePorter | Telegram Android `tgnet` ↔ Telethon | `to_tgnet`, `from_tgnet` | 1.2.1 |

TGConvertor targets:

- Pyrogram SQLite session (`.session`)
- Kurigram SQLite session (`.session`)
- GramJS StringSession text (`.txt`)

Conversions are offline. They copy authorization and session data, not the full client state: entity caches and similar data are skipped. A Telethon StringSession does not contain the bot flag, API ID or takeout ID. Pyrogram and Kurigram output therefore needs the account's Telegram user ID.

## Installation model

- Every engine is pinned to an exact wheel in `core/converters/registry.py` with a SHA-256 hash. The installer picks the wheel for the current platform without a dependency resolver; unsupported platforms are refused instead of being built silently.
- Each adapter gets its own versioned virtual environment. The installer verifies the hash, installs the wheel without dependencies, runs an offline smoke test and only then activates it. A failed install leaves the previous environment active.
- TGConvertor is pure Python, so its environment is fully isolated. OpenTele2 ships compiled wheels, and AndroidTelePorter needs Telethon at runtime; those two environments see the panel's Telethon through `PYTHONPATH` instead of installing a second copy.
- Adapters run in a child Python process. Secrets go through stdin, never through command-line arguments. Payloads are ASCII JSON and the child runs with `PYTHONUTF8=1` and `PYTHONIOENCODING=utf-8`, so Windows does not mangle Cyrillic paths (`tests/test_converter_bridge.py`).
- Update checks query GitHub Releases only for listed repositories. A one-hour cooldown is stored in `HOLDER_ROOT/runtime/converters/update_state.json`; failed network checks are rate-limited the same way and stay visible in the catalog as errors. If a newer release exists but its wheel is not reviewed and pinned, the engine stays blocked instead of upgrading silently.
- Versioned environments are kept, but automatic rollback and a full install-log UI are not implemented yet.

## Telegram Desktop TData

OpenTele2 writes a complete Telegram Desktop `tdata` folder, including multiple accounts and an optional local passcode. The result is verified twice: OpenTele2 reloads its output and compares auth keys, then the built-in reader (`core/tdata_read.py`) parses the same folder and compares the keys again. On import, the archive is unpacked by the built-in safe extractor (links, zip-slip and size limits) before OpenTele2 sees it.

Every file in `tdata` is a `TDF$` container with an `int32` app version in the header. Telegram Desktop skips files whose version is higher than its own (`storage/details/storage_file_utilities.cpp`, `ReadFile`). OpenTele2 hard-codes `7003001` (7.3.1), which older clients reject. After a successful write, the adapter calls `core.tdata_write.downgrade_tdata_version()`: it restamps every TDF header to `DESKTOP_COMPAT_VERSION` (7002009), recomputes the trailing MD5 and leaves payload bytes and newer files untouched. Newer clients migrate the structure on start.

Both writers must also emit `tdata/<HASH>/maps` for each account. Telegram Desktop fails `Account::readMapWith` when the file is missing and never reaches `readMtpData()`, the reader of the root `<HASH>s` authorization file. The native writer ships an empty map (empty salt and key blobs, empty stream, version below the client): Telegram Desktop rewrites it with its own settings once it has read the authorization file.

AndroidTelePorter is used only as a `tgnet` codec. Its `to_tdata` method depends on the OpenTele2 1.x API and on PyQt5/lxml at import time, so the worker replaces those imports with minimal stubs, writes `userconfing.xml` with the standard library and explicitly blocks `to_tdata`. Desktop `tdata` is always produced by the OpenTele2 adapter.

## Panel integration

- **Export** (`POST /api/accounts/export/tdata`, `engine` field): `native` uses the Holder writer; `opentele2` builds Telegram Desktop `tdata` in the isolated environment. With `mode=separate` it writes one folder per account (`account_01/tdata`, ...), with `single_common` one shared `tdata/`. The tree is zipped and checked by `validate_zip`; the job is saved with `validation="opentele2"` so the structural validator for the native layout is skipped. The Desktop card is enabled only when the engine reports `can_select`; otherwise the request fails with `409 EXPORT_ENGINE_UNAVAILABLE`. The hidden `engine` input follows the active card.
- **Import** (`POST /api/accounts/import/tdata` and `/api/import/tdata/analyze`, `engine` field): `native` uses `read_tdata_sessions`; `opentele2` uses `opentele2_adapter.import_converter(python)`, which accepts `TdataLimits` so `TdataImportService` and `PreviewService` pass limits through. The archive is still unpacked by the built-in safe extractor first. A missing engine returns `409 IMPORT_ENGINE_UNAVAILABLE`.
- The engine is chosen per job. The "Другой клиент" option (TGConvertor → Pyrogram/Kurigram/GramJS) is available whenever TGConvertor is installed; the catalog's global `selected_converter` no longer gates export.
