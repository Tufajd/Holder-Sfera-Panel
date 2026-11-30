"""Telegram-бот для уведомлений и разовой привязки администратора.

Бот поднимается вместе с панелью, если сохранён токен. Первый раз
администратор получает в настройках короткий код и отправляет боту
`/start <код>`; id его профиля сохраняется, и дальше бот не спрашивает
вход. Сообщения уходят только этому id. Токен шифруется ключом хранилища,
наружу и в журнал не попадает.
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
                            int(self._admin_id), text, link_preview=False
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
        text = "Сводка Holder Sfera за сутки. " + self._status_text()
        if self._admin_id and self._client is not None and getattr(
            self._client, "is_connected", lambda: False
        )():
            try:
                await self._client.send_message(int(self._admin_id), text, link_preview=False)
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
        text = "\n".join(shown)
        return text[:MESSAGE_LIMIT]

    def _format(self, row: Any) -> str | None:
        event = str(row["event"])
        level = str(row["level"])
        if level not in ("warn", "error", "info"):
            return None
        meta = _meta(row["meta"])
        account = self._account_label(row["account_id"])
        error_text = self._error_alert(row, meta, event, level)
        if error_text is not None:
            return error_text
        if event in ERROR_EVENTS:
            return None
        if event == "account_quarantined":
            reason = meta.get("reason") or "PEER_FLOOD"
            return f"Карантин: {account}. Причина: {reason}. Пауза {meta.get('hours', 24)} ч."
        if event == "job_failed":
            kind = meta.get("kind") or "задача"
            error = meta.get("error") or "неизвестная ошибка"
            prefix = "Бан" if "заблокирован" in str(error).lower() else "Сбой"
            return f"{prefix} ({kind}): {account}. {error}"
        if event == "sync_failed":
            return f"Синхронизация не удалась: {meta.get('error', 'подробности в журнале')}"
        if event == "sync_crashed":
            return "Синхронизация аварийно остановилась: подробности в журнале."
        if event == "session_revoked":
            return f"Завершена сессия у {account}: {meta.get('app') or 'клиент'}."
        if event == "tdata_import" and level in ("warn", "error"):
            code = meta.get("error_code") or "ошибка импорта"
            return f"Импорт TData: {code}. {meta.get('detail') or ''}".strip()
        if event == "integrity_mismatch":
            return "Внимание: файл базы изменялся вне панели."
        if event == "panel_login_failed":
            return f"Неудачная попытка входа в панель: {meta.get('ip', 'неизвестный адрес')}."
        return None

    def _error_alert(self, row: Any, meta: dict[str, Any], event: str, level: str) -> str | None:
        """Единый шаблон ошибки: что упало, раздел, привязка, локальное время."""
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
        what = f"{operation} — {code}" if code else operation
        section = meta.get("section") or SECTION_BY_EVENT.get(event) or "Система"
        subject = meta.get("subject_label")
        if not subject:
            subject = "без привязки" if row["account_id"] is None else self._account_label(row["account_id"])
        stamp = row["ts"] if "ts" in row.keys() else ""
        return (
            "🔴 Ошибка\n\n"
            f"Что упало: {what}\n"
            f"Раздел: {section}\n"
            f"К чему привязано: {subject}\n"
            f"Время: {_local_time(stamp)}"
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
                    await self._reply(event, "Готово. Теперь уведомления панели приходят сюда.")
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
        if command == "/status":
            await self._reply(event, self._status_text())
        elif command == "/stop":
            self._enabled = False
            set_setting(self._db.conn, ENABLED_KEY, "0")
            await self._reply(event, "Уведомления выключены. Включить можно в настройках панели.")
        elif command == "/start":
            state = "включены" if self._enabled else "выключены в настройках панели"
            await self._reply(event, f"Бот уже привязан. Уведомления {state}.")

    async def _reply(self, event: Any, text: str) -> None:
        try:
            await event.reply(text)
        except Exception:  # noqa: BLE001, S110 — ответ не должен ломать приём
            pass

    def _status_text(self) -> str:
        stats = repo.stats(self._db.conn)
        enabled = "включены" if self._enabled else "выключены"
        return (
            f"Аккаунты: {stats['ready']} из {stats['total']} готовы, "
            f"ограничены: {stats['limited']}. Уведомления {enabled}."
        )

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
