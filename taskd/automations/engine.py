"""The automations engine: a separate process (systemd unit taskd-automations) that runs automations/*.py.

    python -m automations.engine

What it does, once a second:
  - reloads automation files that changed (files starting with _ and the framework files are skipped);
    a file that fails to load shows its error in the log and the status view, and the others keep running
  - fires @on_time triggers (the home time zone; a trigger missed by less than 5 minutes, e.g. during a restart,
    still fires once; "fired today" is saved, so a restart never fires it twice)
  - reads dashboard motion from taskd-api (GET /dash/events) and fires @on_motion
  - every 15 s reads people from Home Assistant via taskd-api and fires @on_presence / @on_near_home
  - every 2 s reports its status and run log to taskd-api (POST /automations/report) and picks up
    commands from the app and dashboard (pause all, pause one, run now)
Each handler runs in its own thread with a 30 s limit; an exception only fails that one run.
Global limits: quiet hours 22:00-07:00 for say / wake / music, and 20 runs per hour (a run counts once it does something).
State (ctx.state, fired triggers, presence, pauses) and the run log are in ~/karu/data/automations_engine.sqlite3.
"""
import ast, hashlib, json, os, re, signal, sqlite3, sys, threading, time, traceback, types, itertools
import config
from collections import deque
from datetime import datetime, timedelta
from automations import FRAMEWORK, DAY_NAMES
from automations.ctx import Client, Ctx, Cancelled, TZ

FOLDER = os.path.dirname(os.path.abspath(__file__))
DB = os.environ.get("AUTOMATIONS_DB", config.data("automations_engine.sqlite3"))
QUIET = ("22:00", "07:00")
RUNS_LIMIT = 20          # runs per hour, all automations together
TIMEOUT = 30             # seconds per handler
TIME_GRACE = 300         # a time trigger still fires this many seconds late (engine restart), never twice
PEOPLE_EVERY = 15
REPORT_EVERY = 2
SCAN_EVERY = 2
MOTION_MAX_AGE = 30      # motion events older than this (e.g. while the engine was down) are ignored
DASH_CACHE = 3
RECONNECT_GAP = 60       # a dashboard event after this many silent seconds counts as a reconnect
CODE_FILES = ("__init__.py", "ctx.py", "engine.py")   # hot reload covers automation files only; these need a restart

def code_hash(folder=None):
    """Fingerprint of the engine's own code, so a running engine can tell it is out of date."""
    h = hashlib.sha256()
    for f in CODE_FILES:
        try:
            with open(os.path.join(folder or os.path.dirname(os.path.abspath(__file__)), f), "rb") as fh: h.update(f.encode() + b"\0" + fh.read())
        except OSError: h.update(f.encode() + b"\0missing")
    return h.hexdigest()[:12]
ANYONE = {"anyone", "anybody", "someone", "everyone", "any"}
DAY_FULL = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]

# ---------------- storage ----------------
class Store:
    def __init__(self, path=DB):
        self.db = sqlite3.connect(path, check_same_thread=False, isolation_level=None, timeout=10)
        self.lock = threading.RLock()
        with self.lock:
            if path != ":memory:": self.db.execute("pragma journal_mode=wal")
            self.db.execute("create table if not exists kv(scope text, key text, value text, primary key(scope, key))")
            self.db.execute("""create table if not exists log(id integer primary key autoincrement, ts real, time text, auto text, name text,
                               trigger text, ok int, error text, actions text, logs text, test int, manual int, counted int, ms int)""")
            self.db.execute("create index if not exists log_ts on log(ts)")
    def kv_get(self, scope, key, default=None):
        with self.lock: r = self.db.execute("select value from kv where scope=? and key=?", (scope, key)).fetchone()
        return json.loads(r[0]) if r else default
    def kv_set(self, scope, key, value):
        v = json.dumps(value)
        with self.lock: self.db.execute("insert or replace into kv values(?,?,?)", (scope, key, v))
    def kv_del(self, scope, key):
        with self.lock: self.db.execute("delete from kv where scope=? and key=?", (scope, key))
    def kv_all(self, scope):
        with self.lock: rows = self.db.execute("select key, value from kv where scope=?", (scope,)).fetchall()
        return {k: json.loads(v) for k, v in rows}
    def add_log(self, e):
        with self.lock:
            c = self.db.execute("insert into log(ts,time,auto,name,trigger,ok,error,actions,logs,test,manual,counted,ms) values(?,?,?,?,?,?,?,?,?,?,?,?,?)",
                                (e["ts"], e["time"], e["auto"], e["name"], e["trigger"], int(e["ok"]), e["error"], json.dumps(e["actions"]),
                                 json.dumps(e["logs"]), int(e["test"]), int(e["manual"]), int(e["counted"]), e["ms"]))
            self.db.execute("delete from log where id < ?", (c.lastrowid - 5000,))
            return c.lastrowid
    def logs(self, limit=50, auto=None):
        q, a = "select id,ts,time,auto,name,trigger,ok,error,actions,logs,test,manual,counted,ms from log", []
        if auto: q += " where auto=?"; a.append(auto)
        with self.lock: rows = self.db.execute(q + " order by id desc limit ?", (*a, int(limit))).fetchall()
        return [{"id": r[0], "ts": r[1], "time": r[2], "auto": r[3], "rule": r[4], "trigger": r[5], "ok": bool(r[6]), "error": r[7],
                 "actions": json.loads(r[8]), "logs": json.loads(r[9]), "test": bool(r[10]), "manual": bool(r[11]), "counted": bool(r[12]), "ms": r[13]}
                for r in rows]
    def count(self, since_ts, auto=None, counted=None, ok=None):
        q, a = "select count(*) from log where ts >= ?", [since_ts]
        if auto: q += " and auto=?"; a.append(auto)
        if counted is not None: q += " and counted=?"; a.append(int(counted))
        if ok is not None: q += " and ok=?"; a.append(int(ok))
        with self.lock: return self.db.execute(q, a).fetchone()[0]

# ---------------- loading automation files ----------------
class Automation:
    def __init__(self, path):
        self.path, self.stem = path, os.path.splitext(os.path.basename(path))[0]
        self.id, self.name, self.enabled, self.description = self.stem, self.stem.replace("_", " ").capitalize(), True, ""
        self.handlers, self.error, self.speaks, self.mtime = [], None, False, 0.0
    @property
    def file(self): return os.path.basename(self.path)
    def handler_for_demand(self):
        return next((h for h in self.handlers if h[1]["type"] == "demand"), self.handlers[0] if self.handlers else None)

def _where(e, path):
    """The line in the automation file where an exception happened (or None)."""
    for fr in reversed(traceback.extract_tb(e.__traceback__)):
        if os.path.abspath(fr.filename) == os.path.abspath(path): return fr.lineno
    return None

# A guard against accidents, not a sandbox: automation files only reach the outside world through ctx.
ALLOWED_IMPORTS = {"automations", "datetime", "time", "random", "math", "re", "json", "zoneinfo"}
BANNED_CALLS = {"open", "eval", "exec", "compile", "__import__", "globals", "locals", "vars", "getattr", "setattr", "delattr", "input", "breakpoint"}
def safety_problem(tree):
    """-> a readable reason the file is refused, or None."""
    for n in ast.walk(tree):
        if isinstance(n, ast.Import):
            for a in n.names:
                if a.name.split(".")[0] not in ALLOWED_IMPORTS: return f"line {n.lineno}: import {a.name} is not allowed (allowed: {', '.join(sorted(ALLOWED_IMPORTS))})"
        elif isinstance(n, ast.ImportFrom):
            if n.level or (n.module or "").split(".")[0] not in ALLOWED_IMPORTS:
                return f"line {n.lineno}: from {'.' * n.level}{n.module or ''} import ... is not allowed (allowed: {', '.join(sorted(ALLOWED_IMPORTS))})"
            if (n.module or "").split(".")[0] == "automations" and n.module != "automations":
                return f"line {n.lineno}: import only from automations itself (from automations import on_time, ...)"
        elif isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id in BANNED_CALLS:
            return f"line {n.lineno}: {n.func.id}() is not allowed in an automation"
        elif isinstance(n, ast.Attribute) and n.attr.startswith("_"):
            return f"line {n.lineno}: .{n.attr} is internal; use only the public ctx functions"
        elif isinstance(n, ast.Name) and n.id.startswith("__") and n.id not in ("__name__",):
            return f"line {n.lineno}: {n.id} is not allowed in an automation"
    return None

def load_file(path):
    """Read one automation file. Never raises: problems end up in .error."""
    a = Automation(path)
    try:
        a.mtime = os.stat(path).st_mtime
        with open(path, encoding="utf-8") as f: src = f.read()
    except OSError as e:
        a.error = f"can't read the file: {e}"; return a
    a.speaks = bool(re.search(r"\bctx\.say\(|\.music\.play\(", src))
    mod = types.ModuleType(f"automations.user_{a.stem}"); mod.__file__ = path
    try:
        tree = ast.parse(src, path)
        bad = safety_problem(tree)
        if bad: a.error = "Not allowed, " + bad; return a
        exec(compile(tree, path, "exec"), mod.__dict__)
    except SyntaxError as e:
        a.error = f"Syntax error on line {e.lineno}: {e.msg}"; return a
    except Exception as e:
        ln = _where(e, path)
        a.error = f"{type(e).__name__}" + (f" on line {ln}" if ln else "") + f": {e}"; return a
    meta = mod.__dict__.get("META")
    if not isinstance(meta, dict): a.error = "META is missing: add META = {\"id\": ..., \"name\": ..., \"enabled\": True, \"description\": ...}"; return a
    aid = meta.get("id", a.stem)
    if not isinstance(aid, str) or not re.fullmatch(r"[a-z0-9_]{1,40}", aid): a.error = "META id must be lowercase letters, digits and _"; return a
    a.id = aid
    if isinstance(meta.get("name"), str) and meta["name"].strip(): a.name = meta["name"].strip()[:60]
    if "enabled" in meta:
        if not isinstance(meta["enabled"], bool): a.error = "META enabled must be True or False"; return a
        a.enabled = meta["enabled"]
    a.description = str(meta.get("description") or "")[:300]
    for v in mod.__dict__.values():
        if callable(v) and getattr(v, "_triggers", None) and getattr(getattr(v, "__code__", None), "co_filename", None) == path:
            for t in v._triggers: a.handlers.append((v, t))
    if not a.handlers: a.error = "no handlers: put @on_time, @on_motion, @on_presence, @on_near_home, @on_zone, @on_face, @every or @on_demand above a function"
    return a

def automation_files(folder):
    out = []
    for f in sorted(os.listdir(folder)):
        stem, ext = os.path.splitext(f)
        if ext == ".py" and not stem.startswith("_") and stem not in FRAMEWORK: out.append(os.path.join(folder, f))
    return out

# ---------------- describing triggers ----------------
def days_text(days):
    if days == list(range(7)): return "every day"
    if days == [0, 1, 2, 3, 4]: return "on weekdays"
    if days == [5, 6]: return "at weekends"
    return "on " + ", ".join(DAY_FULL[d][:3] for d in days)

def trigger_text(t):
    ty = t["type"]
    if ty == "time": return f"{days_text(t['days']).capitalize()} at {t['at']}"
    if ty == "motion": return "When the dashboard sees motion"
    if ty == "face": return f"When {'anyone' if t['who'].lower() in ANYONE else t['who']} is recognized by the camera"
    if ty == "presence": return f"When {'anyone' if t['who'].lower() in ANYONE else t['who']} {'arrives home' if t['change'] == 'arrive' else 'leaves home'}"
    if ty == "near_home": return f"When {'anyone' if t['who'].lower() in ANYONE else t['who']} comes within {t['km']:g} km of home"
    if ty == "zone":
        zt = "any zone" if t["zone"].lower() == "any" else f"“{t['zone']}”"
        return f"When {'anyone' if t['who'].lower() in ANYONE else t['who']} {'enters' if t['change'] == 'enter' else 'leaves'} {zt}"
    if ty == "every": return f"Every {t['seconds']:g} s"
    if ty == "dashboard": return "When the dashboard reconnects or its camera changes"
    return "On Run now"

def matches(who, name):
    w = (who or "").strip().lower()
    return w in ANYONE or name.lower() == w or name.lower().split()[0] == w

def zone_matches(pattern, zone):
    p = (pattern or "").strip().lower()
    return p in ("any", "") or p == (zone or "").strip().lower()

def hm(d): return d.strftime("%H:%M")

def local_when(d, now):
    if d.date() == now.date(): return f"today at {hm(d)}"
    if d.date() == now.date() + timedelta(days=1): return f"tomorrow at {hm(d)}"
    return f"{DAY_FULL[d.weekday()]} at {hm(d)}"

# ---------------- the engine ----------------
class Engine:
    def __init__(self, folder=FOLDER, store=None, client=None, clock=None, wall=time.time, threaded=True, timeout=TIMEOUT, out=print):
        self.folder, self.store = folder, store or Store()
        self.client = client if client is not None else Client()
        self.clock, self.wall, self.threaded, self.timeout, self.out = clock, wall, threaded, timeout, out
        self.runs_limit = RUNS_LIMIT
        self.autos = {}                      # path -> Automation
        self.running = {}                    # automation id -> run dict
        self.lock = threading.RLock()
        self.seq = itertools.count(self.store.kv_get("_engine", "seq", 0) + 1)
        self.starts = deque(maxlen=20)       # recent runs that did something (the dashboard toasts them)
        self.inflight = set()                # runs counted against the hourly limit but not logged yet
        self._people = {"t": None, "list": [], "ok": None, "error": None}
        self._dash = {"t": None, "connected": False}
        self._every = {}
        self._due = {"scan": 0.0, "people": 0.0, "report": 0.0}
        self._dash_seen, self._cam_seen = None, None   # last dashboard event time; last camera (on, reason)
        self.started = self.now().isoformat(timespec="seconds")
        self.code_hash, self.code_now = code_hash(), None
        self.self_restart = False            # main() turns this on: exit on new engine code so systemd starts the new one
        self.exit_requested, self._code_checked = False, None

    # --- time
    def now(self): return (self.clock() if self.clock else datetime.now(TZ)).astimezone(TZ)
    def in_quiet_hours(self, n=None):
        t = hm(n or self.now()); a, b = QUIET
        return a <= t or t < b if a > b else a <= t < b

    # --- files
    def scan(self):
        files = automation_files(self.folder)
        with self.lock:
            gone = [p for p in self.autos if p not in files]
            for p in gone: self.out(f"removed {os.path.basename(p)}"); self.autos.pop(p)
            if gone:   # a removed file may free an id another file was refused for
                for a in self.autos.values():
                    if a.error and "is already used by" in a.error: a.mtime = 0.0
            for p in files:
                try: m = os.stat(p).st_mtime
                except OSError: continue
                old = self.autos.get(p)
                if old and old.mtime == m: continue
                a = load_file(p)
                clash = next((o for q, o in self.autos.items() if q != p and o.id == a.id and not o.error), None)
                if clash and not a.error:   # the file named after the id keeps it; otherwise the first one loaded
                    if a.stem == a.id and clash.stem != clash.id: clash.error = f"id {a.id!r} is already used by {a.file}"
                    else: a.error = f"id {a.id!r} is already used by {clash.file}"
                self.autos[p] = a
                self._every = {k: v for k, v in self._every.items() if k[0] != a.id}
                verb = "reloaded" if old else "loaded"
                self.out(f"{verb} {a.file}: " + (f"ERROR {a.error}" if a.error else f"{a.name} ({len(a.handlers)} handler{'s' * (len(a.handlers) != 1)})"))
    def get(self, aid):
        same = [a for a in self.autos.values() if a.id == aid]
        return next((a for a in same if not a.error), same[0] if same else None)

    # --- shared reads
    def dashboard_connected(self):
        t = self.wall()
        if self._dash["t"] is None or t - self._dash["t"] > DASH_CACHE:
            try: c = bool(self.client.dash_state().get("connected"))
            except Exception: c = False
            self._dash = {"t": t, "connected": c}
        return self._dash["connected"]
    def people_now(self):
        if self._people["t"] is None: self.poll_people(fire=False)
        return self._people["list"]

    # --- pauses
    def paused_all(self): return bool(self.store.kv_get("_engine", "paused_all", False))
    def paused(self, aid): return bool(self.store.kv_get("_engine", "paused:" + aid, False))

    # --- hourly limit
    def runs_this_hour(self):
        return self.store.count(self.now().timestamp() - 3600, counted=True) + len(self.inflight)
    def count_run(self, run):
        """Called before a run's first outward action. False = over the hourly limit."""
        with self.lock:
            if run["counted"]: return True
            if self.runs_this_hour() >= self.runs_limit: return False
            run["counted"] = True; self.inflight.add(run["seq"])
            self.starts.append({"seq": run["seq"], "id": run["auto"], "name": run["name"], "ts": round(self.wall(), 3)})
            return True

    # --- running a handler
    def fire(self, a, fn, trig, event, why, manual=False):
        with self.lock:
            if a.error: return None
            if not manual and (not a.enabled or self.paused_all() or self.paused(a.id)): return None
            if a.id in self.running:
                self.out(f"{a.id}: still running, skipped {why}"); return None
            seq = next(self.seq); self.store.kv_set("_engine", "seq", seq)
            run = {"seq": seq, "auto": a.id, "name": a.name, "trigger": why, "handler": fn.__name__, "manual": manual,
                   "test": bool(getattr(self.client, "test", False)), "actions": [], "logs": [], "ok": True, "error": None,
                   "step": "Starting", "started": self.now(), "t0": time.monotonic(), "counted": False, "done": False}
            self.running[a.id] = run
        ctx = Ctx(self, a, run, event)
        run["ctx"] = ctx
        if self.threaded:
            th = threading.Thread(target=self._exec, args=(a, fn, ctx, run), daemon=True, name=f"auto-{a.id}")
            run["thread"] = th; th.start()
        else:
            self._exec(a, fn, ctx, run)
        return run
    def _exec(self, a, fn, ctx, run):
        try:
            fn(ctx)
        except Cancelled:
            pass
        except Exception as e:
            ln = _where(e, a.path)
            run["ok"] = False; run["error"] = f"{type(e).__name__}" + (f" on line {ln}" if ln else "") + f": {e}"[:300]
        finally:
            with self.lock:
                if not run["done"]: self._finish(run)
    def _finish(self, run):
        run["done"] = True
        run["ms"] = int((time.monotonic() - run["t0"]) * 1000)
        self.running.pop(run["auto"], None)
        if not run["ok"] and not run["error"]:
            run["error"] = next((x["result"] for x in run["actions"] if x["result"].startswith("error")), "failed")
        a = self.get(run["auto"])
        if a is not None and not run["test"]:
            self.store.kv_set("_engine", "run_error:" + a.id, None if run["ok"] else run["error"])
        if run["counted"] or not run["ok"] or run["logs"] or run["manual"] or run["test"]:
            n = run["started"]
            self.store.add_log({"ts": n.timestamp(), "time": n.isoformat(timespec="seconds"), "auto": run["auto"], "name": run["name"],
                                "trigger": run["trigger"], "ok": run["ok"], "error": run["error"], "actions": run["actions"], "logs": run["logs"],
                                "test": run["test"], "manual": run["manual"], "counted": run["counted"], "ms": run["ms"]})
            res = "; ".join(x["result"] for x in run["actions"]) or "; ".join(run["logs"]) or ""
            self.out(f"{'ok ' if run['ok'] else 'ERR'} {run['auto']} [{run['trigger']}] {res}" + (f" -- {run['error']}" if run["error"] else ""))
        self.inflight.discard(run["seq"])
    def check_timeouts(self):
        with self.lock:
            for run in list(self.running.values()):
                if self.threaded and time.monotonic() - run["t0"] > self.timeout:
                    run["ctx"].cancelled = True
                    run["ok"] = False; run["error"] = f"timed out after {self.timeout:g} s (stopped)"
                    self._finish(run)

    # --- triggers
    def _active(self):
        return [a for a in self.autos.values() if a.handlers and not a.error]
    def tick_time(self, n=None):
        n = n or self.now(); today = n.date().isoformat()
        for a in self._active():
            for fn, t in a.handlers:
                if t["type"] == "time":
                    if n.weekday() not in t["days"]: continue
                    hh, mm = map(int, t["at"].split(":"))
                    sched = n.replace(hour=hh, minute=mm, second=0, microsecond=0)
                    if not (sched <= n < sched + timedelta(seconds=TIME_GRACE)): continue
                    key = f"fired:{a.id}:{fn.__name__}:{t['at']}"
                    if self.store.kv_get("_engine", key) == today: continue
                    self.store.kv_set("_engine", key, today)   # saved before running: a restart never fires it twice
                    late = (n - sched).total_seconds()
                    self.fire(a, fn, t, {"type": "time", "at": t["at"]}, f"time {t['at']}" + (f" (late by {late:.0f} s)" if late >= 60 else ""))
                elif t["type"] == "every":
                    k = (a.id, fn.__name__); last = self._every.get(k)
                    if last is None: self._every[k] = n; continue
                    if (n - last).total_seconds() >= t["seconds"]:
                        self._every[k] = n; self.fire(a, fn, t, {"type": "every"}, f"every {t['seconds']:g} s")
    def fire_motion(self, level=None, seconds=None):
        for a in self._active():
            for fn, t in a.handlers:
                if t["type"] == "motion":
                    self.fire(a, fn, t, {"type": "motion", "level": level, "seconds": seconds},
                              "motion" + (f" (level {level:g}" + (f", {seconds:g} s" if seconds is not None else "") + ")" if level is not None else ""))
    def fire_face(self, who, score=None):
        key = (who or "").strip().lower().split()[0] if who else ""
        if key: self.store.kv_set("_engine", "face_seen:" + key, self.wall())
        matched = [(a, fn, t) for a in self._active() for fn, t in a.handlers if t["type"] == "face" and matches(t["who"], who)]
        if matched:
            detail = ", ".join(f"{a.id}({'enabled' if a.enabled and not self.paused_all() and not self.paused(a.id) else 'disabled/paused: will be skipped'})" for a, _, _ in matched)
        else:
            detail = "none loaded with a matching @on_face(who=...) -- check it's enabled and the who= filter"
        self.out(f"face: engine received who={who!r} score={score} -> {len(matched)} handler(s): {detail}")
        for a, fn, t in matched:
            self.fire(a, fn, t, {"type": "face", "who": who, "score": score},
                      f"face: {who}" + (f" ({score:.2f})" if isinstance(score, (int, float)) else ""))
    def face_seen_within(self, name, minutes):
        """Has this person (first or full name) been recognized by the camera in the last `minutes`?"""
        key = (name or "").strip().lower().split()[0] if name else ""
        if not key: return False
        t = self.store.kv_get("_engine", "face_seen:" + key)
        return bool(t) and self.wall() - t <= minutes * 60
    def fire_zone(self, who, zone, change):
        for a in self._active():
            for fn, t in a.handlers:
                if t["type"] == "zone" and t["change"] == change and matches(t["who"], who) and zone_matches(t["zone"], zone):
                    self.fire(a, fn, t, {"type": "zone", "who": who, "zone": zone, "change": change},
                              f"zone: {who} {'entered' if change == 'enter' else 'left'} {zone}")
    def fire_dashboard(self, change, camera=None):
        for a in self._active():
            for fn, t in a.handlers:
                if t["type"] == "dashboard":
                    self.fire(a, fn, t, {"type": "dashboard", "change": change, "camera": dict(camera or {})},
                              "dashboard " + ("reconnected" if change == "connect" else f"camera {'on' if (camera or {}).get('on') else 'off'}" + (f" ({camera.get('reason')})" if (camera or {}).get("reason") else "")))
    def _dash_event(self, e):
        fresh = self.wall() - e.get("ts", 0) <= MOTION_MAX_AGE
        gap = self._dash_seen is None or e.get("ts", 0) - self._dash_seen > RECONNECT_GAP
        self._dash_seen = max(self._dash_seen or 0, e.get("ts", 0))
        if not fresh: return
        if e.get("type") == "motion": self.fire_motion(e.get("level"), e.get("seconds"))
        elif e.get("type") == "face": self.fire_face(e.get("who"), e.get("score"))
        elif e.get("type") == "camera_state":
            cam = (e.get("on"), e.get("reason"))
            if cam != self._cam_seen or e.get("reason") == "reload":
                self._cam_seen = cam
                self.fire_dashboard("camera", {k: e.get(k) for k in ("on", "reason", "mode", "source")})
                return
        if gap and self._started_stream: self.fire_dashboard("connect")
    _started_stream = False
    def poll_motion(self):
        cur = self.store.kv_get("_engine", "dash_since", {"boot": None, "last": 0})
        r = self.client.dash_events(cur["last"])
        if r.get("boot") != cur["boot"]:
            if cur["boot"] is None:   # very first start: don't replay history
                self.store.kv_set("_engine", "dash_since", {"boot": r.get("boot"), "last": r.get("last", 0)})
                self._started_stream = True; return
            r = self.client.dash_events(0); last = 0   # taskd-api restarted: its ids start again
        else:
            last = cur["last"]
        for e in r.get("events", []):
            if e["id"] <= last: continue
            last = e["id"]
            self._dash_event(e)
        self._started_stream = True
        self.store.kv_set("_engine", "dash_since", {"boot": r.get("boot"), "last": last})
    def poll_people(self, fire=True):
        try:
            r = self.client.people()
            ok, ppl, err = bool(r.get("ok")), r.get("people") or [], r.get("error")
        except Exception as e:
            ok, ppl, err = False, [], f"taskd-api: {e}"[:200]
        if not ok:
            self._people.update(t=self.wall(), ok=False, error=err or "Home Assistant unreachable")
            if self._people["list"] is None: self._people["list"] = []
            return
        self._people = {"t": self.wall(), "list": ppl, "ok": True, "error": None}
        cur = {p["name"]: bool(p.get("home")) for p in ppl}
        prev = self.store.kv_get("_engine", "presence")
        self.store.kv_set("_engine", "presence", cur)
        # The person's raw Home Assistant zone state (e.g. "home", "not_home", or a custom zone's friendly name
        # like "Robin's work") -- @on_presence/@on_near_home above only ever look at the home/not-home boolean,
        # so this is tracked separately and only drives @on_zone.
        cur_zone = {p["name"]: (p.get("state") or "unknown") for p in ppl}
        prev_zone = self.store.kv_get("_engine", "zone_state")
        self.store.kv_set("_engine", "zone_state", cur_zone)
        if not fire: return
        if prev is not None:
            for name, home in cur.items():
                if name in prev and prev[name] != home:
                    change = "arrive" if home else "leave"
                    for a in self._active():
                        for fn, t in a.handlers:
                            if t["type"] == "presence" and t["change"] == change and matches(t["who"], name):
                                self.fire(a, fn, t, {"type": "presence", "who": name, "change": change}, f"presence: {name} {'arrived' if home else 'left'}")
        if prev_zone is not None:
            for name, zone in cur_zone.items():
                old = prev_zone.get(name)
                if old is not None and old != zone:
                    self.fire_zone(name, old, "leave")
                    self.fire_zone(name, zone, "enter")
        for a in self._active():
            for fn, t in a.handlers:
                if t["type"] != "near_home": continue
                for p in ppl:
                    if p.get("km") is None or not matches(t["who"], p["name"]): continue
                    key = f"near:{a.id}:{fn.__name__}:{p['name']}"
                    armed = self.store.kv_get("_engine", key)
                    if armed is None: self.store.kv_set("_engine", key, p["km"] > t["km"]); continue   # first sight: armed only if outside
                    if armed and p["km"] <= t["km"] and not p.get("home"):
                        self.store.kv_set("_engine", key, False)
                        self.fire(a, fn, t, {"type": "near_home", "who": p["name"], "km": p["km"]}, f"near home: {p['name']} {p['km']:.1f} km away")
                    elif not armed and p["km"] > t["km"] * 1.2:                                            # re-arm after leaving, with a margin
                        self.store.kv_set("_engine", key, True)

    # --- commands from the app / dashboard (via taskd-api)
    def command(self, c):
        k, aid = c.get("cmd"), c.get("id")
        if k == "pause_all": self.store.kv_set("_engine", "paused_all", True); self.out("paused all")
        elif k == "resume_all": self.store.kv_set("_engine", "paused_all", False); self.out("resumed all")
        elif k in ("pause", "resume", "run_now"):
            a = self.get(aid)
            if not a: self.out(f"command {k}: no automation {aid!r}"); return None
            if k == "pause": self.store.kv_set("_engine", "paused:" + a.id, True)
            elif k == "resume": self.store.kv_set("_engine", "paused:" + a.id, False)
            else:
                h = a.handler_for_demand()
                if h: return self.fire(a, h[0], h[1], {"type": "manual"}, "run now (manual)", manual=True)

    # --- status for GET /automations/status
    def next_run(self, a, n):
        best = None
        for fn, t in a.handlers:
            if t["type"] != "time": continue
            hh, mm = map(int, t["at"].split(":"))
            for i in range(8):
                d = (n + timedelta(days=i)).replace(hour=hh, minute=mm, second=0, microsecond=0)
                if d.weekday() not in t["days"]: continue
                fired = self.store.kv_get("_engine", f"fired:{a.id}:{fn.__name__}:{t['at']}") == n.date().isoformat()
                if i == 0 and (fired or d + timedelta(seconds=TIME_GRACE) <= n): continue
                if best is None or d < best: best = d
                break
        return best
    def status(self):
        n = self.now(); day0 = n.replace(hour=0, minute=0, second=0, microsecond=0).timestamp()
        pa, rules = self.paused_all(), []
        with self.lock: autos = sorted(self.autos.values(), key=lambda a: a.name.lower())
        for a in autos:
            run = self.running.get(a.id)
            run_err = self.store.kv_get("_engine", "run_error:" + a.id)
            waiting = self.store.kv_get(a.id, "_waiting")
            if a.error: st = "error"
            elif not a.enabled: st = "disabled"
            elif pa or self.paused(a.id): st = "paused"
            elif run: st = "running"
            elif run_err: st = "error"
            elif waiting: st = "waiting"
            else: st = "armed"
            nr = self.next_run(a, n) if a.handlers and not a.error else None
            last = self.store.logs(1, a.id)
            trig = " · ".join(dict.fromkeys(trigger_text(t) for _, t in a.handlers)) or "—"
            warn = []
            if a.error: warn.append(a.error)
            elif run_err: warn.append("Last run failed: " + run_err)
            if any(t["type"] in ("presence", "near_home") for _, t in a.handlers) and self._people["ok"] is False: warn.append("Home Assistant unreachable")
            rules.append({"id": a.id, "name": a.name, "description": a.description, "file": a.file, "enabled": a.enabled and not a.error and not self.paused(a.id),
                          "paused": self.paused(a.id), "state": st, "trigger": trig,
                          "waiting_for": (("Waiting " + waiting) if waiting and not waiting.lower().startswith("waiting") else waiting) if waiting else
                                         (a.error and "Fix the file to load it") or (f"Next: {local_when(nr, n)}" if nr else trig),
                          "next_run": nr.isoformat(timespec="seconds") if nr else None, "next_run_local": local_when(nr, n) if nr else None,
                          "countdown_s": round((nr - n).total_seconds()) if nr else None,
                          "last_run": {"time": last[0]["time"], "ok": last[0]["ok"], "manual": last[0]["manual"],
                                       "message": last[0]["error"] or "; ".join(x["result"] for x in last[0]["actions"]) or "; ".join(last[0]["logs"])} if last else None,
                          "runs_today": self.store.count(day0, a.id, counted=True), "cooldown_remaining": 0, "speaks": a.speaks,
                          "running": {"label": run["step"], "step": None, "total": None, "action_label": run["step"],
                                      "since": run["started"].isoformat(timespec="seconds")} if run else None,
                          "warnings": warn, "error": a.error or run_err})
        warnings = []
        if any(r["speaks"] and r["state"] not in ("disabled", "paused") for r in rules) and not self.dashboard_connected():
            warnings.append("No dashboard is connected: spoken automations will be skipped")
        bad = [a.file for a in autos if a.error]
        if bad: warnings.append("Couldn't load: " + ", ".join(bad))
        if self.code_now and self.code_now != self.code_hash:
            warnings.append("Engine code changed since it started: restart needed (sudo systemctl restart taskd-automations)")
        return {"now": n.isoformat(timespec="seconds"), "paused_all": pa,
                "quiet_hours": {"from": QUIET[0], "to": QUIET[1], "active": self.in_quiet_hours(n)},
                "dashboard_connected": self.dashboard_connected(), "home_assistant_ok": bool(self._people["ok"]),
                "people_home_now": [p["name"] for p in self._people["list"] if p.get("home")],
                "runs_this_hour": self.runs_this_hour(), "runs_limit": self.runs_limit,
                "errors_24h": self.store.count(n.timestamp() - 86400, ok=False), "warnings": warnings,
                "starts": list(self.starts), "rules": rules,
                "engine": {"pid": os.getpid(), "started": self.started, "files": len(autos), "code_hash": self.code_hash,
                           "code_now": self.code_now or self.code_hash, "restart_needed": bool(self.code_now and self.code_now != self.code_hash)}}
    def list_automations(self):
        return [{"id": r["id"], "name": r["name"], "file": r["file"], "state": r["state"], "trigger": r["trigger"], "next_run": r["next_run"]}
                for r in self.status()["rules"]]

    # --- the loop
    def report(self, again=True):
        st = self.status()
        self.store.kv_set("_engine", "status", st)
        r = self.client.report({"status": st, "log": self.store.logs(50)})
        cmds = (r or {}).get("commands", [])
        for c in cmds: self.command(c)
        if cmds and again: self.report(again=False)   # show the effect at once (the status above was from before)
    def step(self):
        m = time.monotonic()
        if m >= self._due["scan"]:
            self._due["scan"] = m + SCAN_EVERY; self.scan()
            now_hash = code_hash()
            if now_hash != self.code_hash and now_hash != self.code_now:
                self.out(f"engine code changed on disk ({self.code_hash} -> {now_hash}): restart needed (sudo systemctl restart taskd-automations)")
            elif now_hash != self.code_hash and self.self_restart and not self.running and self._new_code_ok(now_hash):
                self.out(f"engine code {now_hash} imports cleanly: exiting so systemd restarts the engine with it")
                self.exit_requested = True
            self.code_now = now_hash
        self.check_timeouts()
        try: self.poll_motion()
        except Exception as e: self._net_err("dashboard events", e)
        if m >= self._due["people"]: self._due["people"] = m + PEOPLE_EVERY; self.poll_people()
        self.tick_time()
        if m >= self._due["report"]:
            self._due["report"] = m + REPORT_EVERY
            try: self.report()
            except Exception as e: self._net_err("report", e)
    def _new_code_ok(self, h):
        """Import the changed engine code in a separate process, once per version: a broken edit keeps the old engine running."""
        if self._code_checked and self._code_checked[0] == h: return self._code_checked[1]
        import subprocess
        try:
            r = subprocess.run([sys.executable, "-c", "import automations.engine"], cwd=os.path.dirname(FOLDER),
                               capture_output=True, text=True, timeout=60)
            ok, why = r.returncode == 0, (r.stderr.strip().splitlines() or ["?"])[-1]
        except Exception as e: ok, why = False, f"{type(e).__name__}: {e}"
        if not ok: self.out(f"engine code {h} doesn't import, keeping the running engine: {why}")
        self._code_checked = (h, ok)
        return ok
    _last_net = {}
    def _net_err(self, what, e):
        k = (what, type(e).__name__)
        if time.monotonic() - self._last_net.get(k, -1e9) > 300:   # at most one line per 5 minutes per problem
            self._last_net[k] = time.monotonic(); self.out(f"can't reach taskd-api for {what}: {type(e).__name__}")
    def run_forever(self):
        stop = threading.Event()
        signal.signal(signal.SIGTERM, lambda *_: stop.set())
        self.out(f"automations engine starting (pid {os.getpid()}, code {self.code_hash}, folder {self.folder}, timezone {config.TZ_NAME}, now {hm(self.now())})")
        while not stop.is_set() and not self.exit_requested:
            try: self.step()
            except Exception: self.out("engine error (continuing): " + traceback.format_exc(limit=3).strip().replace("\n", " | "))
            stop.wait(1)
        self.out("automations engine stopped")

def main():
    e = Engine(out=lambda s: print(s, flush=True))
    e.self_restart = True                    # the unit has Restart=always, and its user can't restart it without a password
    e.run_forever()

if __name__ == "__main__":
    main()
