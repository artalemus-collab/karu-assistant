"""Server watch: every minute, the containers, Karu's services, disk, memory and the automations, with an alert to the
phone app (phone.notify -> the app's inbox) when something goes wrong and again when it's fine again.

A problem has to be there on two checks in a row (a container restarting is not news), and what's already been said
is kept in ~/karu/data/monitor.json, so restarting taskd-api doesn't say it all again. Containers that were
already stopped when Karu first saw them are left alone until they've run once. A failed automation run is said
at once, but the same automation with the same error only once an hour.

snapshot() is the Server screen in the app (GET /phone/server) and "server status" by voice (phone.py).
"""
import json, os, re, shutil, subprocess, threading, time
import config
import httpx

INTERVAL = 60
SERVICES = tuple(config.C["watch"])   # "watch" in config.json
DISK_WARN, DISK_BAD = 90, 95
MEM_LOW = 5   # % available
STATE_FILE = config.data("monitor.json")
_lock = threading.Lock()
_last = {"snapshot": None}


def _run(*cmd, timeout=10):
    try: return subprocess.run(cmd, capture_output=True, text=True, timeout=timeout).stdout
    except Exception: return ""


def containers():
    out = []
    for line in _run("docker", "ps", "-a", "--format", "{{json .}}").splitlines():
        try: d = json.loads(line)
        except ValueError: continue
        st = d.get("Status", "")
        health = "unhealthy" if "(unhealthy)" in st else "healthy" if "(healthy)" in st else "starting" if "health: starting" in st else ""
        out.append({"name": d.get("Names", ""), "state": d.get("State", ""), "status": st, "health": health, "image": d.get("Image", "")})
    return sorted(out, key=lambda c: c["name"])


def services():
    return [{"name": s, "active": _run("systemctl", "is-active", s).strip() or "unknown"} for s in SERVICES]


def _meminfo():
    m = {}
    try:
        with open("/proc/meminfo") as f:
            for line in f:
                k, v = line.split(":", 1); m[k] = int(v.split()[0]) * 1024
    except OSError: pass
    return m


def _temp():
    best = None
    for root, _, files in os.walk("/sys/class/hwmon"):
        for f in files:
            if re.fullmatch(r"temp\d+_input", f):
                try:
                    with open(os.path.join(root, f)) as fh: v = int(fh.read()) / 1000
                    if 0 < v < 130: best = max(best or 0, v)
                except (OSError, ValueError): pass
        break
    if best is None:
        for z in range(10):
            try:
                with open(f"/sys/class/thermal/thermal_zone{z}/temp") as fh: best = max(best or 0, int(fh.read()) / 1000)
            except (OSError, ValueError): break
    return round(best) if best else None


def _models():
    try: return [m["name"] for m in httpx.get(config.service("ollama") + "/api/ps", timeout=3).json().get("models", [])]
    except Exception: return None


def snapshot():
    """Everything the Server screen shows, plus the problems right now."""
    import autobridge
    du = shutil.disk_usage("/"); mem = _meminfo()
    try:
        with open("/proc/uptime") as f: up = float(f.read().split()[0])
    except OSError: up = 0
    total, avail = mem.get("MemTotal", 0), mem.get("MemAvailable", 0)
    st = autobridge.status()
    snap = {
        "ts": time.time(),
        "disk": {"used": du.used, "total": du.total, "pct": round(du.used * 100 / du.total)},
        "memory": {"used": total - avail, "total": total, "pct": round((total - avail) * 100 / total) if total else 0},
        "load": [round(x, 2) for x in os.getloadavg()], "cpus": os.cpu_count(),
        "temp": _temp(), "uptime_s": int(up),
        "containers": containers(), "services": services(), "models": _models(),
        "automations": {"running": st.get("engine_running", False), "errors_24h": st.get("errors_24h", 0),
                        "paused_all": st.get("paused_all", False)},
    }
    snap["problems"] = [{"key": k, "level": lv, "title": t, "body": b} for k, (lv, t, b) in _problems(snap).items()]
    _last["snapshot"] = snap
    return snap


def _problems(snap, known_stopped=()):
    p = {}
    for c in snap["containers"]:
        if c["state"] != "running" and c["name"] not in known_stopped:
            p["c:" + c["name"]] = ("bad", f"{c['name']} stopped", f"Container {c['name']}: {c['status'] or c['state']}")
        elif c["health"] == "unhealthy":
            p["c:" + c["name"]] = ("bad", f"{c['name']} unhealthy", f"Container {c['name']} is running but failing its health check")
    for s in snap["services"]:
        if s["active"] != "active":
            p["s:" + s["name"]] = ("bad", f"{s['name']} is {s['active']}", f"The {s['name']} service isn't running ({s['active']})")
    d = snap["disk"]["pct"]
    if d >= DISK_WARN:
        p["disk"] = ("bad" if d >= DISK_BAD else "warn", f"Disk {d}% full",
                     f"{(snap['disk']['total'] - snap['disk']['used']) / 1e9:.0f} GB left on the server")
    if snap["memory"]["total"] and 100 - snap["memory"]["pct"] < MEM_LOW:
        p["mem"] = ("warn", "Memory almost full", f"Only {100 - snap['memory']['pct']}% of the server's memory is free")
    if not snap["automations"]["running"]:
        p["engine"] = ("bad", "Automations stopped", "The automations engine isn't reporting in")
    return p


# ---------------- the watch ----------------

def _load():
    try:
        with open(STATE_FILE) as f: return json.load(f)
    except (OSError, ValueError): return {}


def _save(st):
    tmp = STATE_FILE + ".tmp"
    with open(tmp, "w") as f: json.dump(st, f)
    os.replace(tmp, STATE_FILE)


def check():
    """One round: problems that are new (seen twice) or gone, and new failed automation runs -> phone.notify."""
    import autobridge, phone
    with _lock:
        st = _load()
        snap = snapshot()
        names = {c["name"] for c in snap["containers"]}
        if "known_stopped" not in st:   # first ever run: what's stopped now was stopped on purpose
            st["known_stopped"] = sorted(c["name"] for c in snap["containers"] if c["state"] != "running")
        known = set(st["known_stopped"]) & names
        known -= {c["name"] for c in snap["containers"] if c["state"] == "running"}   # ran once: watched from now on
        st["known_stopped"] = sorted(known)
        now = _problems(snap, known)
        active, seen = st.setdefault("active", {}), st.setdefault("seen_once", [])
        for k, (lv, title, body) in now.items():
            if k in active: continue
            if k in seen:
                active[k] = title
                phone.notify(title, body, level=lv, tag=k, tab="server")
        for k in [k for k in active if k not in now]:
            active.pop(k)
            phone.notify(f"✓ {_label(k)} is OK again", "Back to normal.", level="ok", tag=k, tab="server")
        st["seen_once"] = [k for k in now if k not in active]
        # failed automation runs, newest last
        last_id = st.get("last_run_id")
        runs = sorted(autobridge.log(200), key=lambda r: r.get("id") or 0)
        if last_id is not None:
            said = st.setdefault("said_errors", {})
            for r in runs:
                if (r.get("id") or 0) <= last_id or r.get("ok") or r.get("test"): continue
                key = f"{r.get('auto')}|{(r.get('error') or '')[:80]}"
                if time.time() - said.get(key, 0) < 3600: continue
                said[key] = time.time()
                phone.notify(f"Automation failed: {r.get('rule') or r.get('auto')}", (r.get("error") or "it failed")[:300],
                             level="bad", tag="auto:" + str(r.get("auto")), tab="server")
            st["said_errors"] = {k: v for k, v in said.items() if time.time() - v < 86400}
        if runs: st["last_run_id"] = max(last_id or 0, runs[-1].get("id") or 0)
        _save(st)
        return now


def _label(k):
    return {"disk": "Disk", "mem": "Memory", "engine": "Automations"}.get(k, k.split(":", 1)[-1])


def _loop():
    time.sleep(30)   # let the engine report in after a restart
    while True:
        try: check()
        except Exception as e: print("monitor:", type(e).__name__, str(e)[:200], flush=True)
        time.sleep(INTERVAL)


def start():
    threading.Thread(target=_loop, daemon=True, name="server-monitor").start()


def say_status():
    """'server status' by voice: problems first, else that all is well, with the numbers."""
    s = _last["snapshot"] or snapshot()
    up = sum(c["state"] == "running" for c in s["containers"])
    head = (" ".join(p["title"] + "." for p in s["problems"]) if s["problems"]
            else "All good.")
    return (f"{head} {up} of {len(s['containers'])} containers running, disk {s['disk']['pct']}% full, "
            f"memory {s['memory']['pct']}% used" + (f", {s['temp']}°C" if s["temp"] else "") + ".")
