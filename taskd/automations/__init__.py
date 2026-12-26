"""Automations as code: one file in this folder = one automation (see README.md).

An automation file imports the decorators from here:

    from automations import on_time, on_motion, on_presence, on_near_home, every, on_demand

This module stays tiny on purpose: it only checks the decorator arguments and tags the function.
The engine (engine.py) finds the tagged functions, and ctx.py is what they receive.
"""
import re
from config import OWNER, PARTNER   # the two names in config.json, for automations to use

__all__ = ["OWNER", "PARTNER", "on_time", "on_motion", "on_presence", "on_near_home", "on_zone", "on_dashboard", "on_face", "every", "on_demand", "parse_days", "parse_hm"]
DAY_NAMES = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"]
FRAMEWORK = {"__init__", "engine", "ctx", "cli"}   # files in this folder that are not automations

def parse_days(days="daily"):
    """"daily" | "weekdays" | "weekends" | "mon,wed,fri" | ["sat", "sun"]  ->  sorted weekday numbers (Monday = 0)."""
    if days is None: return list(range(7))
    if isinstance(days, str):
        d = days.strip().lower()
        if d in ("daily", "every day", "everyday", "all"): return list(range(7))
        if d == "weekdays": return [0, 1, 2, 3, 4]
        if d == "weekends": return [5, 6]
        parts = [p for p in re.split(r"[\s,]+", d) if p]
    else:
        parts = [str(p).strip().lower() for p in days]
    out = set()
    for p in parts:
        if p[:3] not in DAY_NAMES: raise ValueError(f"unknown day {p!r}: use daily, weekdays, weekends or names like mon, tue")
        out.add(DAY_NAMES.index(p[:3]))
    if not out: raise ValueError("days is empty")
    return sorted(out)

def parse_hm(s):
    """"7:30" / "07:30" -> "07:30" (24-hour clock, the home time zone)."""
    m = re.fullmatch(r"\s*(\d{1,2}):(\d{2})\s*", str(s))
    if not m or int(m[1]) > 23 or int(m[2]) > 59: raise ValueError(f"time must look like 07:30, got {s!r}")
    return f"{int(m[1]):02d}:{m[2]}"

def _tag(fn, trig):
    if not callable(fn): raise TypeError("put the decorator directly above a def")
    fn.__dict__.setdefault("_triggers", []).append(trig)
    return fn

def on_time(at, days="daily"):
    """Run at a clock time (the home time zone) on the given days."""
    t = {"type": "time", "at": parse_hm(at), "days": parse_days(days)}
    return lambda fn: _tag(fn, t)

def on_motion(fn=None):
    """Run when the dashboard camera sees sustained motion (at most once per 10 s). Works as @on_motion or @on_motion()."""
    if fn is None: return lambda f: _tag(f, {"type": "motion"})
    return _tag(fn, {"type": "motion"})

def on_presence(who, change):
    """Run when a person (Home Assistant name, or "anyone") arrives home or leaves."""
    if change not in ("arrive", "leave"): raise ValueError('change must be "arrive" or "leave"')
    if not isinstance(who, str) or not who.strip(): raise ValueError("who must be a name or 'anyone'")
    t = {"type": "presence", "who": who.strip(), "change": change}
    return lambda fn: _tag(fn, t)

def on_near_home(who, km):
    """Run when a person (or "anyone") comes within `km` of home without being home yet."""
    if not isinstance(km, (int, float)) or not 0 < km <= 500: raise ValueError("km must be a number between 0 and 500")
    if not isinstance(who, str) or not who.strip(): raise ValueError("who must be a name or 'anyone'")
    t = {"type": "near_home", "who": who.strip(), "km": float(km)}
    return lambda fn: _tag(fn, t)

def on_zone(who="anyone", zone="any", change="enter"):
    """Run when a person's Home Assistant zone changes -- more general than @on_presence, which only ever looks
    at home/not-home. "enter" fires when they arrive in `zone`, "leave" when they leave it. `zone` is a zone's
    friendly name as Home Assistant reports it (e.g. "home", "Robin's work"), "not_home" (no recognized zone), or
    "any" (every change, to any zone). `who` is a name or "anyone"."""
    if change not in ("enter", "leave"): raise ValueError('change must be "enter" or "leave"')
    if not isinstance(who, str) or not who.strip(): raise ValueError("who must be a name or 'anyone'")
    if not isinstance(zone, str) or not zone.strip(): raise ValueError("zone must be a zone name or 'any'")
    t = {"type": "zone", "who": who.strip(), "zone": zone.strip(), "change": change}
    return lambda fn: _tag(fn, t)

def on_face(who="anyone"):
    """Run when the dashboard's local face recognition recognizes an enrolled person (never for "unknown").
    ctx.event: {"type": "face", "who": ..., "score": ...}."""
    if not isinstance(who, str) or not who.strip(): raise ValueError("who must be a name or 'anyone'")
    t = {"type": "face", "who": who.strip()}
    return lambda fn: _tag(fn, t)

def on_dashboard(fn=None):
    """Run when the dashboard reconnects (after a page load or a minute of silence) or reports a camera change
    (on/off, or a new reason). ctx.event: {"type": "dashboard", "change": "connect" | "camera", "camera": {...}}."""
    if fn is None: return lambda f: _tag(f, {"type": "dashboard"})
    return _tag(fn, {"type": "dashboard"})

def every(seconds):
    """Run repeatedly, every `seconds` (at least 10). Runs that do nothing are not logged and don't count."""
    if not isinstance(seconds, (int, float)) or seconds < 10: raise ValueError("every() needs at least 10 seconds")
    t = {"type": "every", "seconds": float(seconds)}
    return lambda fn: _tag(fn, t)

def on_demand(fn):
    """What "Run now" (dashboard, app, `cli run`) runs. Without one, Run now runs the first handler in the file."""
    return _tag(fn, {"type": "demand"})
