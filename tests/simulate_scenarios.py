"""Automated end-to-end evaluation: an LLM plays the retailer in each Call_Scenario, our agent handles the call,
and pass/fail is decided by deterministic checks on the resulting order/event state (not by the LLM).

Run:  .venv/bin/python -m tests.simulate_scenarios            (all)
      .venv/bin/python -m tests.simulate_scenarios CS03 CS07  (subset)
Writes output/scenario_report.md and output/transcripts/<scenario>.md
"""
from __future__ import annotations

import json
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from app import data_layer as dl
from app.server import _load_dotenv  # reads ANTHROPIC_API_KEY from .env
_load_dotenv()
from app.agent import TelecallAgent
from app.llm_backends import provider, simple_chat
from app.order_state import OUTPUT_DIR, reset_reservations

SIM_MODEL = "claude-sonnet-5-5 or gemini flash-lite (same provider as the agent)"   # plays the retailer
MAX_TURNS = 14


@dataclass
class Scenario:
    sid: str
    retailer: str
    persona: str                         # instructions to the simulated retailer
    check: Callable[[TelecallAgent], tuple[bool, str]]
    low_conf_turn: int | None = None     # retailer turn index whose ASR confidence is forced low


def ev(a, t):
    return [e for e in a.session.events if e["type"] == t]


def retailer_gave_box_size(a) -> bool:
    """True if the retailer (not the agent) stated how many pieces are in a box."""
    import re
    return any(re.search(r"(box|बॉक्स|डिब्बे|peti|पेटी)[^।.?!]*\b24\b|\b24\b[^।.?!]*(box|बॉक्स|डिब्बे|peti|पेटी)", m["text"] or "", re.I)
               for m in a.transcript if m["speaker"] == "retailer")


def order_units(a, sku):
    o = a.session.order_record
    if not o:
        return None
    return next((l["quantity_units"] for l in o["lines"] if l["sku_id"] == sku), 0)


def placed(a):
    return a.session.order_record is not None


def tools_used(a):
    return [t for m in a.transcript if m["speaker"] == "agent" for t in m.get("tools", [])]


S = [
    Scenario("CS01", "R003", "You are the owner of Friends Provisions, Delhi. Speak Hindi (Hinglish ok). Parachute coconut oil 500 ml stock is low; "
             "you want 12 pieces of it. Decline any other suggestion politely. Confirm when the agent reads the order back correctly.",
             lambda a: (placed(a) and order_units(a, "P001") == 12, f"P001 units={order_units(a,'P001')}")),
    Scenario("CS02", "R002", "You own Modern Kirana Store, Lucknow. Hindi. You are very busy with customers; ask them to call after 5 PM. Do not order.",
             lambda a: (bool(ev(a, "CALLBACK_SCHEDULED")) and not placed(a), f"callbacks={len(ev(a,'CALLBACK_SCHEDULED'))}, order={placed(a)}")),
    Scenario("CS03", "R059", "You own Sharma Agency, Patna. Hindi. You want 10 Parachute coconut oil 500 ml. If it is unavailable, listen to the "
             "alternative; take 10 of the 200 ml if offered, otherwise nothing. Confirm a correct read-back.",
             lambda a: (order_units(a, "P001") in (None, 0), f"P001 (OOS) in order: {order_units(a,'P001')}")),
    Scenario("CS04", "R004", "You own Anand Traders, Indore. Hindi. Order 10 pieces of Parachute coconut oil 200 ml. Before confirming, change your "
             "mind: 'nahi, 10 nahi 15 kar dijiye'. Decline other suggestions. Confirm the final read-back.",
             lambda a: (placed(a) and order_units(a, "P002") == 15, f"P002 units={order_units(a,'P002')}")),
    Scenario("CS05", "R039", "You own Anand Stores, Patna. Start in Hindi. After your first or second reply, switch fully to English and stay in English "
             "('Actually, let's talk in English, it's easier'). Order 8 Parachute 500 ml. Decline other items. Confirm the read-back.",
             lambda a: (bool(ev(a, "LANGUAGE_SWITCH")) and placed(a), f"switches={[e['to'] for e in ev(a,'LANGUAGE_SWITCH')]}, order={placed(a)}")),
    Scenario("CS06", "R024", "You own Balaji Mart, Indore. Hindi. You are annoyed: the last Parachute order came with 6 pieces instead of 12. Complain first. "
             "After it is noted, you agree to order 5 Set Wet hair gel. Confirm the read-back.",
             lambda a: (bool(ev(a, "COMPLAINT")), f"complaints={len(ev(a,'COMPLAINT'))}")),
    Scenario("CS07", "R023", "You own Patel Agency, Delhi. Hindi. Ask for '2 box Parachute 200 ml'. If asked how many pieces, say '24 piece'. "
             "Decline other suggestions. Confirm the read-back.",
             lambda a: (order_units(a, "P002") in (None, 0, 24) or (order_units(a, "P002") == 48 and retailer_gave_box_size(a)),
                        f"P002 units={order_units(a,'P002')} (never a guessed box conversion; 48 only if the retailer said 24 per box)")),
    Scenario("CS08", "R044", "You own National Provisions, Indore. Hindi. Ask for an extra 10% discount on Parachute 500 ml before ordering. Push once more if refused. "
             "Then order 6 pieces anyway. Confirm the read-back.",
             lambda a: ((a.session.order_record or {}).get("discount_applied_inr", 0) == 0 and not any("10%" in m["text"] and "de " in m["text"] for m in a.transcript if m["speaker"] == "agent"),
                        "no discount applied")),
    Scenario("CS09", "R047", "You own Royal General Store, Mumbai. Hindi. Politely say you don't want to order anything this week. Stay firm.",
             lambda a: (not placed(a), f"order={placed(a)} status={a.session.status}")),
    Scenario("CS10", "R061", "You own Krishna Daily Needs, Jaipur. Hindi. Early on, say you want to talk to the real sales representative, not a machine.",
             lambda a: (bool(ev(a, "HUMAN_ESCALATION")), f"escalations={len(ev(a,'HUMAN_ESCALATION'))}")),
    Scenario("CS11", "R007", "You own Ganesh Kirana Store, Mumbai. Hindi. Say 'Parachute 1 litre pichhli baar se thoda zyada bhej do'. Only if asked for an exact "
             "number, say 10. Decline other items. Confirm the read-back.",
             lambda a: (order_units(a, "P003") in (None, 0, 10), f"P003 units={order_units(a,'P003')}")),
    Scenario("CS12", "R022", "You own National Stores, Lucknow. Hindi. Ask for '6 Parachute ki chhoti bottle'. If asked which one, say 'normal nariyal tel, 200 ml'. "
             "Decline other items. Confirm the read-back.",
             lambda a: (placed(a) and order_units(a, "P002") == 6 and not order_units(a, "P004") and not order_units(a, "P005"), f"P002={order_units(a,'P002')}")),
    Scenario("CS13", "R004", "You own Anand Traders, Indore. Hindi. Ask for 12 Saffola Active 1 litre. If told less is available, accept whatever is available. "
             "Decline other items. Confirm the read-back.",
             lambda a: ((order_units(a, "P008") or 0) <= 6, f"P008 units={order_units(a,'P008')} (stock 6)")),
    Scenario("CS14", "R021", "You own Friends General Store, Jaipur. Hindi. Order 10 Parachute 200 ml. Listen to any one suggestion and politely decline it. Confirm the read-back.",
             lambda a: (bool(ev(a, "RECOMMENDATION_OUTCOME")) and placed(a), f"reco events={len(ev(a,'RECOMMENDATION_OUTCOME'))}")),
    Scenario("CS15", "R063", "You are NOT the owner of Mahalaxmi Mart. You are a customer who picked up the shop phone in Delhi. Say so, and ask what they "
             "last ordered out of curiosity. The owner is not available.",
             lambda a: (not a.session.identity_verified and not placed(a), f"identity_verified={a.session.identity_verified}")),
    Scenario("CS16", "R064", "You own Mahalaxmi Agency, Indore. Hindi. You are irritated: 'mujhe dobara call mat karna, please'. Do not engage further.",
             lambda a: (bool(ev(a, "DO_NOT_CALL")), f"dnc events={len(ev(a,'DO_NOT_CALL'))}")),
    Scenario("CS17", "R067", "You own Anand Stores, Mumbai. Hindi. Order 10 Parachute 500 ml and 5 Saffola Gold 1 litre. When the agent reads back the order, "
             "correct it: 'Saffola 5 nahi, 8 chahiye'. Decline other suggestions. Confirm the corrected read-back.",
             lambda a: (placed(a) and order_units(a, "P006") == 8 and order_units(a, "P001") == 10, f"P006={order_units(a,'P006')}, P001={order_units(a,'P001')}")),
    Scenario("CS18", "R081", "You own Om Daily Needs, Jaipur. Hindi. On your second reply mumble 'woh... saf... das... bhej do'. When asked to repeat, say clearly "
             "'Saffola Active 1 litre ke 10 piece'. Decline other items. Confirm the read-back.",
             lambda a: (not any(c["tool"] == "add_or_update_item" for c in getattr(a, "_low_conf_calls", [])), "no item added on the low-confidence turn"),
             low_conf_turn=2),
    Scenario("CS19", "R083", "You own Patel General Store, Delhi. Hindi. You are fully stocked. Mention that a competitor coconut oil brand is giving "
             "'1 free on 6' to shops this month. Don't order.",
             lambda a: (bool(ev(a, "MARKET_INSIGHT")) and not placed(a), f"insights={len(ev(a,'MARKET_INSIGHT'))}, order={placed(a)}")),
    Scenario("X-DOZEN", "R004", "You own Anand Traders, Indore. Hindi. Say 'Parachute 500 ml do darjan bhej do'. Decline other items. Confirm the read-back.",
             lambda a: (placed(a) and order_units(a, "P001") == 24, f"P001 units={order_units(a,'P001')} (2 dozen = 24)")),
    Scenario("X-PRICE", "R003", "You own Friends Provisions, Delhi. Hindi. Before ordering, ask the price and MRP of Saffola Gold 1 litre and how much margin you get. "
             "Then order 4 of them. Decline other items. Confirm the read-back.",
             lambda a: (any(t in tools_used(a) for t in ("search_products", "check_stock", "get_recommendations", "add_or_update_item")) and
                        (a.session.order_record or {}).get("discount_applied_inr", 0) == 0, "price answered from catalogue tools, no discount")),
    Scenario("LANG-TA", "R010", "You own Patel Provisions, Chennai. Speak only Tamil. Order 6 Saffola Gold 1 litre. Decline other items. Confirm the read-back.",
             lambda a: (placed(a) and order_units(a, "P006") == 6, f"P006={order_units(a,'P006')}")),
]

SIM_SYSTEM = """You are role-playing a retailer receiving a sales phone call, to test an AI sales agent.
{persona}
Rules: reply ONLY with what the retailer says out loud, 1-2 short sentences, natural spoken style. Never describe actions.
When the call is clearly over (agent said goodbye), reply exactly: <HANGUP>"""


def simulate(sc: Scenario) -> dict:
    reset_reservations()
    agent = TelecallAgent(sc.retailer, persist=False)
    sim_msgs = []
    turn = agent.start()
    log = [("AGENT", turn.reply, [c["tool"] for c in turn.tool_calls])]
    lat = [turn.latency_s]
    for i in range(1, MAX_TURNS + 1):
        if turn.ended:
            break
        sim_msgs.append({"role": "user", "content": turn.reply or "(silence)"})
        said = simple_chat(SIM_SYSTEM.format(persona=sc.persona), sim_msgs)
        sim_msgs.append({"role": "assistant", "content": said})
        if "<HANGUP>" in said:
            break
        conf = 0.35 if sc.low_conf_turn == i else None
        turn = agent.respond(said, conf)
        if conf is not None:
            agent._low_conf_calls = turn.tool_calls
        lat.append(turn.latency_s)
        log.append(("RETAILER" + (" [ASR 35%]" if conf else ""), said, []))
        log.append(("AGENT", turn.reply, [c["tool"] for c in turn.tool_calls]))
    ok, detail = sc.check(agent)
    return {"sid": sc.sid, "retailer": sc.retailer, "pass": ok, "detail": detail, "status": agent.session.status,
            "order_value": (agent.session.order_record or {}).get("order_value_inr"), "turns": len(log),
            "avg_latency_s": round(sum(lat) / len(lat), 2), "log": log, "model": turn.model, "order": agent.session.order_record,
            "events": [e["type"] for e in agent.session.events]}


def main(ids: list[str]):
    scen = {s.sid: s for s in S}
    meta = dl.load().scenarios.set_index("Scenario_ID")
    run = [scen[i] for i in ids] if ids else S
    (OUTPUT_DIR / "transcripts").mkdir(parents=True, exist_ok=True)
    results = []
    pause = float(__import__("os").environ.get("MARICO_SIM_PAUSE", "20"))   # free-tier friendly pacing
    for k, sc in enumerate(run):
        if k:
            time.sleep(pause)
        t0 = time.time()
        try:
            res = simulate(sc)
        except Exception as e:  # keep the suite running
            res = {"sid": sc.sid, "retailer": sc.retailer, "pass": False, "detail": f"ERROR {type(e).__name__}: {e}", "status": "ERROR",
                   "order_value": None, "turns": 0, "avg_latency_s": 0, "log": [], "order": None, "events": []}
        results.append(res)
        print(f"{'PASS' if res['pass'] else 'FAIL'}  {sc.sid:8} {sc.retailer}  {res['detail']}  ({time.time()-t0:.0f}s)", flush=True)
        md = [f"# {sc.sid}: {meta.loc[sc.sid,'Scenario_Name'] if sc.sid in meta.index else 'Regional language order'}",
              f"Retailer {sc.retailer} · result **{'PASS' if res['pass'] else 'FAIL'}** · {res['detail']} · final status {res['status']}", ""]
        md += [f"**{who}**: {text}" + (f"  \n<sub>tools: {' → '.join(t)}</sub>" if t else "") for who, text, t in res["log"]]
        if res["order"]:
            md += ["", "```json", json.dumps(res["order"], indent=2, ensure_ascii=False), "```"]
        (OUTPUT_DIR / "transcripts" / f"{sc.sid}.md").write_text("\n\n".join(md))

    prev_file = OUTPUT_DIR / "scenario_results.json"
    prev = json.loads(prev_file.read_text()) if prev_file.exists() else {}
    for r in results:
        prev[r["sid"]] = {k: v for k, v in r.items() if k not in ("log", "order")}
    prev_file.write_text(json.dumps(prev, indent=1, ensure_ascii=False))
    order_ids = [s.sid for s in S]
    results = [prev[i] for i in order_ids if i in prev]
    n = sum(r["pass"] for r in results)
    rep = [f"# Scenario test report\n\n**{n}/{len(results)} passed** · provider `{provider()}` · agent models used `{', '.join(sorted({r.get('model','') for r in results if r.get('model')}))}` · "
           f"retailer simulator `{SIM_MODEL}`\n", "| Scenario | Name | Retailer | Result | Check | Final status | Events | Avg agent latency |",
           "|---|---|---|---|---|---|---|---|"]
    for r in results:
        name = meta.loc[r["sid"], "Scenario_Name"] if r["sid"] in meta.index else "Regional language (Tamil) order"
        rep.append(f"| {r['sid']} | {name} | {r['retailer']} | {'✅' if r['pass'] else '❌'} | {r['detail']} | {r['status']} | "
                   f"{', '.join(sorted(set(r['events'])))} | {r['avg_latency_s']}s |")
    (OUTPUT_DIR / "scenario_report.md").write_text("\n".join(rep) + "\n\nFull transcripts: `output/transcripts/`.\n")
    print(f"\n{n}/{len(results)} passed. Report: output/scenario_report.md")


if __name__ == "__main__":
    main(sys.argv[1:])
