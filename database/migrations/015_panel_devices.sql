-- 015_panel_devices.sql — устройства панели: роль, блокировка, мета, уведомления.
--
-- Отдельная таблица нужна потому, что сессия панели безлична: подписанная
-- cookie без идентичности. Здесь живёт идентичность устройства, его роль и
-- блокировка, а также очередь уведомлений для закрытых вкладок.

CREATE TABLE IF NOT EXISTS panel_devices (
    id          TEXT PRIMARY KEY,
    first_seen  REAL NOT NULL,
    last_seen   REAL NOT NULL,
    last_ip     TEXT NOT NULL DEFAULT '',
    user_agent  TEXT NOT NULL DEFAULT '',
    meta        TEXT NOT NULL DEFAULT '',
    role        TEXT NOT NULL DEFAULT 'guest' CHECK (role IN ('guest', 'admin')),
    blocked     INTEGER NOT NULL DEFAULT 0,
    blocked_at  REAL,
    last_path   TEXT NOT NULL DEFAULT '',
    login_count INTEGER NOT NULL DEFAULT 0,
    seen_login  INTEGER NOT NULL DEFAULT 0
);

CREATE INDEX IF NOT EXISTS ix_panel_devices_last_seen
    ON panel_devices(last_seen DESC);

CREATE INDEX IF NOT EXISTS ix_panel_devices_blocked
    ON panel_devices(blocked);

CREATE TABLE IF NOT EXISTS panel_notices (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    device_id    TEXT NOT NULL,
    text         TEXT NOT NULL,
    created_at   REAL NOT NULL,
    expires_at   REAL NOT NULL,
    delivered_at REAL
);

CREATE INDEX IF NOT EXISTS ix_panel_notices_pending
    ON panel_notices(device_id, delivered_at);
