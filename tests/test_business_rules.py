"""Deterministic tests for every guardrail (no API key needed).  Run: .venv/bin/pytest -q"""
import pytest

from app import business_logic as bl
from app.order_state import CallSession, reset_reservations


@pytest.fixture(autouse=True)
def _reset():
    reset_reservations()


def s(rid="R003"):
    x = CallSession(rid, persist=False)
    x.confirm_identity(True)
    return x


def test_dnc_retailer_never_in_call_plan():
    plan = {r["Retailer_ID"]: r for r in bl.daily_call_plan()}
    assert plan["R001"]["eligible"] is False and "Do-not-call" in plan["R001"]["reason"]


def test_no_data_before_identity():
    x = CallSession("R003", persist=False)
    with pytest.raises(PermissionError):
        x.add_or_update_item("P001", 5)
    r = x.confirm_identity(False, "not the owner")
    assert "retailer_context" not in r and x.identity_verified is False


def test_out_of_stock_rejected_with_alternative():                 # CS03
    r = s("R059").add_or_update_item("P001", 10)                    # D006 has 0 x P001
    assert r["ok"] is False and r["out_of_stock"] and r["in_stock_alternatives"]


def test_stock_cap():                                               # CS13
    r = s("R004").add_or_update_item("P008", 12)                    # D001 has 6
    assert r["ok"] is False and r["available_units"] == 6


def test_quantity_change_and_readback_required():                  # CS04 / CS17
    x = s()
    x.add_or_update_item("P001", 10)
    x.summary()
    x.add_or_update_item("P001", 15)                                # change after read-back
    assert x.place_order("haan")["ok"] is False
    x.summary()
    assert x.place_order("haan, confirm")["ok"] is True
    assert x.order_record["lines"][0]["quantity_units"] == 15
    assert x.order_record["order_value_inr"] == 15 * 176


def test_box_not_guessed():                                         # CS07
    r = s().add_or_update_item("P001", 2, "box")
    assert r["ok"] is False and r.get("needs_clarification")


def test_colloquial_units():
    assert bl.normalise_quantity("P001", 1, "darjan")["units"] == 12
    assert bl.normalise_quantity("P006", 10, "litre")["units"] == 10   # README: Saffola Gold 10 litres = 10 units
    assert bl.normalise_quantity("P007", 10, "litre")["units"] == 2
    assert bl.normalise_quantity("P007", 7, "litre")["ok"] is False


def test_sku_ambiguity():                                           # CS12
    r = bl.search_products("parachute small bottle")
    assert r["ambiguous"] and all(m["Product"].endswith(("ml", "litre")) for m in r["matches"])


def test_reservation_prevents_overselling_across_calls():
    a, b = s("R004"), s("R002")                                     # both on D001, P008 stock 6
    a.add_or_update_item("P008", 6); a.summary(); assert a.place_order("yes")["ok"]
    assert b.add_or_update_item("P008", 1)["ok"] is False


def test_recommendation_capped_and_cross_sell_in_stock():
    rec = bl.recommendations("R003")
    for x in rec["replenishment"]:
        assert x["suggested_units"] <= x["Stock_Available"]
    if rec["cross_sell"]:
        assert rec["cross_sell"]["Stock_Available"] > 0


def test_calling_window():
    from datetime import datetime
    ok, win = bl.in_calling_window("R062", datetime(2026, 12, 8, 17, 30))
    assert ok and win == "17:00-19:00"
    assert not bl.in_calling_window("R062", datetime(2026, 12, 8, 12, 30))[0]
    assert not bl.in_calling_window("R062", datetime(2026, 12, 8, 19, 0))[0]     # end of window is exclusive


def test_persona_grammar():
    from app.agent import system_prompt
    assert "मैं सागर बोल रहा हूँ" in system_prompt("male") and "समझ गया" in system_prompt("male")
    assert "मैं मीरा बोल रही हूँ" in system_prompt("female") and "समझ गई" in system_prompt("female")


def test_plain_parachute_means_coconut_oil():
    r = bl.search_products("Parachute 200 ml")
    assert not r["ambiguous"] and r["matches"][0]["SKU_ID"] == "P002"
    assert bl.search_products("Parachute jasmine 200 ml")["matches"][0]["SKU_ID"] == "P004"
    assert bl.search_products("Parachute small bottle")["ambiguous"]          # size still unclear -> must ask
