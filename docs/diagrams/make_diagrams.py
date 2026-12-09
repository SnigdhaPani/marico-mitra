"""Generates the architecture / flow diagrams used in the deck, the Solution Document and the README.

python docs/diagrams/make_diagrams.py   -> writes *.svg next to this file (PNG export: see render step in the build notes)
"""
from pathlib import Path
from html import escape

OUT = Path(__file__).parent
GREEN, GREEN_T, SAFFRON, SAFFRON_T = "#1F4E3D", "#E6EFEA", "#E8912D", "#FDF0E1"
INK, MUTED, LINE, WHITE, GREY_T, RED = "#1E2A25", "#5C6B64", "#9AA8A1", "#FFFFFF", "#F3F5F4", "#B5412B"
FONT = "Arial, Helvetica, sans-serif"


class SVG:
    def __init__(self, w, h):
        self.w, self.h, self.parts = w, h, []

    def box(self, x, y, w, h, title, lines=(), fill=WHITE, stroke=GREEN, title_color=None, size=17, line_size=14,
            radius=14, dash=False, align="middle"):
        d = ' stroke-dasharray="7 5"' if dash else ""
        self.parts.append(f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="{radius}" fill="{fill}" stroke="{stroke}" stroke-width="2"{d}/>')
        tx = x + w / 2 if align == "middle" else x + 16
        n = len(lines)
        block = size + 6 + n * (line_size + 6)
        ty = y + (h - block) / 2 + size
        self.text(tx, ty, title, size, title_color or INK, bold=True, anchor=align)
        for i, ln in enumerate(lines):
            self.text(tx, ty + 8 + (i + 1) * (line_size + 6), ln, line_size, MUTED, anchor=align)

    def text(self, x, y, s, size=14, color=INK, bold=False, anchor="middle", italic=False):
        w = ' font-weight="700"' if bold else ""
        it = ' font-style="italic"' if italic else ""
        a = {"middle": "middle", "start": "start", "end": "end"}[anchor]
        self.parts.append(f'<text x="{x}" y="{y}" font-family="{FONT}" font-size="{size}" fill="{color}" text-anchor="{a}"{w}{it}>{escape(s)}</text>')

    def arrow(self, x1, y1, x2, y2, label=None, color=GREEN, both=False, dash=False, lx=None, ly=None, lanchor="middle"):
        d = ' stroke-dasharray="6 5"' if dash else ""
        ms = ' marker-start="url(#ahs)"' if both else ""
        self.parts.append(f'<line x1="{x1}" y1="{y1}" x2="{x2}" y2="{y2}" stroke="{color}" stroke-width="2.2" marker-end="url(#ah)"{ms}{d}/>')
        if label:
            self.text(lx if lx is not None else (x1 + x2) / 2, ly if ly is not None else (y1 + y2) / 2 - 8, label, 13, MUTED, anchor=lanchor)

    def path(self, d, color=GREEN, dash=False):
        da = ' stroke-dasharray="6 5"' if dash else ""
        self.parts.append(f'<path d="{d}" fill="none" stroke="{color}" stroke-width="2.2" marker-end="url(#ah)"{da}/>')

    def region(self, x, y, w, h, label, fill=GREY_T):
        self.parts.append(f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="18" fill="{fill}" stroke="none"/>')
        self.text(x + 18, y + 28, label.upper(), 13, MUTED, bold=True, anchor="start")

    def pill(self, x, y, w, h, s, fill=SAFFRON, color=WHITE, size=13):
        self.parts.append(f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="{h/2}" fill="{fill}"/>')
        self.text(x + w / 2, y + h / 2 + size * 0.36, s, size, color, bold=True)

    def save(self, name):
        defs = (f'<defs><marker id="ah" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="8" markerHeight="8" orient="auto-start-reverse">'
                f'<path d="M0,0 L10,5 L0,10 z" fill="{GREEN}"/></marker>'
                f'<marker id="ahs" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="8" markerHeight="8" orient="auto-start-reverse">'
                f'<path d="M0,0 L10,5 L0,10 z" fill="{GREEN}"/></marker></defs>')
        svg = (f'<svg xmlns="http://www.w3.org/2000/svg" width="{self.w}" height="{self.h}" viewBox="0 0 {self.w} {self.h}">'
               f'<rect width="100%" height="100%" fill="{WHITE}"/>{defs}{"".join(self.parts)}</svg>')
        (OUT / f"{name}.svg").write_text(svg, encoding="utf-8")
        # header-less copy for slides (the slide title replaces the diagram's own title)
        body = svg.replace(f'viewBox="0 0 {self.w} {self.h}"', f'viewBox="0 100 {self.w} {self.h - 100}"', 1)
        body = body.replace(f'height="{self.h}"', f'height="{self.h - 100}"', 1)
        (OUT / f"{name}_body.svg").write_text(body, encoding="utf-8")


def prototype_architecture():
    s = SVG(1600, 860)
    s.text(40, 52, "Marico Mitra: architecture as built (live prototype)", 28, INK, bold=True, anchor="start")
    s.text(40, 82, "The AI owns the conversation. Deterministic code owns every number, rule and order.", 17, MUTED, anchor="start")

    # retailer
    s.box(40, 330, 190, 170, "Retailer", ["Kirana / GT outlet", "speaks or types", "in own language"], fill=SAFFRON_T, stroke=SAFFRON)

    # voice layer
    s.region(280, 120, 300, 640, "Voice layer")
    s.box(300, 170, 260, 150, "Speech-to-text", ["Sarvam Saaras v4", "auto language detect,", "Marico brand key terms"])
    s.box(300, 350, 260, 150, "Text-to-speech", ["Microsoft neural voices,", "native in 8 Indian languages,", "brand names said right"])
    s.box(300, 530, 260, 200, "Fallbacks", ["Sarvam Bulbul voice (Odia,", "or if a voice fails)", "Browser speech + voice", "Typing · Replays"], dash=True, stroke=LINE)

    # call service
    s.region(630, 120, 300, 640, "Call service")
    s.box(650, 170, 260, 200, "FastAPI app", ["Vercel, Mumbai region", "serverless, any instance", "serves any turn", "daily call cap, health check"])
    s.box(650, 400, 260, 160, "Call state", ["saved to Postgres every turn", "→ a call survives restarts", "and instance switches"])
    s.box(650, 590, 260, 140, "Web page", ["Call plan · live call", "cart · events · order JSON", "Test lab · Replays"])

    # brain + rules
    s.region(980, 120, 300, 640, "Brain + rules")
    s.box(1000, 170, 260, 200, "LLM (Gemini)", ["Flash-Lite first, auto", "fallback across models,", "slow requests raced", "Claude supported"], fill=GREEN_T)
    s.pill(1150, 385, 100, 30, "16 tools")
    s.box(1000, 430, 260, 300, "Business rules engine", ["Python, deterministic", "• who to call & when", "• what & how much", "• stock + MOQ checks", "• unit conversion", "• read-back guard", "• one order per call"], fill=GREEN_T)

    # data + outputs
    s.region(1330, 120, 240, 640, "Data + outputs")
    s.box(1345, 170, 210, 150, "Marico workbook", ["retailers, products,", "history, inventory,", "19 scenarios"])
    s.box(1345, 350, 210, 160, "Postgres (Neon)", ["orders · call state", "events · replays"])
    s.box(1345, 540, 210, 190, "Outputs", ["Order JSON", "QUEUED_FOR_DMS", "Callbacks, complaints,", "escalations, DNC,", "market insights"], fill=SAFFRON_T, stroke=SAFFRON)

    # arrows
    s.arrow(230, 380, 300, 250, None)
    s.text(238, 290, "voice", 13, MUTED, anchor="start")
    s.arrow(300, 425, 230, 440, None)
    s.text(262, 470, "voice", 13, MUTED)
    s.arrow(560, 245, 650, 245, "text")
    s.arrow(650, 330, 560, 425, None)
    s.text(612, 400, "reply", 13, MUTED)
    s.arrow(910, 270, 1000, 270, None, both=True)
    s.text(955, 258, "turns", 13, MUTED)
    s.arrow(1100, 370, 1100, 430, None, both=True)
    s.arrow(1260, 470, 1345, 290, None)
    s.arrow(1260, 520, 1345, 430, None, both=True)
    s.arrow(1260, 650, 1345, 650, None)
    s.arrow(780, 400, 780, 370, None, both=True)

    s.text(40, 820, "Guard rails live in code, not only in the prompt: identity check before history · no stock = no sale · "
                    "read-back of the latest cart before any order · no discount tool exists.", 15, INK, anchor="start")
    s.save("architecture_prototype")


def production_architecture():
    s = SVG(1600, 900)
    s.text(40, 52, "Production architecture: 5 lakh outlets a day", 28, INK, bold=True, anchor="start")
    s.text(40, 82, "Peak ≈ 5,000 parallel calls (17:00–19:00 window). Same brain and rules; telephony, streaming and scale around them.",
           17, MUTED, anchor="start")

    s.region(40, 120, 330, 650, "Plan + dial")
    s.box(60, 170, 290, 150, "Nightly call planner", ["due ratio × value × urgency", "per distributor, per window", "DNC + consent filter"])
    s.box(60, 350, 290, 150, "Dialer / scheduler", ["spreads calls in each", "retailer's window, retries,", "regulatory calling hours"])
    s.box(60, 530, 290, 200, "Telephony", ["SIP trunks: Exotel / Plivo /", "Twilio (multi-provider,", "regional number pools)", "recording disclosure"])

    s.region(410, 120, 360, 650, "Real-time voice")
    s.box(430, 170, 320, 170, "Streaming STT", ["Sarvam / Google / Azure,", "8 kHz phone audio,", "confidence → re-ask"])
    s.box(430, 370, 320, 170, "Streaming TTS", ["sentence-by-sentence,", "barge-in (retailer can", "interrupt), filler lines"])
    s.box(430, 570, 320, 160, "Target latency", ["< 1.2 s end of speech", "→ first agent audio"], fill=SAFFRON_T, stroke=SAFFRON)

    s.region(810, 120, 360, 650, "Call workers (autoscaled)")
    s.box(830, 170, 320, 150, "Stateless workers", ["Kubernetes / serverless,", "scale on live calls"])
    s.box(830, 350, 320, 150, "Model router", ["small model by default,", "escalate hard turns,", "prompt caching, eval-gated"], fill=GREEN_T)
    s.box(830, 530, 320, 200, "Business rules + tools", ["same deterministic engine", "as the prototype", "atomic stock reservation", "audit log, PII redaction"], fill=GREEN_T)

    s.region(1210, 120, 350, 650, "Data + systems")
    s.box(1230, 170, 310, 120, "Redis", ["live call state, locks"])
    s.box(1230, 310, 310, 130, "DMS / OMS APIs", ["live stock, price, schemes,", "order post + status"])
    s.box(1230, 460, 310, 120, "CRM / SFA", ["callbacks, complaints,", "escalations as rep tasks"])
    s.box(1230, 600, 310, 130, "Data lake + QA", ["transcripts, outcomes,", "dashboards, 1–2% human QA"])

    s.arrow(205, 320, 205, 350)
    s.arrow(205, 500, 205, 530)
    s.arrow(350, 630, 430, 300, None, both=True)
    s.arrow(750, 255, 830, 245, None)
    s.arrow(830, 300, 750, 450, None)
    s.arrow(990, 320, 990, 350, None, both=True)
    s.arrow(990, 500, 990, 530, None, both=True)
    s.arrow(1150, 230, 1230, 230, None, both=True)
    s.arrow(1150, 620, 1230, 380, None, both=True)
    s.arrow(1150, 660, 1230, 520, None)
    s.arrow(1150, 700, 1230, 665, None)

    s.text(40, 820, "Rollout: 1 distributor (~1,500 outlets) → 5 states (~50,000) → national (5 lakh). Each gate: conversion ≥ human, order accuracy ≥ 99%,",
           15, INK, anchor="start")
    s.text(40, 846, "complaint and opt-out rates within limits. Every new failure becomes a test scenario; prompts and models ship only if the suite passes.",
           15, INK, anchor="start")
    s.save("architecture_production")


def call_flow():
    s = SVG(1600, 640)
    s.text(40, 52, "One call, step by step", 28, INK, bold=True, anchor="start")
    s.text(40, 82, "Happy path across the top; every exception is a typed event that leaves the call cleanly.", 17, MUTED, anchor="start")
    steps = [("1. Identity", ["“Kya meri baat", "<shop> se ho", "rahi hai?”"]),
             ("2. Intro", ["Meera, Marico;", "“ek-do minute?”"]),
             ("3. Discovery", ["last order recalled,", "ask how much"]),
             ("4. Products", ["search: nariyal tel,", "chhoti bottle → ask"]),
             ("5. Stock + qty", ["stock, MOQ, units", "checked by code"]),
             ("6. One idea", ["one replenishment or", "cross-sell, “no” is fine"]),
             ("7. Read-back", ["full order + total,", "explicit “haan”"]),
             ("8. Order", ["JSON saved once,", "QUEUED_FOR_DMS"])]
    w, gap, x0, y = 170, 22, 40, 130
    for i, (t, ls) in enumerate(steps):
        x = x0 + i * (w + gap)
        s.box(x, y, w, 150, t, ls, fill=GREEN_T if i in (4, 6, 7) else WHITE, size=16, line_size=13)
        if i < len(steps) - 1:
            s.arrow(x + w, y + 75, x + w + gap, y + 75)
    ex = [("Someone else answers", "no history shared; ask for owner / callback"),
          ("Busy / “5 baje ke baad”", "schedule_callback at their time"),
          ("Switches to English", "switch_language, cart kept"),
          ("Out of stock", "say so; ≤ 2 in-stock alternatives"),
          ("“2 box”", "no box size in data → ask total pieces"),
          ("“10 nahi 15”", "update line → fresh read-back"),
          ("Complaint", "log_complaint → CMP number read out"),
          ("Discount / scheme", "no authority, no tool → offer sales rep"),
          ("Wants a human / angry", "escalate_to_human, never obstruct"),
          ("“Don't call again”", "set_do_not_call, polite close")]
    s.text(40, 335, "EXCEPTIONS HANDLED", 13, MUTED, bold=True, anchor="start")
    cw, ch = 290, 120
    for i, (a, b) in enumerate(ex):
        col, row = i % 5, i // 5
        x, yy = 40 + col * (cw + 16), 355 + row * (ch + 18)
        s.parts.append(f'<rect x="{x}" y="{yy}" width="{cw}" height="{ch}" rx="14" fill="{SAFFRON_T}" stroke="none"/>')
        s.text(x + 18, yy + 44, a, 17, INK, bold=True, anchor="start")
        s.text(x + 18, yy + 76, b, 14, MUTED, anchor="start")
    s.save("call_flow")


if __name__ == "__main__":
    prototype_architecture()
    production_architecture()
    call_flow()
    print("ok")
