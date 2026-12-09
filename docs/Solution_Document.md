# Marico Mitra: Meera, an AI sales rep for Marico's General Trade channel

**Marico AI Telecalling Build Challenge: solution document** · Snigdha Pani

Live prototype: **https://marico-mitra.vercel.app** (Chrome on a laptop; allow the microphone) · Code: **https://github.com/SnigdhaPani/marico-mitra** · Demo video (3 min): **https://youtu.be/0gKRWVW2lgI** · Explainer video (7.5 min): **https://youtu.be/spY5VFnThjc** · All data is the synthetic workbook supplied with the challenge.

---

## Summary

Meera is a voice agent that phones a kirana retailer in their own language, confirms who it is speaking to, reminds them what they bought last time, proposes a replenishment order sized to their buying cycle and capped at what the distributor actually has, makes at most one relevant cross-sell, reads the full order back, takes an explicit "yes", and writes a structured order for the distributor's system. It handles the messy parts of a real call (switching language, out-of-stock items, "2 boxes", "call me after 5", complaints, wrong person, "don't call again") and hands over to a human when it should.
The core design choice: **the LLM owns the conversation; code owns every number and every rule.** The AI model cannot invent a price, a stock figure, a discount or a unit conversion. It has to ask tools, and the order state machine re-checks everything before an order is created.

---

## A. Working prototype: what it does

| Capability (from brief) | How the prototype does it | Where |
|---|---|---|
| Voice interaction | Sarvam Saaras speech-to-text (auto-detects Hindi/English/regional, primed with Marico brand names, browser recognition as fallback) and Microsoft neural voices for speech (Swara Hindi, Neerja English, a native voice per language; brand names re-spelt so "Saffola" is said correctly), with Sarvam Bulbul as the backup voice; hands-free turn-taking with pause detection; typing fallback | `app/stt.py`, `app/tts.py`, `app/static/index.html` |
| Retailer identification | Retailer chosen from the daily call plan; the agent asks for the shop by name (the data has no owner names, so it never guesses one); history is released only after `confirm_identity(true)` | `order_state.CallSession.confirm_identity` |
| Language adaptation | Starts in `Preferred_Language`, replies in native script; `switch_language` tool changes the speech-recognition and voice locale mid-call without losing the cart | `agent.py`, UI |
| Personalisation | Refers to the last order quantity per SKU; leads with the 2–3 most urgent items | `business_logic.recommendations` |
| Product discovery | Catalogue search with colloquial terms (nariyal tel, chhoti bottle, deo) and ambiguity flag | `business_logic.search_products` |
| Recommendations | Urgency-ranked replenishment + one cross-sell/upsell | §C below |
| Inventory awareness | Every suggestion and every order line checked against the retailer's mapped distributor stock, net of orders already placed in the session | `order_state.available` |
| Order capture | SKU + quantity + unit (piece, dozen/darjan, litre, kg); box/case/peti is rejected until clarified | `business_logic.normalise_quantity` |
| Order validation | SKU exists, MOQ, stock, whole units; re-validated at commit | `order_state.place_order` |
| Hosted demo | Vercel (Mumbai region, serverless) with Neon Postgres for orders, call state, events and replays; call state is saved after every turn, so any instance can continue a call; `/health` check; daily call cap. Backup copy on Render | `vercel.json`, `api/index.py`, `render.yaml` |
| Order confirmation | Order can only be placed if the **current** version of the cart was read back; any change after a read-back forces a new read-back | version counter in `CallSession` |
| Structured output | JSON order with retailer, distributor, lines, billing price, value, confirmation utterance and status; one order per call (database key), survives restarts; DMS hand-off simulated (`QUEUED_FOR_DMS`) | `store.py` (Postgres when hosted, SQLite locally) |
| Exception handling | Callback, complaint, human escalation, do-not-call, market insight, wrong person, refusal fallback: each logged as a typed event; complaints get a complaint number the agent reads out | `store.py` (events table) |

![One call, step by step](diagrams/call_flow.png)

Sample structured order (produced by the prototype):

```json
{
  "order_id": "ORD-20261207-364722", "call_id": "CALL-…", "order_channel": "AI_TELECALL",
  "retailer_id": "R003", "retailer_name": "Friends Provisions", "distributor_id": "D001",
  "conversation_language": "Hindi",
  "lines": [{"line_no": 1, "sku_id": "P001", "product_name": "Parachute Coconut Oil", "pack_size": "500 ml",
             "quantity_units": 15, "unit_billing_price_inr": 176, "line_value_inr": 2640, "line_source": "retailer_request"}],
  "order_value_inr": 2640, "pricing_basis": "Distributor_Billing_Price_INR", "discount_applied_inr": 0,
  "confirmation_status": "CONFIRMED_BY_RETAILER", "confirmation_utterance": "haan, confirm kar dijiye",
  "status": "QUEUED_FOR_DMS",
  "dms_integration": "simulated (prototype: stored in the order database, no live DMS)"
}
```

### How it was tested
1. **Automated tests (no AI needed, 36 tests, all passing):** a call continuing across four separate server instances, persistence across restarts, rebuilt stock reservations, no duplicate orders (repeated and parallel), failed save places nothing, complaint number, call script; do-not-call exclusion, no data before identity, out-of-stock rejection with an alternative, stock cap, quantity change requires a fresh read-back, box not guessed, colloquial units, SKU ambiguity, no overselling across two calls on the same distributor, recommendations capped at stock.
2. **Scenario simulator (written for all 19 `Call_Scenarios` + a Tamil call):** a second model plays the retailer from a persona; pass/fail is decided by **code** looking at the final order and events (e.g. CS04 passes only if the placed order has 15 units; CS07 passes only if no box conversion was guessed). Latest run: 6 scenarios attempted, 3 passed (busy retailer, out-of-stock, language switch); the other 3 stopped on AI service errors (timeout, overload, free-tier quota), so they gave no result. A full 19-scenario run needs a paid AI quota and is the first gate in §E. The command writes its report to `output/scenario_report.md`.

---

## B. Product and technology architecture

![Architecture as built](diagrams/architecture_prototype.png)

| Layer | Prototype choice | Why | Production choice |
|---|---|---|---|
| Voice interface | Web page (Chrome) | Zero setup, live demo | Telephony (SIP trunk via Exotel/Twilio), consent-based outbound, call recording |
| Speech-to-text | Sarvam Saaras v4: browser records, stops on a pause, server transcribes with language auto-detect and Marico brand names as key terms ("Parachute", "Saffola", "Set Wet"). Falls back to the browser's Web Speech API | Built for Indian languages and Hinglish code-mixing; brand key terms stop "Saffola" being heard as something else; ~₹0.5 per minute | Sarvam real-time streaming STT over the telephony audio (8 kHz supported); low confidence → "please repeat" |
| Text-to-speech | Microsoft neural Indian voices first (Swara for Hindi, Neerja for English, native voices for 8 Indian languages; Assamese borrows the Bengali voice), streamed MP3; brand names re-spelt for the voice. If a voice fails or the language has none (Odia): Sarvam Bulbul, then the browser voice | Human-sounding speech is what makes the call feel like a person, not an IVR; free in the prototype, so a live demo can't run out of credits | Same voices via Azure AI Speech (official, SLA), or Sarvam Bulbul / Google TTS; streamed over telephony |
| Language model | Provider-neutral adapter: Google Gemini (`gemini-3.5-flash-lite` first, automatic fallback across models; a slow request is raced against the next model) or Claude via tool/function calling | Strong multilingual reasoning and reliable tool calling; no lock-in to one vendor | Smallest model that passes the eval suite (e.g. Claude Haiku 5.5 / Sonnet 5.5), prompt caching, streaming |
| Conversation logic | System prompt = persona, spoken-Hinglish style guide with example lines, 8-step call flow, hard rules | Sounds like a rep who knows the shop: short turns, everyday words, no bot phrases | Same, versioned; A/B-tested prompts |
| Recommendation engine | Rules on purchase history, frequency and stock | Explainable to sales teams on day 1 | Add a demand-forecast model per outlet × SKU, peer-basket ML, scheme awareness |
| Data integration | Excel → pandas; JSON order files | Matches the supplied data | REST to DMS (stock, price, order post), CRM (tasks), data lake (analytics) |
| Guardrails | Identity gate, stock/MOQ/unit validation, read-back version check, no discount tool | Safety doesn't depend on the LLM obeying | Same, plus audit log, PII redaction, consent and DNC registry checks |

**Why tools and not "just a prompt".** In a prompt-only bot, "never sell more than stock" is a request to the model. Here it is code: the `add_or_update_item` tool rejects 12 units when 6 are available, `place_order` refuses if the cart changed after the read-back, and there is simply no discount tool. The LLM decides *how to say it*; it cannot decide *what is true*.

### Roadmap to 5 lakh outlets called per day

![Production architecture](diagrams/architecture_production.png)

Sizing (assumptions: average call 3 minutes, calls 10:00–19:00, 40% of retailers prefer 17:00–19:00 as in the data):

| | Value |
|---|---|
| Talk minutes per day | 5,00,000 × 3 = **15 lakh minutes** |
| Average concurrency over 9 hours | ≈ 2,800 parallel calls |
| Peak concurrency (2 lakh calls in the 17:00–19:00 window) | ≈ **5,000 parallel calls**; design for 6–8k |
| LLM tokens per call (≈10 turns, cached system prompt + history) | ~50–80k input, ~1.5k output |

What has to change:
1. **Stateless call workers + shared state.** Move `CallSession` into Redis; any worker can serve any turn; autoscale on concurrent calls.
2. **Streaming voice pipeline.** Streaming STT → LLM token streaming → sentence-level TTS, with barge-in. Target < 1.2 s from end of retailer speech to first agent audio. In the prototype a simple turn takes ~2–5 s and turns with several lookups take longer; the agent already asks the model for parallel tool calls and plays a short filler ("ek second, check kar rahi hoon") instead of dead air.
3. **Model routing for cost.** At this volume model price dominates. Use the smallest model that passes the scenario suite, prompt caching for the static prompt and tools, and escalate only hard turns (complaints, disputes) to a larger model. Re-run the eval on every change.
4. **Dialer and scheduler.** Nightly job builds the call plan (§C1) per distributor; a dialer spreads calls across each retailer's preferred window, retries no-answers twice, enforces DNC and telecom-regulation calling hours.
5. **Inventory concurrency.** Thousands of calls may sell the same distributor's last units: reserve stock atomically at order commit (the prototype already does this in-process), with near-real-time DMS sync.
6. **Telephony.** Multiple SIP trunk providers across regions for capacity and failover; number pooling per state; registered headers per regulation.
7. **Rollout.** 1 distributor (~1,500 outlets) → 5 states (~50,000) → national (5 lakh), each gate based on conversion, order accuracy, complaint rate and retailer opt-out rate.
8. **Observability.** Every call: transcript, tool trace, latency per turn, outcome, order accuracy. Weekly QA sampling of 1–2% of calls by humans.

---

## C. Business logic: how the agent decides

### C1. When to call a retailer
For each retailer, every morning:
- **Exclude** if `Do_Not_Call_Flag = Yes` (3 retailers in the data, including R001 Sharma Traders, the retailer in the brief's sample conversation; the dialer refuses the call).
- **Due ratio** = days since their most recent order ÷ `Purchase_Frequency_Days`. Eligible if ≥ 0.8, so we call slightly *before* the shelf runs dry.
- **Priority score** = min(due ratio, 3) × log₁₀(typical order value) × (0.5 + share of their SKUs that are overdue). The log keeps big outlets on top without starving small ones.
- **Time** = inside `Preferred_Calling_Window`. Busy → callback at the time they ask; no answer → retry later in the window.

On the snapshot date (20 Nov 2026) this gives **31 retailers due**, 66 not yet due, 3 blocked. The due list covers 10 languages, which is why multilingual handling matters from day 1.

### C2. What to recommend
1. **Replenishment first**: SKUs the retailer already buys, ranked by urgency (days since last order ÷ purchase cycle), then by monthly value. Out-of-stock SKUs drop to the bottom and are mentioned only if the retailer asks.
2. **Then at most one cross-sell/upsell**, chosen from `Cross_Sell_Opportunity`: Parachute 200 ml → 500 ml trade-up (only if they buy 200 ml), Saffola Gold, Livon/Set Wet personal care, Saffola Oats. Only SKUs they *don't* already buy, and only if in stock. If there is no mapped opportunity, fall back to the SKU most bought by **peer outlets in the same segment** that this retailer does not stock.
3. The pitch is framed around the retailer's benefit: what similar shops sell, a bigger pack, or earnings stated as MRP vs their billing price, both read from the data (never a margin percentage from memory).

### C3. How much to recommend
```
cycle_need = Average_Monthly_Quantity × (Purchase_Frequency_Days / 30)
suggested  = round(0.6 × cycle_need + 0.4 × Last_Order_Quantity)
suggested  = max(MOQ, min(suggested, distributor stock available))
```
Blending the forecast with the last order keeps the suggestion credible ("you took 12 last time; 14 would cover you till next visit"). The cap means we never suggest what we can't deliver. Cross-sell starter packs are small (2–6 units) to make trial easy. The agent *suggests*; the retailer decides.

### C4. When to cross-sell
Only when all hold: (a) the core order is captured, (b) the retailer is not in a hurry, annoyed or complaining, (c) the SKU is in stock, (d) it hasn't already been offered on this call. One offer, one line of reason, accept "no" immediately. Outcome is logged (`RECOMMENDATION_OUTCOME`) so acceptance rates can tune the logic.

### C5. When to escalate to a human
Immediately on: an explicit request for a person; discount, scheme or credit negotiation; a complaint that needs action beyond logging (repeat issue, damaged goods, billing dispute); an angry or abusive caller; a legal or regulatory question; repeated misunderstanding (2+ failed clarifications); a model refusal. The escalation creates a callback task with reason and urgency. **The agent never obstructs a request for a human.**

### Mapping to the 19 test scenarios
| Scenario | Handling | Enforced by |
|---|---|---|
| CS01 interested | capture → read-back → confirm | read-back version check |
| CS02 busy | `schedule_callback`, no push | prompt + event |
| CS03 out of stock | refuse SKU, ≤2 in-stock alternatives | stock check in tool |
| CS04 qty change | `mode=set`, re-read | version counter |
| CS05 language switch | `switch_language`, context kept | tool + UI locale |
| CS06 complaint | apologise → `log_complaint` → gentle ask | prompt + event |
| CS07 box vs piece | conversion refused, ask pieces | `normalise_quantity` |
| CS08 discount | no authority, offer rep callback | **no discount tool exists** |
| CS09 not interested | close politely | prompt |
| CS10 human request | `escalate_to_human` | prompt + event |
| CS11 "a few more" | ask for a number | prompt |
| CS12 "small bottle" | ambiguity flag → ask size | `search_products` |
| CS13 stock constraint | state available qty, ask | stock check in tool |
| CS14 cross-sell | one offer, accept no | prompt + event |
| CS15 wrong retailer | no history released | identity gate in code |
| CS16 do not call | `set_do_not_call` | event → DNC list |
| CS17 summary correction | correct + full re-read | version counter |
| CS18 unclear speech | low ASR confidence → ask repeat | confidence tag |
| CS19 demand signal | `log_market_insight`, no order | event |

---

## D. Business impact assessment

The figures below are **planning assumptions to be validated in a pilot**, not results. The pilot design is in §E.

| Metric | Today (human telecalling, typical) | With Meera | Lever |
|---|---|---|---|
| Calls per "seat" per day | 60–80 dials, ~40 conversations | Unlimited parallel; bounded by retailer windows | Concurrency |
| Coverage | Top outlets get called; long tail rarely | Every due outlet, every cycle, in their window | Call plan §C1 |
| Retailer engagement | Same script, one language per caller | Own language, remembers last order, calls at their preferred time | Personalisation |
| Order conversion | Varies by caller and market | Consistent; callbacks and objections never "lost" | Callback/escalation logging |
| Average order value | Retailer repeats last order | Cycle-sized suggestion + 1 cross-sell. If 15–20% accept a ~₹500–800 starter pack, that adds ~₹100–150 per order (~2% on the ₹6,336 average) before quantity effects | §C2–C4 |
| Assortment penetration | Static | Each retailer buys 10 of 20 SKUs (≈4.2 of 5 brands) today, so there is room to grow assortment; acceptance is logged per SKU | Cross-sell outcome log |
| Order accuracy | Manual entry errors; wrong-quantity complaints (CS06) | Read-back + explicit confirmation + validated SKU/units → fewer disputes | State machine |
| Cost per order | Telecaller cost ÷ orders (≈ ₹50–80 at ~₹1,500/day loaded cost, 20–30 orders) | Telephony + speech + LLM per 3-min call ≈ ₹6–15, ÷ conversion → ≈ ₹15–40 per order with a small model | Model routing, caching |
| Market intelligence | Anecdotal | Competitor schemes, demand signals and complaints captured as structured data across every call | `log_market_insight` |

Running cost of the prototype stack, per 3-minute call (list prices, Dec 2026): Gemini Flash-Lite ≈ ₹2–3, Sarvam speech-to-text ≈ ₹1–2, the voice free in the prototype (in production the same Microsoft voices via licensed Azure AI Speech ≈ ₹2); phone minutes in production ≈ ₹2–3 more. A smaller model (e.g. Claude Haiku 5.5, ≈ ₹0.5–1 per call) brings the total towards the low end of the ₹6–15 range above.

Second-order benefits: field reps move from order-taking to relationship and merchandising work; distributors get orders earlier in the day and more evenly; out-of-stock signals (80 of the 1,000 retailer–SKU pairs are out of stock at the mapped distributor, and in 94 more the stock is below the retailer's last order) feed replenishment planning.

Risks and mitigations: retailers rejecting a bot (be honest that it's an AI assistant; human available on request; start with retailers who opt in); wrong orders (read-back + confirmation + reversible within a cut-off); regulation on automated calls (consent, DNC, calling hours, recording disclosure); voice quality in noisy shops (confidence-based re-ask, short sentences).

---

## E. Future roadmap: prototype → production

| Phase | Duration | What | Exit criteria |
|---|---|---|---|
| 0. Hardening | 4–6 wks | Telephony integration, streaming Indic STT/TTS, Redis session store, DMS stock/price/order APIs, PII redaction, audit log | 200 internal test calls, eval suite ≥ 95% pass |
| 1. Pilot | 8 wks | 1 distributor, ~1,500 opted-in outlets, Hindi + 1 regional language; A/B against human telecalling on matched outlets | Conversion ≥ human, order accuracy ≥ 99%, complaint and opt-out rates within limits |
| 2. Scale-out | 3–6 months | 5 states, 6+ languages, forecast-based recommendations, scheme engine, WhatsApp order confirmation and payment link | Cost/order and AOV targets met per state |
| 3. National | 6–12 months | 5 lakh outlets/day, multi-provider telephony, model routing, continuous evaluation, sales-team dashboard | Uptime 99.9%, p95 latency < 1.5 s |

Workstreams needed for production:
- **Workbook README vs actual data:** the README sheet says 20 test scenarios and 100 distributor-SKU inventory rows; the sheets contain 19 scenarios and 200 inventory rows (full 10 distributors × 20 SKUs). We use the actual sheets. The retailer master has shop names only, no owner names, so the agent asks for the shop and addresses the retailer as "ji".
- **Retailer margin:** not a field in the data. Where shown, it is derived as (MRP − distributor billing price) ÷ MRP, which is 20% for every SKU in this pack; the agent quotes MRP and billing price rather than a percentage.
- **Data:** live DMS stock, price lists and schemes per distributor; pack/case conversion master (the missing box→piece data in CS07); clean retailer identity (42 of 100 shop names are duplicated in the data, so we key on Retailer_ID + phone, never name alone).
- **Data quality found in the workbook:** 32 retailers list preferred brands they have never bought in the history (treat preferences as soft signals); purchase frequency (4–33 days) sometimes contradicts days-since-last-order (a third of retailer–SKU pairs are > 2× overdue), which suggests irregular SKUs need SKU-level cycles rather than one retailer-level number.
- **Governance:** consent capture, DNC sync, call recording disclosure, data retention, human QA sampling, escalation SLAs.
- **People:** sales reps receive escalations and insights as CRM tasks; incentives aligned so AI-captured orders count for the territory.
- **Continuous improvement:** every new failure becomes a new scenario in the automated suite; prompts and models change only if the suite still passes.

---

## Appendix: assumptions made
- "Today" = 20 Nov 2026, the snapshot date (Order_Date + Days_Since_Last_Order = 20 Nov for every row; inventory Last_Updated = 20 Nov).
- Units are sellable units; Saffola Gold litres map to 1-litre packs (10 L = 10 × 1 L) as the README says; 10 L of the 5-litre SKU = 2 packs. If the retailer just says "Saffola Gold 10 litre", the agent asks which pack.
- No box/case conversion exists, so the agent always asks for pieces.
- Order value = units × `Distributor_Billing_Price_INR`; MRP is used only to explain retailer margin.
- No discount authority for the agent.
- Stock placed in an order is reserved for the rest of the session so two calls can't sell the same last units.
