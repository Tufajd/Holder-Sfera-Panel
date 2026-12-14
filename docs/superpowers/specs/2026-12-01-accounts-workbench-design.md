# Holder Sfera: Accounts Workbench

## Intent

Rebuild the web panel around the real work: managing Telegram accounts, folders, sync runs, imports and exports. The current editorial ledger looks considered, but it puts decoration and large cards ahead of the account list. This redesign replaces it with a dense operator workbench.

Dark themes are the primary experience. AMOLED uses true black. A new Onyx Black theme uses near-black surfaces. Light themes remain available but are secondary.

## Goals

- Full re-layout of every page, not a reskin of the existing ledger.
- Account operations first: the account list is the main object on the home screen.
- Dark-first palette with AMOLED `#000000` and Onyx near-black.
- SF Pro Display Bold 700 as the main typeface, bundled locally.
- Preserve every route, form, API call, SSE contract and JS DOM hook.
- Keep all existing theme choices and add Onyx Black.
- Work on phone, tablet and desktop without horizontal overflow.

## Non-goals

- No new product features.
- No backend, auth, session or API changes.
- No replacement of the folder tree, import flows or converter logic.
- No icon library, illustrations or decorative assets.

## Anti-goals

- No dark graphite plus acid accent, no neon, no glow.
- No left navigation rail, no top status strip with four stat cards.
- No giant vanity metrics, no bento grid, no live activity feed.
- No card grid as the main layout.
- No gradients, glass, large shadows, pill controls or decorative icons.
- No numbered eyebrows, decorative status dots or oversized editorial headings.

## Constraints

- Existing DOM hooks must stay: `[data-live]`, `data-page`, `data-role`, `data-caps`, `nav-ink`, `modal-back`, `modal`, `sheet-lock`, `enter-*`, `badge`, `sess`, `t`, `current`.
- `data-layout="app"` and `data-layout="login"` remain.
- The exact text `Интерфейсы и маршрут` remains in settings.
- Breakpoint contracts in `tests/test_public_access.py` must keep matching.
- Local fonts only. No runtime Google Fonts request.
- SF Pro Display OTF files are available in `/sdcard/Шрифты`. Cyrillic coverage is present.
- Browser screenshot tooling is unavailable. Visual checks are structural plus live HTTP checks.

## Approaches Considered

1. **Master-detail accounts workbench. Chosen.** Top text navigation, compact state line, account list as the focal point, contextual side panel for attention items and recent events. Fits the daily job and works on mobile by stacking.
2. **Exception queue first.** The home screen is a list of accounts needing action, with the full list below. Strong for triage, but hides healthy accounts and makes the first screen feel like an error inbox.
3. **Poster-like typographic system.** Rejected. It repeats the current editorial direction and still puts composition before account work.

## Design

### Shell

- One horizontal header: wordmark left, text navigation next, role and logout right.
- No sidebar, no rail, no floating command bar.
- Active navigation is marked by weight and a solid underline, not a pill.
- On phone the navigation becomes a horizontally scrollable text row below the wordmark. No hidden menu.
- Content width is capped around 1280 px. The page uses a 12-column grid only where it helps.

### Home

- A compact state line replaces the six-card grid: one sentence with core state, ready account count and attention count.
- Primary action buttons sit next to the state line: add account, sync now.
- Below, a two-column work area on desktop:
  - Left, wider: accounts list with avatar, name, status, folder, last sync and row actions.
  - Right, narrower: attention queue and recent events.
- On phone the attention queue comes first, then the account list. Healthy accounts are not buried behind decoration.
- No cards. Rows and rules carry the structure.

### Accounts

- Accounts page is a dense table-like list with search, filters, bulk selection and bulk actions.
- Account detail uses a two-column document: account facts and session data on the left, actions and export on the right.
- The existing routes stay. No client-side router is introduced.

### Folders, Send, Settings, Logs, Diagnostics, Converters

- Folders: folder list plus account list in two columns, no card tiles.
- Send: form on the left, recent sends and limits on the right.
- Settings: horizontal section tabs, stacked sections, theme grid. No side rail.
- Logs: filter bar and full-width table with sticky header.
- Diagnostics: horizontal tabs, tables and definition lists. No metric cards.
- Converters: job list plus detail pane, using the existing converter hooks.

### Typography

- SF Pro Display Bold 700 is the main voice: headings, names, buttons, labels, table headers, numbers.
- SF Pro Display Regular is allowed for long explanatory paragraphs and dense table cells where 700 would hurt reading.
- One family only. No serif, no monospace headings. Monospace is limited to code, session strings and hashes.
- Tight but readable tracking. No wide-tracked uppercase labels.
- Body size stays near 15 to 16 px. Headings are large but not poster-scale.

### Palette

- Dark is the base.
- Onyx Black: `#0a0a0a` page, `#111111` panel, `#181818` raised, `#2c2c2e` line, `#f5f5f7` text, `#98989d` muted.
- AMOLED: `#000000` page, `#070707` panel, `#101010` raised, `#242424` line, `#f5f5f7` text.
- Accent: one cool blue, used only for focus, active navigation and primary links. Status colors stay green, amber and red.
- Light themes keep the same token names and become cool neutral, not warm paper.
- No gradient, no glow, no colored left stripe. A left border is allowed only when it encodes real status.

### Shape and motion

- Radius: 0 for page surfaces, 2 px for inputs and dialogs. No pills.
- Borders: 1 px, low contrast. No shadows.
- Motion: hover, focus and dialog transitions only. No entrance animations, no pulsing dots.
- Reduced motion is respected.

### Theme behavior

- Add `onyx` theme.
- Make `amoled` true black.
- Default for a new session is `onyx` when no saved theme exists.
- `system` remains an explicit choice and follows the OS.
- Store `system` as a real value so the default does not overwrite it on the next page load.
- Existing theme names remain available.

## Implementation Notes

- Replace the current stylesheet tokens and layout rules. Do not patch by script.
- Bundle SF Pro Display Bold and Regular from `/sdcard/Шрифты`. Prefer WOFF2 if a converter is available; otherwise serve OTF with `format("opentype")`.
- Keep the current HTML semantics and hooks. Change structure where the new layout requires it.
- Update tests that assert the old ledger card surface.
- Verify with `ruff`, the full pytest suite, live `/healthz`, login and authenticated page fetches.

## Open Decisions Left to the Builder

- Whether WOFF2 conversion is available in the environment. If not, OTF is acceptable.
- Exact breakpoint at which the home two-column area stacks. Default: 900 px.
- Whether the account list uses a native table or a list of rows. Default: list of rows with CSS grid columns, because it keeps mobile stacking simple.

## Builder Decisions

- WOFF2 conversion is unavailable; serve SF Pro Display Bold and Regular as OTF with `format("opentype")`.
- Home work area stacks at 900 px. Accounts use list rows, not a native table.
- The attention queue is derived from existing `states`, `problems` and sync data. No backend changes.
- Health signals stay in one compact state line. The heat map stays as a compact strip.
- The folder tree stays a collapsible full-width panel, not a side rail.
- Every theme remains available, including `seed`. Seed overrides accent only; status colors stay fixed.
- The sync toggle stays near the primary actions.
- Custom account color is an avatar ring, not a left stripe.
- Cards view remains a secondary account view, restyled as a compact grid.

## Status

Implemented in the current working tree. `ruff check .` passes. Full pytest suite passes after updating the old dashboard ledger assertion. Visual verification is structural plus live HTTP because browser tooling is unavailable.
