"""Hard questions go to Claude (Anthropic's API); everything else stays at home. The owner's rule is local first, the cloud
only where local isn't good enough -- and for real questions it isn't: asked for a carpentry technique, the 2B model
at home said "always start with precise measurements" . So: small talk, stories and every command stay on
the local model; a question that needs knowledge or advice (wants()) is answered here instead of by the local talker,
in the same voice and the same short spoken form, a sentence at a time. Any failure (no key, no network, a refusal,
the switch off) falls back to the local talker, silently.

What is sent: the question, the last few lines of the conversation, what they asked Karu to remember, the household's
first names. Nothing else: no location, no lists, no calendar, no tokens.

The key: one line in ~/karu/data/anthropic_key (never printed or logged), or ANTHROPIC_API_KEY.
The model: data/cloud.json {"model"}, chosen in "What Karu can do" (default Sonnet 5.5).
    GET  /cloud    {"ready", "why", "model", "models": [{"id", "name", "note"}], "month": {"asks", "in", "out"}}
    POST /cloud    {"model": "claude-haiku-5-5"}
"""
import os, re, json, time, threading, logging
import config
from datetime import datetime
from zoneinfo import ZoneInfo
from fastapi import APIRouter, HTTPException

KEY_FILE = config.data("anthropic_key")
FILE = config.data("cloud.json")
TZ = config.TZ
MODELS = [("claude-sonnet-5-5", "Sonnet 5.5", "good answers, quick"), ("claude-opus-5-5", "Opus 5.5", "the best answers, slower and dearer"),
          ("claude-haiku-5-5", "Haiku 5.5", "the fastest and cheapest")]
DEFAULT = "claude-sonnet-5-5"
SERVER_FALLBACK = {"claude-sonnet-5-5", "claude-opus-5-5"}   # a declined request is re-run by the API on another model (not offered for Haiku)
HISTORY = 10              # messages of the conversation sent along
FOLLOW_S = 180            # a turn this soon after a cloud answer is most likely its follow-up ("and for oak?")
TIMEOUT = 30.0
router = APIRouter()
log = logging.getLogger("cloud")
_lock = threading.Lock()
_client = {"c": None, "key": None}
_last = {"t": 0.0}


def _load():
    try:
        with open(FILE, encoding="utf-8") as f: d = json.load(f)
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError): return {}


def _save(d):
    tmp = FILE + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f: json.dump(d, f, indent=1)
    os.replace(tmp, FILE)


def model():
    m = _load().get("model")
    return m if m in {x[0] for x in MODELS} else DEFAULT


def _key():
    try:
        with open(KEY_FILE, encoding="utf-8") as f: k = f.read().strip()
    except OSError: k = ""
    return k or os.environ.get("ANTHROPIC_API_KEY", "").strip()


def why_not():
    """Why the cloud can't be used right now ("" when it can)."""
    try: import anthropic  # noqa: F401
    except ImportError: return "the anthropic package isn't installed"
    if not _key(): return "no key yet: put your Anthropic API key, one line, in ~/karu/data/anthropic_key"
    return ""


def ready():
    import features
    return features.on("cloud") and not why_not()


# ---------------- which turns ----------------
ASKED = re.compile(r"\b(?:ask (?:claude|the cloud)|think (?:hard|properly|carefully)|look (?:it|that) up properly|give me a (?:real|proper|serious) answer)\b", re.I)
SMALL = re.compile(r"\b(?:how are you|how'?s it going|what'?s up|how do you feel|who are you|what are you|are you (?:there|ok|okay|listening)|"
                   r"can you hear me|do you (?:like|love|hear|remember me)|what'?s your (?:name|favou?rite)|what (?:can|do) you do|what do you (?:like|think of me)|"
                   r"tell me (?:a joke|a story|about yourself|something (?:funny|nice))|let'?s (?:talk|chat)|what should (?:i|we) talk|good (?:morning|night|evening)|thank|thanks|bye)\b", re.I)
# said to Karu about Karu, or asking him to do something: not a question for an expert ("can you say something", "can you
# open my last WhatsApp message", "What about you? What have you been doing today?", "can we just talk": all real turns)
TO_KARU = re.compile(r"\b(?:can|could|will|would|did|have|are|were) you\b(?! (?:explain|tell me (?:how|why|what|about|the)|help me (?:with|plan|understand|choose|decide)|advise|recommend|describe|compare))"
                     r"|\b(?:about you|you(?:'re| are| were)|your (?:day|name|voice|favou?rite|opinion of me))\b|\bcan we (?:just )?(?:talk|chat)\b|\bwhat time\b"
                     r"|\bdo you\b(?! (?:know|think|recommend|have any (?:tips?|advice|ideas?|technique)))|(?:isn'?t it|right|ok(?:ay)?|no|yeah)\?$|\.\.\.$|\u2026$", re.I)
HOUSE = re.compile(r"\b(?:music|song|playlist|radio|volume|shopping list|todo list|to-do list|the list|calendar|reminder|remind me|alarm|timer|youtube|video|"
                   r"where is|where'?s|who'?s home|kombucha|the screen|dashboard|my phone|job note|my hours|the server|the lights?|whatsapp|telegram|website|the app)\b", re.I)
QUESTION = re.compile(r"^(?:(?:hey|ok(?:ay)?|so|well|and|but|just|karu|yeah|no|maybe)[, ]+)*(?:how|why|what|which|when|where|who|whose|is|are|was|were|can|could|should|shall|does|do|did|will|would|"
                      r"explain|describe|compare|calculate|tell me (?:how|why|what|about|the)|help me|give me|show me how|teach me|i (?:need|want) (?:to know|advice|help)|"
                      r"any (?:tips?|advice|ideas?)|do you know)\b", re.I)
TOPIC = re.compile(r"\b(?:advice|advise|technique|tips?|recommend|best way|difference between|pros and cons|step by step|how long (?:does|do|should|will)|"
                   r"how (?:much|many|thick|deep|wide|far|often)|ratio|what kind of|which (?:type|kind|one)|is it (?:ok|okay|safe|better|worth)|instead of)\b", re.I)


def wants(text):
    """Is this a turn for the cloud? A real question or a request for advice -- not small talk, not something the
    house does (the doer handles those), and only when the cloud is ready and switched on."""
    import persona
    t = re.sub(r"\s+", " ", (text or "").strip())
    t = re.sub(r"^(?:(?:hey|hi|hello|ok|okay)[, ]+)?(?:(?:" + "|".join(re.escape(x) for x in persona.all_names()) + r")\b[, ]*)?", "", t, flags=re.I)   # "Hey Karu, ..."
    n = len(t.split())
    if n < 2 or not ready(): return False
    if ASKED.search(t): return True
    if SMALL.search(t) or HOUSE.search(t) or TO_KARU.search(t): return False
    if time.time() - _last["t"] < FOLLOW_S and n <= 14: return True   # the follow-up to what he just answered
    if n >= 4 and (QUESTION.search(t) or TOPIC.search(t)): return True
    return n >= 6 and t.endswith("?")


# ---------------- the answer ----------------
def system_prompt(where=None):
    import persona, converse, brain
    now = datetime.now(TZ)
    mems = brain.mems()
    return (f"You are {persona.name()}, the voice assistant of a home{config.IN_PLACE}: {converse.household()}. {config.ABOUT_OWNER} "
            f"Today is {now:%A %-d %B %Y}.\n"
            "Your answer is spoken out loud by a text-to-speech voice, so: plain sentences only, no markdown, no lists, no headings, no emoji, no "
            "symbols; write units as words (millimetres, degrees). Lead with the answer itself. Usually two to five sentences; up to eight when the "
            "question really needs steps, said in order (first, then, after that). Be concrete: real numbers, materials, tool settings, drying times, "
            "the usual mistake to avoid. If it depends on something you don't know, say what it depends on and give the common case, or ask one short "
            "question. If you aren't sure of a fact, say so plainly rather than guessing. Answer in the language the question was asked in. Metric units.\n"
            "You only talk here. Another part of the system plays music, keeps the lists, the calendar, reminders and job notes, shows recipes and "
            "knows the weather and where the family is; you can't do or see any of that. If the message is a request for one of those, reply with just "
            "“One sec.” and nothing else. Never say you did, are doing, or can see something. The messages come from speech recognition and may "
            "contain a misheard word: go by what was most likely meant."
            + (("\nWhat they asked you to remember:\n- " + "\n- ".join(mems)) if mems else "")
            + (f"\nRight now you're on {config.OWNER}'s phone." if where == "phone" else ""))


def _messages(text, history):
    """The last lines of the conversation, as the API wants them: user first, the two speakers in turn."""
    out = []
    for h in (history or [])[-HISTORY:]:
        role, c = h.get("role"), str(h.get("content") or "").replace("… [cut off]", "").strip()
        if role not in ("user", "assistant") or not c: continue
        if out and out[-1]["role"] == role: out[-1]["content"] += "\n" + c
        else: out.append({"role": role, "content": c})
    while out and out[0]["role"] != "user": out.pop(0)
    if out and out[-1]["role"] == "user": out[-1]["content"] += "\n" + text
    else: out.append({"role": "user", "content": text})
    return out


def client():
    import anthropic
    k = _key()
    with _lock:
        if _client["c"] is None or _client["key"] != k:
            _client.update(c=anthropic.Anthropic(api_key=k, timeout=TIMEOUT, max_retries=1), key=k)
        return _client["c"]


def _count(usage):
    try:
        with _lock:
            d = _load(); m = datetime.now(TZ).strftime("%Y-%m")
            u = d.setdefault("usage", {}).setdefault(m, {"asks": 0, "in": 0, "out": 0})
            u["asks"] += 1; u["in"] += int(getattr(usage, "input_tokens", 0) or 0); u["out"] += int(getattr(usage, "output_tokens", 0) or 0)
            for old in sorted(d["usage"])[:-12]: d["usage"].pop(old)
            _save(d)
    except Exception: pass


def _stream(c, kw, on_piece, stop):
    """One streamed request -> (text, the final message or None if cut off)."""
    import brain
    out, sent = "", 0
    plain = kw.pop("_plain", False) or kw["model"] not in SERVER_FALLBACK
    cm = c.messages.stream(**kw) if plain else c.beta.messages.stream(betas=["server-side-fallback-2026-07-01"], fallbacks="default", **kw)
    with cm as s:
        for piece in s.text_stream:
            if stop is not None and stop.is_set(): return out, None
            out += piece
            if on_piece:
                for e in brain.SENTENCE_END.finditer(out, sent):
                    p = brain.clean_reply(out[sent:e.end()])
                    if p: on_piece(p)
                    sent = e.end()
        final = s.get_final_message()
    rest = brain.clean_reply(out[sent:])
    if on_piece and rest and final.stop_reason != "refusal": on_piece(rest)
    return out, final


def reply(text, history=None, on_text=None, stop=None, where=None):
    """The cloud's answer (cleaned, said a sentence at a time through on_text), or "" -- then the local talker answers."""
    import anthropic, brain
    kw = {"model": model(), "max_tokens": 4000, "system": system_prompt(where), "messages": _messages(text, history),
          "output_config": {"effort": "low"}}   # a spoken answer: quick to start, short
    t0, said = time.time(), []
    piece = (lambda p: (said.append(p), on_text(p))) if on_text else None
    try:
        c = client()
        try: out, final = _stream(c, dict(kw), piece, stop)
        except anthropic.BadRequestError:
            if said or kw["model"] not in SERVER_FALLBACK: raise
            out, final = _stream(c, dict(kw, _plain=True), piece, stop)   # (the fallback option refused here: once more without it)
    except anthropic.AuthenticationError:
        log.warning("cloud: the key was refused"); return ""
    except anthropic.RateLimitError:
        log.warning("cloud: rate limited"); return " ".join(said)
    except anthropic.APIStatusError as e:
        log.warning("cloud: API error %s (%s)", e.status_code, getattr(e, "type", "")); return " ".join(said)
    except anthropic.APIConnectionError:
        log.warning("cloud: unreachable after %.0f s", time.time() - t0); return " ".join(said)
    except Exception as e:
        log.warning("cloud: %s", type(e).__name__); return " ".join(said)
    if final is None: return brain.clean_reply(out)   # cut off (talked over): what was said of it
    _count(final.usage)
    if final.stop_reason == "refusal": return ""
    _last["t"] = time.time()
    return brain.clean_reply(out)


# ---------------- settings ----------------
@router.get("/cloud")
def get_cloud():
    d = _load(); m = datetime.now(TZ).strftime("%Y-%m")
    return {"ready": not why_not(), "why": why_not(), "model": model(), "models": [{"id": i, "name": n, "note": t} for i, n, t in MODELS],
            "month": (d.get("usage") or {}).get(m) or {"asks": 0, "in": 0, "out": 0}}


@router.post("/cloud")
def post_cloud(body: dict):
    m = body.get("model")
    if m not in {x[0] for x in MODELS}: raise HTTPException(400, "unknown model")
    with _lock:
        d = _load(); d["model"] = m; _save(d)
    return get_cloud()
