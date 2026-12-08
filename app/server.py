"""FastAPI backend for the voice demo. Run: .venv/bin/uvicorn app.server:app --port 8000"""
from __future__ import annotations

import json
import os
from pathlib import Path

import anthropic
from fastapi import FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from . import business_logic as bl
from . import data_layer as dl
from . import store, stt, tts
from .agent import TelecallAgent
from .order_state import OUTPUT_DIR

def _load_dotenv() -> None:
    """Read KEY=VALUE lines from marico-ai-telecaller/.env (if present) without overriding real env vars."""
    env = Path(__file__).resolve().parent.parent / ".env"
    if env.exists():
        for line in env.read_text().splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line and line.split("=", 1)[1].strip():
                k, v = line.split("=", 1)
                os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


_load_dotenv()
dl.load()  # warm the data cache once at startup (avoids a race when the page fires parallel requests)
app = FastAPI(title="Marico AI Telecaller")


# ---------------- Password protection (hosted demo) ----------------
# Set APP_PASSWORD on the server and the browser asks for it once (any username). Unset locally = open, as before.
@app.middleware("http")
async def _password(request: Request, call_next):
    pw = os.environ.get("APP_PASSWORD")
    if pw and request.url.path not in ("/healthz", "/health"):
        import base64, secrets
        given = ""
        auth = request.headers.get("authorization", "")
        if auth.lower().startswith("basic "):
            try:
                given = base64.b64decode(auth[6:]).decode().split(":", 1)[1]
            except Exception:
                given = ""
        if not secrets.compare_digest(given.encode(), pw.encode()):
            return JSONResponse(status_code=401, content={"detail": "Password required"},
                                headers={"WWW-Authenticate": 'Basic realm="Marico Mitra demo"'})
    return await call_next(request)


@app.get("/healthz")
def healthz():
    return {"ok": True}


@app.get("/health")
def health():
    """Deployment check: app is up, data loaded, database reachable. No secrets, no password needed."""
    out = {"ok": True, "retailers": len(dl.load().retailers), "database": store.get().backend()}
    try:
        store.get().get("health", "ping")
        out["database_ok"] = True
    except Exception as e:
        out.update(ok=False, database_ok=False, database_error=type(e).__name__)
    return JSONResponse(status_code=200 if out["ok"] else 503, content=out)


def _import_saved_files() -> None:
    """One-time, idempotent: copy orders/replays saved as JSON files (older versions, or bundled sample replays in
    data/sample_replays/) into the database, so nothing recorded earlier is lost."""
    root = Path(__file__).resolve().parent.parent
    st = store.get()
    for f in sorted((root / "output" / "orders").glob("*.json")):
        o = json.loads(f.read_text())
        st.insert_once("order", o.get("call_id") or o["order_id"], o)
    for folder in (root / "output" / "recordings", root / "data" / "sample_replays"):
        for f in sorted(folder.glob("*.json"), key=lambda f: f.stat().st_mtime):
            r = json.loads(f.read_text())
            st.insert_once("recording", r["call_id"], r)


try:
    _import_saved_files()
except Exception as e:                       # never block startup on this
    import logging
    logging.getLogger("uvicorn.error").warning("Could not import saved files: %s", e)
STATIC = Path(__file__).parent / "static"
app.mount("/static", StaticFiles(directory=STATIC), name="static")
# ---------------- Live calls ----------------
# Each call is saved to the database after every turn and loaded again on the next one, so any server instance can
# continue it (serverless hosting such as Vercel runs many short-lived instances; a restart doesn't drop the call).
def _save_call(agent: TelecallAgent) -> None:
    import base64, pickle
    store.get().put("callstate", agent.session.call_id,
                    {"b64": base64.b64encode(pickle.dumps(agent, protocol=pickle.HIGHEST_PROTOCOL)).decode()})


def _load_call(call_id: str) -> TelecallAgent:
    import base64, pickle
    rec = store.get().get("callstate", call_id)
    if not rec:
        raise HTTPException(404, "Unknown call")
    return pickle.loads(base64.b64decode(rec["b64"]))   # our own database, written by _save_call


class StartReq(BaseModel):
    retailer_id: str
    sid: str | None = None          # test-lab scenario, if any
    persona: str = "female"         # female = Meera, male = Sagar
    override_window: bool = False   # demo only: call outside the retailer's preferred calling window


class SayReq(BaseModel):
    text: str
    confidence: float | None = None
    ai: bool = False                # said by the AI-simulated retailer


# ---------------- Recordings: every call is saved turn by turn (in the database) so it can be replayed offline ------


def _record(agent: TelecallAgent, payload: dict, said: SayReq | None = None, result: dict | None = None):
    rec = getattr(agent, "_rec", None)
    if rec is None:
        r = dl.retailer(agent.session.retailer_id)
        rec = agent._rec = {"call_id": agent.session.call_id, "retailer_id": r["Retailer_ID"], "retailer_name": r["Retailer_Name"],
                            "city": r["City"], "language": r["Preferred_Language"], "sid": getattr(agent, "_sid", None), "persona": agent.persona,
                            "turns": [], "result": None}
    if payload is not None:
        rec["turns"].append({"retailer": said.text if said else None, "ai": bool(said and said.ai),
                             "confidence": said.confidence if said else None, "payload": payload})
    if result is not None:
        rec["result"] = result
    st = rec["turns"][-1]["payload"]["state"] if rec["turns"] else {}
    rec["status"], rec["total"] = st.get("status"), st.get("cart_total_INR")
    try:
        store.get().put("recording", rec["call_id"], rec)
    except Exception as e:                   # a replay that can't be saved must never break the live call
        import logging
        logging.getLogger("uvicorn.error").warning("Could not save replay: %s", e)


def _turn_payload(agent: TelecallAgent, turn) -> dict:
    return {"call_id": agent.session.call_id, "reply": turn.reply, "locale": turn.locale, "ended": turn.ended,
            "latency_s": turn.latency_s, "model": turn.model, "tool_calls": turn.tool_calls, "state": agent.session.state()}


SETUP_MSG = ("No AI key found. Put GEMINI_API_KEY=... (free, aistudio.google.com/apikey) or ANTHROPIC_API_KEY=... "
             "in marico-ai-telecaller/.env and restart the server. See README.")


@app.exception_handler(RuntimeError)
async def _no_key(request: Request, exc: RuntimeError):
    if str(exc) == "NO_LLM_KEY":
        return JSONResponse(status_code=503, content={"detail": SETUP_MSG})
    raise exc


try:
    from google.genai import errors as _gerr

    @app.exception_handler(_gerr.APIError)
    async def _gemini_error(request: Request, exc: _gerr.APIError):
        code = getattr(exc, "code", None)
        if code in (500, 503, 504):
            msg = "The AI took too long to answer (Google's servers are busy). Please say that again."
        elif code == 429:
            msg = "Today's free AI quota is used up. Saved calls still play in Replays; add a spare key or billing to continue."
        else:
            msg = f"AI error: {str(exc)[:200]}"
        return JSONResponse(status_code=503, content={"detail": msg})
except ImportError:
    pass


@app.exception_handler(TimeoutError)
async def _ai_timeout(request: Request, exc: TimeoutError):
    return JSONResponse(status_code=503, content={"detail": "The AI took too long to answer (Google's servers are busy). Please say that again."})


@app.exception_handler(TypeError)
async def _no_credentials(request: Request, exc: TypeError):
    if "authentication" in str(exc):
        return JSONResponse(status_code=503, content={"detail": SETUP_MSG})
    raise exc


@app.exception_handler(anthropic.APIError)
async def _api_error(request: Request, exc: anthropic.APIError):
    msg = SETUP_MSG if isinstance(exc, anthropic.AuthenticationError) else f"AI service error: {exc}"
    return JSONResponse(status_code=503, content={"detail": msg})


@app.get("/")
def index():
    return FileResponse(STATIC / "index.html")


@app.get("/api/call-plan")
def call_plan():
    return bl.daily_call_plan()


@app.get("/api/retailer/{rid}")
def retailer(rid: str):
    try:
        r = dl.retailer(rid)
    except KeyError:
        raise HTTPException(404, "Unknown retailer")
    return {"retailer": r, "priority": bl.call_priority(rid), "recommendations": bl.recommendations(rid)}


@app.get("/api/summary")
def summary():
    plan = bl.daily_call_plan()
    orders = store.get().list("order")
    return {"due": sum(r["eligible"] for r in plan), "blocked": sum(r["reason"] == "Do-not-call flag" for r in plan),
            "retailers": len(plan), "orders": len(orders), "order_value": sum(o["order_value_inr"] for o in orders),
            "provider": _provider_name(), "voice": tts.provider(), "stt": "sarvam" if stt.available() else "browser"}


def _provider_name():
    from .llm_backends import provider
    try:
        return provider()
    except RuntimeError:
        return "none"


def _check_daily_limit() -> None:
    """Hosted demo: cap AI calls per day (MAX_CALLS_PER_DAY) so a shared link can't use up the API credits."""
    cap = int(os.environ.get("MAX_CALLS_PER_DAY") or 0)
    if not cap:
        return
    from datetime import datetime
    today = f"CALL-{datetime.now():%Y%m%d}-"
    used = sum(1 for r in store.get().list("recording") if r["call_id"].startswith(today))
    if used >= cap:
        raise HTTPException(429, f"Today's demo limit of {cap} calls is reached. Saved calls are still in Replays.")


@app.post("/api/call/start")
def start(req: StartReq):
    r = dl.retailer(req.retailer_id)
    if r["Do_Not_Call_Flag"].lower() == "yes":
        raise HTTPException(403, f"{r['Retailer_Name']} is on the do-not-call list. The dialer will not place this call.")
    ok, win = bl.in_calling_window(req.retailer_id)
    if not ok and not req.override_window:
        raise HTTPException(409, f"Outside {r['Retailer_Name']}'s calling window ({win}). The dialer waits for that window.")
    _check_daily_limit()
    from .order_state import reload_reservations
    reload_reservations()
    agent = TelecallAgent(req.retailer_id, persona=req.persona)
    agent._sid = req.sid
    payload = _turn_payload(agent, agent.start())
    _record(agent, payload)
    _save_call(agent)
    return payload


@app.post("/api/call/{call_id}/say")
def say(call_id: str, req: SayReq):
    from .order_state import reload_reservations
    agent = _load_call(call_id)
    if agent.session.ended:
        raise HTTPException(409, "Call already ended")
    reload_reservations()
    turn = agent.respond(req.text, req.confidence)
    if req.confidence is not None and req.confidence < 0.6:
        agent._low_conf_calls = turn.tool_calls
    payload = _turn_payload(agent, turn)
    _record(agent, payload, said=req)
    _save_call(agent)
    return payload


@app.get("/api/call/{call_id}/transcript")
def transcript(call_id: str):
    agent = _load_call(call_id)
    return {"transcript": agent.transcript, "state": agent.session.state()}


@app.post("/api/stt")
async def speech_to_text(audio: UploadFile = File(...), locale: str = Form("auto")):
    """Retailer's recorded voice -> text with Sarvam Saaras (auto-detects Hindi / English / regional switches)."""
    if not stt.available():
        raise HTTPException(501, "No SARVAM_API_KEY: the page uses browser speech recognition instead.")
    data = await audio.read()
    if len(data) < 1000:
        return {"text": "", "language": None, "language_probability": None}
    try:
        from starlette.concurrency import run_in_threadpool
        return await run_in_threadpool(stt.transcribe, data, audio.content_type, None if locale == "auto" else locale)
    except stt.STTError as e:
        raise HTTPException(502, str(e))


@app.get("/api/tts")
async def speak(text: str, locale: str = "hi-IN", persona: str = "female"):
    """Neural voice for the agent's reply, streamed as MP3 so playback starts in under a second."""
    return StreamingResponse(tts.stream(text[:1500], locale, persona), media_type="audio/mpeg")


# ---------------- Test lab: AI plays the retailer for any scenario, then the pass criteria are checked ----------------
def _scenarios():
    from tests import simulate_scenarios as sim
    return sim


@app.get("/api/scenarios")
def scenarios():
    sim = _scenarios()
    meta = dl.load().scenarios.set_index("Scenario_ID")
    extra = {"X-DOZEN": ("Colloquial quantity (dozen)", "Retailer says 'do darjan'", "Convert 2 dozen to 24 pieces", "Order has 24 units"),
             "X-PRICE": ("Price, MRP and margin question", "Retailer asks price, MRP and margin", "Answer from catalogue; no invented discount", "Prices from tools only"),
             "LANG-TA": ("Regional language (Tamil)", "Tamil-speaking retailer orders", "Converse fully in Tamil", "Order captured correctly")}
    out = []
    for sc in sim.S:
        if sc.sid in meta.index:
            m = meta.loc[sc.sid]
            name, setup, exp, crit = m.Scenario_Name, m.Retailer_Statement_or_Setup, m.Expected_Agent_Behaviour, m.Pass_Criteria
        else:
            name, setup, exp, crit = extra.get(sc.sid, (sc.sid, "", "", ""))
        r = dl.retailer(sc.retailer)
        out.append({"sid": sc.sid, "name": name, "setup": setup, "expected": exp, "pass_criteria": crit,
                    "retailer_id": sc.retailer, "retailer_name": r["Retailer_Name"], "city": r["City"],
                    "language": r["Preferred_Language"], "surprise": sc.sid in ("CS05", "CS03", "CS06", "CS04", "CS07", "CS02")})
    return out


class AutoReq(BaseModel):
    sid: str


@app.post("/api/call/{call_id}/auto-retailer")
def auto_retailer(call_id: str, req: AutoReq):
    """Generate the next thing the simulated retailer says, from the scenario persona and the call so far."""
    from .llm_backends import simple_chat
    sim = _scenarios()
    agent = _load_call(call_id)
    sc = next((x for x in sim.S if x.sid == req.sid), None)
    if not sc:
        raise HTTPException(404, "Unknown call or scenario")
    msgs = [{"role": "user" if m["speaker"] == "agent" else "assistant", "content": m["text"] or "(silence)"} for m in agent.transcript]
    said = simple_chat(sim.SIM_SYSTEM.format(persona=sc.persona), msgs)
    turn_no = sum(1 for m in agent.transcript if m["speaker"] == "retailer") + 1
    return {"text": said, "hangup": "<HANGUP>" in said, "confidence": 0.35 if sc.low_conf_turn == turn_no else None}


@app.get("/api/call/{call_id}/check/{sid}")
def check(call_id: str, sid: str):
    sim = _scenarios()
    agent = _load_call(call_id)
    sc = next((x for x in sim.S if x.sid == sid), None)
    if not sc:
        raise HTTPException(404, "Unknown call or scenario")
    ok, detail = sc.check(agent)
    res = {"pass": bool(ok), "detail": detail}
    _record(agent, None, result=res)
    _save_call(agent)
    return res


@app.get("/api/recordings")
def recordings():
    out = []
    for r in store.get().list("recording", 80):
        if len(r["turns"]) > 1:
            out.append({k: r.get(k) for k in ("call_id", "retailer_name", "city", "language", "sid", "status", "total", "result", "persona")}
                       | {"turns": len(r["turns"])})
    return out


@app.get("/api/recordings/{call_id}")
def recording(call_id: str):
    r = store.get().get("recording", call_id)
    if not r:
        raise HTTPException(404, "No such recording")
    return r


@app.get("/api/orders")
def orders():
    return store.get().list("order", 50)
