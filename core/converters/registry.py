"""Описания поддерживаемых движков конвертации.

Версии намеренно закреплены: автоматическая установка произвольного latest
без проверки API-совместимости не допускается.
"""

from __future__ import annotations

import re
from dataclasses import asdict, dataclass


@dataclass(frozen=True)
class ConverterSpec:
    id: str
    name: str
    description: str
    direction: str
    repository: str | None
    release_api: str | None
    package: str | None
    pinned_version: str | None
    import_name: str | None
    scope: str
    category: str
    integration: str
    update_supported: bool = True
    wheel_filename: str | None = None
    wheel_sha256: str | None = None

    def public(self) -> dict[str, object]:
        data = asdict(self)
        data.pop("release_api", None)
        data.pop("package", None)
        data.pop("import_name", None)
        data.pop("wheel_filename", None)
        data.pop("wheel_sha256", None)
        return data


GITHUB_RELEASE_API = re.compile(
    r"https://api\.github\.com/repos/([^/]+)/([^/]+)/releases/latest"
)


def release_candidates(release_api: str | None) -> tuple[tuple[str, str], ...]:
    """Официальные источники релиза по порядку.

    GitHub Releases API может упереться в лимит или отдать 404 после
    переименования репозитория. Тогда пробуем API тегов и HTML-редирект
    /releases/latest, чтобы получить тег, а не ложное «обновлений нет».
    """
    if not release_api:
        return ()
    match = GITHUB_RELEASE_API.fullmatch(release_api)
    if not match:
        return (("releases", release_api),)
    owner, repo = match.groups()
    return (
        ("releases", release_api),
        ("tags", f"https://api.github.com/repos/{owner}/{repo}/tags?per_page=1"),
        ("redirect", f"https://github.com/{owner}/{repo}/releases/latest"),
    )


CONVERTERS: tuple[ConverterSpec, ...] = (
    ConverterSpec(
        id="holder-native", name="Holder Native",
        description="Штатные Telethon-сессии и внутреннее хранилище Holder.",
        direction="Holder ↔ Telethon Session", repository=None, release_api=None,
        package=None, pinned_version=None, import_name=None,
        scope="Экосистема Holder; внешняя совместимость .session зависит от принимающего приложения.",
        category="native", integration="ready", update_supported=False,
    ),
    ConverterSpec(
        id="tgconvertor", name="TGConvertor",
        description="Офлайн-конвертация сессий Telethon, Pyrogram, Kurigram и GramJS.",
        direction="Session ↔ Session", repository="https://github.com/nazar220160/TGConvertor",
        release_api="https://api.github.com/repos/nazar220160/TGConvertor/releases/latest",
        package="TGConvertor", pinned_version="0.3.0", import_name="TGConvertor",
        scope="Преобразование форматов авторизационных сессий; не полный перенос кэша Telegram.",
        category="session", integration="installable",
        wheel_filename="tgconvertor-0.3.0-py3-none-any.whl",
        wheel_sha256="2f03f6231b2b0d4f794e1fad06ef54a47f13d4222c57a91df35e3e6c2fdf1fb6",
    ),
    ConverterSpec(
        id="opentele2", name="OpenTele2",
        description="Чтение и создание Telegram Desktop tdata, включая мультиаккаунт.",
        direction="Telethon ↔ Telegram Desktop tdata", repository="https://github.com/DedInc/opentele2",
        release_api="https://api.github.com/repos/DedInc/opentele2/releases/latest",
        package="opentele2", pinned_version="2.0.0", import_name="opentele2",
        scope="Основной движок для Desktop tdata; API 2.x несовместим с частью адаптеров 1.x.",
        category="desktop", integration="adapter_pending",
    ),
    ConverterSpec(
        id="android-teleporter", name="AndroidTelePorter",
        description="Импорт и перенос специфичных Android-данных Telegram.",
        direction="Android data ↔ supported session formats", repository="https://github.com/batreller/AndroidTelePorter",
        release_api="https://api.github.com/repos/batreller/AndroidTelePorter/releases/latest",
        package="AndroidTelePorter", pinned_version="1.2.1", import_name=None,
        scope="Узкая Android-специализация; не является универсальным writer для Desktop tdata.",
        category="android", integration="adapter_pending",
    ),
)

BY_ID = {item.id: item for item in CONVERTERS}
