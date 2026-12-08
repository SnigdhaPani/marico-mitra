"""Persistence, restart recovery and duplicate-order protection (no API key needed).

Each test uses its own SQLite file. On Render the same code runs against Postgres (DATABASE_URL); the SQL is shared.
"""
import threading

import pytest

from app import order_state, store
from app.order_state import CallSession


@pytest.fixture()
def db(tmp_path):
    st = store.Store(sqlite_path=tmp_path / "test.db")
    store.use(st)
    order_state.reset_reservations()
    yield tmp_path / "test.db"
    store.use(None)


def restart(path):
    """Simulate a server restart / spin-down / redeploy: memory is wiped, only the database file remains."""
    order_state._reserved.clear()
    order_state._reserved_loaded = False
    st = store.Store(sqlite_path=path)
    store.use(st)
    return st


def confirmed_order(rid="R003", sku="P001", units=5):
    x = CallSession(rid, persist=True)
    x.confirm_identity(True)
    assert x.add_or_update_item(sku, units)["ok"]
    x.summary()
    return x, x.place_order("haan, confirm kar do")


def test_order_survives_restart(db):
    x, r = confirmed_order()
    assert r["ok"]
    st = restart(db)
    orders = st.list("order")
    assert len(orders) == 1 and orders[0]["order_id"] == r["order_id"] and orders[0]["order_value_inr"] == 5 * 176
    assert orders[0]["dms_integration"].startswith("simulated")


def test_stock_reservations_rebuilt_after_restart(db):
    # D001 has 6 x P008 (Saffola Active). Sell 4, restart, then only 2 may be sold.
    _, r = confirmed_order("R004", "P008", 4)
    assert r["ok"]
    restart(db)
    assert order_state.available("D001", "P008") == 2
    y = CallSession("R004", persist=True)
    y.confirm_identity(True)
    res = y.add_or_update_item("P008", 3)
    assert res["ok"] is False and res["available_units"] == 2


def test_repeated_place_order_creates_no_duplicate(db):
    x, r1 = confirmed_order()
    r2 = x.place_order("haan haan, confirm")
    assert r2["ok"] and r2["already_placed"] and r2["order_id"] == r1["order_id"]
    assert len(store.get().list("order")) == 1


def test_parallel_place_order_creates_one_order(db):
    x = CallSession("R003", persist=True)
    x.confirm_identity(True)
    x.add_or_update_item("P001", 5)
    x.summary()
    results = []
    threads = [threading.Thread(target=lambda: results.append(x.place_order("haan"))) for _ in range(5)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert all(r["ok"] for r in results)
    assert len({r["order_id"] for r in results}) == 1
    assert len(store.get().list("order")) == 1
    assert order_state.available("D001", "P001") == order_state.dl.stock("D001", "P001")["Available_Stock_Units"] - 5


def test_database_key_blocks_second_order_for_same_call(db):
    st = store.get()
    first = st.insert_once("order", "CALL-X", {"order_id": "ORD-1"})
    again = st.insert_once("order", "CALL-X", {"order_id": "ORD-2"})
    assert first["order_id"] == again["order_id"] == "ORD-1"
    assert len(st.list("order")) == 1


def test_failed_save_places_nothing(db, monkeypatch):
    x = CallSession("R003", persist=True)
    x.confirm_identity(True)
    x.add_or_update_item("P001", 5)
    x.summary()
    before = order_state.available("D001", "P001")

    def boom(*a, **k):
        raise ConnectionError("db down")
    monkeypatch.setattr(store.get(), "insert_once", boom)
    r = x.place_order("haan")
    assert r["ok"] is False and x.status == "IN_PROGRESS" and x.order_record is None
    assert order_state.available("D001", "P001") == before          # no stock reserved for an order that wasn't saved


def test_replay_survives_restart_and_updates_in_place(db):
    st = store.get()
    st.put("recording", "CALL-1", {"call_id": "CALL-1", "turns": [1]})
    st.put("recording", "CALL-1", {"call_id": "CALL-1", "turns": [1, 2, 3]})
    st = restart(db)
    recs = st.list("recording")
    assert len(recs) == 1 and recs[0]["turns"] == [1, 2, 3]


def test_call_events_persisted(db):
    x = CallSession("R003", persist=True)
    x.confirm_identity(True)
    x.log("COMPLAINT", {"category": "wrong_quantity", "ticket": "CMP-1234"})
    st = restart(db)
    assert any(e["type"] == "COMPLAINT" and e["ticket"] == "CMP-1234" for e in st.list("event"))


def test_daily_call_limit(db, monkeypatch):
    from datetime import datetime
    from fastapi import HTTPException
    from app import server
    monkeypatch.setenv("MAX_CALLS_PER_DAY", "2")
    for i in range(2):
        store.get().put("recording", f"CALL-{datetime.now():%Y%m%d}-0000{i}-AAAA", {"call_id": f"CALL-{datetime.now():%Y%m%d}-0000{i}-AAAA", "turns": []})
    with pytest.raises(HTTPException) as e:
        server._check_daily_limit()
    assert e.value.status_code == 429
