"""Версии приложения и форматов.

Единый источник правды для версии панели, парсера TData и форматов
отчётов/превью. Эти значения попадают в задачи, журнал, `.holder`,
диагностику и `/healthz`.
"""

from __future__ import annotations

APP_VERSION = "1.0.0-beta.15"
TDATA_PARSER_VERSION = "2.0 Pre-Release"
REPORT_FORMAT_VERSION = 1
PREVIEW_FORMAT_VERSION = 1


def version_label() -> str:
    """Человекочитаемая версия для интерфейса."""
    return f"v{APP_VERSION}"
