"""Двухфазный импорт TData: анализ архива → выбор аккаунтов → импорт.

Фаза анализа не ходит в Telegram и не создаёт аккаунтов. Найденные сессии
шифруются ключом хранилища и лежат в `tdata_previews` до истечения TTL.
Импорт выбранных идёт обычным пайплайном `TelethonImportService`.
"""

from __future__ import annotations

import asyncio
import json
import time
import uuid
from pathlib import Path
from typing import Any, Callable

from core import runtime_settings
from core.config import Settings
from core.crypto import Vault
from core.db import Database
from core.errors import ImportSessionError, TDataConversionError
from core.events import log_event
from core.tdata_read import TdataLimits, TdataSession, read_tdata_sessions
from core.version import PREVIEW_FORMAT_VERSION, TDATA_PARSER_VERSION

SECTION = "Импорт аккаунтов"
Converter = Callable[..., list[TdataSession] | list[str] | str]


def preview_aad(preview_id: str) -> str:
    """AAD для зашифрованного превью."""
    return f"preview:{preview_id}"


class PreviewService:
    """Анализ TData и хранение зашифрованного превью выбора."""

    def __init__(
        self,
        db: Database,
        vault: Vault,
        settings: Settings,
        converter: Converter = read_tdata_sessions,
    ) -> None:
        self._db = db
        self._vault = vault
        self._settings = settings
        self._converter = converter

    async def analyze(
        self,
        archive: Path,
        workdir: Path,
        *,
        passcode: str = "",
        dry_run: bool = False,
        converter: Converter | None = None,
    ) -> dict[str, Any]:
        """Разобрать архив без сети. Возвращает метаданные найденных сессий."""
        limits = self._limits()
        started = time.monotonic()
        convert = converter if converter is not None else self._converter
        takes_limits = convert is read_tdata_sessions or getattr(
            convert, "accepts_limits", False
        )
        try:
            if takes_limits:
                call = asyncio.to_thread(
                    convert, archive, workdir, passcode, self._tdata_limits(limits)
                )
            else:
                call = asyncio.to_thread(convert, archive, workdir, passcode)
            raw = await asyncio.wait_for(call, limits["tdata_timeout"])
            sessions = [item for item in raw if isinstance(item, TdataSession)]
        except TDataConversionError:
            raise
        except TimeoutError as exc:
            raise ImportSessionError("TIMEOUT") from exc
        except Exception as exc:  # noqa: BLE001 — граница разбора
            raise TDataConversionError("CONVERSION_FAILED") from exc

        if not sessions:
            raise TDataConversionError("CONVERSION_FAILED")

        duplicates = self._duplicates([s.user_id for s in sessions if s.user_id])
        accounts = [
            {
                "index": session.index,
                "user_id": session.user_id,
                "dc_id": session.dc_id,
                "active": session.active,
                "slot": session.slot,
                "duplicate": bool(session.user_id and session.user_id in duplicates),
            }
            for session in sessions
        ]
        if dry_run:
            return {
                "success": True,
                "dry_run": True,
                "archive_readable": True,
                "tdata_found": True,
                "password_ok": True,
                "accounts": accounts,
                "total": len(accounts),
                "parser_version": TDATA_PARSER_VERSION,
                "duration_ms": int((time.monotonic() - started) * 1000),
            }

        preview_id = uuid.uuid4().hex
        ttl = int(limits["tdata_preview_ttl"])
        expires_at = time.time() + ttl
        payload = json.dumps(
            [{"index": s.index, "session": s.session} for s in sessions],
            ensure_ascii=False,
        ).encode("utf-8")
        blob = self._vault.encrypt(payload, preview_aad(preview_id))
        meta = json.dumps(accounts, ensure_ascii=False)
        self._db.conn.execute(
            """INSERT INTO tdata_previews(
                   id, payload_enc, meta_json, total, created, expires_at, consumed
               ) VALUES (?, ?, ?, ?, ?, ?, 0)""",
            (preview_id, blob, meta, len(accounts), time.time(), expires_at),
        )
        log_event(
            self._db.conn, "info", "tdata_preview_created",
            section=SECTION, subject_type="system", subject_id=preview_id,
            subject_label=f"preview={preview_id[:8]}",
            found=len(accounts), parser_version=TDATA_PARSER_VERSION,
        )
        return {
            "success": True,
            "preview_id": preview_id,
            "parser_version": TDATA_PARSER_VERSION,
            "preview_format_version": PREVIEW_FORMAT_VERSION,
            "expires_at": int(expires_at),
            "accounts": accounts,
            "total": len(accounts),
            "duration_ms": int((time.monotonic() - started) * 1000),
        }

    def get(self, preview_id: str) -> dict[str, Any]:
        """Состояние превью без сессий."""
        row = self._row(preview_id)
        self._expire(row)
        return {
            "success": True,
            "preview_id": row["id"],
            "accounts": _json_list(row["meta_json"]),
            "total": int(row["total"]),
            "created": float(row["created"]),
            "expires_at": int(row["expires_at"]),
            "consumed": bool(row["consumed"]),
            "parser_version": TDATA_PARSER_VERSION,
            "preview_format_version": PREVIEW_FORMAT_VERSION,
        }

    def consume(self, preview_id: str, indexes: list[int]) -> list[TdataSession]:
        """Вернуть выбранные сессии и пометить превью использованным."""
        row = self._row(preview_id)
        self._expire(row)
        if int(row["consumed"]):
            raise ImportSessionError("PREVIEW_NOT_FOUND")
        if not indexes:
            raise ImportSessionError("NO_ACCOUNTS_SELECTED")
        payload = self._decode(row)
        available = {int(entry["index"]) for entry in payload}
        wanted = {int(index) for index in indexes}
        if not wanted.issubset(available):
            raise ImportSessionError("LIMIT_ACCOUNTS_EXCEEDED")
        self._db.conn.execute(
            "UPDATE tdata_previews SET consumed = 1 WHERE id = ?", (preview_id,)
        )
        log_event(
            self._db.conn, "info", "tdata_preview_committed",
            section=SECTION, subject_type="system", subject_id=preview_id,
            subject_label=f"preview={preview_id[:8]}",
            selected=len(wanted), parser_version=TDATA_PARSER_VERSION,
        )
        return [
            TdataSession(index=int(entry["index"]), session=str(entry["session"]))
            for entry in payload if int(entry["index"]) in wanted
        ]

    def delete(self, preview_id: str) -> bool:
        """Удалить превью досрочно."""
        cursor = self._db.conn.execute(
            "DELETE FROM tdata_previews WHERE id = ?", (preview_id,)
        )
        return bool(cursor.rowcount)

    def cleanup(self) -> int:
        """Удалить истёкшие и использованные превью."""
        cursor = self._db.conn.execute(
            "DELETE FROM tdata_previews WHERE expires_at <= ? OR consumed = 1",
            (time.time(),),
        )
        return max(0, cursor.rowcount)

    # --- внутреннее --------------------------------------------------

    def _row(self, preview_id: str):
        row = self._db.conn.execute(
            "SELECT * FROM tdata_previews WHERE id = ?", (preview_id,)
        ).fetchone()
        if row is None:
            raise ImportSessionError("PREVIEW_NOT_FOUND")
        return row

    def _expire(self, row) -> None:
        if float(row["expires_at"]) <= time.time():
            self._db.conn.execute("DELETE FROM tdata_previews WHERE id = ?", (row["id"],))
            log_event(
                self._db.conn, "warn", "tdata_preview_expired",
                section=SECTION, subject_type="system", subject_id=row["id"],
                subject_label=f"preview={str(row['id'])[:8]}",
                parser_version=TDATA_PARSER_VERSION,
            )
            raise ImportSessionError("PREVIEW_EXPIRED")

    def _decode(self, row) -> list[dict[str, Any]]:
        try:
            data = self._vault.decrypt(row["payload_enc"], preview_aad(str(row["id"])))
            value = json.loads(data.decode("utf-8"))
        except Exception as exc:  # noqa: BLE001 — повреждённое превью
            raise ImportSessionError("PREVIEW_NOT_FOUND") from exc
        return value if isinstance(value, list) else []

    def _duplicates(self, user_ids: list[int]) -> set[int]:
        if not user_ids:
            return set()
        placeholders = ",".join("?" for _ in user_ids)
        rows = self._db.conn.execute(
            f"SELECT tg_user_id FROM accounts WHERE deleted_at IS NULL "
            f"AND tg_user_id IN ({placeholders})",
            tuple(user_ids),
        ).fetchall()
        return {int(row["tg_user_id"]) for row in rows if row["tg_user_id"] is not None}

    def _limits(self) -> dict[str, float]:
        return runtime_settings.effective_limits(self._db.conn, self._settings)

    @staticmethod
    def _tdata_limits(values: dict[str, float]) -> TdataLimits:
        return TdataLimits(
            max_accounts=int(values["tdata_max_accounts"]),
            extract_max_bytes=int(values["tdata_extract_max_mb"]) * 1024 * 1024,
            extract_max_files=int(values["tdata_extract_max_files"]),
            extract_max_depth=int(values["tdata_extract_max_depth"]),
        )


def _json_list(raw: Any) -> list[dict[str, Any]]:
    try:
        value = json.loads(raw or "[]")
    except (TypeError, ValueError):
        return []
    return [item for item in value if isinstance(item, dict)]


def limits_from_settings(db: Database, settings: Settings) -> TdataLimits:
    """Собрать `TdataLimits` из настроек панели."""
    values = runtime_settings.effective_limits(db.conn, settings)
    return TdataLimits(
        max_accounts=int(values["tdata_max_accounts"]),
        extract_max_bytes=int(values["tdata_extract_max_mb"]) * 1024 * 1024,
        extract_max_files=int(values["tdata_extract_max_files"]),
        extract_max_depth=int(values["tdata_extract_max_depth"]),
    )
