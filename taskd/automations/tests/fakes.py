"""Test world for automations: the REAL engine, ctx and HTTP client, talking to the REAL taskd-api routers
(inbox.py, autobridge.py) in-process, and the REAL dashboard camera code (camctl.js, run in JavaScriptCore,
polling the inbox the way dashx.js does). Only the far ends are faked: Home Assistant, weather, music and the
browser's getUserMedia (allowed or blocked). FakeDashboard: load() = page (re)load, tap() = the 🎥 chip,
blocked = permission denied, set_mode("auto"|"on"|"off"), view() = what the chip shows.

    from automations.tests.fakes import World
    w = World("morning_greeting.py")      # a temp copy of the file, a fresh state store, fake time
    w.at("07:29"); w.run_until("07:31")   # 30 s steps: dashboard poll, engine step, dashboard poll
    w.dash.walk_past()                    # motion (only reaches the server while the camera is on)
    w.said()                              # -> ["Good morning, Alex!"]
Nothing real is touched: no network, no real dashboard, Home Assistant or state file.
"""
import os, sys, json, tempfile, shutil
from datetime import datetime, timedelta

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))   # ~/karu/taskd
if ROOT not in sys.path: sys.path.insert(0, ROOT)
from fastapi import FastAPI
from fastapi.testclient import TestClient
import inbox, autobridge, telegram, reminders, agenda
from automations.engine import Engine, Store
from automations.ctx import Client, TZ
from automations.tests.jsc import JS

FOLDER = os.path.join(ROOT, "automations")
WEATHER = {"current": {"temperature_2m": 14, "weather_code": 2},
           "daily": {"temperature_2m_max": [18], "temperature_2m_min": [9], "precipitation_probability_max": [20]}}

# The page side, as dashx.js wires it: poll /dash/inbox (with ?v=), hand the reply to DashCam.fromInbox, camera events
# to DashCam.server; DashCam itself reports camera_state. getUserMedia is the only thing faked.
PAGE_SHIM = r"""
var window=this, LS={}, __reqs=[], __id=0, __pend={}, __now=0, BLOCKED=false, GUM=0, TRACKS=[], SEEN=[], VIEW=null;
var VERSION="", DC=null, ibLast=null, ibBoot=null;
function req(method,url,body){return new Promise(res=>{const id=++__id;__pend[id]=res;__reqs.push({id,method,url,body})})}
function __resolve(id,status,text){const r=__pend[id];delete __pend[id];r(status<400?JSON.parse(text):null)}
function newPage(){ibLast=null;ibBoot=null;
 DC=window.DashCam({version:VERSION,store:{get:k=>LS[k]||"",set:(k,v)=>{LS[k]=v}},now:()=>__now,
  post:b=>req("POST","/dash/event",Object.assign({ts:__now},b)),getJSON:p=>req("GET",p,null),
  getUserMedia:async()=>{GUM++;if(BLOCKED)throw {name:"NotAllowedError"};const t={stopped:false,stop(){this.stopped=true}};TRACKS.push(t);return {getTracks:()=>[t]}},
  attach:async()=>{},detach:()=>{},onChange:v=>{VIEW=v}})}
async function poll(){   // = dashx.js inboxPoll, camera part
 const d=await req("GET","/dash/inbox?"+(ibLast!=null?"since="+ibLast+"&":"")+"v="+encodeURIComponent(VERSION));if(!d)return;
 DC.fromInbox(d);
 if(d.boot!==ibBoot){const first=ibBoot===null;ibBoot=d.boot;ibLast=first?d.last:0;if(first)return}
 for(const e of d.events||[]){if(e.id>ibLast){ibLast=e.id;SEEN.push([e.type,e.payload]);if(e.type==="camera")DC.server(e.payload)}}}
"""

class FakeDashboard:
    """The dashboard page running the REAL camctl.js (DashCam) in JavaScriptCore, talking to the in-process taskd-api."""
    def __init__(self, w, mode="auto", version=None):
        self.w, self.open = w, False
        self.js = JS(); self.js.eval(PAGE_SHIM); self.js.eval(open(os.path.join(ROOT, "camctl.js"), encoding="utf-8").read())
        self.version = version or inbox.page_version()
        self.js.eval(f"VERSION={json.dumps(self.version)};LS.camMode={json.dumps(mode)}")
    def _run(self, code):
        self.js.eval(f"__now={self.w.wall() * 1000:.0f}"); out = self.js.eval(code); self.pump(); return out
    def pump(self):
        for _ in range(100):
            self.js.eval("0")
            reqs = json.loads(self.js.eval("JSON.stringify(__reqs.splice(0))"))
            if not reqs: return
            for r in reqs:
                if r["method"] == "POST": res = self.w.http.post(r["url"], json=r["body"])
                else: res = self.w.http.get(r["url"])
                self.js.eval(f"__resolve({r['id']},{res.status_code},{json.dumps(res.text)})")
    def ev(self, expr): self.js.eval(f"__now={self.w.wall() * 1000:.0f}"); return json.loads(self.js.eval("JSON.stringify(" + expr + ")"))
    # the page
    def load(self, version=None):
        """Open or reload the page (Start pressed / autostart): a fresh DashCam; localStorage (the mode) is kept."""
        if version: self.version = version; self.js.eval(f"VERSION={json.dumps(version)}")
        self.open = True
        self._run("newPage();DC.begin()"); self._run("poll()")
        self.w.http.post("/dash/event", json={"type": "connected"})
    def close(self): self.open = False
    @property
    def on(self): return self.open and self.ev("DC.on")
    @property
    def blocked(self): return self.ev("BLOCKED")
    @blocked.setter
    def blocked(self, v): self.js.eval(f"BLOCKED={'true' if v else 'false'}")
    def view(self): return self.ev("DC.view()")
    def label(self): return self.view()["label"]
    def set_mode(self, m): self._run(f"DC.setMode({json.dumps(m)})")
    def poll(self):
        if not self.open: return
        self._run("DC.tick()"); self._run("poll()")
    # people in the room
    def tap(self):
        """Tap the 🎥 chip."""
        self._run("DC.tap()")
    def walk_past(self, seconds=2.0, level=9.0):
        """Someone walks past. Only a camera that is on sees it (dash.html's motion sampling). True if an event was sent."""
        if not self.on: return False
        self.w.http.post("/dash/event", json={"type": "motion", "level": level, "seconds": seconds}); return True
    def face(self, name, score=0.8):
        """The local face recognition (faces.py) confirms who it is. Only reaches the server while the camera
        is on -- real dash.html only ever calls this from inside its motion-triggered capture loop."""
        if not self.on: return False
        self.w.http.post("/dash/event", json={"type": "face", "who": name, "score": score}); return True
    def tracks_stopped(self): return self.ev("TRACKS.every(t=>t.stopped)")

class World:
    def __init__(self, filename, date="2026-10-16", replace=None, folder=FOLDER, mode="auto", start=None, page_version=None):
        self.dir = tempfile.mkdtemp(prefix="automation-test-")
        src = open(os.path.join(folder, filename), encoding="utf-8").read()
        for old, new in (replace or {}).items():
            assert old in src, f"{old!r} not in {filename}"; src = src.replace(old, new)
        with open(os.path.join(self.dir, filename), "w", encoding="utf-8") as f: f.write(src)
        tok = os.path.join(self.dir, "token"); open(tok, "w").write("test-token")
        y, m, d = map(int, date.split("-"))
        self.now = datetime(y, m, d, 0, 0, tzinfo=TZ)
        self.home, self.seen, self.music, self.notes, self.lines = ["Alex"], [], [], [], []
        self.alerts, self.telegram = "phone", []   # telegram.alerts_mode() and what was sent to the group
        self.known_people = ["Alex"]           # Home Assistant knows about these whether home or away (self.home decides which)
        self.zones = {}                       # name -> a Home Assistant zone state override, e.g. w.zones["Robin"] = "Robin's work"
                                               # (default, if absent: "home"/"not_home" from self.home, as before)
        self.music_playing, self.music_volume = False, 70
        self.media = {}                       # automation_media.json, faked: w.media["welcome_home"] = {...}
        self._reset_server()
        self.http = TestClient(self._app(), base_url="http://testserver")
        self.client = Client(base="http://testserver", token_file=tok)
        self.client._http = self.http
        self.pushed, real_push = [], self.client.push            # what the engine sent (even with no dashboard listening)
        self.client.push = lambda t, p: (self.pushed.append((t, p)), real_push(t, p))[1]
        self.db = os.path.join(self.dir, "state.sqlite3")
        self.dash = FakeDashboard(self, mode, page_version)
        if start: self.at(start)
        self.start_engine()
        self.dash.load()
    # ---- fake time, shared by the engine and taskd-api
    def wall(self): return self.now.timestamp()
    def _reset_server(self):
        """A fresh taskd-api: empty queues, no remembered camera request, a new boot id."""
        import secrets
        with inbox._lock:
            inbox._events.clear(); inbox._dash.clear(); inbox.LAST_POLL = 0.0
            inbox.CAMERA.update({"on": False, "reason": "", "until": None, "until_label": None, "next": None, "next_label": None, "set_at": None, "req": None, "force": False})
            inbox.DASH.update({"camera": None, "last_motion": None, "connected_at": None, "page": None, "youtube": None, "faces_seen": {}})
            inbox.BOOT = secrets.token_hex(4)
        inbox.clock, inbox.wall = (lambda: self.now), self.wall
        autobridge.REPORT.update(t=0.0, status=None, log=[]); autobridge.COMMANDS.clear(); autobridge._pc.update(t=0, v=None)
        autobridge.ha_get = self._ha_get
        autobridge.ha_notify = lambda svc, msg, tag=None: self.notes.append((svc, msg, tag))
        autobridge.NOTIFY_MAP_FILE = os.path.join(self.dir, "notify_map.json")   # isolated from the real one; empty unless a test writes it
        # never the real Telegram group (the real settings route alerts there): "phone" unless a test sets w.alerts
        autobridge.telegram.alerts_mode = lambda: self.alerts
        autobridge.telegram.send = lambda text, chat_id=None: self.telegram.append(text) or True
        reminders.FILE = os.path.join(self.dir, "reminders.json")
        reminders.today = lambda: self.now.date()   # "I made kombucha" said on the fake day
        agenda.DB = os.path.join(self.dir, "agenda.sqlite3"); agenda.today = lambda: self.now.date()
    def _ha_get(self, path):
        roster = sorted(set(self.known_people) | set(self.home))   # known people stay a person. entity even while away
        if path == "/api/services": return [{"domain": "notify", "services": {f"mobile_app_{n.lower()}_phone": {} for n in roster}}]
        return [{"entity_id": "zone.home", "attributes": {"latitude": 40.4, "longitude": 49.8}}] + [
            {"entity_id": f"person.{n.lower()}", "state": self.zones.get(n, "home" if n in self.home else "not_home"),
             "attributes": {"friendly_name": n, "latitude": 40.4, "longitude": 49.8,
             "device_trackers": [f"device_tracker.{n.lower()}_phone"]}} for n in roster]
    def _app(self):
        app = FastAPI(); app.include_router(inbox.router); app.include_router(autobridge.router); app.include_router(reminders.router); app.include_router(agenda.router)
        app.get("/dash/weather")(lambda: WEATHER)
        @app.post("/music/cmd")
        def music(body: dict):
            cmd = body.get("cmd")
            self.music.append((cmd, body.get("query", "")))
            if cmd == "volume": self.music_volume = body.get("value")
            elif cmd in ("pause", "stop"): self.music_playing = False
            elif cmd in ("play", "shuffle", "resume", "playany"): self.music_playing = True
            return {"say": "ok"}
        @app.get("/music/state")
        def music_state(): return {"playing": self.music_playing, "volume": self.music_volume}
        @app.get("/youtube/media/{key}")
        def media_get(key: str): return {"choice": self.media.get(key)}
        return app
    def restart_api(self):
        """taskd-api restarted: it forgets queued events, the camera request and what the dashboard reported."""
        self._reset_server()
    def start_engine(self):
        """(Re)start the engine on the same state file, like a service restart."""
        self.engine = Engine(self.dir, Store(self.db), self.client, clock=lambda: self.now, wall=self.wall,
                             threaded=False, out=self.lines.append)
        self.engine.scan()
        bad = [a.error for a in self.engine.autos.values() if a.error]
        assert not bad, bad
        self.engine.poll_motion()           # learn where the event stream is
    # ---- moving time
    def at(self, hhmm, day=None):
        h, m = map(int, hhmm.split(":")); d = day or self.now.date()
        self.now = datetime(d.year, d.month, d.day, h, m, tzinfo=TZ)
    def day(self, date, hhmm):
        y, mo, d = map(int, date.split("-")); self.now = datetime(y, mo, d, *map(int, hhmm.split(":")), tzinfo=TZ)
    def next_day(self, hhmm="00:00"): self.at(hhmm, (self.now + timedelta(days=1)).date())
    def engine_step(self):
        self.engine._dash["t"] = None; autobridge._pc.update(t=0, v=None)
        self.engine.poll_motion(); self.engine.poll_people(); self.engine.tick_time()
    def step(self, seconds=30):
        self.now += timedelta(seconds=seconds)
        self.dash.poll(); self.engine_step(); self.dash.poll(); self.engine_step()
    def run_until(self, hhmm, step=30):
        h, m = map(int, hhmm.split(":")); end = self.now.replace(hour=h, minute=m, second=0)
        while self.now < end: self.step(min(step, (end - self.now).total_seconds()))
    def walk_past(self, seconds=2.0):
        sent = self.dash.walk_past(seconds); self.engine_step(); self.dash.poll(); return sent
    def face_seen(self, name, score=0.8):
        sent = self.dash.face(name, score); self.engine_step(); self.dash.poll(); return sent
    # ---- results
    def said(self): return [p["text"] for t, p in self.pushed if t == "say"]
    def toasts(self): return [p["text"] for t, p in self.pushed if t == "toast"]
    def camera(self): return [("on " + p["until"][11:16]) if p["on"] and p.get("until") else ("on" if p["on"] else "off") for t, p in self.pushed if t == "camera"]
    def woke(self): return sum(1 for t, _ in self.pushed if t == "wake")
    def youtube(self): return [p for t, p in self.pushed if t == "youtube"]
    def heard(self): return [p["text"] for t, p in self.dash.ev("SEEN") if t == "say"]   # what the dashboard page received
    def logs(self, aid=None): return [l for e in reversed(self.engine.store.logs(1000, aid)) for l in e["logs"]]
    def errors(self): return [e["error"] for e in self.engine.store.logs(1000) if not e["ok"]]
    def state(self, aid): return self.engine.store.kv_all(aid)
    def status(self, aid): return next(r for r in self.engine.status()["rules"] if r["id"] == aid)
    def cleanup(self): shutil.rmtree(self.dir, ignore_errors=True)
