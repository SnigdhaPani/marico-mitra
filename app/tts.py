"""Natural (neural) text-to-speech for the agent's replies.

1st choice: Microsoft neural Indian voices via the free `edge-tts` library (no key, no credits): Swara for
            Hindi, Neerja for English, a native voice for each other language.
Fallback  : Sarvam Bulbul (needs SARVAM_API_KEY), used when the free voice cannot speak the text
            (e.g. Odia, which has no free voice) or errors. Set TTS_PROVIDER=sarvam to put Sarvam first again.
Production: Sarvam / Azure Speech streamed over the telephony channel.
"""
from __future__ import annotations

import logging
import os
import re

import edge_tts
import httpx

log = logging.getLogger("uvicorn.error")

# ---------------- Sarvam Bulbul ----------------
SARVAM_TTS_URL = "https://api.sarvam.ai/text-to-speech/stream"
SARVAM_MODEL = os.environ.get("SARVAM_TTS_MODEL", "bulbul:v3")
# One consistent female persona ("Meera"), Sarvam's recommended female voice per language.
SARVAM_SPEAKERS = {"hi-IN": "priya", "en-IN": "ishita", "ta-IN": "ritu", "te-IN": "neha", "kn-IN": "ishita",
                   "ml-IN": "pooja", "mr-IN": "priya", "gu-IN": "priya", "bn-IN": "roopa", "od-IN": "ritu", "pa-IN": "roopa"}
# Male persona ("Sagar"): Sarvam's recommended male voice per language
SARVAM_SPEAKERS_MALE = {"hi-IN": "shubh", "en-IN": "ratan", "ta-IN": "rohan", "te-IN": "shubh", "kn-IN": "shubh",
                        "ml-IN": "shubh", "mr-IN": "ratan", "gu-IN": "ratan", "bn-IN": "rehan", "od-IN": "shubh", "pa-IN": "mani"}
# Our locale codes -> Sarvam codes (Sarvam uses od-IN for Odia; no Assamese TTS, Bengali is the closest script/voice)
SARVAM_LANG = {"or-IN": "od-IN", "as-IN": "bn-IN"}

# ---------------- edge-tts fallback ----------------
VOICES = {
    "hi-IN": "hi-IN-SwaraNeural", "en-IN": "en-IN-NeerjaExpressiveNeural", "ta-IN": "ta-IN-PallaviNeural",
    "te-IN": "te-IN-ShrutiNeural", "kn-IN": "kn-IN-SapnaNeural", "ml-IN": "ml-IN-SobhanaNeural",
    "mr-IN": "mr-IN-AarohiNeural", "gu-IN": "gu-IN-DhwaniNeural", "bn-IN": "bn-IN-TanishaaNeural",
    "as-IN": "bn-IN-TanishaaNeural", "or-IN": "hi-IN-SwaraNeural",
}
VOICES_MALE = {
    "hi-IN": "hi-IN-MadhurNeural", "en-IN": "en-IN-PrabhatNeural", "ta-IN": "ta-IN-ValluvarNeural",
    "te-IN": "te-IN-MohanNeural", "kn-IN": "kn-IN-GaganNeural", "ml-IN": "ml-IN-MidhunNeural",
    "mr-IN": "mr-IN-ManoharNeural", "gu-IN": "gu-IN-NiranjanNeural", "bn-IN": "bn-IN-BashkarNeural",
    "as-IN": "bn-IN-BashkarNeural", "or-IN": "hi-IN-MadhurNeural",
}
SCRIPTS = [(r"[஀-௿]", "ta-IN"), (r"[ఀ-౿]", "te-IN"), (r"[ಀ-೿]", "kn-IN"),
           (r"[ഀ-ൿ]", "ml-IN"), (r"[઀-૿]", "gu-IN"), (r"[଀-୿]", "or-IN"), (r"[ঀ-৿]", "bn-IN"),
           (r"[ऀ-ॿ]", "hi-IN")]


def speech_locale(text: str, locale: str) -> str:
    """Which language the text is actually written in (script wins; Latin text keeps the call's language,
    so Hinglish in Roman script is still read with a Hindi voice)."""
    for pattern, loc in SCRIPTS:
        if re.search(pattern, text):
            if loc == "hi-IN" and locale == "mr-IN":
                return "mr-IN"                 # Marathi also uses Devanagari
            if loc == "bn-IN" and locale == "as-IN":
                return "as-IN"
            return loc
    return locale if locale in VOICES else "en-IN"


def pick_voice(text: str, locale: str, persona: str = "female") -> str:
    """edge-tts: script decides the voice; Latin-script text uses the Indian English voice."""
    voices = VOICES_MALE if persona == "male" else VOICES
    has_script = any(re.search(p, text) for p, _ in SCRIPTS)
    return voices.get(speech_locale(text, locale), voices["en-IN"]) if has_script else voices["en-IN"]


# How shopkeepers actually SAY pack sizes (ml is said 'em-el', spelt out so the voice doesn't expand it to 'millilitre'). Applied only to the audio, the on-screen text stays as written.
UNIT_WORDS = {
    "hi-IN": {"ml": "एम एल", "kg": "किलो", "gm": "ग्राम", "g": "ग्राम", "l": "लीटर", "ltr": "लीटर", "litre": "लीटर"},
    "mr-IN": {"ml": "एम एल", "kg": "किलो", "gm": "ग्रॅम", "g": "ग्रॅम", "l": "लिटर", "ltr": "लिटर", "litre": "लिटर"},
    "ta-IN": {"ml": "எம் எல்", "kg": "கிலோ", "l": "லிட்டர்", "ltr": "லிட்டர்"},
    "te-IN": {"ml": "ఎం ఎల్", "kg": "కిలో", "l": "లీటర్", "ltr": "లీటర్"},
    "kn-IN": {"ml": "ಎಂ ಎಲ್", "kg": "ಕಿಲೋ", "l": "ಲೀಟರ್", "ltr": "ಲೀಟರ್"},
    "ml-IN": {"ml": "എം എൽ", "kg": "കിലോ", "l": "ലിറ്റർ", "ltr": "ലിറ്റർ"},
    "gu-IN": {"ml": "એમ એલ", "kg": "કિલો", "l": "લિટર", "ltr": "લિટર"},
    "bn-IN": {"ml": "এম এল", "kg": "কেজি", "l": "লিটার", "ltr": "লিটার"},
    "as-IN": {"ml": "এম এল", "kg": "কেজি", "l": "লিটাৰ", "ltr": "লিটাৰ"},
    "or-IN": {"ml": "ଏମ୍ ଏଲ୍", "kg": "କିଲୋ", "l": "ଲିଟର", "ltr": "ଲିଟର"},
    "en-IN": {"ml": "M L", "kg": "kilo", "kgs": "kilo", "gm": "gram", "g": "gram", "l": "litre", "ltr": "litre"},
}


# How the Devanagari voices should SAY brand and product names that the agent writes in English letters
# (Swara reads "Saffola" as "Saa-fola"; सफ़ोला gives the right "Sa-fola"). Audio only; the screen keeps the English.
BRAND_DEVANAGARI = {
    "saffola": "सफ़ोला", "parachute": "पैराशूट", "advansed": "एडवांस्ड", "aloe vera": "एलोवेरा", "jasmine": "जैस्मिन",
    "coconut oil": "कोकोनट ऑयल", "hair cream": "हेयर क्रीम", "hair gel": "हेयर जेल", "livon": "लिवॉन", "serum": "सीरम",
    "nihar": "निहार", "naturals": "नैचुरल्स", "set wet": "सेट वेट", "deodorant": "डियोडरेंट", "gold": "गोल्ड",
    "active": "एक्टिव", "honey": "हनी", "masala": "मसाला", "oats": "ओट्स", "peanut butter": "पीनट बटर",
    "marico": "मैरिको", "mrp": "एम आर पी",
}
_BRAND_RE = re.compile(r"(?<![A-Za-z])(" + "|".join(re.escape(k).replace(r"\ ", r"\s+") for k in
                       sorted(BRAND_DEVANAGARI, key=len, reverse=True)) + r")(?![A-Za-z])", re.IGNORECASE)


def say_brands(text: str) -> str:
    """'Saffola Oats अच्छा चल रहा है' -> 'सफ़ोला ओट्स अच्छा चल रहा है' when the sentence is in Devanagari."""
    if not re.search(r"[ऀ-ॿ]", text):
        return text
    return _BRAND_RE.sub(lambda m: BRAND_DEVANAGARI[re.sub(r"\s+", " ", m.group(1).lower())], text)


def spoken_text(text: str, locale: str) -> str:
    """'दो सौ ml' -> 'दो सौ एम एल', '500ml' -> '500 एम एल', '1 L' -> '1 लीटर'. Single letters (g, l) only after a number."""
    text = say_brands(text)
    loc = speech_locale(text, locale)
    words = UNIT_WORDS.get(loc) or UNIT_WORDS.get(locale) or {}
    if not words:
        return text

    def sub(m):
        num, space, unit = m.group(1), m.group(2), m.group(3)
        w = words.get(unit.lower())
        if not w or (len(unit) == 1 and not num):
            return m.group(0)
        return f"{num} {w}" if num else f"{space}{w}"
    return re.sub(r"(\d+(?:\.\d+)?)?(\s*)(?<![A-Za-z])(ml|ML|mL|kgs?|KG|Kg|gm|g|L|l|ltr|litre)(?![A-Za-z])", sub, text)


def provider() -> str:
    """Which voice is tried first. Free Microsoft voices by default, so live calls spend no Sarvam credits."""
    if os.environ.get("TTS_PROVIDER", "edge").lower() == "sarvam" and os.environ.get("SARVAM_API_KEY"):
        return "sarvam"
    return "edge"


async def _sarvam(text: str, locale: str, persona: str = "female"):
    lang = SARVAM_LANG.get(locale, locale)
    speaker = (SARVAM_SPEAKERS_MALE.get(lang, "shubh") if persona == "male" else SARVAM_SPEAKERS.get(lang, "priya"))
    payload = {"text": text, "language_code": lang, "model": SARVAM_MODEL, "speaker": speaker,
               "pace": 1.05, "output_audio_codec": "mp3", "speech_sample_rate": 24000, "enable_preprocessing": True}
    async with httpx.AsyncClient(timeout=30) as client:
        async with client.stream("POST", SARVAM_TTS_URL, json=payload,
                                 headers={"api-subscription-key": os.environ["SARVAM_API_KEY"]}) as r:
            if r.status_code != 200:
                raise RuntimeError(f"Sarvam TTS {r.status_code}: {(await r.aread())[:200]!r}")
            async for chunk in r.aiter_bytes():
                yield chunk


async def _edge(text: str, locale: str, persona: str = "female"):
    comm = edge_tts.Communicate(text, pick_voice(text, locale, persona), rate="+6%")
    async for chunk in comm.stream():
        if chunk["type"] == "audio":
            yield chunk["data"]


async def stream(text: str, locale: str, persona: str = "female"):
    """Yield MP3 bytes. The first-choice voice is tried; if it fails before sending audio, the other takes over;
    if both fail, nothing is sent and the browser's own voice is used."""
    text = spoken_text(text, locale)
    order = ["sarvam", "edge"] if provider() == "sarvam" else ["edge", "sarvam"]
    for name in order:
        if name == "sarvam" and not os.environ.get("SARVAM_API_KEY"):
            continue
        sent = False
        try:
            gen = _sarvam(text, speech_locale(text, locale), persona) if name == "sarvam" else _edge(text, locale, persona)
            async for chunk in gen:
                sent = True
                yield chunk
            if sent:
                return
        except Exception as e:                      # quota, rate limit, network, a script the voice can't read
            log.warning("%s TTS failed (%s); trying the next voice", name, e)
            if sent:
                return
    log.warning("No server voice could speak this text; the browser voice will be used")
