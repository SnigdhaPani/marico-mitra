# Marico Mitra: AI voice telecaller for General Trade

An AI sales agent (**Meera**, or **Sagar**) that calls kirana and General Trade retailers in their language. It confirms
who it is speaking to, recommends a stock-checked replenishment order plus one cross-sell, handles complaints and
objections, reads the order back, takes explicit confirmation and writes a structured order for the distributor system.
Built on the synthetic data pack from the challenge.

**Live demo:** https://marico-mitra.vercel.app *(open in Chrome on a laptop; allow the microphone)*  
Backup link: https://marico-mitra.onrender.com *(may take a minute to wake up)*

| Deliverable | Where |
|---|---|
| A. Working prototype | Live demo above · code in [`app/`](app) |
| B. Architecture + roadmap to 5 lakh outlets/day | [Solution Document §B](docs/Solution_Document.md) · [diagrams](docs/diagrams) |
| C. Business logic (who / what / how much / when) | [Solution Document §C](docs/Solution_Document.md) · [`app/business_logic.py`](app/business_logic.py) |
| D. Impact | [Solution Document §D](docs/Solution_Document.md) |
| E. Future roadmap | [Solution Document §E](docs/Solution_Document.md) |
| Solution Document (PDF) | [docs/Marico_Mitra_Solution_Document.pdf](docs/Marico_Mitra_Solution_Document.pdf) |
| **Solution presentation** (5 slides: architecture, technology stack, key integrations) | [PDF](docs/Marico_Mitra_Presentation.pdf) · [PowerPoint](docs/Marico_Mitra_Presentation.pptx) |
| **Scalability approach** (3 slides: pilot to 5 lakh retailers) | [PDF](docs/Marico_Mitra_Scalability_Approach.pdf) · [PowerPoint](docs/Marico_Mitra_Scalability_Approach.pptx) |
| Detailed deck (13 slides, backup for questions) | [docs/Marico_Mitra_Detailed_Deck.pptx](docs/Marico_Mitra_Detailed_Deck.pptx) |
| Demo video (3 min: a real call on the live prototype: out-of-stock, quantity change and box quantity) | [Watch on YouTube](https://youtu.be/0gKRWVW2lgI) · [file](docs/Marico_Mitra_Demo.mp4) |
| Explainer video (7.5 min: problem, call flow, architecture, every tech choice and why, business logic, scale, impact, roadmap) | [Watch on YouTube](https://youtu.be/spY5VFnThjc) · [file](docs/Marico_Mitra_Explainer.mp4) |

![Architecture as built](docs/diagrams/architecture_prototype.png)

## Try it in 2 minutes

1. Open the live demo and pick a retailer from **Due now** (the call plan, ranked by days since last order).
2. Press **Call**. Meera opens: *"Namaste! Kya meri baat \<shop\> se ho rahi hai?"*
3. Play the retailer: speak (mic button) or type. Hindi, English, Hinglish and other Indian languages work.
4. Watch the right side: cart, stock checks, call events and, after you confirm, the order JSON.
5. **Replays** plays back saved calls with voice, no AI needed.

Things to try (the brief's surprise scenarios):

| Say | What the agent does |
|---|---|
| Switch to English mid-call | Continues in English |
| Ask for Livon Serum 100 ml at a D001 retailer | Out of stock: says so and offers an alternative in stock |
| "Pichhli baar galat quantity aayi thi" | Logs a complaint, gives a complaint number, returns to the order only if you want |
| "10 nahi, 15 kar do" | Updates the quantity and re-checks stock |
| "2 box" | Asks how many pieces, never guesses a box size |
| "Abhi nahi, 5 baje ke baad call karna" | No order; schedules a callback |
| "Main owner nahi hoon" | Takes a callback for the decision maker |
| Call R001 Sharma Traders | Refused: on the do-not-call list |

## How it works

```
Browser (Chrome)  ── mic audio / text ──►  FastAPI server  ──►  Gemini (conversation)
   ▲                                            │  16 tools  ──►  business rules, stock, cart, order (Python)
   └──── agent voice (Microsoft neural) ◄───────┤
                                                └──►  Postgres: orders, call state, events, replays
```

- **The AI owns the conversation; code owns the numbers.** Quantities, prices, stock, margins and order totals only ever
  come from tool calls over the dataset. The model is told never to invent names, margins, schemes or ticket numbers.
- **Guard rails in code, not only in the prompt:** identity check before any order talk, stock and MOQ validation,
  read-back before confirmation, one order per call (database key), do-not-call list, calling windows.
- **Speech out:** free Microsoft neural Indian voices speak every reply: Swara for Hindi, Neerja for English and a
  native voice for each other language. Marico brand names are re-spelt for the voice, so "Saffola" is said correctly
  in Hindi. Sarvam Bulbul is the backup voice (and the only Odia voice); the browser's own voice is the last resort.
  In production the same voices come from licensed Azure AI Speech.
- **Speech in:** Sarvam Saaras (speech-to-text, with Marico brand names as key terms), falling back to the browser's
  speech recognition. Typed replies need no speech service at all.
- **Reliability:** each call's state is saved after every turn, so any server instance can continue it; AI requests are
  raced across models when one is slow; a failed AI turn is undone so the retailer can simply repeat.
- **Distributor system (DMS):** simulated. Confirmed orders are stored with status `QUEUED_FOR_DMS`.

| Part | Technology |
|---|---|
| Back end | Python 3.11, FastAPI |
| AI | Google Gemini (Flash-Lite first, automatic fallback models); Claude supported as an alternative |
| Voice | Speaking: Microsoft neural voices (free in the prototype; Azure AI Speech in production), Sarvam Bulbul as backup. Listening: Sarvam Saaras, browser fallback |
| Data | Challenge workbook (`data/Marico_Synthetic_Data.xlsx`) via pandas |
| Storage | PostgreSQL (SQLite when no database is configured) |
| Front end | One HTML page served by the back end |

## Code map

| Path | Role |
|---|---|
| [`app/agent.py`](app/agent.py) | Persona, call flow and rules; 16 tools; conversation loop |
| [`app/business_logic.py`](app/business_logic.py) | Who to call and when, suggested quantities, cross-sell, unit conversion |
| [`app/order_state.py`](app/order_state.py) | Cart, stock reservations, read-back and confirmation guard, order record |
| [`app/store.py`](app/store.py) | Database: orders, call state, events, replays |
| [`app/llm_backends.py`](app/llm_backends.py) | Gemini and Claude adapters, model fallback |
| [`app/tts.py`](app/tts.py) · [`app/stt.py`](app/stt.py) | Voice out and voice in |
| [`app/server.py`](app/server.py) | API for the web page |
| [`app/static/index.html`](app/static/index.html) | The web page |
| [`tests/`](tests) | 36 automated tests + an AI-vs-AI simulator for all 19 data-pack scenarios |

## Tests

```bash
pip install -r requirements-dev.txt
pytest -q                               # 36 tests, no API key needed
python -m tests.simulate_scenarios      # 19 scenarios, AI plays the retailer (needs GEMINI_API_KEY)
```

Assumptions and data notes (for example, the workbook README lists 20 scenarios and 100 inventory rows; the sheets
contain 19 and 200) are in the [Solution Document](docs/Solution_Document.md).
