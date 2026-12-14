"""Описания поддерживаемых движков конвертации.

Версии намеренно закреплены: автоматическая установка произвольного latest
без проверки API-совместимости не допускается.
"""

from __future__ import annotations

import re
from dataclasses import asdict, dataclass


@dataclass(frozen=True)
class WheelArtifact:
    """Разрешённый артефакт установки: точное имя файла и SHA-256."""

    filename: str
    sha256: str

    def public(self) -> dict[str, str]:
        return {"filename": self.filename, "sha256": self.sha256}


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
    artifacts: tuple[WheelArtifact, ...] = ()

    def public(self) -> dict[str, object]:
        data = asdict(self)
        data.pop("release_api", None)
        data.pop("package", None)
        data.pop("import_name", None)
        data.pop("artifacts", None)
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
        artifacts=(WheelArtifact(
            "tgconvertor-0.3.0-py3-none-any.whl",
            "2f03f6231b2b0d4f794e1fad06ef54a47f13d4222c57a91df35e3e6c2fdf1fb6",
        ),),
    ),
    ConverterSpec(
        id="opentele2", name="OpenTele2",
        description="Чтение и создание Telegram Desktop tdata, включая мультиаккаунт.",
        direction="Telethon ↔ Telegram Desktop tdata", repository="https://github.com/DedInc/opentele2",
        release_api="https://api.github.com/repos/DedInc/opentele2/releases/latest",
        package="opentele2", pinned_version="2.0.0", import_name="opentele2",
        scope="Основной движок для Desktop tdata; API 2.x несовместим с частью адаптеров 1.x.",
        category="desktop", integration="installable",
        artifacts=(
            WheelArtifact(
                "opentele2-2.0.0-cp38-abi3-win_amd64.whl",
                "3a473690e681cd309af151844441a0c9b79cbd10d35fe8f74709c8e3396c6833",
            ),
            WheelArtifact(
                "opentele2-2.0.0-cp38-abi3-win_arm64.whl",
                "6ba7ba2bdf39ed39649ceb9f507f333e109fab821b5e51e36dba9ce240e01d8d",
            ),
            WheelArtifact(
                "opentele2-2.0.0-cp38-abi3-macosx_10_12_x86_64.whl",
                "055cd74cdb96c8f295734e13bd3cb8074aa85984e40ce50a6197449c679c9fa7",
            ),
            WheelArtifact(
                "opentele2-2.0.0-cp38-abi3-macosx_11_0_arm64.whl",
                "1c166eb6d7081a460de2bc43cbe90e120df7d041d2045d5c00f346689775f48a",
            ),
            WheelArtifact(
                "opentele2-2.0.0-cp38-abi3-manylinux_2_17_x86_64.manylinux2014_x86_64.whl",
                "47500b72edfcddfe1373283c3341138090c50c9a7e0eddd335c32ff85fafe721",
            ),
            WheelArtifact(
                "opentele2-2.0.0-cp38-abi3-manylinux_2_17_aarch64.manylinux2014_aarch64.whl",
                "5ec30bfd03929c4dad9884ac44389c5e31e74c0fc7b462148ff1af7d0b3d4854",
            ),
            WheelArtifact(
                "opentele2-2.0.0-cp38-abi3-manylinux_2_17_armv7l.manylinux2014_armv7l.whl",
                "3479d1aa0c8475193cf401a92ea9a89ebaf96ca6fd0ef1278c7912f2daaa3952",
            ),
            WheelArtifact(
                "opentele2-2.0.0-cp38-abi3-manylinux_2_12_i686.manylinux2010_i686.whl",
                "83d5b5d68db5508b657b0859685e70c2e7ea4a5dddc7ab422eab7275ff65e99b",
            ),
            WheelArtifact(
                "opentele2-2.0.0-cp38-abi3-musllinux_1_2_x86_64.whl",
                "76f03b0de65647c0b19366b8cc1e58abf09aff63195822acfc6c60d489326f7d",
            ),
            WheelArtifact(
                "opentele2-2.0.0-cp38-abi3-musllinux_1_2_aarch64.whl",
                "9434d50a136b8673c8fcb250fc3349018fef55f9a8d9e70b92d8d1ccb6db7f15",
            ),
        ),
    ),
    ConverterSpec(
        id="android-teleporter", name="AndroidTelePorter",
        description="Импорт и перенос специфичных Android-данных Telegram.",
        direction="Telegram Android tgnet ↔ Telethon Session", repository="https://github.com/batreller/AndroidTelePorter",
        release_api="https://api.github.com/repos/batreller/AndroidTelePorter/releases/latest",
        package="AndroidTelePorter", pinned_version="1.2.1", import_name=None,
        scope="Узкая Android-специализация; не является универсальным writer для Desktop tdata.",
        category="android", integration="installable",
        artifacts=(WheelArtifact(
            "androidteleporter-1.2.1-py3-none-any.whl",
            "5b0b46fcdb1eea7b2b007f8a310dde4afd726f44c484df16064995daf1ec5d19",
        ),),
    ),
)

BY_ID = {item.id: item for item in CONVERTERS}
