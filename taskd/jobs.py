"""Alex's jobs: the houses he renovates and his side projects, each with its notes and the hours spent there -- the
hours counted by themselves from where his phone is, since he keeps no agenda (asked for).

A job is a name ("Nora's house"), and once he's said "I'm at Nora's" there, a place: from then on being within
~120 m of it is a visit, opened and closed by the tracker below (his position from Home Assistant, every minute),
and the hours add up without him doing anything. Notes are said or typed: what was found, what was agreed, what to
bring -- read back when asked.

    "new job Nora's house"                       "I'm at Nora's" (there, the first time: remembers the place)
    "job note for Nora: the bathroom wall is damp behind the tiles"      "job note: order the adhesive" (at the site)
    "what are the notes for Nora" · "what's left at Nora's"
    "how many hours did I do at Nora's this week" · "my hours this week" · "hours last week"
    "what jobs do I have" · "the Nora job is finished"
    "start work at Nora's" / "I'm done at Nora's" (by hand, for a site whose place isn't known, or with no signal)
    Telegram: /jobs · /job Nora (its notes) · /job Nora: a note · /job new Nora · /job here Nora · /job done Nora · /hours [last week]

Stored in ~/karu/data/jobs.sqlite3 (jobs, notes, visits). Only the owner's position is read, only compared with his
job sites, and only the visits are kept, never the track.
    GET /jobs    {"jobs": [{"id", "name", "placed", "at": bool, "week_s", "notes": [...]}], "week_s", "at": name|None}
"""
import os, re, math, time, sqlite3, difflib, threading, logging
import config
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo
from fastapi import APIRouter

DB = config.data("jobs.sqlite3")
TZ = config.TZ
WHO = config.OWNER               # whose position counts (Home Assistant's person, as dashdata names it)
RADIUS_M = 120            # a site: this far around where he said "I'm at ..."
ENTER_TICKS = 2           # minutes inside before a visit opens (driving past isn't one)
LEAVE_TICKS = 4           # minutes outside before it closes (GPS wanders indoors); it ends when he first left
MIN_VISIT_S = 300         # shorter: dropped
ASK_AFTER_S = 1800        # leaving after at least this: his phone asks "Anything to note?"
MAX_VISIT_S = 16 * 3600   # a visit left open (phone off, no signal) is closed at this
TICK_S = 60
router = APIRouter()
log = logging.getLogger("jobs")
_lock = threading.RLock()


def now():
    return datetime.now(TZ)


def _db():
    c = sqlite3.connect(DB, timeout=10); c.row_factory = sqlite3.Row
    c.executescript("""
        CREATE TABLE IF NOT EXISTS jobs(id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT, lat REAL, lon REAL, radius REAL, created REAL, closed REAL);
        CREATE TABLE IF NOT EXISTS notes(id INTEGER PRIMARY KEY AUTOINCREMENT, job INTEGER, ts REAL, text TEXT, by TEXT);
        CREATE TABLE IF NOT EXISTS visits(id INTEGER PRIMARY KEY AUTOINCREMENT, job INTEGER, start REAL, end REAL, auto INTEGER DEFAULT 1);""")
    return c


# ---------------- names ----------------
_FILL = {"the", "a", "at", "job", "site", "house", "place", "flat", "apartment", "project", "client", "s", "my", "our"}


def _key(name):
    """"Nora's house" and "the Nora job" are the same job: 'nora'."""
    w = [x for x in re.findall(r"[^\W_]+", (name or "").lower().replace("'s", " ").replace("’s", " ")) if x not in _FILL]
    return " ".join(w)


def _clean_name(name):
    n = re.sub(r"\s+", " ", (name or "")).strip(" .,!?:;\"'")
    n = re.sub(r"^(?:the|a|my|our)\s+", "", n, flags=re.I)
    return n[:40]


def all_jobs(open_only=True):
    with _db() as c:
        return [dict(r) for r in c.execute("SELECT * FROM jobs" + (" WHERE closed IS NULL" if open_only else "") + " ORDER BY id")]


def find(name, open_only=True):
    """The job meant by `name`, however Whisper spelled it ("Nora's", "nora house"), or None."""
    k = _key(name)
    if not k: return None
    js = all_jobs(open_only)
    for j in js:
        if _key(j["name"]) == k: return j
    for j in js:
        jk = _key(j["name"])
        if jk and (set(jk.split()) <= set(k.split()) or set(k.split()) <= set(jk.split())): return j
    best = max(js, key=lambda j: difflib.SequenceMatcher(None, _key(j["name"]), k).ratio(), default=None)
    if best and difflib.SequenceMatcher(None, _key(best["name"]), k).ratio() >= 0.74: return best
    return None


def _norm(w):
    return re.sub(r"['\u2019]s$", "", w.lower().strip(",:;.!?\"'"))


def _lead(text):
    """A job named at the start of `text` ("Nora the wall is damp", "Nora's house, need adhesive") -> (job, the rest),
    or (None, text): the longest run of words that are all words of one job's name (the first one may be misspelled)."""
    words = text.split()
    best = (None, 0)
    for j in all_jobs():
        name = [_norm(w) for w in j["name"].split()]
        n = 0
        for k, w in enumerate(words[:5]):
            x = _norm(w)
            ok = x in name or (k == 0 and _key(x) and any(difflib.SequenceMatcher(None, x, y).ratio() >= 0.74 for y in name if y not in _FILL))
            if not ok: break
            n = k + 1
            if w.rstrip("\"'")[-1:] in ",:;": break   # "Nora: the ...": the name ends there
        if n and _key(" ".join(words[:n])) and n > best[1]: best = (j, n)
    if not best[0] or best[1] >= len(words): return None, text
    return best[0], " ".join(words[best[1]:]).lstrip(" ,:;-")


# ---------------- where he is ----------------
def where():
    """Alex's position now -> {"lat", "lon", "acc", "home"} or None (Home Assistant down, or it has no position)."""
    import dashdata
    p = next((x for x in dashdata.people().get("people") or [] if x.get("name") == WHO), None)
    if not p or p.get("lat") is None or p.get("lon") is None: return None
    return {"lat": float(p["lat"]), "lon": float(p["lon"]), "acc": float(p.get("acc") or 0), "home": bool(p.get("home"))}


def metres(a_lat, a_lon, b_lat, b_lon):
    p1, p2 = math.radians(a_lat), math.radians(b_lat)
    h = math.sin((p2 - p1) / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(math.radians(b_lon - a_lon) / 2) ** 2
    return 2 * 6371000 * math.asin(math.sqrt(h))


# ---------------- jobs, notes, visits ----------------
def create(name):
    name = _clean_name(name)
    if not _key(name): raise ValueError("what's it called?")
    with _lock, _db() as c:
        cur = c.execute("INSERT INTO jobs(name,radius,created) VALUES(?,?,?)", (name[:1].upper() + name[1:], RADIUS_M, time.time()))
        return dict(c.execute("SELECT * FROM jobs WHERE id=?", (cur.lastrowid,)).fetchone())


def place(job, pos):
    with _lock, _db() as c:
        c.execute("UPDATE jobs SET lat=?, lon=? WHERE id=?", (pos["lat"], pos["lon"], job["id"]))


def add_note(job, text, by=""):
    text = re.sub(r"\s+", " ", text or "").strip()[:500]
    if not text: raise ValueError("what's the note?")
    text = text[:1].upper() + text[1:]
    with _lock, _db() as c:
        c.execute("INSERT INTO notes(job,ts,text,by) VALUES(?,?,?,?)", (job["id"], time.time(), text, str(by or "")[:30]))
    return text


def notes(job, n=6):
    with _db() as c:
        return [dict(r) for r in c.execute("SELECT * FROM notes WHERE job=? ORDER BY id DESC LIMIT ?", (job["id"], n))]


def open_visit():
    with _db() as c:
        r = c.execute("SELECT * FROM visits WHERE end IS NULL ORDER BY id DESC LIMIT 1").fetchone()
        return dict(r) if r else None


def start_visit(job, at=None, auto=True):
    with _lock, _db() as c:
        c.execute("INSERT INTO visits(job,start,end,auto) VALUES(?,?,NULL,?)", (job["id"], at or time.time(), int(auto)))


def end_visit(v, at=None):
    """Closes it -> its seconds (0, and it's dropped, when shorter than MIN_VISIT_S)."""
    at = max(v["start"], min(at or time.time(), v["start"] + MAX_VISIT_S))
    with _lock, _db() as c:
        if at - v["start"] < MIN_VISIT_S:
            c.execute("DELETE FROM visits WHERE id=?", (v["id"],)); return 0
        c.execute("UPDATE visits SET end=? WHERE id=?", (at, v["id"]))
    return at - v["start"]


def seconds(job=None, start=None, end=None):
    """Time on site between two moments (epoch seconds; a visit still open counts up to now)."""
    t = time.time()
    start, end = start or 0, end or t
    with _db() as c:
        rows = c.execute("SELECT job,start,end FROM visits" + (" WHERE job=?" if job else ""), ((job["id"],) if job else ())).fetchall()
    return sum(max(0, min(r["end"] or t, end) - max(r["start"], start)) for r in rows)


def _span(span):
    """'this week' -> (start, end, words) in epoch seconds, the home time zone days, weeks from Monday."""
    n = now(); d0 = n.replace(hour=0, minute=0, second=0, microsecond=0)
    span = (span or "this week").lower()
    if span == "today": a, b = d0, n
    elif span == "yesterday": a, b = d0 - timedelta(1), d0
    elif span == "last week": a = d0 - timedelta(d0.weekday() + 7); b = a + timedelta(7)
    elif span == "this month": a, b = d0.replace(day=1), n
    elif span == "last month": b = d0.replace(day=1); a = (b - timedelta(1)).replace(day=1)
    else: span = "this week"; a, b = d0 - timedelta(d0.weekday()), n
    return a.timestamp(), b.timestamp(), span


def spoken(s):
    m = int(round(s / 60)); h, m = divmod(m, 60)
    if not h: return f"{m} minute{'s' if m != 1 else ''}"
    return f"{h} hour{'s' if h != 1 else ''}" + (f" {m}" if m else "")


# ---------------- phrases ----------------
def _pre(t):
    import agenda
    return agenda._PRE.sub("", t).strip()


SPAN = r"(?P<span>today|yesterday|this week|last week|this month|last month)"
NEW_RE = re.compile(r"^(?:/job(?:@\w+)? new\s+|(?:new|add|create|open)(?: a| the)?(?: new)? (?:job|site|project|client)(?: called| named| for| at)?[:,]? )(?P<job>.+?)(?P<here>,? (?:right )?here(?: now)?)?$", re.I)
HERE_CMD_RE = re.compile(r"^(?:/job(?:@\w+)? here\s+(?P<job>.+)|(?:set|save|mark|remember) (?:the )?(?:location|place|position) (?:of|for) (?P<job2>.+?)(?: here| now)*|(?:set|save) (?P<job3>.+?)(?:'s)? (?:location|place|position)(?: here| now)*)$", re.I)
AT_RE = re.compile(r"^(?:i'?m|i am|we'?re|we are|i just got|i'?ve arrived|i arrived|arrived)(?: now| already| here)?(?: working)? (?:at|on|in|to) (?P<job>.+?)(?: now| today| again)*$|^this is (?P<job2>.+)$", re.I)
NOTE_FOR_RE = re.compile(r"^(?:/job(?:@\w+)? note\s+|(?:(?:add|write|take|put|make)(?: down)? (?:a |another )?)?(?:(?P<pfx>job|work|site) )?notes? (?:for|on|about|at) )(?P<rest>.+)$", re.I | re.S)
NOTE_HERE_RE = re.compile(r"^(?:(?:add|write|take|make)(?: down)? (?:a |another )?)?(?:job|work|site) note[:,]? (?P<text>.+)$", re.I | re.S)
TG_NOTE_RE = re.compile(r"^/job(?:@\w+)?\s+(?P<job>[^:]{2,40}):\s*(?P<text>.+)$", re.I | re.S)
READ_RE = re.compile(r"^(?:what(?:'s| is| are| were)|read(?: me)?|show(?: me)?|tell me|give me)(?: the| my| all the)? (?:(?:job|work|site) )?notes? (?:for|on|about|at|of) (?P<job>.+)$"
                     r"|^what(?:'s| is) (?:left|there)(?: to do)? (?:at|for|on) (?P<job2>.+)$|^/job(?:@\w+)?\s+(?P<job3>[^:]+)$", re.I)
HOURS_RE = re.compile(r"^how (?:many hours|long|much time) (?:did|have|was|were) (?:i|we)(?: (?:do|done|did|work|worked|working|spend|spent|been|put in))*(?: (?:at|on|for|in|with) (?P<job>.+?))?(?: " + SPAN + r")?$"
                      r"|^/hours(?:@\w+)?(?:\s+(?P<rest>.+))?$|^(?:what are |show (?:me )?|read (?:me )?)?(?:my |the )?(?:work(?:ing)? |site |job )?hours(?: (?:at|on|for) (?P<job2>.+?))?(?: (?:for )?(?P<span2>today|yesterday|this week|last week|this month|last month))?$", re.I)
LIST_RE = re.compile(r"^(?:/jobs(?:@\w+)?|/job(?:@\w+)?|(?:what|which) (?:jobs|sites|projects) (?:do (?:i|we) have|are (?:open|there|going|on))(?: (?:now|at the moment))?|(?:list|show|read)(?: me)?(?: my| the| all the)? (?:jobs|sites))$", re.I)
CLOSE_RE = re.compile(r"^(?:/job(?:@\w+)? (?:done|close|finished)\s+(?P<job>.+)|(?:close|finish|end)(?: the)? (?:job|site|project)(?: at| for)? (?P<job2>.+)|(?:the )?(?P<job3>.+?) (?:job |site |project )?is (?:finished|done|over|closed|complete))$", re.I)
START_RE = re.compile(r"^(?:start(?:ing)?|begin(?:ning)?)(?: work| working| the clock)? (?:at|on|for) (?P<job>.+?)(?: now)?$", re.I)
STOP_RE = re.compile(r"^(?:i'?m |i am |we'?re |we are )?(?:done|finished|stop(?:ping)?(?: work| working| the clock)?|leaving|off)(?: for (?:today|the day|now))?(?: (?:at|on|with|from) (?P<job>.+?))?(?: for (?:today|the day|now))?$", re.I)


def parse(text):
    """-> {"target": "jobs", "op", ...} for a job phrase, else None. Phrases that could be ordinary talk ("I'm at ...",
    "... is finished", "I'm done") count only when they name a job he has, or a visit is open."""
    raw = re.sub(r"[ \t]+", " ", (text or "").strip())
    if not raw or len(raw) > 600: return None
    t = _pre(raw).rstrip(" .!?") if not raw.startswith("/") else raw
    J = lambda **k: {"target": "jobs", **k}
    if LIST_RE.match(t): return J(op="list")
    if (m := NEW_RE.match(t)): return J(op="new", job=m["job"], here=bool(m["here"]))
    if (m := HERE_CMD_RE.match(t)):
        name = m["job"] or m["job2"] or m["job3"]
        if t.startswith("/") or find(name): return J(op="here", job=name, make=t.startswith("/"))
    if (m := TG_NOTE_RE.match(t)) and not re.match(r"^(?:new|here|done|close|note)\b", m["job"], re.I): return J(op="note", job=m["job"], text=m["text"])
    if (m := CLOSE_RE.match(t)):
        name = m["job"] or m["job2"] or m["job3"]
        if t.startswith("/") or m["job2"] or find(name): return J(op="close", job=name)
    if (m := NOTE_FOR_RE.match(t)):
        rest = m["rest"].strip()
        job, body = _lead(rest)
        if job and body: return J(op="note", job=job["name"], text=body)
        if (s := re.match(r"^([^:,]{2,40}?)\s*[:,]\s*(.+)$", rest, re.S)) and (m["pfx"] or t.startswith("/") or find(s[1])):
            return J(op="note", job=s[1], text=s[2])
        if m["pfx"] and not job: return J(op="note", job="", text=rest)
    if (m := NOTE_HERE_RE.match(t)): return J(op="note", job="", text=m["text"])
    if (m := HOURS_RE.match(t)):
        name, span = m["job"] or m["job2"] or "", m["span"] or m["span2"] or ""
        if m["rest"]:
            s = re.search(SPAN + r"$", m["rest"], re.I)
            span = s["span"] if s else ""; name = m["rest"][:s.start()].strip() if s else m["rest"]
        if not name or find(name, open_only=False) or t.startswith("/"): return J(op="hours", job=name, span=span)
    if (m := READ_RE.match(t)):
        name = m["job"] or m["job2"] or m["job3"]
        if find(name, open_only=False): return J(op="read", job=name)
        if t.startswith("/") or m["job"]: return J(op="read", job=name)
    if (m := START_RE.match(t)) and find(m["job"]): return J(op="start", job=m["job"])
    if (m := AT_RE.match(t)) and find(m["job"] or m["job2"]): return J(op="at", job=m["job"] or m["job2"])
    if (m := STOP_RE.match(t)) and (open_visit() if not m["job"] else find(m["job"])): return J(op="stop", job=m["job"] or "")
    return None


def _unknown(name):
    js = all_jobs()
    return f"I don't have a job called {_clean_name(name)}." + (f" Your jobs: {', '.join(j['name'] for j in js)}." if js else "") + f" Say “new job {_clean_name(name)}” to add it."


def _here(job, quiet=False):
    """Remembers where he is as the job's place and opens a visit -> a sentence."""
    try: pos = where()
    except Exception: pos = None
    if not pos: return f"I can't see where your phone is right now, so I couldn't save the place for {job['name']}. Try again in a minute."
    if pos["home"]: return f"Your phone says you're at home, so I didn't save that as the place for {job['name']}. Tell me again when you're there."
    if pos["acc"] > 250: return f"Your phone's position is too rough right now (about {int(pos['acc'])} metres), so I didn't save the place for {job['name']}. Try again in a minute."
    place(job, pos)
    v = open_visit()
    if v and v["job"] != job["id"]: end_visit(v); v = None
    if not v: start_visit(job)
    return f"Got it: this is {job['name']}. I'll count your hours here by myself from now on."


def run(p, by=""):
    """Do what parse() found -> a sentence."""
    op = p["op"]
    if op == "list":
        js = all_jobs()
        if not js: return "No jobs yet. Say “new job” and its name, and “I'm at” that name when you're there, so I can count your hours."
        a, b, _ = _span("this week")
        parts = [f"{j['name']}" + (f", {spoken(s)} this week" if (s := seconds(j, a, b)) >= 60 else "") + ("" if j["lat"] is not None else " (no place yet)") for j in js]
        return f"You have {len(js)} job{'s' if len(js) != 1 else ''}: " + "; ".join(parts) + "."
    if op == "new":
        j = find(p["job"])
        if j and _key(j["name"]) == _key(p["job"]): return f"You already have a job called {j['name']}."
        try: j = create(p["job"])
        except ValueError: return "What's the job called?"
        if p.get("here"): return f"Added the job {j['name']}. " + _here(j)
        return f"Added the job {j['name']}. When you're there, say “I'm at {j['name']}” and I'll count your hours there by myself."
    if op == "here":
        j = find(p["job"])
        if not j and p.get("make"):
            try: j = create(p["job"])
            except ValueError: return "Which job is this?"
        return _here(j) if j else _unknown(p["job"])
    if op == "note":
        j = find(p["job"]) if p["job"] else None
        if p["job"] and not j: return _unknown(p["job"])
        if not j:
            v = open_visit()
            j = next((x for x in all_jobs(False) if v and x["id"] == v["job"]), None)
            if not j and len(all_jobs()) == 1: j = all_jobs()[0]
            if not j: return "Which job is that note for? Say “job note for”, the job's name, then the note."
        try: text = add_note(j, p["text"], by)
        except ValueError: return f"What's the note for {j['name']}?"
        return f"Noted for {j['name']}: {text.rstrip('.')}."
    if op == "read":
        j = find(p["job"], open_only=False)
        if not j: return _unknown(p["job"])
        ns = notes(j)
        if not ns: return f"No notes for {j['name']} yet."
        day = lambda ts: _day_word(ts)
        return f"{j['name']}, the latest {len(ns)} note{'s' if len(ns) != 1 else ''}: " + " ".join(f"{day(n['ts'])}: {n['text'].rstrip('.')}." for n in ns[::-1])
    if op == "hours":
        a, b, span = _span(p.get("span"))
        if p.get("job"):
            j = find(p["job"], open_only=False)
            if not j: return _unknown(p["job"])
            s = seconds(j, a, b)
            return f"{spoken(s)} at {j['name']} {span}." if s >= 60 else f"No time at {j['name']} {span}."
        per = [(j, seconds(j, a, b)) for j in all_jobs(False)]
        per = [(j, s) for j, s in per if s >= 60]
        if not per: return f"No hours on a job {span}." + ("" if any(j["lat"] is not None for j in all_jobs()) else " I count them once a job has a place: say “I'm at” and the job's name when you're there.")
        total = sum(s for _, s in per)
        return f"{span.capitalize()}: {spoken(total)} in all. " + "; ".join(f"{j['name']} {spoken(s)}" for j, s in sorted(per, key=lambda x: -x[1])) + "."
    if op == "close":
        j = find(p["job"])
        if not j: return _unknown(p["job"])
        v = open_visit()
        if v and v["job"] == j["id"]: end_visit(v)
        with _lock, _db() as c: c.execute("UPDATE jobs SET closed=? WHERE id=?", (time.time(), j["id"]))
        return f"Closed the job {j['name']}: {spoken(seconds(j))} there in all. Its notes and hours are kept."
    if op in ("at", "start"):
        j = find(p["job"])
        if not j: return _unknown(p["job"])
        if j["lat"] is None and op == "at": return _here(j)
        v = open_visit()
        if v and v["job"] == j["id"]: return f"Yes, I have you at {j['name']} since {datetime.fromtimestamp(v['start'], TZ):%H:%M}."
        if v: end_visit(v)
        start_visit(j, auto=False)
        return f"OK, counting your time at {j['name']} from now."
    if op == "stop":
        v = open_visit()
        j = find(p["job"]) if p.get("job") else None
        if not v or (j and v["job"] != j["id"]): return "I don't have you on a job right now."
        j = next(x for x in all_jobs(False) if x["id"] == v["job"])
        s = end_visit(v)
        a, b, _ = _span("today")
        return f"OK, stopped at {j['name']}: {spoken(seconds(j, a, b))} today." if s else f"OK, stopped at {j['name']} (too short to count)."
    return None


def _day_word(ts):
    d, t = datetime.fromtimestamp(ts, TZ).date(), now().date()
    n = (t - d).days
    return "Today" if n == 0 else "Yesterday" if n == 1 else f"{d:%A}" if n < 7 else f"{d.day} {d:%B}"


def handle_text(text, by=""):
    """For telegram.py: -> reply, or None if it isn't about a job."""
    p = parse(text)
    return run(p, by) if p else None


# ---------------- the tracker: visits from where his phone is ----------------
_seen = {"in": {}, "out": 0, "out_since": None}


def _left(job, secs):
    """He's left a site after a real stretch of work: his phone asks for the day's note."""
    import features
    if secs < ASK_AFTER_S or not features.on("site_leave_note"): return
    try:
        import phone
        a, b, _ = _span("today")
        phone.notify(f"{job['name']}: {spoken(seconds(job, a, b))} today", f"Anything to note? Say “job note for {job['name']}” and what you did or what's needed.", tag=f"job:{job['id']}")
    except Exception as e:
        log.warning("jobs: leaving note failed: %s", type(e).__name__)


def tick(t=None):
    """One look at where he is (every TICK_S): opens a visit after ENTER_TICKS inside a site, closes it after LEAVE_TICKS
    outside (at the moment he first left). Position unknown: nothing changes."""
    t = t or time.time()
    v = open_visit()
    import features
    if not features.on("site_hours") and not (v and not v["auto"]): return   # switched off (a visit started by hand still runs)
    if v and t - v["start"] > MAX_VISIT_S:
        end_visit(v, v["start"] + MAX_VISIT_S); v = None
    try: pos = where()
    except Exception: pos = None
    if not pos: return
    js = {j["id"]: j for j in all_jobs()}
    slack = min(pos["acc"], 100)
    dist = {i: metres(pos["lat"], pos["lon"], j["lat"], j["lon"]) for i, j in js.items() if j["lat"] is not None}
    if v:
        j = js.get(v["job"])
        gone = (j is None) or (dist[v["job"]] > 2 * (j["radius"] or RADIUS_M) + slack if v["job"] in dist else pos["home"])
        if not gone:
            _seen["out"], _seen["out_since"] = 0, None; return
        _seen["out"] += 1; _seen["out_since"] = _seen["out_since"] or t
        if _seen["out"] < LEAVE_TICKS: return
        secs = end_visit(v, _seen["out_since"])
        _seen["out"], _seen["out_since"] = 0, None
        if j and secs: _left(j, secs)
        return
    inside = sorted((d, i) for i, d in dist.items() if d <= (js[i]["radius"] or RADIUS_M) + slack)
    here = inside[0][1] if inside else None
    _seen["in"] = {here: _seen["in"].get(here, {"n": 0, "since": t})} if here else {}
    if here:
        _seen["in"][here]["n"] += 1
        if _seen["in"][here]["n"] >= ENTER_TICKS:
            start_visit(js[here], _seen["in"][here]["since"]); _seen["in"] = {}


def _loop():
    while True:
        time.sleep(TICK_S)
        try: tick()
        except Exception as e: log.warning("jobs: tracker failed: %s", type(e).__name__)


_started = False
def start():
    global _started
    if not _started:
        _started = True
        threading.Thread(target=_loop, daemon=True, name="jobs").start()


# ---------------- HTTP ----------------
@router.get("/jobs")
def get_jobs():
    a, b, _ = _span("this week")
    v = open_visit()
    js = all_jobs()
    return {"at": next((j["name"] for j in js if v and j["id"] == v["job"]), None), "week_s": round(seconds(None, a, b)),
            "jobs": [{"id": j["id"], "name": j["name"], "placed": j["lat"] is not None, "at": bool(v and v["job"] == j["id"]),
                      "week_s": round(seconds(j, a, b)), "notes": [{"ts": n["ts"], "text": n["text"], "by": n["by"]} for n in notes(j)]} for j in js]}
