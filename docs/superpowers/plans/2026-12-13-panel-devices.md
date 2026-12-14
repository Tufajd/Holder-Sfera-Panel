# Устройства панели — план реализации

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Дать главному администратору живую страницу `/devices` со всеми подключёнными устройствами, ролями, уведомлениями и блокировкой.

**Architecture:** Реестр устройств в SQLite (`panel_devices`, `panel_notices`), идентичность через подписанную cookie `holder_dev`, роль и блокировка проверяются в middleware, присутствие — по открытым SSE-потокам в памяти процесса. Главный выбирается первым аутентифицированным запросом после старта.

**Tech Stack:** FastAPI, Jinja2, SQLite, vanilla JS + EventSource, pytest.

**Spec:** `docs/superpowers/specs/2026-12-13-panel-devices-design.md`

## Global Constraints

- Python 3.12+, строка ≤ 120 символов, ruff E4/E7/E9/F, комментарии по делу.
- Новый UI-текст — по-русски, в стиле существующих шаблонов.
- Пути только через `pathlib`, без `/root` и жёстких слэшей.
- `is_admin()` остаётся True для прямого loopback-запроса: на этом держатся существующие тесты (`tests/test_web.py`, `tests/test_public_access.py`).
- CSRF-проверка — через `read_form`/`read_form_lists`; JSON-эндпоинты тоже принимают форму.
- `ACCESS_MODE=external` и `0.0.0.0` — внешние запросы норма, не ошибка.
- SSE формат: `event: <имя>` + `data: {event,timestamp,data}` (`web/routes/events.py: frame`).

## Review Focus

- Заблокированное устройство после рестарта панели: должно остаться в списке и получать 403, а не исчезнуть вместе с памятью.
- Устройство без cookie (новый браузер, чистый профиль): не должно наследовать чужую роль или чужую блокировку.
- Подделка cookie устройства: подпись обязана отвергать чужой id, иначе снимается чужая блокировка.
- Первый запрос после старта от сторожевой вкладки: главным становится именно он — поэтому нужна передача роли главного.
- Уведомление закрытой вкладке: не должно висеть вечно и не должно показываться дважды в двух вкладках одного устройства.

---

### Task 1: Реестр устройств и разбор User-Agent

**Files:**
- Create: `database/migrations/015_panel_devices.sql`
- Create: `core/devices.py`
- Test: `tests/test_devices.py`

**Interfaces:**
- Produces: `Device` (frozen dataclass: `id, first_seen, last_seen, last_ip, user_agent, meta, role, blocked, blocked_at, last_path, login_count, seen_login`), `COOKIE = "holder_dev"`, `NOTICE_TTL = 600`, `ROLE_GUEST/ROLE_ADMIN`, `device_key(conn, vault) -> str`, `issue(dev_id, key, now=None) -> str`, `read_cookie(value, key) -> tuple[str, int] | None`, `new_id() -> str`, `touch(conn, dev_id, **fields) -> None`, `set_meta(conn, dev_id, meta) -> None`, `get(conn, dev_id) -> Device | None`, `list_devices(conn) -> list[Device]`, `set_role(conn, dev_id, role) -> None`, `set_blocked(conn, dev_id, blocked) -> None`, `owner_id(conn) -> str | None`, `set_owner(conn, dev_id) -> None`, `parse_ua(ua) -> dict[str, str]`, `label(device) -> str`, `queue_notice(conn, dev_id, text) -> int`, `pending_notices(conn, dev_id) -> list[dict]`, `class Hub`.

- [ ] **Step 1: Написать падающие тесты**

`tests/test_devices.py`:

```python
def test_cookie_signature_rejects_foreign_id(db, vault)
def test_touch_upserts_and_keeps_first_seen(db)
def test_blocked_and_role_survive_sqlite(db)          # роль/блокировка читаются новым запросом
def test_parse_ua_recognises_major_browsers()          # Chrome/Win, Safari/iOS, Chrome/Android, Telegram
def test_parse_ua_unknown_returns_empty()
def test_owner_defaults_to_nobody(db)
def test_pending_notice_expires_after_ttl(db)
```

- [ ] **Step 2: Прогнать — падают**

Run: `.venv\Scripts\python.exe -m pytest tests/test_devices.py -q`
Expected: `ModuleNotFoundError: core.devices`

- [ ] **Step 3: Миграция `015_panel_devices.sql`**

Таблицы `panel_devices` (см. спеку), `panel_notices(id INTEGER PK, device_id TEXT, text, created_at, expires_at, delivered_at)`, индекс по `device_id, delivered_at`.

- [ ] **Step 4: `core/devices.py`**

Ключ — 32 байта hex, шифруется vault-ом, лежит в `settings['panel.device_key']`. Cookie: `d1.<id>.<ts>.<hmac hex>`, сравнение `hmac.compare_digest`. `parse_ua` — компактная таблица `(метка, регэксп, порядок)`: Edge (`Edg/`), Opera (`OPR/`), YaBrowser (`YaBrowser/`), Samsung (`SamsungBrowser/`), Telegram (`Telegram`), Firefox (`Firefox|FxiOS`), Chrome (`Chrome|CriOS`), Safari (`Version/x Safari`); ОС: Windows, Android, iOS, macOS, Linux; модель: iPhone/iPad/Pixel/SM-.

- [ ] **Step 5: Прогнать тесты**

Run: `.venv\Scripts\python.exe -m pytest tests/test_devices.py -q`
Expected: PASS

- [ ] **Step 6: Коммит**

### Task 2: Идентичность устройства и блокировка в middleware

**Files:**
- Modify: `web/app.py` (BLOCKED_PAGE, выдача cookie, проверка блокировки)
- Modify: `web/deps.py` (`device_of`, `role_of`, `is_owner`, `is_admin` по роли, `AppDeps.devices`/`hub`)
- Test: `tests/test_devices.py`

**Interfaces:**
- Consumes: Task 1 (`core.devices`).
- Produces: `deps.device_of(request) -> Device | None`, `deps.role_of(request) -> str` (`owner|admin|guest`), `deps.is_owner(request) -> bool`, `DeviceRegistry` на `app.state.deps.devices`, `app.state.deps.hub`.

- [ ] **Step 1: Тесты**

```python
def test_first_request_sets_device_cookie(client)
def test_forged_device_cookie_is_replaced(client)
def test_blocked_device_gets_page_403_everywhere(client_and_other_device)
def test_blocked_device_events_stream_closes_with_device_blocked(client_and_other_device)
def test_unblock_restores_access(client_and_other_device)
```

- [ ] **Step 2: Прогнать — падают**

- [ ] **Step 3: Cookie и блокировка в `_guard`/`_checked`**

Cookie ставится на любой ответ, если её нет или подпись не сходится; блокировка проверяется до маршрутов и до `_is_public`, чтобы устройство не могло даже открыть `/login`.

- [ ] **Step 4: `is_admin`/`is_owner` по роли**

Порядок: блокировка → False; `role == admin` или id == owner → True; loopback → True; иначе гость.

- [ ] **Step 5: Прогнать**

- [ ] **Step 6: Коммит**

### Task 3: Выборы главного и права

**Files:**
- Modify: `web/routes/session.py`, `web/deps.py`, `web/policy.py`
- Test: `tests/test_devices.py`

**Interfaces:**
- Produces: `deps.elect_owner(request, deps)` — вызывается на первом аутентифицированном запросе; `deps.is_owner`.

- [ ] **Step 1: Тесты**

```python
def test_first_authenticated_request_becomes_owner(client)
def test_previous_owner_demoted_to_admin_after_restart(client)
def test_loopback_without_login_is_still_admin(client)   # совместимость
def test_devices_page_403_for_assigned_admin(client_and_other_device)
def test_devices_page_200_for_owner(client)
def test_assigned_admin_gets_settings_access(client_and_other_device)
```

- [ ] **Step 2: Прогнать — падают**

- [ ] **Step 3: Выборы и policy**

`elect_owner` ставит `panel.owner`, прошлого владельца переводит в `admin`. В `policy.cap_for` пути `/devices` и `/api/devices` получают `ADMIN` (маршрут дополнительно требует главного).

- [ ] **Step 4: Прогнать**

- [ ] **Step 5: Коммит**

### Task 4: API устройств и SSE-поток

**Files:**
- Create: `web/routes/devices.py`
- Modify: `web/app.py` (include_router)
- Test: `tests/test_devices.py`

**Interfaces:**
- Produces: `GET /api/devices` → `{"ok": true, "devices": [...], "online": n, "owner": id}`, `GET /api/devices/events` (SSE `devices.changed`), `POST /api/devices/{id}/role` (`role`), `POST /api/devices/{id}/block` (`blocked`), `POST /api/devices/{id}/notice` (`text`), `POST /api/devices/{id}/owner`, `POST /api/devices/hello` (мета), `POST /api/devices/seen` (путь).

- [ ] **Step 1: Тесты**

```python
def test_devices_api_lists_and_counts_online(client_and_other_device)
def test_role_change_pushes_device_role_event(client_and_other_device)
def test_admin_assign_requires_confirmation_value(client)   # form flag confirm=1
def test_notice_goes_to_target_device(client_and_other_device)
def test_block_and_unblock_from_api(client_and_other_device)
def test_owner_transfer_demotes_previous(client_and_other_device)
```

- [ ] **Step 2: Прогнать — падают**

- [ ] **Step 3: Маршруты**

Все действия — `_owner_only`, всё принимает urlencoded-форму + CSRF. Уведомление — ≤ 200 символов, пустое отвергается 400.

- [ ] **Step 4: Прогнать**

- [ ] **Step 5: Коммит**

### Task 5: Страница устройств и пункт меню

**Files:**
- Create: `web/templates/devices.html`
- Modify: `web/templates/base.html`
- Test: `tests/test_devices.py`

**Interfaces:**
- Consumes: Task 4.
- Produces: `GET /devices` (200 главному), пункт навигации `data-page="devices"`, шаблоны строк и модалок.

- [ ] **Step 1: Тесты**

```python
def test_devices_page_renders_rows_and_role_chips(client_and_other_device)
def test_devices_nav_hidden_for_guest_and_assigned_admin(client_and_other_device)
```

- [ ] **Step 2: Прогнать — падают**

- [ ] **Step 3: Шаблон и меню**

Строка: точка онлайн, заголовок «Браузер · ОС», капсула (`главный` зелёная, `админ`/`гость` жёлто-оранжевые), IP, мета-строка, кнопки. Ниже — блок «Заблокированные». Модалки — `<template>` для `openTemplateModal`.

- [ ] **Step 4: Прогнать**

- [ ] **Step 5: Коммит**

### Task 6: Клиент — SSE, кнопки, пуш, мета браузера

**Files:**
- Create: `web/static/devices.js`
- Modify: `web/templates/devices.html` (подключение скрипта)

**Interfaces:**
- Consumes: Task 4 (`/api/devices*`), Task 5 (DOM-хуки).

- [ ] **Step 1: Скрипт**

Подключение `EventSource('/api/devices/events')`, перерисовка списка без перезагрузки, кнопки ролей/блокировки/уведомления/передачи главного, сбор мета браузера (`screen`, `devicePixelRatio`, `Intl` TZ, языки, `hardwareConcurrency`, `deviceMemory`, `connection`, `maxTouchPoints`, WebGL, Client Hints) через `POST /api/devices/hello`.

- [ ] **Step 2: Пуш в `app.js`**

Обработчик `device.notice`: оверлей сверху, выезд, 3 секунды, уход анимацией; скрытая вкладка ждёт `visibilitychange`. `device.blocked` — переход на 403 без переподключения, `device.role_changed` — обновление чипа.

- [ ] **Step 3: Прогон в браузере**

Открыть `/devices` на 127.0.0.1 и на LAN-адресе, проверить живое обновление при подключении телефона.

### Task 7: Стили

**Files:**
- Modify: `web/static/style.css`

- [ ] **Step 1: Стили**

Карточки устройств, капсулы (`.role-chip.owner/admin/guest/blocked`), анимация `@keyframes push-in/push-out`, адаптив для 360 px.

### Task 8: Проверка и документация

**Files:**
- Modify: `docs/WORKLOG.md`, `INSTALL-NOTES.md`

- [ ] **Step 1: Полный прогон затронутых тестов**

Run: `.venv\Scripts\python.exe -m pytest tests/test_devices.py tests/test_web.py tests/test_public_access.py tests/test_guest_policy.py tests/test_api_events.py -q`
Expected: все зелёные.

- [ ] **Step 2: ruff**

Run: `.venv\Scripts\python.exe -m ruff check .`
Expected: `All checks passed!`

- [ ] **Step 3: Живая проверка на работающей панели** (порт 4433, без остановки).

- [ ] **Step 4: Запись в WORKLOG и INSTALL-NOTES.**
