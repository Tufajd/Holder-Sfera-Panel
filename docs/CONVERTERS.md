# Converter architecture

## Current implementation stage

The converter catalog at `/expert` supports release metadata checks with a one-hour cooldown and an SSE stream for live installation state. `Holder Native` remains the default engine. TGConvertor 0.3.0 is the first external adapter connected to real export operations.

TGConvertor is installed into a versioned virtual environment under the Termux private home directory, not into the panel's Python environment. The installer downloads the exact `tgconvertor-0.3.0-py3-none-any.whl`, verifies its SHA-256 against the pinned value in `registry.py`, installs it without dependency resolution, then runs an offline synthetic conversion smoke-test before activation. Failed installs do not replace the active adapter. The panel invokes the adapter in a child Python process; the session string is sent over stdin, never as a command-line argument.

Supported TGConvertor export targets in this phase:

- Pyrogram SQLite session (`.session`)
- Kurigram SQLite session (`.session`)
- GramJS StringSession text (`.txt`)

These conversions are offline. They transfer authorization/session data, not a full client backup. Entity/peer caches and other client state are not copied. A Telethon StringSession does not carry the bot flag, API ID or takeout ID; those values cannot be reconstructed from that string alone. Pyrogram/Kurigram output therefore requires the Holder account's Telegram user ID.

The existing Holder Native Telethon package and Holder-native TData backup writer are unchanged. TGConvertor's tdata extra is not enabled in this phase because its dependency range targets OpenTele2 1.x, while the planned Desktop writer is OpenTele2 2.x.

## Engines

| Engine | Intended role | Current state |
|---|---|---|
| Holder Native | Holder's own Telethon sessions and internal backup formats. A `.session` file may be accepted by other Telethon-based applications, but the whole Holder storage is not a portable third-party format. | Selectable; unchanged |
| TGConvertor | Offline conversion between Telethon, Pyrogram, Kurigram and GramJS session representations. | Integrated for export; pinned 0.3.0 |
| OpenTele2 | Telegram Desktop `tdata` read/write and multi-account storage. | Adapter pending; Android/Termux native build still needs verification |
| AndroidTelePorter | Telegram Android-native data and supported session conversions. Not a generic Desktop `tdata` writer. | Adapter pending |

## Release and dependency policy

- GitHub Releases are queried only for explicitly listed repositories.
- The cooldown is one hour and is persisted under `HOLDER_ROOT/runtime/converters/update_state.json`.
- A failed network attempt is also rate-limited for one hour to avoid repeated requests on every export.
- A failed check is never interpreted as “no update”. The error remains visible in the catalog.
- TGConvertor 0.3.0 is pinned to an immutable wheel filename and SHA-256. Its install is isolated from the panel environment.
- If a newer release is detected but its package artifact has not been reviewed and pinned, TGConvertor selection/export is blocked rather than silently upgraded.
- The current installer does not yet implement arbitrary-version updates or a user-triggered rollback UI. Versioned environments are retained so rollback can be added without replacing the panel environment.

## Remaining implementation stages

1. Implement and platform-test the OpenTele2 2.x adapter, including a Termux-compatible native build path. Wire it to actual Telegram Desktop `tdata` export and import; preserve the existing Holder-native format as a separate option.
2. Implement AndroidTelePorter as an explicit Android-native source adapter for user-supplied `tgnet.dat` and matching user configuration files; do not assume the app can read Telegram's private data directory.
3. Add verified update manifests for new releases, activation/rollback controls, and a complete install log UI with copy/retry/close actions.
4. Add adapter-level import flows and round-trip tests using synthetic sessions and real-world test archives supplied by the user.
5. Test Termux ARMv7/ARM64, GNU/Linux x86_64/ARM64, Windows and macOS separately. No Android runtime test is claimed by the current development environment.

The current screen and API are the foundation for these stages; they are not a claim that all external converters or the full self-updater are complete.
