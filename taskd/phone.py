"""Alex's phone (the Karu Android app, ~/karu/android): what it syncs, and the voice commands only it can do.

The app pushes, with the token, to POST /phone/sync:
    {"kind": "location",     "items": [{"lat", "lon", "acc", "ts"}]}
    {"kind": "notification", "items": [{"key", "pkg", "app", "title", "text", "ts"}]}
    {"kind": "sms",          "items": [{"id", "address", "name", "body", "ts", "type": 1 in | 2 out, "read"}]}
    {"kind": "call",         "items": [{"id", "number", "name", "ts", "duration", "type": 1 in | 2 out | 3 missed}]}
    {"kind": "contacts",     "items": [{"id", "name", "numbers": [...], "emails": [...]}]}      whole list, replaces
    {"kind": "calendar",     "items": [{"id", "title", "start", "end", "all_day", "location", "cal"}]}  replaces
    {"kind": "apps",         "items": [{"pkg", "label"}]}                                       launcher apps, replaces
and shared photos to POST /phone/photo?name=... (raw bytes, data/phone_photos/). ts are epoch ms, as Android gives them.
GET /phone/state is what the app's settings show; GET /phone/karu.apk (no token: the browser downloads it) is the app;
POST /phone/crash (no token either) appends the app's crash traces to data/phone_crashes.log. Everything stays in ~/karu/data/phone.sqlite3; location,
notifications, texts and calls older than KEEP_DAYS are dropped.

answer(text) handles the phone-only commands for /phone/talk (api.py) before the normal pipeline: reading
notifications, texts and missed calls (never on the dashboard: they are private), "where's my phone", a contact's
number, and "text X ..." / "call X", which come back as an action the app carries out (a text only after Send).
"""
import os, re, json, time, sqlite3, threading, difflib, contextvars
import config, musicwords
from datetime import datetime
from zoneinfo import ZoneInfo
from fastapi import APIRouter, HTTPException, Request, Depends
import users
from fastapi.responses import FileResponse

DB = config.data("phone.sqlite3")   # The owner's Android phone's data
PHOTOS = config.data("phone_photos")
# Whose phone the data is: the owner's Android (DB, as before), the partner's iPhone (phone.partner.sqlite3: its contacts, calendar,
# position), Home none (an empty one). Set where a person's turn or sync comes in; background jobs read the owner's.
OWNER = contextvars.ContextVar("phone_owner", default="owner")
def _db_path(): return DB if OWNER.get() == "owner" else DB.replace("phone.sqlite3", f"phone.{OWNER.get()}.sqlite3")
TZ = config.TZ
KEEP_DAYS = 90
SELF_PKG = "net.karu.phone"   # the app's own notifications are not news
APK = config.root("android/app/build/outputs/apk/release/app-release.apk")
router = APIRouter()   # api.py includes this one with the token dependency (Alex's Android phone only)
house = APIRouter()    # any user's token: each person's own phone sync and photos (Robin's iPhone too)
public = APIRouter()   # the APK only: nothing secret in it, and the server is tailnet-only
_lock = threading.Lock()


def db():
    c = sqlite3.connect(_db_path(), timeout=30); c.row_factory = sqlite3.Row
    c.execute("PRAGMA journal_mode=WAL")
    c.executescript("""CREATE TABLE IF NOT EXISTS events(id INTEGER PRIMARY KEY AUTOINCREMENT, kind TEXT, key TEXT, ts INTEGER, data TEXT,
        UNIQUE(kind, key));
    CREATE INDEX IF NOT EXISTS events_kind_ts ON events(kind, ts);
    CREATE TABLE IF NOT EXISTS contacts(id TEXT PRIMARY KEY, name TEXT, numbers TEXT, emails TEXT);
    CREATE TABLE IF NOT EXISTS calendar(id TEXT PRIMARY KEY, title TEXT, start INTEGER, end INTEGER, all_day INTEGER, location TEXT, cal TEXT);
    CREATE TABLE IF NOT EXISTS apps(pkg TEXT PRIMARY KEY, label TEXT);
    CREATE TABLE IF NOT EXISTS notes(id INTEGER PRIMARY KEY AUTOINCREMENT, ts REAL, title TEXT, body TEXT, level TEXT, tag TEXT, tab TEXT);
    CREATE TABLE IF NOT EXISTS commands(id INTEGER PRIMARY KEY AUTOINCREMENT, ts REAL, expires REAL, action TEXT, delivered INTEGER DEFAULT 0);
    CREATE TABLE IF NOT EXISTS synced(kind TEXT PRIMARY KEY, at REAL, n INTEGER);""")
    return c


def _key(kind, it):
    if kind == "location": return str(it.get("ts"))
    if kind == "notification": return f'{it.get("key")}|{it.get("ts")}'
    return str(it.get("id"))


def store(kind, items):
    if kind not in ("location", "notification", "sms", "call", "contacts", "calendar", "apps"): raise HTTPException(400, "unknown kind")
    if not isinstance(items, list) or len(items) > 5000: raise HTTPException(400, "items must be a list (5000 max)")
    items = [it for it in items if isinstance(it, dict)]
    now = time.time()
    with _lock:
        c = db()
        if kind == "contacts":
            c.execute("DELETE FROM contacts")
            c.executemany("INSERT OR REPLACE INTO contacts VALUES(?,?,?,?)",
                          [(str(it.get("id")), str(it.get("name") or "")[:120], json.dumps(it.get("numbers") or []),
                            json.dumps(it.get("emails") or [])) for it in items])
        elif kind == "apps":
            c.execute("DELETE FROM apps")
            c.executemany("INSERT OR REPLACE INTO apps VALUES(?,?)",
                          [(str(it.get("pkg"))[:200], str(it.get("label") or "")[:80]) for it in items if it.get("pkg")])
        elif kind == "calendar":
            c.execute("DELETE FROM calendar")
            c.executemany("INSERT OR REPLACE INTO calendar VALUES(?,?,?,?,?,?,?)",
                          [(str(it.get("id")), str(it.get("title") or "")[:200], int(it.get("start") or 0), int(it.get("end") or 0),
                            int(bool(it.get("all_day"))), str(it.get("location") or "")[:200], str(it.get("cal") or "")[:80]) for it in items])
        else:
            c.executemany("INSERT OR REPLACE INTO events(kind,key,ts,data) VALUES(?,?,?,?)",
                          [(kind, _key(kind, it), int(it.get("ts") or now * 1000), json.dumps(it)[:20000]) for it in items])
            c.execute("DELETE FROM events WHERE ts<?", ((now - KEEP_DAYS * 86400) * 1000,))
        c.execute("INSERT OR REPLACE INTO synced VALUES(?,?,?)", (kind, now, len(items)))
        c.commit(); c.close()
    return len(items)


@house.post("/phone/sync")
def phone_sync(body: dict, me: dict = Depends(users.member)):
    if me["id"] == "home": raise HTTPException(403, "the dashboard has no phone to sync")
    OWNER.set(me["id"])   # (into that person's own phone data)
    return {"stored": store(str(body.get("kind") or ""), body.get("items"))}


@house.post("/phone/photo")
async def phone_photo(request: Request, name: str = "photo.jpg", me: dict = Depends(users.member)):
    if me["id"] == "home": raise HTTPException(403, "the dashboard has no phone")
    folder = PHOTOS if me["id"] == "owner" else PHOTOS + "-" + me["id"]   # (each person's phone photos apart)
    data = await request.body()
    if len(data) > 30 * 1024 * 1024: raise HTTPException(413, "photo too large (30 MB max)")
    base = re.sub(r"[^A-Za-z0-9._ -]+", "_", os.path.basename(name))[:80] or "photo.jpg"
    base = datetime.now(TZ).strftime("%Y%m%d-%H%M%S-") + base
    os.makedirs(folder, exist_ok=True)
    with open(os.path.join(folder, base), "wb") as f: f.write(data)
    return {"name": base}


@public.get("/phone/karu.apk")
def phone_apk():
    if not os.path.exists(APK): raise HTTPException(404, "not built yet: cd ~/karu/android && ./gradlew assembleRelease")
    return FileResponse(APK, media_type="application/vnd.android.package-archive", filename="karu.apk",
                        headers={"Cache-Control": "no-cache"})


CRASHES = config.data("phone_crashes.log")


@router.post("/phone/wake-status")
def phone_wake_status(body: dict):
    """What "Hey Karu" is doing on the phone (WakeService), for tuning and for telling what's wrong: no sound, no words."""
    keep = {k: body.get(k) for k in ("version", "state", "peak", "fed", "hits", "test_hits", "periodic", "last_run_stage", "word", "sensitivity", "checks", "rejects", "fails", "dropped")}
    path = config.data("wake_status.log")
    if os.path.exists(path) and os.path.getsize(path) > 1_000_000: os.replace(path, path + ".old")
    with open(path, "a") as f: f.write(f"{datetime.now(TZ):%Y-%m-%d %H:%M:%S} {json.dumps(keep)}\n")
    return {"ok": True}


@router.post("/phone/drive-status")
def phone_drive_status(body: dict):
    """Why drive mode didn't come when the phone was held sideways (DriveMode, TalkActivity): one line a minute at most."""
    keep = {k: str(body.get(k) or "")[:120] for k in ("version", "why", "front", "media")}
    path = config.data("drive_status.log")
    if os.path.exists(path) and os.path.getsize(path) > 1_000_000: os.replace(path, path + ".old")
    with open(path, "a") as f: f.write(f"{datetime.now(TZ):%Y-%m-%d %H:%M:%S} {json.dumps(keep)}\n")
    return {"ok": True}


@public.post("/phone/crash")
async def phone_crash(request: Request):
    """The app's crash trace (App.java), sent before it dies -- no token, it may crash before it has one."""
    text = (await request.body())[:20000].decode("utf-8", "replace")
    if os.path.exists(CRASHES) and os.path.getsize(CRASHES) > 1_000_000: return {"ok": False}
    with open(CRASHES, "a") as f: f.write(f"==== {datetime.now(TZ):%Y-%m-%d %H:%M:%S} {config.TZ_NAME}\n{text}\n")
    return {"ok": True}


# ---------------- notifications to the phone (the app waits on /phone/inbox) ----------------

def notify(title, body="", level="info", tag="", tab=""):
    """A notification on the owner's phone through the Karu app. level: info | ok | warn | bad. tag: a newer note with the
    same tag replaces the older one on the phone. tab: the app screen it opens (server, calendar, ...)."""
    with _lock:
        c = db()
        c.execute("INSERT INTO notes(ts,title,body,level,tag,tab) VALUES(?,?,?,?,?,?)",
                  (time.time(), str(title)[:120], str(body)[:600], level, str(tag)[:80], tab))
        c.execute("DELETE FROM notes WHERE ts<?", (time.time() - 30 * 86400,))
        c.commit(); c.close()


@router.post("/phone/notify")
def phone_notify(body: dict):
    """For scripts and automations: {"title", "body"?, "level"?, "tag"?, "tab"?}."""
    if not str(body.get("title") or "").strip(): raise HTTPException(400, "title is required")
    notify(body["title"], body.get("body") or "", str(body.get("level") or "info")[:8], body.get("tag") or "", str(body.get("tab") or "")[:20])
    return {"ok": True}


@router.delete("/phone/notes/{nid}")
def phone_note_delete(nid: int):
    """The owner removed a note by hand (the app's Server screen): gone from the recent alerts for good."""
    with _lock:
        c = db(); n = c.execute("DELETE FROM notes WHERE id=?", (nid,)).rowcount; c.commit(); c.close()
    if not n: raise HTTPException(404, "no such note")
    return {"ok": True}


@router.delete("/phone/notes")
def phone_notes_clear(tab: str = ""):
    """Clear all (tab=server: only the server's). The inbox's ids keep counting, so nothing is sent again."""
    with _lock:
        c = db()
        n = c.execute("DELETE FROM notes WHERE tab=?", (tab,)).rowcount if tab else c.execute("DELETE FROM notes").rowcount
        c.commit(); c.close()
    return {"removed": n}


# ---------------- things to do on the phone, asked for at home (the app collects them with its notes) ----------------

# how long an action is still worth doing if the phone only picks it up late (a timer 5 minutes late is wrong)
EXPIRES = {"timer": 120, "media": 60, "open": 60, "show_alarms": 60, "play": 300, "call": 600, "wa_call": 600, "sms": 1800, "announce": 600,
           "alarm": 6 * 3600, "calendar_add": 86400}
LAST_POLL = [0.0]


def queue(action):
    with _lock:
        c = db()
        c.execute("INSERT INTO commands(ts,expires,action) VALUES(?,?,?)",
                  (time.time(), time.time() + EXPIRES.get(action.get("type"), 300), json.dumps(action)))
        c.execute("DELETE FROM commands WHERE expires<?", (time.time() - 86400,))
        c.commit(); c.close()


def phone_online():
    """The app waits on /phone/inbox all the time; no wait for 2 minutes means it's off or out of reach."""
    return time.time() - LAST_POLL[0] < 120


def _take_commands(c):
    rows = [dict(r) for r in c.execute("SELECT id, action FROM commands WHERE delivered=0 AND expires>? ORDER BY id", (time.time(),))]
    if rows:
        c.executemany("UPDATE commands SET delivered=1 WHERE id=?", [(r["id"],) for r in rows]); c.commit()
    return [json.loads(r["action"]) for r in rows]


@router.get("/phone/inbox")
async def phone_inbox(after: int = -1, wait: int = 50):
    """Notes newer than `after`, and things to do asked for at home, waiting up to `wait` s for one (long poll).
    after=-1: just the newest note id, so a freshly installed app doesn't show a month of old alerts."""
    import asyncio
    wait = max(0, min(wait, 55))
    for i in range(wait * 2 + 1):
        LAST_POLL[0] = time.time()
        with _lock:
            c = db()
            try:
                cmds = _take_commands(c)
                if after < 0:
                    return {"notes": [], "commands": cmds, "last": c.execute("SELECT coalesce(max(id),0) FROM notes").fetchone()[0]}
                rows = [dict(r) for r in c.execute("SELECT * FROM notes WHERE id>? ORDER BY id LIMIT 20", (after,))]
            finally:
                c.close()
        if rows or cmds: return {"notes": rows, "commands": cmds, "last": rows[-1]["id"] if rows else after}
        if i < wait * 2: await asyncio.sleep(0.5)
    return {"notes": [], "commands": [], "last": after}


def remote(text):
    """Karu at home (the dashboard, the web app) asked for something on the owner's phone: (say, action) with the action
    queued for the app, or None. Texts and calls wait on the phone for the owner's tap."""
    r = answer(text, home=True)
    if not r: return None
    say, act = r
    if not act or (act.get("type") == "tab" and act.get("tab") != "photos"): return say, None
    kind = act["type"]
    if kind == "sms": say = f"Your phone has the text to {act['name']} ready: tap Send there."
    elif kind == "call": say = f"Your phone is ready to call {act['name']}: tap the notification."
    elif kind == "wa_call": say = f"Your phone is ready to call {act['name']} on WhatsApp: tap the notification."
    elif kind in ("alarm", "timer"): say = say.rstrip(".") + " on your phone."
    elif kind == "tab": say = "Showing your photos" + (f" of {act['q']}" if act.get("q") else "") + " on your phone."
    elif kind in ("media", "open", "play"): say = say.rstrip(".").replace(" on your phone", "").replace(", on your phone now", "") + " on your phone."
    queue(act)
    if not phone_online(): say += " Your phone seems to be offline; it'll happen when it's back, if it's still in time."
    return say, act


@router.get("/phone/server")
def phone_server():
    import monitor
    s = monitor.snapshot()
    c = db()
    s["recent"] = [dict(r) for r in c.execute("SELECT * FROM notes WHERE tab='server' ORDER BY id DESC LIMIT 15")]
    c.close()
    return s


@router.get("/phone/state")
def phone_state():
    c = db()
    out = {"synced": {r["kind"]: {"at": r["at"], "n": r["n"]} for r in c.execute("SELECT * FROM synced")},
           "contacts": c.execute("SELECT count(*) FROM contacts").fetchone()[0],
           "location": _last(c, "location")}
    c.close(); return out


# ---------------- reading it back (voice, from the phone only) ----------------

def _last(c, kind):
    r = c.execute("SELECT data FROM events WHERE kind=? ORDER BY ts DESC LIMIT 1", (kind,)).fetchone()
    return json.loads(r[0]) if r else None


def _recent(c, kind, since_ms, limit=50):
    return [json.loads(r[0]) for r in
            c.execute("SELECT data FROM events WHERE kind=? AND ts>=? ORDER BY ts DESC LIMIT ?", (kind, since_ms, limit))]


def _when(ts_ms):
    d = datetime.fromtimestamp(ts_ms / 1000, TZ); now = datetime.now(TZ)
    if d.date() == now.date(): return "at " + d.strftime("%H:%M")
    if (now.date() - d.date()).days == 1: return "yesterday at " + d.strftime("%H:%M")
    return d.strftime("on %a %d %b at %H:%M")


def _ago(ts_ms):
    m = int((time.time() * 1000 - ts_ms) / 60000)
    return "just now" if m < 2 else f"{m} minutes ago" if m < 90 else f"{round(m / 60)} hours ago" if m < 36 * 60 else _when(ts_ms)


def _norm(s): return re.sub(r"[^a-z0-9 ]+", "", (s or "").lower()).strip()


def find_contact(c, name, close=True):
    """Best contact for a spoken name: exact full or first name, then a name starting with it, then a close spelling
    (Whisper's "Robyn" for Robin). None when nothing is close enough -- a wrong number is worse than asking again."""
    want = _norm(name)
    if not want: return None
    rows = [dict(r) for r in c.execute("SELECT * FROM contacts WHERE numbers!='[]'")]
    for test in (lambda n: n == want, lambda n: n.split(" ")[0] == want, lambda n: n.startswith(want + " ")):
        hits = [r for r in rows if test(_norm(r["name"]))]
        if len(hits) == 1: return hits[0]
    names = {}
    for r in rows:
        n = _norm(r["name"]); names.setdefault(n, r); names.setdefault(n.split(" ")[0], r)
    near = difflib.get_close_matches(want, list(names), n=1, cutoff=0.75) if close else []
    return names[near[0]] if near else None


def _number(r): return (json.loads(r["numbers"]) or [""])[0]


def _sms_from(it): return it.get("name") or it.get("address") or "someone"


SERVER_RE = re.compile(r"\b(?:server status|status of (?:the )?server|how(?:'?s| is) (?:the |my )?server(?: doing)?|is (?:the )?server (?:ok|okay|fine|alright|running)|server health)\b", re.I)
PLAY_PHONE_RE = re.compile(r"^(?P<verb>play|put on|turn on|switch on|start|tune in(?: to)?)(?: (?P<q>.+?))? (?:on|in|from|through) (?:my |the |this )?phone$", re.I)
PHOTOS_RE = re.compile(r"^(?:show|find|search(?: for)?|look for|get|give|open)(?: me)? (?:my |the |some |a |an |any )?(?:photos?|pictures?|pics?|images?)"
                       r"(?: (?:of|from|with|at|in|where|on))?(?: (?P<q>.+?))?(?: on (?:my |the )?phone)?$", re.I)
# the drive (Files tab): "find my passport scan", "find the file called lease", "look for invoice in my drive"
FILLER = "scan|scans|scanned|file|files|document|documents|doc|docs|pdf|copy"   # dropped: the drive's search matches any word
FILE_WORDS = FILLER + "|contract|invoice|invoices|receipt|receipts|statement|certificate|cv|resume|passport|ticket|tickets|spreadsheet"
FILES_RE = re.compile(r"^(?:find|search(?: for)?|look for|open|show(?: me)?|get)(?: me)? (?:my |the |a )?(?:"
                      r"(?:files?|documents?|docs?) (?:called |named |about |for |with )?(?P<q1>.+)"
                      r"|(?P<q2>.+?) (?:in|on|from) (?:my |the )?(?:karu )?(?:drive|files)"
                      rf"|(?P<q3>(?:.+ )?(?:{FILE_WORDS})))$", re.I)


def _files(t):
    m = FILES_RE.match(t)
    if not m: return None
    q = m["q1"] or m["q2"] or m["q3"]
    words = [w for w in q.split() if not re.fullmatch(r"my|the|a|of", w, re.I)]
    words = [w for w in words if not re.fullmatch(FILLER, w, re.I)] or words   # "find the scan": then it's the name
    if not words or re.fullmatch(r"files|documents|docs|drive", " ".join(words), re.I):
        return "Here are your files.", {"type": "tab", "tab": "files"}
    q = " ".join(words)
    return f"Looking in your drive for “{q}”.", {"type": "tab", "tab": "files", "q": q}


# a link to a drive file (share.py): "share the lease for 2 days", "send me a link to my passport scan", "make a link for invoice 2025"
NUM = {"a": 1, "an": 1, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "ten": 10, "fourteen": 14, "thirty": 30}
FOR = r"(?: for (?P<n>\d+|" + "|".join(NUM) + r") (?P<u>hours?|days?|weeks?|months?))?"
SHARE_RE = re.compile(r"^(?:(?:share|send|make|create|give|get)(?: me| us)? (?:a |the )?(?:share )?link (?:to|for|of) (?P<q1>.+?)"
                      r"|share (?P<q2>.+?)(?= with a link| for \S+ (?:hours?|days?|weeks?|months?)$)(?: with a link)?)" + FOR + "$", re.I)
UNIT_H = {"hour": 1, "day": 24, "week": 168, "month": 720}


def _drive_find(words, limit=5):
    """Files under ~/drive whose names hold every word (hidden folders skipped), newest first; only those the one
    talking may see (users.speaker, drive.py)."""
    import share, users, drive
    who, hits = users.speaker(), []
    for top, dirs, files in os.walk(share.DRIVE):
        dirs[:] = [d for d in dirs if not d.startswith(".")]
        for f in files:
            low = f.lower()
            if not f.startswith(".") and all(w in low for w in words):
                p = os.path.join(top, f)
                rel = "/" + os.path.relpath(p, share.DRIVE)
                if drive.can_read(who, rel): hits.append((os.path.getmtime(p), rel))
    return [p for _, p in sorted(hits, reverse=True)[:limit]]


def _share_link(t):
    m = SHARE_RE.match(t)
    if not m: return None
    import share
    q = m["q1"] or m["q2"]
    words = [w.lower() for w in re.findall(r"[\w'-]+", q) if not re.fullmatch(r"my|the|a|an|of|file|document|doc|in|from|drive|karu", w, re.I)]
    words = [w for w in words if not re.fullmatch(FILLER, w)] or words
    if not words: return "Which file should I make a link to?", None
    n = m["n"]
    hours = (int(n) if n.isdigit() else NUM[n.lower()]) * UNIT_H[m["u"].lower().rstrip("s")] if n else 24
    if hours > share.MAX_HOURS: return "A link can last 30 days at most.", None
    found = _drive_find(words)
    what = " ".join(words)
    if not found: return f"I couldn't find “{what}” in your drive.", None
    if len(found) > 1:
        return (f"There are {len(found)}{'+' if len(found) == 5 else ''} files like “{what}”. Hold the one you mean in Files and pick Share a link.",
                {"type": "tab", "tab": "files", "q": what})
    import users
    try: r = share.make(found[0], hours, by="voice", who=users.speaker())
    except Exception as e: return f"I couldn't make the link: {getattr(e, 'detail', e)}.", None
    return f"Here's a link to {r['name']}, it works until {r['until']}.", {"type": "share_text", "text": r["url"], "title": r["name"]}


ON_PHONE_RE = re.compile(r"\b(?:on|in|from|to) (?:my|the|(?:" + config.OWNER_RE + r")'?s) phone\b", re.I)
POLITE_RE = re.compile(r"^(?:(?:can|could|would|will) you(?: please)?|please|just|i want(?: you)? to|i'?d like(?: you)? to|let'?s|go ahead and)\s+", re.I)
MUSICISH_RE = re.compile(r"^(?:the |some |my )?(?:music|songs?|radio|tunes|playlist|mix)$", re.I)
PLAIN_PLAY_RE = re.compile(r"^(?:(?:play|put on) (?!it\b|this\b|that\b|the next\b|next\b|previous\b)(?!.*\b(?:youtube|video|radio|recipe)\b)(?P<q>.+?)"
                           r"|(?:turn|tur|tune|switch) on (?:the |some |my )?music|(?:start|tune in(?: to)?|sing(?: me)?) (?:the |some |my )?music)$", re.I)
# (tune on / tur on: how Whisper writes "turn on" in the owner's accent; "can you sing some music?" wants music too)
MOVE_TO_PHONE_RE = re.compile(r"^(?:turn|switch|put|move|bring|send|play|continue)(?: it| this| that| the music| the song| this song| that song)"
                              r"(?: over)?(?: on)? (?:on|to|onto|in) (?:my |the )?phone$", re.I)


def _house_can_play():
    """Would music asked for on the phone be heard in the house? The owner is home and the dashboard is playing along."""
    try:
        import music
        return _owner_home() and music.player_online()
    except Exception:
        return _owner_home()


def _owner_home():
    """Is the owner at home (Home Assistant)? Unknown counts as home: then the house plays, as it always did."""
    try:
        import autobridge
        ppl = autobridge.people().get("people", [])
        me = next((p for p in ppl if p["name"].lower() == "owner"), None)
        return True if me is None else bool(me["home"])
    except Exception:
        return True


SMS_RE = re.compile(r"^(?:karu,? )?(?:send )?(?:a )?(?:text|message|sms)(?: to)? (?P<rest>.+)$", re.I)
SMS_SEP_RE = re.compile(r"^(?P<who>[\w' -]+?)(?:,| saying| that|:) (?P<body>.+)$", re.I)
CALL_RE = re.compile(r"^(?:karu,? )?(?:call|phone|ring|dial) (?!me\b)(?P<who>[\w' -]+?)(?: on (?:the )?phone| now| please)?[.!?]*$", re.I)
NUMBER_RE = re.compile(r"^(?:karu,? )?what(?:'s| is) (?P<who>[\w' -]+?)(?:'s|s') (?:phone )?number\??$", re.I)
NOTIF_RE = re.compile(r"\b(notifications?|what did i miss|anything new|what'?s new on my phone)\b", re.I)
TEXTS_FROM_RE = re.compile(r"\b(?:texts?|sms|messages) from (?P<who>[\w' -]+)", re.I)
TEXTS_RE = re.compile(r"\b(?:read|any|new|unread|latest|last)\b.*\b(?:texts?|sms|text messages)\b", re.I)
CALLS_RE = re.compile(r"\b(?:missed calls?|who called(?: me)?|any calls|recent calls)\b", re.I)
WHERE_RE = re.compile(r"\b(?:where(?:'s| is) my phone|where am i)\b", re.I)


# Whisper hears WhatsApp as "what's up" too, so that counts where it can only mean the app
WA = r"(?:whats ?app|what'?s ?app|what'?s ?up|whatsup)"
WA_PKGS = ("com.whatsapp", "com.whatsapp.w4b")
WA_CALL_RE = re.compile(r"^(?:(?:make|start|place|do)\s+)?(?:a\s+|an\s+)?(?:(?P<v1>video)\s+)?(?:" + WA + r"\s+)?(?:(?P<v2>video)\s+)?call(?:\s+to)?\s+(?P<who>[\w' -]+?)"
                        r"(?:\s+(?:on|in|over|through|via|with|using)\s+(?P<on>" + WA + r")(?:\s+(?P<v3>video))?)?$"
                        r"|^(?:give|ring)\s+(?P<who2>[\w' -]+?)\s+(?:a\s+(?:(?P<v4>video)\s+)?call\s+)?(?:on|over|through|via)\s+" + WA + r"$", re.I)
WA_FROM_RE = re.compile(r"^(?:what|anything)\s+(?:did|does|has|is)\s+(?P<who>[\w' -]+?)\s+(?:say|said|saying|write|wrote|writing|send|sent|want|wants|tell me|told me)(?:\s+(?:me|to me))?(?:\s+on\s+" + WA + r")?$"
                        r"|^(?:did|has)\s+(?P<who2>[\w' -]+?)\s+(?:say|write|text|message|reply|replied|answer|answered|send)(?:\s+(?:me|anything|back))*(?:\s+on\s+" + WA + r")?$"
                        r"|^(?:(?:read|check|show(?:\s+me)?|are there|do i have|did i get|have i got)\s+)?(?:(?:my|the|any|new|latest|last)\s+)*(?:(?:" + WA + r"\s+)?messages?|anything|" + WA + r"s?)\s+from\s+(?P<who3>[\w' -]+?)(?:\s+on\s+" + WA + r")?$"
                        r"|^read\s+(?P<who4>[\w' -]+?)'s\s+(?:last\s+|latest\s+)?messages?$", re.I)
WA_ANY_RE = re.compile(r"^(?:(?:read|check|show(?:\s+me)?|are there|do i have|did i get|have i got)\s+)?(?:(?:my|the|any|new|unread|latest)\s+)*(?:"
                       + WA + r"(?:\s+messages?)?|messages?(?:\s+(?:on|in)\s+" + WA + r")?)$"
                       r"|^(?:anything new|what'?s new|anything)\s+(?:on|in)\s+" + WA + r"$", re.I)
NOT_A_PERSON = {"you", "it", "he", "she", "they", "that", "this", "we", "i", "someone", "somebody", "anyone", "people", "the", "karu"}
ANNOUNCE_OFF_RE = re.compile(r"^(?:stop|quit|don'?t|do not)\s+(?:read|reading|announc\w+|tell\w*(?:\s+me)?)\s+(?:my\s+|the\s+|me\s+)*(?:" + WA + r"\s+)?messages(?:\s+(?:out loud|aloud))?$"
                             r"|^(?:mute|silence)\s+(?:my\s+|the\s+)?(?:" + WA + r"\s+)?messages$", re.I)
ANNOUNCE_ON_RE = re.compile(r"^(?:start\s+)?(?:read|reading|announce|announcing|tell(?:ing)? me)\s+(?:my\s+|the\s+|me\s+)*(?:new\s+)?(?:" + WA + r"\s+)?messages\s+(?:out loud|aloud|when they (?:come|arrive)(?:\s+in)?|as they (?:come|arrive)(?:\s+in)?)$", re.I)
WA_MEDIA = {"📷": "a photo", "🎥": "a video", "📹": "a video", "🎤": "a voice message", "🎵": "an audio message", "📄": "a document", "📍": "a location",
            "👤": "a contact", "📊": "a poll", "👾": "a GIF", "🖼": "a sticker"}


def _wa_who(title):
    """(person, group or "") from a WhatsApp notification's title: "Tom", "Family: Tom", "Family (3 messages): Tom"."""
    t = re.sub(r"[^\w\s:'().,&-]", "", title or "").strip()
    group, sep, person = t.partition(": ")
    if not sep: return re.sub(r"\s*\(\d+ messages?\)$", "", t).strip(), ""
    return person.strip(), re.sub(r"\s*\(\d+ messages?\)$", "", group).strip()


def _wa_body(x):
    """What a message did, to follow a name: "said: I'm ready to go.", "sent a photo.", "said in Family: Dinner?" """
    group = _wa_who(x.get("title"))[1]; where = f" in {group}" if group else ""
    text = " ".join((x.get("text") or "").split())
    for mark, what in WA_MEDIA.items():
        if text.startswith(mark):
            rest = re.sub(r"^(?:photo|video|voice message|audio|document|location|contact|poll|gif|sticker|sent an? \w+)\b.*$", "", text[len(mark):].strip(" ️"), flags=re.I).strip()
            return f"sent {what}{where}" + (f": {rest}" if rest else ".")
    clean = re.sub(r"[^\w\s.,;:!?'\"()/%&@+-]", "", text).strip()
    if not clean: return f"sent an emoji{where}."
    return f"said{where}: {clean}" + ("" if clean[-1] in ".!?" else ".")


def _wa_messages(c, hours):
    """WhatsApp messages as Karu saw them in notifications, newest first, without repeats of the same text."""
    seen, out = set(), []
    for x in _recent(c, "notification", (time.time() - hours * 3600) * 1000, 400):
        if x.get("pkg") not in WA_PKGS or (x.get("title") or "").strip().lower() == "whatsapp": continue
        k = (x.get("title"), x.get("text"))
        if k not in seen and x.get("text"):
            seen.add(k); out.append(x)
    return out


def _whatsapp(c, t):
    """WhatsApp by voice: calls, and what people wrote. Only what reached the phone as a notification is known here
    (a muted chat, or one read in WhatsApp as it came in, isn't)."""
    if ANNOUNCE_OFF_RE.match(t): return "OK, I won't read new messages out loud.", {"type": "announce", "on": False}
    if ANNOUNCE_ON_RE.match(t): return "OK, I'll read new WhatsApp messages out loud.", {"type": "announce", "on": True}
    m = WA_CALL_RE.match(t)
    if m and (m["on"] or m["who2"] or re.search(WA, t, re.I)):
        name = (m["who"] or m["who2"]).strip()
        r = find_contact(c, name)
        if not r: return f"I couldn't find {name} in your contacts.", None
        video = bool(m["v1"] or m["v2"] or m["v3"] or m["v4"])
        return f"{'Video calling' if video else 'Calling'} {r['name']} on WhatsApp.", \
            {"type": "wa_call", "name": r["name"], "contact": r["id"], "video": video}
    m = WA_FROM_RE.match(t)
    if m:
        who = (m["who"] or m["who2"] or m["who3"] or m["who4"]).strip()
        if who.lower() in NOT_A_PERSON: return None   # "what did you say": not about a message
        r = find_contact(c, who); wants = [_norm(who)] + ([_norm(r["name"]), _norm(r["name"]).split(" ")[0]] if r else [])
        msgs = [x for x in _wa_messages(c, 72) if any(w and w in _norm(_wa_who(x.get("title"))[0]) for w in wants)][:3]
        name = who[:1].upper() + who[1:]
        if msgs:
            parts = [_wa_body(x) for x in reversed(msgs)]
            newest = msgs[0]["ts"]
            return (f"{name} {parts[0]}" + "".join(f" Then {x}" for x in parts[1:])
                    + (f" That was {_when(newest)}." if time.time() - newest / 1000 > 3600 else "")), None
        if r and not (m["who3"] or m["who4"]):   # "what did Mom say": a text counts too
            texts = [x for x in _recent(c, "sms", (time.time() - 3 * 86400) * 1000, 200)
                     if x.get("type") == 1 and any(w and w in _norm(_sms_from(x)) for w in wants)]
            if texts: return f"{name} texted, {_when(texts[0]['ts'])}: {texts[0].get('body', '')}", None
            return f"I haven't seen anything from {name} in the last three days.", None
        if re.search(WA, t, re.I): return f"No WhatsApp messages from {name} in the last three days.", None
        return None   # someone not in the contacts ("what did the president say"), or a text: not for here
    if WA_ANY_RE.match(t) and not re.fullmatch(WA, t, re.I):
        msgs = _wa_messages(c, 12)
        if not msgs: return "No WhatsApp messages in the last twelve hours.", None
        by = {}
        for x in msgs: by.setdefault(_wa_who(x.get("title"))[0], []).append(x)
        lines = [f"{p} {_wa_body(xs[0])}" for p, xs in list(by.items())[:5]]
        rest = len(by) - len(lines)
        return " ".join(lines) + (f" And {rest} more." if rest > 0 else ""), None
    return None


_KARU_WORD = r"(?:hey,? )?(?:karu|caru|karoo)"
WAKE_ON_RE = re.compile(r"^(?:(?:turn|switch) on|start|enable) (?:the )?(?:always listening|listening(?: for " + _KARU_WORD + r")?|" + _KARU_WORD + r"|wake word)$"
                        r"|^(?:always|keep|start) listen(?:ing)?(?: for " + _KARU_WORD + r")?$|^listen for " + _KARU_WORD + r"$", re.I)
WAKE_OFF_RE = re.compile(r"^(?:(?:turn|switch) off|disable) (?:the )?(?:always listening|listening(?: for " + _KARU_WORD + r")?|" + _KARU_WORD + r"|wake word)$"
                         r"|^stop (?:always )?listening(?: for " + _KARU_WORD + r")?$", re.I)


# what the phone's small Whisper tends to mishear, in words that can only have meant this
LOCAL_SLIPS = [(re.compile(r"\b(?:post|pulse|paws|pose) (?=(?:the |this )?(?:music|song|track)\b)", re.I), "pause ")]


def from_phone_ears(text, media=""):
    """The phone's own Whisper heard this (it's less sure of names than the server's). (say, action) when that's enough for
    a command, or None to ask for the audio: not a command, or the exact words matter (a message, a name, a song)."""
    import agenda, control
    for rx, to in LOCAL_SLIPS: text = rx.sub(to, text)
    t = _plain(text)
    p = agenda.parse(t)
    if (p and p.get("action") == "add") or SMS_RE.match(t) or WA_FROM_RE.match(t) or control.WA_SEND_RE.match(t): return None
    moving = bool(MOVE_TO_PHONE_RE.match(t))
    r = answer(text, media)
    if not r: return None
    a = r[1] or {}
    kind = a.get("type")
    if kind in ("sms", "call", "wa_call"): return None
    if kind == "control" and control.SESS.get(a.get("session"), {}).get("direct") is None:   # a goal: what it types has to be what was said
        control.SESS.clear()
        return None
    if kind == "play" and a.get("label") != "Shuffle" and not moving: return None
    return r


# said to cut Karu off while he answers (the app's X-Phone-Cut): nothing more to do. As wake.js's STOP_RE and TalkActivity.STOP
STOP_RE = re.compile(r"^(?:(?:ok|okay|no|oh|hey|please|karu|flick)\s+)*(?:stop(?:\s+(?:it|that|talking|there))?|be quiet|quiet|shut up|"
                     r"enough|that(?:s| is) enough|wait|hold on|cancel|never ?mind|shh+|silence|ok thanks|thanks thats (?:it|enough)|got it)"
                     r"(?:\s+(?:please|karu|now|then))*$")


# a sentence that isn't over yet ("..., and...", "um", "we need to walk Rex and probably"): Karu waits for the rest
# instead of answering half of it. As wake.js's unfinished() and Recorder.unfinished()
UNFINISHED_WORDS = set("""and but or so because cause um uh er erm hmm like the a an to with of for then if when that which my our
 your his her their is are was were i we you also plus maybe probably just well actually basically about from at in on""".split())


def unfinished(text):
    t = str(text or "").strip()
    if not t: return False
    if re.search(r"(?:\.\.\.|…|,|-)$", t): return True
    if re.search(r"[?!]$", t): return False   # a question is over ("what's the weather like?")
    w = re.sub(r"[^a-z' ]+", " ", t.lower()).split()
    return bool(w) and w[-1].strip("'") in UNFINISHED_WORDS


def stop_only(text):
    t = re.sub(r"\s+", " ", re.sub(r"[^a-z0-9 ]+", " ", re.sub(r"['\u2019]", "", str(text or "").lower()))).strip()
    return bool(STOP_RE.match(t))


def _plain(text):
    """The words of a command: no "hey Karu", no "can you please"."""
    t = text.strip().rstrip(".!? ")
    t = re.sub(r"^(?:(?:hey|hi|hei|ok|okay),?\s+)?karu[,:!.]?\s+", "", t, flags=re.I)
    # after a "hey", how the phone's smaller Whisper also writes the name ("Hey Caro, can you ...")
    t = re.sub(r"^(?:hey|hi|hei|hay|he|ok|okay),?\s+(?:caru|karo|caro|karoo|caroo|karou|carou|karru|kuru|curu)[,:!.]?\s+", "", t, flags=re.I)
    t = re.sub(r",?\s+karu$", "", t, flags=re.I)   # "just put any music, Karu"
    for _ in range(2): t = POLITE_RE.sub("", t).rstrip(".!? ")   # "can you please ...", as people say it
    return t


def answer(text, media="", home=False):
    """(say, action) for a phone command, or None to let the normal pipeline have it. media is what the phone
    says is playing on it ("playing:Spotify", "paused:Spotify" or ""), for "pause" / "next". home: asked at home
    (remote()): the app's own screens don't exist there, the calendar is Karu's, and the phone's music and apps
    only when it says "on my phone"."""
    import clarify
    t = _plain(clarify.resolve(text))   # the answer to Karu's "this or that?" is the request it picks
    on_phone = bool(ON_PHONE_RE.search(t))
    import control
    if not home and (r := control.answers(t)): return r
    c = db()
    try:
        if SERVER_RE.search(t):
            import monitor
            return monitor.say_status(), None
        if MOVE_TO_PHONE_RE.match(t):
            import hub
            return hub.house_to_phone()
        m = PLAY_PHONE_RE.match(t)
        if m and (m["verb"].lower() in ("play", "put on") or not m["q"] or MUSICISH_RE.match(m["q"])):
            import hub
            return hub.play_on_phone(m["q"] or "")
        m = PHOTOS_RE.match(t)
        if m:
            q = (m["q"] or "").strip()
            return ("Here are your photos" + (f" of {q}" if q else "") + "."), {"type": "tab", "tab": "photos", "q": q}
        m = PLAIN_PLAY_RE.match(t)
        if m and not home:   # asked on the phone: "play X" means here (the owner), whether or not the house could
            import hub
            return hub.play_on_phone(m["q"] or "")
        r = _whatsapp(c, t)
        if r: return r
        if not home and (r := control.whatsapp_send(c, t)): return r
        if not home and WAKE_ON_RE.match(t): return "OK, I'm listening for Hey Karu now.", {"type": "wake", "on": True}
        if not home and WAKE_OFF_RE.match(t): return "OK, I've stopped listening for Hey Karu.", {"type": "wake", "on": False}
        if time.time() - _alarm_asked.get(home, 0) < 120 and (r := _alarm_followup(t)):
            _alarm_asked[home] = time.time()   # "I set 330 today", "what about 3.30pm?" after "What time...?"
            return r
        if home:
            # what the phone plays isn't known here: "pause on my phone" just goes, the phone does what it can
            r = _alarm(t) or (_media(t, "playing:") if on_phone else None) or (_open(c, t, apps_only=True) if on_phone else None)
        else:
            r = _share_link(t) or _files(t) or _alarm(t) or _cant_hear(t, media) or _media(t, media) \
                or ((c_ := video_cmd(t)) and media_action(c_, t, media)) or _video(t) or _phone_music(t) or _calendar(c, t) or _open(c, t)   # (video_cmd: "next video please")
        if r:
            if r[1] and r[1].get("type") == "alarm" or r[0].startswith("What time should I set the alarm"):
                _alarm_asked[home] = time.time()
            return r
        m = SMS_RE.match(t)
        if m:
            # "text the partner, ..." / "... saying ..." name the split; "text the partner I'm late" doesn't, so try 1-3 name words
            sep = SMS_SEP_RE.match(m["rest"]); words = m["rest"].split()
            tries = [(sep["who"], sep["body"])] if sep else []
            tries += [(" ".join(words[:n]), " ".join(words[n:])) for n in (2, 1, 3) if len(words) > n]
            # a close spelling only for one word: "The partner I" isn't a misheard the partner, the "I" starts the message
            r, body = next(((r, b) for w, b in tries if (r := find_contact(c, w, close=" " not in w or bool(sep)))), (None, ""))
            if not r: return f"I couldn't find {(sep['who'] if sep else words[0])} in your contacts.", None
            body = body.strip()
            body = body[0].upper() + body[1:]
            return (f"Text {r['name']}: “{body}”. Send it?",
                    {"type": "sms", "name": r["name"], "number": _number(r), "body": body})
        m = CALL_RE.match(t)
        if m:
            r = find_contact(c, m["who"])
            if r: return f"Calling {r['name']}.", {"type": "call", "name": r["name"], "number": _number(r)}
            return None   # "call it a day", "ring the bell": not a contact, so not for the phone
        m = NUMBER_RE.match(t)
        if m:
            r = find_contact(c, m["who"])
            if r: return f"{r['name']}: {', '.join(json.loads(r['numbers']))}.", None
            return f"I couldn't find {m['who']} in your contacts.", None
        if WHERE_RE.search(t):
            loc = _last(c, "location")
            if not loc: return "Your phone hasn't sent me a location yet.", None
            return (f"Your phone was at {loc['lat']:.5f}, {loc['lon']:.5f} (within {round(loc.get('acc') or 0)} m), "
                    f"{_ago(loc['ts'])}.", None)
        if CALLS_RE.search(t):
            calls = _recent(c, "call", (time.time() - 2 * 86400) * 1000, 8)
            missed = [x for x in calls if x.get("type") == 3]
            if not calls: return "No calls in the last two days.", None
            show = missed or calls[:3]
            head = f"{len(missed)} missed call{'s' * (len(missed) != 1)}: " if missed else "No missed calls. The latest: "
            return head + "; ".join(f"{x.get('name') or x.get('number')} {_when(x['ts'])}" for x in show[:5]) + ".", None
        m = TEXTS_FROM_RE.search(t)
        who = m["who"].strip() if m else None
        if who or TEXTS_RE.search(t):
            texts = [x for x in _recent(c, "sms", (time.time() - 7 * 86400) * 1000, 200) if x.get("type") == 1]
            if who:
                r = find_contact(c, who); want = _norm(r["name"] if r else who)
                texts = [x for x in texts if want in _norm(_sms_from(x))]
            unread = [x for x in texts if not x.get("read")]
            show = (unread or texts)[:3]
            if not show: return "No texts" + (f" from {who}" if who else "") + " this week.", None
            head = f"{len(unread)} unread. " if unread else ""
            return head + " ".join(f"From {_sms_from(x)} {_when(x['ts'])}: {x.get('body', '')[:300]}" for x in show), None
        if NOTIF_RE.search(t):
            ns = [x for x in _recent(c, "notification", (time.time() - 3 * 3600) * 1000, 100) if x.get("pkg") != SELF_PKG]
            if not ns: return "Nothing new on your phone in the last three hours.", None
            by = {}
            for x in ns: by.setdefault(x.get("app") or x.get("pkg"), []).append(x)
            parts = []
            for app, xs in sorted(by.items(), key=lambda kv: -len(kv[1]))[:5]:
                x = xs[0]; line = " ".join(s for s in (x.get("title"), x.get("text")) if s)[:160]
                parts.append(f"{app}" + (f" ({len(xs)})" if len(xs) > 1 else "") + (f": {line}" if line else ""))
            return "In the last three hours: " + ". ".join(parts) + ".", None
        return control.match(c, t, home)
    finally:
        c.close()


# ---------------- alarms and timers (the phone's Clock app) ----------------

_NUM = {w: i for i, w in enumerate("zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen "
                                   "fifteen sixteen seventeen eighteen nineteen twenty".split())}
_NUM.update({"thirty": 30, "forty": 40, "forty five": 45, "fifty": 50, "sixty": 60, "ninety": 90, "a": 1, "an": 1, "a couple of": 2})
_NUMW = r"\d+(?:[.,]\d+)?|" + "|".join(sorted((re.escape(w) for w in _NUM), key=len, reverse=True))


def duration(s):
    """'10 minutes', 'an hour and a half', 'half an hour', '1h 30m', 'ninety seconds' -> seconds, or None."""
    s = s.lower().replace("-", " ").strip()
    if re.fullmatch(r"(?:a |an )?half (?:an )?hour", s): return 1800
    if re.fullmatch(r"(?:a |an )?quarter (?:of an )?hour", s): return 900
    total, found = 0.0, False
    for m in re.finditer(r"(" + _NUMW + r")\s*(hours?|hrs?|h|minutes?|mins?|m|seconds?|secs?|s)\b", s):
        n = m[1].replace(",", ".")
        n = float(n) if re.match(r"\d", n) else _NUM[n]
        total += n * {"h": 3600, "m": 60, "s": 1}[m[2][0]]
        found = True
    if found and re.search(r"\band a half\b", s):
        unit = re.search(r"(hours?|minutes?)\s+and a half", s)
        total += (1800 if unit and unit[1].startswith("h") else 30) if unit else 0
    return int(total) if found and 0 < total <= 24 * 3600 else None


def _num(w):
    return int(w) if w.isdigit() else _NUM.get(w)


def alarm_time(s):
    """'7', '6:30', '7am', 'half past six', '7 in the evening', 'noon' -> (hour, minute) on the 24 h clock, or None.
    No am/pm means as said (alarms are mostly mornings): 7 is 07:00, 19 is 19:00."""
    s = re.sub(r"(\d)\.(\d)", r"\1:\2", s.lower()).replace(".", "").strip()   # "3.30" is 3:30; "p.m." is pm
    s = re.sub(r"(\d)\s*([ap])\s?m\b", r"\1 \2m", s)                            # "3:30pm" -> "3:30 pm"
    if re.search(r"\b(noon|midday)\b", s): return 12, 0
    if re.search(r"\bmidnight\b", s): return 0, 0
    pm = bool(re.search(r"\b(pm|p m|evening|afternoon|tonight)\b", s))
    am = bool(re.search(r"\b(am|a m|morning)\b", s))
    m = re.search(r"\b(half|quarter) (past|to) (" + _NUMW + r")\b", s)
    if m:
        h = _num(m[3]); mi = 30 if m[1] == "half" else 15
        if h is None: return None
        if m[2] == "to": h, mi = (h - 1) % 24, 60 - mi
    elif (m := re.search(r"(?<!\d)(\d{1,2})[: ]?(\d{2})?(?!\d)", s)):   # "7", "7:30", "7 30", "730", "1530"
        h, mi = int(m[1]), int(m[2] or 0)
    elif (m := re.search(r"\b(" + _NUMW + r")(?: (" + _NUMW + r"))?\b", s)):   # "seven thirty", "six forty five"
        h, mi = _num(m[1]), (_num(m[2]) if m[2] else 0)
        if h is None or mi is None: return None
    else:
        return None
    if h > 23 or mi > 59: return None
    if pm and h < 12: h += 12
    if am and h == 12: h = 0
    return h, mi


ALARM_RE = re.compile(r"(?:^|\b(?:set|put|make|create)(?: me)? (?:an |my |the |a )?)(?:alarm(?: clock)?)(?: for| at| to| on)?\s+(?P<when>[^?]*\d[^?]*|[^?]*\b(?:"
                      + "|".join(sorted(["one","two","three","four","five","six","seven","eight","nine","ten","eleven","twelve","noon","midnight","half","quarter"])) + r")\b[^?]*)$"
                      r"|^(?:please )?wake me(?: up)?(?: for| at| to| on)?\s+(?P<when2>.+)$", re.I)
WAKE_IN_RE = re.compile(r"^(?:please )?wake me(?: up)? in (?P<dur>.+)$", re.I)
TIMER_RE = re.compile(r"(?:^|\b(?:set|start|put)(?: me)? )(?:a |the )?timer (?:for |of |on )?(?P<dur>[^?]+)$|^(?:please )?(?:set |start )?(?:a |an )?(?P<dur2>.+?) timer$", re.I)
FOLLOW_LEAD_RE = re.compile(r"^(?:(?:no|ok|okay|yes|sorry|um|uh|actually)[, ]+)*(?:(?:what|how) about|make it|change it to|"
                            r"set it (?:to|for|at)|i (?:said|meant|set|mean|want)|for|at|to)?\s*", re.I)
TIME_WORDS_RE = re.compile(r"\b(?:\d{1,4}|[ap]m|in|the|morning|evening|afternoon|tonight|today|tomorrow|o'?clock|noon|midnight|"
                           r"half|quarter|past|to|instead|please|then|alarm|" + _NUMW + r")\b|[:.]", re.I)


def _alarm_followup(t):
    """Just a time, right after Karu asked for one or set an alarm: that's the alarm (again)."""
    when = re.sub(r"(\d)\s*([ap])\.?\s?m\b\.?", r"\1 \2m", FOLLOW_LEAD_RE.sub("", t))   # "3.30pm" -> "3.30 pm"
    if not when or TIME_WORDS_RE.sub("", when).strip(" ,") or not (hm := alarm_time(when)): return None
    hm = _upcoming(hm, when)
    return f"Alarm set for {_hm(*hm)}.", {"type": "alarm", "hour": hm[0], "minute": hm[1], "label": "Karu"}


def _upcoming(hm, said):
    """No am/pm said ("3.30" at 15:02): the next one to come, as phone assistants do."""
    h, mi = hm
    if not 1 <= h <= 12 or re.search(r"\b(?:[ap]m|[ap]\.m|morning|evening|afternoon|tonight|night)\b|\d[ap]m", said, re.I): return hm
    now = datetime.now(TZ); mins = now.hour * 60 + now.minute
    options = [h % 12, h % 12 + 12]
    return min(options, key=lambda x: (x * 60 + mi - mins) % 1440), mi


_alarm_asked = {}   # home (True/False) -> when Karu last asked for, or set, an alarm time there
BARE_ALARM_RE = re.compile(r"^(?:please )?(?:set|make|put|create) (?:an |a |me an |the |my )?alarm(?: clock)?$", re.I)
SHOW_ALARMS_RE = re.compile(r"^(?:show|open|what are|list)(?: me)? (?:my |the )?(?:alarms|timers)$|^(?:cancel|delete|remove|turn off|stop) (?:my |the |all )?(?:alarms?|timers?)$", re.I)


def _hm(h, mi):
    return f"{h:02d}:{mi:02d}"


def _alarm(t):
    m = WAKE_IN_RE.match(t)
    if m and (sec := duration(m["dur"])):
        return f"Timer set for {_say_duration(sec)}.", {"type": "timer", "seconds": sec, "label": "Wake up"}
    m = TIMER_RE.search(t)
    if m and (sec := duration(m["dur"] or m["dur2"])):
        return f"Timer set for {_say_duration(sec)}.", {"type": "timer", "seconds": sec, "label": "Karu timer"}
    m = ALARM_RE.search(t)
    if m:
        when = re.sub(r"\b(tomorrow|today)\b", "", m["when"] or m["when2"])
        hm = alarm_time(when)
        if not hm: return "What time should I set the alarm for?", None
        if not m["when2"]: hm = _upcoming(hm, when)   # "wake me at 7" is the morning
        return f"Alarm set for {_hm(*hm)}.", {"type": "alarm", "hour": hm[0], "minute": hm[1], "label": "Karu"}
    if BARE_ALARM_RE.match(t): return "What time should I set the alarm for?", None
    if SHOW_ALARMS_RE.match(t):
        return "Here are your alarms.", {"type": "show_alarms"}
    return None


def _say_duration(sec):
    h, rest = divmod(sec, 3600); mi, s = divmod(rest, 60)
    parts = [f"{h} hour{'s' * (h != 1)}" if h else "", f"{mi} minute{'s' * (mi != 1)}" if mi else "", f"{s} second{'s' * (s != 1)}" if s else ""]
    return " and ".join(p for p in parts if p)


# ---------------- music playing on the phone ----------------

MEDIA_RE = re.compile(r"^(?P<cmd>pause|stop|resume|play|continue|unpause|next|skip|previous|go back|back)"
                      r"(?: (?:the |this )?(?:music|song|track|it|this|one|podcast|audio|video))?(?: song| track| video)?"
                      r"(?P<phone> (?:on|in) (?:my |the )?phone)?$", re.I)


VIDEO_RE = re.compile(r"\b(?:youtube|videos?|clips?)\b", re.I)


PLAY_VIDEO_RE = re.compile(r"^(?:play|put on|turn on|show)(?: me)? (?:a |an |some |the )?(?:youtube |random )?(?:videos?|clips?)"
                           r"(?: (?:about|of|on|with) (?P<q>.+?))?(?: (?:on|in|from) (?:the )?youtube(?: app)?)?$"
                           r"|^(?:play|put on|show)(?: me)? (?P<q2>.+?) (?:videos?|clips?)?(?: ?(?:on|in|from) (?:the )?youtube(?: app)?)$", re.I)


def _video(t):
    """"Play a YouTube video (about X)", asked on the phone: it opens in the phone's YouTube app."""
    m = PLAY_VIDEO_RE.match(t.rstrip(".!?"))
    if not m or HOUSE_RE.search(t): return None
    return youtube_action((m["q"] or m["q2"] or "").strip())


def _phone_music(t):
    """Any other way of asking for music ("turn on the music", "shuffle my favourites"), asked on the phone: there.
    Favourites and radio only when the house can't play them (the owner out, or no dashboard open)."""
    if VIDEO_RE.search(t): return None   # "play a YouTube video": not Karu's music (it searched for "a youtube video")
    p = musicwords.parse(t) or {}
    if p.get("cmd") not in ("playany", "play", "shuffle", "favourites", "radio"): return None
    if p.get("cmd") in ("favourites", "radio") and _house_can_play(): return None   # (the phone's player can't do those yet)
    import hub
    return hub.play_on_phone(p.get("query") or "")


def _media(t, media):
    m = MEDIA_RE.match(t)
    if m:
        word, asked = m["cmd"].lower(), bool(m["phone"])
        cmd = {"stop": "pause", "continue": "play", "resume": "play", "unpause": "play", "skip": "next", "go back": "previous",
               "back": "previous"}.get(word, word)
    else:   # "switch to the next song", "play another one", ...: the house's music words, same meaning here
        asked = bool(ON_PHONE_RE.search(t))
        p = musicwords.parse(ON_PHONE_RE.sub("", t).strip()) or {}
        cmd = {"pause": "pause", "resume": "play", "next": "next", "prev": "previous"}.get(p.get("cmd"))
        if p.get("cmd") == "volume" and p.get("delta"): cmd = "louder" if p["delta"] > 0 else "quieter"
        if not cmd: return None
        word = cmd
    if cmd == "play" and word == "play" and not asked and not media: return None   # "play" alone, nothing on the phone: Karu's music
    return media_action(cmd, t, media)


# asked on the phone, music words mean the phone (the owner: "pause", "next" during a call went to the house's
# music while YouTube played on the phone), unless the house is named
HOUSE_RE = re.compile(r"\b(?:in|at|for) (?:the )?(?:house|home|living room|kitchen|bedroom|lounge)\b|\b(?:the )?(?:house|home|dashboard|speakers?|tv)'?s? (?:music|speakers?|player)\b"
                      r"|\bon the (?:dashboard|speakers?|tv)\b", re.I)
MEDIA_SAY = {"pause": "Paused.", "play": "Playing.", "next": "Next one.", "previous": "Going back.", "louder": "Louder.", "quieter": "Quieter."}


def media_action(cmd, t, media=""):
    """(say, action) for the phone's player (Karu's own or the app playing: YouTube, Spotify), or None: the house's.
    cmd: pause | play | next | previous | louder | quieter."""
    if HOUSE_RE.search(t or ""): return None
    state, _, app = (media or "").partition(":")
    if not state and cmd not in ("louder", "quieter") and not VIDEO_RE.search(t or ""):   # (the app says what it's playing with every turn, and in a call when you speak)
        try:
            import music
            if music.S.get("playing") and not ON_PHONE_RE.search(t or ""): return None   # only the house is playing
        except Exception:
            pass
    # the phone tries even when it didn't say what plays (a video named is never the house's music: "Can you pause the
    # video?" went to the house): its player, or the media key, reaches whatever app is playing
    return MEDIA_SAY[cmd], {"type": "media", "cmd": cmd, "app": app}


CANT_HEAR_RE = re.compile(r"^(?:(?:but|well|no|and|so|sorry|still)[, ]+)*(?:(?:i|we) )?(?:still |really )?(?:can'?t|cannot|can not|don'?t|do not|didn'?t)"
                          r" hear (?:anything|nothing|a thing|it|that|the (?:music|song|sound|video|audio|youtube)|any (?:music|sound))"
                          r"(?: (?:anymore|now|at all|still|on (?:my|the) phone))*$"
                          r"|^(?:there'?s |there is )?no (?:sound|music|audio)(?: (?:on|from) (?:my|the) phone)?$", re.I)


def _cant_hear(t, media):
    """"I still can't hear anything": the phone's music (or video) louder, playing again if it was paused, or the
    offer of some (the owner: Karu said he couldn't control the sound). Not "can you hear me": that's to Karu."""
    if not CANT_HEAR_RE.match(t): return None
    state, _, app = (media or "").partition(":")
    if state == "paused": return f"It was paused. Playing it again.", {"type": "media", "cmd": "play", "app": app}
    if state == "playing": return "Turning it up on your phone.", {"type": "media", "cmd": "louder", "app": app}
    return "Nothing is playing on your phone. Shall I put some music on?", None


VIDEO_CTL_RE = re.compile(r"\b(?P<cmd>pause|stop|resume|continue|unpause|restart|skip(?: to)?|next|previous|go back to)\b(?: (?:the|this|that|a|to the))?(?: (?:next|previous|last))?"
                          r" (?:video|clip|youtube|episode)s?\b|\b(?P<cmd2>next|previous|another|different) (?:video|clip|episode)\b", re.I)


def video_cmd(t):
    """"Can you pause the video?", "skip to the next video": the phone player's command, or None (the router
    doesn't do videos: "I cannot pause a video right now")."""
    m = VIDEO_CTL_RE.search(t or "")
    if not m: return None
    w = (m["cmd"] or m["cmd2"]).lower()
    if w == "pause" and re.search(r"\bpause the next\b", t, re.I): w = "next"   # ("pause the next video": Whisper's "pass to the next")
    return {"pause": "pause", "stop": "pause", "resume": "play", "continue": "play", "unpause": "play", "restart": "previous",
            "previous": "previous", "go back to": "previous"}.get(w, "next")


def youtube_action(query):
    """A YouTube video asked for on the phone: (say, action) that opens it in the phone's YouTube app."""
    import ytbrowse
    try: v = (ytbrowse.search_videos(query or "popular videos", 12) or [None])[0]   # (n=1 finds none: nav filters after)
    except Exception: v = None
    if not v: return f"I couldn't find a video for {query}.", None
    return f"Here's {v['title']} on YouTube.", {"type": "url", "url": v["url"], "label": v["title"]}


# ---------------- calendar: Karu's (agenda.py) and the phone's together ----------------

def phone_events(c, start, days):
    """The phone calendar's events for [start, start+days) as agenda-style dicts (home time days; all-day events are
    stored by Android at UTC midnight)."""
    from datetime import timezone, timedelta as td
    t0 = datetime(start.year, start.month, start.day, tzinfo=TZ); t1 = t0 + td(days=days)
    out = []
    for r in c.execute("SELECT * FROM calendar WHERE end>=? AND start<?", (int((t0 - td(days=1)).timestamp() * 1000), int(t1.timestamp() * 1000))):
        if r["all_day"]:
            d = datetime.fromtimestamp(r["start"] / 1000, timezone.utc).date(); tm = None
        else:
            dt = datetime.fromtimestamp(r["start"] / 1000, TZ); d, tm = dt.date(), dt.strftime("%H:%M")
        if start <= d < start + td(days=days):
            e = {"id": None, "title": r["title"], "day": d.isoformat(), "time": tm, "repeat": "", "kind": "phone"}
            if tm and r["end"] and r["end"] > r["start"]:   # the app's day view draws it this long
                e["end"] = min(datetime.fromtimestamp(r["end"] / 1000, TZ), dt.replace(hour=23, minute=59)).strftime("%H:%M")
            out.append(e)
    return out


def merged_events(start, days):
    import agenda
    c = db()
    try: mine = phone_events(c, start, days)
    finally: c.close()
    evs = agenda.events(start, days)
    seen = {(_norm(e["title"]), e["day"], e["time"]) for e in evs}
    evs += [e for e in mine if (_norm(e["title"]), e["day"], e["time"]) not in seen]
    return sorted(evs, key=lambda e: (e["day"], e["time"] or "", e["title"]))


def _ms(day, tm):
    h, mi = map(int, tm.split(":"))
    return int(datetime(day.year, day.month, day.day, h, mi, tzinfo=TZ).timestamp() * 1000)


def _calendar(c, t):
    import agenda
    p = agenda.parse(t)
    if not p: return None
    if p["action"] == "read":
        start, days, span = agenda._span(p["span"])
        return agenda.say_events(merged_events(start, days), span), None
    if p["action"] == "show":
        return "Here's your calendar.", {"type": "tab", "tab": "calendar"}
    if p["action"] == "add":
        w = agenda.parse_when(p["text"])
        say = agenda.run(p, by="phone")
        if not (w["rest"] and w["day"]) or not say.startswith(("Added", "I'll remind you")): return say, None
        from datetime import timezone
        d = w["day"]
        if w["time"]:
            start = _ms(d, w["time"]); ev = {"start": start, "end": start + 3600_000, "all_day": False}
        else:
            start = int(datetime(d.year, d.month, d.day, tzinfo=timezone.utc).timestamp() * 1000)
            ev = {"start": start, "end": start + 86400_000, "all_day": True}
        rrule = {"weekly": "FREQ=WEEKLY", "monthly": "FREQ=MONTHLY", "yearly": "FREQ=YEARLY"}.get(w["repeat"], "")
        return say[:-1] + " (and on your phone's calendar).", {"type": "calendar_add", "title": w["rest"][:80], "rrule": rrule, **ev}
    return agenda.run(p, by="phone"), None   # remove: Karu's own calendar


# ---------------- opening things: the app's own tabs, then the phone's apps ----------------

OPEN_RE = re.compile(r"^(?:open|launch|start|show(?: me)?|go to)\s+(?:the |my )?(?P<what>.+?)(?: app)?(?: on (?:my |the )?phone)?$", re.I)
TABS = {"calendar": "calendar", "agenda": "calendar", "music": "music", "photos": "photos", "gallery": "photos",
        "pictures": "photos", "immich": "photos", "home": "home", "home assistant": "home", "lights": "home",
        "server": "server", "server status": "server", "files": "files", "drive": "files", "karu drive": "files",
        "documents": "files", "lists": "lists", "karu": "talk"}


def _open(c, t, apps_only=False):
    m = OPEN_RE.match(t)
    if not m: return None
    what = _norm(m["what"])
    if what in TABS and not apps_only and not (what == "home assistant" and "phone" in t.lower()):
        return None if TABS[what] == "talk" else (f"Opening {TABS[what]}.", {"type": "tab", "tab": TABS[what]})
    apps = {_norm(r["label"]): dict(r) for r in c.execute("SELECT * FROM apps")}
    hit = apps.get(what) or next((a for n, a in apps.items() if n.startswith(what + " ")), None)
    if not hit:
        close = difflib.get_close_matches(what, list(apps), n=1, cutoff=0.8)
        hit = apps[close[0]] if close else None
    if not hit: return None   # "open the recipe", "show me the weather": Karu's, not an app
    return f"Opening {hit['label']}.", {"type": "open", "pkg": hit["pkg"], "label": hit["label"]}
