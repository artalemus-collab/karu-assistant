"""taskd-api side of the automations engine (the engine itself is a separate process: automations/engine.py).

The engine has no port of its own. It talks to taskd-api with the token:
  POST /automations/report   every 2 s: its status and recent run log; the reply carries queued commands
  GET  /automations/people   people from Home Assistant: name, home, km from home
  POST /automations/notify   a phone notification via Home Assistant notify.mobile_app_* {who, text}
  GET  /automations/notify-services
The app and the dashboard read GET /automations/status and /automations/log, and send
pause-all / resume-all / {id}/pause / {id}/resume / {id}/run-now, which are queued for the engine.
"""
import json, math, os, re, threading, time
import config
from collections import deque
from datetime import datetime
from zoneinfo import ZoneInfo
import httpx
from fastapi import APIRouter, HTTPException
import inbox, persona, telegram, dashdata

TZ = config.TZ
HA = config.service("home_assistant")
HA_TOKEN_FILE = config.data("ha_token")
NOTIFY_MAP_FILE = config.data("notify_map.json")   # optional explicit override, see phone_service()
ENGINE_STALE = 10
router = APIRouter()
_lock = threading.Lock()
REPORT = {"t": 0.0, "status": None, "log": []}
COMMANDS = deque(maxlen=50)

# ---------------- Home Assistant ----------------
def _ha_token():
    with open(HA_TOKEN_FILE) as f: return f.read().strip()

def ha_get(path):
    r = httpx.get(HA + path, headers={"Authorization": "Bearer " + _ha_token()}, timeout=8)
    r.raise_for_status(); return r.json()

def ha_notify_services():
    return sorted(next((d for d in ha_get("/api/services") if d["domain"] == "notify"), {}).get("services", {}).keys())

def ha_notify(service, message, tag=None):
    if not re.fullmatch(r"mobile_app_[a-z0-9_]+", service): raise ValueError("not a phone notify service")
    body = {"title": persona.name(), "message": message}
    if tag: body["data"] = {"tag": tag}   # the Companion App convention: a later notification with the same tag replaces the last one
    r = httpx.post(f"{HA}/api/services/notify/{service}", headers={"Authorization": "Bearer " + _ha_token()},
                   json=body, timeout=8)
    r.raise_for_status()

def _norm(s): return re.sub(r"[^a-z0-9]+", "", str(s or "").lower())

def km(a, b):
    la1, lo1, la2, lo2 = map(math.radians, (a[0], a[1], b[0], b[1]))
    h = math.sin((la2 - la1) / 2) ** 2 + math.cos(la1) * math.cos(la2) * math.sin((lo2 - lo1) / 2) ** 2
    return 6371 * 2 * math.asin(math.sqrt(h))

def persons(states):
    home = next((s for s in states if s.get("entity_id") == "zone.home"), None)
    hc = (home["attributes"]["latitude"], home["attributes"]["longitude"]) if home else None
    out = []
    for s in states:
        if not s.get("entity_id", "").startswith("person."): continue
        a = s.get("attributes", {})
        d = km(hc, (a["latitude"], a["longitude"])) if hc and a.get("latitude") is not None and a.get("longitude") is not None else None
        out.append({"name": dashdata.person_name(s), "entity": s["entity_id"], "state": s.get("state"),
                    "home": s.get("state") == "home", "km": round(d, 2) if d is not None else None, "trackers": a.get("device_trackers", [])})
    return out

def _notify_map():
    """~/karu/data/notify_map.json: {"Name": "mobile_app_xxx"} (a leading "notify." is accepted and stripped,
    so service: notify.mobile_app_xxx from Home Assistant's own UI can be pasted in as-is). Optional; {} if absent
    or unreadable. Never holds a token -- just a service name, which isn't a secret."""
    try:
        with open(NOTIFY_MAP_FILE) as f: d = json.load(f)
    except (OSError, ValueError):
        return {}
    return d if isinstance(d, dict) else {}

def phone_service(who, ppl, services):
    """person name -> a notify service name (e.g. mobile_app_alex), checked in this order:
    1. data/notify_map.json, if it has an entry for this name (case/spacing-insensitive) -- authoritative: used
       as given even if it doesn't look like a currently-known service, so a typo there fails loudly through
       Home Assistant's own error rather than silently falling back to a possibly-wrong guess below.
    2. `who` given directly as a service name (e.g. already "mobile_app_alex").
    3. the person's own Home Assistant device_tracker, via their person entity (the normal, automatic case).
    4. a loose "the name appears in the service name" match, as a last resort.
    Steps 3-4 are heuristic (substring/prefix matching) and can silently pick the wrong person if two names or
    service names overlap, or return nothing if a device tracker is named unexpectedly -- step 1 exists so you
    can pin a name down explicitly instead of relying on them."""
    mapped = next((v for k, v in _notify_map().items() if _norm(k) == _norm(who)), None)
    if mapped: return str(mapped).removeprefix("notify.")
    if who in services and who.startswith("mobile_app_"): return who
    w = _norm(who)
    for p in ppl:
        if w and (w in (_norm(p["name"]), _norm(p["entity"][7:])) or _norm(p["name"]).startswith(w)):
            for tr in p["trackers"]:
                s = "mobile_app_" + tr.split(".", 1)[-1]
                if s in services: return s
    return next((s for s in services if s.startswith("mobile_app_") and w and w in _norm(s)), None)

_pc = {"t": 0.0, "v": None}
@router.get("/automations/people")
def people():
    if _pc["v"] and time.time() - _pc["t"] < 10: return _pc["v"]
    try: ppl = persons(ha_get("/api/states"))
    except FileNotFoundError: return {"ok": False, "error": "no Home Assistant token", "people": []}
    except Exception as e: return {"ok": False, "error": f"Home Assistant unreachable ({type(e).__name__})", "people": []}
    v = {"ok": True, "people": [{k: p[k] for k in ("name", "home", "km", "state")} for p in ppl]}
    _pc.update(t=time.time(), v=v); return v

@router.get("/automations/notify-services")
def notify_services():
    try: svcs = ha_notify_services(); ppl = persons(ha_get("/api/states"))
    except Exception as e: raise HTTPException(502, f"Home Assistant unreachable ({type(e).__name__})")
    return {"services": svcs, "people": {p["name"]: phone_service(p["name"], ppl, svcs) for p in ppl}}

@router.post("/automations/notify")
def notify(body: dict):
    who, text, tag = body.get("who"), body.get("text"), body.get("tag")
    if not isinstance(who, str) or not who.strip() or not isinstance(text, str) or not text.strip(): raise HTTPException(400, "who and text are required")
    if tag is not None and not isinstance(tag, str): raise HTTPException(400, "tag must be text")
    mode = telegram.alerts_mode()   # "telegram" | "both" | "phone" -- see telegram.py
    if mode in ("telegram", "both"):
        try:
            telegram.send(f"🔔 {who.strip()}: {text.strip()[:500]}")
            if mode == "telegram": return {"ok": True, "service": "telegram"}
        except RuntimeError:
            pass   # Telegram down or misconfigured: fall back to the phone, so an alert is never silently lost
    try: svcs = ha_notify_services(); ppl = persons(ha_get("/api/states"))
    except Exception as e: raise HTTPException(502, f"Home Assistant unreachable ({type(e).__name__})")
    svc = phone_service(who.strip(), ppl, svcs)
    if not svc: raise HTTPException(404, f"no phone found for {who.strip()}")
    try: ha_notify(svc, text.strip()[:500], tag.strip()[:40] if tag else None)
    except Exception as e: raise HTTPException(502, f"Home Assistant refused the notification ({type(e).__name__})")
    return {"ok": True, "service": svc}

# ---------------- engine report / status ----------------
@router.post("/automations/report")
def report(body: dict):
    st, log = body.get("status"), body.get("log")
    if not isinstance(st, dict) or not isinstance(log, list): raise HTTPException(400, "status and log required")
    with _lock:
        REPORT.update(t=time.time(), status=st, log=log[:200])
        cmds = list(COMMANDS); COMMANDS.clear()
    return {"commands": cmds}

def engine_running(): return time.time() - REPORT["t"] < ENGINE_STALE

def _empty():
    n = datetime.now(TZ)
    return {"now": n.isoformat(timespec="seconds"), "paused_all": False, "quiet_hours": {"from": "22:00", "to": "07:00", "active": not "07:00" <= n.strftime("%H:%M") < "22:00"},
            "home_assistant_ok": False, "people_home_now": [], "runs_this_hour": 0, "runs_limit": 20, "errors_24h": 0, "warnings": [], "starts": [], "rules": []}

@router.get("/automations/status")
def status():
    with _lock: st = dict(REPORT["status"] or _empty()); age = time.time() - REPORT["t"]
    st["rules"] = [dict(r) for r in st.get("rules", [])]
    st["warnings"] = list(st.get("warnings", []))
    run = engine_running()
    st["engine_running"] = run
    st["dashboard_connected"] = inbox.connected()
    ds = inbox.dash_state()   # what the dashboard says about its camera and its page
    st["dashboard_camera"] = ds["camera"] and {k: ds["camera"].get(k) for k in ("on", "mode", "reason", "hold", "source", "age_s")}
    st["dashboard_page"] = ds["page"]
    if ds["page"] and ds["page"].get("reload_needed"): st["warnings"].append("The dashboard page is out of date: reload it")
    if not run:
        st["warnings"].insert(0, "The automations engine isn't running" + (" (no report yet)" if REPORT["t"] == 0 else f" (last seen {int(age)} s ago)"))
    for r in st["rules"]:   # count down from the time the engine reported, so the view stays live between reports
        if r.get("countdown_s") is not None: r["countdown_s"] = max(0, round(r["countdown_s"] - age))
    return st

@router.get("/automations/log")
def log(limit: int = 20, id: str | None = None):
    with _lock: rows = list(REPORT["log"])
    if id: rows = [r for r in rows if r.get("auto") == id]
    return rows[:max(1, min(limit, 200))]

def _queue(cmd, aid=None):
    with _lock: COMMANDS.append({"cmd": cmd, "id": aid, "ts": time.time()})

def _rule(aid):
    with _lock: st = REPORT["status"] or {}
    return next((r for r in st.get("rules", []) if r["id"] == aid), None)

def _optimistic(fn):
    with _lock:
        if REPORT["status"]: fn(REPORT["status"])

@router.post("/automations/pause-all")
def pause_all():
    _queue("pause_all")
    _optimistic(lambda s: [s.update(paused_all=True)] + [r.update(state="paused") for r in s["rules"] if r["state"] in ("armed", "waiting")])
    return {"ok": True, "queued": True}

@router.post("/automations/resume-all")
def resume_all():
    _queue("resume_all"); _optimistic(lambda s: s.update(paused_all=False)); return {"ok": True, "queued": True}

def _need(aid):
    if not re.fullmatch(r"[a-z0-9_]{1,40}", aid or ""): raise HTTPException(400, "bad id")
    r = _rule(aid)
    if not r: raise HTTPException(404, "no such automation" + ("" if engine_running() else " (the engine isn't running)"))
    return r

@router.post("/automations/{aid}/pause")
def pause_one(aid: str):
    r = _need(aid); _queue("pause", aid)
    _optimistic(lambda s: [x.update(paused=True, enabled=False, state="paused") for x in s["rules"] if x["id"] == aid]); return {"ok": True, "queued": True}

@router.post("/automations/{aid}/resume")
def resume_one(aid: str):
    r = _need(aid); _queue("resume", aid)
    _optimistic(lambda s: [x.update(paused=False, enabled=True, state="armed") for x in s["rules"] if x["id"] == aid]); return {"ok": True, "queued": True}

@router.post("/automations/{aid}/run-now")
def run_now(aid: str, body: dict | None = None):
    r = _need(aid)
    if not engine_running(): raise HTTPException(503, "the automations engine isn't running")
    if r.get("speaks") and not (body or {}).get("confirm"):   # the dashboard shows an on-screen confirm first
        return {"needs_confirm": True, "message": f"{r['name']} will speak on the dashboard. Run it now?"}
    _queue("run_now", aid); return {"ok": True, "queued": True, "message": f"{r['name']} will start within 2 seconds."}

# ---------------- one spoken sentence (intent.py: "what automations are running?") ----------------
def summary_sentence():
    st = status()
    if not st["engine_running"]: return "The automations engine isn't running right now."
    rs = st["rules"]
    if not rs: return "You don't have any automations yet."
    if st["paused_all"]: return f"All {len(rs)} automations are paused."
    act = [r for r in rs if r["state"] in ("armed", "running", "waiting", "error")]
    s = f"{len(act)} automation{'s are' if len(act) != 1 else ' is'} active."
    running = [r["name"] for r in rs if r["state"] == "running"]
    if running: s += " Running now: " + ", ".join(running) + "."
    nx = sorted((r for r in act if r.get("countdown_s") is not None), key=lambda r: r["countdown_s"])
    if nx: s += f" Next is {nx[0]['name']}, {nx[0]['next_run_local']}."
    bad = [r["name"] for r in rs if r["state"] == "error"]
    if bad: s += " Needs attention: " + ", ".join(bad) + "."
    return s
