"""Batch reminders: say when you started something that takes a while (kombucha), and once it's ready you're
reminded every day until you say you've done it again -- which starts the next batch's countdown.

The reminder itself (Telegram every day once it's due, Karu out loud when you're home) is the automation
automations/reminders.py; this module only keeps the dates and understands the phrases, for voice/chat (intent.py)
and the Telegram group (telegram.py), so both answer at once with the date of the next reminder.

    "I made kombucha" / "kombucha done" / "/kombucha done"   -> started today: reminders from day AFTER_DAYS
    "stop kombucha" / "/kombucha stop"                        -> no batch going, no reminders
    "when is the kombucha ready" / "/kombucha"                -> where it stands

Stored in ~/karu/data/reminders.json: {"kombucha": {"started": "2026-10-31", "by": "telegram"}}.

    GET  /reminders[?on=date]     {"reminders": [{"key", "name", "started", "due_on", "due", "days"}, ...]}
    POST /reminders/{key}         {"action": "made" | "stop", "on"?: "YYYY-MM-DD" (made: started that day, not today)}
"""
import os, re, json, threading
import config
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo
from fastapi import APIRouter, HTTPException
import persona

FILE = config.data("reminders.json")
TZ = config.TZ
# key -> name, after how many days to start reminding, and the word(s) that name it in a sentence
ITEMS = {
    "kombucha": {"name": "kombucha", "after_days": 13, "words": r"kombucha|kombutcha|combucha|kambucha|booch"},
}
router = APIRouter()
_lock = threading.Lock()


def today():
    return datetime.now(TZ).date()


def _load():
    try:
        with open(FILE) as f: d = json.load(f)
        return d if isinstance(d, dict) else {}
    except (FileNotFoundError, ValueError):
        return {}


def _save(d):
    tmp = FILE + ".tmp"
    with open(tmp, "w") as f: json.dump(d, f, indent=1)
    os.replace(tmp, FILE)


def status(key, on=None):
    """-> {"key", "name", "started", "due_on", "due", "days"}; started/due_on are None when no batch is going."""
    it, on = ITEMS[key], on or today()
    s = _load().get(key) or {}
    started = date.fromisoformat(s["started"]) if s.get("started") else None
    due_on = started + timedelta(days=it["after_days"]) if started else None
    return {"key": key, "name": it["name"], "started": started and started.isoformat(), "due_on": due_on and due_on.isoformat(),
            "due": bool(due_on and on >= due_on), "days": (on - started).days if started else None}


def made(key, by="", on=None):
    with _lock:
        d = _load(); d[key] = {"started": (on or today()).isoformat(), "by": by}; _save(d)
    return status(key, on)


def stop(key):
    with _lock:
        d = _load(); d.pop(key, None); _save(d)
    return status(key)


def _day(iso):
    d = date.fromisoformat(iso)
    return f"{d:%A} {d.day} {d:%B}"   # "Thursday 13 November"


def describe(st):
    """Where a batch stands, as a spoken sentence."""
    n = st["name"]
    if not st["started"]: return f"No {n} batch is going. Tell me when you make one and I'll remind you when it's ready."
    if st["due"]: return f"The {n} has been going {st['days']} days, since {_day(st['started'])}. It's ready."
    left = (date.fromisoformat(st["due_on"]) - today()).days
    ago = "today" if st["days"] == 0 else "yesterday" if st["days"] == 1 else f"{st['days']} days ago"
    return (f"The {n} was started {ago}. "
            f"I'll remind you on {_day(st['due_on'])}, in {left} day{'s' if left != 1 else ''}.")


# ---------------- phrases ----------------
def _rules():
    out = []
    for key, it in ITEMS.items():
        w = r"(?:the |my |a |some |new |a new |another )?(?:batch of |new batch of )?(?:" + it["words"] + r")(?: batch)?"
        out += [
            (re.compile(r"^/" + key + r"(?:@\w+)?\s+(?:done|made|new|started|bottled)$"), "made", key),
            (re.compile(r"^/" + key + r"(?:@\w+)?\s+(?:stop|off|cancel)$"), "stop", key),
            (re.compile(r"^/" + key + r"(?:@\w+)?$"), "status", key),
            (re.compile(r"^(?:i |we )?(?:just |have |'ve )?(?:made|started|brewed|bottled|did|done|prepared|set up|put on)\s+" + w + r"(?: today| now)?$"), "made", key),
            (re.compile(r"^" + w + r"\s+(?:is |'s )?(?:done|made|started|bottled|brewing|on)(?: today| now)?$"), "made", key),
            (re.compile(r"^(?:stop|cancel|no more|turn off)(?: the| my)?\s+(?:" + it["words"] + r")(?: reminders?)?$"), "stop", key),
            (re.compile(r"^(?:when(?:'s| is| will)|is) " + w + r" (?:be )?(?:ready|done)$|^how(?:'s| is) " + w + r"(?: doing| going)?$|^"
                        + w + r" status$"), "status", key),
        ]
    return out
RULES = _rules()
_NAMES = "|".join(re.escape(n.lower()) for n in persona.all_names())   # "hey karu, ..." (a rename needs a restart)
_PRE = re.compile(r"^(?:(?:hey|ok|okay)\s+)?(?:" + _NAMES + r")?[\s,:!-]*(?:please\s+)?", re.I)


def parse(text):
    """-> (action, key) for a reminder phrase, else None. Whole-message matches only ("I made kombucha", "/kombucha done")."""
    t = re.sub(r"\s+", " ", (text or "").strip().lower())
    if len(t) > 80: return None
    t = _PRE.sub("", t).rstrip(" .!?")
    t = t.replace("i've ", "i ").replace("we've ", "we ")
    for rx, action, key in RULES:
        if rx.fullmatch(t): return action, key
    return None


def run(action, key, by="", on=None):
    """Do it and say so. on: the day it was started, if not today (made by hand in the app)."""
    if action == "made":
        st = made(key, by, on)
        when = "today" if not on or on == today() else "on " + _day(st["started"])
        return f"Got it, {st['name']} started {when}. I'll remind you on {_day(st['due_on'])}, and every day after until you tell me you've made the next one."
    if action == "stop":
        st = stop(key)
        return f"OK, no {st['name']} batch going: no more {st['name']} reminders."
    return describe(status(key))


def handle_text(text, by=""):
    """For telegram.py: -> reply, or None if it isn't a reminder phrase."""
    p = parse(text)
    return run(p[0], p[1], by) if p else None


# ---------------- HTTP (the reminders automation reads GET /reminders) ----------------
@router.get("/reminders")
def get_reminders(on: str = ""):
    """on=YYYY-MM-DD: as of that day (the automations engine passes its own clock); default today."""
    try: d = date.fromisoformat(on) if on else None
    except ValueError: raise HTTPException(400, "on is YYYY-MM-DD")
    return {"reminders": [status(k, d) for k in ITEMS]}


@router.post("/reminders/{key}")
def post_reminder(key: str, body: dict):
    if key not in ITEMS: raise HTTPException(404, "unknown reminder")
    action = body.get("action")
    if action not in ("made", "stop"): raise HTTPException(400, "action is made or stop")
    try: on = date.fromisoformat(body["on"]) if body.get("on") else None
    except (ValueError, TypeError): raise HTTPException(400, "on is YYYY-MM-DD")
    if on and on > today(): raise HTTPException(400, "on can't be in the future")
    return {"say": run(action, key, str(body.get("by") or "app")[:40], on), **status(key)}
