from __future__ import annotations

import io
import json
import zipfile
from pathlib import Path

import pytest

from core import hub
from core.tdata_write import TdataAccount


def _zip_bytes(names: dict[str, bytes]) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, payload in names.items():
            archive.writestr(name, payload)
    return buffer.getvalue()


class FakeBridge:
    def __init__(self) -> None:
        self.jobs: dict[str, dict] = {}
        self.deleted: list[str] = []
        self.inputs: dict[str, bytes] = {}
        self.pulled: list[str] = []

    def ping(self) -> str:
        return json.dumps({
            "ok": True, "api": 1, "hub_version": "1.0.0",
            "core_available": True, "core_version": "2.0.0", "main_sig_ok": True,
        })

    def start(self, raw: str) -> str:
        request = json.loads(raw)
        job_id = f"job-{len(self.jobs) + 1}"
        self.jobs[job_id] = request
        return json.dumps({"ok": True, "id": job_id})

    def status(self, job_id: str) -> str:
        return json.dumps({"ok": True, "state": "done", "output_ready": True})

    def pullResult(self, job_id: str, destination: str) -> str:
        self.pulled.append(job_id)
        Path(destination).write_bytes(_zip_bytes({
            "tdata/key_data": b"key",
            "tdata/D877F783D5D3EF8C/maps": b"map",
            "tdata/D877F783D5D3EF8Cs": b"data",
        }))
        return json.dumps({"ok": True, "path": destination})

    def delete(self, job_id: str) -> str:
        self.deleted.append(job_id)
        return json.dumps({"ok": True})


@pytest.fixture
def fake_bridge(monkeypatch):
    bridge = FakeBridge()
    monkeypatch.setattr(hub, "_BRIDGE", bridge)
    monkeypatch.setattr(hub, "_BRIDGE_ERROR", None)
    return bridge


def _account() -> TdataAccount:
    return TdataAccount(telegram_id=1001, dc_id=2, auth_key=b"k" * 256)


def test_validate_tdata_blob_accepts_modern_key_data() -> None:
    hub.validate_tdata_blob(_zip_bytes({
        "key_data": b"x",
        "D877F783D5D3EF8C/maps": b"m",
        "D877F783D5D3EF8Cs": b"d",
    }))


def test_validate_tdata_blob_rejects_legacy_free_archive() -> None:
    with pytest.raises(hub.HubError):
        hub.validate_tdata_blob(_zip_bytes({"readme.txt": b"x"}))


def test_write_tdata_uses_hub_and_pulls_result(fake_bridge) -> None:
    blob = hub.write_tdata([_account()])
    assert blob
    assert fake_bridge.pulled == ["job-1"]
    assert fake_bridge.deleted == ["job-1"]
    assert fake_bridge.jobs["job-1"]["accounts"][0]["user_id"] == 1001


def test_write_tdata_separate_wraps_account_folders(fake_bridge) -> None:
    blob = hub.write_tdata([_account(), _account()], mode="separate")
    with zipfile.ZipFile(io.BytesIO(blob)) as archive:
        names = set(archive.namelist())
    assert "account_1/tdata/key_data" in names
    assert "account_2/tdata/key_data" in names


def test_read_tdata_extracts_result_json(monkeypatch) -> None:
    bridge = FakeBridge()

    def push(source: str) -> str:
        bridge.inputs["input-1"] = Path(source).read_bytes()
        return json.dumps({"ok": True, "id": "input-1"})

    def pull(job_id: str, destination: str) -> str:
        Path(destination).write_bytes(_zip_bytes({
            "result.json": json.dumps({"ok": True, "accounts": [{"user_id": 1001}]}).encode(),
        }))
        return json.dumps({"ok": True, "path": destination})

    bridge.pushInput = push  # type: ignore[assignment]
    bridge.pullResult = pull  # type: ignore[assignment]
    monkeypatch.setattr(hub, "_BRIDGE", bridge)
    monkeypatch.setattr(hub, "_BRIDGE_ERROR", None)
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(hub, "push_input", lambda path: "input-1")
        result = hub.read_tdata(Path(__file__))
    assert result["ok"] is True
    assert result["accounts"][0]["user_id"] == 1001
