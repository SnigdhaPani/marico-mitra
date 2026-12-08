"""Data access layer over the synthetic Marico workbook.

In production these would be API calls to the DMS (distributor management system),
SFA and the retailer CRM. Here they read the Excel workbook once into memory.
"""
from __future__ import annotations

import os
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

import pandas as pd

DATA_PATH = Path(os.environ.get("MARICO_DATA", Path(__file__).resolve().parent.parent / "data" / "Marico_Synthetic_Data.xlsx"))

# Snapshot date of the data pack: Order_Date + Days_Since_Last_Order == 2026-11-20 for every row,
# and Distributor_Inventory.Last_Updated is 2026-11-20. We treat this as "today" for the simulation.
AS_OF_DATE = pd.Timestamp("2026-11-20")

# BCP-47 locale codes used by the voice layer (speech-to-text / text-to-speech).
LANGUAGE_LOCALES = {
    "Hindi": "hi-IN", "English": "en-IN", "Tamil": "ta-IN", "Telugu": "te-IN",
    "Kannada": "kn-IN", "Malayalam": "ml-IN", "Marathi": "mr-IN", "Gujarati": "gu-IN",
    "Bengali": "bn-IN", "Odia": "or-IN", "Assamese": "as-IN",
}


@dataclass
class Data:
    retailers: pd.DataFrame
    products: pd.DataFrame
    history: pd.DataFrame
    inventory: pd.DataFrame
    preferences: pd.DataFrame
    scenarios: pd.DataFrame


@lru_cache(maxsize=1)
def load() -> Data:
    x = pd.read_excel(DATA_PATH, sheet_name=None)
    for df in x.values():
        df.columns = [str(c).strip() for c in df.columns]
        for c in [c for c in df.columns if pd.api.types.is_object_dtype(df[c]) or pd.api.types.is_string_dtype(df[c])]:
            df[c] = df[c].astype(str).str.strip()
    scenarios = x["Call_Scenarios"].dropna(how="all")
    return Data(
        retailers=x["Retailer_Master"].set_index("Retailer_ID", drop=False),
        products=x["Product_Master"].set_index("SKU_ID", drop=False),
        history=x["Purchase_History"],
        inventory=x["Distributor_Inventory"],
        preferences=x["Retailer_Preferences"].set_index("Retailer_ID", drop=False),
        scenarios=scenarios,
    )


def retailer(rid: str) -> dict:
    d = load()
    if rid not in d.retailers.index:
        raise KeyError(f"Unknown retailer {rid}")
    r = d.retailers.loc[rid].to_dict()
    r.update({k: v for k, v in d.preferences.loc[rid].to_dict().items() if k != "Retailer_ID"})
    r["Preferred_Brands"] = [b.strip() for b in str(r["Preferred_Brands"]).split(",") if b.strip()]
    r["Locale"] = LANGUAGE_LOCALES.get(r["Preferred_Language"], "en-IN")
    return r


def product(sku: str) -> dict:
    d = load()
    if sku not in d.products.index:
        raise KeyError(f"Unknown SKU {sku}")
    return d.products.loc[sku].to_dict()


def all_products() -> list[dict]:
    return load().products.to_dict("records")


def stock(distributor_id: str, sku: str) -> dict:
    inv = load().inventory
    row = inv[(inv.Distributor_ID == distributor_id) & (inv.SKU_ID == sku)]
    if row.empty:
        return {"SKU_ID": sku, "Available_Stock_Units": 0, "Stock_Status": "Not listed", "Last_Updated": None}
    return row.iloc[0].to_dict()


def history_for(rid: str) -> pd.DataFrame:
    h = load().history
    return h[h.Retailer_ID == rid].copy()


def label(sku: str) -> str:
    p = product(sku)
    return f"{p['Product_Name']} {p['Pack_Size']}"
