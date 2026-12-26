"""Karu asks back when a request is too vague to do well: "Something calm like reggae and dub, or something with more
energy, like rock classics?" -- two quite different, concrete choices -- and a short answer ("the second one", "rock",
"surprise me", a tap on a button) does it.

ask(question, options, where) -> (say, buttons), and remembers the question for PENDING_S. Each option is
  {"label", "request"[, "phone", "keywords"]}: request is what the user could have said to get it ("play the Rock
  Classics Mix"); phone, the same when the question came from the phone's own music; keywords, more words that pick it.
resolve(text) -> the request that text picks, or text itself. Every way in calls it first (intent.handle, phone.answer),
  so the answer goes through the same routing as if the user had said the request.
context() -> a line for the brain while a question is open, so an answer that's neither choice ("something else, jazz")
  is still understood as an answer.
music(where) -> ask() for music with nothing named: one calm mix and one lively one (musicmix.py's playlists).
"""
import difflib, re, random, threading, time
import config

PENDING_S = 90
L = threading.Lock()
P = {}       # the open question: q, options, where, ts; seen = the one message after it that picked neither;
             # picked = (request, ts) once answered, for PICKED_S: the same answer may come again (the phone's Whisper,
             # then the server's, or phone.answer and then chat_send), maybe in slightly different words
PICKED_S = 15

ANY = {"anything", "any", "whatever", "surprise me", "you choose", "you pick", "you decide", "either", "either one",
       "i dont mind", "dont mind", "doesnt matter", "i dont care", "random", "up to you", "your choice", "you can choose",
       "choose for me", "pick for me", "what fits", "whatever fits", "whichever", "your pick", "dealers choice"}
FIRST = {"first", "1", "1st", "former"}
SECOND = {"second", "2", "2nd", "latter", "two"}
STOP = set("""the a an one some something please yes yeah ok okay i id like want lets let go with play put on more of that
 this kind music and or for me my maybe think guess rather prefer sounds good""".split())


def _norm(t):
    t = re.sub(r"[’']", "", str(t or "").lower())
    return re.sub(r"\s+", " ", re.sub(r"[^a-z0-9& ]", " ", t)).strip()


def ask(question, options, where=""):
    question = question.strip()
    if not question.endswith("?"): question = question.rstrip(".!") + "?"
    with L:
        P.clear()
        P.update(q=question, options=options, where=where, ts=time.time())
    return question, [{"label": o["label"], "value": o["label"]} for o in options]


def _open():
    with L:
        if P and time.time() - P["ts"] > PENDING_S: P.clear()
        return dict(P) if P else None


def buttons(say):
    """The buttons for say if it's the open question (phone.answer can only return (say, action))."""
    p = _open()
    return [{"label": o["label"], "value": o["label"]} for o in p["options"]] if p and p["q"] == say else []


def _pick(p, t):
    """The option the normalized answer t picks, or None."""
    words, opts = set(t.split()), p["options"]
    if t in ANY or any(a in t for a in ANY if " " in a): return random.choice(opts)   # ("maybe you can choose what fits")
    if len(t.split()) > 12: return None   # a new request, not an answer
    if words & FIRST and not words & SECOND or t in ("number one", "the one"): return opts[0]
    if words & SECOND and not words & FIRST: return opts[1]
    hits = [o for o in opts if ((set(_norm(o["label"]).split()) | set(o.get("keywords") or ())) - STOP) & words]
    if len(hits) == 1: return hits[0]
    if hits or len(t.split()) > 6: return None
    # misheard: one sounds like what was said ("sensation and support" for "chanson and folk")
    near = sorted(((difflib.SequenceMatcher(None, t, _norm(o["label"])).ratio(), i) for i, o in enumerate(opts)), reverse=True)
    if near and near[0][0] >= 0.5 and (len(near) < 2 or near[0][0] - near[1][0] >= 0.12): return opts[near[0][1]]
    return None


def resolve(text):
    t = _norm(text)
    p = _open()
    if not p: return text
    if p.get("picked"):
        req, at = p["picked"]
        if time.time() - at <= PICKED_S and _pick(p, t): return req
        with L: P.clear()
        return text
    if p.get("seen") not in (None, t):   # the message after an answer that was neither: the question is over
        with L: P.clear()
        return text
    pick = _pick(p, t)
    if not pick:
        with L:
            if P: P["seen"] = t
        return text
    req = pick.get("phone") if p["where"] == "phone" and pick.get("phone") else pick["request"]
    with L:
        if P: P["picked"] = (req, time.time())
    return req


def context():
    """While a question is open: how the brain should read the message (an answer that's neither choice)."""
    p = _open()
    if not p or p.get("picked"): return ""
    a, b = (o["label"] for o in p["options"][:2])
    return (f"you just asked \"{p['q']}\" (choices: {a} / {b}); if the message answers it with something else, do that "
            "(e.g. \"jazz instead\" = play jazz)")


# ---------------- music with nothing named ----------------
CALM = [("reggae and dub", "Reggae & Dub Mix"), ("calm electronic", "Calm Electronic Mix"), ("chanson and folk", "Chanson, Folk & Celtic Mix")]
LIVELY = [("rock classics", "Rock Classics Mix"), ("indie and alternative", "Indie & Alternative Mix"), ("pop", "Pop & Variété Mix"),
          ("heavy rock", "Heavy Mix")]
CALM_WORDS = {"calm", "chill", "relaxing", "relaxed", "quiet", "slow", "soft", "mellow", "gentle", "easy", "calmer"}
LIVELY_WORDS = {"lively", "livelier", "energy", "energetic", "upbeat", "loud", "louder", "fast", "faster", "party", "dance", "rocking"}
MUSIC_Q = ["Something calm like {c}, or something with more energy, like {l}?",
           "Are you in the mood for {c}, or something livelier, like {l}?",
           "What kind of music? Maybe {c} to relax, or {l} for some energy?"]


def _mixes():
    try:
        import libvoice
        have = {p["name"] for p in libvoice.playlists()}
    except Exception:
        return CALM, LIVELY
    return [x for x in CALM if x[1] in have] or CALM, [x for x in LIVELY if x[1] in have] or LIVELY


def music(where=""):
    calm, lively = _mixes()
    (cn, cm), (ln, lm) = random.choice(calm), random.choice(lively)
    opts = [{"label": cn.capitalize(), "request": f"play the {cm}", "phone": f"play the {cm} on my phone", "keywords": CALM_WORDS},
            {"label": ln.capitalize(), "request": f"play the {lm}", "phone": f"play the {lm} on my phone", "keywords": LIVELY_WORDS}]
    return ask(random.choice(MUSIC_Q).format(c=cn, l=ln), opts, where)   # (said in this order: "the first" is the calm one)


# ---------------- anything else too vague: the brain's own "what would you like?", or a command about nothing ----------------
# (an ask_choice tool for the brain was tried first, 2026-11-07: gemma4:e2b used it for 1 of 6 vague requests, and having
# it there turned "I have the dentist on Tuesday at 3" and "is the partner home" into chat. So code decides, and one focused
# call only suggests.)
VAGUE = {"", "a", "an", "the", "some", "something", "anything", "stuff", "video", "a video", "videos", "some videos", "a recipe",
         "recipe", "recipes", "food", "something to eat", "something to cook", "dinner", "lunch", "breakfast", "a meal", "meal",
         "something good", "something nice", "something fun", "something interesting", "interesting", "interesting things",
         "something cool", "random", "random stuff", "things", "a movie", "movie", "something to watch"}
DOMAINS = {   # what Karu can do about it -> the words that ask for it, what to suggest, how the choice is said as a request
    "recipe": (re.compile(r"\b(?:cook|cooking|bake|baking|recipes?|hungry|eat|dinner|lunch|breakfast|meal)\b"),
               "dishes to cook", ["How about {a}, or maybe {b}?", "Are you in the mood for {a}, or more like {b}?"], "find a recipe for {}",
               [("a quick lemon pasta", "a slow beef stew"), ("a fresh Greek salad", "a warming lentil soup"),
                ("crispy fried rice", "a creamy mushroom risotto"), ("a cheese omelette", "a roast chicken")]),
    "youtube": (re.compile(r"\b(?:videos?|youtube|watch|film|movie|show me something)\b"),
                "videos to watch", ["Something like {a}, or {b}?", "How about {a}, or rather {b}?"], "play {} on YouTube",
                [("funny animal videos", "a nature documentary"), ("a live concert", "a cooking show"),
                 ("stand-up comedy", "a space documentary")]),
    "web": (re.compile(r"\b(?:search|look up|google|find out|look for)\b"),
            "surprising things to look up", ["Shall I look up {a}, or {b}?", "How about {a}, or {b}?"], "search the web for {}",
            [("how bees make honey", "the deepest place in the ocean"), ("the history of Lisbon", "how black holes form")]),
}
ANGLES = {   # one picked at random each time, so the two suggestions differ from last time too
    "recipe": [("quick and light", "slow and hearty"), ("Greek", "Italian"), ("vegetarian", "with meat"), ("a soup", "something baked"),
               ("Asian", "Mexican"), ("a fresh salad", "a warm comfort dish"), ("with fish", "with chicken"), ("French", "Indian")],
    "youtube": [("funny", "educational"), ("music", "nature"), ("sport", "cooking"), ("travel", "science"), ("history", "comedy"),
                ("animals", "space"), ("a live concert", "a documentary")],
    "web": [("science", "history"), ("animals", "space"), ("food", "technology"), ("the ocean", "ancient cities"), ("the human body", "inventions")],
}
# a command's subject is vague when nothing is left without these ("cook something", "a nice video", "some food")
EMPTY_WORDS = set("""a an the some something anything any stuff thing things video videos clip clips recipe recipes food dish dishes
 eat eating cook cooking make making bake baking dinner lunch breakfast meal meals good nice fun funny interesting cool random
 movie movies film watch watching to me for i we want new else tonight today please search look up find info information""".split())
CMD_DOMAIN = {("nav", "recipe"): "recipe", ("ytbrowse", "play_search"): "youtube", ("nav", "search_web"): "web"}
# the brain asking back what the user wants ("What would you like to cook?"), not about what they said ("What was it about?")
ASKING = re.compile(r"^(?:so,? |ok(?:ay)?,? |sure[,!]? )?(?:what|which)\b(?=[^.!]*\b(?:would you like|do you want|you want|are you "
                    r"(?:looking|in the mood|thinking|after)|kind of|type of|sort of|should i|shall i|do you prefer|have in mind|"
                    r"you(?:'d| would) prefer|interests? you)\b)[^.!]*\?$", re.I)


def vague(text, route, mc):
    """The domain of a request too vague to do well, or None: a recipe/video/search command about nothing much, or the
    brain answering a request it could act on with a question of its own ("What would you like to cook?")."""
    mc = mc or {}
    d = CMD_DOMAIN.get((mc.get("target"), mc.get("cmd")))
    if d:
        q = _norm(mc.get("query"))
        return d if q in VAGUE or not set(q.split()) - EMPTY_WORDS else None
    said = re.split(r"(?<=[.!?])\s+", str(mc.get("say") or "").strip())   # "I can find you a recipe. What would you like?"
    if route == "brain-chat" and any(ASKING.match(x) for x in said):
        t = _norm(text)
        return next((d for d, v in DOMAINS.items() if v[0].search(t)), None)
    return None


def suggest(domain, text):
    """ask() with two quite different options for domain, from the brain's model (one short call, ~1 s: only the two
    names, the question is ours); fixed ones if it fails."""
    rx, what, says, req, fixed = DOMAINS[domain]
    from datetime import datetime
    from zoneinfo import ZoneInfo
    h = datetime.now(config.TZ).hour
    when = "the morning" if 5 <= h < 11 else "lunchtime" if h < 15 else "the evening" if h < 22 else "late at night"
    x, y = random.sample(random.choice(ANGLES[domain]), 2)
    a = b = ""
    try:
        import brain, json
        r = brain.other({"stream": False, "think": False, "options": {"temperature": 1.0, "num_predict": 30},
            "format": {"type": "object", "required": ["a", "b"], "properties": {"a": {"type": "string"}, "b": {"type": "string"}}},
            "messages": [{"role": "user", "content":
                f'Someone asked their home assistant: "{text}". It\'s {when}. Suggest two {what}: "a" {x}, "b" {y}. '
                'JSON: "a" and "b", 1-4 words each, plain names, no articles.'}]}, 15)
        d = json.loads(r["message"]["content"])
        a, b = (str(d.get(k) or "").strip(" .,;:!\"'") for k in ("a", "b"))
    except Exception:
        pass
    if not (a and b and _norm(a) != _norm(b) and len(a.split()) <= 6 and len(b.split()) <= 6):
        a, b = random.choice(fixed)
    a, b = a[0].lower() + a[1:], b[0].lower() + b[1:]
    return ask(random.choice(says).format(a=a, b=b),
               [{"label": a[0].upper() + a[1:], "request": req.format(a)}, {"label": b[0].upper() + b[1:], "request": req.format(b)}])
