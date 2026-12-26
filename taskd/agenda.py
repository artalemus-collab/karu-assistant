"""The household calendar: events with a day, an optional time and an optional repeat (weekly, monthly, yearly),
added and read by voice/chat (intent.py, brain.py), from the Telegram group (telegram.py) and shown on the dashboard
(the Today panel's "Coming up" and the month view in dashx.js). Batch reminders (reminders.py: "kombucha ready")
show up as events of their own. Named agenda.py because "calendar" is a Python standard module.

Dates are understood by code, never by the model: parse_when("dentist tuesday at 3pm") -> day, time, repeat and
what's left ("dentist"). Day-first numbers ("5/11" is 5 November). All dates the home time zone.

    "add dentist on tuesday at 3pm to the calendar"   "put the partner's birthday on 12 march every year in the calendar"
    "what's on today / tomorrow / this week"           "show the calendar"   "remove the dentist from the calendar"
    Telegram: /cal (two weeks) · /cal dentist tue 15:00 · /cal del dentist

Stored in ~/karu/data/agenda.sqlite3.
    GET    /agenda?start=YYYY-MM-DD&days=N     {"today", "events": [{"id", "title", "day", "time", "repeat", "kind"}, ...]}
    POST   /agenda                              {"title", "day", "time"?, "repeat"?, "by"?}  or  {"text": "dentist tuesday 3pm"}
    PATCH  /agenda/{id}                         {"title"?, "day"?, "time"? (null: all day), "repeat"?}  edit by hand
    DELETE /agenda/{id}
"""
import os, re, sqlite3, time, calendar as cal
import config
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo
from fastapi import APIRouter, HTTPException
import persona

DB = config.data("agenda.sqlite3")
TZ = config.TZ
REPEATS = ("", "weekly", "monthly", "yearly")
router = APIRouter()


def today():
    return datetime.now(TZ).date()


def now():
    return datetime.now(TZ)


def _db():
    c = sqlite3.connect(DB, timeout=10); c.row_factory = sqlite3.Row
    c.execute("CREATE TABLE IF NOT EXISTS events(id INTEGER PRIMARY KEY AUTOINCREMENT, title TEXT, day TEXT, time TEXT, "
              "repeat TEXT DEFAULT '', by TEXT, created REAL)")
    if "remind" not in [r[1] for r in c.execute("PRAGMA table_info(events)")]:   # a reminder ("remind me to ..."): told at its time
        c.execute("ALTER TABLE events ADD COLUMN remind INTEGER NOT NULL DEFAULT 0")
    return c


# ---------------- understanding dates ----------------
WEEKDAYS = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]
WD = {w: i for i, w in enumerate(WEEKDAYS)} | {w[:3]: i for i, w in enumerate(WEEKDAYS)} | {"tues": 1, "thur": 3, "thurs": 3}
MONTHS = {m.lower(): i for i, m in enumerate(cal.month_name) if m} | {m.lower(): i for i, m in enumerate(cal.month_abbr) if m} | {"sept": 9}
NUM = {"a": 1, "an": 1, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10}
_wd = "|".join(sorted(WD, key=len, reverse=True))
_mo = "|".join(sorted(MONTHS, key=len, reverse=True))
_ord = r"(\d{1,2})(?:st|nd|rd|th)?"

DATE_RULES = [  # (regex, fn(m, today) -> date or None); the first that matches wins, its text is removed
    (r"\b(?:the )?day after tomorrow\b", lambda m, t: t + timedelta(2)),
    (r"\b(?:today|tonight|this (?:morning|afternoon|evening))\b", lambda m, t: t),
    (r"\btomorrow(?: (?:morning|afternoon|evening|night))?\b", lambda m, t: t + timedelta(1)),
    (r"\bin (\d+|" + "|".join(NUM) + r") (day|week|month)s?\b", lambda m, t: _in(m, t)),
    (r"\b(?:on )?(?:the )?" + _ord + r"(?: of)? (" + _mo + r")\.?(?: (\d{4}))?\b", lambda m, t: _dm(t, int(m[1]), MONTHS[m[2].lower()], m[3])),
    (r"\b(?:on )?(" + _mo + r")\.? (?:the )?" + _ord + r"(?:,? (\d{4}))?\b", lambda m, t: _dm(t, int(m[2]), MONTHS[m[1].lower()], m[3])),
    (r"\b(\d{4})-(\d{2})-(\d{2})\b", lambda m, t: _safe(int(m[1]), int(m[2]), int(m[3]))),
    (r"\b(?:on )?(\d{1,2})[/.](\d{1,2})(?:[/.](\d{2,4}))?\b", lambda m, t: _dm(t, int(m[1]), int(m[2]), m[3])),
    (r"\b(?:on |this |next |coming )?(" + _wd + r")\b", lambda m, t: _weekday(t, WD[m[1].lower()], m[0])),
    (r"\bthis weekend\b|\bnext weekend\b", lambda m, t: _weekday(t, 5, m[0])),
    (r"\bnext week\b", lambda m, t: t + timedelta(7 - t.weekday())),
    (r"\b(?:on )?the " + _ord + r"\b", lambda m, t: _dm(t, int(m[1]), None, None)),
]
DATE_RULES = [(re.compile(p, re.I), f) for p, f in DATE_RULES]
TIME_RE = re.compile(r"\b(?:at |from |@ ?)?(?:(noon|midday|midnight)|(\d{1,2})(?:[:.h](\d{2}))? ?(am|pm|a\.m\.|p\.m\.|h\b|o'?clock)|(?:at |@ ?)(\d{1,2})(?:[:.h](\d{2}))?)\b", re.I)
TIME_24 = re.compile(r"\b(?:at )?([01]?\d|2[0-3])[:h]([0-5]\d)\b", re.I)
REPEAT_RE = re.compile(r"\b(?:every|each) (?:(year|week|month)|(" + _wd + r")s?)\b|\b(yearly|weekly|monthly|annually)\b", re.I)


def _safe(y, m, d):
    try: return date(y, m, d)
    except ValueError: return None


def _dm(t, d, m, y):
    """A day (and month, year): the next one that hasn't passed yet when no year is given."""
    if y: y = int(y); y = y + 2000 if y < 100 else y
    if m is None:   # "the 5th": this month, else next
        x = _safe(t.year, t.month, d)
        if x and x >= t: return x
        nm = t.replace(day=1) + timedelta(32)
        return _safe(nm.year, nm.month, d)
    if not 1 <= m <= 12: return None
    x = _safe(y or t.year, m, d)
    if x and not y and x < t: x = _safe(t.year + 1, m, d)
    return x


def _weekday(t, wd, words):
    ahead = (wd - t.weekday()) % 7
    if "next" in words.lower() and ahead == 0: ahead = 7
    return t + timedelta(ahead)


def _in(m, t):
    n = int(m[1]) if m[1].isdigit() else NUM[m[1].lower()]
    if m[2] == "day": return t + timedelta(n)
    if m[2] == "week": return t + timedelta(7 * n)
    mo = t.month - 1 + n
    return _safe(t.year + mo // 12, mo % 12 + 1, min(t.day, cal.monthrange(t.year + mo // 12, mo % 12 + 1)[1]))


def _clean(s):
    s = re.sub(r"\s+", " ", s)
    s = re.sub(r"\b(?:on|at|for|in|from|the|this|of)\s*$", "", s.strip(" ,.-:;"), flags=re.I).strip(" ,.-:;")
    s = re.sub(r"^(?:a |an |my |our )", "", s, flags=re.I)
    return s


def parse_when(text, t=None):
    """'dentist tuesday at 3pm' -> {"day": date|None, "time": "15:00"|None, "repeat": "", "rest": "dentist"}"""
    t, s = t or today(), " " + (text or "") + " "
    repeat, day, tm = "", None, None
    m = REPEAT_RE.search(s)
    if m:
        unit = (m[1] or "").lower() or ("week" if m[2] else "") or {"yearly": "year", "annually": "year", "weekly": "week", "monthly": "month"}[m[3].lower()]
        repeat = unit + "ly" if unit != "year" else "yearly"
        if m[2]: day = _weekday(t, WD[m[2].lower()], "")
        s = s[:m.start()] + " " + s[m.end():]
    m = TIME_24.search(s) or TIME_RE.search(s)
    if m:
        tm = _time(m)
        if tm and m.re is TIME_RE and not m[4] and int(tm[:2]) < 12 and re.search(r"\b(?:tonight|evening|dinner|night|party)\b", s, re.I):
            tm = f"{int(tm[:2]) + 12:02d}{tm[2:]}"   # "dinner at 8" is the evening
        if tm: s = s[:m.start()] + " " + s[m.end():]
    if day is None:
        for rx, fn in DATE_RULES:
            m = rx.search(s)
            if m:
                day = fn(m, t)
                if day:
                    s = s[:m.start()] + " " + s[m.end():]
                    s = re.sub(r"\b(?:on )?(?:" + _wd + r")\b,?", " ", s, flags=re.I)   # "Tuesday 2 December": the weekday too
                    s = re.sub(r"\b(?:next|this|coming) (?:week(?:end)?|month)\b", " ", s, flags=re.I)   # "work next week" + "monday"
                    break
    if repeat == "monthly" and day is None: day = t
    return {"day": day, "time": tm, "repeat": repeat, "rest": _clean(s)}


def _time(m):
    if m.re is TIME_24: return f"{int(m[1]):02d}:{m[2]}"
    if m[1]: return {"noon": "12:00", "midday": "12:00", "midnight": "00:00"}[m[1].lower()]
    h, mi, ap = (m[2], m[3], (m[4] or "").lower()) if m[2] else (m[5], m[6], "")
    h, mi = int(h), int(mi or 0)
    if h > 23 or mi > 59: return None
    if ap.startswith("p") and h < 12: h += 12
    elif ap.startswith("a") and h == 12: h = 0
    elif not ap and 1 <= h <= 7: h += 12   # "at 3" means the afternoon
    return f"{h:02d}:{mi:02d}"


# ---------------- events ----------------
def add(title, day, tm=None, repeat="", by="", remind=False):
    title = re.sub(r"\s+", " ", str(title or "")).strip()[:80]
    if not title: raise ValueError("what is it?")
    if isinstance(day, str): day = date.fromisoformat(day)
    if tm and not re.fullmatch(r"([01]\d|2[0-3]):[0-5]\d", tm): raise ValueError("time is HH:MM")
    if repeat not in REPEATS: raise ValueError("repeat is weekly, monthly or yearly")
    with _db() as c:
        cur = c.execute("INSERT INTO events(title,day,time,repeat,by,created,remind) VALUES(?,?,?,?,?,?,?)",
                        (title[:1].upper() + title[1:], day.isoformat(), tm, repeat, by, time.time(), int(bool(remind))))
        return dict(c.execute("SELECT * FROM events WHERE id=?", (cur.lastrowid,)).fetchone())


def update(eid, **ch):
    """Change an event's title, day, time (None: all day) or repeat. -> the event, or None if there's no such one."""
    with _db() as c:
        r = c.execute("SELECT * FROM events WHERE id=?", (int(eid),)).fetchone()
        if not r: return None
        e = dict(r)
        if "title" in ch:
            t = re.sub(r"\s+", " ", str(ch["title"] or "")).strip()[:80]
            if not t: raise ValueError("what is it?")
            e["title"] = t[:1].upper() + t[1:]
        if "day" in ch: e["day"] = date.fromisoformat(str(ch["day"])).isoformat()
        if "time" in ch:
            tm = ch["time"] or None
            if tm and not re.fullmatch(r"([01]\d|2[0-3]):[0-5]\d", tm): raise ValueError("time is HH:MM")
            e["time"] = tm
        if "repeat" in ch:
            if (ch["repeat"] or "") not in REPEATS: raise ValueError("repeat is weekly, monthly or yearly")
            e["repeat"] = ch["repeat"] or ""
        c.execute("UPDATE events SET title=?, day=?, time=?, repeat=? WHERE id=?", (e["title"], e["day"], e["time"], e["repeat"], e["id"]))
        return e


def delete(eid):
    with _db() as c: return c.execute("DELETE FROM events WHERE id=?", (int(eid),)).rowcount


def _occurs(e, d):
    start = date.fromisoformat(e["day"])
    if d < start: return False
    r = e["repeat"] or ""
    if not r: return d == start
    if r == "weekly": return (d - start).days % 7 == 0
    if r == "monthly": return d.day == start.day or (start.day > cal.monthrange(d.year, d.month)[1] and d.day == cal.monthrange(d.year, d.month)[1])
    if r == "yearly": return (d.month, d.day) == (start.month, start.day) or ((start.month, start.day) == (2, 29) and (d.month, d.day) == (2, 28) and not cal.isleap(d.year))
    return False


def events(start=None, days=14):
    """Every occurrence from start (default today) for `days` days, repeats expanded, plus batch reminders."""
    start = start or today()
    days = max(1, min(int(days), 120))
    with _db() as c: rows = [dict(r) for r in c.execute("SELECT * FROM events")]
    out = []
    for i in range(days):
        d = start + timedelta(i)
        for e in rows:
            if _occurs(e, d): out.append({"id": e["id"], "title": e["title"], "day": d.isoformat(), "time": e["time"], "repeat": e["repeat"] or "",
                                          "kind": "event", "start": e["day"], "remind": bool(e.get("remind"))})   # start: a repeating one's first day
    try:
        import reminders
        for r in reminders.get_reminders()["reminders"]:
            if r["due_on"] and start.isoformat() <= r["due_on"] < (start + timedelta(days)).isoformat():
                out.append({"id": None, "title": f"{r['name'].capitalize()} ready", "day": r["due_on"], "time": None, "repeat": "", "kind": "reminder"})
    except Exception:
        pass
    return sorted(out, key=lambda e: (e["day"], e["time"] or "", e["title"]))


def find(what, start=None, days=120):
    """Upcoming events whose title matches the words in `what` (best first)."""
    words = [w for w in re.findall(r"[a-z0-9']+", (what or "").lower()) if w not in ("the", "my", "a", "an", "our")]
    if not words: return []
    hits = {}
    for e in events(start, days):
        if e["kind"] != "event": continue
        t = e["title"].lower(); n = sum(w in t for w in words)
        if n and e["id"] not in hits: hits[e["id"]] = (n, e)
    return [e for n, e in sorted(hits.values(), key=lambda x: (-x[0], x[1]["day"]))]


# ---------------- sentences ----------------
def day_name(d, t=None):
    t = t or today()
    if isinstance(d, str): d = date.fromisoformat(d)
    if d == t: return "today"
    if d == t + timedelta(1): return "tomorrow"
    if 0 < (d - t).days < 7: return d.strftime("%A")
    return f"{d:%A} {d.day} {d:%B}"


def _at(tm):
    if not tm: return ""
    h, m = map(int, tm.split(":"))
    ap = "am" if h < 12 else "pm"; h12 = h % 12 or 12
    return f" at {h12}{':%02d' % m if m else ''}{ap}"


def say_events(evs, span):
    if not evs: return f"Nothing on the calendar {span}."
    by_day = {}
    for e in evs: by_day.setdefault(e["day"], []).append(e["title"] + _at(e["time"]))
    parts = [f"{day_name(d)}: " + ", ".join(v) for d, v in by_day.items()]
    if len(by_day) == 1 and span in ("today", "tomorrow"): return f"{span.capitalize()}: " + ", ".join(next(iter(by_day.values()))) + "."
    return ". ".join(p[0].upper() + p[1:] for p in parts) + "."


def describe_added(e):
    if e.get("remind"):   # "I'll remind you tomorrow at 3pm: Call my brother."
        dn = day_name(e["day"])
        rep = {"weekly": ", and every week", "monthly": ", and every month", "yearly": ", and every year"}.get(e["repeat"] or "", "")
        return f"I'll remind you {'' if dn in ('today', 'tomorrow') else 'on '}{dn}{_at(e['time'])}{rep}: {e['title']}."
    rep = {"weekly": " every week", "monthly": " every month", "yearly": " every year"}.get(e["repeat"] or "", "")
    dn = day_name(e["day"])
    return f"Added {e['title']} {'' if dn in ('today', 'tomorrow') else 'on '}{dn}{_at(e['time'])}{rep}."


# ---------------- phrases (voice/chat and Telegram) ----------------
_NAMES = "|".join(re.escape(n.lower()) for n in persona.all_names())
_PRE = re.compile(r"^(?:(?:hey|ok|okay)\s+)?(?:" + _NAMES + r")?[\s,:!-]*(?:please\s+|can you\s+|could you\s+)*", re.I)
CAL = r"(?:the |my |our )?(?:calendar|agenda|diary|schedule)"
ADD_RES = [re.compile(p, re.I) for p in (
    r"^(?:add|put|write|note|schedule|save)\s+(.+?)\s+(?:to|on|in|into)\s+" + CAL + r"$",
    r"^(?:add|put|write)\s+(?:to|on|in)\s+" + CAL + r"[:,]?\s+(.+)$",
    r"^/cal(?:@\w+)?\s+(?!del\b|delete\b|remove\b)(.+)$",
    r"^(?:cal|calendar|agenda):\s*(.+)$")]
DEL_RES = [re.compile(p, re.I) for p in (
    r"^(?:remove|delete|cancel|take)\s+(.+?)\s+(?:from|off)\s+" + CAL + r"$",
    r"^/cal(?:@\w+)?\s+(?:del|delete|remove)\s+(.+)$")]
SHOW_RE = re.compile(r"^(?:show|open|display)(?: me)?\s+" + CAL + r"$|^/cal(?:@\w+)?$|^(?:what'?s|what is) (?:on )?" + CAL + r"$", re.I)
READ_RE = re.compile(r"^(?:what'?s|what is|anything|is there anything)(?: on| planned| happening)?(?: on " + CAL + r")?\s+(today|tonight|tomorrow|this weekend|this week|next week)"
                     r"|^what (?:do|have) (?:i|we) (?:got |have )?(?:on |planned )?(today|tonight|tomorrow|this weekend|this week|next week)"
                     r"|^(?:what'?s|what is) (?:on )?(?:my|our|the) (?:calendar|agenda|schedule) (?:for )?(today|tomorrow|this weekend|this week|next week)", re.I)


# ---------------- reminders: "remind me to call my brother tomorrow", "put a reminder to do it again in 2 weeks" ----------------
# A reminder is a calendar event marked remind: it's in the morning's list on its day, and with a time it's told at that
# time (automations/calendar_reminders.py). Before 2026-11-11 nothing understood these: "call my brother tomorrow" was
# kept as a "fact", and "the kombucha has been done, can you put a reminder to do it again in 2 weeks" got "I didn't
# catch what to do there", twice.
_REMIND = re.compile(r"\b(?:remind (?:me|us)|(?:put|set|add|make|create)(?: me| us)? (?:a |another |one )?reminder|don'?t let (?:me|us) forget)\b[,:]?\s*(?P<rest>.*)$", re.I)
_REMIND_NOT = re.compile(r"^(?:of|what|when|where|who|why|how|which|if|whether)\b", re.I)   # "you remind me of...", "remind me what's on..."
_REMIND_SAID = re.compile(r"\b(?:you|they|he|she|it|that|this|which|to|will|would|should|did|does|always|never)\s*$", re.I)   # not asked of Karu
_SOON = re.compile(r"\bin (?:(\d+|" + "|".join(NUM) + r"|half an?) (minute|min|hour)s?|(an hour and a half))\b", re.I)
_IT = re.compile(r"^(?:(?:do|make|redo|start|check|get) )?(?:it|that|this|one|them)?(?: again| once more)?$", re.I)
_LEAD = re.compile(r"^(?:(?:to|that|about|for|and|so|then|i (?:need|have|want) to|we (?:need|have|want) to)\s+)+", re.I)


def remind_parse(t):
    """A reminder asked for, anywhere in what was said -> {"action": "add", "remind": True, "text": "<what> on
    <YYYY-MM-DD>[ at HH:MM]"} (text as parse_when reads it), else None. With no day: at a time, the next time the clock
    shows it; with nothing, tomorrow."""
    if len(t) > 300: return None
    m = _REMIND.search(t)
    if not m or _REMIND_NOT.match(m["rest"]): return None
    if _REMIND_SAID.search(t[:m.start()]) and not re.search(r"\b(?:can|could|would|will) you(?: please)?\s*$", t[:m.start()], re.I): return None
    rest, n = m["rest"], now()
    day = tm = None
    s = _SOON.search(rest)
    if s:   # "in 20 minutes", "in two hours"
        if s[3]: mins = 90
        else:
            q = s[1].lower()
            k = 0.5 if q.startswith("half") else int(q) if q.isdigit() else NUM[q]
            mins = round(k * (60 if s[2].lower() == "hour" else 1))
        at = n + timedelta(minutes=max(1, mins))
        day, tm, rest = at.date(), f"{at:%H:%M}", rest[:s.start()] + " " + rest[s.end():]
    w = parse_when(rest, n.date())
    what = _LEAD.sub("", w["rest"]).strip(" ,.:;!?")
    if day is None: day, tm = w["day"], w["time"]
    if _IT.fullmatch(what):   # "The kombucha has been done, can you put a reminder to do it again in 2 weeks": what "it" is
        again = " again" if re.search(r"\b(?:again|once more)\b", what, re.I) else ""
        b = re.sub(r"\b(?:can|could|would|will) you\b|\bplease\b|\b(?:and|so|ok(?:ay)?|now)\s*$", " ", t[:m.start()], flags=re.I)
        wb = parse_when(b, n.date())
        if day is None: day, tm = wb["day"], wb["time"]
        b = re.sub(r"\b(?:has|have|had)? ?(?:been |is |are |was |just )*(?:done|made|finished|ready|bottled)\b|^(?:i|we)(?:'ve| have)? (?:just )?(?:made|did|finished|done)\b", " ", wb["rest"], flags=re.I)
        b = re.sub(r"^(?:the|my|our|a|an)\s+", "", re.sub(r"\s+", " ", b).strip(" ,.:;!?"), flags=re.I)
        if not b or len(b.split()) > 8: return None
        what = b + again
    if not what or len(what.split()) > 14: return None
    if day is None:
        day = n.date() + timedelta(1) if not tm or tm <= f"{n:%H:%M}" else n.date()
    return {"action": "add", "remind": True, "text": f"{what} on {day.isoformat()}" + (f" at {tm}" if tm else "") + (f" {_REPEAT_WORDS[w['repeat']]}" if w["repeat"] else "")}


def parse(text):
    """-> {"action": "add"|"remove"|"show"|"read", ...} for a calendar phrase, else None. Whole-message matches only
    (but a reminder asked for anywhere in it: remind_parse)."""
    t = re.sub(r"\s+", " ", (text or "").strip())
    if not t: return None
    t = _PRE.sub("", t).rstrip(" .!?")
    if (r := remind_parse(t)): return r
    if len(t) > 140: return None
    for rx in ADD_RES:
        m = rx.match(t)
        if m: return {"action": "add", "text": m.group(1)}
    for rx in DEL_RES:
        m = rx.match(t)
        if m: return {"action": "remove", "text": m.group(1)}
    if SHOW_RE.match(t): return {"action": "show"}
    m = READ_RE.match(t)
    if m: return {"action": "read", "span": next(g for g in m.groups() if g).lower()}
    return None


# a calendar add said inside a longer sentence ("No, it's more like today I want you to add that we are going maybe
# to the village"): parse() takes whole commands only, and the router wrote "Added list village to the
# todo list" instead of calling its calendar tool
_LOOSE_VERB = re.compile(r"\b(?:add|put|note(?: down)?|write(?: down)?|schedule|pencil(?: in)?|mark(?: down)?|remind (?:us|me) (?:that|about))\b(?P<rest>.*)$", re.I)
_LOOSE_NOT = re.compile(r"\b(?:list|shopping|to-?do|to do|todos|reminder|alarm|timer|playlist|song|music|queue|favou?rites?|photos?|contacts?)\b", re.I)
_LOOSE_CAL = re.compile(r"(?:\b(?:to|on|in|into)\s+)?" + CAL + r"\b[:,]?", re.I)
_LOOSE_DAY = re.compile(r"\b(?:today|tonight|tomorrow|this (?:morning|afternoon|evening|weekend)|(?:on |next |this )?" + _wd + r"s?|"
                        r"(?:on )?(?:the )?\d{1,2}(?:st|nd|rd|th)?(?: of)? (?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)\w*|"
                        r"(?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)\w* \d{1,2}(?:st|nd|rd|th)?)\b", re.I)
_LOOSE_HEDGE = re.compile(r"\b(?:maybe|probably|perhaps|possibly|i think|kind of|sort of|actually|just|also|please|karu)\b,?", re.I)
_LOOSE_WHO = re.compile(r"^(?:that |this |it |in |there )*(?:(?:we|i|they|you|he|she|" + config.NAMES_RE + r")(?:'re|'m|'ll| are| am| will(?: be)?| shall| want to| wanna| need to| have to| gonna| are gonna)\s+)?", re.I)
# the adding word asked for, not said in passing ("we should add more wood tomorrow")
_LOOSE_ASKED = re.compile(r"(?:^|[,.!?:;]\s*|\b(?:can|could|would|will) you(?: please)?\s+|\bplease\s+|\byou to\s+|\b(?:and|also|then|so|just|now|oh|okay|ok)\s+)$", re.I)
_REPEAT_WORDS = {"weekly": "every week", "monthly": "every month", "yearly": "every year"}


def loose_add(text):
    """A calendar add inside a longer sentence -> the plain command for parse()/run() ("add going to the village on
    2026-11-08 to the calendar"), or None. Needs an adding word and a day, or the calendar named and a day; never a
    list, alarm or music."""
    t = re.sub(r"\s+", " ", (text or "").strip())
    if not t or len(t) > 300 or _LOOSE_NOT.search(t): return None
    m = next((m for m in _LOOSE_VERB.finditer(t) if _LOOSE_ASKED.search(t[:m.start()])), None)
    if not m: return None
    w = parse_when(t)
    if not w["day"] or not (_LOOSE_DAY.search(t) or TIME_RE.search(t) or REPEAT_RE.search(t)): return None
    what = _LOOSE_CAL.sub(" ", m["rest"]).strip(" ,.:;!?")
    if re.fullmatch(r"(?:it|that|this|them)?(?: (?:in|on|for|down))?", what, re.I):   # "..., put it in the calendar"
        what = _LOOSE_CAL.sub(" ", t[:m.start()]).strip(" ,.:;!?")
    what = parse_when(what)["rest"]
    what = _LOOSE_HEDGE.sub(" ", what)
    what = re.sub(r"\s+", " ", what).strip(" ,.:;!?")
    what = _LOOSE_WHO.sub("", what, count=1).strip(" ,.:;!?")
    what = re.sub(r"^(?:to|that|for|about) ", "", what, flags=re.I).strip()
    what = re.sub(r"\b(?:going|go) (?:\w+ )?to\b", lambda x: "going to", what, count=1, flags=re.I)
    if len(what.split()) < 1 or len(what.split()) > 10: return None
    when = f" on {w['day'].isoformat()}" + (f" at {w['time']}" if w["time"] else "") + (f" {_REPEAT_WORDS[w['repeat']]}" if w["repeat"] in _REPEAT_WORDS else "")
    return f"add {what[0].upper() + what[1:]}{when} to the calendar"


def _span(span, t=None):
    t = t or today()
    if span in ("today", "tonight"): return t, 1, "today"
    if span == "tomorrow": return t + timedelta(1), 1, "tomorrow"
    if span == "this weekend":
        sat = t + timedelta((5 - t.weekday()) % 7) if t.weekday() < 5 else t
        return sat, (7 - sat.weekday()), "this weekend"
    if span == "next week":
        mon = t + timedelta(7 - t.weekday()); return mon, 7, "next week"
    return t, 7, "this week"   # "this week": the next seven days


def run(p, by=""):
    """Do what parse() found -> a sentence."""
    a = p["action"]
    if a == "add":
        w = parse_when(p["text"])
        if not w["rest"]: return "What should I put on the calendar?"
        if not w["day"]: return f"When is {w['rest']}? Say it with a day, like “{w['rest']} on Friday at 3pm”."
        try: e = add(w["rest"], w["day"], w["time"], w["repeat"], by, remind=bool(p.get("remind")))
        except ValueError as ex: return f"I couldn't add that: {ex}"
        return describe_added(e)
    if a == "remove":
        w = parse_when(p["text"]); hits = find(w["rest"] or p["text"], w["day"])
        if w["day"]: hits = [h for h in hits if h["day"] == w["day"].isoformat()] or hits
        if not hits: return f"I couldn't find {p['text']} on the calendar."
        e = hits[0]; delete(e["id"])
        return f"Removed {e['title']}" + (" (all of them: it repeated)" if e["repeat"] else f" on {day_name(e['day'])}") + "."
    if a == "read":
        start, days, span = _span(p["span"])
        return say_events(events(start, days), span)
    return say_events(events(today(), 7), "this week")   # "show": the dashboard opens the month view; this is what's said


def handle_text(text, by=""):
    """For telegram.py: -> reply, or None if it isn't a calendar message. /cal lists two weeks, one line per event."""
    p = parse(text)
    if not p: return None
    if p["action"] == "show":
        evs = events(today(), 14)
        if not evs: return "📅 Nothing on the calendar in the next two weeks.\nAdd: /cal dentist tuesday 3pm"
        lines, last = ["📅 Next two weeks"], None
        for e in evs:
            if e["day"] != last: dn = day_name(e["day"]); lines.append(""); lines.append(dn[0].upper() + dn[1:]); last = e["day"]
            lines.append(f"• {e['time'] + ' ' if e['time'] else ''}{e['title']}" + (" 🔁" if e["repeat"] else ""))
        return "\n".join(lines)
    return run(p, by)


# ---------------- HTTP ----------------
@router.get("/agenda")
def get_agenda(start: str = "", days: int = 42):
    try: s = date.fromisoformat(start) if start else today()
    except ValueError: raise HTTPException(400, "start is YYYY-MM-DD")
    return {"today": today().isoformat(), "events": events(s, days)}


@router.post("/agenda")
def post_agenda(body: dict):
    try:
        if body.get("text"):
            w = parse_when(str(body["text"])[:140])
            if not w["day"] or not w["rest"]: raise ValueError("say what and when, like “dentist tuesday 3pm”")
            e = add(w["rest"], w["day"], w["time"], w["repeat"], str(body.get("by") or "app")[:40])
        else:
            e = add(body.get("title"), str(body.get("day") or ""), body.get("time") or None, body.get("repeat") or "", str(body.get("by") or "app")[:40])
    except ValueError as ex:
        raise HTTPException(400, str(ex))
    return {"say": describe_added(e), "event": e}


@router.patch("/agenda/{eid}")
def patch_agenda(eid: int, body: dict):
    ch = {k: body[k] for k in ("title", "day", "time", "repeat") if k in body}
    try: e = update(eid, **ch)
    except ValueError as ex: raise HTTPException(400, str(ex))
    if not e: raise HTTPException(404, "no such event")
    return {"say": "Changed: " + describe_added(e).removeprefix("Added "), "event": e}


@router.delete("/agenda/{eid}")
def delete_agenda(eid: int):
    if not delete(eid): raise HTTPException(404, "no such event")
    return {"ok": True}
