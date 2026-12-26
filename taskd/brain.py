"""The brain: ONE local tool-calling model call decides what a message is and, for plain chat, answers it.

Replaces the old chain after intent.py's instant exact-phrase/regex paths: keyword-gated screen LLM + yes/no verify
(screen.py), the embedding fast path (classify.py), the router LLM with ~20 few-shots, the dish question, the clarify
question, and then a SECOND model for the chat reply (api.py). Each of those was a separate ~2-20 s CPU call, often
on a different model (so Ollama kept evicting and reloading them from swap). Measured on the user's own failed
phrases (2026-10-31, 16 cases, same tools as below): gemma4:e2b 15/16 correct, ~0.7 s warm; qwen3.5:4b 15/16 but
~13 s (its hybrid attention can't reuse Ollama's prompt cache, so all ~900 prompt tokens are recomputed every call);
qwen2.5:3b-instruct (the old router) 12/16, ~2.3 s.

Speed depends on Ollama's prompt cache: the system prompt + tools must stay byte-identical between calls, so
everything that changes (time, what's playing, the live screen actions) goes in the LAST user message, never the
system prompt. Tool calls are executed by the same code as before (intent._run): replies to commands are written by
code from real results, never by the model.

decide(text, history, mems) -> (route, command) like intent.decide(), or (route, None) when the model is down.
"""
import os, re, json, time, socket, sqlite3, threading, http.client, urllib.parse
import config
from datetime import datetime
from zoneinfo import ZoneInfo
import httpx
import live, persona, screen, users

OLLAMA = config.service("ollama")
MODEL = "gemma4:e2b"
KEEP_ALIVE = "60m"
NUM_CTX = 4096
CHAT_DB = config.data("chat.sqlite3")   # api.py's chats: the memories in the prompt
REWARM_S = 3.0          # after another prompt on this model, the brain's own goes back in the cache this much later
TIMEOUT = 40.0          # a cold load from disk/swap is ~12 s; a warm call ~0.5-2 s
TZ = config.TZ
FILLER = {"go", "just", "now", "get", "let", "put", "do", "be", "so", "very", "really", "ok", "okay", "hey", "yes", "no", "not", "all"}
# verbs every screen action label starts with: sharing only one of these isn't a reason to offer an action
# ("show me the calendar" got "Show the family map" because of "show", and the model took it)
UI_VERBS = {"show", "open", "close", "hide", "see", "display", "view", "bring", "me", "can", "you", "please", "turn", "start"}
MAX_SCREEN = 8          # live screen actions shown to the model per message (only ones sharing a word with it)
SERVES_LIVE = False     # True in the API (api.py), which answers the owner: anywhere else (tests, self-improve) the brain waits for live turns
STOP = threading.local()   # .ev: the turn's stop Event (intent._doer): set (cut off), its brain call stops, and Ollama with it


def chat_stream(body, timeout, stop=None):
    """Ollama's /api/chat, streamed: -> its lines, as dicts. stop (an Event), set: the connection is shut at once, and
    Ollama drops the request, even one still queued that hasn't answered. (httpx waits in httpx.stream() until the
    answer starts, so a cut-off turn's requests kept both slots and the next turn waited 68 s; measured 2026-11-09.)
    timeout: for each read, as httpx's."""
    u = urllib.parse.urlsplit(OLLAMA)
    conn, done = http.client.HTTPConnection(u.hostname, u.port, timeout=timeout), threading.Event()
    try:
        conn.connect()
        if stop is not None:
            sock = conn.sock
            def watch():
                while not done.is_set():
                    if stop.wait(0.2):
                        try: sock.shutdown(socket.SHUT_RDWR)
                        except OSError: pass
                        return
            threading.Thread(target=watch, daemon=True).start()
        conn.request("POST", "/api/chat", json.dumps(body), {"Content-Type": "application/json"})
        resp = conn.getresponse()
        if resp.status != 200:
            yield {"error": f"{resp.status} {resp.read(300).decode(errors='replace')}"}
            return
        for ln in resp:
            if stop is not None and stop.is_set(): return
            if ln.strip(): yield json.loads(ln)
    except OSError:
        if stop is None or not stop.is_set(): raise   # (shut by stop: just over)
    finally:
        done.set(); conn.close()


def _t(name, desc, req=(), **props):
    return {"type": "function", "function": {"name": name, "description": desc,
            "parameters": {"type": "object", "properties": props, "required": list(req)}}}
S, N = {"type": "string"}, {"type": "number"}
TOOLS = [
    _t("music_play", "Play music from the home library: an artist, song, album, genre or mood. Leave query empty when no particular music is named (\"turn on the music\").", query=S),
    _t("music_control", "Control the home-library music. love_song = the user loves/likes the song playing (saves it to favourites); "
       "dislike_song = they don't like it (skip it, never pick it again); radio = more songs like the one playing; "
       "favourites = play their favourite songs.", ["cmd"],
       cmd={"type": "string", "enum": ["pause", "resume", "next", "previous", "volume_up", "volume_down", "what_playing",
                                       "love_song", "dislike_song", "radio", "favourites"]}),
    _t("music_volume", "Set the music volume to a level from 0 to 100.", ["level"], level=N),
    _t("youtube_play", "Search YouTube and play the top video (or playlist) on the screen.", ["query"], query=S, kind={"type": "string", "enum": ["video", "playlist"]}),
    _t("set_greeting_song", "Use the YouTube video that just played as the welcome-home or morning song.", ["which"], which={"type": "string", "enum": ["welcome_home", "morning"]}),
    _t("web_search", "Search the web and show the results on the screen.", ["query"], query=S),
    _t("recipe", "Find a recipe and show it on the screen. site: a recipe website if the user named one.", ["dish"], dish=S, site=S),
    _t("navigator", "Control the recipe/web page shown on the screen.", ["cmd"], cmd={"type": "string", "enum": ["open_result", "next_step", "prev_step", "read_ingredients", "read_steps", "close", "back"]}, n=N),
    _t("weather", "The real current weather and forecast."),
    _t("where_is", "Where a household member is right now. Empty who = everyone.", who=S),
    _t("calendar", "The household calendar. add: put an event on it (what + when, in the user's own words: \"tuesday at 3pm\"); "
       "read: what's on (when: today, tomorrow, this week, next week or this weekend); remove: take an event off it.", ["action"],
       action={"type": "string", "enum": ["add", "read", "remove"]}, what=S, when=S),
    _t("list_add", "Add items to a shared household list (default list: shopping).", ["items"], list=S, items={"type": "array", "items": S}),
    _t("list_remove", "Remove items from a shared list (bought, done).", ["items"], list=S, items={"type": "array", "items": S}),
    _t("list_read", "Read a shared list out loud.", list=S),
    _t("list_create", "Create a new, empty shared list (it shows on the dashboard).", ["list"], list=S),
    _t("screen_action", "Do one of the screen actions listed in the message context (use its exact id).", ["id"], id=S, n=N, level=N),
]


def system_prompt(mems=()):
    nm = persona.name()
    import converse
    p = (f"You are {nm}, the voice assistant of a home{config.IN_PLACE} (household: {converse.household()}). You run on the home server and speak "
         "through a dashboard screen. Messages come from speech recognition and may contain small mistakes or misheard words: "
         "infer what was meant (\"put the next one\" = next song, \"play make ejection\" = Michael Jackson).\n"
         "When the user asks for something a tool can do, call that tool -- do not ask for details you can reasonably guess. "
         "\"turn on / put on some music\" = music_play with an empty query. \"stop/turn off the music\" = music_control pause. "
         "\"go to sleep\" or \"turn off the screen\" = the screen_action for sleeping, if listed. "
         "Questions about weather or where someone is always go to their tool -- never guess them.\n"
         "Otherwise just talk: reply in 1-3 short spoken sentences, warm and natural, in the language the user used. No lists, "
         "no markdown, no emoji. Never invent facts, recipes, links, search results or song titles -- use a tool for those. "
         "Never claim you did something unless a tool did it. You cannot see the lists, the music or anyone's location "
         f"yourself: for those always call the tool, even if you think you know the answer from earlier. The user is {config.OWNER} or {config.PARTNER} -- never call the user by your own name.\n"
         "How to read requests (always use a tool): asking for something more "
         "relaxing, some jazz or an artist means music_play with that as the query; asking what's playing means music_control "
         "what_playing; turn it down a bit means music_control volume_down; what's on the shopping list or what do we need means "
         "list_read; we need bread or put lasagna on the todo list means list_add (list todo for the second); we bought the milk "
         "or I got the eggs means list_remove; make or create a party list means list_create; turn it up, louder or I can't hear it means music_control volume_up; wanting to cook, bake or make a dish means recipe; is " + config.PARTNER + " home or where is everyone means where_is (empty who for everyone); show "
         "me the map means the screen action map.show; go to sleep or turn off the screen means the screen action "
         "app.sleep_screen. How are you, tell me a joke or I'm tired need no tool: just answer. "
         "An appointment, a birthday or plans on a day (\"I have the dentist on Tuesday at 3\") means the calendar tool, action add. "
         "If they ask for something no tool or listed screen action does, "
         "say so in one short sentence -- never open or do something else instead.")
    if mems:
        p += "\nThings the user told you earlier (use only when relevant):\n- " + "\n- ".join(mems)
    return p


def _screen_candidates(text):
    """The live dashboard actions (screen.py) that share a word with the message, so the model only sees a few."""
    if not screen.fresh(): return []
    words = set(screen.norm(text).split()) - FILLER
    scored = []
    for i, a in enumerate(screen.actions()):
        kw, lab = set(a.get("keywords") or []), set(screen.norm(a["label"]).split()) - screen.STOP - FILLER - UI_VERBS
        score = 2 * len(words & kw) + len(words & lab)
        if score: scored.append((-score, i, a))
    return [a for _, _, a in sorted(scored)[:MAX_SCREEN]]


def _context(text, cands, history=None):
    now = datetime.now(TZ).strftime("%A %d %B, %H:%M")
    bits = [f"time {now}"]
    prev = _recent(history)
    if prev: bits.append("just before: " + prev)
    try: bits.append(screen._context_line())
    except Exception: pass
    try:
        import nav
        ns = nav.state()
        if ns["mode"] == "results":
            p = ns["payload"] or {}
            bits.append(f"the screen shows {len(p.get('results') or [])} {p.get('kind', 'search')} results for \"{p.get('query', '')}\" "
                        "(\"the third one\" = navigator open_result n=3)")
        elif ns["mode"] != "none":
            bits.append(f"the screen shows a {ns['mode']} (navigator next_step/prev_step/read_ingredients/close apply)")
    except Exception: pass
    try:
        import clarify
        q = clarify.context()
        if q: bits.append(q)
    except Exception: pass
    if cands:
        bits.append("screen actions: " + " | ".join(
            f"{a['id']} ({a['label'][0].lower() + a['label'][1:]}" + (", takes n" if "n" in a["args"] else "") +
            (", takes level" if "level" in a["args"] else "") + ")" for a in cands))
    return "[" + "; ".join(bits) + "]\n" + text


def _recent(history):
    """The last two exchanges as one short line of context. NOT as chat turns: shown earlier confirmations as its own
    turns, the model imitated them as text ("Removed bread...") instead of calling the tool, and answered list
    questions from stale history ("the list is empty") -- measured 2026-10-31, see test_brain cases."""
    out = []
    for h in (history or [])[-2:]:   # (the last exchange: every message more is ~0.5 s more to read, each turn)
        if h.get("role") in ("user", "assistant") and h.get("content"):
            out.append(("user said" if h["role"] == "user" else "you replied") + ": \"" + str(h["content"]).replace("\n", " ")[:160] + "\"")
    return "; ".join(out)


# where a spoken reply can be cut and its first part said while the model writes the rest: after . ! ? followed by a space
SENTENCE_END = re.compile(r"[.!?…]+[\"')\]]*\s+|\n+")


def call(text, history=None, mems=(), cands=None, early=False):
    """-> the model's message dict ({"content", "tool_calls"}). Raises on Ollama errors/timeouts.
    early: return as soon as the model is plainly writing chat ({"early_chat": True}), and stop it: the reply itself
    comes from converse.py, with the real conversation. Plainly: no tool call, not a call written as text, not a
    claimed action ("Added milk..."), and not a question back that may become a this-or-that ("What would you like to
    cook?": clarify.vague); those run to the end as before. Deciding takes the first ~40 characters (~0.5 s)."""
    cands = _screen_candidates(text) if cands is None else cands
    _cancel_rewarm()   # this call puts the prompt back in the cache itself
    if not SERVES_LIVE: live.wait()
    stop = getattr(STOP, "ev", None)
    msgs = [{"role": "system", "content": system_prompt(mems)}, {"role": "user", "content": _context(text, cands, history)}]
    body = {"model": MODEL, "messages": msgs, "tools": TOOLS, "stream": bool(early or stop), "think": False, "keep_alive": KEEP_ALIVE,
            "options": {"num_ctx": NUM_CTX, "temperature": 0, "num_predict": 160}}
    if not early and stop is None:
        r = httpx.post(OLLAMA + "/api/chat", timeout=TIMEOUT, json=body).json()
        if "message" not in r: raise RuntimeError(str(r.get("error", r))[:200])
        return r["message"]
    import clarify
    out, tools, verdict = "", [], None   # verdict: None until the start of the text says whether it's plain chat
    for d in chat_stream(body, TIMEOUT, stop):
        if d.get("error"): raise RuntimeError(str(d["error"])[:200])
        m = d.get("message") or {}
        tools += m.get("tool_calls") or []
        out += m.get("content") or ""
        if early and verdict is None and not tools:
            t = clean_reply(out)
            first = SENTENCE_END.search(out)
            asking = re.match(r"(?:so,? |ok(?:ay)?,? |sure[,!]? )?(?:what|which)\b", t, re.I)
            if asking and not first and not d.get("done"): continue   # the whole question first
            if len(t) >= 40 or first or d.get("done"):
                head = clean_reply(out[:first.end()]) if first else t
                verdict = "chat" if t and not text_calls(out) and not CLAIM_RE.match(t) and not clarify.ASKING.match(head) else "full"
                if verdict == "chat": break   # (closing the stream stops the model)
        if d.get("done"): break
    if stop is not None and stop.is_set(): raise RuntimeError("cut off")
    return {"content": out, "tool_calls": tools, "early_chat": verdict == "chat" and not tools}


MEMS_SQL = ("create table if not exists mems(id INTEGER PRIMARY KEY AUTOINCREMENT, text TEXT, source TEXT, created REAL, "
            "owner TEXT NOT NULL DEFAULT 'home', share TEXT NOT NULL DEFAULT 'private', UNIQUE(text, owner))")


def memdb():
    """chat.sqlite3 with the memories table as it is now: each memory has an owner (owner, partner, home) and a share level
    (users.SHARES). The table from before users (no owner, text unique for all) is kept as mems_pre_users and its rows
    become Home's, as they were said for the house."""
    db = sqlite3.connect(CHAT_DB, timeout=30); db.row_factory = sqlite3.Row
    cols = [r[1] for r in db.execute("pragma table_info(mems)")]
    if cols and "owner" not in cols:
        with db:
            db.execute("alter table mems rename to mems_pre_users")
            db.execute(MEMS_SQL)
            db.execute("insert into mems(id,text,source,created,owner,share) select id,text,source,created,'home','private' from mems_pre_users")
    elif not cols: db.execute(MEMS_SQL); db.commit()
    return db


def _vis(who):
    """SQL for the memories `who` may see (users.can_see, as a where clause)."""
    return "(owner=? or owner='home' or share='all' or (share='home' and ?='home'))", (who, who)


def mem_rows(who=None, limit=30):
    """The memories `who` (default: this turn's speaker) may see, newest first, as dicts with "mine" and "can_forget"."""
    who = who or users.speaker(); w, a = _vis(who)
    db = memdb()
    try:
        return [dict(r, mine=r["owner"] == who, can_forget=r["owner"] in (who, "home"))
                for r in db.execute(f"select id,text,source,owner,share,created from mems where {w} order by id desc limit ?", (*a, limit))]
    except sqlite3.Error: return []
    finally: db.close()


def mems(who=None):
    """The memories api.py's chat_send passes in (newest 30 that `who`, default this turn's speaker, may see): the system
    prompt the cache must hold."""
    return [r["text"] for r in mem_rows(who)]


def mem_add(text, who=None, share="private", source="asked"):
    """-> the stored text, or None if `who` already has it. Home's memories are everyone's whatever the share."""
    who = who or users.speaker()
    share = share if share in users.SHARES else "private"
    fact = text.strip()[:200]; fact = fact[:1].upper() + fact[1:]
    db = memdb()
    try:
        n = db.execute("insert or ignore into mems(text,source,created,owner,share) values(?,?,?,?,?)", (fact, source, time.time(), who, share)).rowcount
        db.commit(); return fact if n else None
    finally: db.close()


def mem_set_share(mid, share, who):
    """The owner sets a memory's share level -> True; False if it isn't theirs (or no such memory / level)."""
    if share not in users.SHARES: return False
    db = memdb()
    try:
        n = db.execute("update mems set share=? where id=? and owner=? and owner!='home'", (share, mid, who)).rowcount; db.commit(); return bool(n)
    finally: db.close()


def mem_forget(mid, who):
    """Forget a memory: its owner may, and anyone may forget Home's -> True; False otherwise."""
    db = memdb()
    try:
        n = db.execute("delete from mems where id=? and owner in (?, 'home')", (mid, who)).rowcount; db.commit(); return bool(n)
    finally: db.close()


# What the owner or the partner asked him to remember, in their words ("remember that Nora's house is in Ashford"). Only that: until
# 2026-11-11 this model also "learned facts" from chats by itself (api.learn), and kept "Perfect", "maybe", "Nothing" and
# "I'm hungry" as facts about the owner, read back into every prompt.
_KARU = r"(?:(?:hey|ok|okay),? )?(?:(?:" + "|".join(re.escape(n) for n in persona.all_names()) + r"),? )?"
REMEMBER_RE = re.compile(r"^" + _KARU + r"(?:(?:can|could|will) you |please )*(?:remember|keep in mind|don'?t forget|note)(?: that|:)? "
                         r"(?!to\b|when\b|what\b|how\b|why\b|where\b|who\b|the time\b|me\b|it\b|that\b|this\b|us\b)(.{6,200}?)[.!]*$", re.I)
RECALL_RE = re.compile(r"^" + _KARU + r"(?:what do you (?:remember|know)(?: about (?:me|us))?|what have (?:i|we) (?:told you|asked you) to remember|"
                       r"(?:list|show|tell me)(?: me)? (?:what you remember|your memor(?:y|ies)))[.?!]*$", re.I)
FORGET_RE = re.compile(r"^" + _KARU + r"(?:(?:can|could|will) you |please )*forget (?:that |about |what i said about )?(?!it\b|that\b|this\b|me\b|everything\b)(.{3,120}?)[.!]*$", re.I)


def memory_command(text):
    """-> {"target": "memory", "op": "add"|"list"|"forget", "text"} for "remember that ...", "what do you remember?",
    "forget that ...", else None."""
    t = re.sub(r"\s+", " ", (text or "").strip())
    if (m := REMEMBER_RE.match(t)): return {"target": "memory", "op": "add", "text": m[1].strip()}
    if RECALL_RE.match(t): return {"target": "memory", "op": "list"}
    if (m := FORGET_RE.match(t)): return {"target": "memory", "op": "forget", "text": m[1].strip()}
    return None


def memory_run(mc, who=None):
    """Does it -> what he says, for `who` (default: this turn's speaker). The owner's and the partner's new memories are private to
    them; said at the dashboard they're Home's (everyone's). A change puts the new prompt in Ollama's cache (rewarm_soon)."""
    who = who or users.speaker()
    try:
        if mc["op"] == "add":
            fact = mem_add(mc["text"], who)
            if fact is None: return "I already remember that."
            rewarm_soon()
            return f"Okay, I'll remember that: {fact.rstrip('.')}." + ("" if who == "home" else " Just for you; you can share it in Memory.")
        rows = mem_rows(who)
        if mc["op"] == "list":
            if not rows: return "Nothing yet. Tell me \"remember that...\" and I'll keep it."
            return "Here's what you asked me to remember: " + "; ".join(r["text"].rstrip(".") for r in rows[:8]) + "." + (f" And {len(rows) - 8} more." if len(rows) > 8 else "")
        words = [w for w in re.findall(r"[\w']+", mc["text"].lower()) if len(w) > 2 and w not in ("the", "that", "about", "what", "said", "and", "for")]
        score = lambda r: sum(w in r["text"].lower() for w in words)
        best = max(rows, key=score, default=None)
        if not words or not best or score(best) < max(1, (len(words) + 1) // 2):
            return "I don't have anything like that in what you asked me to remember."
        if not best["can_forget"]:
            return f"That one is {users.USERS.get(best['owner'], best['owner'])}'s, so only they can make me forget it."
        mem_forget(best["id"], who)
        rewarm_soon()
        return f"Okay, forgotten: {best['text'].rstrip('.')}."
    except sqlite3.Error:
        return "Sorry, I couldn't get to my memory just now."


def warm(mems_=None, who=None):
    """Puts the brain's system prompt and tools back in Ollama's cache after another prompt on this model took it, so
    the next real turn needn't re-read them: ~1.5 s instead of ~23 s (measured). Ollama here runs one
    request at a time with one cache (OLLAMA_NUM_PARALLEL=1). Not while the owner is talking (live.py): the turn comes first."""
    live.wait()
    httpx.post(OLLAMA + "/api/chat", timeout=120, json={
        "model": MODEL, "messages": [{"role": "system", "content": system_prompt(mems(who) if mems_ is None else mems_)}, {"role": "user", "content": "hi"}],
        "tools": TOOLS, "stream": False, "think": False, "keep_alive": KEEP_ALIVE,
        "options": {"num_ctx": NUM_CTX, "temperature": 0, "num_predict": 1}})


_rewarm = {"timer": None, "lock": threading.Lock()}


def _cancel_rewarm():
    with _rewarm["lock"]:
        if _rewarm["timer"]: _rewarm["timer"].cancel()
        _rewarm["timer"] = None


def rewarm_soon(who=None):
    """warm() in REWARM_S, unless the brain itself is called first; with the memories of `who` (default: this turn's
    speaker), whose prompt is the one about to be used."""
    who = who or users.speaker()
    def go():
        try: warm(who=who)
        except Exception: pass
    with _rewarm["lock"]:
        if _rewarm["timer"]: _rewarm["timer"].cancel()
        t = _rewarm["timer"] = threading.Timer(REWARM_S, go); t.daemon = True; t.start()


def other(body, timeout, background=False):
    """Any other prompt on the brain's model (playlists, screen actions, learning, ...) -> Ollama's /api/chat reply.
    With the brain's context size and keep-alive: a different num_ctx makes Ollama reload the whole model (5.7 s, then
    again for the brain), a shorter keep-alive unloads it early. Then the brain's own prompt goes back in the cache.
    background: not for the turn being answered (learning): it waits while the owner is talking, as everything outside the API does."""
    if background or not SERVES_LIVE: live.wait()
    body = {**body, "model": MODEL, "keep_alive": KEEP_ALIVE, "options": {**(body.get("options") or {}), "num_ctx": NUM_CTX}}
    try:
        return httpx.post(OLLAMA + "/api/chat", timeout=timeout, json=body).json()
    finally:
        rewarm_soon()


def _num(v):
    try: return int(round(float(v)))
    except (TypeError, ValueError): return None


# the brain may start or change the music only if the sentence says something about music: "we need to walk rex again"
# came out as music_play "walking", "how can we entertain Rex?" as music_play (Alex's conversation)
MUSIC_CUE = re.compile(r"\b(?:play\w*|music|songs?|tracks?|tunes?|playlists?|albums?|artists?|band|singer|listen\w*|radio|volume|loud\w*|"
                       r"quiet\w*|softer|pause|stop|skip|next|previous|resume|shuffle|put on|turn (?:it )?(?:on|up|down)|mix|favou?rites?|"
                       r"love (?:it|this)|hate (?:it|this)|like (?:it|this)|dance|relax\w*|chill|calm|upbeat|mood|sing\w*|hear)\b", re.I)


# and pause/next/previous only when the sentence asks for that: "Much better, this song is quite nice." came out as
# music_control pause (Alex's call)
MUSIC_ASKS = {"pause": re.compile(r"\b(?:pause|stop|quiet|silence|shut|turn (?:it |the music )?off|switch (?:it )?off|enough|mute)\b", re.I),
              # (not "Yeah, and then next.": the next step of a plan)
              "next": re.compile(r"\b(?:skip|another|different|change|swap|switch)\b|\bnext (?:one|song|track|video|tune|please)\b"
                                 r"|^\W*(?:\w+\W+){0,2}next\W*$", re.I),
              "previous": re.compile(r"\b(?:previous|back|last|again|before)\b", re.I)}


def _musical(text):
    import intent
    return bool(MUSIC_CUE.search(text)) or any(intent._is_genre(w) for w in re.findall(r"[a-z&'-]+", text.lower()) if len(w) > 2)


ANY_MUSIC = {"", "anything", "any", "music", "some music", "something", "songs", "a song", "random", "any music"}


def to_command(name, a, text, cands):
    """A tool call -> the command dict intent._run() executes (same shapes as intent._to_command), or None."""
    import intent, lists, nav   # lazy: intent imports brain
    q = str(a.get("query") or "").strip()
    if name in ("music_play", "music_control", "music_volume") and not _musical(text): return None
    import features
    if (off := features.gate_tool(name)): return {"target": "say", "say": off}   # switched off in "What Karu can do"
    if name == "music_control" and a.get("cmd") in MUSIC_ASKS and not MUSIC_ASKS[a["cmd"]].search(text): return None
    if name == "music_play":
        return {"cmd": "playany"} if q.lower() in ANY_MUSIC else {"cmd": "play", "query": q, "genre_first": intent._is_genre(q)}
    if name == "music_control":
        return {"pause": {"cmd": "pause"}, "resume": {"cmd": "resume"}, "next": {"cmd": "next"}, "previous": {"cmd": "prev"},
                "volume_up": {"cmd": "volume", "delta": 15}, "volume_down": {"cmd": "volume", "delta": -15},
                "what_playing": {"cmd": "now"}, "love_song": {"cmd": "love"}, "dislike_song": {"cmd": "dislike"},
                "radio": {"cmd": "radio"}, "favourites": {"cmd": "favourites"}}.get(a.get("cmd"))
    if name == "music_volume":
        v = _num(a.get("level"))
        return {"cmd": "volume", "value": max(0, min(100, v))} if v is not None else None
    if name == "calendar":
        act, what, when = a.get("action"), str(a.get("what") or "").strip(), str(a.get("when") or "").strip()
        if act == "read":
            span = next((x for x in ("today", "tonight", "tomorrow", "this weekend", "next week") if x in when.lower()), "this week")
            return {"target": "agenda", "action": "read", "span": span}
        if act in ("add", "remove") and what: return {"target": "agenda", "action": act, "text": f"{what} {when}".strip()}
        return None
    if name == "youtube_play":
        return {"target": "ytbrowse", "cmd": "play_search", "kind": "playlist" if a.get("kind") == "playlist" else "video", "query": q} if q else None
    if name == "set_greeting_song":
        return {"target": "ytbrowse", "cmd": "set_choice", "key": "morning_greeting" if a.get("which") == "morning" else "welcome_home"}
    if name == "web_search":
        return {"target": "nav", "cmd": "search_web", "query": q} if q else None
    if name == "recipe":
        d = str(a.get("dish") or "").strip()
        if not d: return None
        out = {"target": "nav", "cmd": "recipe", "query": d}
        site = str(a.get("site") or "").strip()
        if site: out["site"] = site if "." in site else nav.site_domain(site)
        return out
    if name == "navigator":
        c = a.get("cmd")
        if c == "open_result":
            n = _num(a.get("n"))
            return {"target": "nav", "cmd": "open_result", "index": n - 1} if n and 1 <= n <= 20 else None
        return {"target": "nav", "cmd": c} if c in ("next_step", "prev_step", "read_ingredients", "read_steps", "close", "back") else None
    if name == "weather":
        return {"target": "say", "say": intent.weather_answer(text)}
    if name == "where_is":
        who = str(a.get("who") or "").strip()
        if who.lower() in ("", "everyone", "everybody", "all", "the family", "family"): return {"target": "say", "say": intent.family_location_sentence()}
        ans = intent.family_location_sentence(who)
        return {"target": "say", "say": ans or f"I don't track anyone called {who}."}
    if name in ("list_add", "list_remove"):
        items = a.get("items") or []
        items = [items] if isinstance(items, str) else [str(i) for i in items if str(i).strip()]
        if not items: return None
        ln = lists.norm_list(a.get("list"))
        if name == "list_add":
            added = lists.add(ln, items, "voice")
            had = [i for i in items if lists._clean_item(i).lower() not in {x.lower() for x in added}]
            say = (f"Added {lists.join(added)} to the {ln} list." if added else "") + (
                   (" " if added else "") + f"{lists.join(had).capitalize()} {'was' if len(had) == 1 else 'were'} already on it." if had else "")
            return {"target": "say", "say": say}
        done, missing = lists.remove(ln, items)
        say = (f"Removed {lists.join(done)} from the {ln} list." if done else "") + (
               (" " if done else "") + f"{lists.join(missing).capitalize()} wasn't on the {ln} list." if missing else "")
        return {"target": "say", "say": say}
    if name == "list_create":
        ln = lists.norm_list(a.get("list"))
        return {"target": "say", "say": f"Created the {ln} list." if lists.create(ln) else f"There's already a {ln} list."}
    if name == "list_read":
        return {"target": "say", "say": lists.read_sentence(a.get("list"))}
    if name == "screen_action":
        act = next((c for c in cands if c["id"] == a.get("id")), None) or next((c for c in screen.actions() if c["id"] == a.get("id")), None)
        if not act: return None
        raw = {k: _num(a.get(k)) for k in ("n", "level") if _num(a.get(k)) is not None}
        args, problem = screen.check_args(act, raw)
        if problem: return {"target": "say", "say": problem}
        return screen.ui_cmd(act, args, "brain")[1]
    return None


TOOL_NAMES = {t["function"]["name"] for t in TOOLS}
FIRST_PARAM = {t["function"]["name"]: (t["function"]["parameters"]["required"] or list(t["function"]["parameters"]["properties"]) or [None])[0] for t in TOOLS}
ARG_RE = re.compile(r"(\w+)\s*[=:]\s*(\"[^\"]*\"|'[^']*'|\[[^\]]*\]|[^,)}\s]+)")


def _arg(v):
    v = v.strip()
    if v.startswith("["):
        try: return json.loads(v.replace("'", '"'))
        except ValueError: return [x.strip(" \"'") for x in v.strip("[]").split(",") if x.strip(" \"'")]
    return v.strip("\"'")


def text_calls(content):
    """Ollama's gemma4 parser sometimes misses a real tool call, which then arrives as text in one of these shapes:
    'list_read{list:<|"|>shopping<|"|>}' (Gemma's own call syntax), 'music_control(cmd=next)', 'music_control pause'
    -> [(name, args)]. Only text that STARTS with an exact tool name counts, so ordinary prose never becomes an action."""
    t = str(content or "").replace('<|"|>', '"').strip()
    t = re.sub(r"^(?:call:|<\|tool_call\|>\s*call:)", "", t)
    m = re.match(r"([a-z_]{4,30})\b\s*(.*)$", t, re.S)
    if not m or m.group(1) not in TOOL_NAMES: return []
    name, rest = m.group(1), m.group(2).strip()
    if rest and rest[0] in "{(":
        end = rest.rfind("}" if rest[0] == "{" else ")")
        body = rest[1:end] if end > 0 else rest[1:]
        return [(name, {k: _arg(v) for k, v in ARG_RE.findall(body)})]
    props = next(t["function"]["parameters"]["properties"] for t in TOOLS if t["function"]["name"] == name)
    kv = {k: _arg(v) for k, v in ARG_RE.findall(rest) if k in props}
    if kv: return [(name, kv)]                                       # "list_add items=['milk'], list='shopping'"
    rest = re.split(r"[.!?](?:\s|$)|\n", rest)[0].strip(" .!\"'")   # "recipe lemon tart. I can find..." -> "lemon tart"
    if not rest: return [(name, {})]
    if "\n" in rest or len(rest) > 80: return []          # a sentence that happens to start with a tool name
    p = FIRST_PARAM.get(name)
    return [(name, {p: [rest] if p == "items" else rest})] if p else [(name, {})]


def clean_reply(s):
    s = re.sub(r"[*_#`]+", "", str(s or "")).strip()
    return re.sub(r"\s+", " ", s)[:600]


# a chat reply that CLAIMS an action -- with confirmations from earlier turns in the history, a small model sometimes
# imitates them as text ("Removed bread from the shopping list.") instead of making the call, so nothing happened
CLAIM_RE = re.compile(r"^\s*(?:ok(?:ay)?[,.!]?\s*|sure[,.!]?\s*|done[,.!]?\s*)?(?:i(?:'ve| have)?\s+)?(?:added|removed|deleted|playing|now playing|"
                      r"paused|pausing|stopped|skipping|skipped|next:|set (?:the|it|to)|turned|turning (?:it|the)|opening|opened|searching|"
                      r"showing|here's|here is|cleared|good night|going to sleep|the (?:shopping|todo) list (?:is|has|currently))\b", re.I)


def decide(text, history=None, mems=(), on_text=None):
    """-> (route, command or None). route: "brain" (a tool), "brain-chat" (a spoken reply), "brain-none", "brain-error",
    "brain-claim" (the model claimed an action it didn't make, twice: say so instead of pretending).
    on_text: given (the reply can be streamed), plain chat comes back as {"converse": True} for converse.py (call(early))."""
    route, mc = _decide_once(text, history, mems, on_text)
    if route == "brain-chat" and CLAIM_RE.match(mc["say"]):
        route, mc = _decide_once(text, None, mems, on_text)        # again without the history that misled it
        if route == "brain-chat" and CLAIM_RE.match(mc["say"]):
            return "brain-claim", {"target": "say", "say": "Sorry, I didn't manage to do that. Could you say it again?"}
    return route, mc


def _decide_once(text, history, mems, on_text=None):
    cands = _screen_candidates(text)
    try:
        m = call(text, history, mems, cands, early=bool(on_text))
    except Exception:
        return "brain-error", None
    for tc in m.get("tool_calls") or []:
        f = tc.get("function") or {}
        args = f.get("arguments") or {}
        if isinstance(args, str):
            try: args = json.loads(args)
            except ValueError: args = {}
        mc = to_command(f.get("name"), args, text, cands)
        if mc: return "brain", mc
    calls = text_calls(m.get("content"))
    for name, args in calls:
        mc = to_command(name, args, text, cands)
        if mc: return "brain-text", mc
    if calls: return "brain-none", None   # a written call we couldn't use: never speak it
    if m.get("early_chat"): return "brain-chat", {"target": "say", "say": "", "converse": True}   # converse.py answers
    reply = clean_reply(m.get("content"))
    # early (the reply can be streamed): even a question kept back for clarify.vague is converse.py's to answer if it isn't one
    return ("brain-chat", {"target": "say", "say": reply, "converse": bool(on_text)}) if reply else ("brain-none", None)
