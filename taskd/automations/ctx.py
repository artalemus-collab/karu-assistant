"""What an automation's handler receives: ctx. Also the HTTP client the engine uses to reach taskd-api.

Every outward action (say, toast, wake, camera, music, notify) goes through Ctx._act, which applies, in order:
the run's timeout, quiet hours (say / wake / music; overridable per call), dashboard connected (say / wake),
and the global hourly limit. Actions never raise: they return True when done and False when skipped or failed,
and every attempt is written to the run log.
"""
import json, os, time
import config
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo
import httpx
import persona

TZ = config.TZ
TOKEN_FILE = config.data("token")
API = os.environ.get("TASKD_URL", config.LOCAL_URL)

class Cancelled(Exception):
    """Raised inside a handler that ran past its time limit: the engine has already given up on it."""

# ---------------- talking to taskd-api ----------------
class Client:
    """Real HTTP calls to taskd-api with the token (read here, never printed or logged)."""
    test = False
    def __init__(self, base=API, token_file=TOKEN_FILE):
        self.base = base.rstrip("/")
        with open(token_file) as f: tok = f.read().strip()
        self._h = {"X-Token": tok}
        self._http = httpx.Client(timeout=10)
    def _get(self, path, **params):
        r = self._http.get(self.base + path, headers=self._h, params=params or None); r.raise_for_status(); return r.json()
    def _post(self, path, body):
        r = self._http.post(self.base + path, headers=self._h, json=body)
        if r.status_code >= 400:
            try: detail = r.json().get("detail")
            except Exception: detail = None
            raise RuntimeError(f"{path}: {detail or 'HTTP ' + str(r.status_code)}")
        return r.json()
    def push(self, type_, payload): return self._post("/dash/push", {"type": type_, "payload": payload})
    def dash_state(self): return self._get("/dash/state")
    def dash_events(self, since): return self._get("/dash/events", since=since)
    def people(self): return self._get("/automations/people")
    def weather(self): return self._get("/dash/weather")
    def music(self, cmd, query="", value=None): return self._post("/music/cmd", {"cmd": cmd, "query": query, "value": value})
    def music_state(self): return self._get("/music/state")
    def media_choice(self, key): return self._get(f"/youtube/media/{key}")
    def notify(self, who, text, tag=None): return self._post("/automations/notify", {"who": who, "text": text, "tag": tag})
    def report(self, body): return self._post("/automations/report", body)
    def run_now(self, aid): return self._post(f"/automations/{aid}/run-now", {"confirm": True})
    def notify_services(self): return self._get("/automations/notify-services")
    def reminders(self, on=None): return self._get("/reminders", **({"on": on} if on else {}))
    def agenda(self, start, days): return self._get("/agenda", start=start, days=days)

class DryClient:
    """For `cli test` and unit tests: reads come from `reads` (or a real Client), actions are only printed/recorded."""
    test = True
    def __init__(self, reads=None, out=print):
        self.reads, self.out, self.done = reads, out, []
    def _would(self, what):
        self.done.append(what); self.out("  WOULD " + what)
        return {"ok": True}
    def push(self, type_, payload):
        if type_ == "say": return self._would(f"say: {payload['text']}")
        if type_ == "toast": return self._would(f"show a toast: {payload['text']}")
        if type_ == "wake": return self._would("wake the dashboard")
        if type_ == "camera":
            self.camera = payload
            return self._would("turn the camera " + ("on" + (f" until {payload['until'][11:16]}" if payload.get("until") else "") if payload["on"] else "off"))
        if type_ == "youtube":
            if payload.get("cmd") == "stop":
                self.youtube_playing = False
                return self._would("stop the YouTube player")
            self.youtube_playing = True
            what = f"video {payload.get('video_id')}" if payload.get("video_id") else f"playlist {payload.get('playlist_id')}"
            return self._would(f"play {what} on the dashboard's YouTube player")
        return self._would(f"send {type_} to the dashboard")
    def music(self, cmd, query="", value=None):
        if cmd == "volume":
            self.volume = max(0, min(100, int(value if value is not None else 70)))
            return self._would(f"set the music volume to {self.volume}%") | {"say": "(test)"}
        if cmd in ("pause", "stop"): self.playing = False
        elif cmd in ("play", "shuffle", "resume", "playany"): self.playing = True
        return self._would(f"music {cmd}" + (f": {query}" if query else "")) | {"say": "(test)"}
    def music_state(self):
        base = self.reads.music_state() if hasattr(self.reads, "music_state") else {}
        return {"playing": getattr(self, "playing", base.get("playing", False)), "volume": getattr(self, "volume", base.get("volume"))}
    def media_choice(self, key):
        return {"choice": self.reads.media_choice(key) if hasattr(self.reads, "media_choice") else None}
    def notify(self, who, text, tag=None): return self._would(f"notify {who}'s phone: {text}" + (f" (tag {tag})" if tag else ""))
    def dash_state(self):
        cam = getattr(self, "camera", None)
        return {"camera": {"on": bool(cam and cam["on"]), "reason": "schedule"} if cam else None, **self.reads.dash_state(),
                "camera_wanted": cam or {"on": False}, "youtube": {"playing": getattr(self, "youtube_playing", False)}}
    def people(self): return self.reads.people()
    def weather(self): return self.reads.weather()
    def reminders(self, on=None): return self.reads.reminders(on)
    def agenda(self, start, days): return self.reads.agenda(start, days)

# ---------------- pieces of ctx ----------------
class State:
    """Persistent key-value storage for one automation (values: anything JSON can hold). Survives restarts."""
    def __init__(self, store, scope): self._s, self._scope = store, scope
    def get(self, key, default=None): return self._s.kv_get(self._scope, key, default)
    def set(self, key, value): self._s.kv_set(self._scope, key, value); return value
    def delete(self, key): self._s.kv_del(self._scope, key)
    def __getitem__(self, key): return self.get(key)
    def __setitem__(self, key, value): self.set(key, value)
    def __contains__(self, key): return self._s.kv_get(self._scope, key, _MISSING) is not _MISSING
    def all(self): return self._s.kv_all(self._scope)
_MISSING = object()

class People:
    """Who is home, from Home Assistant person states (via taskd-api)."""
    def __init__(self, ctx): self._c = ctx
    def all(self):
        """[{name, home, km}] — km is the distance from home when Home Assistant knows it."""
        return [dict(p) for p in self._c._engine.people_now()]
    def home(self):
        """Names of the people at home right now, e.g. ["Alex"]."""
        return [p["name"] for p in self._c._engine.people_now() if p.get("home")]
    def is_home(self, who):
        w = (who or "").strip().lower()
        return any(p.get("home") and (p["name"].lower() == w or p["name"].lower().split()[0] == w) for p in self._c._engine.people_now())

class Dashboard:
    def __init__(self, ctx): self._c = ctx
    def connected(self):
        """True when a dashboard polled the server in the last minute."""
        return self._c._engine.dashboard_connected()
    def camera_wanted(self):
        """What taskd-api currently asks the dashboard camera to do: {"on": True, "until": "...", "reason": ...} (or {} if unknown)."""
        try: return dict(self._c._client.dash_state().get("camera_wanted") or {})
        except Exception: return {}
    def wake(self, ignore_quiet_hours=False):
        """Wake the dashboard screen (Karu gets excited)."""
        return self._c._act("wake", "Waking the dashboard", lambda: self._c._client.push("wake", {}) and "woke the dashboard",
                            noisy=True, needs_dash=True, ignore_quiet_hours=ignore_quiet_hours)
    def camera_state(self):
        """What the dashboard last reported about its camera ({} if it never reported), e.g.
        {"on": False, "mode": "auto", "reason": "manual", "hold": {"on": False, "remaining_s": 540}, "source": "hold", "age_s": 12.0}.
        mode: auto | on | off. reason: schedule | manual | blocked | reload | error | mode on | mode off.
        hold: a 🎥 tap in auto mode (ends after 15 min or at the next camera request), else None."""
        try: return dict(self._c._client.dash_state().get("camera") or {})
        except Exception: return {}
    def camera(self, on, until=None, reason="", force=False, next=None):
        """Ask the dashboard camera to be on (optionally until "11:00" today, or a datetime) or off.
        Dashboards in camera mode "auto" follow it; "on" and "off" modes ignore it (off is a hard off).
        A new request ends a manual hold (a 🎥 tap) in auto mode; force=True says so explicitly and also makes a
        failed camera retry at once. Nothing beats mode "off".
        next (only with on=False): when it will be wanted again ("07:30" = the next 07:30, or a datetime), shown on the
        chip as "auto: idle, next 07:30".
        Returns False if no dashboard is connected (taskd-api still remembers the request; a dashboard that starts
        later picks it up). Camera requests don't count toward the hourly limit."""
        c = self._c
        payload = {"on": bool(on), "reason": (reason or c.name)[:80]}
        if force: payload["force"] = True
        try:
            if on and until is not None: payload["until"] = c._until(until).isoformat(timespec="seconds")
            if not on and next is not None: payload["next"] = c._next(next).isoformat(timespec="seconds")
        except ValueError as e:
            c._note("camera", f"error: {e}"); c.run["ok"] = False; return False
        def go():
            c._client.push("camera", payload)
            msg = "camera " + ("on" + (f" until {payload['until'][11:16]}" if payload.get("until") else "") if on else "off") + (" (forced)" if force else "")
            if not c._engine.dashboard_connected(): raise _Partial(msg + " (dashboard not connected; it will catch up when it starts)")
            return msg
        return c._act("camera", "Turning the camera " + ("on" if on else "off"), go, counts=False)
    def youtube_state(self):
        """What the dashboard last reported about its YouTube player ({} if it never reported):
        {"playing": True, "video_id": "...", "playlist_id": None, "title": "...", "age_s": 4.0}."""
        try: return dict(self._c._client.dash_state().get("youtube") or {})
        except Exception: return {}
    def play_youtube(self, video_id=None, playlist_id=None):
        """Play a single YouTube video or a whole playlist on the dashboard (a youtube-nocookie.com iframe).
        Give exactly one of video_id or playlist_id. Skipped in quiet hours or when no dashboard is connected,
        like say() and music.play(); ctx.music.is_playing() counts it as "playing" once the dashboard confirms it."""
        payload = {"cmd": "play", "video_id": video_id, "playlist_id": playlist_id}
        return self._c._act("youtube", "Playing a YouTube video", lambda: self._c._client.push("youtube", payload) and "youtube: playing",
                            noisy=True, needs_dash=True)

class Music:
    def __init__(self, ctx): self._c = ctx
    def play(self, query="", ignore_quiet_hours=False):
        """Play music on the dashboard: a song, artist, album, playlist or genre; empty = shuffle everything."""
        q = (query or "").strip()
        f = (lambda: "music: " + str(self._c._client.music("play", q).get("say", ""))) if q else \
            (lambda: "music: " + str(self._c._client.music("shuffle").get("say", "")))
        return self._c._act("music", "Playing music", f, noisy=True, ignore_quiet_hours=ignore_quiet_hours)
    def play_choice(self, key=None):
        """Play the saved choice for `key` (an automation id; defaults to this automation's own id) -- a YouTube
        video/playlist set from the YouTube tab/panel, or a Navidrome query. False if nothing is saved for it
        (the caller should then fall back to its own MUSIC_... setting, e.g. ctx.music.play(MUSIC_ON_ARRIVAL))."""
        try: choice = self._c._client.media_choice(key or self._c.id).get("choice")
        except Exception: choice = None
        if not choice: return False
        src = choice.get("source")
        if src == "youtube": return self._c.dashboard.play_youtube(video_id=choice.get("video_id"), playlist_id=choice.get("playlist_id"))
        if src == "navidrome": return self.play(choice.get("query") or "")
        return False
    def stop(self):
        """Pause the music (Navidrome and YouTube both)."""
        def go():
            say = "music: " + str(self._c._client.music("pause").get("say", ""))
            try: self._c._client.push("youtube", {"cmd": "stop"})
            except Exception: pass
            return say
        return self._c._act("music", "Stopping the music", go)
    def volume(self, level):
        """Set the music volume, 0-100. Not affected by quiet hours (it doesn't start any sound by itself)."""
        v = max(0, min(100, int(level)))
        return self._c._act("music", f"Setting the music volume to {v}%",
                            lambda: "music: " + str(self._c._client.music("volume", value=v).get("say", "")))
    def is_playing(self):
        """True if music (Navidrome or YouTube) is currently playing (best-effort: False if it can't be checked)."""
        try:
            if bool(self._c._client.music_state().get("playing")): return True
        except Exception: pass
        try: return bool((self._c._client.dash_state().get("youtube") or {}).get("playing"))
        except Exception: return False

class Faces:
    """Local face recognition (see faces.py and @on_face) -- a read, not an action: it never captures anything itself."""
    def __init__(self, ctx): self._c = ctx
    def recently_seen(self, name, minutes):
        """True if the camera recognized this person (first or full name) in the last `minutes`."""
        return self._c._engine.face_seen_within(name, minutes)

class Reminders:
    """Batch reminders (kombucha & co, see reminders.py) -- a read: set by voice/Telegram ("I made kombucha")."""
    def __init__(self, ctx): self._c = ctx
    def all(self):
        """[{key, name, started, due_on, due, days}]; [] if taskd-api can't be reached."""
        try: return list(self._c._client.reminders(self._c.now().date().isoformat()).get("reminders", []))
        except Exception: return []
    def due(self):
        """The ones that are ready now (days since started >= their after_days) and not yet made again."""
        return [r for r in self.all() if r.get("due")]

class Calendar:
    """The household calendar (agenda.py) -- a read: events are added by voice, Telegram or on the dashboard."""
    def __init__(self, ctx): self._c = ctx
    def events(self, day=None, days=1):
        """Events from `day` (a date; default today, home time) for `days` days, repeats expanded:
        [{"id", "title", "day": "2026-11-03", "time": "15:00" or None, "repeat", "kind": "event"|"reminder"}]; [] if unreachable."""
        d = day or self._c.now().date()
        try: return list(self._c._client.agenda(d.isoformat(), days).get("events", []))
        except Exception: return []

class _Partial(Exception):
    """The action went out but with a caveat: logged as done-with-a-note, returns False."""

# ---------------- ctx ----------------
class Ctx:
    """Passed to every handler. See README.md for the full reference."""
    def __init__(self, engine, auto, run, event=None, client=None, store=None):
        self._engine, self._auto, self.run = engine, auto, run
        self._client = client or engine.client
        self._store = store or engine.store
        self.id, self.name = auto.id, auto.name
        self.event = dict(event or {})              # what triggered this run, e.g. {"type": "motion", "level": 9.1}
        self.manual = bool(run.get("manual"))        # True for Run now / cli run / cli test
        self.test = bool(getattr(self._client, "test", False))
        self.cancelled = False
        self.state = State(self._store, auto.id)
        self.people = People(self)
        self.dashboard = Dashboard(self)
        self.music = Music(self)
        self.faces = Faces(self)
        self.reminders = Reminders(self)
        self.calendar = Calendar(self)
        self.assistant_name = persona.name()   # see persona.py / ~/karu/data/persona.json -- automation
                                                # files themselves can't "import persona" (outside the sandbox's
                                                # allowed-imports list), so it's read here and handed through

    # --- time
    def now(self):
        """The current time in the home time zone (a timezone-aware datetime). Never the server's own clock zone."""
        return self._engine.now()
    def quiet_hours(self):
        """True between 22:00 and 07:00 (the home time zone)."""
        return self._engine.in_quiet_hours(self.now())
    def _next(self, nxt):
        """"07:30" -> the next 07:30 (today if still ahead, else tomorrow); a datetime is used as it is."""
        n = self.now()
        if isinstance(nxt, datetime):
            d = nxt if nxt.tzinfo else nxt.replace(tzinfo=TZ)
        else:
            from automations import parse_hm
            hh, mm = map(int, parse_hm(nxt).split(":"))
            d = n.replace(hour=hh, minute=mm, second=0, microsecond=0)
            if d <= n: d += timedelta(days=1)
        if d <= n: raise ValueError(f"next {d.astimezone(TZ):%H:%M} has already passed")
        return d.astimezone(TZ)
    def _until(self, until):
        n = self.now()
        if isinstance(until, datetime):
            d = until if until.tzinfo else until.replace(tzinfo=TZ)
        else:
            from automations import parse_hm
            hh, mm = map(int, parse_hm(until).split(":"))
            d = n.replace(hour=hh, minute=mm, second=0, microsecond=0)
        if d <= n: raise ValueError(f"until {d.astimezone(TZ):%H:%M} has already passed")
        return d.astimezone(TZ)

    # --- notes for the status view and the log
    def log(self, msg):
        """Write a line to this run's log (shown in the dashboard and `cli logs`)."""
        self._check()
        self.run["logs"].append(str(msg)[:500])
        if self.test and hasattr(self._client, "out"): self._client.out("  log: " + str(msg)[:500])
    def step(self, label):
        """Show what the automation is doing right now in the status view, e.g. ctx.step("Waiting for the kettle")."""
        self.run["step"] = str(label)[:120]
    def waiting(self, text=None):
        """Mark the automation as waiting (shown in the status view), e.g. ctx.waiting("for motion until 11:00"); None clears it."""
        self.state.set("_waiting", str(text)[:160] if text else None)

    # --- helpers
    def once_per_day(self, key="default"):
        """True the first time it is called today (the home time zone) for this key, False after that. Survives restarts."""
        today = self.now().date().isoformat()
        k = "_once:" + str(key)
        if self.state.get(k) == today: return False
        self.state.set(k, today); return True
    def weather_summary(self):
        """A short sentence about today's weather, written by code from the dashboard's forecast."""
        try: w = self._client.weather()
        except Exception: w = None
        return weather_sentence(w)

    # --- actions
    def say(self, text, ignore_quiet_hours=False):
        """Speak on the dashboard (Piper voice; the music ducks). Skipped in quiet hours or when no dashboard is connected."""
        t = str(text or "").strip()
        if not t: return False
        return self._act("say", "Speaking", lambda: self._client.push("say", {"text": t[:600]}) and "said: " + t[:600],
                         noisy=True, needs_dash=True, ignore_quiet_hours=ignore_quiet_hours)
    def toast(self, text):
        """Show a short message at the top of the dashboard for 5 seconds."""
        t = str(text or "").strip()
        if not t: return False
        return self._act("toast", "Showing a message", lambda: self._client.push("toast", {"text": t[:200]}) and "toast: " + t[:200])
    def notify(self, who, text, tag=None):
        """Send a phone notification through Home Assistant to a person (by name). tag (optional, up to 40
        characters): a new notification with the same tag replaces the previous one on the phone instead of
        piling up -- give the same tag to related notifications (e.g. "arrival:alex")."""
        t = str(text or "").strip()
        if not t or not who: return False
        tg = str(tag).strip()[:40] or None if tag else None
        def go():
            r = self._client.notify(who, t[:500], tg)
            return f"notified {r.get('service', who)}: {t[:500]}" + (f" (tag {tg})" if tg else "")
        return self._act("notify", f"Notifying {who}", go)

    # --- the one gate every action goes through
    def _check(self):
        if self.cancelled: raise Cancelled("this run went past its time limit and was stopped")
    def _note(self, kind, result):
        self.run["actions"].append({"type": kind, "result": result})
    def _act(self, kind, label, fn, noisy=False, needs_dash=False, ignore_quiet_hours=False, counts=True):
        self._check()
        self.run["step"] = label
        if noisy and not ignore_quiet_hours and self.quiet_hours():
            self._note(kind, "skipped: quiet hours"); return False
        if needs_dash and not self._engine.dashboard_connected():
            self._note(kind, "skipped: dashboard not connected"); return False
        if counts and not self._engine.count_run(self.run):
            self._note(kind, f"skipped: limit of {self._engine.runs_limit} runs per hour reached"); return False
        try:
            self._note(kind, str(fn())); return True
        except _Partial as e:
            self._note(kind, str(e)); return False
        except Cancelled: raise
        except Exception as e:
            self._note(kind, f"error: {e}"[:300]); self.run["ok"] = False; return False

WMO = {0: "clear", 1: "mostly clear", 2: "partly cloudy", 3: "cloudy", 45: "foggy", 48: "foggy", 51: "drizzly", 53: "drizzly", 55: "drizzly",
       61: "rainy", 63: "rainy", 65: "very rainy", 71: "snowy", 73: "snowy", 75: "very snowy", 80: "showery", 81: "showery", 82: "stormy",
       95: "stormy", 96: "stormy", 99: "stormy"}
def weather_sentence(w):
    """Open-Meteo data (as /dash/weather returns it) -> one sentence. Composed by code, never by a model."""
    if not w: return "I don't have the weather right now."
    c, d = w.get("current", {}), w.get("daily", {})
    try:
        s = f"It's {round(c['temperature_2m'])} degrees and {WMO.get(c.get('weather_code'), 'mixed')} outside."
        s += f" Today: up to {round(d['temperature_2m_max'][0])}, down to {round(d['temperature_2m_min'][0])}"
        p = (d.get("precipitation_probability_max") or [None])[0]
        return s + (f", {p}% chance of rain." if p is not None else ".")
    except (KeyError, IndexError, TypeError):
        return "I don't have the weather right now."
