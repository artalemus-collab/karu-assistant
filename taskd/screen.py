"""Screen control: the assistant (see persona.py) operates whatever the dashboard currently shows, by voice or chat.

The dashboard registers its actions (dashx.js window.UI) and reports them with a code-built context summary to
POST /dash/ui-state whenever they change, plus a 30 s heartbeat. Here: exact phrases first (instant), then -- only
if the sentence has a keyword of an available action -- a small LLM whose answer is limited to the live action ids.
The chosen action goes to the dashboard through /dash/inbox. Lyrics never appear in the context summary.
"""
import re, json, time, threading
from fastapi import APIRouter, HTTPException
import inbox, persona

FRESH_S = 60
PENDING_S = 30
router = APIRouter()
L = threading.Lock()
STATE = {"ts": 0.0, "actions": [], "context": {}}
PENDING = {}            # {"kind": "confirm"|"choose", "ts", ...}

DESCRIBE = {"whats on the screen", "what is on the screen", "whats on screen", "what is on screen", "what are you showing",
            "what are you showing me", "describe the screen", "what am i looking at", "what is the screen showing",
            "whats the screen showing", "what do you show", "whats showing"}
DESCRIBE_KEYWORDS = {"screen", "showing", "display"}
YES = {"yes", "yeah", "yep", "sure", "do it", "ok", "okay", "confirm", "yes please", "go ahead", "yes do it"}
NO = {"no", "nope", "cancel", "dont", "no thanks", "never mind", "stop"}
NUMBERS = {w: i for i, w in enumerate("zero one two three four five six seven eight nine ten eleven twelve".split())}
ORDINALS = {w: i + 1 for i, w in enumerate("first second third fourth fifth sixth seventh eighth ninth tenth".split())}
STOP = {"the", "a", "an", "to", "on", "of", "it", "me", "my", "this", "that", "please", "can", "you", "could", "would", "and", "is",
        "for", "in", "at", "up", "down", "i", "want", "some", "bit", "little"}

def norm(text):
    names = tuple(n.lower() for n in persona.all_names())
    t = re.sub(r"[^\w' ]+", " ", str(text or "").lower().replace("’", "'")).replace("'", "")
    w = t.split()
    while w and w[0] in ("hey", "ok", "okay", "please", "can", "could", "would", "will", "you") + names: w = w[1:]
    while w and w[-1] in ("please", "now", "thanks") + names: w = w[:-1]
    return " ".join(w)

def number(tok):
    if tok.isdigit(): return int(tok)
    m = re.fullmatch(r"(\d+)(st|nd|rd|th)", tok)
    if m: return int(m.group(1))
    return NUMBERS.get(tok) or ORDINALS.get(tok)

# ---------------- manifest ----------------
def fresh():
    return time.time() - STATE["ts"] < FRESH_S

def actions(available=True):
    return [a for a in STATE["actions"] if bool(a.get("available")) == available]

def _clean_action(a):
    if not isinstance(a, dict) or not re.fullmatch(r"[a-z]+\.[a-z0-9_]{1,40}", str(a.get("id", ""))): return None
    s = lambda v, n: str(v or "")[:n]
    args = {}
    for k, v in (a.get("args") or {}).items():
        if not re.fullmatch(r"[a-z_]{1,20}", k) or not isinstance(v, dict): continue
        if v.get("type") == "int":
            args[k] = {"type": "int", "min": int(v.get("min", 0)), "max": int(v.get("max", 100))}
        elif v.get("type") == "enum" and isinstance(v.get("values"), list):
            args[k] = {"type": "enum", "values": [s(x, 30) for x in v["values"][:20]]}
    return {"id": a["id"], "label": s(a.get("label"), 60), "done": s(a.get("done"), 120), "why": s(a.get("why"), 120),
            "available": bool(a.get("available")), "confirm": bool(a.get("confirm")), "args": args,
            "phrases": [x for x in (norm(re.sub(r"\{([a-z_]+)\}", r"zzslot\1zz", str(p))) for p in (a.get("phrases") or [])[:30]) if x],
            "keywords": sorted({norm(k) for k in (a.get("keywords") or [])[:30] if norm(k)})}

@router.post("/dash/ui-state")
def ui_state(body: dict):
    acts = [x for x in (_clean_action(a) for a in (body.get("actions") or [])[:200]) if x]
    ctx = body.get("context") if isinstance(body.get("context"), dict) else {}
    if len(json.dumps(ctx)) > 8000: raise HTTPException(400, "context too large")
    with L: STATE.update(ts=time.time(), actions=acts, context=ctx)
    return {"ok": True, "available": sum(1 for a in acts if a["available"])}

@router.get("/dash/ui-state")
def ui_state_get():
    return {"fresh": fresh(), "age_s": round(time.time() - STATE["ts"], 1), **STATE}

# ---------------- matching ----------------
def match_phrase(t, phrase):
    """phrase may contain {name} slots that take a number ("open result {n}") -> args dict or None."""
    pw, tw = phrase.split(), t.split()
    if len(pw) != len(tw): return None
    args = {}
    for p, w in zip(pw, tw):
        if p.startswith("zzslot") and p.endswith("zz"):   # a {name} slot, kept through norm()
            n = number(w)
            if n is None: return None
            args[p[6:-2]] = n
        elif p != w: return None
    return args

def check_args(a, args):
    """-> (clean args, problem sentence or None)"""
    out = {}
    for k, spec in a["args"].items():
        v = args.get(k)
        if v is None: return None, f"Which {'number' if spec['type'] == 'int' else k}?"
        if spec["type"] == "int":
            try: v = int(v)
            except (TypeError, ValueError): return None, "Which number?"
            if not spec["min"] <= v <= spec["max"]:
                return None, f"There {'is only one' if spec['max'] == 1 else 'are only ' + str(spec['max'])}." if v > spec["max"] else "Which number?"
        elif v not in spec["values"]: return None, f"I can do {', '.join(spec['values'])}."
        out[k] = v
    return out, None

def ui_cmd(a, args, route):
    if a["confirm"]:
        with L: PENDING.clear(); PENDING.update(kind="confirm", ts=time.time(), action=a["id"], args=args)
        return "ui-confirm", {"target": "say", "say": f"Do you want me to {a['label'][0].lower() + a['label'][1:]}? Say yes to confirm."}
    return route, {"target": "ui", "action": a["id"], "args": args, "say": a["done"] or "Done."}

def unavailable(a):
    return {"target": "say", "say": f"I can't {a['label'][0].lower() + a['label'][1:]} right now" + (f": {a['why']}" if a["why"] else ".")}

def pending(text):
    """A spoken yes for a confirm:true action, or the answer to a clarifying question."""
    with L:
        p = dict(PENDING)
        if not p: return None
        if time.time() - p["ts"] > PENDING_S or not fresh(): PENDING.clear(); return None
    t = norm(text)
    if p["kind"] == "confirm":
        with L: PENDING.clear()
        a = next((x for x in actions() if x["id"] == p["action"]), None)
        if t in YES: return ("ui-confirmed", {"target": "ui", "action": a["id"], "args": p["args"], "say": a["done"] or "Done."}) if a else \
                            ("ui-unavailable", {"target": "say", "say": "That isn't possible any more."})
        if t in NO: return "ui-cancelled", {"target": "say", "say": "OK, I won't."}
        return None
    choices = [a for a in actions() if a["id"] in p["choices"]]
    words = set(t.split())
    pick = None
    if words & {"first", "1", "one", "former"}: pick = choices[0] if choices else None
    elif words & {"second", "2", "two", "latter", "other"}: pick = choices[1] if len(choices) > 1 else None
    else:
        hits = [a for a in choices if (set(norm(a["label"]).split()) | set(a["keywords"])) - STOP & words]
        if len(hits) == 1: pick = hits[0]
    with L: PENDING.clear()
    return ui_cmd(pick, p["args"].get(pick["id"], {}), "ui-chosen") if pick else None

def describe():
    """'What's on the screen?' -- built by code from the context summary (never lyrics)."""
    c = STATE["context"] or {}
    if c.get("screen") == "asleep": return "The screen is asleep."
    parts = []
    if c.get("app_open"): parts.append("the assistant app")
    n = c.get("navigator") or {}
    if n.get("mode") == "recipe": parts.append(f"the recipe {n.get('title') or ''}".strip() + (f", step {n['step']} of {n['total']}" if n.get("total") else ""))
    elif n.get("mode") == "results": parts.append(f"{n.get('count', 'some')} search results" + (f" for {n['title']}" if n.get("title") else ""))
    elif n.get("mode") == "page": parts.append(f"the page {n.get('title') or ''}".strip())
    elif n.get("mode") == "video": parts.append(f"the video {n.get('title') or ''}".strip())
    m = c.get("music") or {}
    if m.get("expanded"): parts.append("the big music player" + (" with the lyrics" if m.get("lyrics_shown") else ""))
    if (c.get("weather") or {}).get("detail"): parts.append("the weather forecast")
    if not parts: parts.append("Karu, the chat, the family map and the weather")
    s = "On the screen: " + "; ".join(parts) + "."
    if m.get("title"): s += f" Music: {m['title']}" + (f" by {m['artist']}" if m.get("artist") else "") + (" is playing." if m.get("playing") else ", paused.")
    if c.get("voice_muted"): s += " My voice is muted."
    return s

def exact(text):
    t = norm(text)
    if not t: return None
    if t in DESCRIBE: return ("ui-describe", {"target": "say", "say": describe()}) if fresh() else \
                             ("ui-offline", {"target": "say", "say": "The dashboard isn't connected right now."})
    hits, off = [], []
    for a in STATE["actions"]:
        for ph in a["phrases"]:
            args = match_phrase(t, ph)
            if args is not None: (hits if a["available"] else off).append((a, args)); break
    if (hits or off) and not fresh(): return "ui-offline", {"target": "say", "say": "The dashboard isn't connected right now."}
    if len(hits) == 1:
        a, args = hits[0]; args, problem = check_args(a, args)
        return ui_cmd(a, args, "ui-exact") if not problem else ("ui-args", {"target": "say", "say": problem})
    if len(hits) > 1: return clarify([a for a, _ in hits[:2]], {a["id"]: args for a, args in hits[:2]})
    if off: return "ui-unavailable", unavailable(off[0][0])
    return None

def clarify(two, args):
    with L: PENDING.clear(); PENDING.update(kind="choose", ts=time.time(), choices=[a["id"] for a in two], args=args)
    l = [a["label"][0].lower() + a["label"][1:] for a in two]
    return "ui-clarify", {"target": "say", "say": f"Do you mean {l[0]}, or {l[1]}?"}

def keyword_hit(text):
    if not fresh(): return False
    w = set(norm(text).split())
    return bool(w & DESCRIBE_KEYWORDS or any(w & set(a["keywords"]) for a in actions()))

# ---------------- LLM (only the live action ids, or none) ----------------
SYSTEM = """You map one message to an action on a home dashboard screen. Each message lists the actions available right now (id: what it does), what the screen shows, and the message.
Rules:
- Pick an action only if the message asks you to do that on the screen now. Talking about things, opinions, questions about the world, or the past: "none". If unsure: "none".
- If two actions fit equally well, put the second one in "alternative"; otherwise "alternative" is "none".
- "n" is a number from the message (first = 1) for actions that take n; "level" is a volume from 0 to 100. Leave them out otherwise."""
SHOTS = [
 ("music.lyrics_show: show the lyrics | music.expand: expand the music player | map.zoom_in: zoom in on the map", "put the song words up", {"action": "music.lyrics_show"}),
 ("music.lyrics_show: show the lyrics | music.expand: expand the music player", "make the album art bigger", {"action": "music.expand"}),
 ("music.lyrics_show: show the lyrics | music.expand: expand the music player", "I love the lyrics of this song", {"action": "none"}),
 ("map.zoom_in: zoom in on the map | map.zoom_out: zoom out on the map | map.home: center the map on home", "zoom out a little on the map", {"action": "map.zoom_out"}),
 ("map.zoom_in: zoom in on the map | map.everyone: show everyone on the map", "my phone's map app is useless", {"action": "none"}),
 ("weather.tomorrow: show tomorrow's weather | weather.days: show the next days", "what will it be like tomorrow, show me", {"action": "weather.tomorrow"}),
 ("nav.scroll_down: scroll down | nav.scroll_up: scroll up | nav.close: close the navigator", "go a bit further down", {"action": "nav.scroll_down"}),
 ("nav.play_video: play video number n | nav.pause_video: pause the video", "start the third clip", {"action": "nav.play_video", "n": 3}),
 ("music.volume_set: set the music volume to a level | music.pause: pause the music", "set the music to 40", {"action": "music.volume_set", "level": 40}),
 ("nav.close: close the navigator | music.collapse: close the big music player", "close it", {"action": "nav.close", "alternative": "music.collapse"}),
 ("fox.play: make the fox play | fox.nap: let the fox take a nap", "the fox looks so cute today", {"action": "none"}),
 ("app.open: open the assistant app | app.sleep_screen: turn the screen off", "the app crashed twice yesterday", {"action": "none"}),
]

VERIFY = [("put the words of this song up", "show the lyrics", "yes"), ("the lyrics in that musical were silly", "show the lyrics", "no"),
          ("zoom a bit closer on the map", "zoom in on the map", "yes"), ("maps are so hard to read", "zoom in on the map", "no"),
          ("bring up the assistant", "open the assistant app", "yes"), ("my sister's app keeps crashing", "open the assistant app", "no"),
          ("make the fox jump around", "make the fox excited", "yes"), ("foxes are clever animals", "make the fox play", "no"),
          ("switch the display off", "turn the screen off", "yes"), ("my laptop screen flickers", "turn the screen off", "no"),
          ("tell me what tomorrow looks like, weather-wise", "show tomorrow's weather", "yes"), ("the forecast was wrong last week", "show the next days in detail", "no"),
          ("I'd love to read along with this song", "show the lyrics", "yes"), ("work meetings on video are tiring", "zoom out on the map", "no"),
          ("I really like the words in this tune", "show the lyrics", "no"), ("this band's album covers are so good", "expand the music player", "no")]

def verify(text, label):
    """Second look at an LLM pick: a plain yes/no question is much more reliable for a small model."""
    msgs = [{"role": "system", "content": "Answer yes only if the message asks the assistant to do this on the screen now. "
             "Statements, opinions, complaints, stories and questions about the world are no. Reply with JSON."}]
    for said, act, ans in VERIFY:
        msgs += [{"role": "user", "content": f"Message: {said}\nIs the user asking you to {act}?"}, {"role": "assistant", "content": json.dumps({"answer": ans})}]
    msgs.append({"role": "user", "content": f"Message: {text}\nIs the user asking you to {label[0].lower() + label[1:]}?"})
    try: return _ollama(msgs, {"type": "object", "required": ["answer"], "properties": {"answer": {"type": "string", "enum": ["yes", "no"]}}}).get("answer") == "yes"
    except Exception: return False

# an LLM pick also needs a request/action word in the sentence: a plain opinion ("I love the lyrics") has none
REQUEST = set("""show put make open bring let turn take go hide scroll zoom close play pause stop start want wanna need like
 please can could would give get set raise lower move center centre expand enlarge shrink wake sleep mute unmute switch
 display see read sing look bigger smaller closer louder quieter back what whats how hows when which tell""".split()) - {"like"}

def _ollama(messages, schema):
    import brain   # (lazy: brain imports screen)
    r = brain.other({"messages": messages, "stream": False, "format": schema, "options": {"temperature": 0, "num_predict": 60}}, 15)
    if "message" not in r: raise RuntimeError(str(r.get("error", r))[:200])
    return json.loads(r["message"]["content"])

def _context_line():
    c = STATE["context"] or {}
    m, n = c.get("music") or {}, c.get("navigator") or {}
    bits = [f"music {'playing' if m.get('playing') else 'paused' if m.get('title') else 'stopped'}" + (", big player open" if m.get("expanded") else "") +
            (", lyrics shown" if m.get("lyrics_shown") else "")]
    if n.get("mode") and n["mode"] != "none": bits.append(f"navigator shows a {n['mode']}")
    if c.get("app_open"): bits.append("assistant app open")
    return "; ".join(bits)

def llm(text):
    avail = actions() + [{"id": "screen.describe", "label": "Describe what is on the screen", "keywords": sorted(DESCRIBE_KEYWORDS),
                          "args": {}, "confirm": False, "done": ""}]
    ids = [a["id"] for a in avail]
    msgs = [{"role": "system", "content": SYSTEM}]
    for acts, said, ans in SHOTS:
        msgs += [{"role": "user", "content": f"Actions: {acts}\nScreen: music playing\nMessage: {said}"},
                 {"role": "assistant", "content": json.dumps(ans)}]
    listing = " | ".join(f"{a['id']}: {a['label'][0].lower() + a['label'][1:]}" + (" (n)" if "n" in a["args"] else "") for a in avail)
    msgs.append({"role": "user", "content": f"Actions: {listing}\nScreen: {_context_line()}\nMessage: {text}"})
    schema = {"type": "object", "required": ["action"], "properties": {"action": {"type": "string", "enum": ids + ["none"]},
              "alternative": {"type": "string", "enum": ids + ["none"]}, "n": {"type": "number"}, "level": {"type": "number"}}}
    try: d = _ollama(msgs, schema)
    except Exception: return None
    words = set(norm(text).split())
    def ok(aid):   # the action must be live and its own words must be in the sentence
        a = next((x for x in avail if x["id"] == aid), None)
        if not a: return None
        own = (set(a["keywords"]) | set(norm(a["label"]).split())) - STOP
        return a if words & own else None
    a = ok(d.get("action"))
    if not a or not (words & REQUEST): return None
    b = ok(d.get("alternative")) if d.get("alternative") not in (None, "none", a["id"]) else None
    raw = {k: d[k] for k in ("n", "level") if isinstance(d.get(k), (int, float)) and not isinstance(d.get(k), bool)}
    if not verify(text, a["label"]): return None
    if a["id"] == "screen.describe": return "ui-describe", {"target": "say", "say": describe()}
    if b and b["id"] != "screen.describe": return clarify([a, b], {a["id"]: raw, b["id"]: raw})
    args, problem = check_args(a, raw)
    if problem: return "ui-args", {"target": "say", "say": problem}
    return ui_cmd(a, args, "ui-llm")
