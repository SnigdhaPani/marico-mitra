"""Hedged AI requests: a hanging model must not make the caller wait (no API key needed; the AI call is faked)."""
import time

import pytest

from app import llm_backends as lb


@pytest.fixture()
def fake(monkeypatch):
    monkeypatch.setattr(lb, "_gemini_keys", lambda: ["k1"])
    monkeypatch.setattr(lb, "HEDGE_S", 0.2)
    lb._gemini_preferred.clear()
    calls = []

    def install(behaviour):
        def _call(k, m, contents, config):
            calls.append(m)
            return behaviour(m)
        monkeypatch.setattr(lb, "_call", _call)
    return install, calls


def test_backup_model_answers_when_first_hangs(fake):
    install, calls = fake

    def behaviour(m):
        if m == "slow":
            time.sleep(3)
        return ("reply from " + m, m)
    install(behaviour)
    t = time.time()
    r, m = lb.gemini_generate([], None, ["slow", "fast"])
    assert m == "fast" and time.time() - t < 1.5
    assert lb._gemini_preferred["agent"] == ("k1", "fast")      # next turn goes straight to the fast model


def test_busy_model_is_skipped_immediately(fake):
    install, calls = fake

    def behaviour(m):
        if m == "busy":
            raise TimeoutError("busy")
        return ("ok", m)
    install(behaviour)
    t = time.time()
    r, m = lb.gemini_generate([], None, ["busy", "ok"])
    assert m == "ok" and time.time() - t < 0.5


def test_real_errors_are_not_hidden(fake):
    install, _ = fake

    def behaviour(m):
        raise ValueError("bad request")
    install(behaviour)
    with pytest.raises(ValueError):
        lb.gemini_generate([], None, ["a", "b"])
