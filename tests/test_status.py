"""Статусы ok/risk/banned/unauthorized, флаг карантина, порядок вывода, клетки карты."""

from __future__ import annotations

from core import accounts as repo
from core import assignments as assignment_repo
from core import quarantine
from core import status as st
from core.errors import BAN_TEXT
from web.routes.pages import HEAT_SLOTS, _heat


def _ready(db, vault, phone, tg):
    account_id = repo.create_account(db, phone)
    repo.mark_ready(db, account_id, vault, session="s", dc_id=2,
                    profile={"id": tg, "username": None, "first_name": "A", "last_name": None})
    return account_id


def _state(db, account_id, **kw):
    return st.compute_state(repo.get_account(db.conn, account_id), **kw)


def test_status_mapping(db, vault):
    fresh = repo.create_account(db, "+79990001001")
    assert (_state(db, fresh).status, _state(db, fresh).quarantine) == (st.UNAUTHORIZED, False)
    ready = _ready(db, vault, "+79990001002", 1)
    assert _state(db, ready).status == st.OK
    db.conn.execute("UPDATE accounts SET last_error = 'сеть' WHERE id = ?", (ready,))
    assert _state(db, ready).status == st.RISK
    dead = _ready(db, vault, "+79990001003", 2)
    db.conn.execute("UPDATE accounts SET auth_state='ERROR', last_error='сессия недействительна' WHERE id=?", (dead,))
    assert _state(db, dead).status == st.UNAUTHORIZED
    banned = _ready(db, vault, "+79990001004", 3)
    db.conn.execute("UPDATE accounts SET auth_state='ERROR', last_error=? WHERE id=?", (BAN_TEXT, banned))
    assert _state(db, banned).status == st.BANNED


def test_quarantine_flag_from_spamblock_and_folder(db, vault):
    limited = _ready(db, vault, "+79990001005", 4)
    db.conn.execute("UPDATE accounts SET spam_state='limited' WHERE id=?", (limited,))
    state = _state(db, limited)
    assert state.quarantine and state.status == st.RISK
    # Карантин — отдельная метка; подпись статуса остаётся по уровню риска.
    assert state.label == "риск"
    assert st.STATUS_LABELS == {
        st.OK: "в порядке", st.RISK: "риск",
        st.BANNED: "забанен", st.UNAUTHORIZED: "не авторизован",
    }
    flooded = _ready(db, vault, "+79990001006", 5)
    quarantine.quarantine_account(db, flooded, "PEER_FLOOD")
    states = st.states_for(db.conn, repo.list_accounts(db.conn))
    assert states[flooded].quarantine
    assert not states[limited].status == st.OK


def test_sorting_groups_then_last_check_then_id(db, vault):
    ok_old = _ready(db, vault, "+79990001010", 10)
    ok_new = _ready(db, vault, "+79990001011", 11)
    risk = _ready(db, vault, "+79990001012", 12)
    quar = _ready(db, vault, "+79990001013", 13)
    unauth = repo.create_account(db, "+79990001014")
    banned = _ready(db, vault, "+79990001015", 15)
    db.conn.execute("UPDATE accounts SET synced_at='2026-01-01T00:00:00Z' WHERE id=?", (ok_old,))
    db.conn.execute("UPDATE accounts SET synced_at='2026-03-01T00:00:00Z' WHERE id=?", (ok_new,))
    db.conn.execute("UPDATE accounts SET last_error='x' WHERE id=?", (risk,))
    db.conn.execute("UPDATE accounts SET spam_state='limited' WHERE id=?", (quar,))
    db.conn.execute("UPDATE accounts SET auth_state='ERROR', last_error=? WHERE id=?", (BAN_TEXT, banned))
    rows = repo.list_accounts(db.conn)
    ordered = st.sort_accounts(rows, st.states_for(db.conn, rows))
    ids = [int(r["id"]) for r in ordered]
    assert set(ids[:2]) == {quar, banned} and ids[2] == risk          # бан и карантин, затем риск
    assert ids[3:5] == [ok_new, ok_old] or ids[3:5] == [ok_new, unauth]  # свежая проверка раньше
    assert ids.index(ok_new) < ids.index(ok_old)
    assert ids.index(unauth) > ids.index(ok_old)                       # пустая проверка в конце группы


def test_attention_orders_by_severity_and_skips_healthy(db, vault):
    from web.routes.pages import _attention

    healthy = _ready(db, vault, "+79990001020", 20)
    risk = _ready(db, vault, "+79990001021", 21)
    quarantined = _ready(db, vault, "+79990001022", 22)
    unauth = repo.create_account(db, "+79990001023")
    db.conn.execute("UPDATE accounts SET last_error = 'сеть' WHERE id = ?", (risk,))
    db.conn.execute("UPDATE accounts SET spam_state = 'limited' WHERE id = ?", (quarantined,))
    rows = repo.list_accounts(db.conn)
    picked = _attention(rows, st.states_for(db.conn, rows))
    ids = [int(r["id"]) for r in picked]
    assert ids == [quarantined, risk, unauth]
    assert healthy not in ids


def test_heat_map_slots_with_plus_n(db, vault):
    extra = 5
    for i in range(HEAT_SLOTS + extra):
        repo.create_account(db, f"+7999100{i:04d}")
    rows = repo.list_accounts(db.conn)
    cells = _heat(rows, st.states_for(db.conn, rows))
    assert len(cells) == HEAT_SLOTS
    assert [c["kind"] for c in cells].count("account") == HEAT_SLOTS - 1
    assert cells[-1] == {
        "kind": "next", "rest": extra + 1,
        "tip": f"Ещё {extra + 1}. Открыть все аккаунты",
    }
    exact = _heat(rows[:HEAT_SLOTS], st.states_for(db.conn, rows[:HEAT_SLOTS]))
    assert len(exact) == HEAT_SLOTS and all(c["kind"] == "account" for c in exact)
    assert len(_heat(rows[:3], st.states_for(db.conn, rows[:3]))) == 3
    assert _heat([], {}) == []
