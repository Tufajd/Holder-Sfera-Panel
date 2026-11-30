"""Диагностика, метрики, лимиты, превью TData и авто-обслуживание."""

from __future__ import annotations

import asyncio
import json
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from core import accounts as repo
from core import problems as problems_mod
from core import runtime_settings
from core.auth_fsm import AuthService
from core.crypto import Vault, new_salt
from core.db import Database
from core.errors import ImportSessionError
from core.events import log_event
from core.maintenance import DatabaseMaintenance
from core.tdata_import import TdataImportService
from core.tdata_preview import PreviewService
from tests.test_tdata_import import (
    RecordingImporter, make_archive, make_tdata_multi, run, zip_dir,
)
from tests.test_telethon_import import make_settings
from web import security
from web.app import create_app


def _problems(db, tmp_path, **overrides):
    settings = make_settings(tmp_path, sync_minutes=0, **overrides)
    return problems_mod.ProblemsService(db, settings), settings


def _unauthorized(db, phone="+79990000001"):
    from core import device_profiles

    account_id = repo.create_account(db, phone)
    row = device_profiles.reserve_free(db, f"test:{phone}")
    if row is not None:
        device_profiles.assign(db, int(row["id"]), account_id)
        device_profiles.set_applied(db, account_id)
    repo.set_auth_state(db, account_id, repo.ERROR, error="сессия отозвана")
    return account_id


# --- проблемы ------------------------------------------------------


def test_problem_dedup_and_severity(db, tmp_path):
    service, _ = _problems(db, tmp_path)
    for _ in range(100):
        db.conn.execute("INSERT INTO jobs(kind, status) VALUES ('sync', 'unknown')")
    summary = service.summary()
    assert summary.total == 1 and summary.warning == 1 and summary.severity == "warning"

    _unauthorized(db)
    service.invalidate()
    summary = service.summary()
    assert summary.critical == 1 and summary.severity == "critical"
    assert summary.label == f"Проблемы: {summary.total}"


def test_problem_mute_hides_from_count_but_stays_listed(db, tmp_path):
    service, _ = _problems(db, tmp_path)
    account_id = _unauthorized(db)
    service.invalidate()
    problem = next(item for item in service.all() if item.account_id == account_id)
    assert service.summary().total == 1
    assert service.mute(problem.uid)
    assert service.summary().total == 0
    listed = service.all()
    assert any(item.uid == problem.uid and item.muted for item in listed)
    assert service.unmute(problem.uid)
    assert service.summary().total == 1


def test_problem_autoresets_after_fix(db, vault, tmp_path):
    service, _ = _problems(db, tmp_path)
    account_id = _unauthorized(db)
    service.invalidate()
    assert service.summary().critical == 1
    repo.mark_ready(db, account_id, vault, session="s", dc_id=2, profile={"id": 5})
    service.invalidate()
    assert service.summary().critical == 0


def test_problem_cache_does_not_recompute_every_call(db, tmp_path, monkeypatch):
    service, _ = _problems(db, tmp_path)
    calls = {"n": 0}
    original = service._collect

    def counted():
        calls["n"] += 1
        return original()

    monkeypatch.setattr(service, "_collect", counted)
    service.summary()
    service.summary()
    assert calls["n"] == 1


# --- отчёт без секретов -------------------------------------------


def _client(db, vault, tmp_path):
    settings = make_settings(tmp_path)
    service = AuthService(db, vault, lambda: None)
    app = create_app(
        settings, db, vault, service,
        problems=problems_mod.ProblemsService(db, settings),
        housekeeping=DatabaseMaintenance(db, settings),
    )
    client = TestClient(app, base_url="http://127.0.0.1:8081", follow_redirects=False)
    client.cookies.set(security.COOKIE_SESSION, security.issue_session(settings.token))
    client.cookies.set(security.COOKIE_CSRF, "csrf")
    return client


def test_report_has_no_secrets(db, vault, tmp_path):
    secret_session = "1" + "A" * 300
    api_hash = "0123456789abcdef0123456789abcdef"
    log_event(
        db.conn, "error", "job_failed",
        section="Очередь задач", subject_type="job", subject_id="abc",
        subject_label="job=abc", error_code="X",
        detail=f"password=hunter2 session={secret_session} api_hash={api_hash}",
    )
    client = _client(db, vault, tmp_path)
    response = client.get("/api/diagnostics/report?format=json")
    assert response.status_code == 200
    text = response.text
    assert "hunter2" not in text
    assert secret_session not in text
    assert api_hash not in text
    payload = json.loads(response.text)
    assert payload["header"]["app_version"] and payload["header"]["tdata_parser_version"]


def test_guest_cannot_open_diagnostics(db, vault, tmp_path):
    client = _client(db, vault, tmp_path)
    response = client.get(
        "/diagnostics",
        headers={"CF-Connecting-IP": "203.0.113.9"},
    )
    assert response.status_code == 403


# --- превью TData --------------------------------------------------


def _three_accounts(tmp_path) -> Path:
    make_tdata_multi(tmp_path / "src", 3)
    return zip_dir(tmp_path / "src" / "tdata", tmp_path / "multi.zip", prefix="tdata/")


def test_analyze_dry_run_creates_nothing(db, vault, tmp_path):
    preview = PreviewService(db, vault, make_settings(tmp_path))
    archive, _ = make_archive(tmp_path / "one")
    result = run(preview.analyze(archive, tmp_path / "work", dry_run=True))
    assert result["dry_run"] is True and result["total"] == 1
    assert "preview_id" not in result
    assert db.conn.execute("SELECT COUNT(*) FROM tdata_previews").fetchone()[0] == 0


def test_analyze_commit_two_of_three_imports_two(db, vault, tmp_path):
    archive = _three_accounts(tmp_path)
    settings = make_settings(tmp_path)
    preview = PreviewService(db, vault, settings)
    result = run(preview.analyze(archive, tmp_path / "work"))
    indexes = [item["index"] for item in result["accounts"]]
    assert len(indexes) == 3
    sessions = preview.consume(result["preview_id"], indexes[:2])
    assert len(sessions) == 2
    service = TdataImportService(db, RecordingImporter(db, vault), settings)

    async def scenario():
        job_id = await service.start_sessions(sessions)
        return await service.wait(job_id)

    data = run(scenario())
    assert data["status"] == "completed"
    assert len(data["account_ids"]) == 2


def test_preview_expires_and_cannot_be_reused(db, vault, tmp_path):
    archive, _ = make_archive(tmp_path / "one")
    preview = PreviewService(db, vault, make_settings(tmp_path))
    result = run(preview.analyze(archive, tmp_path / "work"))
    db.conn.execute(
        "UPDATE tdata_previews SET expires_at = ? WHERE id = ?",
        (time.time() - 1, result["preview_id"]),
    )
    with pytest.raises(ImportSessionError) as info:
        preview.get(result["preview_id"])
    assert info.value.error_code == "PREVIEW_EXPIRED"
    assert db.conn.execute("SELECT COUNT(*) FROM tdata_previews").fetchone()[0] == 0


def test_preview_cannot_be_consumed_twice(db, vault, tmp_path):
    archive, _ = make_archive(tmp_path / "one")
    preview = PreviewService(db, vault, make_settings(tmp_path))
    result = run(preview.analyze(archive, tmp_path / "work"))
    indexes = [item["index"] for item in result["accounts"]]
    preview.consume(result["preview_id"], indexes)
    with pytest.raises(ImportSessionError) as info:
        preview.consume(result["preview_id"], indexes)
    assert info.value.error_code == "PREVIEW_NOT_FOUND"


def test_limit_caps_accounts_from_archive(db, vault, tmp_path):
    runtime_settings.set_limit(db.conn, "tdata_max_accounts", "1")
    archive = _three_accounts(tmp_path)
    preview = PreviewService(db, vault, make_settings(tmp_path))
    result = run(preview.analyze(archive, tmp_path / "work"))
    assert result["total"] == 1
    with pytest.raises(ImportSessionError) as info:
        preview.consume(result["preview_id"], [0, 2])
    assert info.value.error_code == "LIMIT_ACCOUNTS_EXCEEDED"


def test_limit_validation_rejects_out_of_range(db, tmp_path):
    with pytest.raises(runtime_settings.SettingError):
        runtime_settings.set_limit(db.conn, "tdata_max_accounts", "999")
    assert runtime_settings.effective_limits(db.conn, make_settings(tmp_path))["tdata_max_accounts"] == 10


# --- обслуживание --------------------------------------------------


def test_maintenance_checkpoints_and_backs_up_before_vacuum(db, tmp_path):
    settings = make_settings(tmp_path, root=tmp_path)
    service = DatabaseMaintenance(db, settings)
    result = run(service.run_once(force=True))
    assert result["ok"] is True
    assert "wal_checkpoint" in result["actions"]
    state = runtime_settings.maintenance_state(db.conn)
    assert state["last_wal"] and state["last_vacuum"] and state["last_backup"]
    backups = list(settings.backups_dir.glob("holder-*.db"))
    assert backups


def test_maintenance_disabled_skips(db, tmp_path):
    settings = make_settings(tmp_path, root=tmp_path)
    runtime_settings.set_flag(db.conn, runtime_settings.MAINTENANCE_ENABLED_KEY, False)
    service = DatabaseMaintenance(db, settings)
    assert run(service.run_once())["skipped"] == "disabled"


# --- версия и сборка ----------------------------------------------


def test_versions_are_written_to_import_job(db, vault, tmp_path):
    archive, _ = make_archive(tmp_path / "one")
    settings = make_settings(tmp_path)
    importer = RecordingImporter(db, vault)
    service = TdataImportService(db, importer, settings)

    async def scenario():
        job_id = await service.start(archive, tmp_path / "work")
        return await service.wait(job_id)

    data = run(scenario())
    assert data["parser_version"]


def test_monolith_includes_diagnostics_and_migration(tmp_path):
    from tools import build_monolith

    files = dict(build_monolith.collect())
    assert "database/migrations/013_diagnostics.sql" in files
    assert "database/migrations/014_device_profiles_export.sql" in files
    assert "web/templates/diagnostics.html" in files
    assert "web/templates/device_profiles.html" in files
    assert "core/problems.py" in files
    assert "core/maintenance.py" in files
    assert "core/device_profiles.py" in files
    assert "core/tdata_write.py" in files
    assert "core/export_service.py" in files


def test_alert_error_template_and_no_recursion(db, vault, tmp_path):
    from core.alerts import AlertsService

    class Net:
        def connection_kwargs(self):
            return {}

    service = AlertsService(db, vault, make_settings(tmp_path), Net())
    log_event(
        db.conn, "error", "job_failed", section="Очередь задач",
        subject_type="job", subject_id="abc", subject_label="job=abc",
        error_code="PEER_FLOOD", detail="bad",
    )
    row = db.conn.execute("SELECT * FROM logs ORDER BY id DESC LIMIT 1").fetchone()
    text = service._format(row)
    assert text and "🔴 Ошибка" in text
    assert "Что упало:" in text and "Раздел: Очередь задач" in text
    assert "К чему привязано: job=abc" in text and "Время:" in text

    log_event(db.conn, "error", "alerts_channel_failed", channel="ntfy")
    row = db.conn.execute("SELECT * FROM logs ORDER BY id DESC LIMIT 1").fetchone()
    assert service._format(row) is None


def test_problem_mute_over_http_with_header_csrf(db, vault, tmp_path):
    from core import accounts as repo

    account_id = repo.create_account(db, "+79990007777")
    repo.set_auth_state(db, account_id, repo.ERROR, error="сессия отозвана")
    client = _client(db, vault, tmp_path)
    listing = client.get("/api/diagnostics/problems").json()["problems"]
    target = next(item for item in listing if item["key"] == "account.unauthorized")
    muted = client.post(
        f"/api/diagnostics/problems/{target['uid']}/mute",
        headers={"X-CSRF-Token": "csrf"}, json={},
    )
    assert muted.status_code == 200 and muted.json()["muted"] is True
    restored = client.delete(
        f"/api/diagnostics/problems/{target['uid']}/mute",
        headers={"X-CSRF-Token": "csrf"},
    )
    assert restored.status_code == 200
    assert restored.json()["problems"]["critical"] == 1
