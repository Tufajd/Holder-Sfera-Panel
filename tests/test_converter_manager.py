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


def test_external_adapters_are_not_selectable_before_integration(tmp_path: Path) -> None:
    manager = ConverterManager(tmp_path)
    rows = manager.catalog()["converters"]
    external = [row for row in rows if row["id"] != "holder-native"]
    assert len(external) == 3
    assert all(row["can_select"] is False for row in external)
    statuses = {row["id"]: row["status"] for row in external}
    assert statuses["tgconvertor"] == "not_installed"
    assert statuses["opentele2"] == "not_integrated"
    assert statuses["android-teleporter"] == "not_integrated"
    tg = next(row for row in external if row["id"] == "tgconvertor")
    assert tg["install_supported"] is True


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
    assert spec.wheel_filename == "tgconvertor-0.3.0-py3-none-any.whl"
    assert spec.wheel_sha256 == "2f03f6231b2b0d4f794e1fad06ef54a47f13d4222c57a91df35e3e6c2fdf1fb6"


def test_installer_passes_final_wheel_not_download_temp_path() -> None:
    source = (Path(__file__).parents[1] / "core" / "converters" / "manager.py").read_text(encoding="utf-8")
    assert 'wheel_download_path = self.install_root / f"{spec.wheel_filename}.download"' in source
    assert 'wheel_download_path.replace(wheel_path)' in source
    assert '"--no-index", "--no-deps", str(wheel_path)' in source
    assert 'str(wheel_download_path), timeout=180' not in source
