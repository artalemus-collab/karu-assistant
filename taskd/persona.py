"""Single source of truth for the assistant's name and the voice-hallucination/silence filters.

Edit ~/karu/data/persona.json (name, aliases, wake word tuning) or ~/karu/data/voice_filters.json
(hallucination blocklist, silence/loudness thresholds) -- not the defaults below, which only apply if a file is
missing or unreadable. Both are re-read on every call (they're tiny and edited rarely; no caching, same as
autobridge.py's notify_map.json), so a config edit takes effect on the next request/page load, no restart needed.
"""
import os, json
import config

PERSONA_FILE = config.data("persona.json")
FILTERS_FILE = config.data("voice_filters.json")

DEFAULT_PERSONA = {
    "name": "Karu",
    "aliases": ["Flick"],
    "wake_first_words": ["hey", "hi", "hello", "ok", "okay", "a"],
    "wake_first_words_fr": ["he", "eh", "et", "ey"],
    "wake_aliases": ["karu", "karoo", "caru", "kuru", "karou", "carew", "karo", "kahroo", "curu",
                     "flick", "flic", "flik", "click", "flicks"],
    "wake_exclude": config.HEARD,
    "wake_fuzzy_distance": 1,
}
DEFAULT_FILTERS = {
    "hallucinations": [
        "thanks for watching", "thank you for watching", "thank you", "subscribe", "like and subscribe",
        "please subscribe", "you", "bye", "the end",
    ],
    "min_ms": 350,
    "min_rms": 0.004,
}


def _load(path, default):
    try:
        with open(path, encoding="utf-8") as f:
            d = json.load(f)
    except (OSError, ValueError):
        return dict(default)
    if not isinstance(d, dict):
        return dict(default)
    out = dict(default)
    out.update(d)
    return out


def persona():
    """{"name", "aliases", "wake_first_words", "wake_first_words_fr", "wake_aliases", "wake_exclude",
    "wake_fuzzy_distance"} -- see persona.json. Also used directly by wake.js (embedded into dash.html as
    window.PERSONA at serve time, see api.py's dash_page())."""
    return _load(PERSONA_FILE, DEFAULT_PERSONA)


def filters():
    """{"hallucinations", "min_ms", "min_rms"} -- see voice_filters.json. Used by /voice/transcribe."""
    return _load(FILTERS_FILE, DEFAULT_FILTERS)


def name():
    """The assistant's current display/spoken name, e.g. "Karu"."""
    return str(persona().get("name") or "Karu")


def all_names():
    """The current name plus every alias (e.g. ["Karu", "Flick"]) -- for filler-word stripping and phrase
    matching in command parsing (libvoice.py, screen.py, intent.py), not for the fuzzy wake word itself
    (that uses wake_aliases from persona(), a larger list including misheard spellings)."""
    p = persona()
    return [p.get("name") or "Karu"] + list(p.get("aliases") or [])
