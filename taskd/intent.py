"""Natural-language commands for chat/voice: music (Navidrome), the screen navigator (recipes, web, YouTube
tutorials) and the YouTube browser (search/play/set as welcome-home or morning song; see ytbrowse.py).

handle(text) returns (say, buttons, note) -- say is a short reply if the message was a command (already
executed), else None (normal chat); buttons is a list of {label, value} quick replies for a clarifying question,
else []; note is a short plain-fact record of what happened ("Just played X on YouTube.") for the chat model's
memory -- api.py stores it as a system-role row and folds only the latest one into the system prompt (never as
a conversation turn: a small model shown it as if it were a chat message tends to just echo the same style back
rather than respond to it), and it is never shown to the user or read aloud. Messages without command-ish words
return None immediately, so ordinary chat gets no delay.

Routing, in order: a pending confirm/choice from the dashboard or library voice flow, automations status,
library exact phrases, the regex fast path (navigator exact phrases, YouTube play/set-choice patterns, the
music regex), whatever the dashboard's own action registry offers (exact phrase, then a tiny keyword-gated
LLM pick -- see screen.py), and finally the general router LLM (ROUTER_MODEL below) with the last few chat
turns as context. A low-confidence "none" on a message that still looks like a request asks a short
clarifying question instead of silently falling through to chat. Every call is logged (intent_log.py).
"""
import re, json, time, collections, threading, random
import config
import users
import httpx
from fastapi import APIRouter, HTTPException
import features
import did, live, music, musicwords, nav, inbox, screen, libvoice, autobridge, ytbrowse, intent_log, persona, dashdata, classify, brain, reminders, agenda, clarify, converse
from automations.ctx import weather_sentence

OLLAMA = config.service("ollama")

# ---------------- the router model (classifies text -> action; separate from whatever the user chats with) ----------------
# You asked for qwen2.5:7b-instruct as the default; measuring it on this host changed my mind about shipping that
# as the default (both numbers below are real measurements, not estimates -- set ROUTER_MODEL = "qwen2.5:7b-instruct"
# yourself if you'd rather have it despite the cost):
#   RAM (2026-10-16, OLLAMA_MAX_LOADED_MODELS=2): with the chat model (llama3.2:3b, ~4.1-4.5 GB RSS) already
#   resident, loading qwen2.5:7b-instruct alongside it took the two Ollama runners to ~10 GB RSS combined and
#   left ~0.8 GB system memory available (15 GB total, ~10 GB already used elsewhere -- Home Assistant, Whisper,
#   Piper, etc. -- before either model loads).
#   Speed: this prompt (system + ~20 few-shot examples) is long, and on this CPU-only host a *cold* call (model
#   just loaded, or its prompt cache evicted) took ~50 s for qwen2.5:7b-instruct and ~32 s for qwen2.5:3b-instruct
#   -- both far past any reasonable timeout. *Warm* calls (the common case: Ollama/llama.cpp reuses the KV cache
#   for the unchanged system+shots prefix) were ~2.4 s for qwen2.5:3b-instruct, which fits ROUTER_TIMEOUT below.
#   The cold case is exactly what ROUTER_TIMEOUT + the clarify-question fallback are for: a slow first call asks
#   instead of hanging, it just won't recognise a clear-but-unlucky-timing request as confidently as a warm one.
# qwen2.5:3b-instruct (already pulled, ~1.9 GB) is the default: meaningfully lighter and faster than 7b-instruct,
# and a stronger instruction-follower for structured JSON output than the old llama3.2:3b it replaces as router.
ROUTER_MODEL = "qwen2.5:3b-instruct"
# BRAIN : after the instant exact/regex paths, one tool-calling call to brain.MODEL decides everything --
# commands AND plain chat -- instead of the LLM chain below (see brain.py for the measurements). False = the old chain.
BRAIN = True
ROUTER_KEEP_ALIVE = "30m"   # stays loaded between requests instead of unloading after 5 (Ollama's own default)
ROUTER_TIMEOUT = 6.0        # seconds; a slow/overloaded model asks a clarifying question instead of guessing "none"
# Ollama/llama.cpp only caches ONE prompt prefix per model -- if anything else (a different automation, the
# chat model, an edited system prompt) used this slot in between, the NEXT router call recomputes the whole
# system+shots prefix from scratch and comfortably blows past ROUTER_TIMEOUT (measured: 6+ seconds, actually
# timing out, vs ~2.3 seconds once warm). decide() retries exactly once at this longer timeout before falling
# back to a clarifying question -- otherwise a cold cache produced a misleading "YouTube or web search?" for
# requests that were neither (a real recipe or web-search request, timed out, then answered as if ambiguous).
ROUTER_COLD_TIMEOUT = 20.0

MUSIC_ACTIONS = ["play_music", "shuffle", "pause", "resume", "next", "previous",
                 "volume_set", "volume_up", "volume_down", "what_playing"]
NAV_ACTIONS = ["recipe", "web_search", "youtube", "open_result", "open_url", "next_step", "prev_step",
               "read_ingredients", "read_steps", "close", "back"]
# the YouTube browser (ytbrowse.py): search + play on the dashboard's own player, and the per-automation choice.
# Kept apart from "youtube" above, which is the navigator's older "show me a tutorial video" feature (DuckDuckGo
# search, shown inline in the nav panel) -- still useful for "how do I fold dumplings, show me a video".
YOUTUBE_ACTIONS = ["youtube_play", "youtube_set_welcome", "youtube_set_morning"]
# weather and family_location are answered directly from code (dashdata.py/automations.ctx), never guessed by
# a model -- these just need the router to recognize the request and (for family_location) extract who.
INFO_ACTIONS = ["weather", "family_location"]
ACTIONS = ["none"] + MUSIC_ACTIONS + NAV_ACTIONS + YOUTUBE_ACTIONS + INFO_ACTIONS
# only action, query and confidence are required: every extra output token costs ~0.1 s on this CPU
SCHEMA = {"type": "object", "required": ["action", "query", "confidence"], "properties": {
    "action": {"type": "string", "enum": ACTIONS}, "query": {"type": "string"}, "site": {"type": "string"},
    "value": {"type": ["number", "null"]}, "index": {"type": ["number", "null"]},
    "kind": {"type": "string", "enum": ["video", "playlist"]},
    "confidence": {"type": "string", "enum": ["high", "low"]}}}

# command-ish words; everything else is plain chat (includes every word the music regex needs)
PREFILTER = re.compile(r"\b(?:play\w*|music|songs?|tracks?|album|listen\w*|hear|put on|shuffle|pause|resume|unpause|continue|"
                       r"stop|skip|next|previous|prev|back|volume|loud\w*|quiet\w*|soft\w*|turn|mute|tunes?|silence|mood|"
                       r"relax\w*|chill\w*|calm|mellow|upbeat|dance|sing\w*|what's on|what is on|"
                       r"recipes?|cook\w*|bake|baking|make|dish|youtube|videos?|watch|clips?|tutorial|search\w*|google|look\w*|"
                       r"internet|online|website|webpage|"
                       r"find|show|open|close|read|ingredients?|steps?|websites?|site|page|results?|first|second|third|number|prepare|bring up|"
                       r"playlists?|set\s+(?:this|that|it)|welcome.?home|morning\s+song|"
                       r"weather|temperature|forecast|outside|rain\w*|snow\w*|sunny|cloudy|where'?s|where\s+is|located|"
                       r"recettes?|cuisiner|vidéos?|musique|cherche\w*|joue\w*|mets\b|trouve\w*)\b", re.I)
HEDGE = re.compile(r"\b(?:please|would|could|imagine|maybe|perhaps|think|want|wanna|feel like|something|some|while|"
                   r"because|if|i|i'm|me|you|really|just|mood)\b", re.I)
# a message with one of these words is not a plain music command, even if "play X" matches the music regex
NAV_WORDS = {"youtube", "video", "videos", "watch", "clip", "clips", "tutorial", "recipe", "recipes", "recette", "website", "google",
             "playlist", "playlists", "album", "albums", "artist", "artists", "library"}   # library sentences go to libvoice

# the only fast-path navigator phrases: exact matches, no patterns
NAV_EXACT = {"next step": "next_step", "the next step": "next_step", "previous step": "prev_step", "the previous step": "prev_step",
             "last step": "prev_step", "read the ingredients": "read_ingredients", "read ingredients": "read_ingredients",
             "ingredients": "read_ingredients", "read the steps": "read_steps", "read the recipe": "read_steps",
             "close": "close", "close it": "close", "close that": "close", "close this": "close", "close the recipe": "close",
             "close the video": "close", "close the page": "close", "close the results": "close"}
NAV_CONTEXT = {"next": "next_step", "previous": "prev_step", "back": "back", "go back": "back"}   # only while the navigator shows something
# video controls (exact phrases): ones naming the video always apply; the plain ones only while a video is on screen
VIDEO_EXACT = {"pause the video": "pause", "pause video": "pause", "stop the video": "pause", "play the video": "play",
               "play video": "play", "resume the video": "play", "unpause the video": "play", "continue the video": "play",
               "turn the video down": "volume_down", "video volume down": "volume_down", "turn the video up": "volume_up",
               "video volume up": "volume_up", "mute the video": "mute", "unmute the video": "unmute",
               "next video": "next_video", "the next video": "next_video", "previous video": "prev_video"}
VIDEO_CONTEXT = {"pause": "pause", "pause it": "pause", "stop": "pause", "stop it": "pause", "play": "play", "resume": "play",
                 "continue": "play", "unpause": "play", "play it": "play", "volume down": "volume_down", "turn it down": "volume_down",
                 "quieter": "volume_down", "lower the volume": "volume_down", "volume up": "volume_up", "turn it up": "volume_up",
                 "louder": "volume_up", "mute": "mute", "unmute": "unmute", "next": "next_video", "skip": "next_video",
                 "previous": "prev_video"}

AUTO_STATUS = {"what automations are running", "which automations are running", "what automations are active", "which automations are active",
               "what automations do i have", "automation status", "whats the automation status", "what is the automation status",
               "are any automations running", "how are my automations", "what are my automations doing", "automations status"}

# ---------------- weather / family location: answered directly from code, never guessed by a model ----------------
WEATHER_EXACT = {"what's the weather", "whats the weather", "what is the weather", "how's the weather", "hows the weather",
                  "what's the weather like", "whats the weather like", "what's the weather today", "whats the weather today",
                  "what is the weather today", "what's the temperature", "whats the temperature", "what is the temperature",
                  "is it raining", "is it going to rain", "will it rain", "is it going to snow", "will it snow",
                  "weather", "weather today", "weather forecast", "what's the forecast", "whats the forecast",
                  "what is the forecast", "how's the weather outside", "hows the weather outside", "what's it like outside",
                  "whats it like outside", "how cold is it", "how hot is it", "is it cold outside", "is it hot outside"}
WEATHER_RE = re.compile(r"^(?:what|whats|what's|how|hows|how's|is|will|do|does)\b.*\b(?:weather|forecast|temperature)\b|"
                        r"\bis it (?:going to )?(?:rain|snow)\w*\b|\bwill it (?:rain|snow)\b", re.I)

FAMILY_EVERYONE_RE = re.compile(r"^(?:where(?:'s| is)\s+(?:everyone|everybody|my family|the family)|"
                                r"is\s+(?:everyone|everybody)\s+home)\b.*$", re.I)
FAMILY_WHO_RE = re.compile(r"^(?:do you know\s+|can you tell me\s+|tell me\s+)?where(?:'s| is)\s+(.+?)"
                           r"(?:\s+(?:located|right now|at|now))?\s*\??$", re.I)
FAMILY_HOME_RE = re.compile(r"^is\s+(.+?)\s+(?:home|at home)\s*\??$", re.I)

def _location_phrase(loc):
    if loc == "home": return "home"
    if loc == "away": return "away from home"
    if loc in ("unknown", "unavailable", ""): return "somewhere I can't see right now (their phone isn't reporting a location)"
    return f"at {loc}"

def family_location_sentence(who=None):
    """Code-computed, never the LLM: who (optional) is matched against Home Assistant's real person entities
    (case-insensitive, exact or substring) -- an unrecognized name returns None so the caller can fall through
    instead of inventing an answer."""
    locs = dashdata.people_locations()
    if not locs:
        return "I can't check anyone's location right now."
    if who:
        who_n = who.strip().lower()
        match = next((n for n in locs if n.lower() == who_n), None) or \
                next((n for n in locs if who_n in n.lower() or n.lower() in who_n), None)
        if not match:
            return None   # not a recognized family member -- let the caller fall through, don't guess
        return f"{match} is {_location_phrase(locs[match])}."
    return " ".join(f"{name} is {_location_phrase(loc)}." for name, loc in locs.items())

# the house's own weather station (dashdata.station): "what's the temperature at home?", "how humid is it?",
# "what does the weather station say?". The forecast (weather_answer) stays the answer for "outside"/"forecast"/rain.
STATION_RE = re.compile(r"\b(?:weather\s+)?station\b|\bhumid(?:ity)?\b|\b(?:air\s+)?pressure\b|"
                        r"\b(?:temperature|degrees|warm|cold|hot|chilly)\b.*\b(?:at\s+home|(?:the|our|my)\s+(?:home|house|garden|yard|balcony))\b|"
                        r"\b(?:at\s+home|(?:the|our|my)\s+(?:home|house|garden|yard|balcony))\b.*\b(?:temperature|degrees|warm|cold|hot|chilly)\b", re.I)
# ...and a question about what the numbers mean is for the conversation ("What does it mean, that pressure? Does it mean
# it's high or low?" got the readings again)
STATION_NOT = re.compile(r"\b(?:forecast|tomorrow|tonight|later|week|weekend|rain|snow|blood|tyre|tire|"
                         r"mean(?:s|ing|t)?|explain\w*|why|normal|usual|high or low|low or high|good or bad|is (?:that|it|this) (?:high|low|good|bad|normal|ok(?:ay)?))\b", re.I)

def station_question(text):
    t = text or ""
    return bool(STATION_RE.search(t)) and not STATION_NOT.search(t) and len(t.split()) <= 16

def station_sentence():
    """The house's weather station in one sentence, by code; None if it's off or hasn't reported for 30 min."""
    from datetime import datetime, timezone
    try: s = dashdata.station()
    except Exception: return None
    if not s.get("ok"): return None
    try:
        if (datetime.now(timezone.utc) - datetime.fromisoformat(s["seen"])).total_seconds() > 1800: return None
    except (KeyError, ValueError, TypeError): pass
    out = f"The weather station at home says {s['temp']:.1f} degrees"
    if s.get("humidity") is not None: out += f", humidity {round(s['humidity'])} percent"
    if s.get("pressure") is not None:
        out += f", and the pressure is {round(s['pressure'])}" + (f" and {s['trend']}" if s.get("trend") else "")
    if s.get("lo") is not None and s.get("hi") is not None and s["hi"] - s["lo"] >= 1:
        out += f". Today it went from {s['lo']:.0f} to {s['hi']:.0f}"
    return out + "."

def weather_answer(text=""):
    if station_question(text):
        st = station_sentence()
        if st: return st
        if not re.search(r"\b(?:temperature|degrees|warm|cold|hot|chilly)\b", text, re.I):
            return "The weather station isn't reporting right now."
    try: w = dashdata.weather()
    except Exception: w = None
    return weather_sentence(w)

router = APIRouter()
LOG = collections.deque(maxlen=30)
_last_youtube = {}   # the last video/playlist played through youtube_play, for "set this as my welcome home song"

# ---------------- genres (top 40 by song count, junk filtered), cached 10 min ----------------
_g = {"t": 0.0, "top": [], "all": set()}
JUNK = {"genre", "other", "others", "unknown", "misc", "none", "various"}
def genres():
    if time.time() - _g["t"] > 600:
        try:
            gs = music._sub("getGenres").get("genres", {}).get("genre", [])
        except music.NavidromeError:
            return _g["top"]
        ok = [g for g in gs if music._norm(g["value"]) and music._norm(g["value"]) not in JUNK
              and not re.search(r"[À-ÿ]{3,}", g["value"])]          # skip mis-encoded names
        _g.update(t=time.time(), all={music._norm(g["value"]) for g in ok},
                  top=[g["value"] for g in sorted(ok, key=lambda g: -g.get("songCount", 0))[:40]])
    return _g["top"]

def _is_genre(q):
    genres(); return music._norm(q) in _g["all"]

# ---------------- regex fast path: YouTube play / set-as-song (checked before the music regex) ----------------
# Reuses musicwords._PRE to strip the same greeting/politeness prefixes ("hey Karu,", "can you", "please", ...).
# Case-insensitive and matched against the ORIGINAL casing (only the stripped prefix/suffix are found via a
# lowercase copy) so a query like "Drums of Liberation" isn't flattened to lowercase before it reaches search.
_IC = re.IGNORECASE
YT_PLAY_RULES = [
    # playlist patterns first: they're more specific, and must win over the generic "search youtube for X" below
    (re.compile(r"^(?:play|put\s+on|find(?:\s+me)?)\s+(?:a\s+)?(?:youtube\s+)?playlist(?:\s+(?:of|for|called|about))?\s+(.+?)(?:\s+on\s+youtube)?$", _IC), "playlist"),
    (re.compile(r"^search(?:\s+on)?\s+youtube(?:\s+for)?\s+a\s+playlist(?:\s+(?:of|about|for))?\s+(.+)$", _IC), "playlist"),
    (re.compile(r"^(?:play|put\s+on|start|watch)\s+(.+?)\s+(?:video\s+)?on\s+youtube$", _IC), "video"),
    (re.compile(r"^search(?:\s+on)?\s+youtube(?:\s+for)?(?:\s+and\s+play(?:\s+it)?)?\s+(.+)$", _IC), "video"),
    (re.compile(r"^(?:find|look\s+up)(?:\s+me)?\s+(.+?)\s+on\s+youtube(?:\s+and\s+play(?:\s+it)?)?$", _IC), "video"),
    (re.compile(r"^youtube\s*[:\-]?\s+(.+)$", _IC), "video"),
    # simple French bonus: "cherche/joue/mets X sur youtube"
    (re.compile(r"^(?:cherche|joue|mets|trouve)(?:\s+moi)?\s+(.+?)\s+sur\s+youtube$", _IC), "video"),
]
SET_CHOICE_RE = re.compile(r"^(?:set|make|use)\s+(?:this|that|it)\s+(?:(?:as|for)\s+)?(?:my|the)\s+(welcome.?home|morning)\s+(?:song|music|video|greeting)$", _IC)

def _yt_norm(text):
    """Strip the greeting/politeness prefix and trailing punctuation, keeping the rest of the text's own casing."""
    raw = re.sub(r"\s+", " ", str(text or "").strip())
    m = musicwords._PRE.match(raw.lower())
    if m: raw = raw[m.end():]
    raw = re.sub(r"[\s.!?,]+$", "", raw)
    return re.sub(r",?\s+please$", "", raw, flags=_IC).strip()

def exact_youtube(text):
    """Regex-only, no model: "play X on YouTube", "search YouTube and play X", "set this as my welcome home
    song". Checked before the music regex so "play X on youtube" can't be swallowed by the generic "play X"
    music rule (which would search Navidrome for "X on youtube")."""
    t = _yt_norm(text)
    if not t: return None
    m = SET_CHOICE_RE.fullmatch(t)
    if m:
        key = "welcome_home" if m.group(1).lower().startswith("welcome") else "morning_greeting"
        return "exact", {"target": "ytbrowse", "cmd": "set_choice", "key": key}
    for rx, kind in YT_PLAY_RULES:
        m = rx.fullmatch(t)
        if m:
            q = m.group(1).strip(" ?.!")
            if q: return "exact", {"target": "ytbrowse", "cmd": "play_search", "kind": kind, "query": q}
    return None

# ---------------- confidence-gated clarifying question (no model answer we trust, but it still looks like a request) ----------------
_NAME_ALT = "|".join(re.escape(n) for n in persona.all_names())   # e.g. "Karu|Flick" -- set once at import; a
                                                                   # rename needs a taskd-api restart to pick up
LOOKS_LIKE_REQUEST = re.compile(rf"^(?:hey\s+(?:{_NAME_ALT})[,]?\s+)?(?:(?:can|could|would|will)\s+you\b|please\b|play\b|open\b|search\w*\b|"
                                r"look\w*\b|show\s+me\b|find\b|put\s+on\b|let'?s\b|i\s+want\b|i'd\s+like\b)", re.I)
_DROP_PREFIX = re.compile(r"^(?:(?:can|could|would|will)\s+you\s+|please\s+|i\s+want(?:\s+you)?\s+to\s+|i'd\s+like\s+(?:you\s+)?to\s+|let'?s\s+)*"
                          r"(?:play|open|search(?:\s+on)?|look\s*(?:up)?|find(?:\s+me)?|google|show\s+me|put\s+on)\s+"
                          r"(?:(?:on\s+)?(?:the\s+)?(?:internet|web|online|youtube)\s+for\s+|for\s+)?", re.I)

def rough_topic(text):
    """A rough "what they were asking about", for a clarifying question -- doesn't need to be exact."""
    t = _DROP_PREFIX.sub("", text.strip(), count=1).strip(" ?.!")
    return (t or text.strip(" ?.!"))[:60]

def clarify_search(text):
    topic = rough_topic(text)
    return "clarify", {"target": "say", "say": f'Do you want me to search YouTube or the web for "{topic}"?',
                       "buttons": [{"label": "Search YouTube", "value": f"search youtube for {topic}"},
                                   {"label": "Search the web", "value": f"look up {topic} on the web"}]}

# ---------------- LLM parser ----------------
SYSTEM = """You turn one message into a command for a home assistant with a music player, a screen that shows recipes, web pages and YouTube, and a YouTube browser that can play a video or playlist on the dashboard. Reply with JSON only.
Actions:
- Music (library you already have): play_music, shuffle, pause, resume, next, previous, volume_set, volume_up, volume_down, what_playing.
- recipe: the user wants a recipe or wants to cook or bake a dish. query = the dish only. site = the recipe website if the user names one, else "".
- web_search: look something up on the web (includes "look on the internet for X", "google X"). query = what to search for.
- youtube: the user wants to watch a tutorial/how-to video shown on the dashboard screen. query = what to search on YouTube.
- youtube_play: the user wants a specific song/video/playlist PLAYED on the dashboard's YouTube player (e.g. "play X on YouTube", "search YouTube and play X", "find me a YouTube playlist of X"). query = the title/artist/topic. kind = "video" (default) or "playlist" if they said playlist/mix.
- youtube_set_welcome / youtube_set_morning: the user wants the video/playlist just played or found set as the "welcome home" or "morning" song (e.g. "set this as my welcome home song").
- open_result: open item number "index" (1 = the first) from the list on the screen. open_url: open a website; query = its address.
- next_step, prev_step, read_ingredients, read_steps: about the recipe on the screen. close: close the screen. back: go back.
- weather: the user asks about the weather, temperature or forecast.
- family_location: the user asks where someone in the household is, or whether they're home. query = that person's name, or "" for "everyone"/"the family".
Rules:
- Each message starts with [screen: ...], what the screen shows now (none, results, recipe, page or video).
- Act only on a direct request to the assistant to do something now. Talking about things, opinions, general questions, or things that happened in the past: "none". If unsure: "none".
- Someone describing their own situation ("I need to find my keys", "I can't find the remote") is talking, not asking you: "none".
- A recipe request is "recipe" even when the user says search, look up or find. A video request is "youtube" (watch/tutorial) or "youtube_play" (play it) even when the user says search or find.
- "search/look up/google X" with no mention of video, YouTube, watching or a recipe is "web_search", not "none".
- A statement or complaint about the past ("was", "were", "yesterday", "last night") is never a command.
- "play X" is music (play_music) unless the user says YouTube, video or watch, or asks to play a video/playlist by name.
- query: only the dish, artist, song, album, genre or search words exactly as the user said them, without filler words ("some", "please", "tonight", "while I cook"). Never invent or correct names. Empty string if there is none.
- For a music mood or activity (relaxing, party, focus), set query to the closest genre from this library: {genres}. If none fits, use action "shuffle" with an empty query.
- Add "site" only for a named recipe website, "value" only for volume_set (0-100), "index" only for open_result, "kind" only for youtube_play.
- "confidence": "high" if you're sure which action and query; "low" if you picked an action but aren't sure, or the query is vague. Use "low" rather than inventing detail."""

def _shots():
    mellow = next((g for g in ("Ambient", "Chillout", "Chill", "Lounge", "Jazz", "Classical", "Trip-Hop", "Folk", "Acoustic", "Blues")
                   if g in genres()), None)
    def ex(u, a, q="", site="", value=None, index=None, screen="none", kind=None, confidence="high"):
        out = {"action": a, "query": q, "confidence": confidence}
        if site: out["site"] = site
        if value is not None: out["value"] = value
        if index is not None: out["index"] = index
        if kind: out["kind"] = kind
        return (f"[screen: {screen}] {u}", out)
    shots = [ex("Can you play some music, please? I would imagine some red hot chili peppers.", "play_music", "red hot chili peppers"),
             ex("put on something mellow for reading", "play_music", mellow) if mellow else ex("put on something mellow for reading", "shuffle"),
             ex("could we have a little Miles Davis while we eat", "play_music", "Miles Davis"),
             ex("ugh, not this song again, skip it", "next"),
             ex("can you turn it up, I can't hear it", "volume_up"),
             ex("the neighbours' music was so loud last night", "none"),
             ex("I listened to Radiohead all day yesterday", "none"),
             ex("any chance you could get me a good quiche lorraine recipe from 750g?", "recipe", "quiche lorraine", "750g"),
             ex("we're having friends over, I'd love to bake a lemon tart", "recipe", "lemon tart"),
             ex("how do you change a bike tyre, show me a video", "youtube", "change a bike tyre"),
             ex("can you look on the internet for the opening hours of the Louvre", "web_search", "Louvre opening hours"),
             ex("can you look on internet for the drums of liberation", "web_search", "drums of liberation", confidence="low"),
             ex("Can you search on YouTube and play Drums of Liberation?", "youtube_play", "Drums of Liberation", kind="video"),
             ex("play some lofi hip hop on youtube", "youtube_play", "lofi hip hop", kind="video"),
             ex("find me a youtube playlist of 90s hip hop", "youtube_play", "90s hip hop", kind="playlist"),
             ex("set this as my welcome home song", "youtube_set_welcome"),
             ex("make this the morning song", "youtube_set_morning"),
             ex("let's see the third one", "open_result", index=3, screen="results"),
             ex("ok what do I do after that?", "next_step", screen="recipe"),
             ex("what do I need to buy for this?", "read_ingredients", screen="recipe"),
             ex("actually, show me a video about knitting a scarf", "youtube", "knitting a scarf", screen="results"),
             ex("ok now let's make a pumpkin soup", "recipe", "pumpkin soup", screen="recipe"),
             ex("can you tell me how a dishwasher works?", "none", screen="page"),
             ex("I have to look for my glasses before we leave", "none"),
             ex("could you look up how long to boil an egg, I want a recipe", "recipe", "boiled egg"),
             ex("I made an amazing risotto last week", "none"),
             ex("what's your favourite thing to cook?", "none"),
             ex("my sister posts cooking videos", "none"),
             ex("I wonder what the temperature is outside right now", "weather"),
             ex("do you think it'll rain later?", "weather"),
             ex(f"any idea where {config.PARTNER} went?", "family_location", config.PARTNER),
             ex("is everyone home yet?", "family_location")]
    out = []
    for u, a in shots:
        out += [{"role": "user", "content": u}, {"role": "assistant", "content": json.dumps(a)}]
    return out

def _ollama(messages, schema, timeout=ROUTER_TIMEOUT, model=None):
    model = model or (brain.MODEL if BRAIN else ROUTER_MODEL)
    body = {"model": model, "messages": messages, "stream": False, "think": False,
            "keep_alive": ROUTER_KEEP_ALIVE, "format": schema, "options": {"temperature": 0, "num_predict": 100}}
    r = brain.other(body, timeout) if model == brain.MODEL else httpx.post(OLLAMA + "/api/chat", timeout=timeout, json=body).json()
    if "message" not in r: raise RuntimeError(str(r.get("error", r))[:200])
    return json.loads(r["message"]["content"])

def _number(v):
    return v if isinstance(v, (int, float)) and not isinstance(v, bool) else None

def _history_messages(history):
    """The last few real chat turns (user/assistant only -- never the silent action-memory notes), so "play it",
    "the second one" and similar references can be resolved. `history` is [{"role", "content"}, ...], oldest first."""
    out = []
    for m in (history or [])[-4:]:
        if m.get("role") in ("user", "assistant") and m.get("content"):
            out.append({"role": m["role"], "content": str(m["content"])[:300]})
    return out

def _llm_parse_once(text, screen=None, history=None, timeout=None):
    screen = screen or nav.state()["mode"]
    msgs = ([{"role": "system", "content": SYSTEM.format(genres=", ".join(genres()) or "(unknown)")}] + _shots()
            + _history_messages(history) + [{"role": "user", "content": f"[screen: {screen}] {text}"}])
    d = _ollama(msgs, SCHEMA, timeout=timeout or ROUTER_TIMEOUT)
    return {"action": d.get("action") if d.get("action") in ACTIONS else "none",
            "query": str(d.get("query") or "").strip()[:80], "site": str(d.get("site") or "").strip()[:40],
            "value": _number(d.get("value")), "index": _number(d.get("index")),
            "kind": d.get("kind") if d.get("kind") in ("video", "playlist") else "video",
            "confidence": d.get("confidence") if d.get("confidence") in ("high", "low") else "low"}

def llm_parse(text, screen=None, history=None):
    """One retry at a longer timeout on the FIRST timeout only -- see ROUTER_COLD_TIMEOUT: a cold prompt cache
    (not an overloaded model) is overwhelmingly the common cause, and warm calls finish in ~2.3s, so this
    almost always recovers with a real answer instead of decide() falling back to a generic, often-wrong
    clarifying question. A second timeout propagates normally (genuinely overloaded/stuck)."""
    try:
        return _llm_parse_once(text, screen, history)
    except httpx.TimeoutException:
        return _llm_parse_once(text, screen, history, timeout=ROUTER_COLD_TIMEOUT)

COOK_VERBS = {"make", "cook", "bake", "prepare"}

def llm_dish(text):
    """Is this a request for a recipe / to cook a dish now? -> the dish name, or "" (statements, opinions, other things)."""
    shots = []
    for u, d in [("could you pull up a recipe for beef bourguignon", "beef bourguignon"), ("I'd like to make some fresh pasta", "fresh pasta"),
                 ("we should bake a carrot cake this weekend, find a recipe", "carrot cake"), ("open the paella recipe", "paella"),
                 ("make it a bit louder", ""), ("my mum's recipe for apple pie was amazing", ""), ("I love pizza", ""),
                 ("how long does this recipe take?", ""), ("I didn't make it to the gym today", ""), ("can you make a reminder for 5pm", ""),
                 ("what does recipe mean in chemistry?", ""), ("my neighbour cooks fantastic curries", "")]:
        shots += [{"role": "user", "content": u}, {"role": "assistant", "content": json.dumps({"dish": d})}]
    d = _ollama([{"role": "system", "content": "If the message asks the assistant for a recipe, or says the user wants to cook or bake a dish "
                  "now, reply with that dish name, exactly as the user said it, without filler words. If it only talks about food, "
                  "recipes or someone's cooking, or is about something else, reply with an empty string. Reply with JSON."}] + shots +
                [{"role": "user", "content": text}],
                {"type": "object", "required": ["dish"], "properties": {"dish": {"type": "string"}}})
    return str(d.get("dish") or "").strip()[:80]

def llm_extract(text):
    """Second chance after a failed music search: just the name from the original sentence."""
    shots = []
    for u, q in [("play some queen songs from the eighties", "queen"), ("put on that miles davis album please", "miles davis"),
                 ("I'd love to hear some daft punk while I clean", "daft punk"), ("can you play the song bohemian rhapsody", "bohemian rhapsody")]:
        shots += [{"role": "user", "content": u}, {"role": "assistant", "content": json.dumps({"query": q})}]
    d = _ollama([{"role": "system", "content": "Extract only the name of the artist, band, song, album or genre from the user's music request, "
                  "exactly as written. Leave out everything else: words like songs, tracks, album, band, music, and times, moods or "
                  "activities. If there is no name, return an empty string. Reply with JSON."}] + shots +
                [{"role": "user", "content": text}],
                {"type": "object", "required": ["query"], "properties": {"query": {"type": "string"}}})
    return str(d.get("query") or "").strip()[:80]

# ---------------- routing ----------------
def _words(text):
    return re.sub(r"[^\w' ]+", " ", text.lower().replace("'s ", " ")).split()

def regex_reliable(text, mc):
    """The music regex wins only for short, single-clause commands with a clean query, and no video/recipe words."""
    if len([p for p in re.split(r"[.?!]+", text) if p.strip()]) > 1 or text.count(",") >= 2: return False
    if NAV_WORDS & set(_words(text)): return False
    q = mc.get("query", "")
    return not q or (len(q.split()) <= 6 and not HEDGE.search(q))

def exact_nav(text):
    t = " ".join(_words(text)).removeprefix("please ").removesuffix(" please")
    v = VIDEO_EXACT.get(t) or (VIDEO_CONTEXT.get(t) if nav.state()["mode"] == "video" else None)
    if v: return {"target": "nav", "cmd": v} if v in ("next_video", "prev_video") else {"target": "nav", "cmd": "video_ctl", "query": v}
    if t in NAV_EXACT: return {"target": "nav", "cmd": NAV_EXACT[t]}
    if t in NAV_CONTEXT:
        mode = nav.state()["mode"]
        if mode == "recipe" or (mode != "none" and NAV_CONTEXT[t] == "back"):
            return {"target": "nav", "cmd": NAV_CONTEXT[t]}
    return None

NEW_REQUEST = {"recipe", "web_search", "youtube", "open_url"} | set(MUSIC_ACTIONS)
VIDEO_WORDS = {"video", "videos", "youtube", "watch", "clip", "clips", "tutorial"}
RECIPE_WORDS = {"recipe", "recipes", "recette", "recettes"}
ORDINALS = {"first", "second", "third", "fourth", "fifth", "sixth", "seventh", "eighth", "last", "number", "one", "two", "three",
            "four", "five", "six", "seven", "eight", "1", "2", "3", "4", "5", "6", "7", "8", "1st", "2nd", "3rd", "4th", "5th", "top"}
# a screen action also needs one of its own words in the sentence (the model is eager when something is on screen)
NEEDS_WORD = {"next_step": {"next", "step", "then", "after", "continue", "done", "finished"},
              "prev_step": {"previous", "back", "step", "before", "again", "repeat"},
              "read_steps": {"step", "steps", "read", "instructions", "method"},
              "read_ingredients": {"ingredient", "ingredients", "need", "buy", "shopping"},
              "close": {"close", "exit", "quit", "hide", "stop", "done", "finished", "enough", "dismiss"},
              "back": {"back", "return", "previous"},
              "web_search": {"search", "google", "look", "lookup", "find", "web", "online", "internet", "browse"},
              "open_url": {"website", "site", "dot", "com", "org", "net", "fr"}}
NEEDS_SCREEN = {"open_result": ("results", "video", "recipe"),   # recipe: its "other recipes" row "next_step": ("recipe",), "prev_step": ("recipe",), "read_ingredients": ("recipe",),
                "read_steps": ("recipe",), "close": ("results", "recipe", "page", "video"), "back": ("results", "recipe", "page", "video")}

def correct(text, p):
    """Cheap checks on the model's answer: word sets and the current screen, no patterns."""
    words, a, q = set(_words(text)), p["action"], p["query"]
    if a == "open_url" and not q and p["index"] is not None: a = "open_result"
    if a in ("web_search", "open_url") and words & RECIPE_WORDS and not words & VIDEO_WORDS:
        a = "recipe"; q = " ".join(w for w in re.split(r"[^\w']+", q) if "." not in w)   # e.g. an invented "site.com/pancake-recipe"
    if a in ("web_search", "recipe") and words & VIDEO_WORDS: a = "youtube"
    elif a == "web_search" and words & RECIPE_WORDS: a = "recipe"
    if a in NEEDS_SCREEN and nav.state()["mode"] not in NEEDS_SCREEN[a]: a = "none"   # e.g. "close" with nothing open
    if a == "open_result" and not words & ORDINALS: a = "none"                          # a new request while a list is showing
    if a in NEEDS_WORD and not words & NEEDS_WORD[a] and not (a == "open_url" and "." in text): a = "none"
    if a == "open_url":   # only an address the user actually said, never one the model wrote
        said = [w.strip(".,!?;:()'\"").lower() for w in text.split()]
        said = [w for w in said if "." in w and w.replace(".", "").replace("-", "").replace("/", "").replace(":", "").isalnum()]
        if not said: a = "none"
        else: q = said[0]
    if a == "recipe":   # the model sometimes leaves "recipe" or the site name in the query
        _, named = nav.split_site(text)
        site = nav.site_domain(p.get("site", "")) or named
        drop = RECIPE_WORDS | {"com", "org", "net", "fr", "www"} | ({site.split(".")[0]} if site else set())
        q = " ".join(w for w in q.split() if w.lower() not in drop and not (site and nav.site_domain(w.lower()) == site)) or q
        return {**p, "action": a, "query": q, "site": site or ""}
    return {**p, "action": a}

def _to_command(p):
    a, q, v, i = p["action"], p["query"], p["value"], p["index"]
    if a in NAV_ACTIONS:
        if a in ("recipe", "web_search", "youtube") and not q: return None
        if a == "open_result":
            if i is None or not 1 <= int(i) <= 20: return None
            return {"target": "nav", "cmd": "open_result", "index": int(i) - 1}
        if a == "open_url":
            if not q: return None
            return {"target": "nav", "cmd": "open_url", "url": q if q.startswith(("http://", "https://")) else "https://" + q.strip("/")}
        cmd = {"web_search": "search_web", "youtube": "video"}.get(a, a)
        out = {"target": "nav", "cmd": cmd}
        if q: out["query"] = q
        if a == "recipe" and p.get("site"): out["site"] = p["site"] if "." in p["site"] else nav.site_domain(p["site"])
        return out
    if a == "youtube_play":
        if not q: return None
        return {"target": "ytbrowse", "cmd": "play_search", "kind": p.get("kind") or "video", "query": q}
    if a in ("youtube_set_welcome", "youtube_set_morning"):
        return {"target": "ytbrowse", "cmd": "set_choice", "key": "welcome_home" if a == "youtube_set_welcome" else "morning_greeting"}
    if a == "weather": return {"target": "say", "say": weather_answer()}
    if a == "family_location":
        # only a SPECIFIC, recognized name answers here -- "everyone" is handled exclusively by the exact-phrase/
        # regex fast path in decide() (FAMILY_EVERYONE/FAMILY_WHO_RE), before the router model is ever asked.
        # The router sometimes misclassifies an unrelated question ("where is my phone") as family_location
        # with an empty query; answering "everyone" as a fallback there would be an actively wrong guess, not
        # just an unhelpful one, so an empty or unrecognized query returns no command instead.
        if not q: return None
        ans = family_location_sentence(q)
        return {"target": "say", "say": ans} if ans else None
    if a == "play_music": return {"cmd": "play", "query": q, "genre_first": _is_genre(q)} if q else {"cmd": "playany"}
    if a == "shuffle": return {"cmd": "shuffle", "query": q, "genre_first": True}
    if a == "volume_set" and v is not None: return {"cmd": "volume", "value": max(0, min(100, int(v)))}
    return {"pause": {"cmd": "pause"}, "resume": {"cmd": "resume"}, "next": {"cmd": "next"}, "previous": {"cmd": "prev"},
            "volume_up": {"cmd": "volume", "delta": 15}, "volume_down": {"cmd": "volume", "delta": -15},
            "what_playing": {"cmd": "now"}}.get(a)

def decide(text, history=None, mems=(), on_text=None, fast_only=False):
    """-> (route, command or None). Does not execute anything. on_text: a chat reply as it's written (brain.call).
    fast_only: only the instant, code-only steps; ("brain-pending", None) where a model would be needed."""
    if not text or len(text) > 400: return "skip", None
    p = screen.pending(text) or libvoice.pending(text)   # a spoken "yes"/"no", "call it ...", or the answer to "A or B?"
    if p: return p
    if screen.norm(text) in AUTO_STATUS:         # answered by code from the live automation status
        return "automations", {"target": "say", "say": autobridge.summary_sentence()}
    n = screen.norm(text)
    if n in WEATHER_EXACT or WEATHER_RE.search(n) or (station_question(n) and re.match(
            r"(?:what|whats|what's|how|hows|how's|is|tell|give|check|read)\b", n)):
        return "exact", {"target": "say", "say": features.off_say("weather") or weather_answer(n)}
    if FAMILY_EVERYONE_RE.match(n):
        return "exact", {"target": "say", "say": features.off_say("where") or family_location_sentence()}
    m = FAMILY_WHO_RE.match(n) or FAMILY_HOME_RE.match(n)
    if m:
        ans = features.off_say("where") or family_location_sentence(m.group(1))
        if ans: return "exact", {"target": "say", "say": ans}   # an unrecognized name (e.g. "where is my phone") falls through
    lx = libvoice.exact(text)                    # "play the playlist X", "add this song to Y", ... (before the music regex)
    if lx: return lx
    yx = exact_youtube(text)                     # "play X on youtube", "set this as my welcome home song"
    if yx: return yx
    if PREFILTER.search(text):
        ex = exact_nav(text)
        if ex: return "exact", ex
    import jobs
    if (jx := jobs.parse(text)): return "exact", jx   # "job note for Nora: ...", "I'm at Nora's", "my hours this week"
    if (mx := brain.memory_command(text)): return "exact", mx   # "remember that ...", "what do you remember?", "forget that ..."
    kx = reminders.parse(text)                   # "I made kombucha", "when is the kombucha ready"
    if kx: return "exact", {"target": "reminder", "action": kx[0], "key": kx[1]}
    ax = agenda.parse(text)                      # "add dentist tuesday 3pm to the calendar", "what's on tomorrow"
    if ax: return "exact", {"target": "agenda", **ax}
    rx = musicwords.parse(text)
    if rx and regex_reliable(text, rx): return "regex", rx
    u = screen.exact(text)                       # whatever the dashboard offers right now (exact phrases)
    if u: return u
    lib_kw = libvoice.keyword_hit(text)
    if BRAIN and fast_only: return "brain-pending", None
    if BRAIN:
        if lib_kw:
            lx = libvoice.llm(text)              # playlists / albums / artists: needs the real library names
            if lx: return lx
        return brain.decide(text, history, mems, on_text)
    ui_kw = screen.keyword_hit(text)
    if not PREFILTER.search(text) and not ui_kw and not lib_kw: return "skip", None
    if lib_kw:
        lx = libvoice.llm(text)                  # playlists / albums / artists, with real genres and artists only
        if lx: return lx
    if ui_kw:
        u = screen.llm(text)                     # only the live action ids, or none
        if u: return u
    if lib_kw and not set(_words(text)) & (VIDEO_WORDS | RECIPE_WORDS | {"search", "google", "look", "web", "online"}):
        return "none", None                      # talk about albums/playlists/artists: chat, not a guessed music command
    # a fast (~20ms) embedding check for confident plain-chat/noise, to skip the ~2-20s router LLM
    # call below entirely -- see classify.py. Never overrides a real command: any other result
    # (low confidence, or a music/weather/etc category) falls through to llm_parse exactly as before.
    if classify.should_skip_llm(text):
        return "none", None
    try:
        raw = llm_parse(text, history=history); p = correct(text, raw)
        if nav.state()["mode"] != "none" and raw["action"] != "none" and (p["action"] == "none" or p["action"] in NEW_REQUEST):
            # with something on screen the model is too eager: when the answer doesn't fit the screen, or is a new
            # request (where the screen doesn't matter), ask again as if the screen were empty
            p = correct(text, llm_parse(text, screen="none", history=history))
        words = set(_words(text))
        if (words & RECIPE_WORDS or words & COOK_VERBS) and not words & VIDEO_WORDS and p["action"] in ("none", "web_search", "open_url"):
            # "can you open a lasagna recipe", "I want to make crepes": a dedicated yes/no-plus-dish question decides
            d = llm_dish(text)
            if d: p = correct(text, {**p, "action": "recipe", "query": d, "index": None})
        mc = _to_command(p)
        if p["action"] == "weather": mc = {"target": "say", "say": weather_answer(text)}   # the station, if asked about home
        if not mc:
            if p["confidence"] == "low" and LOOKS_LIKE_REQUEST.match(text.strip()):
                return clarify_search(text)      # unsure, but it still reads like a request: ask, don't guess "none"
            return "none", None
        # the route string carries the model's own confidence for telemetry (see handle()); mc itself stays exactly
        # what _to_command() built (nav.command(**kw) and music.command(**mc) spread it as kwargs, so it must never
        # gain extra keys).
        return ("llm-low" if p["confidence"] == "low" else "llm"), mc
    except httpx.TimeoutException:
        return clarify_search(text) if LOOKS_LIKE_REQUEST.match(text.strip()) else ("llm-timeout", None)
    except Exception:
        return ("regex-fallback", rx) if rx else ("llm-error", None)

def _yt_say(kind, title, is_set=False, key=None):
    if is_set:
        return f"Set \"{title}\" as the {'welcome home' if key == 'welcome_home' else 'morning'} song."
    return f"Playing {'the playlist ' if kind == 'playlist' else ''}\"{title}\" on YouTube."

def _run_ytbrowse(mc):
    cmd = mc["cmd"]
    if cmd == "play_search":
        try:
            results = ytbrowse.search_playlists(mc["query"], 1) if mc["kind"] == "playlist" else ytbrowse.search_videos(mc["query"], 1)
        except ytbrowse.YTError as e:
            return f"Sorry, YouTube search isn't working right now ({e}).", mc
        if not results:
            return f'I found nothing on YouTube for "{mc["query"]}".', mc
        top = results[0]
        vid, pid = (None, top["id"]) if mc["kind"] == "playlist" else (top["id"], None)
        inbox.push("youtube", {"cmd": "play", "video_id": vid, "playlist_id": pid})
        _last_youtube.update(video_id=vid, playlist_id=pid, title=top["title"])
        return _yt_say(mc["kind"], top["title"]), {**mc, "title": top["title"]}
    if cmd == "set_choice":
        if not _last_youtube.get("video_id") and not _last_youtube.get("playlist_id"):
            return "Play something from YouTube first, then tell me to set it as the song.", mc
        try:
            e = ytbrowse.set_choice(mc["key"], _last_youtube.get("video_id"), _last_youtube.get("playlist_id"), _last_youtube.get("title", ""))
        except ytbrowse.YTError as e2:
            return f"Sorry, I couldn't save that ({e2}).", mc
        return _yt_say(None, e["title"] or "it", is_set=True, key=mc["key"]), {**mc, "title": e["title"]}
    return None, mc

def _run(text, mc):
    if mc.get("target") == "ui":
        inbox.push("ui", {"action": mc["action"], "args": mc.get("args") or {}})
        return mc["say"], mc
    if mc.get("target") == "say":
        return mc["say"], mc
    if (off := features.gate(mc)): return off, {"target": "say", "say": off}   # switched off in "What Karu can do"
    if mc.get("target") == "jobs":
        import jobs
        return jobs.run(mc, "voice"), mc
    if mc.get("target") == "memory":
        return brain.memory_run(mc), mc
    if mc.get("target") == "reminder":
        return reminders.run(mc["action"], mc["key"], "voice"), mc
    if mc.get("target") == "agenda":
        if mc["action"] == "show": inbox.push("ui", {"action": "calendar.show", "args": {}})   # the month view on the dashboard
        return agenda.run(mc, "voice"), mc
    if mc.get("target") == "ytbrowse":
        return _run_ytbrowse(mc)
    if mc.get("target") == "lib":
        try: return libvoice.execute(mc), mc
        except HTTPException as e: return f"Sorry, I couldn't do that: {e.detail}.", mc
        except music.NavidromeError as e: return f"Sorry, the music server isn't working right now ({e}).", mc
    if mc.get("target") == "nav":
        kw = {k: v for k, v in mc.items() if k != "target"}
        try:
            return nav.command(**kw), mc
        except nav.FetchError as e:
            return f"Sorry, I couldn't do that: {e}.", mc
    say = music.command(**mc)
    if say.startswith(music.NOT_FOUND) and mc.get("query"):        # one retry with a cleaner query
        try: q2 = llm_extract(text)
        except Exception: q2 = ""
        if q2 and music._norm(q2) != music._norm(mc["query"]):
            mc = {**mc, "query": q2, "genre_first": mc.get("genre_first") or _is_genre(q2)}
            say = music.command(**mc)
    return say, mc

def _action_note(route, mc, say):
    """A short record of what just happened, for the chat model's memory (api.py folds it into the system
    prompt as plain fact, never as a conversation turn -- a small model shown bracket-tagged text as if it were
    a chat message tends to just echo the same bracketed style back instead of responding to it naturally)."""
    if route in ("clarify",) or not mc: return None
    target = mc.get("target")
    if target == "ytbrowse":
        if mc["cmd"] == "play_search":
            return (f"Just played {mc.get('title', mc['query'])} on YouTube." if "title" in mc
                    else f"Tried to play \"{mc['query']}\" on YouTube, but: {say}")
        if mc["cmd"] == "set_choice":
            label = "welcome home" if mc["key"] == "welcome_home" else "morning"
            return (f"Just set the {label} song to {mc.get('title', '?')}." if "title" in mc else f"Couldn't set the {label} song: {say}")
    if target == "nav":
        cmd = mc.get("cmd")
        if cmd == "recipe": return f"Just {say[0].lower()}{say[1:]}" if not say.lower().startswith(("sorry", "i couldn't", "i found no")) else f"Tried to open a recipe, but: {say}"
        if cmd in ("search_web", "video"): return f"Just searched {'the web' if cmd == 'search_web' else 'YouTube'} for \"{mc.get('query', '')}\": {say}"
        if cmd == "open_url": return f"Just {say[0].lower()}{say[1:]}"
    if target is None and say and mc.get("cmd") in ("play", "shuffle", "playany"):
        return f"Just started playing music: {say}"
    return None

ROUTE_CONFIDENCE = {"brain": "high", "brain-text": "high", "exact": "high", "regex": "high", "automations": "high", "llm": "high", "llm-low": "low", "clarify": "low"}

_last = threading.local()

def last_streamed():
    """Whether the latest handle() call in this thread already passed its whole say to on_text."""
    return getattr(_last, "streamed", False)

def last_route():
    """The route of the latest handle() call in this thread (api.py: "brain-chat" means say is a chat reply)."""
    return getattr(_last, "route", None)

# a few words to say while a turn takes a while ("Let me look that up."), at most one a turn; spoken from a cached clip
SLOW_THINK_S = 3.5   # the brain still deciding (a cold cache, a long message); a chat reply takes ~2.5-3 s, no filler for that
SLOW_RUN_S = 0.8     # a command still running (a web search, YouTube, the music server)
FILLERS = {"think": ["Hmm, one moment.", "Let me think.", "Hmm, let me see."],
           "search_web": ["Let me look that up.", "Searching now."], "recipe": ["Let me find a recipe.", "Looking for a recipe."],
           "ytbrowse": ["Let me find that.", "Looking on YouTube."], "agenda": ["Let me check the calendar."],
           "suggest": ["Hmm, let me think.", "Let me see."], "": ["One moment.", "Let me check.", "Just a second."]}
ALL_FILLERS = sorted({f for fs in FILLERS.values() for f in fs})


class _Filler:
    """Calls say(words) once, if the turn is still waiting when a timer runs out; cancel() when something is said."""
    def __init__(self, say):
        self.say, self.t, self.done, self.L = say, None, not say, threading.Lock()

    def after(self, s, kind):
        self.cancel()
        with self.L:
            if self.done: return
            import random
            words = random.choice(FILLERS.get(kind) or FILLERS[""])
            self.t = threading.Timer(s, self._fire, (words,)); self.t.daemon = True; self.t.start()

    def _fire(self, words):
        with self.L:
            if self.done: return
            self.done = True
        try: self.say(words)
        except Exception: pass

    def cancel(self, for_good=False):
        with self.L:
            if self.t: self.t.cancel(); self.t = None
            if for_good: self.done = True


def _filler_kind(mc):
    return mc.get("cmd") if mc.get("cmd") in ("search_web", "recipe") else mc.get("target") if mc.get("target") in ("ytbrowse", "agenda") else ""


# ---------------- the split: Karu talks and Karu acts, at the same time ----------------
# With the reply streamed (on_text), what isn't an instant command goes two ways at once: the talker (converse.py)
# answers straight away, and the doer (the router and the commands) works out whether there's anything to do, does it,
# and its result is said after the talker's words -- or, if it takes longer than DOER_WAIT_S, comes later by on_late.
# Before  every turn waited ~1 s for the router to say "command or chat", and a slow action (a recipe, 38 s)
# held up the conversation; the router's snap choices also turned remarks into commands ("this song is quite nice"
# played a song); the doer sees the same message but the talker has already answered it as a remark.
DOER_WAIT_S = 8.0


PHONE_PLAY = {"play", "playany", "shuffle"}


def _on_phone(mc):
    """A music command asked on the phone -> (say, action) that plays it there (hub.play_on_phone), or None."""
    import hub
    if mc.get("cmd") in PHONE_PLAY:
        return hub.play_on_phone(mc.get("query") or "")
    if mc.get("target") == "lib" and mc.get("op") == "play" and str(mc.get("cmd") or "").startswith("play_"):
        try:
            label, songs = music._songs_of(mc["cmd"][5:], mc.get("id"))
        except Exception:
            return None
        if mc.get("shuffle"): songs = random.sample(songs, len(songs))
        if not songs: return f"{label} has no songs.", None
        return f"Playing {label} on your phone.", {"type": "play", "label": label, "tracks": [music.song_item(s) for s in songs[:100]]}
    return None


PHONE_MEDIA = {"pause": "pause", "stop": "pause", "resume": "play", "next": "next", "prev": "previous"}


def _phone_ctl(text, mc, media=""):
    """Asked on the phone: music controls and YouTube are the phone's (its player, its YouTube app), not the house's
    -> (say, action), or None. (the owner: "swap to the next" while YouTube played on the phone skipped the
    house's song; "play a video" opened YouTube on the dashboard.)"""
    import phone
    if not mc: return None
    cmd = PHONE_MEDIA.get(mc.get("cmd"))
    if mc.get("cmd") == "volume" and (mc.get("delta") or 0): cmd = "louder" if mc["delta"] > 0 else "quieter"
    if cmd and not mc.get("target"): return phone.media_action(cmd, text, media)
    if mc.get("target") == "ytbrowse" and mc.get("cmd") == "play_search" and not phone.HOUSE_RE.search(text):
        return phone.youtube_action(mc.get("query") or "")
    return None


AGREE_RE = re.compile(r"^(?:oh,? |well,? |ok(?:ay)?,? |yeah,? |yes,? )*(?:yes|yeah|yep|yup|sure|ok(?:ay)?|perfect|great|good idea|sounds (?:good|great|perfect)|"
                      r"let'?s (?:do|try) (?:it|that)|do (?:it|that)|go (?:ahead|for it)|please(?: do)?|why not|that one|exactly)"
                      r"(?:,? (?:please|thanks|thank you|karu|do (?:it|that)|go ahead|let'?s do (?:it|that)|that'?s (?:good|great|perfect)))*[.!]*$", re.I)
OFFER_RE = re.compile(r"\b(?:how about|what about|maybe|want me to|shall i|should i|i could|i can|would you like|let me|i'?ll)\b", re.I)


def _agreed(text, history):
    """"Yeah, perfect." to the talker's own "How about some instrumental music?": for the doer, what it agreed to
    (it heard only "Yeah, perfect." and did nothing; the owner). Else text."""
    if not AGREE_RE.match(text.strip()) or not history: return text
    last = next((h.get("content") or "" for h in reversed(history) if h.get("role") == "assistant"), "")
    if not OFFER_RE.search(last): return text
    return "Yes, do what you suggested: " + last.replace(CUT_MARK, "")[:300]


CUT_MARK = "\u2026 [cut off]"


def _doer(text, history, mems, stop, where=None, media=""):
    """-> (route, say, buttons, note, action) for something to do, or None: plain chat, the talker's alone.
    where: "phone" when asked on the phone app: music plays there (action: what the app does); media: what the
    phone is playing ("playing:YouTube")."""
    if where == "phone":
        import phone
        if (c := phone.video_cmd(text)) and (r := phone.media_action(c, text, media)) and r[1]: return "phone", r[0], [], None, r[1]
    import agenda
    if (cmd := agenda.loose_add(text)):   # "... today I want you to add that we're going to the village": the calendar
        if stop is not None and stop.is_set(): return None
        if where == "phone":
            import phone
            c = phone.db()
            try: r = phone._calendar(c, cmd)
            finally: c.close()
            if r: return "calendar", r[0], [], None, r[1]
        else:
            say, mc = _run(cmd, {"target": "agenda", **agenda.parse(cmd)})
            if say: return "calendar", say, [], _action_note("calendar", mc, say), None
    brain.STOP.ev = stop   # (cut off: the brain's call stops too, and frees its slot for the next turn)
    try: route, mc = decide(_agreed(text, history), history, mems)
    finally: brain.STOP.ev = None
    if stop is not None and stop.is_set(): return None
    if mc and (off := features.gate(mc)): return route, off, [], None, None   # switched off in "What Karu can do"
    # the router's own words: the talker has spoken. A tool's result is a "say" too ("Added zebra to the shopping list.",
    # the weather): done already, so it's said, not "I didn't catch what to do there" 
    if mc and mc.get("target") == "say" and route not in ("clarify", "brain", "brain-text"): return None
    if where == "phone" and (r := _phone_ctl(text, mc, media)):
        if not r[1]: return None   # ("Nothing is playing on your phone." after a remark: not worth saying)
        return route, r[0], [], None, r[1]
    if where == "phone" and mc and (mc.get("cmd") in PHONE_PLAY or mc.get("target") == "lib"):
        if mc.get("cmd") == "playany":
            say, b = clarify.music("phone")
            return "clarify", say, b, None, None
        r = _on_phone(mc)
        if r: return route, r[0], [], None, r[1]
    if mc and mc.get("cmd") == "playany" and not music.queued():
        say, b = clarify.music()
        return "clarify", say, b, None, None
    if (d := clarify.vague(text, route, mc)):
        say, b = clarify.suggest(d, text)
        return "clarify", say, b, None, None
    if not mc or route in ("skip", "brain-chat", "brain-none", "brain-error", "brain-claim"): return None
    if stop is not None and stop.is_set(): return None   # (cut off before it began)
    say, mc = _run(text, mc)
    if not say: return None
    return route, say, list(mc.get("buttons") or []) if route == "clarify" else [], _action_note(route, mc, say), None


# the talker's "I'm on it" (or worse, "Here's some music for you"), for when the doer found nothing to do
NOT_DONE = "Hmm, actually I didn't catch what to do there. Could you ask me another way?"

# The talker saying a thing is done, or being done, that only the doer can do -- and it doesn't know what the doer did.
# From the owner's own turns (2026-11-07/08): "Sure, playing sensation and support.", "It's playing now.", "I just checked
# it. It should be coming through now.", "I'll keep the music running", "Marking kombucha on the calendar" -- with no
# music and nothing on the calendar; he waited ("Still can't hear anything."). Such a sentence isn't said: it's held
# until the doer is back, and then only the doer's own result is said, or that nothing was done (_split).
_ACT = (r"play|paus|stopp?|skipp?|swapp?|switch|add|remov|open|clos|send|sett?|mark|putt?|turn|start|queu(?:e)?|sav|delet|chang|keep|"
        r"load|search|look(?: up)?|try|call|text|book|schedul|order|download|adjust|rais|lower|restart|resum|shuffl")
_THING = (r"music|songs?|tracks?|playlists?|mix|videos?|youtube|volume|sound|audio|lists?|calendar|schedule|reminders?|alarms?|timers?|recipes?|"
          r"map|screen|apps?|messages?|photos?|radio|channel|album|queue|request|speakers?|lights?|gps|podcast|"
          r"jazz|folk|rock|reggae|pop|blues|classical|instrumental|chanson|acoustic|electronic")
_TAIL = (r"(?:\b(?:" + _THING + r")\b|\b(?:now|for you|right away|right now)\b|\b(?:it|that|this|them|one)(?: up| on| off| down| back)?\W*$)")
_OK = r"(?:(?:sure|okay|ok|alright|of course|ooh|oh|yes|yeah|right|hmm|hey|sorry(?: about that)?|got it|no problem)\W+)"
CLAIMS_RE = re.compile(
    r"^\W*" + _OK + r"+(?:" + _ACT + r")(?:p|t)?ing\b"                                                       # "Sure, playing sensation and support."
    r"|^\W*" + _OK + r"*(?:now )?(?:" + _ACT + r")(?:p|t)?ing\b(?=.*" + _TAIL + r")"                           # "Swapping to the next video."
    r"|\bI(?:'m| am|'ll| will|'ve| have| was|'d| had)?(?: just| now| already| also| still)* (?:" + _ACT + r")(?:p|t)?(?:e|ed|ing|s)?\b(?=.*" + _TAIL + r")"   # "I'm sending it now."
    r"|\bI(?:'ve| have)? (?:just |already )(?:checked|tried|fixed|looked|found|done|did)\b"                    # "I just checked it."
    r"|\b(?:it|that|this|the (?:" + _THING + r"))(?:'s| is| should be| will be|'ll be)(?: now| already| just)? (?:playing|coming (?:through|up|on)|running|queued|added|set|sent|open|on its way|starting|loading)\b"
    r"|\bhere(?:'s| is| are| comes) (?:some|your|the|a|an) (?:[\w-]+ ){0,3}(?:" + _THING + r")\b", re.I)
# his "I'm on it": fine to say at once, but it too needs a result after it, or "I didn't catch what to do"
ACK_RE = re.compile(r"^\W*(?:(?:sure|okay|ok|alright|of course|ooh|yes)\W+)*(?:coming up|one sec(?:ond)?|on it|right away)\b"
                    r"|\blet me (?:find|get|put|look|grab|add|set|open|play|try|check|switch|turn|change|adjust|see what|see if)\b"
                    r"|\b(?:let'?s see what I (?:can )?find|I'?ll see (?:if|what) I can)\b", re.I)
WAIT_WORDS = "One sec."
# ...and saying what he sees on a phone or a screen, which is nothing ("I see the lentil soup recipe on your phone",
# "I see you're looking at photos of Rex", 2026-11-08: there was no soup and no photo)
SEE_RE = re.compile(r"\bI(?: can| could)?(?: also| clearly| just)? (?:see|notice|spot)\b(?: that)? (?:(?:you|" + config.NAMES_RE + r"|she|he|they)(?:'re| are|'s| is)(?: both| all| just| currently)? (?:looking|watching|on|using|in|browsing|reading|listening|playing|showing)\b"
                    r"|(?:(?:the|a|an|your|(?:" + config.NAMES_RE + r")'?s|some|that|what'?s)\b.{0,60}?)?\b(?:phone|screen|app|photos?|pictures?|recipe|map|video|camera|display)\b)", re.I)
CANT_SEE = "I can't actually see your screen or what's around you, only hear what you tell me."


def _split(text, history, mems, on_text, stop, on_late, t0, where=None, media=""):
    got, ready = {}, threading.Event()
    def doer():
        try: got["r"] = _doer(text, history, mems, stop, where, media)
        except Exception: got["r"] = None
        finally: ready.set()
    users.thread(doer)   # (keeps whose turn it is: memories)
    spoken, held, st = [], [], {"n": 0, "hold": False}
    def piece(p):
        """A sentence of the talker's, said -- unless it claims something only the doer does (held), or to see (set right)."""
        st["n"] += 1
        if st["hold"]: held.append(p); return
        if st["n"] <= 3 and SEE_RE.search(p):   # (the first sentences only: a story may well say "playing")
            st["hold"] = True; held.append(p); spoken.append(CANT_SEE); on_text(CANT_SEE); return
        if st["n"] <= 3 and CLAIMS_RE.search(p):
            st["hold"] = st["claim"] = True; held.append(p)
            if not spoken: spoken.append(WAIT_WORDS); on_text(WAIT_WORDS)   # (not silence while the doer works)
            return
        spoken.append(p); on_text(p)
    import cloud
    by_cloud = cloud.wants(text)   # a real question: Claude answers it (cloud.py), the local talker if that fails
    talk = (by_cloud and cloud.reply(text, history, piece, stop=stop, where=where)) or ""
    if talk: converse.why.failed = ""
    else: by_cloud = False; talk = converse.reply(text, history, piece, stop=stop, where=where)   # the talker, at once
    if held: talk = " ".join(spoken)   # what was said of it: that's what the conversation keeps, not the claim
    ready.wait(DOER_WAIT_S)
    r = got.get("r") if ready.is_set() else None
    if not ready.is_set() and on_late:   # still at it: what it did comes later
        def later():
            ready.wait(300)
            late = got.get("r")
            if late and not (stop is not None and stop.is_set()):
                on_late(late[1], late[2], late[3])
                if late[0] != "clarify": did.log(text, late[1], where=where or "")
        users.thread(later)
    route, buttons, note, action = "brain-chat", [], None, None
    say, failed = talk, getattr(converse.why, "failed", "")
    if stop is not None and stop.is_set() and not r:   # cut off (talked over, a tap, the call ended): not a failure, nothing to say
        _last.streamed, _last.route, _last.action = True, "cut", None
        ms = round((time.time() - t0) * 1000)
        LOG.append({"time": round(t0), "text": text, "route": "split:cut", "result": None, "reply": talk, "ms": ms})
        intent_log.log(text, "split:cut", latency_ms=ms, reply=talk)
        return talk or "… [cut off]", [], None   # (kept in the chat as his, as call.py's mark_cut does: no other model asked)
    if not r and ready.is_set() and (st.get("claim") or any(ACK_RE.search(p) for p in spoken[:3])) and not (stop is not None and stop.is_set()):
        # he said he's on it, and nothing is being done: say so, not leave them waiting ("I'm waiting.")
        r = ("brain-none", NOT_DONE, [], None, None)
    if r:
        route, done, buttons, note, action = r
        on_text(done)
        say = (talk + " " + done).strip()
        if route != "clarify": did.log(text, done, where=where or "")   # (what he did, not what he chatted: the dashboard's "Karu today")
    if not say: say = "Sorry, I lost my words there. Say that again?"; on_text(say)
    else: failed = ""
    _last.streamed, _last.route, _last.action = True, route, action
    ms = round((time.time() - t0) * 1000)
    logged = "split:" + ("cloud" if by_cloud and route == "brain-chat" else route)   # (for the log only: to the app it's a chat reply either way)
    LOG.append({"time": round(t0), "text": text, "route": logged, "result": None, "reply": say, "ms": ms, "failed": failed})
    intent_log.log(text, logged, action=("talker: " + failed) if failed else None,   # (why he lost his words)
                   confidence=ROUTE_CONFIDENCE.get(route), latency_ms=ms, reply=say)
    return say, buttons, note


def last_action():
    """What the phone app should do for the latest handle() in this thread (the split, asked on the phone), or None."""
    return getattr(_last, "action", None)


def handle(text, history=None, mems=(), on_text=None, on_wait=None, chat_note=None, stop=None, on_late=None, where=None, media=""):
    """Live turns first: while one is answered, other prompts on Ollama wait (live.py)."""
    with live.turn():
        return _handle(text, history, mems, on_text, on_wait, chat_note, stop, on_late, where, media)


def _handle(text, history=None, mems=(), on_text=None, on_wait=None, chat_note=None, stop=None, on_late=None, where=None, media=""):
    """-> (say, buttons, note). on_text(piece): a chat reply a sentence at a time as it's written (converse.py, with
    the real conversation: history); whether all of say went that way is last_streamed(). on_wait(words): a filler
    ("Let me look that up.") when the turn is slow. chat_note: the latest action, for the conversation ("played X").
    stop: an Event; set, the chat reply stops being written (call mode, cut off). on_late(say, buttons, note): an
    action's result that came after the turn was over (the split)."""
    t0 = time.time()
    _last.streamed, _last.action = False, None
    fast = None
    if on_text and BRAIN:   # the split: an instant command is done here at once; anything else, talker and doer together
        text = clarify.resolve(text)
        fast = decide(text, history, mems, fast_only=True)
        if fast[0] == "brain-pending": return _split(text, history, mems, on_text, stop, on_late, t0, where, media)
    if where == "phone" and (r := _phone_ctl(text, (fast or decide(text, history, mems, fast_only=True))[1], media)):
        _last.route, _last.action = (fast or ("phone",))[0], r[1]
        LOG.append({"time": round(t0), "text": text, "route": "phone", "result": r[1], "reply": r[0], "ms": round((time.time() - t0) * 1000)})
        intent_log.log(text, "phone", action=(r[1] or {}).get("type"), reply=r[0])
        did.log(text, r[0], where="phone")
        return r[0], [], None
    filler = _Filler(on_wait)
    if on_text:
        first = on_text
        def on_text(piece):   # he's talking already: no filler
            filler.cancel(for_good=True); first(piece)
    filler.after(SLOW_THINK_S, "think")
    if not fast: text = clarify.resolve(text)   # the answer to Karu's "this or that?" is the request it picks
    early = None   # (converse.Early: no longer used here, the split talks instead)
    try:
        route, mc = fast or decide(text, history, mems, on_text)
        if route == "brain-chat" and mc and mc.get("target") == "say" and not on_text:   # typed (Telegram's /ask, the buttons' field): a real question goes to Claude
            import cloud
            if cloud.wants(text) and (c := cloud.reply(text, history)): mc = {"target": "say", "say": c}
        if mc and mc.get("cmd") == "playany" and not music.queued():   # music with nothing named, and none to resume: which?
            filler.cancel(for_good=True)
            say, b = clarify.music()
            route, mc = "clarify", {"target": "say", "say": say, "buttons": b}
        elif (d := clarify.vague(text, route, mc)):   # "I want to cook something": this dish or that one?
            filler.after(SLOW_RUN_S, "suggest")
            say, b = clarify.suggest(d, text)
            route, mc = "clarify", {"target": "say", "say": say, "buttons": b}
        if early and route == "brain-none": mc = {"target": "say", "say": "", "converse": True}   # not a command after all
        if mc and mc.get("converse"):   # plain chat: Karu in conversation, a sentence at a time
            say = (early.take(on_text) if early else converse.reply(text, history, on_text, chat_note)) \
                  or "Sorry, I lost my words there. Say that again?"
            mc = {"target": "say", "say": say, "streamed": bool(on_text) and not say.startswith("Sorry, I lost")}
        elif early: early.cancel()
        if mc and mc.get("target") != "say": filler.after(SLOW_RUN_S, _filler_kind(mc))   # (a "say" is ready already)
        else: filler.cancel(for_good=True)
    except BaseException:
        filler.cancel(for_good=True)
        if early: early.cancel()
        raise
    _last.streamed = route == "brain-chat" and bool((mc or {}).get("streamed"))
    _last.route = route
    buttons = list((mc or {}).get("buttons") or []) if route == "clarify" else []
    if route == "skip": return None, [], None
    say, note = None, None
    try:
        if mc: say, mc = _run(text, mc)
        note = _action_note(route, mc, say) if say else None
    finally:
        filler.cancel(for_good=True)
        ms = round((time.time() - t0) * 1000)
        action = (mc.get("action") or mc.get("cmd")) if isinstance(mc, dict) else None
        LOG.append({"time": round(t0), "text": text, "route": route, "result": mc, "reply": say, "ms": ms})
        intent_log.log(text, route, action=action, confidence=ROUTE_CONFIDENCE.get(route), latency_ms=ms, reply=say)
        if say and route not in ("brain-chat", "clarify", "skip", "none", "llm-chat") and not (mc or {}).get("converse"):
            did.log(text, say, where=where or "")
    return say, buttons, note

@router.get("/intent/debug")
def intent_debug():
    return list(reversed(LOG))
