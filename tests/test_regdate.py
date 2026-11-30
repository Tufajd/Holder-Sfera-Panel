"""Дата регистрации: парсинг первого сообщения 777000, возраст, ручной ввод, карта."""

from __future__ import annotations

import asyncio
import json
import random
from datetime import datetime, timezone

import pytest
from fastapi.testclient import TestClient

from core import accounts as repo
from core import jobs
from core import regdate as rd
from core import status as st
from core.auth_fsm import AuthService, Profile, ServiceMessage
from core.avatars import AvatarHandler, AvatarService
from core.errors import ConflictError, FloodWait, SessionInvalidError, TransportError
from core.sync import SyncJobHandler, SyncService
from core.worker import Worker
from web.app import create_app
from web.routes.pages import _heat

from tests.test_web import FakePort as WebPort
from tests.test_web import csrf, login, make_settings

FIRST = "2024-03-14T09:12:30Z"


def run(coro):
    return asyncio.run(coro)


def utc(*args) -> datetime:
    return datetime(*args, tzinfo=timezone.utc)


class RegPort:
    """Транспорт с чатом 777000: считает обращения, умеет падать."""

    def __init__(self, first=FIRST, *, failure: str | None = None) -> None:
        self.first = first
        self.failure = failure
        self.calls = 0
        self.closed = False

    async def connect(self) -> None:
        return None

    async def get_me(self) -> Profile:
        return Profile(id=42, username="tester", first_name="Test", last_name="User")

    async def first_service_message(self):
        self.calls += 1
        if self.failure == "flood":
            raise FloodWait(90)
        if self.failure == "revoked":
            raise SessionInvalidError("сессия отозвана")
        if self.failure == "chat":
            raise TransportError("служебный чат Telegram недоступен")
        if self.first is None:
            return None
        return ServiceMessage("Login code: 12345", self.first)

    async def close(self) -> None:
        self.closed = True


def reg(db, account_id):
    return repo.get_account(db.conn, account_id)


def make_sync(db, vault, port) -> SyncService:
    handler = SyncJobHandler(db, vault, lambda session, account_id=None: port)
    return SyncService(db, Worker(db, {"sync": handler}), interval=600, rng=random.Random(1))


# --- возраст и подпись --------------------------------------------------


def test_age_parts_calendar_not_thirty_days():
    assert rd.age_parts(utc(2023, 1, 1), utc(2024, 4, 29)) == (1, 3, 28)
    assert rd.age_parts(utc(2024, 1, 31), utc(2024, 3, 1)) == (0, 1, 1)  # 31 янв → 29 фев → 1 мар
    assert rd.age_parts(utc(2024, 5, 10), utc(2024, 5, 10)) == (0, 0, 0)
    assert rd.age_parts(utc(2024, 5, 10), utc(2024, 5, 9)) == (0, 0, 0)  # будущее не уходит в минус


@pytest.mark.parametrize(
    ("start", "end", "expected"),
    [
        (utc(2023, 1, 1), utc(2024, 4, 29), "1 год 3 месяца 28 дней"),
        (utc(2022, 12, 31), utc(2025, 2, 1), "2 года 1 месяц 1 день"),
        (utc(2023, 1, 1), utc(2028, 6, 6), "5 лет 5 месяцев 5 дней"),
        (utc(2023, 1, 1), utc(2034, 1, 1), "11 лет"),
        (utc(2013, 1, 1), utc(2026, 1, 1), "13 лет"),
        (utc(2024, 1, 1), utc(2024, 1, 22), "21 день"),
    ],
)
def test_age_text_plurals(start, end, expected):
    assert rd.age_text(start, end) == expected


def test_age_text_under_a_day():
    assert rd.age_text(utc(2024, 1, 1, 8), utc(2024, 1, 1, 20)) == "меньше суток"


def test_display_has_tilde_date_time_and_age():
    text = rd.display("2023-01-01T09:12:00Z", now=utc(2024, 4, 29, 12))
    assert text == "~ 2023-01-01 09:12 UTC · 1 год 3 месяца 28 дней"
    assert rd.display(None) is None and rd.display("мусор") is None


def test_total_days_counts_full_days():
    start = utc(2024, 3, 14, 9, 12)
    assert rd.total_days(start, utc(2024, 3, 15, 9, 11)) == 0
    assert rd.total_days(start, utc(2024, 3, 15, 9, 12)) == 1
    assert rd.total_days(start, utc(2026, 10, 30, 9, 12)) == 960
    assert rd.days_text(start, utc(2026, 10, 30, 9, 12)) == "960 дней"
    assert rd.total_days(utc(2025, 1, 1), utc(2024, 1, 1)) == 0


@pytest.mark.parametrize(
    "now, days, text",
    [
        (utc(2024, 3, 14, 9, 12, 30), 0, "0 дней"),
        (utc(2024, 3, 15, 9, 13), 1, "1 день"),
        (utc(2024, 3, 17, 9, 13), 3, "3 дня"),
        (utc(2024, 5, 13, 9, 13), 60, "60 дней"),
    ],
)
def test_view_reports_days_since_stored_date(now, days, text):
    row = {"reg_date": FIRST, "reg_source": "auto", "reg_error": None}
    view = rd.view(row, now=now)
    assert view["days"] == days and view["days_text"] == text


def test_view_has_no_days_without_date():
    assert rd.view({"reg_date": None, "reg_error": "нет чата"})["days"] is None


# --- ручной ввод --------------------------------------------------------


@pytest.mark.parametrize(
    "raw",
    ["14.03.2024", "14.03.2024 09:12", "2024-03-14", "2024-03-14 09:12", "~ 14.03.2024 09:12 UTC"],
)
def test_parse_manual_formats(raw):
    assert rd.parse_manual(raw) is not None


def test_parse_manual_values_and_reset():
    assert rd.parse_manual("14.03.2024 09:12") == utc(2024, 3, 14, 9, 12)
    assert rd.parse_manual("14.03.2024") == utc(2024, 3, 14)
    assert rd.parse_manual("   ") is None and rd.parse_manual(None) is None


@pytest.mark.parametrize("raw", ["вчера", "31.02.2024", "01.01.2013", "01.01.2999", "2024-13-01"])
def test_parse_manual_rejects_nonsense(raw):
    with pytest.raises(ConflictError):
        rd.parse_manual(raw)


# --- парсинг -------------------------------------------------------------


def test_detect_writes_oldest_message_date(db, vault, ready_account):
    port = RegPort()
    result = run(rd.detect(db, port, ready_account))
    row = reg(db, ready_account)
    assert result.found and port.calls == 1
    assert row["reg_date"] == FIRST and row["reg_source"] == "auto" and row["reg_error"] is None
    assert rd.view(row)["text"].startswith("~ 2024-03-14 09:12 UTC · ")


def test_detect_skips_filled_field_without_touching_network(db, vault, ready_account):
    run(rd.detect(db, RegPort(), ready_account))
    second = RegPort("2020-01-01T00:00:00Z")
    result = run(rd.detect(db, second, ready_account))
    assert result.status == "skipped" and second.calls == 0
    assert reg(db, ready_account)["reg_date"] == FIRST


def test_empty_chat_is_error_then_retry_succeeds_and_clears_error(db, vault, ready_account):
    run(rd.detect(db, RegPort(first=None), ready_account))
    row = reg(db, ready_account)
    assert row["reg_date"] is None and row["reg_error"] == rd.MSG_EMPTY_CHAT
    assert rd.has_error(row) and rd.view(row)["error"] == rd.MSG_EMPTY_CHAT
    run(rd.detect(db, RegPort(), ready_account))  # следующая синхронизация
    row = reg(db, ready_account)
    assert row["reg_date"] == FIRST and row["reg_error"] is None and not rd.has_error(row)


def test_chat_unavailable_and_bad_date_are_errors(db, vault, ready_account):
    run(rd.detect(db, RegPort(failure="chat"), ready_account))
    assert "недоступен" in reg(db, ready_account)["reg_error"]
    run(rd.detect(db, RegPort(first="2009-01-01T00:00:00Z"), ready_account))
    assert reg(db, ready_account)["reg_error"] == rd.MSG_BAD_RANGE
    run(rd.detect(db, RegPort(first="2999-01-01T00:00:00Z"), ready_account))
    assert reg(db, ready_account)["reg_date"] is None


@pytest.mark.parametrize(("failure", "error"), [("flood", FloodWait), ("revoked", SessionInvalidError)])
def test_account_wide_failures_bubble_up_and_write_nothing(db, vault, ready_account, failure, error):
    with pytest.raises(error):
        run(rd.detect(db, RegPort(failure=failure), ready_account))
    row = reg(db, ready_account)
    assert row["reg_date"] is None and row["reg_error"] is None


def test_port_without_chat_reader_is_ignored(db, vault, ready_account):
    class Old:
        pass

    assert run(rd.detect(db, Old(), ready_account)).status == "skipped"
    assert reg(db, ready_account)["reg_error"] is None


def test_parser_never_overwrites_manual_date(db, vault, ready_account):
    rd.set_manual(db, ready_account, "01.02.2020")
    port = RegPort()
    run(rd.detect(db, port, ready_account))
    assert port.calls == 0
    row = reg(db, ready_account)
    assert row["reg_date"] == "2020-02-01T00:00:00Z" and row["reg_source"] == "manual"
    # гонка: дата появилась между проверкой и записью
    assert rd.save_detected(db, ready_account, utc(2019, 1, 1)) is False


def test_manual_keeps_tilde_and_reset_returns_to_auto(db, vault, ready_account):
    run(rd.detect(db, RegPort(first=None), ready_account))
    rd.set_manual(db, ready_account, "14.03.2024 09:12")
    row = reg(db, ready_account)
    view = rd.view(row)
    assert view["text"].startswith("~ 2024-03-14 09:12") and view["manual"] and row["reg_error"] is None
    assert view["value"] == "14.03.2024 09:12"
    rd.set_manual(db, ready_account, "")
    row = reg(db, ready_account)
    assert row["reg_date"] is None and row["reg_source"] is None
    assert rd.needs_detection(db.conn, ready_account)


def test_manual_rejects_garbage_and_unknown_account(db, vault, ready_account):
    with pytest.raises(ConflictError):
        rd.set_manual(db, ready_account, "когда-то давно")
    with pytest.raises(ConflictError):
        rd.set_manual(db, 9999, "14.03.2024")


# --- синхронизация -------------------------------------------------------


def test_sync_fills_empty_field_once_then_skips(db, vault, ready_account):
    port = RegPort()
    service = make_sync(db, vault, port)
    run(service.run_account(ready_account))
    assert reg(db, ready_account)["reg_date"] == FIRST and port.calls == 1
    run(service.run_account(ready_account))
    assert port.calls == 1  # заполнено: второй запрос в чат не уходит


def test_sync_retries_only_unfilled_accounts(db, vault, ready_account):
    port = RegPort(first=None)
    service = make_sync(db, vault, port)
    run(service.run_account(ready_account))
    assert reg(db, ready_account)["reg_error"] == rd.MSG_EMPTY_CHAT
    port.first = FIRST
    run(service.run_account(ready_account))
    assert reg(db, ready_account)["reg_date"] == FIRST and port.calls == 2


def test_chat_error_does_not_fail_sync(db, vault, ready_account):
    outcome = run(make_sync(db, vault, RegPort(failure="chat")).run_account(ready_account))
    assert outcome.status == "succeeded"
    assert reg(db, ready_account)["synced_at"] is not None


def test_flood_in_registration_step_pauses_account(db, vault, ready_account):
    outcome = run(make_sync(db, vault, RegPort(failure="flood")).run_account(ready_account))
    assert outcome.failed == 1
    assert reg(db, ready_account)["sync_retry_at"] is not None


def test_timer_cycle_skips_filled_accounts_without_queue_entries(db, vault, ready_account):
    port = RegPort()
    service = make_sync(db, vault, port)
    run(service.run_cycle())
    assert port.calls == 1
    run(service.run_cycle())
    assert port.calls == 1
    kinds = {r["kind"] for r in db.conn.execute("SELECT kind FROM jobs")}
    assert kinds == {"sync"}


# --- шаг при добавлении аккаунта (внутри задачи avatar_update) ----------


class AvatarStoreStub:
    async def fetch(self, port, account_id):
        return None

    def remove(self, account_id):
        return None


def build_avatars(db, vault, port) -> AvatarService:
    handler = AvatarHandler(db, vault, lambda session, account_id=None: port, AvatarStoreStub())
    return AvatarService(db, Worker(db, {"avatar_update": handler}))


def test_add_flow_job_fills_registration_date(db, vault, ready_account):
    port = RegPort()
    outcome = run(build_avatars(db, vault, port).refresh(ready_account))
    assert not outcome.failed and port.calls == 1
    assert reg(db, ready_account)["reg_date"] == FIRST
    assert json.loads(jobs.get_job(db.conn, outcome.job_id)["result"])["reg_date"] is True


def test_add_flow_does_not_touch_chat_for_filled_field(db, vault, ready_account):
    rd.set_manual(db, ready_account, "01.02.2020")
    port = RegPort()
    run(build_avatars(db, vault, port).refresh(ready_account))
    assert port.calls == 0 and reg(db, ready_account)["reg_date"] == "2020-02-01T00:00:00Z"


def test_add_flow_chat_error_keeps_avatar_job_green_and_marks_card(db, vault, ready_account):
    outcome = run(build_avatars(db, vault, RegPort(first=None)).refresh(ready_account))
    assert not outcome.failed
    assert reg(db, ready_account)["reg_error"] == rd.MSG_EMPTY_CHAT


def test_add_flow_flood_fails_job_like_avatar(db, vault, ready_account):
    outcome = run(build_avatars(db, vault, RegPort(failure="flood")).refresh(ready_account))
    assert outcome.failed and reg(db, ready_account)["reg_date"] is None


# --- карта и статусы -----------------------------------------------------


def test_heat_cell_orange_only_for_healthy_account(db, vault, ready_account):
    run(rd.detect(db, RegPort(first=None), ready_account))
    rows = repo.list_accounts(db.conn)
    states = st.states_for(db.conn, rows)
    cell = _heat(rows, states)[0]
    assert cell["level"] == "orange" and "дата регистрации" in cell["tip"]
    assert states[ready_account].status == st.OK  # статус не меняется

    db.conn.execute("UPDATE accounts SET spam_state = 'limited' WHERE id = ?", (ready_account,))
    rows = repo.list_accounts(db.conn)
    cell = _heat(rows, st.states_for(db.conn, rows))[0]
    assert cell["level"] == "warn" and cell["quarantine"]  # карантин важнее оранжевого


def test_heat_stays_green_when_date_present(db, vault, ready_account):
    run(rd.detect(db, RegPort(), ready_account))
    rows = repo.list_accounts(db.conn)
    assert _heat(rows, st.states_for(db.conn, rows))[0]["level"] == "ok"


# --- веб ----------------------------------------------------------------


@pytest.fixture()
def client(db, vault, tmp_path):
    app = create_app(make_settings(tmp_path), db, vault, AuthService(db, vault, WebPort))
    return TestClient(app, base_url="http://127.0.0.1:8081", follow_redirects=False)


def test_card_shows_red_error_and_manual_form_saves_with_tilde(client, db, vault, ready_account):
    run(rd.detect(db, RegPort(first=None), ready_account))
    login(client)
    page = client.get(f"/accounts/{ready_account}")
    assert page.status_code == 200
    assert "Дата регистрации" in page.text and "reg-err" in page.text and rd.MSG_EMPTY_CHAT in page.text

    bad = client.post(f"/accounts/{ready_account}/regdate", data={"reg_date": "эээ", "csrf": csrf(client)})
    assert bad.status_code == 400

    ok = client.post(
        f"/accounts/{ready_account}/regdate",
        data={"reg_date": "14.03.2024 09:12", "csrf": csrf(client)},
    )
    assert ok.status_code == 200
    assert "~ 2024-03-14 09:12 UTC" in ok.text and "reg-err" not in ok.text
    assert reg(db, ready_account)["reg_source"] == "manual"
