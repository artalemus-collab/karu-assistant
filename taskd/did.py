"""What Karu did: every turn that did something (a list item, the calendar, music, a recipe, the phone's alarm...) or
tried and couldn't, for the dashboard's "Karu today" panel (GET /dash/did), so a mistake is seen and a tap from fixed.

    did.log(text, say, kind="", where="")     # intent.py, api.py's /phone/talk, call.py
    did.today() -> [{"ts", "kind", "icon", "heard", "said", "where", "failed"}], newest first
"""
import os, re, sqlite3, threading, time
import config
from datetime import datetime
from zoneinfo import ZoneInfo

DB = config.data("did.sqlite3")
TZ = config.TZ
_lock = threading.Lock()

FAILED_RE = re.compile(r"^(?:sorry|hmm, actually i didn't catch|i couldn'?t|i can'?t|i cannot|i found no|nothing (?:is )?playing)|didn'?t manage|lost my words", re.I)
# (kind, icon, what in Karu's answer says it): the first that matches
KINDS = [("list", "🛒", r"\b(?:shopping|todo|to-do) list\b|\blist\b.*\b(?:added|removed|has)\b|\b(?:added|removed)\b.*\blist\b"),
         ("calendar", "📅", r"\bcalendar\b|\bAdded .+ on (?:mon|tues|wednes|thurs|fri|satur|sun)day\b|\bevent\b"),
         ("reminder", "⏰", r"\bremind"),
         ("alarm", "⏰", r"\balarm\b|\btimer\b"),
         ("recipe", "🍳", r"\brecipe\b|\bmarmiton\b"),
         ("video", "▶️", r"\byoutube\b|\bvideo\b"),
         ("music", "🎵", r"\bplaying\b|\bpaused\b|\bnext(?: one)?\b|\bvolume\b|\blouder\b|\bquieter\b|\bmusic\b|\bsong\b|\bmix\b"),
         ("search", "🔎", r"\bsearch(?:ed)?\b|\bweb\b"),
         ("message", "💬", r"\btext\b|\bwhatsapp\b|\bmessage\b|\bcalling\b"),
         ("phone", "📱", r"\bclosed\b|\bopening\b|\bphone\b|\bscreen\b"),
         ("weather", "🌡️", r"\bweather\b|\bdegrees\b|\bforecast\b")]


def _db():
    db = sqlite3.connect(DB, timeout=10)
    db.execute("create table if not exists did(id integer primary key autoincrement, ts real, kind text, heard text, said text, "
               "place text, failed integer)")
    return db


def kind_of(say):
    for k, icon, rx in KINDS:
        if re.search(rx, say or "", re.I): return k, icon
    return "other", "✨"


def log(text, say, kind="", where=""):
    """A turn that did something, or tried: what was heard and what Karu answered. Never raises (the turn matters more)."""
    if not say: return
    try:
        k = kind or kind_of(say)[0]
        with _lock:
            db = _db()
            try:
                db.execute("insert into did(ts,kind,heard,said,place,failed) values(?,?,?,?,?,?)",
                           (time.time(), k, (text or "")[:300], say[:400], where or "", int(bool(FAILED_RE.search(say)))))
                db.commit()
            finally:
                db.close()
    except Exception:
        pass


def today(limit=40):
    """Today's (home time) entries, newest first."""
    start = datetime.now(TZ).replace(hour=0, minute=0, second=0, microsecond=0).timestamp()
    db = _db()
    try:
        rows = db.execute("select ts,kind,heard,said,place,failed from did where ts>=? order by id desc limit ?", (start, limit)).fetchall()
    finally:
        db.close()
    icons = {k: i for k, i, _ in KINDS}
    return [{"ts": ts, "time": datetime.fromtimestamp(ts, TZ).strftime("%H:%M"), "kind": k, "icon": icons.get(k, "✨"),
             "heard": h, "said": s, "where": p, "failed": bool(f)} for ts, k, h, s, p, f in rows]
