"""Per-language speech: guess the language of text Flick reads aloud and pick a Piper voice for it.

The language guess is a local stopword/accent check (en, fr, es, de, it). The voice comes from
~/karu/data/voice.json (hand-editable), e.g. {"en": "default", "fr": "auto", ...}:
  "default"  the Piper container's own default voice (what plain requests have always used)
  "auto"     the first voice for that language in the container's Describe list that is actually on disk
  a name     that voice, e.g. "fr_FR-siwis-medium"
If no voice exists for a language, the text is read with the default voice and the caller gets a note.
"""
import os, re, json, time, asyncio, unicodedata
import config

VOICE_FILE = config.data("voice.json")
VOICE_DIR = config.path("piper_voices")   # mounted as /data in the Piper container
DEFAULT_MAP = {"en": "default", "fr": "auto", "es": "auto", "de": "auto", "it": "auto"}
LANG_NAMES = {"en": "English", "fr": "French", "es": "Spanish", "de": "German", "it": "Italian"}

STOPWORDS = {
 "en": set("the and is are was you your to of in it that this with for on be have not from at or as by we they he she what how".split()),
 "fr": set("le la les et est une un des du de pour pas que qui dans sur avec au aux il elle vous nous ce ces son sa ses plus faire "
           "être avoir mettre ajouter laisser cuire jusqu jusqu'à puis bien très".split()),
 "es": set("el la los las y es un una de que en por para con no se lo su al del como más pero muy está son hay".split()),
 "de": set("der die das und ist ein eine nicht mit zu den dem des auf für von sie es ich im wird werden auch noch nach".split()),
 "it": set("il lo la gli le e è un una di che non per con del della in sono si come più anche ma questo".split()),
}
ACCENTS = {"fr": "éèêàçœùîôë", "es": "ñ¿¡áíóú", "de": "äöüß", "it": "òìù"}

def detect(text):
    """-> "en", "fr", "es", "de" or "it". Unsure means English."""
    t = text.lower()
    words = re.findall(r"[a-zà-ÿœß']+", t)
    score = {k: sum(1 for w in words if w in sw or w.split("'")[0] in sw) for k, sw in STOPWORDS.items()}
    for k, chars in ACCENTS.items():
        score[k] += sum(t.count(c) for c in chars) * 0.5
    best = max(score, key=score.get)
    if best != "en" and score[best] >= 2 and score[best] > score["en"]: return best
    return "en"

def voice_map():
    try:
        with open(VOICE_FILE) as f: m = json.load(f)
        if not isinstance(m, dict): raise ValueError
    except FileNotFoundError:
        with open(VOICE_FILE, "w") as f: json.dump(DEFAULT_MAP, f, indent=2)
        m = DEFAULT_MAP
    except ValueError:
        m = DEFAULT_MAP
    return {**DEFAULT_MAP, **{str(k).lower(): str(v) for k, v in m.items()}}

_desc = {"t": 0.0, "voices": []}
async def described_voices():
    """Voice names from the container's Describe list (cached 10 min)."""
    if time.time() - _desc["t"] < 600 and _desc["voices"]: return _desc["voices"]
    from wyoming.client import AsyncTcpClient
    from wyoming.info import Describe, Info
    try:
        async with AsyncTcpClient(*config.service("piper")) as c:
            await c.write_event(Describe().event())
            while True:
                ev = await asyncio.wait_for(c.read_event(), 5)
                if ev is None: break
                if Info.is_type(ev.type):
                    _desc.update(t=time.time(), voices=[v.name for t in Info.from_event(ev).tts for v in t.voices]); break
    except Exception:
        pass
    return _desc["voices"]

def _on_disk(name):
    try: return os.path.exists(os.path.join(VOICE_DIR, name + ".onnx"))
    except OSError: return True   # can't tell: let Piper decide, the caller falls back if it fails

async def pick(lang):
    """-> voice name, or None for the container default."""
    v = voice_map().get(lang, "auto")
    if v == "default": return None
    if v != "auto": return v
    if lang == "en": return None
    names = [n for n in await described_voices() if n.lower().startswith(lang + "_")]
    on_disk = [n for n in names if _on_disk(n)]
    return (on_disk or names or [None])[0]
