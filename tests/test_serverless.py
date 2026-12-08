"""Serverless hosting (Vercel): a call must continue even when each turn lands on a different server instance."""
import pickle

import pytest

from app import agent as ag, llm_backends as lb, order_state, store
from app.llm_backends import Step, ToolUse


class ScriptedLLM:
    """Stands in for Gemini/Claude: returns pre-written steps. Picklable like the real backends."""
    def __init__(self, script):
        self.script, self.history = list(script), []

    def add_user_text(self, t): self.history.append(("user", t))
    def add_tool_results(self, r): self.history.append(("tools", [o for _, o in r]))
    def step(self): return self.script.pop(0)


@pytest.fixture()
def db(tmp_path, monkeypatch):
    store.use(store.Store(sqlite_path=tmp_path / "t.db"))
    order_state.reset_reservations()
    yield
    store.use(None)


def new_agent(script, rid="R003"):
    a = ag.TelecallAgent.__new__(ag.TelecallAgent)
    a.persona, a.transcript = "female", []
    a.session = order_state.CallSession(rid, persist=True)
    a.llm = ScriptedLLM(script)
    return a


def test_call_continues_on_another_server(db):
    from app import server
    a = new_agent([
        Step(texts=["नमस्ते!"]),                                                              # opening
        Step(uses=[ToolUse("1", "confirm_identity", {"confirmed": True, "note": ""}),
                   ToolUse("2", "add_or_update_item", {"sku_id": "P001", "quantity": 10, "unit": "piece",
                                                        "mode": "set", "source": "retailer_request"})]),
        Step(texts=["दस पीस लिख लिए।"]),
        Step(uses=[ToolUse("3", "get_order_summary", {})]),
        Step(texts=["क्या मैं ऑर्डर place कर दूँ?"]),
        Step(uses=[ToolUse("4", "place_order", {"retailer_confirmation_quote": "haan"})]),
        Step(texts=["Thank you जी।"]),
    ])
    a.start()
    server._save_call(a)

    # --- "server 1" handles turn 1, then the process is gone; "server 2" loads the call from the database
    b = server._load_call(a.session.call_id)
    b.respond("Parachute 500 ml ke 10 piece")
    server._save_call(b)

    c = server._load_call(a.session.call_id)                    # "server 3"
    assert c.session.lines["P001"]["units"] == 10 and c.session.identity_verified
    c.respond("bas itna hi")
    server._save_call(c)

    d = server._load_call(a.session.call_id)                    # "server 4"
    d.respond("haan, place kar do")
    assert d.session.status == "ORDER_PLACED"
    assert len(store.get().list("order")) == 1
    assert [m["speaker"] for m in d.transcript].count("retailer") == 3


def test_unknown_call_is_404(db):
    from fastapi import HTTPException
    from app import server
    with pytest.raises(HTTPException) as e:
        server._load_call("CALL-NOPE")
    assert e.value.status_code == 404


def test_gemini_backend_survives_save_and_load():
    g = lb.GeminiBackend("system", "call", ag.TOOLS)
    g.add_user_text("namaste")
    g2 = pickle.loads(pickle.dumps(g))
    assert g2.types is not None and g2.history[0].parts[0].text == "namaste"
    assert len(g2.config.tools[0].function_declarations) == len(ag.TOOLS)
    g2.add_user_text("again")                                   # still usable after loading
    assert len(g2.history) == 2


def test_stock_sold_on_another_server_is_seen(db):
    # Server A sells 4 of the 6 Saffola Active at D001; server B must see only 2 left.
    x = order_state.CallSession("R004", persist=True)
    x.confirm_identity(True); x.add_or_update_item("P008", 4); x.summary(); assert x.place_order("haan")["ok"]
    order_state._reserved.clear()                               # server B's memory knows nothing
    order_state.reload_reservations()
    assert order_state.available("D001", "P008") == 2


def test_india_time():
    import time
    assert time.strftime("%z") == "+0530"
