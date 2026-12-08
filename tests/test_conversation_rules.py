"""Checks on the call script and the complaint tool (no API key needed)."""
import re

from app import agent
from app.order_state import CallSession


def _agent(rid="R024"):
    a = agent.TelecallAgent.__new__(agent.TelecallAgent)      # no LLM needed to run tools
    a.persona = "female"
    a.session = CallSession(rid, persist=False)
    a.session.confirm_identity(True)
    return a


def test_opening_asks_for_the_shop_and_intro_matches_script():
    f, m = agent.system_prompt("female"), agent.system_prompt("male")
    assert "नमस्ते! क्या मेरी बात <shop name> से हो रही है?" in f
    assert "मैं मीरा, Marico से बोल रही हूँ" in f and "मैं सागर, Marico से बोल रहा हूँ" in m
    assert "एक-दो मिनट बात हो सकती है" in f


def test_no_owner_name_guessing():
    assert not hasattr(agent, "owner_address")
    assert "शर्मा" not in agent.system_prompt("female")


def test_no_hardcoded_margin_in_script():
    assert "परसेंट मार्जिन" not in agent.system_prompt("female")


def test_complaint_returns_a_readable_number_and_logs_it():
    a = _agent()
    out = a._run_tool("log_complaint", {"category": "wrong_quantity", "description": "ordered 12 Parachute, got 6"})
    assert re.fullmatch(r"CMP-\d{4}", out["complaint_number"])
    assert out["say_it_as"] == " ".join(out["complaint_number"].replace("-", ""))
    ev = [e for e in a.session.events if e["type"] == "COMPLAINT"][0]
    assert ev["ticket"] == out["complaint_number"]


def test_complaint_flow_hands_control_back_to_retailer():
    p = agent.system_prompt("female")
    assert "क्या आप अभी नए ऑर्डर के बारे में भी बात करना चाहेंगे?" in p
    assert "do NOT mention a ticket" in p


def test_ai_failure_undoes_the_turn_so_retailer_can_repeat():
    import pytest

    class Boom:
        def __init__(self): self.history = []
        def add_user_text(self, t): self.history.append(t)
        def step(self): raise TimeoutError("AI busy")

    a = _agent()
    a.llm, a.transcript = Boom(), []
    with pytest.raises(TimeoutError):
        a.respond("Parachute 10 piece")
    assert a.llm.history == [] and a.transcript == []
