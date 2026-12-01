# Core Hub and All-ABI Android Design

## Goal

Keep Holder Sfera as the user-facing panel, and ship a second native APK, **Core Hub**, installed by the panel. The hub owns the native OpenTele2 tdata engine, exposes a stable IPC contract, and lets the panel start only after the hub is installed and verified. The panel and hub must run on `armeabi-v7a`, `arm64-v8a`, `x86`, and `x86_64`.

## Hard constraints

- The panel is a WebView app. The hub is native Kotlin/Compose. No WebView in the hub.
- Chaquopy 3.12+ is 64-bit only. Both Python APKs therefore use Chaquopy Python 3.11.
- The panel and hub are signed with different keys. Signature permissions are unusable, so every cross-app call pins the peer certificate.
- The hub APK is embedded in the panel APK as `assets/corehub.apk`. The panel verifies that APK before installation.
- Panel launch flow: check hub, install if missing, verify IPC both ways, then start the panel. The panel never starts on the hub screen.
- No Play release is produced by this work.

## Packages and authorities

| Part | Package | Authority |
|---|---|---|
| Panel | `com.tufajd.holdersfera` | `com.tufajd.holdersfera.panel` |
| Hub | `com.tufajd.holdersfera.corehub` | `com.tufajd.holdersfera.corehub.provider` |

Main certificate SHA-256:
`D92E4FF506A107C333A368C826C1D2A3476617B4FC84C8EC1B15ED26B36FD6AB`

Hub certificate SHA-256:
`392CF074A26F4AC50099C62E90A896FAE5C3228D249F4A892647FF69F80FE385`

Both are pinned as normalized lowercase hex. The keystores live in `android-chaquopy/signing/` (`holder-debug.p12`, `corehub.p12`) and are used by CI.

## IPC

Use exported `ContentProvider.call` in both directions, not bound services. A provider call starts the peer process if needed and survives normal process death, app update, and reboot. Large files move through `openFile`, never through a Binder bundle.

### Panel -> hub

Provider `content://com.tufajd.holdersfera.corehub.provider`

- `ping` -> `{ok, api, hub_version, main_sig_ok, core}`
- `catalog` -> hub cores
- `start` with `job` JSON -> `{ok, id}`
- `status` with `id` -> job state, progress, error, output availability
- `cancel` / `delete` with `id`
- `openFile("input/<id>", "w")` receives input bytes
- `openFile("result/<id>", "r")` returns the result zip

The hub provider accepts only its own UID or a caller whose package is `com.tufajd.holdersfera` and whose certificate is the pinned main certificate.

### Hub -> panel

Provider `content://com.tufajd.holdersfera.panel`

- `ping` -> `{ok, api, panel_version, hub_sig_ok}`
- `catalog` -> panel-hosted cores

The panel provider applies the inverse certificate check.

## Installation and startup

1. `GateActivity` is the only exported panel entry point (`MAIN/LAUNCHER`, `SEND`, `VIEW`).
2. It reads the installed hub package and verifies the pinned certificate.
3. If missing, it shows the native install screen. The embedded APK is copied to cache, its signature is verified, and a `PackageInstaller` session is committed. The system installer prompt is handled through a broadcast receiver.
4. When the hub is present, the gate calls `ping`. The hub also verifies the panel certificate and returns `main_sig_ok`.
5. On success the gate forwards the original intent to the non-exported `MainActivity` and finishes. The panel starts Python only at this point.
6. `HolderApplication` does not start Python. `Backend.ensureStarted` keeps the single Python start point.
7. If the installed hub signature is wrong, the gate blocks startup and offers uninstall. If the embedded hub is newer, the same installer path updates it.

## Native core

`corehub-rust` wraps `opentele2-core` 2.0.0 with JNI. It builds a `cdylib` named `opentele2_jni` for four Android targets. It exposes:

- `writeTdata(requestJson)` -> writes a TD-valid tdata folder
- `readTdata(requestJson)` -> returns accounts and auth keys
- `version()` -> core version

Jobs run in a hub foreground service with `dataSync` type. Job state is persisted to `files/jobs.json`. The output is a zip so the panel can download it through `openFile`.

## Cores and placement

- Hub: OpenTele2 native tdata engine. It is the only core that cannot run in the panel's Python.
- Panel: TGConvertor and AndroidTelePorter remain Python-hosted so the hub stays native and small.
- The converter page shows one merged catalog with `host` and `available` fields. tdata output routes to the hub; pure-Python conversions stay in the panel.
- AndroidTelePorter is patched to remove the `opentele`/PyQt5 import path before it is bundled.

## All-ABI build

- Panel: Chaquopy Python 3.11, `abiFilters` for all four ABIs.
- Hub: `cargo ndk` builds the Rust core for `aarch64-linux-android`, `armv7-linux-androideabi`, `i686-linux-android`, `x86_64-linux-android`.
- CI installs NDK 27.0.12077973, Rust 1.89, `cargo-ndk`, builds the hub, stages it into the panel assets, then builds the panel.
- CI uploads both APKs as artifacts. It does not create a GitHub Release.

## Icons

- Panel: the v1 APK blue spiral, copied from the extracted v1 resources.
- Hub: the supplied CORE wordmark, white on black. Legacy icons use the wordmark at 84% width; adaptive foreground uses 60% width so it survives the circular safe zone.

## Failure behavior

- Install cancelled: remain on the gate, explain the prompt, offer retry.
- Unknown sources blocked: open the app's unknown-sources settings.
- Hub missing after install: retry verification without starting Python.
- Signature mismatch: block, offer uninstall, never bypass.
- Hub process killed during a job: persisted job becomes interrupted; the panel can retry.
- Peer app uninstalled: the other app reports a clear disconnected state; no crash.
- 32-bit memory pressure: limit large archives and fail with a readable error instead of OOM.

## Out of scope for this change

- Publishing a release.
- Rewriting the panel WebView UI.
- Moving TGConvertor or AndroidTelePorter into the hub.
