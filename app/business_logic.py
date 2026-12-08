"""Deterministic business rules: who to call, what to recommend, how much, units, SKU matching.

Design principle: the LLM owns the *conversation*; this module owns every *number and rule*.
The LLM can never invent a price, a stock figure, a discount or a unit conversion: it must
ask these functions (exposed as tools), and the order state machine re-validates everything.
"""
from __future__ import annotations

import math
import re
from datetime import datetime, time

from . import data_layer as dl

# ----------------------------------------------------------------------------------------
# 1. WHEN TO CALL: daily call plan
# ----------------------------------------------------------------------------------------

def _window(w: str) -> tuple[time, time]:
    a, b = w.split("-")
    return datetime.strptime(a, "%H:%M").time(), datetime.strptime(b, "%H:%M").time()


def retailer_due_metrics(rid: str) -> dict:
    """How 'due' a retailer is for a replenishment call."""
    r = dl.retailer(rid)
    h = dl.history_for(rid)
    days_since = int(h.Days_Since_Last_Order.min())          # most recent order across SKUs
    freq = int(r["Purchase_Frequency_Days"])
    overdue_skus = int((h.Days_Since_Last_Order >= freq).sum())
    return {
        "days_since_last_order": days_since,
        "purchase_frequency_days": freq,
        "due_ratio": round(days_since / freq, 2),
        "overdue_skus": overdue_skus,
        "skus_bought": int(len(h)),
    }


def call_priority(rid: str) -> dict:
    """Score = how due x how valuable x how much there is to sell, with hard exclusions.

    - Do-not-call -> never called (compliance beats revenue).
    - due_ratio >= 0.8 -> eligible (call slightly before the cycle ends so stock never runs out).
    - Value weight = log of typical order value (so big outlets rank higher without drowning small ones).
    - Opportunity weight = share of the retailer's SKUs that are overdue.
    """
    r = dl.retailer(rid)
    m = retailer_due_metrics(rid)
    out = {"Retailer_ID": rid, "Retailer_Name": r["Retailer_Name"], "City": r["City"],
           "Language": r["Preferred_Language"], "Segment": r["Retailer_Segment"],
           "Calling_Window": r["Preferred_Calling_Window"], "Typical_Order_Value_INR": int(r["Typical_Order_Value_INR"]),
           **m}
    if r["Do_Not_Call_Flag"].lower() == "yes":
        return {**out, "eligible": False, "reason": "Do-not-call flag", "priority_score": 0.0}
    if m["due_ratio"] < 0.8:
        return {**out, "eligible": False, "reason": f"Not due yet (next due in ~{max(0, round(0.8*m['purchase_frequency_days'] - m['days_since_last_order']))} days)", "priority_score": 0.0}
    opp = m["overdue_skus"] / max(1, m["skus_bought"])
    score = min(m["due_ratio"], 3.0) * math.log10(max(10, r["Typical_Order_Value_INR"])) * (0.5 + opp)
    return {**out, "eligible": True, "reason": "Due for replenishment", "priority_score": round(score, 2)}


def daily_call_plan() -> list[dict]:
    rows = [call_priority(rid) for rid in dl.load().retailers.index]
    rows.sort(key=lambda r: (not r["eligible"], -r["priority_score"]))
    return rows


def in_calling_window(rid: str, now: datetime | None = None) -> bool:
    now = now or datetime.now()
    a, b = _window(dl.retailer(rid)["Preferred_Calling_Window"])
    return a <= now.time() <= b


# ----------------------------------------------------------------------------------------
# 2 & 3. WHAT TO RECOMMEND and HOW MUCH
# ----------------------------------------------------------------------------------------

def suggested_quantity(avg_monthly: int, last_qty: int, freq_days: int, available: int, moq: int = 1) -> dict:
    """Suggested order = expected consumption over one buying cycle, anchored to the last order.

    cycle_need = avg monthly units x (purchase frequency / 30)
    suggestion = round(0.6 x cycle_need + 0.4 x last order)   # blend: trend + what retailer is used to
    then floored at MOQ and capped at distributor stock.
    """
    cycle_need = avg_monthly * freq_days / 30.0
    s = max(moq, round(0.6 * cycle_need + 0.4 * last_qty))
    capped = min(s, available)
    return {"suggested_units": int(capped), "uncapped_units": int(s), "stock_capped": capped < s}


CROSS_SELL_MAP = {
    "Saffola Gold replenishment": ["P006", "P007"],
    "Parachute 200 ml to 500 ml trade-up": ["P001"],
    "Livon / Set Wet personal care cross-sell": ["P012", "P013", "P014", "P015"],
    "Saffola Oats cross-sell": ["P009", "P010", "P011"],
}


def recommendations(rid: str, max_items: int = 5) -> dict:
    """Returns (a) replenishment list ranked by urgency and (b) at most ONE cross-sell/upsell idea."""
    r = dl.retailer(rid)
    h = dl.history_for(rid)
    freq = int(r["Purchase_Frequency_Days"])
    did = r["Distributor_ID"]

    rep = []
    for _, row in h.iterrows():
        st = dl.stock(did, row.SKU_ID)
        p = dl.product(row.SKU_ID)
        urgency = row.Days_Since_Last_Order / freq
        q = suggested_quantity(int(row.Average_Monthly_Quantity_Units), int(row.Last_Order_Quantity_Units), freq,
                               int(st["Available_Stock_Units"]), int(p["MOQ_Units"]))
        rep.append({
            "SKU_ID": row.SKU_ID, "Product": dl.label(row.SKU_ID), "Brand": p["Brand"],
            "Last_Order_Units": int(row.Last_Order_Quantity_Units), "Previous_Order_Units": int(row.Previous_Order_Quantity_Units),
            "Avg_Monthly_Units": int(row.Average_Monthly_Quantity_Units), "Days_Since_Last_Order": int(row.Days_Since_Last_Order),
            "Urgency": round(urgency, 2), "Price_INR": int(p["Distributor_Billing_Price_INR"]),
            "Stock_Available": int(st["Available_Stock_Units"]), "Stock_Status": st["Stock_Status"], **q,
        })
    # Urgency first, then value; out-of-stock items go to the bottom (mention only if retailer asks)
    rep.sort(key=lambda x: (x["Stock_Available"] == 0, -x["Urgency"], -x["Avg_Monthly_Units"] * x["Price_INR"]))

    bought = set(h.SKU_ID)
    cross = None
    opp = r["Cross_Sell_Opportunity"]
    for sku in CROSS_SELL_MAP.get(opp, []):
        st = dl.stock(did, sku)
        if st["Available_Stock_Units"] <= 0:
            continue
        p = dl.product(sku)
        is_new = sku not in bought
        # Anything the retailer already buys is covered by the replenishment list, so cross-sell only new SKUs
        if not is_new:
            continue
        if opp.startswith("Parachute 200") and "P002" not in bought:
            continue
        cross = {"SKU_ID": sku, "Product": dl.label(sku), "Type": "upsell" if opp.startswith("Parachute 200") else "cross-sell",
                 "Reason": opp, "Price_INR": int(p["Distributor_Billing_Price_INR"]), "MRP_INR": int(p["MRP_INR"]),
                 "Retailer_Margin_Pct": round(100 * (p["MRP_INR"] - p["Distributor_Billing_Price_INR"]) / p["MRP_INR"], 1), "Margin_Basis": "(MRP - distributor billing price) / MRP, from Product_Master",
                 "Suggested_Starter_Units": min(int(st["Available_Stock_Units"]), 6 if p["Distributor_Billing_Price_INR"] < 200 else 2),
                 "Stock_Available": int(st["Available_Stock_Units"])}
        break
    if cross is None:
        cross = peer_based_cross_sell(rid)

    return {"replenishment": rep[:max_items], "cross_sell": cross,
            "typical_order_value_INR": int(r["Typical_Order_Value_INR"])}


def peer_based_cross_sell(rid: str) -> dict | None:
    """Fallback: the SKU most bought by peer outlets (same segment) that this retailer does not buy yet."""
    d = dl.load()
    r = dl.retailer(rid)
    peers = d.retailers[(d.retailers.Retailer_Segment == r["Retailer_Segment"]) & (d.retailers.Retailer_ID != rid)].Retailer_ID
    ph = d.history[d.history.Retailer_ID.isin(peers)]
    bought = set(dl.history_for(rid).SKU_ID)
    pop = ph[~ph.SKU_ID.isin(bought)].groupby("SKU_ID").Retailer_ID.nunique().sort_values(ascending=False)
    for sku, n in pop.items():
        st = dl.stock(r["Distributor_ID"], sku)
        if st["Available_Stock_Units"] > 0:
            p = dl.product(sku)
            return {"SKU_ID": sku, "Product": dl.label(sku), "Type": "cross-sell",
                    "Reason": f"Bought by {n} similar {r['Retailer_Segment']} outlets",
                    "Price_INR": int(p["Distributor_Billing_Price_INR"]), "MRP_INR": int(p["MRP_INR"]),
                    "Retailer_Margin_Pct": round(100 * (p["MRP_INR"] - p["Distributor_Billing_Price_INR"]) / p["MRP_INR"], 1), "Margin_Basis": "(MRP - distributor billing price) / MRP, from Product_Master",
                    "Suggested_Starter_Units": min(int(st["Available_Stock_Units"]), 4),
                    "Stock_Available": int(st["Available_Stock_Units"])}
    return None


def in_stock_alternatives(did: str, sku: str, limit: int = 3) -> list[dict]:
    """Same brand/category, other pack sizes or variants, that are in stock."""
    p = dl.product(sku)
    out = []
    for q in dl.all_products():
        if q["SKU_ID"] == sku:
            continue
        if q["Category"] == p["Category"] and (q["Brand"] == p["Brand"] or q["Product_Name"] == p["Product_Name"]):
            st = dl.stock(did, q["SKU_ID"])
            if st["Available_Stock_Units"] > 0:
                out.append({"SKU_ID": q["SKU_ID"], "Product": dl.label(q["SKU_ID"]),
                            "Price_INR": int(q["Distributor_Billing_Price_INR"]), "Stock_Available": int(st["Available_Stock_Units"])})
    out.sort(key=lambda x: (dl.product(x["SKU_ID"])["Product_Name"] != p["Product_Name"], -x["Stock_Available"]))
    return out[:limit]


# ----------------------------------------------------------------------------------------
# Product search (SKU disambiguation)
# ----------------------------------------------------------------------------------------

SYNONYMS = {
    "oil": "oil", "tel": "oil", "nariyal": "coconut", "coconut": "coconut", "gel": "gel", "deo": "deodorant",
    "honey": "honey", "shahad": "honey", "oats": "oats", "masala": "masala", "peanut": "peanut",
    "serum": "serum", "cream": "cream", "jasmine": "jasmine", "aloe": "aloe", "gold": "gold", "active": "active",
}
SIZE_WORDS = {"small": "small", "chhota": "small", "chota": "small", "big": "large", "bada": "large", "large": "large"}


def _pack_ml(pack: str) -> float:
    m = re.match(r"([\d.]+)\s*(ml|g|litre|kg)", pack.lower())
    if not m:
        return 0
    v, u = float(m.group(1)), m.group(2)
    return v * 1000 if u in ("litre", "kg") else v


def search_products(query: str) -> dict:
    """Keyword search over the catalogue. Flags ambiguity so the agent asks a clarifying question."""
    q = query.lower()
    tokens = re.findall(r"[a-z]+|\d+", q)
    size_hint = next((SIZE_WORDS[t] for t in tokens if t in SIZE_WORDS), None)
    num = re.search(r"(\d+(?:\.\d+)?)\s*(ml|g|gm|gram|l|litre|liter|ltr|kg)\b", q)
    scored = []
    for p in dl.all_products():
        hay = f"{p['Brand']} {p['Product_Name']} {p['Pack_Size']} {p['Category']}".lower()
        s = 0
        for t in tokens:
            t2 = SYNONYMS.get(t, t)
            if t2 and len(t2) > 2 and t2 in hay:
                s += 3 if t2 in p["Brand"].lower() else 1
        if num:
            val = float(num.group(1)); unit = num.group(2)
            ml = val * 1000 if unit in ("l", "litre", "liter", "ltr", "kg") else val
            if abs(_pack_ml(p["Pack_Size"]) - ml) < 1e-6:
                s += 3
            elif s:
                s -= 2
        is_liquid = p["Pack_Size"].lower().endswith(("ml", "litre"))
        if s > 0 and any(t in ("bottle", "botal", "oil", "tel") for t in tokens) and not is_liquid:
            s = 0  # 'bottle'/'oil' never means a cream, gel or food pack
        if s > 0:
            scored.append((s, p))
    if not scored:
        return {"matches": [], "ambiguous": False, "note": "No matching product in the Marico catalogue."}
    best = max(s for s, _ in scored)
    top = [p for s, p in scored if s == best]
    if size_hint and len(top) > 1 and not num:
        sizes = sorted({_pack_ml(p["Pack_Size"]) for p in top})
        pick = sizes[0] if size_hint == "small" else sizes[-1]
        # 'small' is still ambiguous if several variants share the smallest size: keep them all
        top_sized = [p for p in top if _pack_ml(p["Pack_Size"]) == pick]
        ambiguous = True  # 'small'/'big' is never treated as a confirmed pack size
        top = top_sized + [p for p in top if p not in top_sized]
    else:
        ambiguous = len(top) > 1
    # Trade usage: plain "Parachute" means Parachute Coconut Oil; Advansed variants only when the retailer names them.
    variant_words = {"advansed", "advanced", "jasmine", "aloe", "vera", "cream", "hair", "gel"}
    if ambiguous and "parachute" in tokens and not variant_words & set(tokens):
        base = [p for p in top if p["Product_Name"] == "Parachute Coconut Oil"]
        if len(base) == 1:
            top, ambiguous = base + [p for p in top if p not in base], False
    return {"matches": [{"SKU_ID": p["SKU_ID"], "Product": f"{p['Product_Name']} {p['Pack_Size']}",
                         "Price_INR": int(p["Distributor_Billing_Price_INR"]), "MRP_INR": int(p["MRP_INR"]),
                         "Selling_Unit": p["Selling_Unit"]} for p in top[:6]],
            "ambiguous": ambiguous,
            "note": "Several products/pack sizes match: confirm the exact pack size with the retailer before adding." if ambiguous else "Single match."}


# ----------------------------------------------------------------------------------------
# Unit and quantity understanding
# ----------------------------------------------------------------------------------------

UNIT_ALIASES = {
    "piece": "piece", "pieces": "piece", "pc": "piece", "pcs": "piece", "nag": "piece", "unit": "piece", "units": "piece",
    "bottle": "piece", "bottles": "piece", "packet": "piece", "packets": "piece", "pack": "piece", "packs": "piece",
    "sachet": "piece", "sachets": "piece", "jar": "piece", "jars": "piece", "tin": "piece", "tins": "piece",
    "dozen": "dozen", "darjan": "dozen", "dozens": "dozen",
    "litre": "litre", "litres": "litre", "liter": "litre", "liters": "litre", "ltr": "litre", "l": "litre",
    "kg": "kg", "kilo": "kg",
    "box": "box", "boxes": "box", "case": "box", "cases": "box", "carton": "box", "cartons": "box",
    "peti": "box", "patti": "box", "dabba": "box", "crate": "box",
}


def normalise_quantity(sku: str, quantity: float, unit: str) -> dict:
    """Convert a spoken quantity into sellable units. Never guesses an unknown conversion."""
    p = dl.product(sku)
    u = UNIT_ALIASES.get(unit.strip().lower(), None)
    if u is None:
        return {"ok": False, "error": f"Unknown unit '{unit}'. Ask the retailer to say the quantity in pieces."}
    if quantity <= 0:
        return {"ok": False, "error": "Quantity must be positive."}
    if u == "piece":
        units = quantity
    elif u == "dozen":
        units = quantity * 12
    elif u == "box":
        return {"ok": False, "needs_clarification": True,
                "error": "No box/case-to-piece conversion is defined for this SKU in the master data. Do NOT guess. "
                         "Ask the retailer how many pieces they want (or how many pieces are in their box)."}
    else:  # litre / kg -> convert using pack size only when it divides exactly
        pack = _pack_ml(p["Pack_Size"])
        if pack == 0:
            return {"ok": False, "error": "Pack size unknown, ask in pieces."}
        total = quantity * 1000
        units = total / pack
        if abs(units - round(units)) > 1e-9:
            return {"ok": False, "needs_clarification": True,
                    "error": f"{quantity} {u} is not a whole number of {p['Pack_Size']} packs. Ask the retailer to confirm the number of packs."}
    if abs(units - round(units)) > 1e-9:
        return {"ok": False, "needs_clarification": True, "error": "Fractional pieces are not possible; confirm a whole number."}
    units = int(round(units))
    return {"ok": True, "units": units, "explanation": f"{quantity:g} {unit} = {units} x {p['Pack_Size']} ({p['Selling_Unit']})"}


def in_calling_window(retailer_id: str, now=None) -> tuple[bool, str]:
    """Is it currently inside the retailer's preferred calling window (shop's local time, IST)?"""
    from datetime import datetime, time as dtime
    win = dl.retailer(retailer_id)["Preferred_Calling_Window"]
    start, end = [dtime.fromisoformat(x.strip()) for x in win.split("-")]
    t = (now or datetime.now()).time()
    return start <= t < end, win
