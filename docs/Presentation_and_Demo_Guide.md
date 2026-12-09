# Marico Mitra: presentation and demo guide

For the presenter. This guide covers what to submit, how to run the 15-minute presentation (Round 1), a 3-minute demo video script, a live demo with a backup, and questions to expect in the technical round (Round 2).

---

## 1. What to submit (by 10 Dec, EOD)

| Item | File or link |
|---|---|
| A. Working prototype | https://marico-mitra.vercel.app (backup: https://marico-mitra.onrender.com) |
| Code | https://github.com/SnigdhaPani/marico-mitra (public; README explains how to test) |
| B–E. Solution document | `docs/Marico_Mitra_Solution_Document.pdf` |
| Solution presentation (max 5 slides) | `docs/Marico_Mitra_Presentation.pptx` and `.pdf` (5 slides, speaker notes on every slide) |
| Scalability approach (2–3 slides) | `docs/Marico_Mitra_Scalability_Approach.pptx` and `.pdf` (3 slides, speaker notes on every slide) |
| Detailed deck (backup, not a required item) | `docs/Marico_Mitra_Detailed_Deck.pptx` (13 slides) |
| Explainer video | https://youtu.be/spY5VFnThjc (YouTube, unlisted; file: `docs/Marico_Mitra_Explainer.mp4`) (7.5 min narrated walkthrough of the deck, architecture and tech choices) |
| Architecture diagrams | `docs/diagrams/architecture_prototype.png`, `architecture_production.png`, `call_flow.png` |
| Demo video | https://youtu.be/0gKRWVW2lgI (YouTube, unlisted; file: `docs/Marico_Mitra_Demo.mp4`) (3 min, a real call on the live site; section 3 shows what it covers) |

Before sending, open the live link in a private window: the first page should load in about a second, and the **Replays** tab should list saved calls.

---

## 2. Round 1: 15-minute presentation

Submit the two short decks. For a full 15-minute talk, use the detailed deck (`docs/Marico_Mitra_Detailed_Deck.pptx`); its speaker notes hold the full talk. Timing:

| Slides | Minutes | Message |
|---|---|---|
| 1 Title | 0.5 | What I built, in one line |
| 2 Problem | 1.5 | 31 of 100 retailers due today, 10 languages, 17% of retailer–SKU pairs short of stock |
| 3 Call flow | 1.5 | 8 steps, 10 exceptions |
| 4 Design principle | 1.5 | The AI talks; code decides every number |
| 5 Architecture | 1.5 | Live, hosted, restart-safe |
| 6 Business logic | 2 | Who, what, how much, when to hand over |
| 7 Surprise scenarios | 1 | Each one enforced in code |
| 8 Testing | 1 | 36 tests + 19-scenario simulator |
| 9 Scale | 1.5 | 5 lakh/day → ~5,000 parallel calls at peak |
| 10 Impact | 1 | Cost per order, coverage, accuracy (assumptions) |
| 11 Roadmap | 1 | 4 phases with exit gates |
| 12 Live demo | 3+ | One real call (section 4) |

Tips:
- Lead with the demo if the panel seems impatient: slides 1 → 12 → back to 4.
- Say "assumption" whenever you quote an impact number. The brief allows logical assumptions; stating them is a strength.
- If asked "is it Claude or Gemini?": the code supports both behind one interface; Gemini Flash-Lite runs the demo because it is fast and cheap, and the test suite decides which model is good enough.

---

## 3. Demo video script (about 3 minutes)

The finished demo video (https://youtu.be/0gKRWVW2lgI) follows this script: a real call recorded on the live site, with the waits for the AI shortened. Use the same script for the live demo in Round 1. To record your own version, record Chrome with a headset microphone (QuickTime: File → New Screen Recording, choose the headset mic); open the site once first so it is warm, and run one practice call.

| Time | On screen | Say (voice-over) | Do (as the retailer) |
|---|---|---|---|
| 0:00 | Home page, Due now list | "This is Marico Mitra. Every morning it builds a call plan: retailers due to reorder, ranked by how overdue they are, called in their preferred window." | Point at the due list |
| 0:15 | Pick **R004 Anand Traders, Indore** (Hindi, distributor D001) | "Anand Traders buys Parachute, Livon and Saffola. Meera will call in Hindi." | Click the retailer, press **Call** |
| 0:25 | Meera: "Namaste! Kya meri baat Anand Traders se ho rahi hai?" | | Say: **"Haan ji, bol rahe hain"** |
| 0:35 | Meera introduces herself, asks for a minute | "History is shared only after the shop confirms." | Say: **"Haan bataiye"** |
| 0:50 | Meera recalls last order | "She recalls what they took last time and asks, rather than pushes." | Say: **"Parachute 200 ml das piece bhej do"** |
| 1:05 | Cart shows the line | "Stock and MOQ are checked by code before anything is added." | Say: **"Aur Livon serum 100 ml bhi chahiye"** |
| 1:20 | Out of stock, 50 ml offered | "Livon 100 ml is out of stock at this distributor. She says so and offers the 50 ml, which is in stock." | Say: **"Theek hai, 50 ml ke 6 de do"** |
| 1:35 | | "Now a quantity change." | Say: **"Parachute 10 nahi, 15 kar do"** |
| 1:45 | | "And a box quantity, which the data has no conversion for." | Say: **"Masala oats 2 box"** |
| 1:55 | Meera asks for pieces | "She asks for total pieces instead of guessing." | Say: **"24 piece"** |
| 2:05 | Read-back with total | "Before any order: a full read-back of the latest cart." | Say: **"Haan, confirm kar do"** |
| 2:20 | Order JSON panel | "The order is saved once, keyed by call, with status QUEUED_FOR_DMS for the distributor system." | Scroll the order JSON |
| 2:35 | Replays tab | "Every call is saved and can be replayed with voice. 36 automated tests check the rules, and a simulator is written for all 19 scenarios." | Open Replays |
| 2:50 | Architecture slide (optional) | "The AI talks; code decides every number. Thank you." | |

If Meera's wording differs, that's expected (she uses her own words each call). Follow her lead with the same retailer lines.

---

## 4. Live demo plan and backup

1. **Primary:** the live site with your voice (as in the video). Use a headset; laptop mics pick up room noise.
2. **If speech recognition struggles:** type the same lines into the text box. The agent and the rules are identical.
3. **If the AI is slow or fails:** open **Replays** and play a saved call (voice included, no AI or network to the AI needed).
4. **If the site is unreachable:** use the backup link https://marico-mitra.onrender.com (allow about a minute to wake), or show the demo video.

The day before: check Gemini quota or billing, run one full call on the live site, and record it so it is in Replays.

---

## 5. Round 2: technical questions to expect

**Why tools instead of just a long prompt?**
Rules in a prompt are requests; rules in tools are guarantees. The add-item tool refuses quantities above stock; place-order refuses if the cart changed after the read-back; there is no discount tool. The model decides how to say things, not what is true.

**How do you stop the AI from hallucinating prices or stock?**
Every number comes from a tool result over the dataset. The prompt forbids inventing numbers, and the order is re-validated in code at commit. Margins are never stated as a percentage from memory; earnings are explained as MRP versus billing price from the data.

**What happens if the server restarts in the middle of a call?**
Call state is saved to Postgres after every turn, so any instance continues the call. Orders are stored once per call ID (primary key), so a repeated or parallel confirm returns the same order. Tested: a call continuing across four separate "servers".

**Two retailers buying the last units at the same time?**
Stock reservations are rebuilt from today's orders on each request and checked inside a lock at commit. In production: atomic reservation in Redis or the DMS.

**How does it scale to 5 lakh calls a day?**
About 15 lakh talk-minutes; ~2,800 average and ~5,000 peak parallel calls (17:00–19:00). Stateless workers that autoscale, Redis for live state, multi-provider SIP telephony, streaming speech with barge-in, and a model router. The rules engine stays the same.

**Latency?**
Prototype: about 1–3 s per turn on a paid model tier; the free tier can be slower. Production target is under 1.2 s from end of speech to first audio: streaming STT, streaming LLM tokens, sentence-level TTS, and short filler lines during tool calls.

**Cost per call?**
Prototype stack, per 3-minute call: about ₹2–3 for the LLM and ₹4–5 for speech; telephony adds about ₹2–3. With a small model, about ₹6–15 per call, so ₹15–40 per order versus ₹50–80 for a human telecaller (assumptions to be validated in a pilot).

**Why Gemini and not Claude or GPT?**
The adapter supports Gemini and Claude behind one interface. Gemini Flash-Lite was chosen for the demo for speed, cost and a free tier. In production, the cheapest model that passes the scenario suite wins, and hard turns can go to a stronger model.

**Why Microsoft voices to speak, and Sarvam to listen?**
Speaking: the Microsoft neural voices (Swara for Hindi, Neerja for English, a native voice for each other language) sound natural, cost nothing in the prototype and have no credit limit, so a live demo can't run out. Marico brand names are re-spelt for the voice so "Saffola" is said correctly. In production the same voices come from licensed Azure AI Speech (about ₹2 per call); Sarvam Bulbul is the backup and the only Odia voice. Listening: Sarvam Saaras is built for Indian languages and Hinglish code-mixing and takes Marico brand names as key terms, so "Saffola" isn't misheard; the browser's speech recognition is the fallback, and typing needs no speech service.

**How do you test a conversational agent?**
Two layers: 36 deterministic tests (no AI) for the rules and failure cases, and a simulator where a second model plays the retailer, written for all 19 scenarios (the latest run attempted 6: 3 passed, 3 stopped on AI quota or service errors; a full run needs a paid quota); pass or fail is decided by code from the final order and events, not by a model's opinion.

**What would you do with the 30 days after a pilot starts?**
Weekly QA of 1–2% of calls by humans, every new failure turned into a test scenario, acceptance rates per cross-sell SKU to tune recommendations, and A/B against human telecalling on matched outlets.

**Data issues you found?**
The workbook README says 20 scenarios and 100 inventory rows; the sheets have 19 and 200. There are no owner names (so the agent asks for the shop), 42 duplicate shop names (so we key on retailer ID), no box-to-piece master (so the agent asks for pieces), and purchase frequency sometimes contradicts days since last order.

**Privacy and compliance?**
Consent-based outbound calling, DNC list checks before dialing, recording disclosure, calling hours, PII redaction in logs, data retention limits. The prototype already honours the DNC flag and refuses to share history before identity is confirmed.

**What doesn't the prototype do yet?**
Real phone lines (it runs in the browser), live DMS integration (orders are queued in the database), streaming barge-in, and scheme/discount logic. All are in the roadmap.
