from pathlib import Path

from core.converters.manager import COOLDOWN_SECONDS, ConverterManager
from core.converters.registry import BY_ID, CONVERTERS


def test_catalog_marks_holder_native_as_holder_scoped(tmp_path: Path) -> None:
    manager = ConverterManager(tmp_path)
    catalog = manager.catalog()
    native = next(item for item in catalog["converters"] if item["id"] == "holder-native")
    assert native["can_select"] is True
    assert "Holder" in native["scope"]
    assert native["update_action"] is False


def test_external_adapters_are_installable_but_not_selectable(tmp_path: Path) -> None:
    manager = ConverterManager(tmp_path)
    rows = manager.catalog()["converters"]
    external = [row for row in rows if row["id"] != "holder-native"]
    assert len(external) == 3
    assert all(row["can_select"] is False for row in external)
    statuses = {row["id"]: row["status"] for row in external}
    assert statuses == {
        "tgconvertor": "not_installed",
        "opentele2": "not_installed",
        "android-teleporter": "not_installed",
    }
    assert all(row["install_supported"] for row in external)


def test_install_refuses_unsupported_platform(tmp_path: Path, monkeypatch) -> None:
    import asyncio

    import pytest

    monkeypatch.setattr("core.converters.manager.select_artifact", lambda *a, **k: None)
    manager = ConverterManager(tmp_path)
    with pytest.raises(ValueError, match="нет проверенного wheel"):
        asyncio.run(manager.install("opentele2"))


def test_install_plan_covers_every_installable_engine() -> None:
    from core.converters.manager import INSTALL_PLANS

    for converter_id in INSTALL_PLANS:
        spec = BY_ID[converter_id]
        assert spec.artifacts, converter_id
        assert spec.integration == "installable"
        assert spec.pinned_version == INSTALL_PLANS[converter_id].version


def test_select_artifact_matches_platform() -> None:
    from core.converters.manager import select_artifact

    spec = BY_ID["opentele2"]
    assert select_artifact(spec.artifacts, system="Windows", machine="AMD64", libc="",
                           termux=False).filename == "opentele2-2.0.0-cp38-abi3-win_amd64.whl"
    glibc = select_artifact(spec.artifacts, system="Linux", machine="x86_64",
                            libc="glibc 2.31", termux=False)
    assert glibc is not None and "manylinux_2_17_x86_64" in glibc.filename
    musl = select_artifact(spec.artifacts, system="Linux", machine="x86_64",
                           libc="musl 1.2", termux=False)
    assert musl is not None and "musllinux_1_2_x86_64" in musl.filename
    assert select_artifact(spec.artifacts, system="Linux", machine="aarch64",
                           libc="", termux=True) is None
    pure = BY_ID["android-teleporter"]
    assert select_artifact(pure.artifacts, system="Linux", machine="aarch64",
                           libc="", termux=True).filename == "androidteleporter-1.2.1-py3-none-any.whl"


def test_release_metadata_is_not_exposed_as_install_command() -> None:
    public = next(item for item in CONVERTERS if item.id == "opentele2").public()
    assert "release_api" not in public
    assert "package" not in public
    assert "import_name" not in public
    assert BY_ID["opentele2"].pinned_version == "2.0.0"
    assert COOLDOWN_SECONDS == 3600


def test_catalog_cooldown_persists(tmp_path: Path) -> None:
    manager = ConverterManager(tmp_path)
    manager._last_check = 1_900_000_000
    manager._save()
    restored = ConverterManager(tmp_path)
    assert restored._last_check == 1_900_000_000


def test_only_integrated_converter_can_be_selected(tmp_path: Path) -> None:
    manager = ConverterManager(tmp_path)
    assert manager.select("holder-native")["selected_converter"] == "holder-native"
    try:
        manager.select("opentele2")
    except RuntimeError as exc:
        assert "не подключён" in str(exc)
    else:
        raise AssertionError("unintegrated converter must not be selectable")


def test_selected_converter_persists(tmp_path: Path) -> None:
    manager = ConverterManager(tmp_path)
    manager.select("holder-native")
    restored = ConverterManager(tmp_path)
    assert restored.catalog()["selected_converter"] == "holder-native"


def test_cooldown_skips_github_request(tmp_path: Path) -> None:
    import asyncio
    import time

    manager = ConverterManager(tmp_path)
    manager._last_check = time.time()
    result = asyncio.run(manager.check_updates())
    assert result["checked"] is False
    assert result["cooldown"] > 0


def test_tgconvertor_becomes_selectable_only_with_active_python(tmp_path: Path) -> None:
    manager = ConverterManager(tmp_path)
    fake_python = tmp_path / "venv" / "bin" / "python"
    fake_python.parent.mkdir(parents=True)
    fake_python.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
    manager._states["tgconvertor"] = {
        "installed_version": "0.3.0", "active_python": str(fake_python)
    }
    row = next(x for x in manager.catalog()["converters"] if x["id"] == "tgconvertor")
    assert row["can_select"] is True
    assert row["status"] == "installed"
    assert manager.select("tgconvertor")["selected_converter"] == "tgconvertor"


def test_tgconvertor_wheel_hash_is_pinned() -> None:
    spec = BY_ID["tgconvertor"]
    assert len(spec.artifacts) == 1
    assert spec.artifacts[0].filename == "tgconvertor-0.3.0-py3-none-any.whl"
    assert spec.artifacts[0].sha256 == "2f03f6231b2b0d4f794e1fad06ef54a47f13d4222c57a91df35e3e6c2fdf1fb6"


def test_installer_passes_final_wheel_not_download_temp_path() -> None:
    source = (Path(__file__).parents[1] / "core" / "converters" / "manager.py").read_text(encoding="utf-8")
    assert 'wheel_download_path = self.install_root / f"{artifact.filename}.download"' in source
    assert 'wheel_download_path.replace(wheel_path)' in source
    assert '"--no-index", "--no-deps", str(wheel_path)' in source
    assert 'str(wheel_download_path), timeout=180' not in source


def test_release_candidates_rotate_github_sources() -> None:
    from core.converters.registry import release_candidates

    sources = release_candidates("https://api.github.com/repos/o/r/releases/latest")
    assert [kind for kind, _ in sources] == ["releases", "tags", "redirect"]
    assert sources[1][1].endswith("/repos/o/r/tags?per_page=1")
    assert sources[2][1] == "https://github.com/o/r/releases/latest"
    assert release_candidates(None) == ()


def test_release_check_falls_back_to_tags_api(tmp_path: Path) -> None:
    import asyncio

    import httpx

    manager = ConverterManager(tmp_path)

    def handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        if "nazar220160/TGConvertor/releases/latest" in url:
            return httpx.Response(404, request=request, json={"message": "Not Found"})
        if "nazar220160/TGConvertor/tags" in url:
            return httpx.Response(200, request=request, json=[{"name": "v0.4.0"}])
        if "pypi.org" in url:
            return httpx.Response(200, request=request, json={"info": {"version": "0.3.0"}})
        return httpx.Response(200, request=request,
                              json={"tag_name": "v2.0.0", "html_url": "https://example.test"})

    async def run() -> dict:
        transport = httpx.MockTransport(handler)
        async with httpx.AsyncClient(transport=transport, follow_redirects=True) as client:
            return await manager.check_updates(force=True, client=client)

    result = asyncio.run(run())
    row = next(item for item in result["converters"] if item["id"] == "tgconvertor")
    assert result["succeeded"] == 3
    assert all(item["ok"] for item in result["results"])
    assert all(item["error"] is None for item in result["results"])
    assert row["latest_version"] == "0.4.0"
    assert row["release_source"] == "tags"
    assert row["repository"] == "https://github.com/nazar220160/TGConvertor"
    assert row["pypi_version"] == "0.3.0"
    assert manager._last_check > 0


def test_failed_check_does_not_start_cooldown(tmp_path: Path) -> None:
    import asyncio

    import httpx

    manager = ConverterManager(tmp_path)

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(503, request=request, text="unavailable")

    async def run() -> dict:
        transport = httpx.MockTransport(handler)
        async with httpx.AsyncClient(transport=transport, follow_redirects=True) as client:
            return await manager.check_updates(force=True, client=client)

    result = asyncio.run(run())
    assert result["succeeded"] == 0
    assert all(not item["ok"] for item in result["results"])
    assert all(item["error"] for item in result["results"])
    assert manager._last_check == 0
    assert result["cooldown_seconds"] == 0


def test_installed_converter_keeps_working_after_newer_release(tmp_path: Path) -> None:
    manager = ConverterManager(tmp_path)
    fake_python = tmp_path / "venv" / "bin" / "python"
    fake_python.parent.mkdir(parents=True)
    fake_python.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
    manager._states["tgconvertor"] = {
        "installed_version": "0.3.0",
        "active_python": str(fake_python),
        "latest_version": "0.4.0",
        "release_error": None,
    }
    row = next(x for x in manager.catalog()["converters"] if x["id"] == "tgconvertor")
    assert row["status"] == "installed"
    assert row["update_available"] is True
    assert row["can_select"] is True
    assert manager.converter_python("tgconvertor") == fake_python
    assert manager.select("tgconvertor")["selected_converter"] == "tgconvertor"


def test_embedded_environment_disables_wheel_install(tmp_path: Path, monkeypatch) -> None:
    import asyncio

    import pytest

    monkeypatch.setattr("core.converters.manager.install_capable", lambda: False)
    manager = ConverterManager(tmp_path)
    row = next(x for x in manager.catalog()["converters"] if x["id"] == "tgconvertor")
    assert row["install_supported"] is False
    assert manager.catalog()["install_supported"] is False
    with pytest.raises(ValueError, match="Termux"):
        asyncio.run(manager.install("tgconvertor"))


def test_bundled_tgconvertor_is_selectable_without_venv(tmp_path: Path, monkeypatch) -> None:
    import core.converters.manager as manager_module

    monkeypatch.setattr(manager_module, "in_process_tgconvertor_version", lambda: "0.3.0")
    manager = ConverterManager(tmp_path)
    row = next(x for x in manager.catalog()["converters"] if x["id"] == "tgconvertor")
    assert row["status"] == "installed"
    assert row["installed_version"] == "0.3.0"
    assert row["can_select"] is True
    assert manager.select("tgconvertor")["selected_converter"] == "tgconvertor"


def test_bundled_tgconvertor_ignores_stale_install_error(tmp_path: Path, monkeypatch) -> None:
    import core.converters.manager as manager_module

    monkeypatch.setattr(manager_module, "in_process_tgconvertor_version", lambda: "0.3.0")
    manager = ConverterManager(tmp_path)
    manager._states["tgconvertor"] = {"error": "старая ошибка установки"}
    row = next(x for x in manager.catalog()["converters"] if x["id"] == "tgconvertor")
    assert row["status"] == "installed"
    assert row["can_select"] is True
