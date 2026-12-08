"""Speech-to-text for the retailer's voice: Sarvam Saaras (built for Indian languages and Hinglish).

The browser records the retailer (WebM/Opus) and posts it here; we forward it to Sarvam with the Marico brand
names as key terms, so "Parachute", "Saffola", "Set Wet" are recognised correctly. If there is no SARVAM_API_KEY
the page uses the browser's own speech recognition instead.
"""
from __future__ import annotations

import json
import os

import httpx

from . import data_layer as dl

SARVAM_STT_URL = "https://api.sarvam.ai/speech-to-text"
SARVAM_MODEL = os.environ.get("SARVAM_STT_MODEL", "saaras:v4")
SARVAM_LANG = {"or-IN": "od-IN"}


def available() -> bool:
    return bool(os.environ.get("SARVAM_API_KEY"))


def keyterms() -> list[str]:
    names = {p["Brand"] for p in dl.all_products()}
    names |= {p["Product_Name"][:64] for p in dl.all_products()}
    extra = ["Marico", "darjan", "peti", "dabba", "piece", "ml", "litre"]
    return (sorted(names) + extra)[:50]


class STTError(Exception):
    pass


def transcribe(audio: bytes, content_type: str, locale: str | None) -> dict:
    """Returns {"text", "language", "language_probability"}. Auto-detects the language when locale is None."""
    ctype = (content_type or "audio/webm").split(";")[0]
    ext = {"audio/webm": "webm", "audio/ogg": "ogg", "audio/mp4": "m4a", "audio/wav": "wav", "audio/mpeg": "mp3"}.get(ctype, "webm")
    data = {"model": SARVAM_MODEL, "mode": "transcribe",
            "language_code": SARVAM_LANG.get(locale, locale) if locale else "unknown"}
    headers = {"api-subscription-key": os.environ["SARVAM_API_KEY"]}
    for attempt in ("with_terms", "plain"):            # if key terms are ever rejected, retry without them
        form = dict(data, keyterms=json.dumps(keyterms())) if attempt == "with_terms" else data
        r = httpx.post(SARVAM_STT_URL, headers=headers, data=form, files={"file": (f"speech.{ext}", audio, ctype)}, timeout=30)
        if r.status_code == 200:
            j = r.json()
            return {"text": j.get("transcript", ""), "language": j.get("language_code"),
                    "language_probability": j.get("language_probability")}
        if r.status_code != 400 or attempt == "plain":
            raise STTError(f"Sarvam STT {r.status_code}: {r.text[:200]}")
    raise STTError("unreachable")
