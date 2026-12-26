"""Command line for automations (run from ~/karu/taskd):

    python -m automations.cli list
    python -m automations.cli run <id>                      really runs it now (through the running engine)
    python -m automations.cli test <id> [options]           dry run: prints what WOULD happen, changes nothing
        --at 08:00                pretend it is this time today (the home time zone); time triggers up to then run in order
        --date 2026-10-17         pretend it is this day (default today)
        --simulate-motion         then simulate one dashboard motion event
        --simulate-face NAME[:SCORE]   then simulate the camera recognizing NAME (default score 0.8)
        --simulate-zone NAME:enter|leave:ZONE   then simulate a Home Assistant zone change (e.g. "Robin:enter:Robin's work")
        --simulate-arrive NAME    / --simulate-leave NAME / --simulate-near NAME[:KM]
        --home "Alex,the partner"         pretend exactly these people are home ("" = nobody); default: the real people
        --offline                 pretend no dashboard is connected
    python -m automations.cli logs [-n 20] [id]
    python -m automations.cli services                      Home Assistant phone notify services, per person
    python -m automations.cli faces on | off                 local face recognition: global switch
    python -m automations.cli faces threshold 0.42           match strictness (0-1; higher = stricter)
    python -m automations.cli faces list                     settings + who is enrolled
    python -m automations.cli faces enroll <Name>             from data/faces/enroll/<Name>/*.jpg
    python -m automations.cli faces delete <Name>             forgets everything enrolled for them
    python -m automations.cli faces import-immich <Name> [--limit 20]   needs data/immich_key (see README)
"""
import argparse, os, sys, time
import config
from datetime import datetime, timedelta
from automations.engine import Engine, Store, load_file, automation_files, FOLDER, trigger_text, code_hash
from automations.ctx import Client, DryClient, TZ

STALE = 10

def _find(aid):
    for p in automation_files(FOLDER):
        a = load_file(p)
        if a.id == aid or a.stem == aid: return a
    return None

def restart_note(store=None):
    """-> a warning when the running engine's code differs from the files on disk (it must be restarted), else None."""
    live = (store or Store()).kv_get("_engine", "status") or {}
    eng = live.get("engine") or {}
    if not live: return None
    if (datetime.now(TZ) - datetime.fromisoformat(live["now"])).total_seconds() >= STALE:
        return "the engine isn't running (no report in the last 10 s): sudo systemctl start taskd-automations"
    if eng.get("code_hash") and eng["code_hash"] != code_hash():
        return (f"RESTART NEEDED: the engine files changed after the engine started at {eng.get('started', '?')[:16].replace('T', ' ')} "
                f"(running code {eng['code_hash']}, files now {code_hash()}). Run: sudo systemctl restart taskd-automations")
    if not eng.get("code_hash"):
        return "RESTART NEEDED: the running engine is older than the code-version check. Run: sudo systemctl restart taskd-automations"
    return None

def cmd_list(args):
    store = Store()
    live = store.kv_get("_engine", "status") or {}
    fresh = live and (datetime.now(TZ) - datetime.fromisoformat(live["now"])).total_seconds() < STALE
    by_id = {r["id"]: r for r in live.get("rules", [])} if fresh else {}
    if not fresh: print("(the engine isn't running or hasn't reported in the last 10 s: showing the files only)\n")
    note = restart_note(store)
    if note and fresh: print("WARNING: " + note + "\n")
    files = automation_files(FOLDER)
    if not files: print("No automations yet. Copy automations/_template.py to a new file to start."); return 0
    for p in files:
        a = load_file(p); r = by_id.get(a.id, {})
        state = r.get("state") or ("error" if a.error else "off" if not a.enabled else "-")
        print(f"{a.id:24} {state:9} {a.name}")
        print(f"{'':24} file: {a.file}")
        if a.error: print(f"{'':24} ERROR: {a.error}")
        else: print(f"{'':24} {' · '.join(dict.fromkeys(trigger_text(t) for _, t in a.handlers))}")
        if r.get("next_run_local"): print(f"{'':24} next: {r['next_run_local']}")
        if r.get("waiting_for") and r.get("state") == "waiting": print(f"{'':24} {r['waiting_for']}")
        if r.get("last_run"): print(f"{'':24} last: {r['last_run']['time'][:16].replace('T', ' ')} {'ok' if r['last_run']['ok'] else 'FAILED'} {r['last_run']['message'][:80]}")
    if fresh: print(f"\nruns this hour: {live['runs_this_hour']}/{live['runs_limit']} · paused all: {live['paused_all']} · dashboard connected: {live['dashboard_connected']}")
    return 0

def _print_run(e):
    print(f"{e['time'][:16].replace('T', ' ')}  {'ok ' if e['ok'] else 'ERR'}  {e['auto']}  [{e['trigger']}]" + ("  (test)" if e.get("test") else "") + ("  (manual)" if e.get("manual") else ""))
    for x in e["actions"]: print(f"      {x['type']}: {x['result']}")
    for l in e["logs"]: print(f"      log: {l}")
    if e["error"]: print(f"      error: {e['error']}")

def cmd_run(args):
    a = _find(args.id)
    if not a: print(f"no automation {args.id!r}"); return 1
    store = Store(); before = (store.logs(1, a.id) or [{"id": 0}])[0]["id"]
    try: r = Client().run_now(a.id)
    except Exception as e: print(f"couldn't start it: {e}"); return 1
    print(r.get("message") or "queued"); deadline = time.time() + 45
    while time.time() < deadline:
        new = [e for e in store.logs(5, a.id) if e["id"] > before]
        if new: _print_run(new[-1]); return 0 if new[-1]["ok"] else 1
        time.sleep(1)
    print("no result after 45 s (is the engine running? sudo systemctl status taskd-automations)"); return 1

class Reads:
    """What a dry run reads: the real dashboard/people/weather, or the pretend values from the options."""
    def __init__(self, home=None, offline=False, extra_home=()):
        self.home, self.offline, self.extra = home, offline, list(extra_home)
        try: self.real = Client()
        except Exception: self.real = None
    def dash_state(self): return {"connected": not self.offline}
    def people(self):
        if self.home is not None:
            ppl = [{"name": n, "home": True, "km": 0.0} for n in self.home]
        else:
            try: r = self.real.people(); ppl = [dict(p) for p in r.get("people", [])] if r.get("ok") else []
            except Exception: ppl = []
        for n in self.extra:
            m = next((p for p in ppl if p["name"].lower() == n.lower()), None)
            if m: m.update(home=True, km=0.0)
            else: ppl.append({"name": n, "home": True, "km": 0.0})
        return {"ok": True, "people": ppl}
    def weather(self):
        try: return self.real.weather()
        except Exception: return None
    def music_state(self):
        try: return self.real.music_state()
        except Exception: return {"playing": False, "volume": None}
    def media_choice(self, key):
        try: return self.real.media_choice(key).get("choice")
        except Exception: return None
    def agenda(self, start, days):
        try: return self.real.agenda(start, days)
        except Exception: return {"events": []}
    def reminders(self, on=None):
        try: return self.real.reminders(on)
        except Exception: return {"reminders": []}

def cmd_test(args, out=print):
    a = _find(args.id)
    if not a: out(f"no automation {args.id!r}"); return 1
    if a.error: out(f"{a.file} doesn't load: {a.error}"); return 1
    day = datetime.fromisoformat(args.date).date() if args.date else datetime.now(TZ).date()
    if args.at:
        hh, mm = map(int, args.at.split(":")); at = datetime(day.year, day.month, day.day, hh, mm, tzinfo=TZ)
    else:
        n = datetime.now(TZ); at = datetime(day.year, day.month, day.day, n.hour, n.minute, n.second, tzinfo=TZ)
    home = None if args.home is None else [h.strip() for h in args.home.split(",") if h.strip()]
    reads = Reads(home, args.offline, [args.simulate_arrive] if args.simulate_arrive else [])
    if args.simulate_leave and home is not None: reads.home = [h for h in home if h.lower() != args.simulate_leave.lower()]
    clock = [at]
    eng = Engine(FOLDER, Store(":memory:"), DryClient(reads, out=out), clock=lambda: clock[0], threaded=False, out=lambda s: None)
    a.enabled = True; eng.autos = {a.path: a}
    out(f"Dry run of {a.name} ({a.file}) — nothing is spoken, shown or switched for real.")
    out(f"Pretend time: {at:%A %Y-%m-%d %H:%M} {config.TZ_NAME} · dashboard {'NOT connected' if args.offline else 'connected'} · "
        f"home: {', '.join(p['name'] for p in reads.people()['people'] if p.get('home')) or 'nobody'}")
    plan = []
    for fn, t in a.handlers:
        if t["type"] == "time" and at.weekday() in t["days"] and t["at"] <= at.strftime("%H:%M"):
            hh, mm = map(int, t["at"].split(":"))
            plan.append((at.replace(hour=hh, minute=mm, second=0), fn, t, {"type": "time", "at": t["at"]}, f"time {t['at']}"))
    plan.sort(key=lambda x: x[0])
    sims = []
    if args.simulate_arrive: sims.append(("presence", {"type": "presence", "who": args.simulate_arrive, "change": "arrive"}))
    if args.simulate_leave: sims.append(("presence", {"type": "presence", "who": args.simulate_leave, "change": "leave"}))
    if args.simulate_near:
        nm, _, k = args.simulate_near.partition(":"); sims.append(("near_home", {"type": "near_home", "who": nm, "km": float(k or 0.5)}))
    if args.simulate_motion: sims.append(("motion", {"type": "motion", "level": 9.0}))
    if args.simulate_face:
        nm, _, sc = args.simulate_face.partition(":")
        sims.append(("face", {"type": "face", "who": nm, "score": float(sc or 0.8)}))
    if args.simulate_zone:
        parts = args.simulate_zone.split(":", 2)
        if len(parts) != 3 or parts[1] not in ("enter", "leave"):
            print('--simulate-zone must look like "Name:enter:Zone" or "Name:leave:Zone"'); return 1
        nm, ch, zn = parts
        sims.append(("zone", {"type": "zone", "who": nm, "change": ch, "zone": zn}))
    from automations.engine import matches, zone_matches
    for kind, ev in sims:
        for fn, t in a.handlers:
            if t["type"] != kind: continue
            if kind == "presence" and (t["change"] != ev["change"] or not matches(t["who"], ev["who"])): continue
            if kind == "near_home" and (not matches(t["who"], ev["who"]) or ev["km"] > t["km"]): continue
            if kind == "face" and not matches(t["who"], ev["who"]): continue
            if kind == "zone" and (t["change"] != ev["change"] or not matches(t["who"], ev["who"]) or not zone_matches(t["zone"], ev["zone"])): continue
            why = f"zone: {ev['who']} {ev['change']} {ev['zone']}" if kind == "zone" else (kind if kind in ("motion",) else f"{kind}: {ev['who']}")
            plan.append((at, fn, t, ev, why))
    manual = False
    if not plan:
        h = a.handler_for_demand(); manual = True
        out("(no time trigger is due by then and nothing simulated: running what Run now runs)")
        plan.append((at, h[0], h[1], {"type": "manual"}, "run now (test)"))
    for when, fn, t, ev, why in plan:
        clock[0] = when
        out(f"\n▶ {when:%H:%M}  {why}  →  {fn.__name__}()")
        run = eng.fire(a, fn, t, ev, why, manual=manual)
        if run is None: out("  (not run)"); continue
        for x in run["actions"]:
            if not x["result"].startswith(("said", "toast", "woke", "camera", "music", "notified")) or "not connected" in x["result"]:
                out(f"  {x['type']}: {x['result']}")
        if run["error"]: out(f"  ERROR: {run['error']}")
        if not run["actions"] and not run["logs"] and not run["error"]: out("  (did nothing)")
    st = eng.store.kv_all(a.id)
    shown = {k: v for k, v in st.items() if not k.startswith("_once")}
    if shown: out(f"\nstate afterwards: {shown}")
    return 0

def cmd_logs(args):
    rows = Store().logs(args.n, args.id)
    if not rows: print("No runs logged yet."); return 0
    for e in reversed(rows): _print_run(e)
    return 0

def cmd_services(args):
    note = restart_note()
    print("engine: " + (note or f"running, code {code_hash()} (up to date)"))
    try: r = Client().notify_services()
    except Exception as e: print(f"couldn't ask Home Assistant: {e}"); return 1
    print("notify services: " + (", ".join(r["services"]) or "none"))
    for name, svc in r["people"].items(): print(f"  ctx.notify({name!r}, ...) -> {svc or 'no phone found'}")
    return 0

def _print_enroll(r):
    if r.get("per_file"):
        for pf in r["per_file"]: print(f"  {pf['file']:30} {pf['reason']}")
    elif r["skipped"]:
        for s in r["skipped"]: print(f"  photo {s['index']}: {s['reason']}")
    print(f"\nenrolled {r['added']} of {r['added'] + len(r['skipped'])} photo(s) for {r['name']} ({r['total']} total)")
    if r.get("warning"): print("WARNING: " + r["warning"])

def cmd_faces(args):
    import faces
    sub = args.faces_cmd
    if sub == "on":
        s = faces.set_settings(enabled=True); print(f"face recognition: on (threshold {s['threshold']})"); return 0
    if sub == "off":
        faces.set_settings(enabled=False); print("face recognition: off"); return 0
    if sub == "threshold":
        try: s = faces.set_settings(threshold=args.value)
        except faces.FaceError as e: print(e); return 1
        print(f"threshold set to {s['threshold']}"); return 0
    if sub == "list":
        s = faces.get_settings()
        print(f"face recognition: {'on' if s['enabled'] else 'off'} · threshold {s['threshold']} · "
              f"models installed: {s['models_present']} · unrecognized faces seen: {s['unknown_seen']}")
        ppl = faces.people()
        if not ppl: print("Nobody enrolled yet. cli faces enroll <Name> (from data/faces/enroll/<Name>/*.jpg)"); return 0
        for p in ppl: print(f"  {p['name']:20} {p['count']} photo{'s' if p['count'] != 1 else ''}")
        return 0
    if sub == "delete":
        try: faces.delete_person(args.name)
        except faces.FaceError as e: print(e); return 1
        print(f"deleted everything enrolled for {args.name}"); return 0
    if sub == "enroll":
        folder = os.path.join(faces.ENROLL_DIR, args.name)
        if not os.path.isdir(folder):
            print(f"no folder at {folder} -- put their photos there first (.jpg/.jpeg/.png)"); return 1
        try: r = faces.enroll_folder(args.name, folder)
        except faces.FaceError as e: print(e); return 1
        _print_enroll(r); return 0
    if sub == "import-immich":
        try: r = faces.import_immich(args.name, args.limit)
        except faces.FaceError as e: print(e); return 1
        print(f"Immich: {r.get('immich_total_assets', '?')} asset(s) on file")
        _print_enroll(r); return 0
    return 1

def main(argv=None):
    p = argparse.ArgumentParser(prog="python -m automations.cli", description="Automations: list, run, test, logs")
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("list")
    r = sub.add_parser("run"); r.add_argument("id")
    t = sub.add_parser("test"); t.add_argument("id")
    t.add_argument("--at"); t.add_argument("--date"); t.add_argument("--simulate-motion", action="store_true")
    t.add_argument("--simulate-face")
    t.add_argument("--simulate-zone")
    t.add_argument("--simulate-arrive"); t.add_argument("--simulate-leave"); t.add_argument("--simulate-near")
    t.add_argument("--home"); t.add_argument("--offline", action="store_true")
    l = sub.add_parser("logs"); l.add_argument("id", nargs="?"); l.add_argument("-n", type=int, default=20)
    f = sub.add_parser("faces"); fsub = f.add_subparsers(dest="faces_cmd", required=True)
    fsub.add_parser("on"); fsub.add_parser("off"); fsub.add_parser("list")
    ft = fsub.add_parser("threshold"); ft.add_argument("value", type=float)
    fe = fsub.add_parser("enroll"); fe.add_argument("name")
    fd = fsub.add_parser("delete"); fd.add_argument("name")
    fi = fsub.add_parser("import-immich"); fi.add_argument("name"); fi.add_argument("--limit", type=int, default=20)
    sub.add_parser("services")
    a = p.parse_args(argv)
    return {"list": cmd_list, "run": cmd_run, "test": cmd_test, "logs": cmd_logs, "services": cmd_services, "faces": cmd_faces}[a.cmd](a)

if __name__ == "__main__":
    sys.exit(main())
