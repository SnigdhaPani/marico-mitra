"""Call session + order state machine with hard guardrails.

Guardrails enforced in code (not just in the prompt):
  1. No retailer data is released until identity is confirmed (protects against 'wrong person picked up').
  2. Every line is validated against SKU master, MOQ and *live* distributor stock (net of orders already
     placed in this run, i.e. stock reservations).
  3. Units are normalised deterministically; box/case quantities are rejected until clarified.
  4. An order can only be placed if the CURRENT version of the cart was read back to the retailer
     (any change after the read-back invalidates it) and the retailer explicitly confirmed.
  5. Prices come only from Distributor_Billing_Price_INR; there is no discount tool, so no discount
     can ever be applied by the agent.
"""
from __future__ import annotations

import json
import threading
import uuid
from datetime import datetime
from pathlib import Path

from . import business_logic as bl
from . import data_layer as dl
from . import store

OUTPUT_DIR = Path(__file__).resolve().parent.parent / "output"

_lock = threading.Lock()
_reserved: dict[tuple[str, str], int] = {}   # (distributor, sku) -> units already committed today
_reserved_loaded = False


def _load_reservations() -> None:
    """After a restart, rebuild today's stock reservations from the confirmed orders in the database, so stock that was
    already sold today can't be sold again. (The stock sheet is a daily snapshot, so earlier days' orders don't count.)"""
    global _reserved_loaded
    if _reserved_loaded:
        return
    _reserved_loaded = True
    today = datetime.now().date().isoformat()
    try:
        orders = store.get().list("order")
    except Exception:
        orders = []
    for o in orders:
        if str(o.get("created_at", ""))[:10] != today:
            continue
        for l in o.get("lines", []):
            k = (o["distributor_id"], l["sku_id"])
            _reserved[k] = _reserved.get(k, 0) + int(l["quantity_units"])


def available(did: str, sku: str) -> int:
    _load_reservations()
    return int(dl.stock(did, sku)["Available_Stock_Units"]) - _reserved.get((did, sku), 0)


def reload_reservations() -> None:
    """Re-read today's confirmed orders from the database (another server may have sold stock since)."""
    global _reserved_loaded
    with _lock:
        _reserved.clear()
        _reserved_loaded = False
    _load_reservations()


def reset_reservations() -> None:
    global _reserved_loaded
    _reserved.clear()
    _reserved_loaded = True


class CallSession:
    def __init__(self, retailer_id: str, persist: bool = True):
        r = dl.retailer(retailer_id)
        self.call_id = f"CALL-{datetime.now():%Y%m%d-%H%M%S}-{uuid.uuid4().hex[:4].upper()}"
        self.retailer = r
        self.retailer_id = retailer_id
        self.distributor_id = r["Distributor_ID"]
        self.language = r["Preferred_Language"]
        self.identity_verified = False
        self.lines: dict[str, dict] = {}          # sku -> {"units", "source"}
        self.version = 0
        self.read_back_version: int | None = None
        self.status = "IN_PROGRESS"
        self.order_record: dict | None = None
        self.events: list[dict] = []
        self.cross_sell_offered = False
        self.persist = persist
        self.ended = False

    # ---------------- identity ----------------
    def confirm_identity(self, confirmed: bool, note: str = "") -> dict:
        if not confirmed:
            self.log("WRONG_PERSON", {"note": note})
            return {"ok": True, "identity_verified": False,
                    "instruction": "Do NOT disclose any order history, prices negotiated or business details. "
                                   "Politely ask whether the owner is available or apologise and end the call."}
        self.identity_verified = True
        return {"ok": True, "identity_verified": True, "retailer_context": self.context()}

    def context(self) -> dict:
        r = self.retailer
        recs = bl.recommendations(self.retailer_id)
        return {"retailer": {k: r[k] for k in ["Retailer_ID", "Retailer_Name", "City", "Outlet_Type", "Retailer_Segment",
                                                 "Preferred_Language", "Preferred_Brands", "Purchase_Frequency_Days",
                                                 "Typical_Order_Value_INR"]},
                "due_metrics": bl.retailer_due_metrics(self.retailer_id),
                "recommendations": recs}

    def _require_identity(self):
        if not self.identity_verified:
            raise PermissionError("Identity not verified yet. Confirm you are speaking to the right retailer first.")

    # ---------------- cart ----------------
    def add_or_update_item(self, sku: str, quantity: float, unit: str = "piece", mode: str = "set",
                           source: str = "retailer_request") -> dict:
        self._require_identity()
        if self.status != "IN_PROGRESS":
            return {"ok": False, "error": f"Order already {self.status}; cannot modify."}
        try:
            p = dl.product(sku)
        except KeyError:
            return {"ok": False, "error": f"SKU {sku} does not exist. Use search_products to find the right SKU."}
        n = bl.normalise_quantity(sku, quantity, unit)
        if not n["ok"]:
            return n
        units = n["units"] + (self.lines.get(sku, {}).get("units", 0) if mode == "add" else 0)
        if units < int(p["MOQ_Units"]):
            return {"ok": False, "error": f"Minimum order is {p['MOQ_Units']} unit(s)."}
        avail = available(self.distributor_id, sku)
        if avail <= 0:
            return {"ok": False, "out_of_stock": True, "error": f"{dl.label(sku)} is OUT OF STOCK at the distributor.",
                    "in_stock_alternatives": bl.in_stock_alternatives(self.distributor_id, sku)}
        if units > avail:
            return {"ok": False, "stock_limited": True, "available_units": avail,
                    "error": f"Only {avail} units of {dl.label(sku)} available. Tell the retailer and ask whether to take {avail} "
                             f"now (balance can follow on next call) or a different quantity. Do not add more than {avail}."}
        prev = self.lines.get(sku, {}).get("units")
        self.lines[sku] = {"units": units, "source": source if sku not in self.lines else self.lines[sku]["source"]}
        self.version += 1
        return {"ok": True, "SKU_ID": sku, "product": dl.label(sku), "units": units, "previous_units": prev,
                "conversion": n["explanation"], "line_value_INR": units * int(p["Distributor_Billing_Price_INR"]),
                "cart_total_INR": self.total(), "note": "Cart changed: you must read back the full order again before placing it."}

    def remove_item(self, sku: str) -> dict:
        self._require_identity()
        if sku not in self.lines:
            return {"ok": False, "error": f"{sku} not in the order."}
        del self.lines[sku]
        self.version += 1
        return {"ok": True, "removed": dl.label(sku), "cart_total_INR": self.total()}

    def total(self) -> int:
        return sum(v["units"] * int(dl.product(s)["Distributor_Billing_Price_INR"]) for s, v in self.lines.items())

    def summary(self) -> dict:
        self._require_identity()
        rows = []
        for s, v in self.lines.items():
            p = dl.product(s)
            rows.append({"SKU_ID": s, "product": dl.label(s), "units": v["units"], "unit_price_INR": int(p["Distributor_Billing_Price_INR"]),
                         "line_value_INR": v["units"] * int(p["Distributor_Billing_Price_INR"])})
        self.read_back_version = self.version
        return {"lines": rows, "total_INR": self.total(), "items": len(rows),
                "instruction": "Read this complete order back to the retailer (every product, pack size, quantity and the total) "
                               "and ask for explicit confirmation. Only call place_order after a clear 'yes'."}

    def place_order(self, retailer_confirmation_quote: str) -> dict:
        self._require_identity()
        if self.status == "ORDER_PLACED" and self.order_record:     # repeated / retried request: never a second order
            return {"ok": True, "already_placed": True, "order_id": self.order_record["order_id"],
                    "order_value_INR": self.order_record["order_value_inr"],
                    "note": "This order was already placed in this call; no duplicate was created."}
        if self.status != "IN_PROGRESS":
            return {"ok": False, "error": f"Call is {self.status}; an order can't be placed now."}
        if not self.lines:
            return {"ok": False, "error": "Order is empty."}
        if self.read_back_version != self.version:
            return {"ok": False, "error": "The order changed after the last read-back (or was never read back). "
                                          "Call get_order_summary, read it back fully, and get a fresh confirmation."}
        if not retailer_confirmation_quote.strip():
            return {"ok": False, "error": "Provide the retailer's exact confirming words."}
        _load_reservations()
        with _lock:                                       # one commit at a time: stock check, reservation and order record
            if self.status == "ORDER_PLACED":             # a parallel duplicate request got here first
                return {"ok": True, "already_placed": True, "order_id": self.order_record["order_id"],
                        "order_value_INR": self.order_record["order_value_inr"]}
            for s, v in self.lines.items():               # re-validate stock at commit time
                if v["units"] > available(self.distributor_id, s):
                    return {"ok": False, "error": f"Stock for {dl.label(s)} changed; only {available(self.distributor_id, s)} left. Revise the order."}
            record = self._order_record(retailer_confirmation_quote)
            if self.persist:
                # One order per call, enforced by the database key (kind='order', id=call_id).
                try:
                    saved = store.get().insert_once("order", self.call_id, record)
                except Exception as e:
                    return {"ok": False, "error": f"The order could not be saved ({type(e).__name__}). Nothing was placed. "
                                                  "Tell the retailer there is a technical issue and try place_order once more."}
                record = saved or record
            for s, v in self.lines.items():
                _reserved[(self.distributor_id, s)] = _reserved.get((self.distributor_id, s), 0) + v["units"]
            self.order_record = record
            self.status = "ORDER_PLACED"
        self.log("ORDER_PLACED", {"order_id": record["order_id"], "order_value_inr": record["order_value_inr"]})
        return {"ok": True, "order_id": record["order_id"], "order_value_INR": record["order_value_inr"]}

    def _order_record(self, retailer_confirmation_quote: str) -> dict:
        r = self.retailer
        lines = []
        for i, (s, v) in enumerate(self.lines.items(), 1):
            p = dl.product(s)
            lines.append({"line_no": i, "sku_id": s, "brand": p["Brand"], "product_name": p["Product_Name"],
                          "pack_size": p["Pack_Size"], "selling_unit": p["Selling_Unit"], "quantity_units": v["units"],
                          "unit_billing_price_inr": int(p["Distributor_Billing_Price_INR"]), "unit_mrp_inr": int(p["MRP_INR"]),
                          "line_value_inr": v["units"] * int(p["Distributor_Billing_Price_INR"]), "line_source": v["source"]})
        return {
            "order_id": f"ORD-{datetime.now():%Y%m%d}-{uuid.uuid4().hex[:6].upper()}", "call_id": self.call_id,
            "order_channel": "AI_TELECALL", "created_at": datetime.now().isoformat(timespec="seconds"),
            "retailer_id": r["Retailer_ID"], "retailer_name": r["Retailer_Name"], "city": r["City"],
            "distributor_id": self.distributor_id, "conversation_language": self.language,
            "lines": lines, "total_lines": len(lines),
            "total_quantity_units": sum(l["quantity_units"] for l in lines),
            "order_value_inr": sum(l["line_value_inr"] for l in lines), "currency": "INR",
            "pricing_basis": "Distributor_Billing_Price_INR", "discount_applied_inr": 0,
            "confirmation_status": "CONFIRMED_BY_RETAILER", "confirmation_utterance": retailer_confirmation_quote,
            # Prototype: no real distributor system is connected; the order is stored and marked ready for DMS hand-off.
            "status": "QUEUED_FOR_DMS", "dms_integration": "simulated (prototype: stored in the order database, no live DMS)",
        }

    # ---------------- other outcomes ----------------
    def log(self, kind: str, payload: dict) -> dict:
        ev = {"call_id": self.call_id, "retailer_id": self.retailer_id, "distributor_id": self.distributor_id,
              "type": kind, "at": datetime.now().isoformat(timespec="seconds"), **payload}
        self.events.append(ev)
        if self.persist:
            try:
                store.get().put("event", f"{self.call_id}-{len(self.events):03d}", ev)
            except Exception as e:                    # an event log failure must never break the live call
                import logging
                logging.getLogger("uvicorn.error").warning("Could not save call event: %s", e)
        return {"ok": True, "logged": kind}

    def end_call(self, outcome: str, notes: str = "") -> dict:
        if self.status == "IN_PROGRESS":
            self.status = outcome
        self.ended = True
        self.log("CALL_ENDED", {"outcome": self.status, "notes": notes, "cart_lines_not_ordered": len(self.lines) if self.status != "ORDER_PLACED" else 0})
        return {"ok": True, "final_status": self.status}

    def state(self) -> dict:
        return {"call_id": self.call_id, "retailer_id": self.retailer_id, "retailer_name": self.retailer["Retailer_Name"],
                "distributor_id": self.distributor_id, "language": self.language, "identity_verified": self.identity_verified,
                "status": self.status, "cart": [{"SKU_ID": s, "product": dl.label(s), "units": v["units"],
                                                 "value_INR": v["units"] * int(dl.product(s)["Distributor_Billing_Price_INR"]),
                                                 "source": v["source"]} for s, v in self.lines.items()],
                "cart_total_INR": self.total(), "read_back_current": self.read_back_version == self.version and bool(self.lines),
                "order": self.order_record, "events": [e for e in self.events if e["type"] != "CALL_ENDED"], "ended": self.ended}
