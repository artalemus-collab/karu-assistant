"""Dashboard channel, both directions.

Server -> dashboard: short-lived events the dashboard picks up by polling GET /dash/inbox.
  Events are {id, ts, type, payload}, kept in memory for 10 minutes. GET /dash/inbox?since=<id> returns newer events;
  without `since` it returns only the latest id, so a dashboard that just loaded doesn't replay old ones.
  Types: ui {action, args} | say {text} | wake {} | toast {text} | camera {on, reason, until, force, next} |
         youtube {cmd: play, video_id or playlist_id} | youtube {cmd: stop}
  camera: until = when to stop (ISO with offset); next = when it will be wanted again (for "idle, next 07:30");
  force: true says explicitly that it ends a manual hold (any new request does); nothing beats mode "off".
  Each camera request gets req (its id) and set_at. The latest one is also sent with every inbox poll (camera), so a
  reloaded page resumes at once. The poll may carry ?v=<page version>; the reply says reload_needed when it's old.
  `camera` is also remembered as the desired camera state (GET /dash/state), so a reloaded dashboard can catch up.
  youtube: plays a single video or a whole playlist (youtube-nocookie.com iframe on the dashboard); see ytbrowse.py
  and ctx.dashboard.play_youtube(). "stop" pauses it; ctx.music.stop() sends this alongside pausing Navidrome.

Dashboard -> server: POST /dash/event {type: motion|camera_state|connected|youtube_state|face, ts, level, ...}.
  camera_state carries {on, mode, source, reason, hold, page}: mode auto | on | off; hold {on, remaining_s} or null;
  reason: schedule | manual | blocked | reload | error | mode on | mode off; page = the page's code version.
  youtube_state carries {playing, video_id, playlist_id, title}: what the dashboard's YouTube player is actually
  doing right now (not just what was last asked for); ctx.music.is_playing() checks it alongside Navidrome.
  face carries {who, score}: a local face recognition (see faces.py) the dashboard has confirmed (two matching
  frames, or one very high-confidence one) while watching for motion; never sent for an unrecognized face. The
  engine fires @on_face for it (automations/engine.py) and remembers it for ctx.faces.recently_seen(). Gated here
  the same way as motion (at most one per name every FACE_GAP seconds) so a lingering person doesn't flood it.
  The dashboard only sends motion after 1.5 s of sustained motion, at most one per 10 s; the server drops extras too.
  Kept in a small ring (GET /dash/events?since=<id>) for the automations engine; motion also calls the on_motion hooks.
"""
import logging, time, secrets, threading, itertools, hashlib, os
import config
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo
from fastapi import APIRouter, HTTPException

log = logging.getLogger("inbox")   # see faces.py for why this isn't a bare print(): taskd-api has no PYTHONUNBUFFERED
if not log.handlers:
    _h = logging.StreamHandler()
    _h.setFormatter(logging.Formatter("inbox: %(message)s"))
    log.addHandler(_h)
    log.setLevel(logging.INFO)
    log.propagate = False

TZ = config.TZ
TYPES = ("ui", "say", "wake", "toast", "camera", "youtube")
DASH_TYPES = ("motion", "camera_state", "connected", "youtube_state", "face")
CAMERA_REASONS = ("schedule", "manual", "blocked", "reload", "error", "mode on", "mode off", "mode")
CAMERA_MODES = {"auto": "auto", "on": "on", "off": "off", "managed": "auto", "always": "on"}   # old names still accepted
CAMERA_SOURCES = ("server", "hold", "mode", "manual")
PAGE_FILES = ("dash.html", "dashx.js", "sky.js", "camctl.js", "library.js", "autoview.js", "wake.js", "chat.js", "voice.js")
HERE = os.path.dirname(os.path.abspath(__file__))
_pv = {"key": None, "v": None}
def page_version():
    """Fingerprint of the dashboard's code; api.py writes it into the page, the page sends it back when polling."""
    key = tuple(os.stat(os.path.join(HERE, f)).st_mtime_ns if os.path.exists(os.path.join(HERE, f)) else 0 for f in PAGE_FILES)
    if key != _pv["key"]:
        h = hashlib.sha256()
        for f in PAGE_FILES:
            try:
                with open(os.path.join(HERE, f), "rb") as fh: h.update(f.encode() + b"\0" + fh.read())
            except OSError: pass
        _pv.update(key=key, v=h.hexdigest()[:12])
    return _pv["v"]
clock = lambda: datetime.now(TZ)   # replaced by tests (fake time)
wall = time.time
TTL = 600
MOTION_GAP = 10.0          # seconds between accepted motion events
FACE_GAP = 20.0            # seconds between accepted face events, per person (a lingering face doesn't flood it)
CAMERA_MAX_H = 16          # a camera "until" further away than this is refused
CONNECTED_S = 60           # a dashboard that polled or reported within this many seconds counts as connected
router = APIRouter()
_events, _lock, _ids = [], threading.Lock(), itertools.count(1)
_dash, _dids = [], itertools.count(1)
BOOT = secrets.token_hex(4)   # ids restart with the server; a changed boot tells the dashboard to resync
on_motion = []                # callables run on each accepted motion event (api.py wires the old rule engine here)

LAST_POLL = 0.0   # when a dashboard last polled or reported
CAMERA = {"on": False, "reason": "", "until": None, "until_label": None, "next": None, "next_label": None, "set_at": None, "req": None, "force": False}   # what the server wants
DASH = {"camera": None, "last_motion": None, "connected_at": None, "page": None, "youtube": None, "faces_seen": {}}   # what the dashboard reports

def _text(p, n):
    t = p.get("text")
    if not isinstance(t, str) or not t.strip(): raise ValueError("text is required")
    return {"text": t.strip()[:n]}

def _camera(p, now=None):
    if not isinstance(p.get("on"), bool): raise ValueError("camera needs on: true or false")
    reason = p.get("reason") or ""
    if not isinstance(reason, str): raise ValueError("reason must be text")
    if "force" in p and not isinstance(p["force"], bool): raise ValueError("force must be true or false")
    out = {"on": p["on"], "reason": reason.strip()[:80], "until": None, "until_label": None, "next": None, "next_label": None, "force": bool(p.get("force"))}
    nx = p.get("next")
    if nx is not None:
        if p["on"]: raise ValueError("next only makes sense with on: false")
        try: d = datetime.fromisoformat(nx)
        except (TypeError, ValueError): raise ValueError("next must be an ISO time with an offset")
        if d.tzinfo is None: raise ValueError("next needs a timezone offset")
        n = now or clock()
        if not n < d <= n + timedelta(days=8): raise ValueError("next must be within the next 8 days")
        d = d.astimezone(TZ)
        out.update(next=d.isoformat(timespec="seconds"), next_label=d.strftime("%H:%M") if d - n < timedelta(hours=24) else d.strftime("%a %H:%M"))
    u = p.get("until")
    if u is not None:
        if not p["on"]: raise ValueError("until only makes sense with on: true")
        try: d = datetime.fromisoformat(u)
        except (TypeError, ValueError): raise ValueError("until must be an ISO time with an offset, e.g. 2026-10-16T11:00:00+04:00")
        if d.tzinfo is None: raise ValueError("until needs a timezone offset")
        n = now or clock()
        if d <= n: raise ValueError("until is in the past")
        if d - n > timedelta(hours=CAMERA_MAX_H): raise ValueError(f"until is more than {CAMERA_MAX_H} hours away")
        d = d.astimezone(TZ)
        out.update(until=d.isoformat(timespec="seconds"), until_label=d.strftime("%H:%M"))
    return out

def _ytid(s, n):
    return isinstance(s, str) and 1 <= len(s) <= n and all(c.isalnum() or c in "_-" for c in s)

def _youtube(p):
    cmd = p.get("cmd")
    if cmd not in ("play", "stop"): raise ValueError("youtube cmd must be play or stop")
    if cmd == "stop": return {"cmd": "stop"}
    vid, pid = p.get("video_id"), p.get("playlist_id")
    if vid is not None and not _ytid(vid, 11): raise ValueError("bad video_id")
    if pid is not None and not _ytid(pid, 64): raise ValueError("bad playlist_id")
    if not vid and not pid: raise ValueError("youtube play needs video_id or playlist_id")
    return {"cmd": "play", "video_id": vid, "playlist_id": pid}

def clean(type_, payload):
    """Check and normalise a server -> dashboard payload. Raises ValueError with a readable message."""
    p = payload or {}
    if type_ not in TYPES: raise ValueError("type must be one of " + ", ".join(TYPES))
    if not isinstance(p, dict) or len(str(p)) > 4000: raise ValueError("payload must be a small object")
    if type_ == "say": return _text(p, 600)
    if type_ == "toast": return _text(p, 200)
    if type_ == "camera": return _camera(p)
    if type_ == "youtube": return _youtube(p)
    if type_ == "wake": return {}
    return p

def push(type_, payload=None):
    payload = clean(type_, payload)
    with _lock:
        now = wall()
        eid = next(_ids)
        if type_ == "camera":
            payload.update(set_at=round(now, 3), req=eid)   # req: the request's id; a new one ends a manual hold on the dashboard
            CAMERA.update(payload)
        _events[:] = [e for e in _events if now - e["ts"] < TTL][-200:]
        e = {"id": eid, "ts": round(now, 3), "type": type_, "payload": payload}
        _events.append(e)
        return e

def events_since(last=None):
    with _lock:
        now = wall()
        live = [e for e in _events if now - e["ts"] < TTL]
        top = _events[-1]["id"] if _events else 0
    if last is None: return {"events": [], "last": top, "boot": BOOT}
    return {"events": [e for e in live if e["id"] > last], "last": top, "boot": BOOT}

def camera_wanted(now=None):
    """The desired camera state, with an expired `until` read as off."""
    c = dict(CAMERA)
    if c["on"] and c["until"] and datetime.fromisoformat(c["until"]) <= (now or clock()):
        c.update(on=False, reason="window ended", until=None, until_label=None)
    return c

def connected():
    return wall() - LAST_POLL < CONNECTED_S

@router.get("/dash/inbox")
def dash_inbox(since: int | None = None, v: str | None = None):
    global LAST_POLL
    LAST_POLL = wall()
    out = events_since(since)
    out["camera"] = camera_wanted()          # applied on every poll, so a reloaded page resumes at once
    out["page_version"] = page_version()
    if v:
        out["reload_needed"] = v[:40] != out["page_version"]
        with _lock: DASH["page"] = {"version": v[:40], "current": out["page_version"], "reload_needed": out["reload_needed"], "ts": round(wall(), 3)}
    return out

@router.post("/dash/push")
def dash_push(body: dict):
    try: return push(body.get("type"), body.get("payload"))
    except ValueError as e: raise HTTPException(400, str(e))

def dash_event_in(body, now=None):
    """Record one dashboard -> server event. Returns {"ok": True, "id": n} or {"ok": True, "dropped": reason}."""
    global LAST_POLL
    t = body.get("type")
    if t not in DASH_TYPES: raise ValueError("type must be motion, camera_state, connected, youtube_state or face")
    now = now or wall()
    lvl, sec = body.get("level"), body.get("seconds")
    e = {"type": t, "ts": round(now, 3), "client_ts": body.get("ts") if isinstance(body.get("ts"), (int, float)) else None,
         "level": round(float(lvl), 2) if isinstance(lvl, (int, float)) else None}
    if t == "motion": e["seconds"] = round(min(max(float(sec), 0.0), 3600.0), 1) if isinstance(sec, (int, float)) else None   # how long it lasted
    with _lock:
        LAST_POLL = now
        if t == "motion":
            lm = DASH["last_motion"]
            if lm and now - lm["ts"] < MOTION_GAP: return {"ok": True, "dropped": "rate"}
            DASH["last_motion"] = e
        elif t == "camera_state":
            on = body.get("on")
            if not isinstance(on, bool): raise ValueError("camera_state needs on: true or false")
            mode = CAMERA_MODES.get(body.get("mode"))
            src = body.get("source") if body.get("source") in CAMERA_SOURCES else None
            why = body.get("reason") if body.get("reason") in CAMERA_REASONS else None
            h = body.get("hold")
            hold = {"on": h["on"], "remaining_s": max(0, min(int(h["remaining_s"]), 24 * 3600))} if isinstance(h, dict) and isinstance(h.get("on"), bool) and isinstance(h.get("remaining_s"), (int, float)) else None
            page = body.get("page")[:40] if isinstance(body.get("page"), str) else None
            e.update(on=on, mode=mode, source=src, reason=why, hold=hold, page=page)
            DASH["camera"] = e
        elif t == "youtube_state":
            playing = body.get("playing")
            if not isinstance(playing, bool): raise ValueError("youtube_state needs playing: true or false")
            vid = body.get("video_id") if _ytid(body.get("video_id"), 11) else None
            pid = body.get("playlist_id") if _ytid(body.get("playlist_id"), 64) else None
            title = body.get("title")[:200] if isinstance(body.get("title"), str) else None
            e.update(playing=playing, video_id=vid, playlist_id=pid, title=title)
            DASH["youtube"] = e
        elif t == "face":
            who = body.get("who")
            if not isinstance(who, str) or not who.strip(): raise ValueError("face needs who: a name")
            score = body.get("score")
            key = who.strip().lower().split()[0]
            last = DASH["faces_seen"].get(key)
            if last is not None and now - last < FACE_GAP:
                log.info(f"face event dropped (rate limit, < {FACE_GAP:g}s since the last one for this name): who={who!r}")
                return {"ok": True, "dropped": "rate"}
            DASH["faces_seen"][key] = now
            e.update(who=who.strip()[:60], score=round(float(score), 4) if isinstance(score, (int, float)) else None)
            log.info(f"face event accepted into the dashboard inbox: who={e['who']!r} score={e['score']}")
        else:
            DASH["connected_at"] = now
        e["id"] = next(_dids)
        _dash[:] = [x for x in _dash if now - x["ts"] < TTL][-200:]
        _dash.append(e)
    if t == "motion":
        for f in list(on_motion):
            try: f()
            except Exception: pass   # a broken listener must not break the dashboard's request
    return {"ok": True, "id": e["id"]}

@router.post("/dash/event")
def dash_event(body: dict):
    try: return dash_event_in(body)
    except ValueError as e: raise HTTPException(400, str(e))

@router.get("/dash/events")
def dash_events(since: int = 0):
    with _lock:
        top = _dash[-1]["id"] if _dash else 0
        return {"events": [e for e in _dash if e["id"] > since], "last": top, "boot": BOOT}

@router.get("/dash/state")
def dash_state():
    with _lock:
        cam = dict(DASH["camera"], age_s=round(wall() - DASH["camera"]["ts"], 1)) if DASH["camera"] else None
        if cam and cam.get("hold"):   # count the hold down from when it was reported
            cam["hold"] = dict(cam["hold"], remaining_s=max(0, round(cam["hold"]["remaining_s"] - cam["age_s"])))
        yt = dict(DASH["youtube"], age_s=round(wall() - DASH["youtube"]["ts"], 1)) if DASH["youtube"] else None
        return {"connected": connected(), "last_seen_s": round(wall() - LAST_POLL, 1) if LAST_POLL else None,
                "camera_wanted": camera_wanted(), "camera": cam, "last_motion": DASH["last_motion"], "page": DASH["page"],
                "youtube": yt, "page_version": page_version(), "boot": BOOT}
