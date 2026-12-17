"""Telegram-бот: уведомления и пульт панели с телефона.

Бот поднимается вместе с панелью, если сохранён токен. Первый раз
администратор получает в настройках короткий код и отправляет боту
`/start <код>`; id его профиля сохраняется, и дальше бот не спрашивает
вход. Сообщения уходят только этому id. Токен шифруется ключом хранилища,
наружу и в журнал не попадает.

Кроме уведомлений бот показывает состояние панели и управляет доступом
устройств: список, блокировка, роли, передача главного, уведомление на
экран. Действия идут через тот же реестр устройств, что и страница
«Устройства», поэтому браузер и бот видят одно состояние.
"""

from __future__ import annotations

import asyncio
import json
import re
import secrets
import time
from contextlib import suppress
from datetime import datetime, timezone
from typing import Any
from urllib.parse import urlsplit

import httpx

from core import accounts as repo
from core import alerts_view
from core import devices as device_repo
from core import runtime_settings
from core.config import Settings
from core.crypto import Vault
from core.db import Database, get_setting, set_setting
from core.errors import ConflictError, FloodWait, HolderError
from core.events import log_event
from core.network_service import NetworkService

TOKEN_KEY = "alerts.bot_token_enc"
ADMIN_KEY = "alerts.admin_id"
ENABLED_KEY = "alerts.enabled"
USERNAME_KEY = "alerts.bot_username"
ERROR_KEY = "alerts.last_error"
CHANNELS_KEY = "alerts.channels_enc"
DIGEST_DAY_KEY = "alerts.digest_day"
TOKEN_AAD = "alerts:bot_token"
CHANNELS_AAD = "alerts:channels"
BIND_TTL = 600
POLL_SECONDS = 5
RECONNECT_SECONDS = 20
TOKEN_RE = re.compile(r"^\d{5,15}:[A-Za-z0-9_-]{20,}$")
MESSAGE_LIMIT = 3500
BATCH_LIMIT = 10

ERROR_EVENTS = {
    "job_failed",
    "sync_failed",
    "sync_crashed",
    "integrity_mismatch",
    "panel_export_failed",
    "panel_import_failed",
    "maintenance_failed",
}
SKIP_EVENTS = {"tdata_preview_expired"}
SECTION_BY_EVENT = {
    "job_failed": "Очередь задач",
    "sync_failed": "Синхронизация",
    "sync_crashed": "Синхронизация",
    "integrity_mismatch": "База данных",
    "panel_export_failed": "Перенос данных",
    "panel_import_failed": "Перенос данных",
    "maintenance_failed": "База данных",
    "tdata_import": "Импорт аккаунтов",
}
OPERATION_BY_EVENT = {
    "job_failed": "Задача",
    "sync_failed": "Синхронизация",
    "sync_crashed": "Синхронизация",
    "integrity_mismatch": "Проверка целостности БД",
    "panel_export_failed": "Экспорт панели",
    "panel_import_failed": "Импорт панели",
    "maintenance_failed": "Обслуживание БД",
    "tdata_import": "Импорт TData",
}
EVENT_LABELS = {
    "job_failed": "Задача",
    "sync_failed": "Синхронизация",
    "sync_crashed": "Синхронизация",
    "account_quarantined": "Карантин",
    "account_banned": "Бан",
    "session_revoked": "Сессия завершена",
    "tdata_import": "Импорт TData",
    "integrity_mismatch": "Целостность базы",
    "panel_login_failed": "Вход в панель",
    "panel_device_blocked": "Блокировка устройства",
    "panel_device_unblocked": "Разблокировка устройства",
    "panel_device_role": "Роль устройства",
    "panel_device_owner": "Передача главного",
    "panel_device_notice": "Уведомление устройству",
    "panel_device_removed": "Устройство удалено",
    "maintenance_failed": "Обслуживание базы",
    "panel_export_failed": "Экспорт панели",
    "panel_import_failed": "Импорт панели",
}


class AlertsService:
    """Держит подключение бота и рассылает события из журнала."""

    def __init__(
        self,
        db: Database,
        vault: Vault,
        settings: Settings,
        network: NetworkService,
    ) -> None:
        self._db = db
        self._vault = vault
        self._settings = settings
        self._network = network
        self._token = self._load_token()
        self._admin_id = self._load_admin()
        self._enabled = self._load_enabled()
        self._channels = self._load_channels()
        self._bot_username = get_setting(db.conn, USERNAME_KEY) or ""
        self._last_error = get_setting(db.conn, ERROR_KEY) or ""
        self._bind_code = ""
        self._bind_until = 0.0
        self._last_log_id = 0
        self._client: Any = None
        self._stop = False
        self._wake = asyncio.Event()
        self._devices: Any = None
        self._started_at = 0.0

    def attach_devices(self, registry: Any, *, started_at: float | None = None) -> None:
        """Подключить реестр устройств: бот читает и меняет тот же список."""
        self._devices = registry
        self._started_at = float(started_at or time.time())

    def autobackup_target(self) -> tuple[str, str]:
        """Токен бота и привязанный чат для фоновой автовыгрузки архива."""
        return self._token, self._admin_id

    def status(self) -> dict[str, Any]:
        """Публичное состояние для страницы настроек."""
        left = max(0, int(self._bind_until - time.time())) if self._bind_code else 0
        return {
            "configured": bool(self._token),
            "enabled": self._enabled,
            "bound": bool(self._admin_id),
            "admin_id": self._admin_id,
            "bot_username": self._bot_username,
            "bind_code": self._bind_code if left else "",
            "bind_seconds": left,
            "last_error": self._last_error,
            "api_configured": self._settings.api_configured,
            "running": bool(self._client is not None and getattr(self._client, "is_connected", lambda: False)()),
            "channels": {
                "webhook": bool(self._channels.get("webhook")),
                "ntfy": bool(self._channels.get("ntfy")),
                "gotify": bool(self._channels.get("gotify")),
            },
            "digest": bool(self._channels.get("digest")),
            "digest_hour": int(self._channels.get("digest_hour", 9)),
        }

    def apply(self, token: str | None, enabled: bool) -> None:
        """Сохранить токен и переключатель, затем перезапустить бота."""
        value = (token or "").strip()
        if value:
            if not TOKEN_RE.match(value):
                raise ConflictError("Токен бота должен быть вида 123456:AA…")
            if value != self._token:
                self._admin_id = ""
                self._bind_code = ""
                self._bind_until = 0.0
                set_setting(self._db.conn, ADMIN_KEY, "")
            self._token = value
            self._bot_username = ""
            set_setting(self._db.conn, USERNAME_KEY, "")
            set_setting(self._db.conn, TOKEN_KEY, self._vault.encrypt(
                value.encode("utf-8"), TOKEN_AAD
            ).hex())
        self._enabled = bool(enabled)
        set_setting(self._db.conn, ENABLED_KEY, "1" if enabled else "0")
        self._set_error("")
        self._request_restart()

    def apply_channels(
        self,
        *,
        webhook: str = "",
        ntfy: str = "",
        gotify: str = "",
        digest: bool = False,
        digest_hour: int = 9,
        clear: set[str] | None = None,
    ) -> None:
        """Сохранить внешние каналы; пустое поле без clear оставляет прежний URL."""
        clear = clear or set()
        values = dict(self._channels)
        for name, raw in (("webhook", webhook), ("ntfy", ntfy), ("gotify", gotify)):
            if name in clear:
                values[name] = ""
            elif (raw or "").strip():
                values[name] = _channel_url(raw, name)
        if not 0 <= int(digest_hour) <= 23:
            raise ConflictError("Час дайджеста должен быть от 0 до 23")
        values["digest"] = bool(digest)
        values["digest_hour"] = int(digest_hour)
        self._channels = values
        self._save_channels()
        self._wake.set()

    def _external_configured(self) -> bool:
        return any(self._channels.get(name) for name in ("webhook", "ntfy", "gotify"))

    def _load_channels(self) -> dict[str, Any]:
        raw = get_setting(self._db.conn, CHANNELS_KEY)
        if not raw:
            return {"webhook": "", "ntfy": "", "gotify": "", "digest": False, "digest_hour": 9}
        try:
            data = json.loads(
                self._vault.decrypt(bytes.fromhex(raw), CHANNELS_AAD).decode("utf-8")
            )
        except Exception:  # noqa: BLE001 — повреждённые каналы просто выключаем
            return {"webhook": "", "ntfy": "", "gotify": "", "digest": False, "digest_hour": 9}
        if not isinstance(data, dict):
            data = {}
        try:
            hour = int(data.get("digest_hour", 9))
        except (TypeError, ValueError):
            hour = 9
        return {
            "webhook": str(data.get("webhook") or ""),
            "ntfy": str(data.get("ntfy") or ""),
            "gotify": str(data.get("gotify") or ""),
            "digest": bool(data.get("digest")),
            "digest_hour": hour if 0 <= hour <= 23 else 9,
        }

    def _save_channels(self) -> None:
        payload = json.dumps(self._channels, ensure_ascii=False, sort_keys=True).encode("utf-8")
        set_setting(
            self._db.conn, CHANNELS_KEY,
            self._vault.encrypt(payload, CHANNELS_AAD).hex(),
        )

    def start_binding(self) -> str:
        """Выдать одноразовый код для привязки профиля администратора."""
        if not self._token:
            raise ConflictError("Сначала сохраните токен бота")
        if self._admin_id:
            raise ConflictError("Администратор уже привязан")
        if not self._settings.api_configured:
            raise ConflictError("Нужны TG_API_ID и TG_API_HASH в .env")
        code = f"{secrets.randbelow(1_000_000):06d}"
        self._bind_code = code
        self._bind_until = time.time() + BIND_TTL
        self._wake.set()
        return code

    def unbind(self) -> None:
        """Забыть администратора; следующий /start снова попросит код."""
        self._admin_id = ""
        self._bind_code = ""
        self._bind_until = 0.0
        set_setting(self._db.conn, ADMIN_KEY, "")
        self._request_restart()

    def stop_sync(self) -> None:
        """Попросить цикл остановиться (для lifespan)."""
        self._stop = True
        self._wake.set()

    async def send_test(self) -> None:
        """Проверить Telegram-бота и/или внешние каналы."""
        text = "Проверка связи: панель на связи."
        sent = False
        errors: list[str] = []
        if self._admin_id:
            client = self._client
            if client is None or not getattr(client, "is_connected", lambda: False)():
                errors.append("бот ещё не подключился")
            else:
                try:
                    await client.send_message(int(self._admin_id), text, link_preview=False)
                    sent = True
                except Exception as exc:
                    errors.append(self._describe(exc))
        if self._external_configured():
            failures = await self._send_external(text)
            if failures:
                errors.append("внешние каналы: " + ", ".join(failures))
            else:
                sent = True
        if errors:
            raise ConflictError("; ".join(errors))
        if not sent:
            raise ConflictError("Сначала привяжите администратора или настройте внешний канал")

    async def stop(self) -> None:
        """Остановить бота и закрыть соединение."""
        self.stop_sync()
        await self._disconnect()

    async def run(self) -> None:
        """Супервизор бота плюс независимая рассылка во внешние каналы."""
        self._last_log_id = self._max_log_id()
        dispatcher = asyncio.create_task(self._dispatch_loop())
        try:
            while not self._stop:
                if not self._token or not self._settings.api_configured:
                    await self._wait(30)
                    continue
                try:
                    await self._connected()
                except asyncio.CancelledError:
                    raise
                except FloodWait as exc:
                    self._set_error(f"Telegram просит подождать {exc.seconds} с")
                    await self._wait(min(max(exc.seconds, 5), 300))
                except Exception as exc:  # noqa: BLE001 — бот не должен ронять панель
                    self._set_error(self._describe(exc))
                    if self._stop:
                        break
                    await self._wait(RECONNECT_SECONDS)
                finally:
                    await self._disconnect()
                if self._wake.is_set():
                    self._wake.clear()
                else:
                    await self._wait(1)
        finally:
            dispatcher.cancel()
            with suppress(asyncio.CancelledError):
                await dispatcher

    async def _connected(self) -> None:
        from telethon import TelegramClient, events
        from telethon.sessions import StringSession

        api_id, api_hash = self._settings.api_id, self._settings.api_hash
        if api_id is None or not api_hash:
            raise RuntimeError("Telegram API не настроен")
        client = TelegramClient(
            StringSession(),
            api_id,
            api_hash,
            timeout=15,
            connection_retries=1,
            request_retries=1,
            **self._network.connection_kwargs(),
        )
        self._client = client
        client.add_event_handler(self._on_message, events.NewMessage(incoming=True))
        client.add_event_handler(self._on_callback, events.CallbackQuery())
        await client.start(bot_token=self._token)  # type: ignore[misc]
        me = await client.get_me()
        username = getattr(me, "username", "") or ""
        if username != self._bot_username:
            self._bot_username = username
            set_setting(self._db.conn, USERNAME_KEY, username)
        self._set_error("")
        self._last_log_id = self._max_log_id()
        await client.run_until_disconnected()  # type: ignore[misc]

    async def _dispatch_loop(self) -> None:
        """Опрашивать журнал независимо от состояния Telegram-бота."""
        while not self._stop:
            await asyncio.sleep(POLL_SECONDS)
            try:
                text = self._collect()
            except Exception:  # noqa: BLE001, S112 — журнал может быть занят
                continue
            if text:
                if self._admin_id and self._client is not None and getattr(
                    self._client, "is_connected", lambda: False
                )():
                    try:
                        await self._client.send_message(
                            int(self._admin_id), text, link_preview=False, parse_mode="html"
                        )
                    except FloodWait:
                        self._set_error("Telegram временно ограничил уведомления")
                    except Exception as exc:  # noqa: BLE001
                        self._set_error(f"Уведомление не отправлено: {type(exc).__name__}")
                if self._external_configured():
                    try:
                        await self._send_external(text)
                    except Exception as exc:  # noqa: BLE001 — рассылка не должна умирать
                        self._set_error(f"Внешние каналы: {type(exc).__name__}")
            try:
                await self._maybe_digest()
            except Exception as exc:  # noqa: BLE001
                self._set_error(f"Дайджест: {type(exc).__name__}")

    async def _send_external(self, text: str) -> list[str]:
        """Разослать текст в webhook/ntfy/Gotify; вернуть имена сбойных каналов."""
        text = alerts_view.to_plain(text)
        failures: list[str] = []
        async with httpx.AsyncClient(timeout=10, follow_redirects=False) as client:
            tasks = []
            if self._channels.get("webhook"):
                tasks.append(("webhook", self._post_webhook(client, str(self._channels["webhook"]), text)))
            if self._channels.get("ntfy"):
                tasks.append(("ntfy", self._post_ntfy(client, str(self._channels["ntfy"]), text)))
            if self._channels.get("gotify"):
                tasks.append(("gotify", self._post_gotify(client, str(self._channels["gotify"]), text)))
            for name, task in tasks:
                try:
                    await task
                except Exception as exc:  # noqa: BLE001 — один канал не блокирует другие
                    failures.append(name)
                    try:
                        log_event(
                            self._db.conn, "warn", "alerts_channel_failed",
                            channel=name, error=type(exc).__name__,
                        )
                    except Exception:  # noqa: BLE001, S110
                        pass
        if failures:
            self._set_error("Не отправлено: " + ", ".join(failures))
        return failures

    async def _post_webhook(self, client: httpx.AsyncClient, url: str, text: str) -> None:
        response = await client.post(url, json={"title": "Holder Sfera", "text": text, "source": "holder"})
        response.raise_for_status()

    async def _post_ntfy(self, client: httpx.AsyncClient, url: str, text: str) -> None:
        response = await client.post(
            url, content=text.encode("utf-8"),
            headers={"Title": "Holder Sfera", "Tags": "warning"},
        )
        response.raise_for_status()

    async def _post_gotify(self, client: httpx.AsyncClient, url: str, text: str) -> None:
        response = await client.post(
            url, json={"title": "Holder Sfera", "message": text, "priority": 5}
        )
        response.raise_for_status()

    async def _maybe_digest(self) -> None:
        if not self._enabled or not self._channels.get("digest"):
            return
        now = datetime.now(timezone.utc)
        if now.hour < int(self._channels.get("digest_hour", 9)):
            return
        today = now.date().isoformat()
        if get_setting(self._db.conn, DIGEST_DAY_KEY) == today:
            return
        set_setting(self._db.conn, DIGEST_DAY_KEY, today)
        text = "<b>Сводка Holder Sfera за сутки</b>\n\n" + self._status_html()
        if self._admin_id and self._client is not None and getattr(
            self._client, "is_connected", lambda: False
        )():
            try:
                await self._client.send_message(
                    int(self._admin_id), text, link_preview=False, parse_mode="html"
                )
            except Exception as exc:  # noqa: BLE001
                self._set_error(f"Дайджест не отправлен: {type(exc).__name__}")
        if self._external_configured():
            await self._send_external(text)

    def _collect(self) -> str | None:
        """Забрать новые события и собрать одно сообщение."""
        if not self._enabled or (not self._admin_id and not self._external_configured()):
            self._last_log_id = self._max_log_id()
            return None
        rows = self._db.conn.execute(
            "SELECT id, ts, level, event, account_id, meta FROM logs "
            "WHERE id > ? ORDER BY id LIMIT 50",
            (self._last_log_id,),
        ).fetchall()
        if not rows:
            return None
        lines: list[str] = []
        for row in rows:
            self._last_log_id = int(row["id"])
            text = self._format(row)
            if text:
                lines.append(text)
        if not lines:
            return None
        shown = lines[:BATCH_LIMIT]
        rest = len(lines) - len(shown)
        if rest > 0:
            shown.append(f"… и ещё {rest}")
        text = "\n\n".join(shown)
        return text[:MESSAGE_LIMIT]

    def _format(self, row: Any) -> str | None:
        event = str(row["event"])
        level = str(row["level"])
        if level not in ("warn", "error", "info"):
            return None
        meta = _meta(row["meta"])
        account = alerts_view.esc(self._account_label(row["account_id"]))
        error_text = self._error_alert(row, meta, event, level)
        if error_text is not None:
            return error_text
        if event in ERROR_EVENTS:
            return None
        if event == "account_quarantined":
            reason = alerts_view.esc(meta.get("reason") or "PEER_FLOOD")
            return _card(f"🟠 <b>Карантин</b> · {account}",
                         f"{reason} · пауза {alerts_view.esc(meta.get('hours', 24))} ч")
        if event == "job_failed":
            kind = alerts_view.esc(meta.get("kind") or "задача")
            error = alerts_view.esc(meta.get("error") or "неизвестная ошибка")
            prefix = "Бан" if "заблокирован" in str(error).lower() else "Сбой"
            return _card(f"🔴 <b>{prefix}</b> · {account}", f"{kind} — {error}")
        if event == "sync_failed":
            return _card("🔁 <b>Синхронизация не удалась</b>",
                         alerts_view.esc(meta.get("error", "подробности в журнале")))
        if event == "sync_crashed":
            return _card("🔁 <b>Синхронизация остановилась</b>", "подробности в журнале")
        if event == "session_revoked":
            return _card(f"🚪 <b>Сессия завершена</b> · {account}",
                         alerts_view.esc(meta.get("app") or "клиент"))
        if event == "tdata_import" and level in ("warn", "error"):
            code = alerts_view.esc(meta.get("error_code") or "ошибка импорта")
            detail = alerts_view.esc(meta.get("detail") or "")
            return _card(f"📥 <b>Импорт TData</b> · {code}", detail)
        if event == "integrity_mismatch":
            return _card("🧨 <b>База изменялась вне панели</b>",
                         "Проверьте журнал: изменения шли мимо панели.")
        if event == "panel_login_failed":
            return _card("🔑 <b>Вход в панель не удался</b>",
                         alerts_view.esc(meta.get("ip", "неизвестный адрес")))
        return None

    def _error_alert(self, row: Any, meta: dict[str, Any], event: str, level: str) -> str | None:
        """Единый шаблон ошибки: заголовок, место, привязка и время."""
        if event.startswith("alerts_") or event in SKIP_EVENTS:
            return None
        if level not in ("warn", "error"):
            return None
        ok = meta.get("ok")
        structured = bool(meta.get("section") or meta.get("error_code") or ok is False)
        if not structured and event not in ERROR_EVENTS:
            return None
        partial = ok is True
        if partial:
            if not runtime_settings.alert_on_partial(self._db.conn):
                return None
        elif not runtime_settings.alert_on_error(self._db.conn):
            return None
        operation = OPERATION_BY_EVENT.get(event) or str(meta.get("operation") or event)
        code = meta.get("error_code")
        section = meta.get("section") or SECTION_BY_EVENT.get(event) or "Система"
        subject = meta.get("subject_label")
        if not subject:
            subject = "без привязки" if row["account_id"] is None else self._account_label(row["account_id"])
        stamp = row["ts"] if "ts" in row.keys() else ""
        head = f"🔴 <b>Ошибка · {alerts_view.esc(operation)}</b>"
        if code:
            head += f" — <code>{alerts_view.esc(code)}</code>"
        return _card(
            head,
            f"{alerts_view.esc(section)} · {alerts_view.esc(subject)}",
            alerts_view.esc(_stamp(stamp)),
        )

    async def _on_message(self, event: Any) -> None:
        if not getattr(event, "is_private", False):
            return
        command, arg = _command(getattr(event, "raw_text", "") or "")
        sender = str(getattr(event, "sender_id", "") or "")
        if not sender:
            return
        if not self._admin_id:
            if command == "/start":
                if (arg and self._bind_code and arg == self._bind_code
                        and time.time() <= self._bind_until):
                    self._admin_id = sender
                    self._bind_code = ""
                    self._bind_until = 0.0
                    self._last_log_id = self._max_log_id()
                    set_setting(self._db.conn, ADMIN_KEY, sender)
                    self._set_error("")
                    await self._reply(
                        event,
                        "<b>Готово.</b> Теперь панель под рукой.\n\n" + alerts_view.help_card(),
                        self._buttons([[("Статус", "st"), ("Устройства", "dv")]]),
                    )
                    return
                await self._reply(
                    event,
                    "Нужен код из панели: Настройки → Уведомления → Получить код.",
                )
            return
        if sender != self._admin_id:
            if command == "/start":
                await self._reply(event, "Это личный бот панели.")
            return
        await self._dispatch(event, command, arg)

    async def _dispatch(self, event: Any, command: str, arg: str) -> None:
        """Команды пульта: статус, устройства, доступ."""
        if command in ("/start", "/help", "/menu"):
            state = "включены" if self._enabled else "выключены в настройках панели"
            await self._reply(
                event,
                f"<b>Уведомления</b> {state}\n\n" + alerts_view.help_card(),
                self._buttons([[("Статус", "st"), ("Устройства", "dv")]]),
            )
        elif command in ("/status", "/s"):
            await self._reply(event, self._status_html(), self._status_buttons())
        elif command in ("/devices", "/d"):
            await self._reply(event, self._devices_html(), self._devices_buttons())
        elif command == "/device":
            device = self._pick(arg)
            if device is None:
                await self._reply(event, self._no_device(), self._devices_buttons())
                return
            await self._reply(event, self._card_html(device), self._card_buttons(device))
        elif command == "/block":
            device = self._pick(arg)
            if device is None:
                await self._reply(event, self._no_device(), self._devices_buttons())
                return
            index = self._index_of(device)
            problem = self._block_reason(device)
            if problem:
                await self._reply(event, f"<b>Нельзя</b>\n{alerts_view.esc(problem)}")
                return
            await self._reply(
                event, alerts_view.confirm_block(device, index),
                self._buttons([[("Да, заблокировать", f"db!:{device.id[:8]}"),
                                ("Отмена", f"dc:{device.id[:8]}")]]),
            )
        elif command == "/unblock":
            device = self._pick(arg)
            if device is None:
                await self._reply(event, self._no_device(), self._devices_buttons())
                return
            note = self._set_blocked(device, False)
            await self._reply(event, self._card_html(device, note), self._card_buttons(device))
        elif command == "/admin":
            device = self._pick(arg)
            if device is None:
                await self._reply(event, self._no_device(), self._devices_buttons())
                return
            index = self._index_of(device)
            await self._reply(
                event, alerts_view.confirm_admin(device, index),
                self._buttons([[("Да, админом", f"da!:{device.id[:8]}"),
                                ("Отмена", f"dc:{device.id[:8]}")]]),
            )
        elif command == "/guest":
            device = self._pick(arg)
            if device is None:
                await self._reply(event, self._no_device(), self._devices_buttons())
                return
            note = self._set_role(device, device_repo.ROLE_GUEST)
            await self._reply(event, self._card_html(device, note), self._card_buttons(device))
        elif command == "/owner":
            device = self._pick(arg)
            if device is None:
                await self._reply(event, self._no_device(), self._devices_buttons())
                return
            owner = device_repo.owner_id(self._db.conn)
            current = device_repo.label(device_repo.get(self._db.conn, owner)) if owner else ""
            index = self._index_of(device)
            await self._reply(
                event, alerts_view.confirm_owner(device, index, current=current or None),
                self._buttons([[("Да, передать", f"do!:{device.id[:8]}"),
                                ("Отмена", f"dc:{device.id[:8]}")]]),
            )
        elif command == "/notice":
            device = self._pick(arg)
            text = arg.split(maxsplit=1)[1] if len(arg.split(maxsplit=1)) > 1 else ""
            if device is None or not text:
                await self._reply(event, "Формат: <code>/notice 2 текст уведомления</code>")
                return
            note = self._send_notice(device, text)
            await self._reply(event, self._card_html(device, note), self._card_buttons(device))
        elif command == "/stop":
            self._enabled = False
            set_setting(self._db.conn, ENABLED_KEY, "0")
            await self._reply(event, "Уведомления выключены. Включить можно в настройках панели.")
        else:
            await self._reply(
                event, "Не знаю такую команду.\n\n" + alerts_view.help_card(),
                self._buttons([[("Статус", "st"), ("Устройства", "dv")]]),
            )

    async def _on_callback(self, event: Any) -> None:
        """Нажатия на кнопки: те же действия, без набора команд."""
        sender = str(getattr(event, "sender_id", "") or "")
        if not self._admin_id or sender != self._admin_id:
            await self._answer(event, "Доступ только у привязанного администратора")
            return
        raw = getattr(event, "data", b"")
        data = raw.decode("utf-8", "replace") if isinstance(raw, (bytes, bytearray)) else str(raw or "")

        note = ""
        if data in ("st", "status"):
            html, buttons = self._status_html(), self._status_buttons()
        elif data in ("dv", "devices"):
            html, buttons = self._devices_html(), self._devices_buttons()
        else:
            action, _, prefix = data.partition(":")
            device = self._find(prefix)
            if device is None:
                await self._answer(event, "Устройство не найдено")
                await self._edit(event, self._devices_html(), self._devices_buttons())
                return
            index = self._index_of(device)
            if action == "dc":
                html, buttons = self._card_html(device), self._card_buttons(device)
            elif action == "db":
                html = alerts_view.confirm_block(device, index)
                buttons = self._buttons([[("Да, заблокировать", f"db!:{prefix}"),
                                          ("Отмена", f"dc:{prefix}")]])
            elif action == "db!":
                note = self._set_blocked(device, True) or "Заблокировано"
                html, buttons = self._card_html(device, note), self._card_buttons(device)
            elif action == "du":
                note = self._set_blocked(device, False) or "Разблокировано"
                html, buttons = self._card_html(device, note), self._card_buttons(device)
            elif action == "da":
                html = alerts_view.confirm_admin(device, index)
                buttons = self._buttons([[("Да, админом", f"da!:{prefix}"),
                                          ("Отмена", f"dc:{prefix}")]])
            elif action == "da!":
                note = self._set_role(device, device_repo.ROLE_ADMIN) or "Права: админ"
                html, buttons = self._card_html(device, note), self._card_buttons(device)
            elif action == "dg":
                note = self._set_role(device, device_repo.ROLE_GUEST) or "Права: гость"
                html, buttons = self._card_html(device, note), self._card_buttons(device)
            elif action == "do":
                owner = device_repo.owner_id(self._db.conn)
                current = device_repo.label(device_repo.get(self._db.conn, owner)) if owner else ""
                html = alerts_view.confirm_owner(device, index, current=current or None)
                buttons = self._buttons([[("Да, передать", f"do!:{prefix}"),
                                          ("Отмена", f"dc:{prefix}")]])
            elif action == "do!":
                note = self._transfer_owner(device)
                html, buttons = self._card_html(device, note), self._card_buttons(device)
            else:
                html, buttons = self._devices_html(), self._devices_buttons()
        await self._answer(event, note or "Готово")
        await self._edit(event, html, buttons)

    async def _reply(self, event: Any, text: str, buttons: Any = None) -> None:
        kwargs: dict[str, Any] = {"parse_mode": "html", "link_preview": False}
        if buttons:
            kwargs["buttons"] = buttons
        try:
            await event.reply(text, **kwargs)
        except TypeError:
            # Двойник события в тестах принимает только текст.
            with suppress(TypeError):
                await event.reply(text)
        except Exception:  # noqa: BLE001, S110 — ответ не должен ломать приём
            pass

    async def _edit(self, event: Any, text: str, buttons: Any = None) -> None:
        kwargs: dict[str, Any] = {"parse_mode": "html", "link_preview": False}
        if buttons:
            kwargs["buttons"] = buttons
        try:
            await event.edit(text, **kwargs)
        except TypeError:
            with suppress(TypeError):
                await event.edit(text)
        except Exception:  # noqa: BLE001, S110 — сообщение могло устареть
            pass

    async def _answer(self, event: Any, text: str) -> None:
        with suppress(Exception):
            await event.answer(text[:190])

    @staticmethod
    def _buttons(rows: list[list[tuple[str, str]]]) -> Any:
        """Инлайн-кнопки Telethon; без Telethon (тесты) — None."""
        if not rows:
            return None
        try:
            from telethon import Button
        except Exception:  # noqa: BLE001 — тесты форматирования идут без Telethon
            return None
        return [[Button.inline(label, data.encode("utf-8")) for label, data in row] for row in rows]

    def _status_html(self) -> str:
        return alerts_view.status_card(self._status_snapshot())

    def _status_buttons(self) -> Any:
        return self._buttons([[("Обновить", "st"), ("Устройства", "dv")]])

    def _devices_html(self) -> str:
        return alerts_view.devices_card(
            self._rows(), online=self._online(),
            owner=device_repo.owner_id(self._db.conn), now=time.time(),
        )

    def _devices_buttons(self) -> Any:
        rows: list[list[tuple[str, str]]] = []
        chunk: list[tuple[str, str]] = []
        for index, device in enumerate(self._rows()[:10], 1):
            chunk.append((str(index), f"dc:{device.id[:8]}"))
            if len(chunk) == 5:
                rows.append(chunk)
                chunk = []
        if chunk:
            rows.append(chunk)
        rows.append([("Обновить", "dv"), ("Статус", "st")])
        return self._buttons(rows)

    def _card_html(self, device: Any, note: str = "") -> str:
        index = self._index_of(device) or 1
        fresh = device_repo.get(self._db.conn, device.id) or device
        card = alerts_view.device_card(
            fresh, index=index, owner=device_repo.owner_id(self._db.conn),
            online=fresh.id in self._online(), now=time.time(),
        )
        if note:
            return f"<b>{alerts_view.esc(note)}</b>\n\n{card}"
        return card

    def _card_buttons(self, device: Any) -> Any:
        prefix = device.id[:8]
        owner = device_repo.owner_id(self._db.conn)
        rows: list[list[tuple[str, str]]] = []
        if owner != device.id:
            rows.append([(
                ("Разблокировать", f"du:{prefix}") if device.blocked
                else ("Заблокировать", f"db:{prefix}")
            )])
            role = ("Сделать гостем", f"dg:{prefix}") if device.role == device_repo.ROLE_ADMIN \
                else ("Сделать админом", f"da:{prefix}")
            rows.append([role, ("Сделать главным", f"do:{prefix}")])
        rows.append([("← Список", "dv")])
        return self._buttons(rows)

    def _no_device(self) -> str:
        return (
            "<b>Устройство не найдено</b>\n"
            "Номер берётся из последнего списка. Откройте /devices и повторите."
        )

    def _rows(self) -> list[Any]:
        return device_repo.list_devices(self._db.conn) if self._devices else []

    def _online(self) -> set[str]:
        return self._devices.hub.online() if self._devices else set()

    def _find(self, prefix: str) -> Any | None:
        if not prefix:
            return None
        for device in self._rows():
            if device.id.startswith(prefix):
                return device
        return None

    def _index_of(self, device: Any) -> int:
        for index, row in enumerate(self._rows(), 1):
            if row.id == device.id:
                return index
        return 0

    def _pick(self, arg: str) -> Any | None:
        token = (arg or "").split()[0] if arg else ""
        if not token.isdigit():
            return None
        index = int(token)
        rows = self._rows()
        if 1 <= index <= len(rows):
            return rows[index - 1]
        return None

    def _block_reason(self, device: Any) -> str | None:
        """Почему блокировку из бота выполнить нельзя."""
        if self._devices is None:
            return "Реестр устройств недоступен: панель запущена без него."
        if device_repo.owner_id(self._db.conn) == device.id:
            return "Главного нельзя заблокировать — сначала передайте роль другому устройству."
        return None

    def _set_blocked(self, device: Any, blocked: bool) -> str | None:
        """Заблокировать или вернуть доступ; None — всё получилось."""
        problem = self._block_reason(device) if blocked else None
        if problem:
            return problem
        registry = self._devices
        device_repo.set_blocked(registry.conn, device.id, blocked)
        if blocked:
            registry.hub.send(device.id, "device.blocked", {"reason": "device_blocked"})
        registry.hub.broadcast()
        log_event(
            registry.conn, "warn" if blocked else "info",
            "panel_device_blocked" if blocked else "panel_device_unblocked",
            device=device.id, source="bot",
        )
        return None

    def _set_role(self, device: Any, role: str) -> str | None:
        """Сменить роль; главного понизить нельзя."""
        if self._devices is None:
            return "Реестр устройств недоступен: панель запущена без него."
        if device_repo.owner_id(self._devices.conn) == device.id:
            return "Это главное устройство — сначала передайте роль другому."
        device_repo.set_role(self._devices.conn, device.id, role)
        self._devices.hub.send(device.id, "device.role_changed", {"role": role})
        self._devices.hub.broadcast()
        log_event(self._devices.conn, "info", "panel_device_role",
                  device=device.id, role=role, source="bot")
        return None

    def _transfer_owner(self, device: Any) -> str | None:
        """Передать главного; прежний возвращается к своей роли."""
        if self._devices is None:
            return "Реестр устройств недоступен: панель запущена без него."
        registry = self._devices
        previous = device_repo.owner_id(registry.conn)
        registry.transfer(device.id)
        if previous and previous != device.id:
            registry.hub.send(previous, "device.role_changed", {"role": registry.get_role(previous)})
        registry.hub.send(device.id, "device.role_changed", {"role": device_repo.ROLE_OWNER})
        log_event(registry.conn, "info", "panel_device_owner", device=device.id, source="bot")
        return f"Главный · {device_repo.label(device)}"

    def _send_notice(self, device: Any, text: str) -> str | None:
        """Показать уведомление на устройстве; None — доставлено или в очереди."""
        if self._devices is None:
            return "Реестр устройств недоступен: панель запущена без него."
        value = " ".join((text or "").split())
        if not value:
            return "Пустое уведомление."
        if len(value) > device_repo.NOTICE_MAX:
            return f"Не длиннее {device_repo.NOTICE_MAX} символов."
        registry = self._devices
        notice_id = device_repo.queue_notice(registry.conn, device.id, value)
        live = registry.hub.send(
            device.id, "device.notice",
            {"id": notice_id, "text": value[: device_repo.NOTICE_MAX], "timeout": 3000},
        )
        if live:
            device_repo.mark_delivered(registry.conn, notice_id)
        log_event(registry.conn, "info", "panel_device_notice",
                  device=device.id, live=bool(live), source="bot")
        return None

    def _status_snapshot(self) -> dict[str, Any]:
        """Всё, что нужно для карточки статуса, одним снимком."""
        stats = repo.stats(self._db.conn)
        jobs = {"queued": 0, "running": 0, "failed": 0, "done": 0}
        for row in self._db.conn.execute("SELECT status, COUNT(*) AS n FROM jobs GROUP BY status"):
            jobs[str(row["status"])] = int(row["n"])
        rows = self._rows()
        online = self._online()
        owner = device_repo.owner_id(self._db.conn)
        owner_label = ""
        if owner:
            device = device_repo.get(self._db.conn, owner)
            owner_label = device_repo.label(device) if device else owner[:8]
        return {
            "address": self._settings.base_url,
            "uptime": alerts_view.duration(time.time() - self._started_at) if self._started_at else "",
            "accounts": stats,
            "jobs": jobs,
            "devices": {
                "total": len(rows),
                "online": sum(1 for device in rows if device.id in online),
                "blocked": sum(1 for device in rows if device.blocked),
            },
            "owner": owner_label,
            "alerts": {"enabled": self._enabled, "running": self._running(),
                       "error": self._last_error},
            "last_event": self._last_event(),
        }

    def _running(self) -> bool:
        client = self._client
        return bool(client is not None and getattr(client, "is_connected", lambda: False)())

    def _last_event(self) -> dict[str, Any] | None:
        row = self._db.conn.execute(
            "SELECT ts, level, event, account_id, meta FROM logs ORDER BY id DESC LIMIT 1"
        ).fetchone()
        if row is None:
            return None
        meta = _meta(row["meta"])
        label = EVENT_LABELS.get(str(row["event"]), str(row["event"]))
        if row["level"] == "error":
            label = f"ошибка · {label}"
        elif row["level"] == "warn":
            label = f"внимание · {label}"
        detail = ""
        if row["account_id"] is not None:
            detail = self._account_label(row["account_id"])
        if meta.get("error"):
            detail = f"{detail} · {meta['error']}" if detail else str(meta["error"])
        return {"ts": row["ts"], "label": label, "detail": detail[:160]}

    def _account_label(self, account_id: Any) -> str:
        if account_id is None:
            return "панель"
        try:
            row = repo.get_account(self._db.conn, int(account_id))
        except (TypeError, ValueError):
            return f"аккаунт #{account_id}"
        if row is None:
            return f"аккаунт #{account_id}"
        if row["username"]:
            return f"@{row['username']}"
        return f"аккаунт {repo.display_phone(row['phone'])}"

    def _max_log_id(self) -> int:
        row = self._db.conn.execute("SELECT COALESCE(MAX(id), 0) FROM logs").fetchone()
        return int(row[0]) if row is not None else 0

    def _load_token(self) -> str:
        raw = get_setting(self._db.conn, TOKEN_KEY)
        if not raw:
            return ""
        try:
            return self._vault.decrypt(bytes.fromhex(raw), TOKEN_AAD).decode("utf-8")
        except Exception:  # noqa: BLE001 — повреждённый токен просто выключаем
            return ""

    def _load_admin(self) -> str:
        value = (get_setting(self._db.conn, ADMIN_KEY) or "").strip()
        return value if value.isdigit() else ""

    def _load_enabled(self) -> bool:
        raw = get_setting(self._db.conn, ENABLED_KEY)
        if raw is None:
            return bool(self._token)
        return raw == "1"

    def _set_error(self, text: str) -> None:
        value = (text or "").strip()[:300]
        if value == self._last_error:
            return
        self._last_error = value
        try:
            set_setting(self._db.conn, ERROR_KEY, value)
        except Exception:  # noqa: BLE001, S110 — настройка не должна ломать бота
            pass
        if value:
            try:
                log_event(self._db.conn, "warn", "alerts_error", error=value)
            except Exception:  # noqa: BLE001, S110
                pass

    def _request_restart(self) -> None:
        self._wake.set()
        client = self._client
        if client is None:
            return
        try:
            asyncio.get_running_loop().create_task(client.disconnect())
        except RuntimeError:
            pass

    async def _disconnect(self) -> None:
        client = self._client
        self._client = None
        if client is not None:
            with suppress(Exception):
                await client.disconnect()

    async def _wait(self, seconds: float) -> None:
        try:
            await asyncio.wait_for(self._wake.wait(), timeout=seconds)
            self._wake.clear()
        except TimeoutError:
            pass

    @staticmethod
    def _describe(exc: BaseException) -> str:
        name = type(exc).__name__
        if name in ("AccessTokenInvalidError", "AccessTokenExpiredError"):
            return "Telegram не принял токен бота."
        if name == "ApiIdInvalidError":
            return "Telegram API ID/Hash не приняты."
        if isinstance(exc, FloodWait):
            return f"Telegram просит подождать {exc.seconds} с."
        if isinstance(exc, (ConnectionError, TimeoutError, OSError)):
            return "Нет связи с Telegram: проверьте сеть панели."
        if isinstance(exc, HolderError):
            return str(exc)[:200]
        return f"Бот не подключился: {name}."


def _channel_url(raw: str, name: str) -> str:
    """Проверить URL внешнего канала; секреты не пишем в журнал."""
    value = (raw or "").strip()
    if len(value) > 1000:
        raise ConflictError(f"{name}: слишком длинный URL")
    try:
        parsed = urlsplit(value)
    except ValueError as exc:
        raise ConflictError(f"{name}: некорректный URL") from exc
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        raise ConflictError(f"{name}: нужен http(s)-адрес")
    return value


def _meta(raw: str | None) -> dict[str, Any]:
    if not raw:
        return {}
    try:
        value = json.loads(raw)
    except (TypeError, json.JSONDecodeError):
        return {}
    return value if isinstance(value, dict) else {}


def _card(head: str, *lines: str) -> str:
    """Одна карточка уведомления: заголовок и строки под ним."""
    body = "\n".join(line for line in lines if line)
    return f"{head}\n{body}" if body else head


def _stamp(value: Any) -> str:
    """Время события для карточки: только часы и минуты."""
    return _local_time(value)[11:16]


def _local_time(value: Any) -> str:
    """ISO-время базы в локальное `ДД.ММ.ГГГГ ЧЧ:ММ:СС`."""
    text = str(value or "")
    try:
        moment = datetime.fromisoformat(text.replace("Z", "+00:00"))
        if moment.tzinfo is None:
            moment = moment.replace(tzinfo=timezone.utc)
        return moment.astimezone().strftime("%d.%m.%Y %H:%M:%S")
    except ValueError:
        return datetime.now().strftime("%d.%m.%Y %H:%M:%S")


def _command(text: str) -> tuple[str, str]:
    parts = (text or "").strip().split(maxsplit=1)
    if not parts:
        return "", ""
    command = parts[0].split("@", 1)[0].lower()
    return command, (parts[1].strip() if len(parts) > 1 else "")
