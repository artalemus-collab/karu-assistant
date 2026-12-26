"""Automations: rules with a trigger, conditions and actions, run by a background thread in taskd-api.

Every action comes from a fixed whitelist (no shell, no HTTP, no code). All times are the home time zone, never the
server's clock zone. Rules, persisted engine state and the run log live in ~/karu/data/automations.sqlite3.

Rule: {id, name, enabled, trigger, conditions[], actions[], cooldown_minutes, once_per_day, ignore_quiet_hours}
  triggers   time {at "HH:MM", days[]} | presence {who, event arrive|leave} | near_home {who, radius_km} |
             first_motion {after, before}
  conditions time_between {from, to} | person_home {who, state home|away} | weekday {days[]}
  actions    say {text} (templates {name} {time} {weather}) | say_weather | play_music {query | shuffle} |
             stop_music | notify_phone {who, text} | wake_dashboard
"""
import os, re, json, time, math, sqlite3, secrets, threading, datetime as dt
import config
from zoneinfo import ZoneInfo
import httpx
import persona, dashdata
from fastapi import APIRouter, HTTPException
import inbox, music

TZ = config.TZ
DB = config.data("automations.sqlite3")
HA = config.service("home_assistant")
HA_TOKEN_FILE = config.data("ha_token")
QUIET = ("22:00", "07:00")
MAX_RUNS_PER_HOUR = 20
HA_POLL_S = 20
DASH_CONNECTED_S = 60
DAYS = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"]
TRIGGERS = ["time", "presence", "near_home", "first_motion"]
CONDITIONS = ["time_between", "person_home", "weekday"]
ACTIONS = ["say", "say_weather", "play_music", "stop_music", "notify_phone", "wake_dashboard"]
NOISY = {"say", "say_weather", "play_music", "wake_dashboard"}   # held back during quiet hours

router = APIRouter()
L = threading.RLock()

# ---------------- hooks (replaced by the tests) ----------------
def now():
    return dt.datetime.now(TZ)

def _ha_token():
    with open(HA_TOKEN_FILE) as f: return f.read().strip()

def ha_states():
    r = httpx.get(HA + "/api/states", headers={"Authorization": "Bearer " + _ha_token()}, timeout=8)
    r.raise_for_status(); return r.json()

def ha_notify_services():
    r = httpx.get(HA + "/api/services", headers={"Authorization": "Bearer " + _ha_token()}, timeout=8)
    r.raise_for_status()
    return sorted(next((d for d in r.json() if d["domain"] == "notify"), {}).get("services", {}).keys())

def ha_notify(service, message):
    if not re.fullmatch(r"mobile_app_[a-z0-9_]+", service): raise ValueError("not a phone notify service")
    r = httpx.post(f"{HA}/api/services/notify/{service}", headers={"Authorization": "Bearer " + _ha_token()},
                   json={"title": persona.name(), "message": message}, timeout=8)
    r.raise_for_status()

weather_fn = None          # api.py sets this to its cached /dash/weather function

def deliver(type_, payload):
    inbox.push(type_, payload)

def dashboard_connected():
    return time.time() - getattr(inbox, "LAST_POLL", 0) < DASH_CONNECTED_S

# ---------------- storage ----------------
def db():
    c = sqlite3.connect(DB, timeout=30); c.row_factory = sqlite3.Row
    c.execute("PRAGMA journal_mode=WAL")
    c.executescript("""CREATE TABLE IF NOT EXISTS rules(id TEXT PRIMARY KEY, json TEXT, created REAL, updated REAL);
    CREATE TABLE IF NOT EXISTS state(k TEXT PRIMARY KEY, v TEXT);
    CREATE TABLE IF NOT EXISTS log(id INTEGER PRIMARY KEY AUTOINCREMENT, ts REAL, rule_id TEXT, rule_name TEXT, trigger TEXT,
        actions TEXT, ok INTEGER, error TEXT, ms INTEGER, test INTEGER DEFAULT 0);""")
    return c

def sget(k, default=None):
    r = db().execute("select v from state where k=?", (k,)).fetchone()
    return json.loads(r[0]) if r else default

def sset(k, v):
    c = db(); c.execute("insert or replace into state(k,v) values(?,?)", (k, json.dumps(v))); c.commit()

def rules():
    return [json.loads(r["json"]) for r in db().execute("select json from rules order by created")]

def get_rule(rid):
    r = db().execute("select json from rules where id=?", (rid,)).fetchone()
    return json.loads(r[0]) if r else None

def save_rule(rule, new=False):
    c = db(); t = time.time()
    if new: c.execute("insert into rules(id,json,created,updated) values(?,?,?,?)", (rule["id"], json.dumps(rule), t, t))
    else: c.execute("update rules set json=?, updated=? where id=?", (json.dumps(rule), t, rule["id"]))
    c.commit()

def write_log(rule, trigger, actions, ok, error, ms, test=False):
    c = db()
    c.execute("insert into log(ts,rule_id,rule_name,trigger,actions,ok,error,ms,test) values(?,?,?,?,?,?,?,?,?)",
              (time.time(), rule.get("id"), rule.get("name"), trigger, json.dumps(actions), int(ok), error, ms, int(test)))
    c.execute("delete from log where id < (select max(id) - 2000 from log)"); c.commit()

# ---------------- validation (also used for AI drafts) ----------------
class Invalid(ValueError): pass

def _keys(d, allowed, required, where):
    if not isinstance(d, dict): raise Invalid(f"{where} must be an object")
    extra = set(d) - set(allowed)
    if extra: raise Invalid(f"{where}: unknown field(s) {', '.join(sorted(extra))}")
    missing = [k for k in required if k not in d]
    if missing: raise Invalid(f"{where}: missing {', '.join(missing)}")

def _hhmm(v, where):
    if not isinstance(v, str) or not re.fullmatch(r"([01]\d|2[0-3]):[0-5]\d", v): raise Invalid(f"{where} must be HH:MM (24 h)")
    return v

def _text(v, where, n=300):
    if not isinstance(v, str) or not v.strip(): raise Invalid(f"{where} must be non-empty text")
    if len(v) > n: raise Invalid(f"{where} is too long")
    return v.strip()

def _days(v, where):
    if v is None: return []
    if not isinstance(v, list) or any(d not in DAYS for d in v): raise Invalid(f"{where} must be a list of {', '.join(DAYS)}")
    return sorted(set(v), key=DAYS.index)

def _who(v, where):
    return _text(v, where, 60)

def validate(rule):
    """-> a clean rule (unknown fields rejected, every type from the whitelist). Raises Invalid."""
    _keys(rule, ["id", "name", "enabled", "trigger", "conditions", "actions", "cooldown_minutes", "once_per_day", "ignore_quiet_hours"],
          ["name", "trigger", "actions"], "rule")
    out = {"id": rule.get("id"), "name": _text(rule["name"], "name", 80), "enabled": bool(rule.get("enabled", True)),
           "cooldown_minutes": rule.get("cooldown_minutes", 0), "once_per_day": bool(rule.get("once_per_day", False)),
           "ignore_quiet_hours": bool(rule.get("ignore_quiet_hours", False))}
    if not isinstance(out["cooldown_minutes"], int) or isinstance(out["cooldown_minutes"], bool) or not 0 <= out["cooldown_minutes"] <= 10080:
        raise Invalid("cooldown_minutes must be a whole number from 0 to 10080")
    t = rule["trigger"]
    if not isinstance(t, dict) or t.get("type") not in TRIGGERS: raise Invalid(f"trigger.type must be one of {', '.join(TRIGGERS)}")
    ty = t["type"]
    if ty == "time":
        _keys(t, ["type", "at", "days"], ["at"], "trigger"); out["trigger"] = {"type": ty, "at": _hhmm(t["at"], "trigger.at"), "days": _days(t.get("days"), "trigger.days")}
    elif ty == "presence":
        _keys(t, ["type", "who", "event"], ["who", "event"], "trigger")
        if t["event"] not in ("arrive", "leave"): raise Invalid("trigger.event must be arrive or leave")
        out["trigger"] = {"type": ty, "who": _who(t["who"], "trigger.who"), "event": t["event"]}
    elif ty == "near_home":
        _keys(t, ["type", "who", "radius_km"], ["who", "radius_km"], "trigger")
        r = t["radius_km"]
        if not isinstance(r, (int, float)) or isinstance(r, bool) or not 0.2 <= r <= 100: raise Invalid("trigger.radius_km must be 0.2 to 100")
        out["trigger"] = {"type": ty, "who": _who(t["who"], "trigger.who"), "radius_km": float(r)}
    else:
        _keys(t, ["type", "after", "before"], [], "trigger")
        out["trigger"] = {"type": ty, "after": _hhmm(t.get("after", "05:00"), "trigger.after"), "before": _hhmm(t.get("before", "12:00"), "trigger.before")}
    conds = rule.get("conditions") or []
    if not isinstance(conds, list) or len(conds) > 5: raise Invalid("conditions must be a list of at most 5")
    out["conditions"] = []
    for i, c in enumerate(conds):
        w = f"conditions[{i}]"
        if not isinstance(c, dict) or c.get("type") not in CONDITIONS: raise Invalid(f"{w}.type must be one of {', '.join(CONDITIONS)}")
        if c["type"] == "time_between":
            _keys(c, ["type", "from", "to"], ["from", "to"], w)
            out["conditions"].append({"type": "time_between", "from": _hhmm(c["from"], w + ".from"), "to": _hhmm(c["to"], w + ".to")})
        elif c["type"] == "person_home":
            _keys(c, ["type", "who", "state"], ["who", "state"], w)
            if c["state"] not in ("home", "away"): raise Invalid(f"{w}.state must be home or away")
            out["conditions"].append({"type": "person_home", "who": _who(c["who"], w + ".who"), "state": c["state"]})
        else:
            _keys(c, ["type", "days"], ["days"], w)
            days = _days(c["days"], w + ".days")
            if not days: raise Invalid(f"{w}.days must not be empty")
            out["conditions"].append({"type": "weekday", "days": days})
    acts = rule["actions"]
    if not isinstance(acts, list) or not 1 <= len(acts) <= 5: raise Invalid("actions must be a list of 1 to 5")
    out["actions"] = []
    for i, a in enumerate(acts):
        w = f"actions[{i}]"
        if not isinstance(a, dict) or a.get("type") not in ACTIONS: raise Invalid(f"{w}.type must be one of {', '.join(ACTIONS)}")
        ty = a["type"]
        if ty == "say":
            _keys(a, ["type", "text"], ["text"], w); out["actions"].append({"type": ty, "text": _text(a["text"], w + ".text")})
        elif ty == "play_music":
            _keys(a, ["type", "query", "shuffle"], [], w)
            q, sh = a.get("query"), bool(a.get("shuffle", False))
            if q is not None: q = _text(q, w + ".query", 80)
            if not q and not sh: raise Invalid(f"{w}: give a query or shuffle: true")
            out["actions"].append({"type": ty, **({"query": q} if q else {"shuffle": True})})
        elif ty == "notify_phone":
            _keys(a, ["type", "who", "text"], ["who", "text"], w)
            out["actions"].append({"type": ty, "who": _who(a["who"], w + ".who"), "text": _text(a["text"], w + ".text")})
        else:
            _keys(a, ["type"], [], w); out["actions"].append({"type": ty})
    return out

# ---------------- time helpers (the home time zone) ----------------
def hm(t): return t.strftime("%H:%M")

def between(t, a, b):
    """HH:MM t in [a, b), wrapping past midnight."""
    return a <= t < b if a <= b else (t >= a or t < b)

def in_quiet(n=None):
    q = sget("quiet_hours", list(QUIET))
    return between(hm(n or now()), q[0], q[1])

def next_run(rule, n=None):
    t = rule["trigger"]
    if t["type"] != "time" or not rule.get("enabled"): return None
    n = n or now(); hh, mm = map(int, t["at"].split(":"))
    for d in range(8):
        c = (n + dt.timedelta(days=d)).replace(hour=hh, minute=mm, second=0, microsecond=0)
        if c > n and (not t["days"] or DAYS[c.weekday()] in t["days"]): return c.isoformat()
    return None

# ---------------- people (Home Assistant) ----------------
_states = {"t": 0.0, "list": []}
def persons(states=None):
    """-> [{entity, name, state, lat, lon, trackers}] from HA person.* entities (after a restart: the last saved list)."""
    if states is None and not _states["list"]: return sget("ha_people", []) or []
    out = []
    for s in states if states is not None else _states["list"]:
        if not s.get("entity_id", "").startswith("person."): continue
        a = s.get("attributes", {})
        out.append({"entity": s["entity_id"], "name": dashdata.person_name(s), "state": s.get("state"),
                    "lat": a.get("latitude"), "lon": a.get("longitude"), "trackers": a.get("device_trackers", [])})
    return out

def home_coords(states=None):
    z = next((s for s in (states if states is not None else _states["list"]) if s.get("entity_id") == "zone.home"), None)
    return (z["attributes"]["latitude"], z["attributes"]["longitude"]) if z else None

def _norm(s): return re.sub(r"[^a-z0-9]+", "", str(s or "").lower())

def find_people(who, ps=None):
    ps = ps if ps is not None else persons()
    if _norm(who) in ("anyone", "anybody", "someone", "everyone", "any"): return ps
    w = _norm(who)
    return [p for p in ps if w in (_norm(p["name"]), _norm(p["entity"][7:])) or _norm(p["name"]).startswith(w)]

def km(a, b):
    la1, lo1, la2, lo2 = map(math.radians, (a[0], a[1], b[0], b[1]))
    h = math.sin((la2 - la1) / 2) ** 2 + math.cos(la1) * math.cos(la2) * math.sin((lo2 - lo1) / 2) ** 2
    return 6371 * 2 * math.asin(math.sqrt(h))

# ---------------- actions ----------------
WMO = {0: "clear", 1: "mostly clear", 2: "partly cloudy", 3: "cloudy", 45: "foggy", 48: "foggy", 51: "drizzly", 53: "drizzly", 55: "drizzly",
       61: "rainy", 63: "rainy", 65: "very rainy", 71: "snowy", 73: "snowy", 75: "very snowy", 80: "showery", 81: "showery", 82: "stormy",
       95: "stormy", 96: "stormy", 99: "stormy"}
def weather_summary():
    """A short sentence composed by code (never by an LLM) from the dashboard's weather data."""
    try: w = weather_fn() if weather_fn else None
    except Exception: w = None
    if not w: return "I don't have the weather right now."
    c, d = w.get("current", {}), w.get("daily", {})
    try:
        s = f"It's {round(c['temperature_2m'])} degrees and {WMO.get(c.get('weather_code'), 'mixed')} outside."
        s += f" Today: up to {round(d['temperature_2m_max'][0])}, down to {round(d['temperature_2m_min'][0])}"
        p = (d.get("precipitation_probability_max") or [None])[0]
        s += f", {p}% chance of rain." if p is not None else "."
        return s
    except (KeyError, IndexError, TypeError):
        return "I don't have the weather right now."

def render(text, ctx):
    """Only these placeholders exist; anything else in braces stays as typed."""
    return (text.replace("{name}", ctx.get("name") or "").replace("{time}", hm(now()))
                .replace("{weather}", weather_summary() if "{weather}" in text else "")).replace("  ", " ").strip()

def phone_service(who, services):
    """person -> notify.mobile_app_<device> via the person's device tracker; or a service named directly."""
    if who in services and who.startswith("mobile_app_"): return who
    for p in find_people(who):
        for tr in p["trackers"]:
            s = "mobile_app_" + tr.split(".", 1)[-1]
            if s in services: return s
    w = _norm(who)
    return next((s for s in services if s.startswith("mobile_app_") and w and w in _norm(s)), None)

def do_action(a, ctx, quiet, connected):
    ty = a["type"]
    if ty in NOISY and quiet: return "skipped: quiet hours"
    if ty in ("say", "say_weather", "wake_dashboard") and not connected: return "skipped: dashboard not connected"
    if ty == "say":
        text = render(a["text"], ctx); deliver("say", {"text": text, "rule": ctx["rule"]}); return "said: " + text
    if ty == "say_weather":
        text = weather_summary(); deliver("say", {"text": text, "rule": ctx["rule"]}); return "said: " + text
    if ty == "wake_dashboard":
        deliver("wake", {"rule": ctx["rule"]}); return "woke the dashboard"
    if ty == "play_music":
        say = music.command("play", a["query"]) if a.get("query") else music.command("shuffle")
        return "music: " + say
    if ty == "stop_music":
        return "music: " + music.command("pause")
    if ty == "notify_phone":
        svc = phone_service(a["who"], ha_notify_services())
        if not svc: raise RuntimeError(f"no phone found for {a['who']}")
        text = render(a["text"], ctx); ha_notify(svc, text); return f"notified {svc}: {text}"
    raise RuntimeError("unknown action")

# ---------------- running ----------------
def conditions_ok(rule, n, ps):
    for c in rule["conditions"]:
        if c["type"] == "time_between" and not between(hm(n), c["from"], c["to"]): return False, "time_between"
        if c["type"] == "weekday" and DAYS[n.weekday()] not in c["days"]: return False, "weekday"
        if c["type"] == "person_home":
            hit = find_people(c["who"], ps)
            home = [p for p in hit if p["state"] == "home"]
            if (c["state"] == "home" and not home) or (c["state"] == "away" and (not hit or home)): return False, "person_home"
    return True, ""

# ---------------- execution registry (in memory: what is running now, recent starts for the dashboard toast) ----------------
RUNNING, STARTS, _seq = {}, [], [0]
ACTION_LABELS = {"say": "Speaking", "say_weather": "Telling the weather", "play_music": "Starting music", "stop_music": "Stopping music",
                 "notify_phone": "Notifying a phone", "wake_dashboard": "Waking the dashboard"}

def _started(rule):
    with L:
        _seq[0] += 1
        STARTS.append({"seq": _seq[0], "id": rule["id"], "name": rule["name"], "ts": time.time()}); del STARTS[:-20]
        RUNNING[rule["id"]] = {"step": 0, "total": len(rule["actions"]), "action_label": "", "started": time.time()}

def _step(rule, i, a):
    with L:
        if rule["id"] in RUNNING: RUNNING[rule["id"]].update(step=i + 1, action_label=ACTION_LABELS.get(a["type"], a["type"]))

def _finished(rule):
    with L: RUNNING.pop(rule["id"], None)

def run(rule, trigger, ctx=None, test=False, manual=False):
    """Run the actions now; log every run. Tests and manual runs bypass quiet hours, cooldown and limits."""
    _started(rule)
    try: return _run(rule, trigger, ctx, test, manual)
    finally: _finished(rule)

def _run(rule, trigger, ctx, test, manual):
    t0 = time.time(); ctx = {"rule": rule["name"], **(ctx or {})}
    if "name" not in ctx:
        home = [p for p in persons() if p["state"] == "home"]
        ctx["name"] = home[0]["name"].split()[0] if len(home) == 1 else ""
    quiet, connected = (in_quiet() and not rule.get("ignore_quiet_hours") and not test and not manual), dashboard_connected()
    results, ok, err = [], True, ""
    for i, a in enumerate(rule["actions"]):
        _step(rule, i, a)
        try:
            results.append({"type": a["type"], "result": do_action(a, ctx, quiet, connected)})
        except Exception as e:
            ok, err = False, (err + "; " if err else "") + f"{a['type']}: {str(e)[:150]}"
            results.append({"type": a["type"], "result": "error: " + str(e)[:150]})
    ms = int((time.time() - t0) * 1000)
    write_log(rule, trigger, results, ok, err, ms, test)
    if not test: sset(f"last_run:{rule['id']}", {"ts": time.time(), "date": now().date().isoformat()})
    return {"ok": ok, "error": err, "actions": results, "ms": ms}

def fire(rule, trigger, ctx=None):
    """A trigger matched: check pause, enabled, conditions, cooldown, once-per-day and the hourly limit, then run."""
    with L:
        if sget("paused", False) or not rule.get("enabled"): return None
        n = now()
        ok, why = conditions_ok(rule, n, persons())
        if not ok: return None
        last = sget(f"last_run:{rule['id']}")
        if last and rule.get("cooldown_minutes") and time.time() - last["ts"] < rule["cooldown_minutes"] * 60: return None
        if last and rule.get("once_per_day") and last["date"] == n.date().isoformat(): return None
        runs = db().execute("select count(*) from log where test=0 and ts>? and coalesce(error,'') not like 'skipped: more than%'",
                            (time.time() - 3600,)).fetchone()[0]
        if runs >= MAX_RUNS_PER_HOUR:
            write_log(rule, trigger, [], False, f"skipped: more than {MAX_RUNS_PER_HOUR} runs in the last hour", 0)
            return None
        return run(rule, trigger, ctx)

# ---------------- triggers ----------------
def check_time(n):
    for r in rules():
        t = r["trigger"]
        if t["type"] != "time" or not r.get("enabled") or t["at"] != hm(n): continue
        if t["days"] and DAYS[n.weekday()] not in t["days"]: continue
        key = f"time_fired:{r['id']}"
        stamp = n.strftime("%Y-%m-%d ") + t["at"]
        if sget(key) == stamp: continue          # already handled this minute (also across restarts)
        sset(key, stamp)
        fire(r, f"time {t['at']}")

def check_ha(states):
    """Presence and near_home from one /api/states snapshot. Previous states are persisted, so restarts don't re-fire."""
    _states.update(t=time.time(), list=states)
    ps, home = persons(states), home_coords(states)
    prev = sget("ha_person_states", None)
    cur = {p["entity"]: p["state"] for p in ps}
    rs = [r for r in rules() if r.get("enabled")]
    if prev is not None:
        for p in ps:
            was, is_ = prev.get(p["entity"]), p["state"]
            if was is None or was == is_: continue
            ev = "arrive" if is_ == "home" else "leave" if was == "home" else None
            if not ev: continue
            for r in rs:
                t = r["trigger"]
                if t["type"] == "presence" and t["event"] == ev and p in find_people(t["who"], ps):
                    fire(r, f"presence: {p['name']} {'arrived' if ev == 'arrive' else 'left'}", {"name": p["name"].split()[0]})
    sset("ha_person_states", cur)
    sset("ha_people", ps)
    if home: sset("ha_home", list(home))
    if home:
        for r in rs:
            t = r["trigger"]
            if t["type"] != "near_home": continue
            for p in find_people(t["who"], ps):
                if p["lat"] is None or p["lon"] is None: continue
                d = km((p["lat"], p["lon"]), home); key = f"near_armed:{r['id']}:{p['entity']}"
                armed = sget(key)
                if armed is None: sset(key, d > t["radius_km"]); continue      # first sight: arm only if outside
                if armed and d <= t["radius_km"] and p["state"] != "home":
                    sset(key, False)
                    fire(r, f"near_home: {p['name']} {d:.1f} km away", {"name": p["name"].split()[0]})
                elif not armed and d > t["radius_km"] * 1.2:                   # re-arm after leaving (with a margin)
                    sset(key, True)

def motion_event():
    """The dashboard's camera woke it: first_motion rules fire once per day inside their window."""
    n = now()
    for r in rules():
        t = r["trigger"]
        if t["type"] != "first_motion" or not r.get("enabled") or not between(hm(n), t["after"], t["before"]): continue
        key = f"motion_fired:{r['id']}"
        if sget(key) == n.date().isoformat(): continue
        sset(key, n.date().isoformat())
        fire(r, f"first motion at {hm(n)}")

_last_ha = {"t": 0.0, "err": None, "ok_t": 0.0}
def tick():
    """One engine step: time triggers every call, Home Assistant every HA_POLL_S seconds."""
    n = now()
    check_time(n)
    if time.time() - _last_ha["t"] >= HA_POLL_S:
        _last_ha["t"] = time.time()
        try:
            check_ha(ha_states()); _last_ha["err"] = None; _last_ha["ok_t"] = time.time()
        except Exception as e:
            _last_ha["err"] = str(e)[:120]

_thread = {"t": None}
def start():
    if _thread["t"]: return
    def loop():
        while True:
            try: tick()
            except Exception: pass
            time.sleep(5)
    _thread["t"] = threading.Thread(target=loop, name="automations", daemon=True); _thread["t"].start()

# ---------------- API (token auth via api.py) ----------------
def _public(r):
    last = sget(f"last_run:{r['id']}")
    return {**r, "last_run": dt.datetime.fromtimestamp(last["ts"], TZ).isoformat() if last else None, "next_run": next_run(r)}

@router.get("/automations")
def list_automations():
    return {"timezone": config.TZ_NAME, "now": now().isoformat(), "paused": sget("paused", False),
            "quiet_hours": sget("quiet_hours", list(QUIET)), "home_assistant_error": _last_ha["err"],
            "people": [p["name"] for p in persons()], "rules": [_public(r) for r in rules()]}

@router.post("/automations")
def create_automation(body: dict):
    try: rule = validate({**body, "id": None})
    except Invalid as e: raise HTTPException(400, str(e))
    rule["id"] = secrets.token_hex(4)
    save_rule(rule, new=True)
    return _public(rule)

@router.patch("/automations/{rid}")
def update_automation(rid: str, body: dict):
    old = get_rule(rid)
    if not old: raise HTTPException(404)
    try: rule = validate({**old, **body, "id": rid})
    except Invalid as e: raise HTTPException(400, str(e))
    save_rule(rule)
    return _public(rule)

@router.delete("/automations/{rid}")
def delete_automation(rid: str):
    c = db(); n = c.execute("delete from rules where id=?", (rid,)).rowcount; c.commit()
    if not n: raise HTTPException(404)
    return {"ok": True}

@router.post("/automations/{rid}/test")
def test_automation(rid: str):
    r = get_rule(rid)
    if not r: raise HTTPException(404)
    return run(r, "test (run now)", test=True)

@router.post("/automations/pause")
def pause_all(body: dict):
    sset("paused", bool(body.get("paused"))); return {"paused": sget("paused", False)}

@router.get("/automations/log")
def automation_log(limit: int = 50):
    rows = db().execute("select * from log order by id desc limit ?", (max(1, min(limit, 500)),)).fetchall()
    return [{"time": dt.datetime.fromtimestamp(r["ts"], TZ).isoformat(timespec="seconds"), "rule": r["rule_name"], "rule_id": r["rule_id"],
             "trigger": r["trigger"], "actions": json.loads(r["actions"]), "ok": bool(r["ok"]), "error": r["error"], "ms": r["ms"],
             "test": bool(r["test"])} for r in rows]

# ---------------- live status ----------------
DAYNAMES = {"mon": "Mon", "tue": "Tue", "wed": "Wed", "thu": "Thu", "fri": "Fri", "sat": "Sat", "sun": "Sun"}
def _days_text(days):
    if not days or len(days) == 7: return "Every day"
    if days == DAYS[:5]: return "Weekdays"
    if days == DAYS[5:]: return "Weekends"
    return ", ".join(DAYNAMES[d] for d in days)

def trigger_summary(t):
    if t["type"] == "time": return f"{_days_text(t['days'])} at {t['at']}"
    if t["type"] == "presence": return f"When {t['who']} {'arrives home' if t['event'] == 'arrive' else 'leaves home'}"
    if t["type"] == "near_home": return f"When {t['who']} is within {t['radius_km']:g} km of home"
    return f"First motion on the dashboard between {t['after']} and {t['before']}"

def _fmt_local(d):
    n = now()
    if d.date() == n.date(): return f"today at {d:%H:%M}"
    if d.date() == (n + dt.timedelta(days=1)).date(): return f"tomorrow at {d:%H:%M}"
    return f"{d:%a %d %b} at {d:%H:%M}"

def _waiting(r, ps, home):
    """The 'waiting for' sentence, built by code from the trigger and what we know right now."""
    t = r["trigger"]; n = now()
    if t["type"] == "time":
        nr = next_run(r); return f"{_days_text(t['days'])} at {t['at']}" + (f" (next: {_fmt_local(dt.datetime.fromisoformat(nr))})" if nr else "")
    if t["type"] == "first_motion":
        done = sget(f"motion_fired:{r['id']}") == n.date().isoformat()
        if done: return f"Already ran today; next window tomorrow from {t['after']}"
        if between(hm(n), t["after"], t["before"]): return f"Waiting for the first motion before {t['before']}"
        return f"Waiting for the first motion between {t['after']} and {t['before']}"
    hit = find_people(t["who"], ps)
    if not hit: return f"Waiting for {t['who']} (not found in Home Assistant)"
    who = " or ".join(p["name"] for p in hit) if len(hit) <= 2 else "someone"
    if t["type"] == "presence":
        at_home = [p for p in hit if p["state"] == "home"]
        if t["event"] == "arrive":
            return f"Waiting for {who} to arrive home" if len(at_home) < len(hit) else f"{who} is home; waiting for them to leave and come back"
        return f"Waiting for {who} to leave home" if at_home else f"{who} is out; waiting for them to come home and leave again"
    p = hit[0]; dist = km((p["lat"], p["lon"]), home) if home and p.get("lat") is not None else None
    armed = sget(f"near_armed:{r['id']}:{p['entity']}")
    far = f" (now {dist:.1f} km away)" if dist is not None else ""
    if armed is False: return f"{p['name']} is within {t['radius_km']:g} km; re-arms after leaving the area{far}"
    return f"Waiting for {p['name']} to come within {t['radius_km']:g} km of home{far}"

def _last_run(rid):
    row = db().execute("select * from log where rule_id=? order by id desc limit 1", (rid,)).fetchone()
    if not row: return None
    acts = json.loads(row["actions"])
    msg = row["error"] or ("; ".join(a["result"] for a in acts)[:140] if acts else "")
    return {"time": dt.datetime.fromtimestamp(row["ts"], TZ).isoformat(timespec="seconds"), "ok": bool(row["ok"]), "message": msg, "manual": bool(row["test"])}

SPEAKS = {"say", "say_weather"}
def status():
    n = now(); paused_all = bool(sget("paused", False))
    day0 = n.replace(hour=0, minute=0, second=0, microsecond=0).timestamp()
    ps = persons(); home = home_coords() or sget("ha_home")
    ha_ok = _last_ha["err"] is None and time.time() - _last_ha.get("ok_t", 0) < 90
    connected = dashboard_connected()
    with L: running = {k: dict(v) for k, v in RUNNING.items()}; starts = list(STARTS)
    out = []
    for r in rules():
        last = _last_run(r["id"]); lr = sget(f"last_run:{r['id']}")
        cd = 0
        if lr and r.get("cooldown_minutes"): cd = max(0, int(lr["ts"] + r["cooldown_minutes"] * 60 - time.time()))
        today_done = bool(lr and r.get("once_per_day") and lr["date"] == n.date().isoformat())
        if r["id"] in running: st = "running"
        elif not r.get("enabled"): st = "disabled"
        elif paused_all: st = "paused"
        elif last and not last["ok"]: st = "error"
        elif cd or today_done: st = "waiting_cooldown"
        else: st = "armed"
        nr = next_run(r)
        if not nr and r["trigger"]["type"] == "first_motion" and r.get("enabled"):
            t = r["trigger"]; hh, mm = map(int, t["after"].split(":"))
            d = n.replace(hour=hh, minute=mm, second=0, microsecond=0)
            if d <= n: d += dt.timedelta(days=1)
            nr = d.isoformat()
        warn = []
        if any(a["type"] in SPEAKS | {"wake_dashboard"} for a in r["actions"]) and not connected: warn.append("dashboard not connected")
        if r["trigger"]["type"] in ("presence", "near_home") and not ha_ok: warn.append("Home Assistant unreachable")
        out.append({"id": r["id"], "name": r["name"], "enabled": r.get("enabled", True), "state": st,
                    "trigger": trigger_summary(r["trigger"]), "waiting_for": _waiting(r, ps, home),
                    "next_run": nr, "next_run_local": _fmt_local(dt.datetime.fromisoformat(nr)) if nr else None,
                    "countdown_s": max(0, int(dt.datetime.fromisoformat(nr).timestamp() - n.timestamp())) if nr else None,
                    "last_run": last, "runs_today": db().execute("select count(*) from log where rule_id=? and ts>=?", (r["id"], day0)).fetchone()[0],
                    "cooldown_remaining": cd if cd else (int((n.replace(hour=0, minute=0, second=0) + dt.timedelta(days=1)).timestamp() - n.timestamp()) if today_done else 0),
                    "speaks": any(a["type"] in SPEAKS for a in r["actions"]), "running": running.get(r["id"]), "warnings": warn})
    q = sget("quiet_hours", list(QUIET))
    errs = db().execute("select count(*) from log where ok=0 and ts>?", (time.time() - 86400,)).fetchone()[0]
    g_warn = []
    if not connected and any(x["speaks"] and x["enabled"] for x in out): g_warn.append("dashboard not connected: spoken actions can't be delivered")
    if not ha_ok and any(r["trigger"]["type"] in ("presence", "near_home") for r in rules()): g_warn.append("Home Assistant unreachable: presence rules can't fire")
    return {"now": n.isoformat(timespec="seconds"), "timezone": config.TZ_NAME, "paused_all": paused_all,
            "quiet_hours": {"from": q[0], "to": q[1], "active": in_quiet(n)}, "dashboard_connected": connected, "home_assistant_ok": ha_ok,
            "people_home_now": [p["name"] for p in ps if p["state"] == "home"],
            "runs_this_hour": db().execute("select count(*) from log where test=0 and ts>? and coalesce(error,'') not like 'skipped: more than%'", (time.time() - 3600,)).fetchone()[0],
            "runs_limit": MAX_RUNS_PER_HOUR, "errors_24h": errs, "warnings": g_warn, "starts": starts, "rules": out}

def summary_sentence():
    """'What automations are running?' -- answered by code from the status."""
    s = status(); rs = s["rules"]
    if not rs: return "You have no automations yet."
    active = [r for r in rs if r["state"] in ("armed", "running", "waiting_cooldown", "error")]
    parts = [f"{len(active)} automation{'s are' if len(active) != 1 else ' is'} active" + (" but everything is paused" if s["paused_all"] else "")]
    off = len(rs) - len(active)
    if off: parts.append(f"{off} {'is' if off == 1 else 'are'} paused or off")
    run = [r["name"] for r in rs if r["state"] == "running"]
    if run: parts.append("running now: " + ", ".join(run))
    nxt = sorted([r for r in active if r["next_run"]], key=lambda r: r["next_run"])
    if nxt: parts.append(f"next is {nxt[0]['name']}, {nxt[0]['next_run_local']}")
    err = [r["name"] for r in rs if r["state"] == "error"]
    if err: parts.append("last run failed: " + ", ".join(err))
    return ". ".join(p[0].upper() + p[1:] for p in parts) + "."

@router.get("/automations/status")
def automation_status():
    return status()

@router.post("/automations/pause-all")
def pause_everything():
    sset("paused", True); return {"paused_all": True}

@router.post("/automations/resume-all")
def resume_everything():
    sset("paused", False); return {"paused_all": False}

def _set_enabled(rid, on):
    r = get_rule(rid)
    if not r: raise HTTPException(404)
    r["enabled"] = on; save_rule(r); return _public(r)

@router.post("/automations/{rid}/pause")
def pause_rule(rid: str): return _set_enabled(rid, False)

@router.post("/automations/{rid}/resume")
def resume_rule(rid: str): return _set_enabled(rid, True)

@router.post("/automations/{rid}/run-now")
def run_now(rid: str, body: dict | None = None):
    r = get_rule(rid)
    if not r: raise HTTPException(404)
    speaks = [a for a in r["actions"] if a["type"] in SPEAKS]
    if speaks and not (body or {}).get("confirm"):   # the dashboard shows an on-screen confirm first
        return {"needs_confirm": True, "message": f"{r['name']} will speak on the dashboard. Run it now?"}
    return run(r, "run now (manual)", manual=True)
