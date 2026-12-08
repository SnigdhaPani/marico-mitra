# Marico AI Telecaller (prototype)

An AI voice sales agent ("Meera") that calls General Trade retailers in their language, recommends a personalised,
stock-checked replenishment order plus one cross-sell, reads it back, takes explicit confirmation and writes a
structured order for the distributor system. Built on the synthetic data pack.

- Solution write-up (architecture, business logic, impact, roadmap): [docs/Solution_Document.md](docs/Solution_Document.md)
- Code: `app/` · tests: `tests/` · orders and events written to `output/`

## Project structure

```
marico-ai-telecaller/
├── app/                      BACK END (Python, FastAPI) + FRONT END
│   ├── static/index.html     FRONT END: the whole web page (Calls, Test lab, Replays, voice, mic)
│   ├── server.py             BACK END: web server and API (/api/call/..., /api/tts, /api/stt, /api/recordings)
│   ├── agent.py              The AI agent: persona prompt (Meera/Sagar), 16 tools, conversation loop
│   ├── business_logic.py     Rules: who to call, suggested quantity, cross-sell, units, calling windows
│   ├── order_state.py        Order cart, stock reservations, read-back check, order JSON
│   ├── data_layer.py         Reads the Excel dataset
│   ├── llm_backends.py       AI providers: Gemini (free) or Claude
│   ├── tts.py / stt.py       Voice: Sarvam Bulbul (speaking) and Saaras (listening), with fallbacks
├── data/                     Marico_Synthetic_Data.xlsx (the dataset given in the challenge)
├── docs/Solution_Document.md Deliverables A to E: architecture, scale plan, business logic, impact, roadmap
├── tests/                    Unit tests + AI-vs-AI scenario simulator
├── requirements.txt          Python packages
└── render.yaml               Hosting setup for Render
```

The front end is a single HTML file served by the back end, so there is one app to run and host.

## Run it

```bash
cd marico-ai-telecaller
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
# put ONE key in .env:
#   GEMINI_API_KEY=...      free tier, from aistudio.google.com/apikey
#   ANTHROPIC_API_KEY=...   paid, from console.anthropic.com
.venv/bin/uvicorn app.server:app --port 8000
```
Open http://localhost:8000 **in Chrome** (voice input needs Chrome), allow the microphone, pick a retailer from
"Due now", click **Start call**, and play the retailer by speaking or typing.

The AI provider is picked from whichever key is in `.env` (force one with `MARICO_PROVIDER=gemini|claude`).
Gemini tries `gemini-3.5-flash`, then `gemini-3.5-flash-lite`, `gemini-4-hydrogen`, `gemini-3.8-flash`, and moves on automatically
when a model is busy or out of free quota (`MARICO_GEMINI_MODELS` to change). Claude uses `MARICO_MODEL` (default `claude-opus-5-5`).
`MARICO_EFFORT` (default `low`) keeps replies fast for voice. On the free Gemini tier, run the scenario suite in small batches.

**Indian speech (optional, recommended):** add `SARVAM_API_KEY=...` (from dashboard.sarvam.ai; signup includes free credits)
for Sarvam speech-to-text and Bulbul voices. Without it, the app uses browser speech recognition and free neural voices.
A call costs roughly ₹5 of Sarvam credit.

**Never run out of quota in a live demo**
- Add spare free keys: `GEMINI_API_KEY_2=...`, `GEMINI_API_KEY_3=...` (each from a *different* Google Cloud project; up to 5).
  When one key's quota is used up, the next takes over automatically.
- Or turn on billing for one Gemini key (pay-as-you-go): no daily cap, and a whole demo costs a few rupees.
- Every call is saved in `output/recordings/`. The **Replays** tab plays any saved call back with voice, fully offline,
  with no AI and no quota. Record your best runs the day before the interview as a backup.

## Test it

```bash
.venv/bin/pytest -q                                   # 10 rule tests, no API key needed
.venv/bin/python -m tests.simulate_scenarios          # all 19 scenarios + Tamil call, AI plays the retailer
.venv/bin/python -m tests.simulate_scenarios CS04 CS07  # just some
```
The simulation writes `output/scenario_report.md` and one transcript per scenario in `output/transcripts/`.

## How it's built

| File | Role |
|---|---|
| `app/data_layer.py` | Loads the workbook; retailer, product, stock and history lookups |
| `app/business_logic.py` | Call plan (who/when), replenishment and cross-sell (what/how much), SKU search, unit conversion |
| `app/order_state.py` | Call session and order state machine: identity gate, stock/MOQ validation, read-back + confirmation guard, JSON order, event log |
| `app/agent.py` | The agent: 16 tools; persona, call flow and hard rules in the system prompt |
| `app/llm_backends.py` | Provider adapters: Gemini (free) and Claude, same interface; model fallback chain |
| `app/tts.py` | Agent voice: Sarvam Bulbul (Indian voices, one "Meera" per language), falls back to free neural voices |
| `app/stt.py` | Retailer speech-to-text: Sarvam Saaras with Marico brand names as key terms; page falls back to browser recognition |
| `app/server.py` | FastAPI endpoints for the UI |
| `app/static/index.html` | Call plan, live voice call, cart, events and the structured order |
| `tests/` | Rule tests and the LLM-driven scenario simulator |

Demo tips for the surprise scenarios: switch to English mid-call; ask for Livon Serum 100 ml at a D001 retailer
(out of stock); say "pichhli baar galat quantity aayi thi"; change "10 nahi 15"; say "2 box"; say "5 baje ke baad call karna";
ask for a discount; say "main owner nahi hoon". R001 Sharma Traders is on the do-not-call list, so the dialer refuses it.
